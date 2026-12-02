"""Find a Sunless Skies installation on this computer.

Epic Games Store is checked first, then Steam, then GOG Galaxy. Only read-only
registry/manifest data is consulted; nothing is written.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Iterable, Iterator

EXE_NAME = "Sunless Skies.exe"
EPIC_APP_NAME = "b979fad811c64939af282f5892049b50"
EPIC_DISPLAY_NAME = "sunless skies"


# ---------------------------------------------------------------------------
# Validation


def is_game_root(path: Path | str) -> bool:
    """True when *path* looks like a Sunless Skies install directory."""
    path = Path(path)
    if not (path / EXE_NAME).is_file():
        return False
    return any((data / "resources.assets").is_file() for data in path.glob("*_Data"))


def _normalise(path: str | os.PathLike[str] | None) -> Path | None:
    if not path:
        return None
    text = os.path.expandvars(str(path).strip().strip('"'))
    candidate = Path(text)
    try:
        return candidate.resolve()
    except OSError:
        return candidate


# ---------------------------------------------------------------------------
# Epic Games Store


def _epic_manifest_dirs() -> Iterator[Path]:
    program_data = os.environ.get("PROGRAMDATA")
    if program_data:
        yield Path(program_data) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
    # Some portable/older launchers keep manifests under the user profile.
    local = os.environ.get("LOCALAPPDATA")
    if local:
        yield Path(local) / "EpicGamesLauncher" / "Saved" / "Manifests"


def epic_candidates() -> Iterator[Path]:
    seen: set[str] = set()
    for folder in _epic_manifest_dirs():
        if not folder.is_dir():
            continue
        for manifest in folder.glob("*.item"):
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            app_name = str(data.get("AppName", ""))
            display = str(data.get("DisplayName", "")).lower()
            if app_name != EPIC_APP_NAME and EPIC_DISPLAY_NAME not in display:
                continue
            location = _normalise(data.get("InstallLocation"))
            if location and str(location).lower() not in seen and is_game_root(location):
                seen.add(str(location).lower())
                yield location


# ---------------------------------------------------------------------------
# Steam


def _registry_value(root, key: str, value: str) -> str | None:
    try:
        import winreg
    except ImportError:  # pragma: no cover - not Windows
        return None
    try:
        with winreg.OpenKey(root, key) as handle:
            data, _ = winreg.QueryValueEx(handle, value)
            return str(data)
    except OSError:
        return None


def _steam_root() -> Path | None:
    try:
        import winreg
    except ImportError:  # pragma: no cover - not Windows
        return None
    for root, key in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam"),
    ):
        value = _registry_value(root, key, "SteamPath") or _registry_value(
            root, key, "InstallPath"
        )
        if value:
            path = _normalise(value)
            if path and path.is_dir():
                return path
    return None


_PATH_RE = re.compile(r'"path"\s+"([^"]+)"', re.IGNORECASE)


def _steam_libraries(root: Path) -> list[Path]:
    libraries = [root]
    for vdf in (root / "steamapps" / "libraryfolders.vdf", root / "config" / "libraryfolders.vdf"):
        if not vdf.is_file():
            continue
        try:
            text = vdf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in _PATH_RE.finditer(text):
            path = _normalise(match.group(1))
            if path and path.is_dir():
                libraries.append(path)
    # De-duplicate while keeping order.
    unique: list[Path] = []
    seen: set[str] = set()
    for library in libraries:
        key = str(library).lower()
        if key not in seen:
            seen.add(key)
            unique.append(library)
    return unique


def steam_candidates() -> Iterator[Path]:
    root = _steam_root()
    if not root:
        return
    for library in _steam_libraries(root):
        common = library / "steamapps" / "common"
        if not common.is_dir():
            continue
        for child in sorted(common.iterdir()):
            if child.is_dir() and child.name.lower().startswith("sunless skies") and is_game_root(child):
                yield child


# ---------------------------------------------------------------------------
# GOG


def _gog_registry_keys() -> Iterator[tuple[object, str]]:
    try:
        import winreg
    except ImportError:  # pragma: no cover - not Windows
        return
    bases = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\GOG.com\Games"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\GOG.com\Games"),
        (winreg.HKEY_CURRENT_USER, r"Software\GOG.com\Games"),
    ]
    for root, base in bases:
        try:
            with winreg.OpenKey(root, base) as handle:
                index = 0
                while True:
                    try:
                        name = winreg.EnumKey(handle, index)
                    except OSError:
                        break
                    index += 1
                    yield root, f"{base}\\{name}"
        except OSError:
            continue


def gog_candidates() -> Iterator[Path]:
    seen: set[str] = set()
    for root, key in _gog_registry_keys():
        game_name = (_registry_value(root, key, "gameName") or "") + " " + (
            _registry_value(root, key, "GAMENAME") or ""
        )
        if "sunless skies" not in game_name.lower():
            continue
        for value_name in ("path", "PATH", "workingDir", "WorkingDir"):
            location = _normalise(_registry_value(root, key, value_name))
            if location and str(location).lower() not in seen and is_game_root(location):
                seen.add(str(location).lower())
                yield location


# ---------------------------------------------------------------------------
# Public API


def candidates() -> Iterator[tuple[str, Path]]:
    """Yield ``(store, path)`` for every installation found, in priority order."""
    for path in epic_candidates():
        yield "Epic Games Store", path
    for path in steam_candidates():
        yield "Steam", path
    for path in gog_candidates():
        yield "GOG", path


def find_game(extra: Iterable[Path | str] = ()) -> tuple[str, Path] | None:
    """Return the first usable ``(store, path)``, or ``None``."""
    seen: set[str] = set()
    for source, path in candidates():
        key = str(path).lower()
        if key not in seen:
            seen.add(key)
            return source, path
    for raw in extra:
        path = _normalise(raw)
        if path and is_game_root(path):
            return "ваш вибір", path
    return None


if __name__ == "__main__":  # manual check: python installer/detect.py
    found = list(candidates())
    if not found:
        print("Sunless Skies not found in Epic/Steam/GOG manifests.")
        raise SystemExit(1)
    for store, path in found:
        print(f"{store}: {path}")
