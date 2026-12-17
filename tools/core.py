"""Shared core for the Sunless Skies Ukrainian localization.

The module deliberately keeps the proprietary game data out of the repository.
It reads the player's own ``resources.assets`` and writes only derived JSONL /
CSV files, or a patched copy of that same user-owned file.
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
import sys
from collections import Counter, OrderedDict
from datetime import datetime, timezone
from functools import lru_cache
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
# Opening cinematic payload lives in resources.resource.
OPENING_VIDEO_NAME = "Opening Sequence"
OPENING_VIDEO_BACKUP = "opening_video.m4v"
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


def object_raw_data(obj: Any) -> bytes:
    """Return an object's current bytes, including earlier in-memory edits.

    ``ObjectReader.get_raw_data`` always re-reads the original file, so it
    silently discards changes made by ``set_raw_data``/``save_typetree``.
    """
    data = getattr(obj, "data", None)
    return data if data is not None else obj.get_raw_data()


def read_typetree_current(obj: Any) -> dict[str, Any]:
    """Read a typetree from the object's current in-memory bytes."""
    data = getattr(obj, "data", None)
    if data is None:
        return obj.read_typetree()
    from UnityPy.streams import EndianBinaryReader

    old_reader = obj.reader
    old_start = obj.byte_start
    old_size = obj.byte_size
    obj.reader = EndianBinaryReader(data, endian=old_reader.endian)
    obj.byte_start = 0
    obj.byte_size = len(data)
    try:
        return obj.read_typetree()
    finally:
        obj.reader = old_reader
        obj.byte_start = old_start
        obj.byte_size = old_size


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
    # External references are resolved relative to the real game folder even
    # when the file being patched is a pristine copy in the backup directory.
    env.path = str(data_dir)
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


def load_scene_env(scene_path: Path | str, data_dir: Path | str | None = None):
    """Load a ``level*`` scene and resolve its externals from *data_dir*."""
    import UnityPy
    from UnityPy.helpers.TypeTreeGenerator import TypeTreeGenerator

    scene_path = Path(scene_path)
    data_dir = Path(data_dir) if data_dir is not None else scene_path.parent
    env = UnityPy.load(str(scene_path))
    env.path = str(data_dir)
    scene_file = next(
        (f for name, f in env.files.items() if Path(name).name == scene_path.name),
        None,
    )
    if scene_file is None:
        raise RuntimeError(f"{scene_path} was not loaded by UnityPy")

    managed = data_dir / "Managed"
    if managed.is_dir():
        generator = TypeTreeGenerator(scene_file.unity_version)
        generator.load_local_dll_folder(str(managed))
        env.typetree_generator = generator
    return env, scene_file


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
            if field_type == "str" and _allow_empty_translatable(type_name, field, obj):
                value = ""
            else:
                continue
        if field_type == "str" and field in st.TRANSLATABLE_FIELDS:
            # Deck names are logic keys, not display text. EventRepository
            # selects autofire root events with `x.Deck.Name == "Always"`;
            # translating that name silently disables every Always-deck event.
            if (type_name, field) in DATA_LOGIC_PATHS:
                continue
            if isinstance(value, str) and (
                value.strip() or _allow_empty_translatable(type_name, field, obj)
            ):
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
                if not _has_letters(source) and field != "PluralName":
                    return
                if field == "Tag" and source not in UI_QUALITY_TAGS:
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
            if field == "Tag" and source not in UI_QUALITY_TAGS:
                return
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


def canon_name_map() -> dict[str, str]:
    """Load ``docs/names.tsv`` for logic strings that embed proper names."""
    path = ROOT_DIR / "docs" / "names.tsv"
    if not path.is_file():
        return {}
    result: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0].strip() and parts[1].strip():
            result[parts[0].strip()] = parts[1].strip()
    return result


# ``ChartController.ReturnRegionPosition`` positions chart region objects by
# matching ``RegionData.Name``.  The same literals are also used by
# ``ReturnPositionWithRegionOffset`` and ``PlayerController.WarpGate``, where
# the English enum/region name is still required.  Only the chart-position
# method gets the translated value.
CHART_REGION_CONTEXT = "ChartController.ReturnRegionPosition"
WARP_GATE_CONTEXT = "PlayerController.WarpGate"
CHART_REGION_CONTEXTS = (CHART_REGION_CONTEXT, WARP_GATE_CONTEXT)
CHART_REGION_ALIASES = {
    "Albion": "Albion",
    "Eleutheria": "Eleutheria",
    "Blue Kingdom": "The Blue Kingdom",
}

# ``BazaarPresenter.Initialize`` builds the refresh notice from several
# fragments.  The same "prospects" literal is also a data-repository slug, so
# translating it globally would break loading; override it only here.
BAZAAR_REFRESH_CONTEXT = "BazaarPresenter.Initialize"
BAZAAR_REFRESH_REPLACEMENTS = {
    "New ": "нові ",
    "prospects": "перспективи",
    "bargains": "оказії",
    " available in ": " будуть доступні за ",
}

# English indefinite articles are wrong before Ukrainian quality names
# ("a лопата").  These literals are only used by QualityQuantityExtensions,
# so replace them with empty strings in that method.
QUALITY_ARTICLE_CONTEXT = "QualityQuantityExtensions.GetIndefiniteArticle"
CODE_EMPTY_CONTEXTS = {
    ("a ", QUALITY_ARTICLE_CONTEXT): "",
    ("an ", QUALITY_ARTICLE_CONTEXT): "",
}


def code_empty_replacements() -> dict[tuple[str, str], str]:
    """Return context-specific literals that must become empty strings."""
    return dict(CODE_EMPTY_CONTEXTS)


def code_context_replacements(
    translations: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[tuple[str, str], str]:
    """Return context-specific ``ldstr`` replacements for the chart layout."""
    names = canon_name_map()
    active: set[str] | None = None
    if translations:
        active = set()
        for key, entry in translations.items():
            if key.startswith("ui:RegionData#") and key.endswith(".Name"):
                translated = entry.get("uk")
                if isinstance(translated, str) and translated.strip():
                    active.add(translated.strip())
    replacements: dict[tuple[str, str], str] = {}
    for literal, canonical in CHART_REGION_ALIASES.items():
        translated = names.get(canonical)
        if not translated or translated == literal:
            continue
        if active is not None and translated not in active:
            continue
        for context in CHART_REGION_CONTEXTS:
            replacements[(literal, context)] = translated
    for literal, translated in BAZAAR_REFRESH_REPLACEMENTS.items():
        replacements[(literal, BAZAAR_REFRESH_CONTEXT)] = translated
    return replacements


def apply_move_region_aliases(
    items: Sequence[Mapping[str, Any]],
    aliases: Mapping[str, str],
) -> int:
    """Keep ``[MOVE_TO_REGION],<name>`` logic effects in sync with UI names.

    Exotic effects are not display text: they are executed by
    ``ExoticEffectService`` and passed to ``PlayerController.Warp``. When the
    region's visible name is translated, this argument must be translated too,
    otherwise ``WarpGate`` cannot find the destination region.
    """
    prefix = "[MOVE_TO_REGION],"
    changed = 0

    def walk(node: Any) -> None:
        nonlocal changed
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, str) and value.startswith(prefix):
                    name = value[len(prefix) :].strip()
                    if name in aliases:
                        node[key] = prefix + aliases[name]
                        changed += 1
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for item in items:
        walk(item)
    return changed


def apply_translations_to_assets(
    text_assets: Mapping[str, bytes],
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
    region_aliases: Mapping[str, str] | None = None,
) -> tuple[dict[str, bytes], dict[str, Any]]:
    """Return patched TextAsset bytes and a per-database report."""
    output: dict[str, bytes] = {}
    reports: dict[str, Any] = {}
    all_seen: set[str] = set()
    aliases = region_aliases if region_aliases is not None else {}
    for db in sorted(text_assets):
        items = parse_db(text_assets[db], db)
        report = apply_translations_to_items(items, db, translations, force=force)
        all_seen.update(report.pop("seen"))
        logic_aliases = apply_move_region_aliases(items, aliases)
        report["logic_aliases"] = logic_aliases
        if report["applied"] or logic_aliases:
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
# Rewired's control-mapper prefab stores its labels as serialized string fields,
# not as TMP components; they must be patched field by field.
UI_FIELD_TYPES = frozenset({"Rewired.UI.ControlMapper.LanguageData"})
# A few presenters keep their text in a serialized List<string> at the end of
# the MonoBehaviour instead of a TMP component.
UI_STRING_LIST_FIELDS = {
    "Skyless.Assets.Code.Skyless.UI.Presenters.Loading.BasicLoadingScreenPresenter": "LoadingPageTips",
}
# The difficulty menu stores six parallel string arrays directly on the
# presenter instead of TMP components. Their typetree is not readable, so the
# arrays are parsed from the serialized bytes.
DIFFICULTY_TYPE = (
    "Skyless.Assets.Code.Skyless.UI.Presenters.Generic.DifficultyMenuPresenter"
)
DIFFICULTY_ARRAY_FIELDS = (
    "ProjectileSpeedDifficulties",
    "ProjectileSpeedCopy",
    "SurvivalDifficulties",
    "SurvivalCopy",
    "AimingAssistanceDifficulties",
    "AimingAssistanceCopy",
)
DIFFICULTY_ARRAY_OFFSET = 120
# Rewired's Input Manager keeps both the identifier (`_name`, used by
# GetAxis("Move Horizontal") in code) and a display-only descriptive name.
# Only the descriptive fields may be translated.
_INPUT_MANAGER_FIELDS = re.compile(
    r"^_userData\.(?:"
    r"actions\[\d+\]\.(?:_descriptiveName|_positiveDescriptiveName|_negativeDescriptiveName)"
    r"|actionCategories\[\d+\]\._descriptiveName"
    r"|mapCategories\[\d+\]\._descriptiveName"
    r"|(?:joystick|keyboard|mouse|customController)Layouts\[\d+\]\._descriptiveName"
    r")$"
)
UI_TREE_FIELDS = {
    "Rewired.InputManager": _INPUT_MANAGER_FIELDS,
    # Region names shown in the chart header and stored in save metadata.
    "Skyless.Assets.Code.Skyless.Game.Procedural_Generation.Classes.RegionData": re.compile(
        r"^Name$"
    ),
    # Tutorial pop-ups (e.g. "The Hold") keep their title and body in plain
    # serialized fields rather than TMP components.
    "Skyless.Assets.Code.Skyless.Game.Data.Tutorial": re.compile(
        r"^(?:Header|Description)$"
    ),
    # Ship names shown as world labels. The values are serialized on the
    # Configuration asset and override the C# defaults.
    "Skyless.Assets.Code.Skyless.Game.Config.Configuration": re.compile(
        r"^(?:StartingVesselName|DiscoveryVesselName)$"
    ),
    # Interaction-prompt verbs on the procedural discovery prefabs. The same
    # field is patched in placed level* objects by the scene extractor, but
    # the prefabs themselves live in resources.assets and drive the prompt
    # shown next to unexplored discoveries.
    "Skyless.Assets.Code.Skyless.Game.Procedural_Generation.SceneBehaviourScripts.DiscoveryBehaviour": re.compile(
        r"^InteractVerb$"
    ),
}
# ``Quality.Tag`` is shown verbatim as a group heading in the status screens,
# so only the headings players actually see are extracted. The remaining tags
# are internal markers (and a few are compared by name in code).
UI_QUALITY_TAGS = frozenset(
    {
        "Your Train",
        "Your Soul",
        "Reputations",
        "Events",
        "Affiliations",
        "Loot",
        "Enemy Loot",
        # Possessions/Inventory category headings (Category.Curiosity). These
        # are displayed verbatim by PossessionsController; the code literals
        # used to pin the first groups are translated in the code corpus too.
        "Academe",
        "Bohemia",
        "Establishment",
        "Villainy",
        "Passenger",
        "Lodgings",
        "Favour",
        "Opening Narrative",
        "Port Reports",
        "Reach: Port Avon",
        "Reach: Traitor's Wood",
        "Albion: The Floating Parliament",
        "Blue Kingdom",
        "Blue Kingdom: Forge of Souls",
        "Blue Kingdom: The White Well",
        "Blue Kingdom: Death's Door",
        "Blue Kingdom: Sky Barnet",
        "Eleutheria: House of Rods and Chains",
        "Ambition: The Martyr-King's Cup",
        "Discovery: Wells",
        "Officer: Incautious Driver",
        "Reach: Lustrum",
        "Reach: Leadbeater and Stainrod",
        "Reach: Polmear and Plenty's",
        "Albion: Most Serene Mausoleum",
        "Correspondence Sigils – Once Lost, Now Found",
        "Miscellaneous:",
        "BUFFS AND DEBUFFS",
        "Terror",
    }
)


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


def _iter_ui_field_objects(env: Any):
    """Yield ``(object, type name, field name, text)`` for serialized UI fields."""
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            full_name = _script_full_name(obj)
        except Exception:
            continue
        type_name = full_name.rsplit(".", 1)[-1]
        if full_name not in UI_FIELD_TYPES:
            continue
        try:
            tree = obj.read_typetree()
        except Exception:
            continue
        for field, value in tree.items():
            if isinstance(value, str) and _has_letters(value):
                yield obj, type_name, field, value


def _parse_serialized_string_list(raw: bytes) -> tuple[int, list[str]] | None:
    """Find a serialized ``List<string>`` that ends exactly at the object end.

    Unity stores it as ``int32 count`` followed by length-prefixed, 4-byte
    aligned UTF-8 strings. The list is the last serialized field on
    ``BasicLoadingScreenPresenter``, so requiring the parse to consume the
    whole object avoids false matches among the PPtrs before it.
    """
    for start in range(32, min(len(raw), 4096)):
        count = struct.unpack_from("<i", raw, start)[0]
        if not 0 < count <= 200:
            continue
        offset = start + 4
        values: list[str] = []
        ok = True
        for _ in range(count):
            if offset + 4 > len(raw):
                ok = False
                break
            length = struct.unpack_from("<i", raw, offset)[0]
            if not 0 <= length <= 20000 or offset + 4 + length > len(raw):
                ok = False
                break
            try:
                value = raw[offset + 4 : offset + 4 + length].decode("utf-8")
            except UnicodeDecodeError:
                ok = False
                break
            if any(ord(char) < 9 for char in value):
                ok = False
                break
            values.append(value)
            offset = (offset + 4 + length + 3) & ~3
        if ok and offset == len(raw) and any(_has_letters(v) for v in values):
            return start, values
    return None


def _iter_ui_string_list_objects(env: Any):
    """Yield ``(object, type name, field, index, text)`` for list-based labels."""
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            full_name = _script_full_name(obj)
        except Exception:
            continue
        field = UI_STRING_LIST_FIELDS.get(full_name)
        if field is None:
            continue
        try:
            parsed = _parse_serialized_string_list(obj.get_raw_data())
        except Exception:
            continue
        if parsed is None:
            continue
        type_name = full_name.rsplit(".", 1)[-1]
        _, values = parsed
        for index, text in enumerate(values):
            if _has_letters(text):
                yield obj, type_name, field, index, text


def _parse_difficulty_arrays(
    raw: bytes,
) -> tuple[int, dict[str, list[str]], int] | None:
    """Parse the six serialized string arrays on ``DifficultyMenuPresenter``."""
    offset = DIFFICULTY_ARRAY_OFFSET
    result: dict[str, list[str]] = {}
    for field in DIFFICULTY_ARRAY_FIELDS:
        if offset + 4 > len(raw):
            return None
        count = struct.unpack_from("<i", raw, offset)[0]
        offset += 4
        if not 0 <= count <= 100:
            return None
        values: list[str] = []
        for _ in range(count):
            if offset + 4 > len(raw):
                return None
            length = struct.unpack_from("<i", raw, offset)[0]
            offset += 4
            if not 0 <= length <= 20000 or offset + length > len(raw):
                return None
            try:
                value = raw[offset : offset + length].decode("utf-8")
            except UnicodeDecodeError:
                return None
            values.append(value)
            offset = (offset + length + 3) & ~3
        result[field] = values
    return DIFFICULTY_ARRAY_OFFSET, result, offset


def _iter_difficulty_arrays(env: Any):
    """Yield ``(object, type name, field, index, text)`` for difficulty values."""
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            full_name = _script_full_name(obj)
        except Exception:
            continue
        if full_name != DIFFICULTY_TYPE:
            continue
        try:
            parsed = _parse_difficulty_arrays(obj.get_raw_data())
        except Exception:
            continue
        if parsed is None:
            continue
        _, arrays, _ = parsed
        type_name = full_name.rsplit(".", 1)[-1]
        for field, values in arrays.items():
            for index, text in enumerate(values):
                if _has_letters(text):
                    yield obj, type_name, field, index, text


_PATH_TOKEN = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def _set_tree_value(tree: Any, path: str, value: str) -> None:
    """Set a nested value using a path such as ``a.b[2].c``."""
    parts: list[Any] = []
    for match in _PATH_TOKEN.finditer(path):
        parts.append(int(match.group(2)) if match.group(2) is not None else match.group(1))
    current = tree
    for part in parts[:-1]:
        current = current[part]
    current[parts[-1]] = value


def _iter_ui_tree_objects(env: Any):
    """Yield display-only strings nested in selected MonoBehaviour typetrees."""
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            full_name = _script_full_name(obj)
        except Exception:
            continue
        pattern = UI_TREE_FIELDS.get(full_name)
        if pattern is None:
            continue
        type_name = full_name.rsplit(".", 1)[-1]
        try:
            tree = obj.read_typetree()
        except Exception:
            continue

        def walk(node: Any, path: str = ""):
            if isinstance(node, dict):
                for key, value in node.items():
                    child = f"{path}.{key}" if path else key
                    if isinstance(value, str):
                        if pattern.match(child) and _has_letters(value):
                            yield child, value
                    else:
                        yield from walk(value, child)
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    child = f"{path}[{index}]"
                    if isinstance(value, str):
                        if pattern.match(child) and _has_letters(value):
                            yield child, value
                    else:
                        yield from walk(value, child)

        for path, text in walk(tree):
            yield obj, type_name, path, text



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
        for obj, type_name, field, text in _iter_ui_field_objects(env):
            key = f"ui:{type_name}#{obj.path_id}.{field}"
            yield {
                "key": key,
                "db": "ui",
                "ctx": f"{type_name}#{obj.path_id}.{field}",
                "en": text,
                "hash": sha256_text(text),
                "sig": signature(text),
            }
        for obj, type_name, field, index, text in _iter_ui_string_list_objects(env):
            key = f"ui:{type_name}#{obj.path_id}.{field}[{index}]"
            yield {
                "key": key,
                "db": "ui",
                "ctx": f"{type_name}#{obj.path_id}.{field}[{index}]",
                "en": text,
                "hash": sha256_text(text),
                "sig": signature(text),
            }
        for obj, type_name, path, text in _iter_ui_tree_objects(env):
            key = f"ui:{type_name}#{obj.path_id}.{path}"
            yield {
                "key": key,
                "db": "ui",
                "ctx": f"{type_name}#{obj.path_id}.{path}",
                "en": text,
                "hash": sha256_text(text),
                "sig": signature(text),
            }
        for obj, type_name, field, index, text in _iter_difficulty_arrays(env):
            key = f"ui:{type_name}#{obj.path_id}.{field}[{index}]"
            yield {
                "key": key,
                "db": "ui",
                "ctx": f"{type_name}#{obj.path_id}.{field}[{index}]",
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

    # Several translated fields can live on the same MonoBehaviour. Reading and
    # saving the typetree once per field would make each save overwrite the
    # previous one (the read is cached), so collect the whole object's updates
    # and write them in a single pass.
    field_updates: dict[tuple[str, int], tuple[Any, dict[str, str]]] = {}
    for obj, type_name, field, source in _iter_ui_field_objects(env):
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
        asset_name = Path(getattr(obj.assets_file, "name", "")).name
        _, updates = field_updates.setdefault(
            (asset_name, obj.path_id), (obj, {})
        )
        updates[field] = translation

    for obj, updates in field_updates.values():
        tree = obj.read_typetree()
        tree.update(updates)
        obj.save_typetree(tree)
        report["applied"] += len(updates)

    list_updates: dict[tuple[str, int], tuple[Any, str, dict[int, str]]] = {}
    for obj, type_name, field, index, source in _iter_ui_string_list_objects(env):
        key = f"ui:{type_name}#{obj.path_id}.{field}[{index}]"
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
        asset_name = Path(getattr(obj.assets_file, "name", "")).name
        _, _, values = list_updates.setdefault(
            (asset_name, obj.path_id), (obj, field, {})
        )
        values[index] = translation

    for obj, _field, updates in list_updates.values():
        raw = obj.get_raw_data()
        parsed = _parse_serialized_string_list(raw)
        if parsed is None:
            continue
        start, values = parsed
        for index, translation in updates.items():
            if index < len(values):
                values[index] = translation
        buffer = struct.pack("<i", len(values))
        for value in values:
            encoded = value.encode("utf-8")
            buffer += struct.pack("<i", len(encoded)) + encoded
            buffer += b"\x00" * ((4 - len(encoded) % 4) % 4)
        obj.set_raw_data(raw[:start] + buffer)
        report["applied"] += len(updates)

    tree_updates: dict[tuple[str, int], tuple[Any, dict[str, str]]] = {}
    for obj, type_name, path, source in _iter_ui_tree_objects(env):
        key = f"ui:{type_name}#{obj.path_id}.{path}"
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
        asset_name = Path(getattr(obj.assets_file, "name", "")).name
        _, updates = tree_updates.setdefault(
            (asset_name, obj.path_id), (obj, {})
        )
        updates[path] = translation

    for obj, updates in tree_updates.values():
        tree = obj.read_typetree()
        for path, translation in updates.items():
            _set_tree_value(tree, path, translation)
        obj.save_typetree(tree)
        report["applied"] += len(updates)

    array_updates: dict[
        tuple[str, int], tuple[Any, dict[str, dict[int, str]]]
    ] = {}
    for obj, type_name, field, index, source in _iter_difficulty_arrays(env):
        key = f"ui:{type_name}#{obj.path_id}.{field}[{index}]"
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
        asset_name = Path(getattr(obj.assets_file, "name", "")).name
        _, fields = array_updates.setdefault(
            (asset_name, obj.path_id), (obj, {})
        )
        fields.setdefault(field, {})[index] = translation

    for obj, fields in array_updates.values():
        raw = obj.get_raw_data()
        parsed = _parse_difficulty_arrays(raw)
        if parsed is None:
            continue
        start, arrays, end = parsed
        for field, values in fields.items():
            target = arrays.get(field)
            if target is None:
                continue
            for index, translation in values.items():
                if index < len(target):
                    target[index] = translation
        buffer = b""
        for field in DIFFICULTY_ARRAY_FIELDS:
            values = arrays[field]
            buffer += struct.pack("<i", len(values))
            for value in values:
                encoded = value.encode("utf-8")
                buffer += struct.pack("<i", len(encoded)) + encoded
                buffer += b"\x00" * ((4 - len(encoded) % 4) % 4)
        obj.set_raw_data(raw[:start] + buffer + raw[end:])
        report["applied"] += sum(len(values) for values in fields.values())

    return report


# ---------------------------------------------------------------------------
# Scene text (level* files)

SCENE_TMP_TYPES = {
    "TMPro.TextMeshProUGUI": "m_text",
    "TMPro.TextMeshPro": "m_text",
    "UnityEngine.UI.Text": "m_Text",
}
SCENE_DISCOVERY_TYPE = (
    "Skyless.Assets.Code.Skyless.Game.Procedural_Generation."
    "SceneBehaviourScripts.DiscoveryBehaviour"
)
SCENE_DISCOVERY_FIELDS = ("LandmarkName", "LandmarkDescription", "InteractVerb")
# PortBehaviour stores the bazaar intro in the level scene, not in the text
# databases. ``BazaarController`` appends its own translated copy to it.
SCENE_PORT_FIELDS = ("BazaarTitle", "BazaarCopyText")


def find_scene_files(game_dir: Path | str) -> list[Path]:
    """Return the numbered ``level*`` scene files in play order."""
    data_dir = find_data_dir(game_dir)
    scenes = [
        path
        for path in data_dir.glob("level*")
        if path.is_file() and path.name[5:].isdigit()
    ]
    return sorted(scenes, key=lambda path: int(path.name[5:]))


def _iter_scene_objects(env: Any):
    """Yield ``(object, type name, path, text)`` for display text in a scene."""
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            full_name = _script_full_name(obj)
        except Exception:
            continue
        type_name = full_name.rsplit(".", 1)[-1]
        field = SCENE_TMP_TYPES.get(full_name)
        if field is not None:
            try:
                tree = obj.read_typetree()
            except Exception:
                continue
            text = tree.get(field)
            if isinstance(text, str) and _has_letters(text):
                yield obj, type_name, field, text
            continue
        try:
            tree = obj.read_typetree()
        except Exception:
            continue
        for name in SCENE_DISCOVERY_FIELDS + SCENE_PORT_FIELDS:
            text = tree.get(name)
            if isinstance(text, str) and _has_letters(text):
                yield obj, type_name, name, text
        replacement = tree.get("MessageReplacement")
        if isinstance(replacement, Mapping):
            for collection_index, collection in enumerate(
                replacement.get("MessageCollection") or []
            ):
                if not isinstance(collection, Mapping):
                    continue
                for message_index, data in enumerate(collection.get("MessageData") or []):
                    if not isinstance(data, Mapping):
                        continue
                    text = data.get("Message")
                    if isinstance(text, str) and _has_letters(text):
                        yield (
                            obj,
                            type_name,
                            "MessageReplacement.MessageCollection"
                            f"[{collection_index}].MessageData[{message_index}].Message",
                            text,
                        )
        for index, entry in enumerate(tree.get("AwardQualities") or []):
            if not isinstance(entry, dict):
                continue
            text = entry.get("AmbientMessage")
            if isinstance(text, str) and _has_letters(text):
                yield obj, type_name, f"AwardQualities[{index}].AmbientMessage", text


def iter_scene_entries(
    scene_path: Path | str, data_dir: Path | str | None = None
) -> Iterator[dict[str, Any]]:
    """Yield translation entries for one ``level*`` scene file."""
    scene_path = Path(scene_path)
    level = scene_path.stem
    env, _ = load_scene_env(scene_path, data_dir)
    try:
        for obj, type_name, path, text in _iter_scene_objects(env):
            key = f"scenes:{level}:{type_name}#{obj.path_id}.{path}"
            yield {
                "key": key,
                "db": "scenes",
                "ctx": f"{level}:{type_name}#{obj.path_id}.{path}",
                "en": text,
                "hash": sha256_text(text),
                "sig": signature(text),
            }
    finally:
        close_unity_env(env)


def apply_scene_translations(
    env: Any,
    level: str,
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Apply translations to display text in an already loaded scene."""
    report: dict[str, Any] = {
        "applied": 0,
        "unchanged": 0,
        "skipped": 0,
        "missing": 0,
        "stale": [],
        "invalid": [],
        "seen": set(),
    }
    updates: dict[int, tuple[Any, dict[str, str]]] = {}
    for obj, type_name, path, source in _iter_scene_objects(env):
        key = f"scenes:{level}:{type_name}#{obj.path_id}.{path}"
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
        _, values = updates.setdefault(obj.path_id, (obj, {}))
        values[path] = translation

    for obj, values in updates.values():
        tree = obj.read_typetree()
        for path, translation in values.items():
            _set_tree_value(tree, path, translation)
        obj.save_typetree(tree)
        report["applied"] += len(values)
    return report


def patch_scene(
    scene_path: Path | str,
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
    source_path: Path | str | None = None,
    data_dir: Path | str | None = None,
) -> tuple[bytes | None, dict[str, Any]]:
    """Build patched bytes for one scene without writing anything."""
    scene_path = Path(scene_path)
    source_path = Path(source_path) if source_path is not None else scene_path
    env, scene_file = load_scene_env(source_path, data_dir or scene_path.parent)
    try:
        report = apply_scene_translations(
            env, scene_path.stem, translations, force=force
        )
        from tools import asset_messages

        verb_report = asset_messages.apply_discovery_verbs(env)
        report["verbs"] = verb_report
        report["applied"] += verb_report["applied"]
        data = scene_file.save() if report["applied"] else None
    finally:
        close_unity_env(env)
    return data, report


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

# Literals used as identifiers in comparisons, dictionary keys, layers, tags,
# Rewired maps or transform lookups. Translating them breaks game logic.
CODE_LOGIC_STRINGS = frozenset({
    "Albion", "Background", "Blue Kingdom", "Chart",
    "Default", "Done", "Dropdown List", "Eleutheria",
    "Facets", "Fog", "Hard Surface", "Heirloom",
    "Hierloom", "Icon", "Martyr-King's",
    "Medium Surface", "Platform", "Prospect Opportunities",
    "Reuse", "Smuggling", "Soft Surface", "The Blue Kingdom",
    "The Martyr-King's Cup", "The Truth", "UI", "Version", "clay",
})

# Game-data fields that are identifiers, not display text. The walker must
# never translate them. EventRepository compares Deck.Name == "Always" to
# select autofire root events; translating it disables every Always-deck event.
DATA_LOGIC_PATHS = frozenset({
    ("Deck", "Name"),
})

# Normally empty source strings are skipped.  ``Quality.PluralName`` is an
# exception: English often relies on its inflector fallback, while Ukrainian
# needs an explicit plural form for Quality.Pluralize().
EMPTY_TRANSLATABLE_PATHS = frozenset({
    ("Quality", "PluralName"),
})


def _allow_empty_translatable(
    type_name: str, field: str, obj: Mapping[str, Any]
) -> bool:
    if (type_name, field) not in EMPTY_TRANSLATABLE_PATHS:
        return False
    if type_name == "Quality" and field == "PluralName":
        # Nature.Thing with a real name: quantity text can pluralise it.
        # Empty-name placeholders have nothing useful to pluralise.
        return obj.get("Nature") == 2 and bool((obj.get("Name") or "").strip())
    return True

# Unity animator parameter names. They are hashed by name at runtime, so
# translating them silently breaks animations (the tooltip "Visible" parameter
# is one example). Never translate these literals.
CODE_ANIMATOR_PARAMS = frozenset({
    "Activate", "Remove", "Enabled", "Reset", "deed unlock notification",
    "Visible", "Locked", "Highlighted available", "Highlighted unavailable",
    "Normal", "Limit Reached", "Highlighted", "Pressed", "New Facet Appear",
    "Bargain", "Prospect", "LockedProspect", "LockedBargain",
    "CompletedProspect", "HoldExceeded", "ProspectClaimed",
})
CODE_PROTECTED_CTX_RE = re.compile(r"VesselNames\.\.cctor|VesselNames\.cctor")


def is_protected_code_string(text: str) -> bool:
    if text in CODE_LOGIC_STRINGS:
        return True
    if text in CODE_ANIMATOR_PARAMS:
        return True
    if text in CODE_PROTECTED_ALLOW:
        return False
    return text in CODE_PROTECTED_STRINGS or bool(CODE_PROTECTED_RE.match(text))


def is_protected_code_context(ctx: str | None) -> bool:
    return bool(ctx and CODE_PROTECTED_CTX_RE.search(ctx))


CODE_LOGGER_KEYS_PATH = ROOT_DIR / "docs" / "code-logger-keys.txt"


@lru_cache(maxsize=1)
def logger_code_keys() -> frozenset[str]:
    """Return code keys that belong to logger/debug output and stay English."""
    path = CODE_LOGGER_KEYS_PATH
    if not path.is_file():
        return frozenset()
    return frozenset(
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    )


def is_protected_code_key(key: str | None) -> bool:
    return bool(key and key in logger_code_keys())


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
        "context_applied": 0,
        "unchanged": 0,
        "skipped": 0,
        "missing": 0,
        "stale": [],
        "invalid": [],
        "seen": set(),
    }
    replacements: dict[str, str] = {}
    context_replacements = code_context_replacements(translations)
    context_replacements.update(code_empty_replacements())
    for item in assembly.strings:
        key = code_key(item.text)
        report["seen"].add(key)
        if is_protected_code_key(key):
            report["skipped"] += 1
            continue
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

    for item in assembly.strings:
        for context in item.contexts:
            translation = managed._context_translation(
                item.text, context, context_replacements
            )
            if translation is not None and translation != item.text:
                report["context_applied"] += 1

    patched = (
        assembly.patch(
            replacements,
            context_replacements=context_replacements,
        )
        if replacements or context_replacements
        else None
    )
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


LOADING_SPRITE_NAME = "loading text"
LOADING_TITLE = "ЗАВАНТАЖЕННЯ"
LOADING_FONT_NAME = "EBGaramond-SemiBold"
LOADING_TITLE_COLOR = (228, 223, 203, 255)
LOADING_TITLE_SIZE = 40


def patch_loading_title(env: Any) -> dict[str, Any]:
    """Replace the baked ``LOADING`` word in its sprite atlas.

    The loading screen title is an image, not a TMP label.  Re-render the word
    in the game's own EB Garamond font and paste it back into the same atlas
    rectangle, leaving the animated dots untouched.
    """
    import tempfile

    from PIL import Image, ImageDraw, ImageFont

    report: dict[str, Any] = {
        "applied": 0,
        "invalid": [],
        "stale": [],
        "sprite": None,
    }
    sprite_obj = None
    font_data: bytes | None = None
    for obj in env.objects:
        if Path(getattr(obj.assets_file, "name", "")).name != RESOURCES_ASSET:
            continue
        if obj.type.name == "Sprite":
            data = obj.read()
            if data.m_Name == LOADING_SPRITE_NAME:
                sprite_obj = obj
        elif obj.type.name == "Font":
            data = obj.read()
            if data.m_Name == LOADING_FONT_NAME and data.m_FontData:
                font_data = bytes(data.m_FontData)
    if sprite_obj is None or not font_data:
        report["missing"] = [
            name
            for name, found in (
                (LOADING_SPRITE_NAME, sprite_obj is not None),
                (LOADING_FONT_NAME, bool(font_data)),
            )
            if not found
        ]
        return report

    sprite = sprite_obj.read()
    texture = sprite.m_RD.texture.read()
    atlas = texture.image.convert("RGBA")
    rect = sprite.m_RD.textureRect
    width = int(round(rect.width))
    height = int(round(rect.height))
    x = int(round(rect.x))
    y = atlas.height - int(round(rect.y + rect.height))
    if width <= 0 or height <= 0 or x < 0 or y < 0:
        report["invalid"].append("loading sprite has an invalid atlas rectangle")
        return report

    font_path: Path | None = None
    with tempfile.NamedTemporaryFile(suffix=".ttf", delete=False) as handle:
        handle.write(font_data)
        font_path = Path(handle.name)
    try:
        font = ImageFont.truetype(str(font_path), LOADING_TITLE_SIZE)
        bbox = font.getbbox(LOADING_TITLE)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        canvas_width = max(width, text_width + 8)
        text_image = Image.new("RGBA", (canvas_width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(text_image)
        draw.text(
            (
                (canvas_width - text_width) / 2 - bbox[0],
                (height - text_height) / 2 - bbox[1],
            ),
            LOADING_TITLE,
            font=font,
            fill=LOADING_TITLE_COLOR,
        )
        if canvas_width != width:
            text_image = text_image.resize((width, height), Image.LANCZOS)
        atlas.paste((0, 0, 0, 0), (x, y, x + width, y + height))
        atlas.alpha_composite(text_image, (x, y))
        texture.image = atlas
        texture.save()
    finally:
        if font_path is not None:
            font_path.unlink(missing_ok=True)

    report.update(
        applied=1,
        sprite=LOADING_SPRITE_NAME,
        text=LOADING_TITLE,
    )
    return report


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
    env, resfile = load_unity_env(source_path, data_dir)
    try:
        from tools import scenedata

        region_aliases = scenedata._region_aliases(env, translations)
        patched, reports = apply_translations_to_assets(
            original,
            translations,
            force=force,
            region_aliases=region_aliases,
        )
        seen_keys = set(reports.pop("_seen_keys", []))

        changed = set_text_assets(env, patched, original)
        ui_report = apply_ui_translations(env, translations, force=force)
        seen_keys.update(ui_report.pop("seen"))
        reports["ui"] = ui_report
        scenedata_report = scenedata.apply_to_env(
            env,
            translations,
            force=force,
            region_aliases=region_aliases,
        )
        seen_keys.update(scenedata_report.pop("seen"))
        reports["scenedata"] = scenedata_report
        from tools import asset_messages

        asset_report = asset_messages.apply_to_env(env, translations, force=force)
        seen_keys.update(asset_report.pop("seen"))
        reports["assets"] = asset_report
        reports["_unused_translation_keys"] = sorted(set(translations) - seen_keys)
        loading_report = patch_loading_title(env)
        reports["loading"] = loading_report
        font_report = (
            patch_font_fallbacks(env, resfile)
            if font_fallbacks
            else {"changes": [], "missing_targets": [], "missing_fallbacks": []}
        )
        data = (
            resfile.save()
            if (
                changed
                or ui_report["applied"]
                or scenedata_report["applied"]
                or asset_report["applied"]
                or loading_report["applied"]
                or font_report["changes"]
            )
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
    progress: Callable[[str, float, int], None] | None = None,
) -> dict[str, Any]:
    """Patch both resources.assets and the code strings in Assembly-CSharp.dll.

    Reads only; nothing is written. The returned dict holds the status of each
    file, the patched bytes (``None`` when unchanged) and the reports.
    ``progress`` receives ``(label, completed, total)`` and lets the installer
    show a moving progress bar during the slow in-memory build.
    """
    game_dir = Path(game_dir)
    assets = find_assets_path(game_dir)
    backup_dir = backup_dir_for(game_dir)
    result: dict[str, Any] = {"assets_path": assets, "backup_dir": backup_dir}

    def notify(label: str, completed: float, total: int = 5) -> None:
        if progress is not None:
            progress(label, completed, total)

    notify("Читаю файли гри", 0)
    assets_current = assets.read_bytes()
    assets_status = backup_status(backup_dir, assets_current)
    if assets_status == "mismatch" and not force:
        raise RuntimeError(
            "resources.assets does not match the saved backup or the last patched "
            "file. The game was probably updated or another mod changed it. "
            "Restore the backup first, or use --force to treat the current file "
            "as a clean original."
        )
    notify("Готую resources.assets", 1)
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

    notify("Готую код гри", 2)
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

    scene_patches: list[dict[str, Any]] = []
    scene_seen: set[str] = set()
    scenes = find_scene_files(game_dir)
    for scene_index, scene in enumerate(scenes, 1):
        notify(
            f"Готую сцени ({scene_index}/{len(scenes)})",
            3 + (scene_index - 1) / max(len(scenes), 1),
        )
        current = scene.read_bytes()
        status = scene_status(backup_dir, scene.name, current)
        if status == "mismatch" and not force:
            raise RuntimeError(
                f"{scene.name} does not match the saved backup or the last patched "
                "file. The game was probably updated or another mod changed it. "
                "Restore the backup first, or use --force to treat the current file "
                "as a clean original."
            )
        source = (
            scene_backup_path(backup_dir, scene.name)
            if status == "patched"
            else scene
        )
        patched, report = patch_scene(
            scene,
            translations,
            force=force,
            source_path=source,
            data_dir=assets.parent,
        )
        scene_seen.update(report.pop("seen", set()))
        if patched is not None and patched == current:
            patched = None
        scene_patches.append(
            {
                "path": scene,
                "name": scene.name,
                "current": current,
                "status": status,
                "patched": patched,
                "report": report,
            }
        )
    reports["_unused_translation_keys"] = sorted(
        set(reports.get("_unused_translation_keys", [])) - scene_seen
    )
    result["scene_patches"] = scene_patches
    notify("Готую додаткові активи", 4)
    extra_asset_patches = patch_extra_assets(assets.parent, translations, force=force)
    extra_seen: set[str] = set()
    for patch in extra_asset_patches:
        extra_seen.update(patch["report"].pop("seen", set()))
    reports["_unused_translation_keys"] = sorted(
        set(reports.get("_unused_translation_keys", [])) - extra_seen
    )
    result["extra_asset_patches"] = extra_asset_patches
    notify("Завершую", 5)
    return result


EXTRA_ASSET_GLOB = "sharedassets*.assets"
EXTRA_ASSET_SUBDIR = "assets"


def extra_asset_backup_path(backup_dir: Path | str, name: str) -> Path:
    return Path(backup_dir) / EXTRA_ASSET_SUBDIR / name


def extra_asset_status(backup_dir: Path | str, name: str, current: bytes) -> str:
    backup = extra_asset_backup_path(backup_dir, name)
    if not backup.is_file():
        return "none"
    manifest = read_manifest(backup_dir)
    entry = (manifest.get("extra_assets") or {}).get(name) or {}
    expected = entry.get("sha256")
    if expected and sha256_file(backup) != expected:
        return "mismatch"
    if current == backup.read_bytes():
        return "clean"
    if entry.get("patched_sha256") == sha256_bytes(current):
        return "patched"
    return "mismatch"


def prepare_extra_asset_backup(
    backup_dir: Path | str, name: str, current: bytes
) -> tuple[Path, str]:
    backup = extra_asset_backup_path(backup_dir, name)
    manifest = read_manifest(backup_dir)
    extra = manifest.setdefault("extra_assets", {})
    entry = extra.setdefault(name, {})
    if backup.is_file():
        if current == backup.read_bytes():
            return backup, "clean"
        if entry.get("patched_sha256") == sha256_bytes(current):
            return backup, "patched"
        raise RuntimeError(
            f"{name} does not match the saved backup or the last patched file."
        )
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(current)
    entry["sha256"] = sha256_bytes(current)
    _write_manifest(backup_dir, manifest)
    return backup, "clean"


def mark_extra_asset_patched(
    backup_dir: Path | str, name: str, patched: bytes
) -> None:
    manifest = read_manifest(backup_dir)
    extra = manifest.setdefault("extra_assets", {})
    entry = extra.setdefault(name, {})
    entry["patched_sha256"] = sha256_bytes(patched)
    _write_manifest(backup_dir, manifest)


def patch_extra_assets(
    data_dir: Path | str,
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
) -> list[dict[str, Any]]:
    """Patch message strings in ``sharedassets*.assets`` without writing."""
    from tools import asset_messages

    data_dir = Path(data_dir)
    patches: list[dict[str, Any]] = []
    for path in sorted(data_dir.glob(EXTRA_ASSET_GLOB)):
        current = path.read_bytes()
        status = extra_asset_status(path.parent.parent / BACKUP_DIR_NAME, path.name, current)
        if status == "mismatch" and not force:
            raise RuntimeError(
                f"{path.name} does not match the saved backup or the last patched "
                "file. Restore the backup first, or use --force."
            )
        backup = extra_asset_backup_path(path.parent.parent / BACKUP_DIR_NAME, path.name)
        source = backup if status == "patched" else path
        patched, report = asset_messages.patch_file(
            source, translations, force=force, data_dir=data_dir
        )
        if patched is not None and patched == current:
            patched = None
        patches.append(
            {
                "path": path,
                "name": path.name,
                "current": current,
                "status": status,
                "patched": patched,
                "report": report,
            }
        )
    return patches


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


# -- level* scenes ----------------------------------------------------------


SCENE_BACKUP_SUBDIR = "scenes"


def scene_backup_path(backup_dir: Path | str, name: str) -> Path:
    return Path(backup_dir) / SCENE_BACKUP_SUBDIR / name


def _scene_manifest_entry(manifest: Mapping[str, Any], name: str) -> dict[str, Any]:
    scenes = manifest.get("scenes") or {}
    entry = scenes.get(name) if isinstance(scenes, Mapping) else None
    return dict(entry) if isinstance(entry, Mapping) else {}


def scene_status(backup_dir: Path | str, name: str, current_bytes: bytes) -> str:
    """Classify one scene relative to its saved backup (same values as assets)."""
    backup_dir = Path(backup_dir)
    backup = scene_backup_path(backup_dir, name)
    if not backup.is_file():
        return "none"
    manifest = read_manifest(backup_dir)
    entry = _scene_manifest_entry(manifest, name)
    current_hash = sha256_bytes(current_bytes)
    if current_hash == sha256_file(backup):
        return "clean"
    if entry.get("patched_sha256") == current_hash:
        return "patched"
    return "mismatch"


def prepare_scene_backup(
    backup_dir: Path | str,
    name: str,
    current_bytes: bytes,
    *,
    force: bool = False,
) -> tuple[Path, str]:
    """Keep the pre-install scene file and return ``(path, status)``."""
    backup_dir = Path(backup_dir)
    backup = scene_backup_path(backup_dir, name)
    status = scene_status(backup_dir, name, current_bytes)
    if status == "mismatch" and not force:
        raise RuntimeError(
            f"{name} does not match the saved backup or the last patched file. "
            "The game was probably updated. Restore the backup first, or use "
            "--force to treat the current file as a clean original."
        )
    backup.parent.mkdir(parents=True, exist_ok=True)
    manifest = read_manifest(backup_dir)
    scenes = dict(manifest.get("scenes") or {})
    if status in ("none", "mismatch") or not backup.is_file():
        backup.write_bytes(current_bytes)
        scenes[name] = {"sha256": sha256_bytes(current_bytes)}
    manifest["scenes"] = scenes
    _write_manifest(backup_dir, manifest)
    return backup, status


def mark_scene_patched(backup_dir: Path | str, name: str, patched_bytes: bytes) -> None:
    manifest = read_manifest(backup_dir)
    scenes = dict(manifest.get("scenes") or {})
    entry = dict(scenes.get(name) or {})
    entry["patched_sha256"] = sha256_bytes(patched_bytes)
    scenes[name] = entry
    manifest["scenes"] = scenes
    manifest["installed_at"] = datetime.now(timezone.utc).isoformat()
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
