#!/usr/bin/env python3
"""Restore the original game files from the installer's _uk_backup directory."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools import core  # noqa: E402

BACKUP_DIR_NAME = core.BACKUP_DIR_NAME


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--game-dir", type=Path)
    source.add_argument("--assets", type=Path)
    parser.add_argument("--backup-dir", type=Path, default=None)
    parser.add_argument("--dll", type=Path, default=None, help="Assembly-CSharp.dll (default: next to resources.assets)")
    parser.add_argument(
        "--remove-backup",
        action="store_true",
        help="Delete the backup after a successful restore",
    )
    parser.add_argument("--yes", action="store_true")
    return parser


def _confirm(question: str) -> bool:
    try:
        answer = input(f"{question} [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes", "т", "так")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    assets = args.assets or core.find_assets_path(args.game_dir)
    data_dir = assets.parent
    dll = args.dll or (data_dir / "Managed" / core.MANAGED_DLL)
    backup_dir = args.backup_dir or core.backup_dir_for(
        args.game_dir or data_dir.parent
    )
    backup_assets = backup_dir / core.RESOURCES_ASSET
    backup_dll = core.managed_backup_path(backup_dir)
    backup_extra_dir = backup_dir / core.EXTRA_ASSET_SUBDIR
    if (
        not backup_assets.is_file()
        and not backup_dll.is_file()
        and not backup_extra_dir.is_dir()
    ):
        print(f"No backup found at {backup_dir}")
        return 2

    manifest = core.read_manifest(backup_dir)
    todo: list[tuple[Path, Path, str]] = []

    if backup_assets.is_file():
        expected = manifest.get("assets_sha256")
        actual = core.sha256_file(backup_assets)
        if expected and expected != actual:
            print(f"Backup checksum does not match its manifest: {backup_assets}")
            return 3
        if not (assets.is_file() and core.sha256_file(assets) == actual):
            todo.append((assets, backup_assets, "resources.assets"))

    if backup_dll.is_file() and dll.is_file():
        expected = manifest.get("dll_sha256")
        actual = core.sha256_file(backup_dll)
        if expected and expected != actual:
            print(f"Backup checksum does not match its manifest: {backup_dll}")
            return 3
        if core.sha256_file(dll) != actual:
            todo.append((dll, backup_dll, f"Managed/{core.MANAGED_DLL}"))

    if backup_extra_dir.is_dir():
        for source_file in sorted(backup_extra_dir.glob(core.EXTRA_ASSET_GLOB)):
            entry = (manifest.get("extra_assets") or {}).get(source_file.name) or {}
            expected = entry.get("sha256")
            actual = core.sha256_file(source_file)
            if expected and expected != actual:
                print(f"Backup checksum does not match its manifest: {source_file}")
                return 3
            target = data_dir / source_file.name
            if not target.is_file() or core.sha256_file(target) != actual:
                todo.append((target, source_file, source_file.name))

    if not todo:
        print("The game files already match the backup; nothing to restore.")
        if args.remove_backup:
            shutil.rmtree(backup_dir, ignore_errors=True)
            print(f"Removed backup {backup_dir}")
        return 0

    for target, source_file, label in todo:
        print(f"{label}: {target}  <-  {source_file}")
    if not args.yes and not _confirm("Restore these files?"):
        print("Cancelled.")
        return 1

    for target, source_file, label in todo:
        core.write_bytes_atomic(target, source_file.read_bytes())
        print(f"Restored {label}")

    if args.remove_backup:
        shutil.rmtree(backup_dir, ignore_errors=True)
        print(f"Removed backup {backup_dir}")
    else:
        print(f"Backup kept at {backup_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
