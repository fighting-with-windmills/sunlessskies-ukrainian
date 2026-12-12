"""Chart data (``SceneData``) text: extraction and in-place patching.

``SceneData`` is a typeless ``MonoBehaviour`` in ``resources.assets`` that feeds
the in-game chart: landmark labels and descriptions, plus a handful of
entrance messages.  It is not a ``TextAsset``, so the normal database pipeline
never saw it.

The serialised layout we rely on is stable for this game build:

    string Name, string ID, string Label, int LabelType, int Type,
    Vector2 LocalPosition, int ExportQualityId, int SettingId, bool MajorPort,
    string Description, string WarpTo, int IconType

Strings are ``int32 length + UTF-8 bytes + zero padding to 4``.  We locate
records by the GUID that always follows ``Name`` and validate every following
field before touching anything; a failed check aborts the object instead of
corrupting it.
"""

from __future__ import annotations

import math
import re
import struct
from pathlib import Path
from typing import Any, Iterator, Mapping

from tools import core

SCENEDATA_SCRIPT = (
    "Skyless.Assets.Code.Skyless.Game.Procedural_Generation.Classes.SceneData"
)

_GUID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _align4(position: int) -> int:
    return (position + 3) & ~3


def _read_string(raw: bytes, position: int) -> tuple[str, int]:
    length = struct.unpack_from("<i", raw, position)[0]
    if length < 0 or position + 4 + length > len(raw):
        raise ValueError(f"string length {length} out of bounds at {position}")
    text = raw[position + 4 : position + 4 + length].decode("utf-8")
    return text, _align4(position + 4 + length)


def _string_bytes(value: str) -> bytes:
    encoded = value.encode("utf-8")
    padding = b"\x00" * ((4 - len(encoded) % 4) % 4)
    return struct.pack("<i", len(encoded)) + encoded + padding


def _read_pptr(position: int) -> int:
    return position + 12


def _printable(text: str) -> bool:
    return all(ch.isprintable() or ch in "\n\r\t" for ch in text)


def _has_letter(text: str) -> bool:
    return any(ch.isalpha() for ch in text)


def parse_header(raw: bytes) -> tuple[list[tuple[int, str]], int]:
    """Return ``(entrance messages, offset after them)``.

    Offsets are the start of each message's length prefix.
    """
    position = 0
    position = _read_pptr(position)  # m_GameObject
    position = _align4(position + 1)  # m_Enabled
    position = _read_pptr(position)  # m_Script
    _, position = _read_string(raw, position)  # m_Name
    _, position = _read_string(raw, position)  # Id
    _, position = _read_string(raw, position)  # SceneName
    position = _read_pptr(position)  # Music
    position = _read_pptr(position)  # Ambience
    position += 4  # AmbienceVolumeDb
    position = _read_pptr(position)  # ChartImage
    position = _align4(position + 1) + 16  # HasAmbientColor + Color
    position = _align4(position + 1) + 16  # HasAmbientHdrColor + Color

    count = struct.unpack_from("<i", raw, position)[0]
    position += 4
    if count < 0 or count > 200:
        raise ValueError(f"implausible entrance message count {count}")
    messages: list[tuple[int, str]] = []
    for _ in range(count):
        start = position
        text, position = _read_string(raw, position)
        messages.append((start, text))
    return messages, position


def scan_records(raw: bytes) -> list[dict[str, Any]]:
    """Locate every landmark record in the object, validating each field."""
    records: list[dict[str, Any]] = []
    position = 0
    while position + 12 <= len(raw):
        name_length = struct.unpack_from("<i", raw, position)[0]
        if 0 <= name_length <= 120 and position + 4 + name_length <= len(raw):
            try:
                name = raw[position + 4 : position + 4 + name_length].decode("utf-8")
            except UnicodeDecodeError:
                name = None
            if name is not None and _printable(name):
                after_name = _align4(position + 4 + name_length)
                if (
                    after_name + 40 <= len(raw)
                    and struct.unpack_from("<i", raw, after_name)[0] == 36
                ):
                    guid = raw[after_name + 4 : after_name + 40].decode(
                        "utf-8", "ignore"
                    )
                    if _GUID.match(guid):
                        label_start = after_name + 40
                        label_length = struct.unpack_from("<i", raw, label_start)[0]
                        if (
                            0 <= label_length <= 200
                            and label_start + 4 + label_length <= len(raw)
                        ):
                            try:
                                label = raw[
                                    label_start + 4 : label_start + 4 + label_length
                                ].decode("utf-8")
                            except UnicodeDecodeError:
                                label = None
                            if (
                                label is not None
                                and _printable(label)
                                and (name.strip() or label.strip())
                                and (_has_letter(name) or _has_letter(label))
                            ):
                                record = _scan_fields(
                                    raw, position, name, guid, label_start, label
                                )
                                if record is not None:
                                    records.append(record)
        position += 4
    return records


def _scan_fields(
    raw: bytes,
    name_start: int,
    name: str,
    guid: str,
    label_start: int,
    label: str,
) -> dict[str, Any] | None:
    fields_start = _align4(label_start + 4 + len(label.encode("utf-8")))
    if fields_start + 25 > len(raw):
        return None
    label_type, record_type = struct.unpack_from("<ii", raw, fields_start)
    x, y = struct.unpack_from("<2f", raw, fields_start + 8)
    export_id, setting_id = struct.unpack_from("<ii", raw, fields_start + 16)
    major = raw[fields_start + 24]
    if not (
        0 <= label_type <= 20
        and 0 <= record_type <= 40
        and math.isfinite(x)
        and math.isfinite(y)
        and abs(x) < 100000
        and abs(y) < 100000
        and 0 <= export_id
        and 0 <= setting_id
        and major in (0, 1)
    ):
        return None

    description_start = _align4(fields_start + 25)
    try:
        description, after_description = _read_string(raw, description_start)
        warp_to, after_warp = _read_string(raw, after_description)
    except (UnicodeDecodeError, ValueError):
        return None
    if not _printable(description) or not _printable(warp_to):
        return None
    if after_warp + 4 > len(raw):
        return None
    icon = struct.unpack_from("<i", raw, after_warp)[0]
    if not 0 <= icon <= 100:
        return None
    return {
        "name_start": name_start,
        "name": name,
        "guid": guid,
        "label_start": label_start,
        "label": label,
        "description_start": description_start,
        "description": description,
        # ``WarpTo`` is a logic value used by PlayerController.WarpGate. It is
        # not translated as display text, but it must be kept in sync with the
        # translated RegionData.Name or region changes fail with NRE.
        "warp_start": after_description,
        "warp_to": warp_to,
    }


def iter_scenedata_objects(env: Any) -> Iterator[tuple[Any, bytes]]:
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            script = core._script_full_name(obj)
        except Exception:
            continue
        if script.endswith("SceneData"):
            yield obj, obj.get_raw_data()


def iter_entries(assets_path: Path | str) -> Iterator[dict[str, Any]]:
    """Yield translation entries for all ``SceneData`` display strings."""
    import UnityPy

    env = UnityPy.load(str(assets_path))
    try:
        for obj, raw in iter_scenedata_objects(env):
            level = f"SceneData#{obj.path_id}"
            try:
                messages, _ = parse_header(raw)
            except Exception:
                messages = []
            for index, (start, text) in enumerate(messages):
                if not _has_letter(text):
                    continue
                yield _entry(
                    f"scenedata:{level}.EntranceMessages[{index}]",
                    f"{level}.EntranceMessages[{index}]",
                    text,
                )
            for index, record in enumerate(scan_records(raw)):
                if record["label"].strip():
                    yield _entry(
                        f"scenedata:{level}.Record[{index}].Label",
                        f"{level}.Record[{index}].Label ({record['guid']})",
                        record["label"],
                    )
                if record["description"].strip():
                    yield _entry(
                        f"scenedata:{level}.Record[{index}].Description",
                        f"{level}.Record[{index}].Description ({record['guid']})",
                        record["description"],
                    )
    finally:
        core.close_unity_env(env)


def _entry(key: str, ctx: str, text: str) -> dict[str, Any]:
    return {
        "key": key,
        "db": "scenedata",
        "ctx": ctx,
        "en": text,
        "hash": core.sha256_text(text),
        "sig": core.signature(text),
    }


def _replace(raw: bytes, replacements: list[tuple[int, int, str]]) -> bytes | None:
    """Rewrite length-prefixed strings, last span first."""
    replacements = sorted(replacements, key=lambda item: item[0], reverse=True)
    output = raw
    previous_start = len(raw) + 1
    for start, end, value in replacements:
        if end > previous_start:
            return None  # overlapping spans: refuse to touch the object
        output = output[:start] + _string_bytes(value) + output[end:]
        previous_start = start
    return output


def _region_aliases(
    env: Any,
    translations: Mapping[str, Mapping[str, Any]],
) -> dict[str, str]:
    """Map region names used in game logic to the visible ``RegionData.Name``.

    ``PlayerController.WarpGate`` compares ``RegionData.Name`` with
    ``SceneData.WarpTo`` and with the ``[MOVE_TO_REGION],<name>`` exotic effect.
    Once the visible region names are translated, those logic values must use
    the same form or the lookup returns null and the game hangs on the loading
    screen.

    The map contains the source-name alias and, when a region is already
    translated, the canonical English alias as well. That keeps the patcher
    idempotent when it is run against a previously patched file.
    """
    aliases: dict[str, str] = {}
    visible: set[str] = set()
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            full_name = core._script_full_name(obj)
        except Exception:
            continue
        if not full_name.endswith("RegionData"):
            continue
        try:
            tree = obj.read_typetree()
        except Exception:
            continue
        source = tree.get("Name")
        key = f"ui:RegionData#{obj.path_id}.Name"
        entry = translations.get(key)
        unit = entry.get("uk") if entry else None
        if isinstance(source, str) and source.strip():
            if isinstance(unit, str) and unit.strip():
                aliases[source] = unit
                visible.add(unit)
            elif source.strip():
                visible.add(source)
    for english, ukrainian in core.canon_name_map().items():
        if ukrainian in visible and english not in aliases:
            aliases[english] = ukrainian
    return aliases


def apply_to_env(
    env: Any,
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
    region_aliases: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Patch chart labels/descriptions in an already loaded asset environment."""
    report: dict[str, Any] = {
        "applied": 0,
        "unchanged": 0,
        "skipped": 0,
        "missing": 0,
        "stale": [],
        "invalid": [],
        "seen": set(),
        "objects": 0,
    }
    if region_aliases is None:
        region_aliases = _region_aliases(env, translations)
    for obj, raw in iter_scenedata_objects(env):
        level = f"SceneData#{obj.path_id}"
        replacements: list[tuple[int, int, str]] = []
        expected: dict[str, str] = {}
        messages, _ = parse_header(raw)

        for index, (start, source) in enumerate(messages):
            key = f"scenedata:{level}.EntranceMessages[{index}]"
            report["seen"].add(key)
            entry = translations.get(key)
            if entry is None:
                report["missing"] += 1
                continue
            unit = entry.get("uk")
            if not isinstance(unit, str) or not unit.strip():
                report["skipped"] += 1
                continue
            if not force and entry.get("hash") and entry["hash"] != core.sha256_text(source):
                report["stale"].append(key)
                continue
            ok, reason = core.validate_translation(source, unit, entry.get("sig"))
            if not ok:
                report["invalid"].append({"key": key, "reason": reason})
                continue
            if unit != source:
                replacements.append((start, _align4(start + 4 + len(source.encode("utf-8"))), unit))
                expected[key] = unit

        for index, record in enumerate(scan_records(raw)):
            for field, suffix in (("label", "Label"), ("description", "Description")):
                if not record[field].strip():
                    continue
                key = f"scenedata:{level}.Record[{index}].{suffix}"
                report["seen"].add(key)
                entry = translations.get(key)
                if entry is None:
                    report["missing"] += 1
                    continue
                unit = entry.get("uk")
                if not isinstance(unit, str) or not unit.strip():
                    report["skipped"] += 1
                    continue
                source = record[field]
                if not force and entry.get("hash") and entry["hash"] != core.sha256_text(source):
                    report["stale"].append(key)
                    continue
                ok, reason = core.validate_translation(source, unit, entry.get("sig"))
                if not ok:
                    report["invalid"].append({"key": key, "reason": reason})
                    continue
                if unit == source:
                    continue
                start = record[f"{field}_start"]
                end = _align4(start + 4 + len(source.encode("utf-8")))
                replacements.append((start, end, unit))
                expected[key] = unit

            warp_to = record.get("warp_to")
            if isinstance(warp_to, str) and warp_to in region_aliases:
                alias = region_aliases[warp_to]
                start = record["warp_start"]
                end = _align4(start + 4 + len(warp_to.encode("utf-8")))
                replacements.append((start, end, alias))
                expected[f"scenedata:{level}.Record[{index}].WarpTo"] = alias

        if not replacements:
            continue
        patched = _replace(raw, replacements)
        if patched is None:
            report["invalid"].append({"key": level, "reason": "overlapping string spans"})
            continue
        if not _verify_patched(patched, raw, expected):
            report["invalid"].append({"key": level, "reason": "post-patch validation failed"})
            continue
        obj.set_raw_data(patched)
        report["objects"] += 1
        report["applied"] += len(replacements)
    return report


def _verify_patched(patched: bytes, original: bytes, expected: dict[str, str]) -> bool:
    """Re-scan the patched object and confirm structure and replacements."""
    try:
        before = scan_records(original)
        after = scan_records(patched)
    except Exception:
        return False
    if len(before) != len(after):
        return False
    for old, new in zip(before, after):
        if old["guid"] != new["guid"] or old["name"] != new["name"]:
            return False
        if old["label"] != new["label"] and new["label"] not in expected.values():
            return False
        if old["warp_to"] != new["warp_to"] and new["warp_to"] not in expected.values():
            return False
    return True
