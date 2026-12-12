"""Patch strings that the game composes in C# code (``Assembly-CSharp.dll``).

Many labels - the whole title screen, the pause menu, dialogs, tooltips - are
not stored in Unity prefabs: the code assigns them at runtime, e.g.::

    continueButton.ButtonText = "Continue";

Those literals live in the .NET *user string* heap (``#US``) of the managed
assembly, so patching ``resources.assets`` can never translate them.  This
module rewrites them in place:

* translated strings are appended to the ``#US`` heap (the original entries are
  kept, so every untouched token stays valid);
* the metadata blob is rebuilt with the larger heap and copied into an extra
  PE section, because the original ``.text`` has no room left;
* the 4-byte operand of every ``ldstr`` that referenced a translated literal is
  repointed at the new copy.  No IL instruction is otherwise changed.

The result is a normal Mono assembly: no BepInEx / Harmony runtime hook and no
extra files are needed.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

SECTION_NAME = ".ukstr"
SECTION_CHARACTERISTICS = 0x40000040  # initialized data | read

# ---------------------------------------------------------------------------
# PE / CLI metadata parsing


class PeError(ValueError):
    pass


def _align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def _read_compressed(data: bytes, pos: int) -> tuple[int, int]:
    first = data[pos]
    if first & 0x80 == 0:
        return first, 1
    if first & 0xC0 == 0x80:
        return ((first & 0x3F) << 8) | data[pos + 1], 2
    return (
        ((first & 0x1F) << 24)
        | (data[pos + 1] << 16)
        | (data[pos + 2] << 8)
        | data[pos + 3],
        4,
    )


def _write_compressed(value: int) -> bytes:
    if value < 0x80:
        return bytes([value])
    if value < 0x4000:
        return bytes([0x80 | (value >> 8), value & 0xFF])
    return bytes(
        [0xC0 | (value >> 24), (value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF]
    )


@dataclass
class Section:
    name: str
    virtual_address: int
    virtual_size: int
    raw_pointer: int
    raw_size: int
    header_offset: int


class PortableExecutable:
    def __init__(self, data: bytes):
        self.data = data
        if data[:2] != b"MZ":
            raise PeError("not a PE file")
        pe_offset = self.u32(0x3C)
        if data[pe_offset:pe_offset + 4] != b"PE\0\0":
            raise PeError("missing PE signature")
        self.pe_offset = pe_offset
        coff = pe_offset + 4
        self.section_count = self.u16(coff + 2)
        optional_size = self.u16(coff + 16)
        self.optional_offset = coff + 20
        self.magic = self.u16(self.optional_offset)
        data_dir = self.optional_offset + (96 if self.magic == 0x10B else 112)
        self.cli_header_rva = self.u32(data_dir + 14 * 8)
        self.file_alignment = self.u32(self.optional_offset + 36)
        self.section_alignment = self.u32(self.optional_offset + 32)
        self.size_of_headers = self.u32(self.optional_offset + 60)
        self.section_table_offset = self.optional_offset + optional_size

        self.sections: list[Section] = []
        for index in range(self.section_count):
            offset = self.section_table_offset + index * 40
            name = data[offset:offset + 8].rstrip(b"\0").decode("latin1")
            self.sections.append(
                Section(
                    name=name,
                    virtual_size=self.u32(offset + 8),
                    virtual_address=self.u32(offset + 12),
                    raw_size=self.u32(offset + 16),
                    raw_pointer=self.u32(offset + 20),
                    header_offset=offset,
                )
            )

        if not self.cli_header_rva:
            raise PeError("not a .NET assembly (no CLI header)")
        self.cli_offset = self.rva_to_offset(self.cli_header_rva)

    # -- primitive readers

    def u16(self, offset: int) -> int:
        return struct.unpack_from("<H", self.data, offset)[0]

    def u32(self, offset: int) -> int:
        return struct.unpack_from("<I", self.data, offset)[0]

    def rva_to_offset(self, rva: int) -> int:
        for section in self.sections:
            span = max(section.virtual_size, section.raw_size)
            if section.virtual_address <= rva < section.virtual_address + span:
                return section.raw_pointer + (rva - section.virtual_address)
        raise PeError(f"RVA {rva:#x} is outside every section")

    def offset_to_rva(self, offset: int) -> int:
        for section in self.sections:
            if section.raw_pointer <= offset < section.raw_pointer + section.raw_size:
                return section.virtual_address + (offset - section.raw_pointer)
        raise PeError(f"file offset {offset:#x} is outside every section")

    @property
    def is_patched(self) -> bool:
        return any(section.name == SECTION_NAME for section in self.sections)


@dataclass
class Stream:
    name: str
    offset: int  # absolute file offset
    size: int
    header_offset: int  # absolute file offset of the stream header


@dataclass
class Metadata:
    offset: int
    size: int
    streams: dict[str, Stream]
    string_heap_size: int


def parse_metadata(pe: PortableExecutable) -> Metadata:
    data = pe.data
    cli = pe.cli_offset
    meta_rva = pe.u32(cli + 8)
    meta_size = pe.u32(cli + 12)
    meta_offset = pe.rva_to_offset(meta_rva)
    version_length = pe.u32(meta_offset + 12)
    pos = meta_offset + 16 + version_length
    stream_count = pe.u16(pos + 2)
    pos += 4

    streams: dict[str, Stream] = {}
    for _ in range(stream_count):
        offset = pe.u32(pos)
        size = pe.u32(pos + 4)
        name = data[pos + 8:pos + 40].split(b"\0")[0].decode("latin1")
        streams[name] = Stream(name, meta_offset + offset, size, pos)
        pos += 8 + _align(len(name) + 1, 4)
    for required in ("#~", "#US", "#Strings"):
        if required not in streams:
            raise PeError(f"metadata stream {required} is missing")
    return Metadata(meta_offset, meta_size, streams, streams["#Strings"].size)


# -- metadata tables (only up to MethodDef is needed)


_CODED = {
    "rs": ([0x00, 0x1A, 0x23, 0x01], 2),  # ResolutionScope
    "tdr": ([0x02, 0x01, 0x1B], 2),  # TypeDefOrRef
}
_TABLE_SCHEMA = {
    0x00: [("u2",), ("str",), ("guid",), ("guid",), ("guid",)],
    0x01: [("rs",), ("str",), ("str",)],
    0x02: [("u4",), ("str",), ("str",), ("tdr",), ("idx", 0x04), ("idx", 0x06)],
    0x03: [("idx", 0x04)],
    0x04: [("u2",), ("str",), ("blob",)],
    0x05: [("idx", 0x06)],
    0x06: [("u4",), ("u2",), ("u2",), ("str",), ("blob",), ("idx", 0x08)],
}


@dataclass
class Tables:
    rows: dict[int, int]
    offsets: dict[int, tuple[int, int]]
    string_index_size: int
    blob_index_size: int
    guid_index_size: int

    def method_defs(self, data: bytes) -> list[tuple[int, int]]:
        """Return ``(rva, name_index)`` for every MethodDef row."""
        count = self.rows.get(0x06, 0)
        if not count:
            return []
        start, width = self.offsets[0x06]
        result = []
        for index in range(count):
            row = start + index * width
            rva = struct.unpack_from("<I", data, row)[0]
            name_index = struct.unpack_from(
                "<H" if self.string_index_size == 2 else "<I", data, row + 8
            )[0]
            result.append((rva, name_index))
        return result

    def type_defs(self, data: bytes) -> list[tuple[str, str, int]]:
        """Return ``(namespace, name, first_method_row)`` for every TypeDef."""
        count = self.rows.get(0x02, 0)
        if not count:
            return []
        start, width = self.offsets[0x02]
        result = []
        for index in range(count):
            row = start + index * width
            name_index = struct.unpack_from(
                "<H" if self.string_index_size == 2 else "<I", data, row + 4
            )[0]
            namespace_index = struct.unpack_from(
                "<H" if self.string_index_size == 2 else "<I",
                data,
                row + 4 + self.string_index_size,
            )[0]
            after = row + 4 + 2 * self.string_index_size + _coded_size(self, "tdr")
            field_index_size = _index_size(self, 0x04)
            method_list = struct.unpack_from(
                "<H" if field_index_size == 2 else "<I", data, after + field_index_size
            )[0]
            result.append((name_index, namespace_index, method_list))
        return result


def _index_size(tables: Tables, table: int) -> int:
    return 4 if tables.rows.get(table, 0) >= 0x10000 else 2


def _coded_size(tables: Tables, kind: str) -> int:
    members, tag_bits = _CODED[kind]
    largest = max(tables.rows.get(table, 0) for table in members)
    return 2 if largest < (1 << (16 - tag_bits)) else 4


def parse_tables(pe: PortableExecutable, metadata: Metadata) -> Tables:
    data = pe.data
    start = metadata.streams["#~"].offset
    heap_sizes = data[start + 6]
    valid = struct.unpack_from("<Q", data, start + 8)[0]
    pos = start + 24
    rows: dict[int, int] = {}
    for index in range(64):
        if valid >> index & 1:
            rows[index] = struct.unpack_from("<I", data, pos)[0]
            pos += 4

    string_size = 4 if heap_sizes & 1 else 2
    guid_size = 4 if heap_sizes & 2 else 2
    blob_size = 4 if heap_sizes & 4 else 2
    widths = {"u2": 2, "u4": 4, "str": string_size, "guid": guid_size, "blob": blob_size}

    tables = Tables(rows, {}, string_size, blob_size, guid_size)
    widths["rs"] = _coded_size(tables, "rs")
    widths["tdr"] = _coded_size(tables, "tdr")
    for index in sorted(rows):
        if index > 0x06:
            break
        schema = _TABLE_SCHEMA.get(index)
        if schema is None:
            raise PeError(f"no schema for metadata table {index:#04x}")
        width = sum(
            widths[item[0]] if item[0] != "idx" else _index_size(tables, item[1])
            for item in schema
        )
        tables.offsets[index] = (pos, width)
        pos += width * rows[index]
    return tables


def read_string(data: bytes, metadata: Metadata, index: int) -> str:
    if not index:
        return ""
    start = metadata.streams["#Strings"].offset + index
    end = data.index(b"\0", start)
    return data[start:end].decode("utf-8", "replace")


# ---------------------------------------------------------------------------
# IL decoding (just enough to find real ``ldstr`` instructions)


_OPERAND_SIZE = [0] * 256
for _op in range(0x0E, 0x14):
    _OPERAND_SIZE[_op] = 1
_OPERAND_SIZE[0x1F] = 1
_OPERAND_SIZE[0x20] = 4
_OPERAND_SIZE[0x21] = 8
_OPERAND_SIZE[0x22] = 4
_OPERAND_SIZE[0x23] = 8
_OPERAND_SIZE[0x27] = 4
_OPERAND_SIZE[0x28] = 4
_OPERAND_SIZE[0x29] = 4
for _op in range(0x2B, 0x38):
    _OPERAND_SIZE[_op] = 1
for _op in range(0x38, 0x45):
    _OPERAND_SIZE[_op] = 4
for _op in range(0x6F, 0x76):
    _OPERAND_SIZE[_op] = 4
_OPERAND_SIZE[0x79] = 4
for _op in range(0x7B, 0x82):
    _OPERAND_SIZE[_op] = 4
_OPERAND_SIZE[0x8C] = 4
_OPERAND_SIZE[0x8D] = 4
_OPERAND_SIZE[0x8F] = 4
_OPERAND_SIZE[0xA3] = 4
_OPERAND_SIZE[0xA4] = 4
_OPERAND_SIZE[0xA5] = 4
_OPERAND_SIZE[0xC2] = 4
_OPERAND_SIZE[0xC6] = 4
_OPERAND_SIZE[0xD0] = 4
_OPERAND_SIZE[0xDD] = 4
_OPERAND_SIZE[0xDE] = 1
_PREFIX_OPERAND_SIZE = {
    0x06: 4, 0x07: 4, 0x09: 2, 0x0A: 2, 0x0B: 2, 0x0C: 2, 0x0D: 2, 0x0E: 2,
    0x12: 1, 0x15: 4, 0x16: 4, 0x19: 1, 0x1C: 4,
}


@dataclass
class MethodBody:
    index: int  # 1-based MethodDef row
    start: int
    size: int


def iter_method_bodies(pe: PortableExecutable, tables: Tables) -> list[MethodBody]:
    data = pe.data
    bodies = []
    for row_index, (rva, _name) in enumerate(tables.method_defs(data), start=1):
        if not rva:
            continue
        offset = pe.rva_to_offset(rva)
        header = data[offset]
        if header & 3 == 2:
            size = header >> 2
            start = offset + 1
        else:
            if header & 3 != 3:
                continue
            size = struct.unpack_from("<I", data, offset + 4)[0]
            start = offset + 12
        if start + size > len(data):
            continue
        bodies.append(MethodBody(row_index, start, size))
    return bodies


def scan_ldstr(data: bytes, start: int, size: int) -> list[tuple[int, int]]:
    """Return ``(operand_offset, string_offset)`` for each ``ldstr`` in a body."""
    pos = start
    end = start + size
    hits: list[tuple[int, int]] = []
    while pos < end:
        opcode = data[pos]
        if opcode == 0xFE:
            if pos + 1 >= end:
                break
            pos += 2 + _PREFIX_OPERAND_SIZE.get(data[pos + 1], 0)
            continue
        operand = _OPERAND_SIZE[opcode]
        if opcode == 0x45:  # switch
            if pos + 5 > end:
                break
            count = struct.unpack_from("<I", data, pos + 1)[0]
            pos += 5 + 4 * count
            continue
        if opcode == 0x72:  # ldstr
            if pos + 5 > end:
                break
            hits.append((pos + 1, struct.unpack_from("<I", data, pos + 1)[0] & 0xFFFFFF))
            pos += 5
            continue
        pos += 1 + operand
    return hits


# ---------------------------------------------------------------------------
# Assembly model


@dataclass
class CodeString:
    offset: int  # offset in #US
    text: str
    operands: list[int] = field(default_factory=list)  # file offsets of IL operands
    contexts: list[str] = field(default_factory=list)

    @property
    def context(self) -> str:
        unique = list(dict.fromkeys(self.contexts))
        return "; ".join(unique[:3])


def _context_translation(
    text: str,
    context: str,
    context_replacements: dict[tuple[str, str], str] | None,
) -> str | None:
    if not context_replacements:
        return None
    for (literal, needle), translation in context_replacements.items():
        if literal == text and needle in context:
            return translation
    return None


class Assembly:
    def __init__(self, data: bytes):
        self.data = data
        self.pe = PortableExecutable(data)
        self.metadata = parse_metadata(self.pe)
        self.tables = parse_tables(self.pe, self.metadata)
        self._load()

    def _load(self) -> None:
        data = self.data
        us = self.metadata.streams["#US"]
        strings: dict[int, CodeString] = {}
        pos, end = us.offset, us.offset + us.size
        while pos < end:
            if data[pos] == 0:
                pos += 1
                continue
            length, prefix = _read_compressed(data, pos)
            if length == 0:
                pos += prefix
                continue
            if pos + prefix + length > end:
                break
            text = data[pos + prefix:pos + prefix + length - 1].decode("utf-16-le", "replace")
            strings[pos - us.offset] = CodeString(pos - us.offset, text)
            pos += prefix + length

        names: dict[int, str] = {}
        type_rows = self.tables.type_defs(data)
        method_defs = self.tables.method_defs(data)
        for index, (name_index, namespace_index, first_method) in enumerate(type_rows):
            name = read_string(data, self.metadata, name_index)
            namespace = read_string(data, self.metadata, namespace_index)
            full = f"{namespace}.{name}" if namespace else name
            next_first = (
                type_rows[index + 1][2] if index + 1 < len(type_rows) else len(method_defs) + 1
            )
            for method_row in range(first_method, min(next_first, len(method_defs) + 1)):
                names[method_row] = full

        for body in iter_method_bodies(self.pe, self.tables):
            for operand_offset, string_offset in scan_ldstr(data, body.start, body.size):
                item = strings.get(string_offset)
                if item is None:
                    continue
                item.operands.append(operand_offset)
                type_name = names.get(body.index, "?")
                method_name = read_string(
                    data, self.metadata, method_defs[body.index - 1][1]
                )
                item.contexts.append(f"{type_name}.{method_name}")

        self.strings = [item for item in strings.values() if item.operands]

    @classmethod
    def from_path(cls, path: Path | str) -> "Assembly":
        return cls(Path(path).read_bytes())

    # -- patching

    def patch(
        self,
        replacements: dict[str, str],
        *,
        context_replacements: dict[tuple[str, str], str] | None = None,
    ) -> bytes:
        """Return a new assembly with *replacements* (source text -> translation).

        ``context_replacements`` maps ``(literal, context substring)`` to a
        translation and applies only to matching ``ldstr`` operands.  This is
        used when the same literal is logic text in one method (and must stay
        English) but display/comparison text in another (and must be
        translated).
        """
        data = self.data
        if self.pe.is_patched:
            raise PeError("assembly is already patched; rebuild from the original file")
        us = self.metadata.streams["#US"]
        us_bytes = bytearray(data[us.offset:us.offset + us.size])
        appended: dict[str, int] = {}
        operand_remap: dict[int, int] = {}
        for item in self.strings:
            for index, operand in enumerate(item.operands):
                context = item.contexts[index] if index < len(item.contexts) else ""
                translation = _context_translation(
                    item.text, context, context_replacements
                )
                if translation is None:
                    translation = replacements.get(item.text)
                if translation is None or translation == item.text:
                    continue
                new_offset = appended.get(translation)
                if new_offset is None:
                    encoded = translation.encode("utf-16-le")
                    new_offset = len(us_bytes)
                    us_bytes += _write_compressed(len(encoded) + 1) + encoded + b"\0"
                    appended[translation] = new_offset
                operand_remap[operand] = new_offset
        if not operand_remap:
            return data
        while len(us_bytes) % 4:
            us_bytes.append(0)

        patched = bytearray(data)
        for operand, new_offset in operand_remap.items():
            struct.pack_into("<I", patched, operand, 0x70000000 | new_offset)

        blob = self._rebuild_metadata(us_bytes)
        return self._add_section(bytes(patched), blob)

    def _rebuild_metadata(self, us_bytes: bytes) -> bytes:
        meta = self.metadata
        us = meta.streams["#US"]
        relative = us.offset - meta.offset
        old_blob = self.data[meta.offset:meta.offset + meta.size]
        delta = len(us_bytes) - us.size
        blob = bytearray(old_blob[:relative]) + us_bytes + bytearray(
            old_blob[relative + us.size:]
        )
        for name in ("#GUID", "#Blob"):
            stream = meta.streams.get(name)
            if stream is None:
                continue
            header = stream.header_offset - meta.offset
            struct.pack_into(
                "<I", blob, header, struct.unpack_from("<I", blob, header)[0] + delta
            )
        struct.pack_into("<I", blob, us.header_offset - meta.offset + 4, len(us_bytes))
        return bytes(blob)

    def _add_section(self, data: bytes, blob: bytes) -> bytes:
        pe = PortableExecutable(data)
        section_count = pe.section_count
        header_needed = pe.section_table_offset + (section_count + 1) * 40
        pad = 0
        if header_needed > pe.size_of_headers:
            pad = pe.file_alignment

        headers = bytearray(data[:pe.size_of_headers]) + bytearray(pad)
        chunks: list[tuple[int, int, int]] = []
        cursor = len(headers)
        for section in pe.sections:
            if not section.raw_pointer or not section.raw_size:
                continue
            chunks.append((cursor, section.raw_pointer, section.raw_size))
            struct.pack_into("<I", headers, section.header_offset + 20, cursor)
            cursor += section.raw_size

        last = max(pe.sections, key=lambda section: section.virtual_address)
        new_rva = _align(
            last.virtual_address + last.virtual_size, pe.section_alignment
        )
        new_header = bytearray(40)
        new_header[:8] = SECTION_NAME.encode("latin1").ljust(8, b"\0")
        struct.pack_into("<I", new_header, 8, len(blob))
        struct.pack_into("<I", new_header, 12, new_rva)
        struct.pack_into("<I", new_header, 16, _align(len(blob), pe.file_alignment))
        struct.pack_into("<I", new_header, 20, cursor)
        struct.pack_into("<I", new_header, 36, SECTION_CHARACTERISTICS)
        headers[
            pe.section_table_offset + section_count * 40:
            pe.section_table_offset + (section_count + 1) * 40
        ] = new_header
        struct.pack_into("<H", headers, pe.pe_offset + 6, section_count + 1)
        struct.pack_into("<I", headers, pe.optional_offset + 60, pe.size_of_headers + pad)
        struct.pack_into(
            "<I",
            headers,
            pe.optional_offset + 56,
            _align(new_rva + len(blob), pe.section_alignment),
        )

        output = bytearray(headers)
        for target, source, size in chunks:
            if len(output) != target:
                raise PeError("unexpected section layout")
            output += data[source:source + size]
        output += blob
        while len(output) % pe.file_alignment:
            output.append(0)

        new_cli = next(
            target + (pe.cli_offset - source)
            for target, source, size in chunks
            if source <= pe.cli_offset < source + size
        )
        struct.pack_into("<II", output, new_cli + 8, new_rva, len(blob))
        return bytes(output)
