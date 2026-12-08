"""Asset-level message strings (``NodeZone``, ``Scout``, ``AmbientMessageSObj``
and ``DiscoveryBehaviour``).

These MonoBehaviours are not TextAssets and are not covered by the scene
extractor.  They store their text as length-prefixed UTF-8 strings inside the
serialized object, so we locate the objects through their typetree and replace
the exact string payloads with ``obj.set_raw_data`` (which also fixes the
object length metadata).
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any, Iterator, Mapping

from tools import core

DISCOVERY_SCRIPT = "DiscoveryBehaviour"
PLAYER_CONTROLLER_SCRIPT = "PlayerController"
TARGET_SCRIPTS = frozenset(
    {"NodeZone", "Scout", "AmbientMessageSObj", DISCOVERY_SCRIPT}
)
HANDLER_FIELDS = ("MessageReplacement", "SomethingFound", "NothingFound", "AmbientMessages")

# ``DiscoveryBehaviour.InteractVerb`` is a display-only field. When it is empty
# the game falls back to the English ``[Description]`` values baked into the
# ``DiscoveryInteraction.Type`` enum in Assembly-CSharp.dll. Those attribute
# strings are not in the ``#US`` heap, so the code patcher cannot reach them;
# filling the empty verb with the Ukrainian equivalent is the safe fix.
DISCOVERY_VERBS = {
    0: "взаємодіяти",  # Interact
    1: "обшукати",  # Loot
    2: "зламати",  # Break Open
    3: "прорватися",  # Smash Through
}


def _align4(position: int) -> int:
    return (position + 3) & ~3


def _string_bytes(value: str) -> bytes:
    encoded = value.encode("utf-8")
    padding = b"\x00" * ((4 - len(encoded) % 4) % 4)
    return struct.pack("<i", len(encoded)) + encoded + padding


def _script_name(obj: Any) -> str:
    try:
        data = obj.read(check_read=False)
        node = getattr(data, "__node__", None)
        return str(getattr(node, "m_Type", "") or "")
    except Exception:
        return ""


def _handlers(tree: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    found: list[tuple[str, Mapping[str, Any]]] = []
    for field in HANDLER_FIELDS:
        value = tree.get(field)
        if isinstance(value, Mapping) and isinstance(value.get("MessageCollection"), list):
            found.append((field, value))
    return found


def _discovery_handler(
    tree: Mapping[str, Any],
) -> tuple[str, Mapping[str, Any]] | None:
    """Return the ``AwardQualities[].AmbientMessage`` strings as a handler."""
    messages: list[dict[str, str]] = []
    for i, quality in enumerate(tree.get("AwardQualities") or []):
        if not isinstance(quality, Mapping):
            continue
        message = quality.get("AmbientMessage")
        if isinstance(message, str) and message.strip():
            messages.append(
                {
                    "Message": message,
                    "__slot__": f"AwardQualities[{i}].AmbientMessage",
                }
            )
    if not messages:
        return None
    return "AwardQualities", {"MessageCollection": [{"MessageData": messages}]}


def _iter_messages(handler: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    for i, collection in enumerate(handler.get("MessageCollection") or []):
        if not isinstance(collection, Mapping):
            continue
        for j, data in enumerate(collection.get("MessageData") or []):
            if not isinstance(data, Mapping):
                continue
            message = data.get("Message")
            if isinstance(message, str) and message.strip():
                slot = data.get("__slot__") or (
                    f"MessageCollection[{i}].MessageData[{j}].Message"
                )
                yield str(slot), message


def _scan_display_strings(raw: bytes) -> list[str]:
    """Find length-prefixed, sentence-like UTF-8 strings in a raw object.

    ``PlayerController`` keeps its ambient and region-edge messages in nested
    arrays that the typetree generator cannot parse for this build. The strings
    are still simple length-prefixed payloads, so scan the object conservatively
    and keep only strings that look like displayed prose.
    """
    found: list[str] = []
    seen: set[str] = set()
    for offset in range(0, len(raw) - 8):
        length = struct.unpack_from("<i", raw, offset)[0]
        if not 10 <= length <= 500:
            continue
        end = offset + 4 + length
        if end > len(raw):
            continue
        try:
            text = raw[offset + 4 : end].decode("utf-8")
        except UnicodeDecodeError:
            continue
        if text in seen:
            continue
        if any(ord(char) < 9 for char in text):
            continue
        if " " not in text or not any(char.isalpha() for char in text):
            continue
        if not (any(char.islower() for char in text) or text.endswith((".", "!", "?", "…"))):
            continue
        seen.add(text)
        found.append(text)
    return found


def _raw_handler(strings: list[str]) -> tuple[str, Mapping[str, Any]]:
    return (
        "RawStrings",
        {
            "MessageCollection": [
                {
                    "MessageData": [
                        {"Message": text, "__slot__": f"RawStrings[{i}]"}
                        for i, text in enumerate(strings)
                    ]
                }
            ]
        },
    )


def iter_objects(env: Any) -> Iterator[tuple[Any, Mapping[str, Any], list[tuple[str, Mapping[str, Any]]]]]:
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        script = _script_name(obj)
        if not script:
            try:
                script = core._script_full_name(obj)
            except Exception:
                continue
        if script == PLAYER_CONTROLLER_SCRIPT:
            strings = _scan_display_strings(core.object_raw_data(obj))
            if strings:
                yield obj, {}, [_raw_handler(strings)]
            continue
        if script not in TARGET_SCRIPTS:
            continue
        try:
            tree = obj.read_typetree()
        except Exception:
            continue
        handlers = _handlers(tree)
        if script == DISCOVERY_SCRIPT:
            discovery = _discovery_handler(tree)
            if discovery is not None:
                handlers.append(discovery)
        if handlers:
            yield obj, tree, handlers


def load_env(path: Path | str, data_dir: Path | str | None = None):
    import UnityPy
    from UnityPy.helpers.TypeTreeGenerator import TypeTreeGenerator

    path = Path(path)
    data_dir = Path(data_dir) if data_dir is not None else path.parent
    env = UnityPy.load(str(path))
    env.path = str(data_dir)
    file = next(iter(env.files.values()))
    generator = TypeTreeGenerator(file.unity_version)
    managed = data_dir / "Managed"
    if managed.is_dir():
        generator.load_local_dll_folder(str(managed))
    env.typetree_generator = generator
    return env, file


def extract(paths: list[Path], only: set[str] | None = None) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in paths:
        env, _ = load_env(path)
        try:
            for obj, tree, handlers in iter_objects(env):
                name = str(tree.get("m_Name") or obj.path_id)
                for handler_name, handler in handlers:
                    for slot, text in _iter_messages(handler):
                        if only is not None and text not in only:
                            continue
                        digest = core.sha256_text(text)
                        if digest in seen:
                            continue
                        seen.add(digest)
                        entries.append(
                            {
                                "key": f"assets:{digest[:16]}",
                                "db": "assets",
                                "ctx": f"{path.name}:{name}:{handler_name}.{slot}",
                                "en": text,
                                "hash": digest,
                                "sig": core.signature(text),
                            }
                        )
        finally:
            core.close_unity_env(env)
    return entries


def apply_discovery_verbs(env: Any) -> dict[str, int]:
    """Fill empty ``DiscoveryBehaviour.InteractVerb`` fields with Ukrainian.

    The game builds the interaction prompt from this field and falls back to
    the English enum descriptions when it is empty. Scenes and prefabs contain
    many such objects, so the fallback is visible throughout the game.
    """
    report = {"applied": 0}
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        if _script_name(obj) != DISCOVERY_SCRIPT:
            continue
        try:
            tree = core.read_typetree_current(obj)
        except Exception:
            continue
        if tree.get("InteractVerb"):
            continue
        verb = DISCOVERY_VERBS.get(tree.get("InteractionType"))
        if verb is None:
            continue
        tree["InteractVerb"] = verb
        try:
            obj.save_typetree(tree)
        except Exception:
            continue
        report["applied"] += 1
    return report


def apply_to_env(
    env: Any,
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "applied": 0,
        "skipped": 0,
        "invalid": [],
        "stale": [],
        "seen": set(),
    }
    by_hash: dict[str, tuple[str, Mapping[str, Any]]] = {}
    for key, entry in translations.items():
        digest = entry.get("hash")
        uk = entry.get("uk", entry.get("translation"))
        if isinstance(digest, str) and isinstance(uk, str) and uk.strip():
            by_hash.setdefault(digest, (key, entry))
    for obj, tree, handlers in iter_objects(env):
        raw = core.object_raw_data(obj)
        replacements: list[tuple[int, int, bytes]] = []
        seen_ranges: set[tuple[int, int]] = set()
        for handler_name, handler in handlers:
            for slot, source in _iter_messages(handler):
                digest = core.sha256_text(source)
                key = f"assets:{digest[:16]}"
                entry = translations.get(key)
                if entry is None or not (entry.get("uk") or "").strip():
                    matched = by_hash.get(digest)
                    if matched is None:
                        continue
                    key, entry = matched
                report["seen"].add(key)
                uk = entry.get("uk", entry.get("translation"))
                if not isinstance(uk, str) or not uk.strip():
                    report["skipped"] += 1
                    continue
                if entry.get("hash") and entry["hash"] != digest:
                    report["stale"].append(key)
                    continue
                ok, reason = core.validate_translation(source, uk, entry.get("sig"))
                if not ok:
                    report["invalid"].append({"key": key, "reason": reason})
                    continue
                old = _string_bytes(source)
                new = _string_bytes(uk)
                start = raw.find(old)
                if start < 0:
                    report["invalid"].append(
                        {"key": key, "reason": "source string not found in object"}
                    )
                    continue
                while start >= 0:
                    span = (start, start + len(old))
                    # The same message can occur in several slots of one object;
                    # process each byte range only once.
                    if span not in seen_ranges:
                        seen_ranges.add(span)
                        replacements.append((span[0], span[1], new))
                    start = raw.find(old, start + len(old))
        if not replacements:
            continue
        # Apply from the end so earlier offsets stay valid.
        patched = raw
        for start, end, new in sorted(replacements, key=lambda item: item[0], reverse=True):
            patched = patched[:start] + new + patched[end:]
        try:
            obj.set_raw_data(patched)
            # Fail closed where the typetree is readable. Raw-scanned objects
            # (PlayerController) have no usable typetree for this build.
            if tree:
                core.read_typetree_current(obj)
        except Exception:
            obj.set_raw_data(raw)
            continue
        report["applied"] += len(replacements)
    verb_report = apply_discovery_verbs(env)
    report["verbs"] = verb_report
    report["applied"] += verb_report["applied"]
    return report


def patch_file(
    path: Path | str,
    translations: Mapping[str, Mapping[str, Any]],
    *,
    force: bool = False,
    data_dir: Path | str | None = None,
) -> tuple[bytes | None, dict[str, Any]]:
    path = Path(path)
    env, file = load_env(path, data_dir)
    try:
        report = apply_to_env(env, translations, force=force)
        if not report["applied"]:
            return None, report
        return file.save(), report
    finally:
        core.close_unity_env(env)


def verify_file(path: Path | str) -> None:
    env, _ = load_env(path)
    try:
        for obj, tree, handlers in iter_objects(env):
            for handler_name, handler in handlers:
                for slot, text in _iter_messages(handler):
                    if not isinstance(text, str):
                        raise RuntimeError(f"{path}: bad message at {handler_name}.{slot}")
    finally:
        core.close_unity_env(env)
