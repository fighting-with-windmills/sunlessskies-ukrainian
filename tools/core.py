"""Shared core for the Sunless Skies Ukrainian localization.

The module deliberately keeps the proprietary game data out of the repository.
It reads the player's own ``resources.assets`` and writes only derived JSONL /
CSV files, or a patched copy of that same user-owned file.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter, OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, MutableMapping, Sequence

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import skies_tool as st  # noqa: E402  (local module)

# TextAsset name (without .bytes) -> root schema name.
TEXT_DB_ROOTS: dict[str, str] = {
    Path(filename).stem: root for filename, root in st.FILE_TO_ROOT_TYPE.items()
}
TEXT_ASSET_NAMES = frozenset(TEXT_DB_ROOTS)
RESOURCES_ASSET = "resources.assets"
# These files are loaded only so that UnityPy can resolve MonoScript / PPtr data
# while reading the TMP font assets from resources.assets.
DEPENDENCY_ASSETS = ("sharedassets0.assets", "globalgamemanagers.assets")

MARKUP_TAG_RE = re.compile(r"<[^>]+>")
PLACEHOLDER_RE = re.compile(
    r"\[(?:qvd|dir):[^\]]+\]|\[COMPLETE\]|\[ALWAYS\]"
)
JSON_START_CHARS = ("{", "[")


# ---------------------------------------------------------------------------
# Paths and game layout


def find_data_dir(game_dir: Path | str) -> Path:
    """Return the ``*_Data`` directory for a Sunless Skies installation."""
    game_dir = Path(game_dir)
    candidates = sorted(game_dir.glob("*_Data"))
    for candidate in candidates:
        if (candidate / RESOURCES_ASSET).is_file():
            return candidate
    raise FileNotFoundError(
        f"Could not find a '*_Data' directory with {RESOURCES_ASSET} in {game_dir}"
    )


def find_assets_path(game_dir: Path | str) -> Path:
    return find_data_dir(game_dir) / RESOURCES_ASSET


def find_managed_dir(game_dir: Path | str) -> Path:
    return find_data_dir(game_dir) / "Managed"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# UnityPy helpers


def _script_full_name(obj: Any) -> str:
    head = obj.parse_monobehaviour_head()
    script = head.m_Script.deref_parse_as_object()
    if script.m_Namespace:
        return f"{script.m_Namespace}.{script.m_ClassName}"
    return script.m_ClassName


def _pptr_name(pptr: Any) -> str | None:
    try:
        if not pptr or pptr.m_PathID == 0:
            return None
        return getattr(pptr.deref_parse_as_object(), "m_Name", None)
    except Exception:
        return None


def load_text_assets(assets_path: Path | str) -> dict[str, bytes]:
    """Read the nine translated TextAssets directly from resources.assets."""
    import UnityPy

    env = UnityPy.load(str(assets_path))
    result: dict[str, bytes] = {}
    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        data = obj.read()
        name = str(data.m_Name)
        if name not in TEXT_ASSET_NAMES:
            continue
        script = data.m_Script
        raw = script.encode("utf-8", "surrogateescape") if isinstance(script, str) else bytes(script)
        result[name] = raw
    missing = TEXT_ASSET_NAMES - set(result)
    if missing:
        raise RuntimeError(f"TextAssets not found in {assets_path}: {', '.join(sorted(missing))}")
    return result


def close_unity_env(env: Any) -> None:
    """Close file handles kept open by UnityPy (needed before replacing files on Windows)."""
    for file in getattr(env, "files", {}).values():
        reader = getattr(file, "reader", None)
        stream = getattr(reader, "stream", None)
        close = getattr(stream, "close", None)
        if close:
            try:
                close()
            except Exception:
                pass


def load_unity_env(assets_path: Path | str, data_dir: Path | str | None = None):
    """Load resources.assets plus the dependencies needed to parse TMP fonts."""
    import UnityPy
    from UnityPy.helpers.TypeTreeGenerator import TypeTreeGenerator

    assets_path = Path(assets_path)
    if data_dir is None:
        data_dir = assets_path.parent
    data_dir = Path(data_dir)
    files = [str(assets_path)]
    for name in DEPENDENCY_ASSETS:
        candidate = data_dir / name
        if candidate.is_file():
            files.append(str(candidate))

    env = UnityPy.load(*files)
    resfile = next(
        (f for name, f in env.files.items() if Path(name).name == RESOURCES_ASSET),
        None,
    )
    if resfile is None:
        raise RuntimeError(f"{assets_path} was not loaded by UnityPy")

    managed = data_dir / "Managed"
    if managed.is_dir():
        generator = TypeTreeGenerator(resfile.unity_version)
        generator.load_local_dll_folder(str(managed))
        env.typetree_generator = generator
    return env, resfile


# ---------------------------------------------------------------------------
# Binary database parsing


def parse_db(raw: bytes, db: str) -> list[dict[str, Any]]:
    root = TEXT_DB_ROOTS[db]
    reader = st.CSharpBinaryReader(raw)
    count = reader.read_int32()
    items = [st.deserialize_object(reader, root) for _ in range(count)]
    if reader.pos != len(raw):
        raise ValueError(f"{db}: parsed {reader.pos} of {len(raw)} bytes")
    return items


def serialize_db(items: Sequence[Mapping[str, Any]], db: str) -> bytes:
    root = TEXT_DB_ROOTS[db]
    writer = st.CSharpBinaryWriter()
    writer.write_int32(len(items))
    for item in items:
        st.serialize_object(writer, item, root)
    return writer.get_bytes()


# ---------------------------------------------------------------------------
# Stable keys and translatable fields


def _object_segment(obj: Mapping[str, Any]) -> str:
    object_id = obj.get("Id")
    if object_id is not None:
        return f"{obj['__type__']}#{object_id}"
    return str(obj["__type__"])


def _list_item_segment(field: str, index: int, item: Any) -> str:
    if isinstance(item, Mapping) and item.get("Id") is not None:
        return f"{field}[{item['__type__']}#{item['Id']}]"
    return f"{field}[{index}]"


def walk_translatable(
    obj: Any,
    db: str,
    prefix: Sequence[str],
    callback: Callable[[MutableMapping[str, Any], str, str, str], None],
) -> None:
    """Walk one root object and call *callback* for every translatable string.

    The key is stable for a given game build and includes the full parent path,
    so repeated inlined objects such as a shared ``Deck#15083`` do not collide.
    """
    if not isinstance(obj, MutableMapping) or "__type__" not in obj:
        return
    type_name = obj["__type__"]
    here = list(prefix) + [_object_segment(obj)]
    for field, field_type in st.SCHEMAS[type_name]:
        value = obj.get(field)
        if value is None:
            continue
        if field_type == "str" and field in st.TRANSLATABLE_FIELDS:
            if isinstance(value, str) and value.strip():
                key = f"{db}:" + ".".join(here + [field])
                callback(obj, field, key, value)
        elif field_type.startswith("obj:"):
            walk_translatable(value, db, here + [field], callback)
        elif field_type.startswith("list:") and field_type != "list:int32":
            for index, item in enumerate(value):
                walk_translatable(
                    item,
                    db,
                    here + [_list_item_segment(field, index, item)],
                    callback,
                )


# ---------------------------------------------------------------------------
# Signatures and validation


def _leaf_strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _leaf_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _leaf_strings(item)


def _json_shape(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            "type": "object",
            "items": {str(k): _json_shape(v) for k, v in value.items()},
        }
    if isinstance(value, (list, tuple)):
        return {"type": "array", "items": [_json_shape(v) for v in value]}
    if isinstance(value, str):
        return {"type": "string"}
    if isinstance(value, bool):
        return {"type": "bool"}
    if isinstance(value, (int, float)):
        return {"type": "number"}
    if value is None:
        return {"type": "null"}
    return {"type": type(value).__name__}


def _parse_json_if_possible(text: str) -> tuple[bool, Any]:
    stripped = text.lstrip()
    if not stripped.startswith(JSON_START_CHARS):
        return False, None
    try:
        return True, json.loads(text)
    except (ValueError, TypeError):
        return False, None


def _markup_tokens(text: str) -> tuple[list[str], list[str]]:
    return (
        MARKUP_TAG_RE.findall(text),
        PLACEHOLDER_RE.findall(text),
    )


def signature(value: str) -> dict[str, Any]:
    """Return a compact, non-English signature used to validate translations."""
    is_json, parsed = _parse_json_if_possible(value)
    if is_json and isinstance(parsed, (dict, list)):
        tags: list[str] = []
        placeholders: list[str] = []
        for leaf in _leaf_strings(parsed):
            leaf_tags, leaf_placeholders = _markup_tokens(leaf)
            tags.extend(leaf_tags)
            placeholders.extend(leaf_placeholders)
        return {
            "kind": "json",
            "shape": _json_shape(parsed),
            "tags": sorted(tags),
            "placeholders": sorted(placeholders),
        }

    tags, placeholders = _markup_tokens(value)
    return {
        "kind": "text",
        "tags": sorted(tags),
        "placeholders": sorted(placeholders),
    }


def _validate_json_value(source: Any, translation: Any, path: str = "") -> str | None:
    if isinstance(source, Mapping):
        if not isinstance(translation, Mapping):
            return f"{path or '<root>'}: expected JSON object"
        source_keys = list(source.keys())
        translation_keys = list(translation.keys())
        if source_keys != translation_keys:
            return f"{path or '<root>'}: JSON keys differ"
        for key in source_keys:
            problem = _validate_json_value(source[key], translation[key], f"{path}.{key}".strip("."))
            if problem:
                return problem
        return None
    if isinstance(source, list):
        if not isinstance(translation, list):
            return f"{path or '<root>'}: expected JSON array"
        if len(source) != len(translation):
            return f"{path or '<root>'}: JSON array length differs"
        for index, (src, dst) in enumerate(zip(source, translation)):
            problem = _validate_json_value(src, dst, f"{path}[{index}]")
            if problem:
                return problem
        return None
    if isinstance(source, str):
        if not isinstance(translation, str):
            return f"{path or '<root>'}: expected JSON string"
        return _validate_text(source, translation, path)
    if type(source) is not type(translation) and not (
        isinstance(source, (int, float)) and isinstance(translation, (int, float))
    ):
        return f"{path or '<root>'}: JSON scalar type differs"
    return None


def _validate_text(source: str, translation: str, path: str = "") -> str | None:
    if not translation.strip():
        # Empty source leaves (JSON dictionaries often have "0": "") stay empty.
        if not source.strip():
            return None
        return f"{path or '<root>'}: empty translation"
    if "\x00" in translation:
        return f"{path or '<root>'}: NUL character"
    src_tags, src_placeholders = _markup_tokens(source)
    dst_tags, dst_placeholders = _markup_tokens(translation)
    if Counter(src_tags) != Counter(dst_tags):
        missing = Counter(src_tags) - Counter(dst_tags)
        extra = Counter(dst_tags) - Counter(src_tags)
        return f"{path or '<root>'}: markup mismatch (missing={dict(missing)}, extra={dict(extra)})"
    if Counter(src_placeholders) != Counter(dst_placeholders):
        missing = Counter(src_placeholders) - Counter(dst_placeholders)
        extra = Counter(dst_placeholders) - Counter(src_placeholders)
        return f"{path or '<root>'}: placeholder mismatch (missing={dict(missing)}, extra={dict(extra)})"
    return None


def validate_translation(source: str, translation: str, expected_signature: Mapping[str, Any] | None = None) -> tuple[bool, str | None]:
    """Validate one translation against its English source.

    Returns ``(ok, reason)``. The optional signature is checked as well so a
    stale translation file cannot silently pass after the English text changes.
    """
    if expected_signature is not None and expected_signature != signature(source):
        return False, "signature does not match the current English source"

    is_json, parsed_source = _parse_json_if_possible(source)
    if is_json and isinstance(parsed_source, (dict, list)):
        is_translation_json, parsed_translation = _parse_json_if_possible(translation)
        if not is_translation_json:
            return False, "source is JSON but translation is not valid JSON"
        problem = _validate_json_value(parsed_source, parsed_translation)
        if problem:
            return False, problem
        return True, None
    problem = _validate_text(source, translation)
    return (problem is None), problem


# ---------------------------------------------------------------------------
# Extract / apply


def _has_letters(text: str) -> bool:
    return any(ch.isalpha() for ch in text)


def iter_entries(text_assets: Mapping[str, bytes]) -> Iterator[dict[str, Any]]:
    """Yield one JSON-serialisable entry per translatable field occurrence."""
    for db in sorted(text_assets):
        items = parse_db(text_assets[db], db)
        for item in items:
            def callback(obj: MutableMapping[str, Any], field: str, key: str, source: str) -> None:
                if not _has_letters(source):
                    return
                yield_data.append(
                    {
                        "key": key,
                        "db": db,
                        "ctx": key.split(":", 1)[-1],
                        "en": source,
                        "hash": sha256_text(source),
                        "sig": signature(source),
                    }
                )

            yield_data: list[dict[str, Any]] = []
            walk_translatable(item, db, [], callback)
            yield from yield_data


def load_translations(directory: Path | str) -> dict[str, dict[str, Any]]:
    """Load ``*.jsonl`` translation files keyed by their stable key."""
    directory = Path(directory)
    translations: dict[str, dict[str, Any]] = {}
    duplicates: list[str] = []
    if not directory.is_dir():
        return translations
    for path in sorted(directory.glob("*.jsonl")):
        with open(path, "r", encoding="utf-8") as f:
            for line_number, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
                key = entry.get("key")
                if not isinstance(key, str) or not key:
                    raise ValueError(f"{path}:{line_number}: missing key")
                if key in translations:
                    duplicates.append(key)
                translations[key] = entry
    if duplicates:
        raise ValueError(f"duplicate translation keys: {', '.join(duplicates[:5])}")
    return translations


def apply_translations_to_items(
    items: Sequence[MutableMapping[str, Any]],
    db: str,
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Apply translations in-place and return a report."""
    report: dict[str, Any] = {
        "applied": 0,
        "unchanged": 0,
        "skipped": 0,
        "missing": 0,
        "stale": [],
        "invalid": [],
        "seen": set(),
    }

    for item in items:
        def callback(obj: MutableMapping[str, Any], field: str, key: str, source: str) -> None:
            report["seen"].add(key)
            entry = translations.get(key)
            if entry is None:
                report["missing"] += 1
                return
            translation = entry.get("uk", entry.get("translation"))
            if not isinstance(translation, str) or not translation.strip():
                report["skipped"] += 1
                return
            if translation == source:
                report["unchanged"] += 1
                return
            if not force and entry.get("hash") and entry["hash"] != sha256_text(source):
                report["stale"].append(key)
                return
            expected_signature = entry.get("sig")
            ok, reason = validate_translation(source, translation, expected_signature)
            if not ok:
                report["invalid"].append({"key": key, "reason": reason})
                return
            obj[field] = translation
            report["applied"] += 1

        walk_translatable(item, db, [], callback)

    return report


def apply_translations_to_assets(
    text_assets: Mapping[str, bytes],
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
) -> tuple[dict[str, bytes], dict[str, Any]]:
    """Return patched TextAsset bytes and a per-database report."""
    output: dict[str, bytes] = {}
    reports: dict[str, Any] = {}
    all_seen: set[str] = set()
    for db in sorted(text_assets):
        items = parse_db(text_assets[db], db)
        report = apply_translations_to_items(items, db, translations, force=force)
        all_seen.update(report.pop("seen"))
        if report["applied"]:
            new_raw = serialize_db(items, db)
            # Fail closed: a changed database must still parse completely.
            parse_db(new_raw, db)
            output[db] = new_raw
        else:
            output[db] = text_assets[db]
        reports[db] = report
    reports["_seen_keys"] = sorted(all_seen)
    reports["_unused_translation_keys"] = sorted(set(translations) - all_seen)
    return output, reports


# ---------------------------------------------------------------------------
# Static UI text (TextMeshPro / legacy UGUI components in resources.assets)

UI_TEXT_TYPES = frozenset({"TextMeshProUGUI", "TextMeshPro", "Text"})


def _ui_text_field(data: Any) -> str | None:
    """Return the serialized text field name for a UI component, if any."""
    for field in ("m_text", "m_Text"):
        if isinstance(getattr(data, field, None), str):
            return field
    return None


def _iter_ui_objects(env: Any):
    """Yield ``(object, type name, field name, text)`` for static UI labels."""
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            data = obj.read(check_read=False)
        except Exception:
            continue
        node = getattr(data, "__node__", None)
        type_name = getattr(node, "m_Type", "")
        if type_name not in UI_TEXT_TYPES:
            continue
        field = _ui_text_field(data)
        if field is None:
            continue
        text = getattr(data, field)
        if not _has_letters(text):
            continue
        yield obj, type_name, field, text


def iter_ui_entries(assets_path: Path | str) -> Iterator[dict[str, Any]]:
    """Yield translation entries for static UI labels in an assets file."""
    env, _ = load_unity_env(assets_path)
    try:
        for obj, type_name, field, text in _iter_ui_objects(env):
            key = f"ui:{type_name}#{obj.path_id}.{field}"
            yield {
                "key": key,
                "db": "ui",
                "ctx": f"{type_name}#{obj.path_id}.{field}",
                "en": text,
                "hash": sha256_text(text),
                "sig": signature(text),
            }
    finally:
        close_unity_env(env)


def apply_ui_translations(
    env: Any,
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Apply translations to static UI labels in an already loaded environment."""
    report: dict[str, Any] = {
        "applied": 0,
        "unchanged": 0,
        "skipped": 0,
        "missing": 0,
        "stale": [],
        "invalid": [],
        "seen": set(),
    }

    for obj, type_name, field, source in _iter_ui_objects(env):
        key = f"ui:{type_name}#{obj.path_id}.{field}"
        report["seen"].add(key)
        entry = translations.get(key)
        if entry is None:
            report["missing"] += 1
            continue
        translation = entry.get("uk", entry.get("translation"))
        if not isinstance(translation, str) or not translation.strip():
            report["skipped"] += 1
            continue
        if translation == source:
            report["unchanged"] += 1
            continue
        if not force and entry.get("hash") and entry["hash"] != sha256_text(source):
            report["stale"].append(key)
            continue
        ok, reason = validate_translation(source, translation, entry.get("sig"))
        if not ok:
            report["invalid"].append({"key": key, "reason": reason})
            continue
        tree = obj.read_typetree()
        tree[field] = translation
        obj.save_typetree(tree)
        report["applied"] += 1

    return report


# ---------------------------------------------------------------------------
# Code strings (Assembly-CSharp.dll user-string heap)

MANAGED_DLL = "Assembly-CSharp.dll"
CODE_DB = "code"

# Literals that are scene names, prefab paths or asset names, not display text.
# Translating them breaks scene loading / resource lookups.
CODE_PROTECTED_STRINGS = frozenset(
    {
        "Title Screen",
        "CharacterCreation",
        "Init Game",
        # Resources.Load / FromScriptableObjectResource targets
        "Configuration/Skyless Configuration",
        "Content/",
        "Credits/Backers",
        "FailbetterIcons/avatar_default2",
        "FailbetterIcons/avatar_default2.png",
        "Prefabs/Agents/LootDiscovery",
        "Prefabs/InitGame/Rewired Initializer",
        "Prefabs/Player/Locomotives/",
        "Prefabs/Player/PlayerController",
        "Prefabs/UI/Views/Chart/ChartLandmarkObject",
        "Prefabs/UI/Views/Chart/ChartSceneObject",
        "Prefabs/UI/Views/Chart/SceneRegion",
        "Prefabs/UI/Views/Generic/InteractionPrompt",
        "Prefabs/UI/Views/Generic/Tooltip",
        "Prefabs/UI/Views/HUD/wrath crescent",
        "Equipment/TierColors",
    }
)
CODE_PROTECTED_RE = re.compile(
    r"^(?:Prefabs|Resources|Assets|Hidden|Packages|Credits|Configuration|FailbetterIcons|Sprites)/"
    r"|^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
    r"|^[\w.-]+\.(?:json|txt|bytes|assets|dll|exe|xml|png)$"
)
CODE_PROTECTED_ALLOW = frozenset({"Keyboard/Mouse", "On/Off", "Yes/No"})
CODE_PROTECTED_CTX_RE = re.compile(r"VesselNames\.\.cctor|VesselNames\.cctor")


def is_protected_code_string(text: str) -> bool:
    if text in CODE_PROTECTED_ALLOW:
        return False
    return text in CODE_PROTECTED_STRINGS or bool(CODE_PROTECTED_RE.match(text))


def is_protected_code_context(ctx: str | None) -> bool:
    return bool(ctx and CODE_PROTECTED_CTX_RE.search(ctx))


def find_managed_dll(game_dir: Path | str) -> Path:
    return find_managed_dir(game_dir) / MANAGED_DLL


def code_key(text: str) -> str:
    """Stable key for a C# string literal.

    The same literal is stored only once in the #US heap, so a content hash is
    both unique and more stable across game builds than a heap offset.
    """
    return f"{CODE_DB}:{sha256_text(text)[:16]}"


def iter_code_entries(dll_path: Path | str) -> Iterator[dict[str, Any]]:
    """Yield translation entries for every string literal used by the game code."""
    from tools import managed

    assembly = managed.Assembly.from_path(dll_path)
    for item in assembly.strings:
        if not _has_letters(item.text):
            continue
        yield {
            "key": code_key(item.text),
            "db": CODE_DB,
            "ctx": item.context,
            "en": item.text,
            "hash": sha256_text(item.text),
            "sig": signature(item.text),
        }


def apply_code_translations(
    dll_bytes: bytes,
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
) -> tuple[bytes | None, dict[str, Any]]:
    """Translate C# string literals in an *unpatched* Assembly-CSharp.dll."""
    from tools import managed

    assembly = managed.Assembly(dll_bytes)
    report: dict[str, Any] = {
        "applied": 0,
        "unchanged": 0,
        "skipped": 0,
        "missing": 0,
        "stale": [],
        "invalid": [],
        "seen": set(),
    }
    replacements: dict[str, str] = {}
    for item in assembly.strings:
        key = code_key(item.text)
        report["seen"].add(key)
        entry = translations.get(key)
        if entry is None:
            report["missing"] += 1
            continue
        translation = entry.get("uk", entry.get("translation"))
        if not isinstance(translation, str) or not translation.strip():
            report["skipped"] += 1
            continue
        if translation == item.text:
            report["unchanged"] += 1
            continue
        if not force and entry.get("hash") and entry["hash"] != sha256_text(item.text):
            report["stale"].append(key)
            continue
        ok, reason = validate_translation(item.text, translation, entry.get("sig"))
        if not ok:
            report["invalid"].append({"key": key, "reason": reason})
            continue
        replacements[item.text] = translation
        report["applied"] += 1

    patched = assembly.patch(replacements) if replacements else None
    return patched, report


# ---------------------------------------------------------------------------
# TMP font fallback patching


FONT_FALLBACKS: dict[str, str] = {
    # TMP font asset -> Cyrillic-capable fallback from the same game.
    "EBGaramond-Bold SDF": "Vollkorn-Bold SDF",
    "EBGaramond-Medium SDF": "Vollkorn-SemiBold SDF",
    "EBGaramond-Regular SDF": "Vollkorn-Regular SDF",
    "EBGaramond-SemiBold SDF": "Vollkorn-SemiBold SDF",
    "LibreBaskerville-Bold SDF": "Vollkorn-Bold SDF",
    "LibreBaskerville-Italic SDF": "Vollkorn-Italic SDF",
    "LibreBaskerville-Regular SDF": "Vollkorn-Regular SDF",
    "Lusitana-Bold SDF": "Vollkorn-Bold SDF",
    "Lusitana-Regular SDF": "Vollkorn-Regular SDF",
    "CrimsonText-Regular SDF": "Vollkorn-Regular SDF",
    "Vollkorn-Regular SDF hyphens": "Vollkorn-Regular SDF",
    "Vollkorn-SemiBoldItalic SDF UI": "Vollkorn-Italic SDF",
}
GLOBAL_FONT_FALLBACK = "Vollkorn-Regular SDF"


def _file_id_for(resfile: Any, filename: str) -> int | None:
    for index, external in enumerate(getattr(resfile, "externals", []), start=1):
        path = getattr(external, "path", None) or getattr(external, "name", None)
        if path and str(path).replace("\\", "/").endswith(filename):
            return index
    return None


def patch_font_fallbacks(env: Any, resfile: Any) -> dict[str, Any]:
    """Add Cyrillic fallbacks to TMP font assets in resources.assets.

    Only ``m_FallbackFontAssetTable`` / ``TMP_Settings.m_fallbackFontAssets``
    are changed. No atlas or .resS data is touched.
    """
    from UnityPy.classes.PPtr import PPtr

    font_objects: dict[str, tuple[Any, Any]] = {}
    text_objects: list[Any] = []
    settings_obj: Any | None = None
    settings_data: Any | None = None

    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            full_name = _script_full_name(obj)
        except Exception:
            continue
        if full_name == "TMPro.TMP_FontAsset":
            data = obj.read()
            font_objects[str(data.m_Name)] = (obj, data)
        elif full_name == "TMPro.TMP_Settings":
            settings_obj = obj
            settings_data = obj.read()
        elif full_name in ("TMPro.TextMeshProUGUI", "TMPro.TextMeshPro"):
            text_objects.append(obj)

    # Reuse already-serialised PPtrs where possible; this keeps m_FileID exactly
    # as the game expects for cross-file references.
    pptrs: dict[str, Any] = {}
    for obj in text_objects:
        try:
            data = obj.read()
            name = _pptr_name(getattr(data, "m_fontAsset", None))
            if name and name not in pptrs:
                pptrs[name] = data.m_fontAsset
        except Exception:
            continue

    def local_pptr(name: str) -> Any | None:
        if name in pptrs:
            return pptrs[name]
        target = font_objects.get(name)
        if target is None:
            return None
        obj, _ = target
        pptr = PPtr(m_FileID=0, m_PathID=obj.path_id, assetsfile=resfile)
        pptrs[name] = pptr
        return pptr

    changes: list[str] = []
    missing_targets: list[str] = []
    missing_fallbacks: list[str] = []

    for target_name, fallback_name in FONT_FALLBACKS.items():
        target = font_objects.get(target_name)
        if target is None:
            missing_targets.append(target_name)
            continue
        fallback = local_pptr(fallback_name)
        if fallback is None:
            missing_fallbacks.append(fallback_name)
            continue
        obj, data = target
        existing = [_pptr_name(p) for p in data.m_FallbackFontAssetTable]
        if fallback_name in existing:
            continue
        data.m_FallbackFontAssetTable.append(fallback)
        obj.save_typetree(data)
        changes.append(f"{target_name} -> {fallback_name}")

    if settings_obj is not None and settings_data is not None:
        fallback = local_pptr(GLOBAL_FONT_FALLBACK)
        if fallback is not None:
            existing = [_pptr_name(p) for p in settings_data.m_fallbackFontAssets]
            if GLOBAL_FONT_FALLBACK not in existing:
                settings_data.m_fallbackFontAssets.append(fallback)
                settings_obj.save_typetree(settings_data)
                changes.append(f"TMP_Settings -> {GLOBAL_FONT_FALLBACK}")

    return {
        "changes": changes,
        "missing_targets": missing_targets,
        "missing_fallbacks": missing_fallbacks,
    }


# ---------------------------------------------------------------------------
# Whole-file patching


def set_text_assets(
    env: Any,
    patched: Mapping[str, bytes],
    original: Mapping[str, bytes],
) -> int:
    """Replace TextAsset payloads inside an already loaded UnityPy env."""
    changed = 0
    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        data = obj.read()
        name = str(data.m_Name)
        if name not in patched or name not in original:
            continue
        if patched[name] == original[name]:
            continue
        data.m_Script = patched[name].decode("utf-8", "surrogateescape")
        data.save()
        changed += 1
    return changed


def write_bytes_atomic(path: Path | str, data: bytes) -> None:
    """Write *data* next to *path* and swap it in, tolerating Windows locks.

    ``os.replace`` is atomic, so readers never see a half-written file. Windows
    sometimes refuses the replace for a moment (antivirus, indexer), so retry
    briefly instead of falling back to a non-atomic copy.
    """
    import os
    import shutil
    import time

    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.15 * (attempt + 1))
    try:
        shutil.copyfile(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def patch_assets(
    assets_path: Path | str,
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
    font_fallbacks: bool = True,
    source_path: Path | str | None = None,
    data_dir: Path | str | None = None,
) -> tuple[bytes | None, dict[str, Any], dict[str, Any]]:
    """Build the patched ``resources.assets`` bytes without writing anything.

    ``source_path`` lets the caller build from the pristine backup while the
    file in the game folder is already patched; ``data_dir`` points at the game
    ``*_Data`` folder so UnityPy can still resolve TMP fonts.

    Returns ``(patched_bytes, text_report, font_report)``. ``patched_bytes`` is
    ``None`` when nothing would change, so callers can skip the write entirely.
    """
    assets_path = Path(assets_path)
    source_path = Path(source_path) if source_path is not None else assets_path
    data_dir = Path(data_dir) if data_dir is not None else assets_path.parent
    original = load_text_assets(source_path)
    patched, reports = apply_translations_to_assets(original, translations, force=force)
    seen_keys = set(reports.pop("_seen_keys", []))

    env, resfile = load_unity_env(source_path, data_dir)
    try:
        changed = set_text_assets(env, patched, original)
        ui_report = apply_ui_translations(env, translations, force=force)
        seen_keys.update(ui_report.pop("seen"))
        reports["ui"] = ui_report
        reports["_unused_translation_keys"] = sorted(set(translations) - seen_keys)
        font_report = (
            patch_font_fallbacks(env, resfile)
            if font_fallbacks
            else {"changes": [], "missing_targets": [], "missing_fallbacks": []}
        )
        data = (
            resfile.save()
            if (changed or ui_report["applied"] or font_report["changes"])
            else None
        )
    finally:
        close_unity_env(env)

    return data, reports, font_report


def patch_game(
    game_dir: Path | str,
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
    font_fallbacks: bool = True,
) -> dict[str, Any]:
    """Patch both resources.assets and the code strings in Assembly-CSharp.dll.

    Reads only; nothing is written. The returned dict holds the status of each
    file, the patched bytes (``None`` when unchanged) and the reports.
    """
    game_dir = Path(game_dir)
    assets = find_assets_path(game_dir)
    backup_dir = backup_dir_for(game_dir)
    result: dict[str, Any] = {"assets_path": assets, "backup_dir": backup_dir}

    assets_current = assets.read_bytes()
    assets_status = backup_status(backup_dir, assets_current)
    if assets_status == "mismatch" and not force:
        raise RuntimeError(
            "resources.assets does not match the saved backup or the last patched "
            "file. The game was probably updated or another mod changed it. "
            "Restore the backup first, or use --force to treat the current file "
            "as a clean original."
        )
    assets_patched, reports, font_report = patch_assets(
        assets,
        translations,
        force=force,
        font_fallbacks=font_fallbacks,
        source_path=(
            backup_dir / RESOURCES_ASSET if assets_status == "patched" else None
        ),
        data_dir=assets.parent,
    )
    if assets_patched is not None and assets_patched == assets_current:
        assets_patched = None
    result.update(
        assets_current=assets_current,
        assets_status=assets_status,
        assets_patched=assets_patched,
        text_reports=reports,
        font_report=font_report,
    )

    dll = find_managed_dll(game_dir)
    if dll.is_file():
        dll_current = dll.read_bytes()
        dll_status = managed_status(backup_dir, dll_current)
        if dll_status == "mismatch" and not force:
            raise RuntimeError(
                f"Managed/{MANAGED_DLL} does not match the saved backup or the last "
                "patched file. The game was probably updated. Restore the backup "
                "first, or use --force to treat the current file as a clean original."
            )
        source = (
            managed_backup_path(backup_dir).read_bytes()
            if dll_status == "patched"
            else dll_current
        )
        dll_patched, code_report = apply_code_translations(
            source, translations, force=force
        )
        code_seen = code_report.pop("seen", set())
        reports["_unused_translation_keys"] = sorted(
            set(reports.get("_unused_translation_keys", [])) - code_seen
        )
        result.update(
            dll_path=dll,
            dll_current=dll_current,
            dll_status=dll_status,
            dll_patched=dll_patched,
            code_report=code_report,
        )
    else:
        result.update(dll_path=None, dll_patched=None, code_report=None)
    return result


# ---------------------------------------------------------------------------
# Backups


BACKUP_DIR_NAME = "_uk_backup"


def backup_dir_for(game_dir: Path | str) -> Path:
    return Path(game_dir) / BACKUP_DIR_NAME


def read_manifest(backup_dir: Path | str) -> dict[str, Any]:
    path = Path(backup_dir) / "manifest.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_manifest(backup_dir: Path | str, manifest: Mapping[str, Any]) -> None:
    path = Path(backup_dir) / "manifest.json"
    path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def backup_status(backup_dir: Path | str, current_bytes: bytes) -> str:
    """Classify the current install relative to the saved backup.

    ``none``     -- no backup yet (clean first install)
    ``clean``    -- current file is the backed-up original
    ``patched``  -- current file is our own previous patch
    ``mismatch`` -- something else changed the file (game update, other mod)
    """
    backup_dir = Path(backup_dir)
    backup_assets = backup_dir / RESOURCES_ASSET
    if not backup_assets.is_file():
        return "none"
    manifest = read_manifest(backup_dir)
    current_hash = sha256_bytes(current_bytes)
    if current_hash == sha256_file(backup_assets):
        return "clean"
    if manifest.get("patched_sha256") == current_hash:
        return "patched"
    return "mismatch"


def prepare_backup(
    backup_dir: Path | str,
    current_bytes: bytes,
    *,
    force: bool = False,
) -> tuple[Path, str]:
    """Keep the pre-install ``resources.assets`` and return ``(path, status)``."""
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_assets = backup_dir / RESOURCES_ASSET
    status = backup_status(backup_dir, current_bytes)
    current_hash = sha256_bytes(current_bytes)
    manifest = read_manifest(backup_dir)

    if status == "mismatch":
        if not force:
            raise RuntimeError(
                "resources.assets does not match the saved backup or the last patched "
                "file. The game was probably updated or another mod changed it. "
                "Restore the backup first, or use --force to treat the current file "
                "as a clean original."
            )
        backup_assets.write_bytes(current_bytes)
        manifest = {
            "tool": "sunless-skies-ukrainian",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "assets_sha256": current_hash,
            "files": {RESOURCES_ASSET: current_hash},
        }

    if not backup_assets.is_file():
        backup_assets.write_bytes(current_bytes)
        manifest = {
            "tool": "sunless-skies-ukrainian",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "assets_sha256": current_hash,
            "files": {RESOURCES_ASSET: current_hash},
        }

    manifest.setdefault("tool", "sunless-skies-ukrainian")
    manifest.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    manifest.setdefault("assets_sha256", sha256_file(backup_assets))
    _write_manifest(backup_dir, manifest)
    return backup_assets, status


def mark_patched(backup_dir: Path | str, patched_bytes: bytes) -> None:
    manifest = read_manifest(backup_dir)
    manifest["patched_sha256"] = sha256_bytes(patched_bytes)
    manifest["installed_at"] = datetime.now(timezone.utc).isoformat()
    files_patched = dict(manifest.get("files_patched") or {})
    files_patched[RESOURCES_ASSET] = manifest["patched_sha256"]
    manifest["files_patched"] = files_patched
    _write_manifest(backup_dir, manifest)


# -- Assembly-CSharp.dll ----------------------------------------------------


def managed_backup_path(backup_dir: Path | str) -> Path:
    return Path(backup_dir) / MANAGED_DLL


def managed_status(backup_dir: Path | str, current_bytes: bytes) -> str:
    """Classify the current DLL relative to the saved backup (same values as assets)."""
    backup = managed_backup_path(backup_dir)
    if not backup.is_file():
        return "none"
    manifest = read_manifest(backup_dir)
    current_hash = sha256_bytes(current_bytes)
    if current_hash == sha256_file(backup):
        return "clean"
    if manifest.get("dll_patched_sha256") == current_hash:
        return "patched"
    return "mismatch"


def prepare_managed_backup(
    backup_dir: Path | str,
    current_bytes: bytes,
    *,
    force: bool = False,
) -> tuple[Path, str]:
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = managed_backup_path(backup_dir)
    status = managed_status(backup_dir, current_bytes)
    manifest = read_manifest(backup_dir)
    current_hash = sha256_bytes(current_bytes)

    if status == "mismatch":
        if not force:
            raise RuntimeError(
                f"Managed/{MANAGED_DLL} does not match the saved backup or the last "
                "patched file. The game was probably updated. Restore the backup "
                "first, or use --force to treat the current file as a clean original."
            )
        backup.write_bytes(current_bytes)
        manifest["dll_sha256"] = current_hash
    elif status == "none":
        backup.write_bytes(current_bytes)
        manifest["dll_sha256"] = current_hash

    manifest.setdefault("tool", "sunless-skies-ukrainian")
    files = dict(manifest.get("files") or {})
    files[MANAGED_DLL] = manifest.get("dll_sha256", sha256_file(backup))
    manifest["files"] = files
    _write_manifest(backup_dir, manifest)
    return backup, status


def mark_managed_patched(backup_dir: Path | str, patched_bytes: bytes) -> None:
    manifest = read_manifest(backup_dir)
    digest = sha256_bytes(patched_bytes)
    manifest["dll_patched_sha256"] = digest
    manifest["dll_installed_at"] = datetime.now(timezone.utc).isoformat()
    files_patched = dict(manifest.get("files_patched") or {})
    files_patched[MANAGED_DLL] = digest
    manifest["files_patched"] = files_patched
    _write_manifest(backup_dir, manifest)


# ---------------------------------------------------------------------------
# JSONL / CSV IO


def write_jsonl(path: Path | str, entries: Iterable[Mapping[str, Any]]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")))
            f.write("\n")
            count += 1
    return count


def write_skeleton_jsonl(
    path: Path | str, entries: Iterable[Mapping[str, Any]]
) -> tuple[int, int]:
    """Write empty translation skeletons, keeping existing ``uk`` for unchanged keys.

    Re-extracting after a game update must not silently discard translator work.
    A translation is carried over only when the key and the source hash still
    match; changed source text comes back empty and shows up as stale in
    ``tools/verify.py``.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, dict[str, Any]] = {}
    if path.is_file():
        for old in read_jsonl(path):
            key = old.get("key")
            if isinstance(key, str):
                existing[key] = old

    count = 0
    kept = 0
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for entry in entries:
            uk = ""
            old = existing.get(entry["key"])
            if (
                old is not None
                and old.get("hash") == entry["hash"]
                and isinstance(old.get("uk"), str)
                and old["uk"].strip()
            ):
                uk = old["uk"]
                kept += 1
            skeleton = {
                "key": entry["key"],
                "hash": entry["hash"],
                "sig": entry["sig"],
                "uk": uk,
            }
            f.write(json.dumps(skeleton, ensure_ascii=False, separators=(",", ":")))
            f.write("\n")
            count += 1
    return count, kept


def read_jsonl(path: Path | str) -> list[dict[str, Any]]:
    path = Path(path)
    entries: list[dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for line_number, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
    return entries
