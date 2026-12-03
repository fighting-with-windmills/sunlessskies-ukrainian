#!/usr/bin/env python3
"""Replace the opening video in an installed Sunless Skies copy.

The opening cinematic is a Unity ``VideoClip`` whose payload lives in the
external ``resources.resource`` file.  This tool replaces that payload and
updates ``m_ExternalResources.m_Offset`` / ``m_Size`` in ``resources.assets``.

Examples:
    python tools/video.py --game-dir "D:\\Games\\SunlessSkies"
    python tools/video.py --game-dir "D:\\Games\\SunlessSkies" --dry-run
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools import core  # noqa: E402

DEFAULT_VIDEO = ROOT_DIR / "video" / "opening.m4v"
VIDEO_NAME = core.OPENING_VIDEO_NAME
VIDEO_BACKUP = core.OPENING_VIDEO_BACKUP
ALIGN = 16


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", type=Path, required=True)
    parser.add_argument("--video", type=Path, default=DEFAULT_VIDEO)
    parser.add_argument("--backup-dir", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--force", action="store_true")
    return parser


def _find_clip(env):
    clips = []
    for obj in env.objects:
        if obj.type.name != "VideoClip":
            continue
        try:
            tree = obj.read_typetree()
        except Exception:
            continue
        if tree.get("m_Name") == VIDEO_NAME or obj.path_id == 4393:
            clips.append((obj, tree))
    if not clips:
        raise RuntimeError(f"VideoClip {VIDEO_NAME!r} not found")
    return clips[0]


def _manifest_video(backup_dir: Path) -> dict:
    manifest = core.read_manifest(backup_dir)
    video = manifest.get("video")
    return dict(video) if isinstance(video, dict) else {}


def _backup_video(backup_dir: Path, resource: Path, offset: int, size: int) -> Path:
    backup = backup_dir / VIDEO_BACKUP
    if backup.is_file():
        return backup
    backup_dir.mkdir(parents=True, exist_ok=True)
    with resource.open("rb") as source, backup.open("wb") as target:
        source.seek(offset)
        remaining = size
        while remaining:
            chunk = source.read(min(1024 * 1024, remaining))
            if not chunk:
                raise RuntimeError(f"{resource} is shorter than the VideoClip payload")
            target.write(chunk)
            remaining -= len(chunk)
    return backup


def _write_at(resource: Path, offset: int, data: bytes) -> None:
    with resource.open("r+b") as handle:
        handle.seek(offset)
        handle.write(data)
        handle.flush()


def _append(resource: Path, data: bytes) -> int:
    size = resource.stat().st_size
    offset = (size + ALIGN - 1) // ALIGN * ALIGN
    with resource.open("ab") as handle:
        if offset > size:
            handle.write(b"\x00" * (offset - size))
        handle.write(data)
    return offset


def _verify_video(
    assets: Path,
    resource: Path,
    data_dir: Path,
    offset: int,
    size: int,
    replacement: bytes,
) -> None:
    """Re-read the patched clip and payload to catch a bad offset/size write."""
    env, _ = core.load_unity_env(assets, data_dir)
    try:
        _, tree = _find_clip(env)
        external = tree.get("m_ExternalResources") or {}
        actual_offset = int(external.get("m_Offset", -1))
        actual_size = int(external.get("m_Size", -1))
    finally:
        core.close_unity_env(env)
    if actual_offset != offset or actual_size != size:
        raise RuntimeError(
            "VideoClip metadata was not updated correctly "
            f"(offset {actual_offset}, size {actual_size}; expected {offset}, {size})."
        )
    with resource.open("rb") as handle:
        handle.seek(offset)
        written = handle.read(size)
    if len(written) != size:
        raise RuntimeError(
            f"resources.resource is shorter than the new video payload "
            f"({len(written)} of {size} bytes)."
        )
    if written != replacement:
        raise RuntimeError("The video payload in resources.resource does not match the replacement.")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    game_dir = args.game_dir.resolve()
    data_dir = core.find_data_dir(game_dir)
    assets = data_dir / core.RESOURCES_ASSET
    resource = data_dir / "resources.resource"
    backup_dir = args.backup_dir or core.backup_dir_for(game_dir)

    video_path = args.video.resolve()
    if not video_path.is_file():
        print(f"Replacement video not found: {video_path}")
        return 2
    if not resource.is_file():
        print(f"resources.resource not found: {resource}")
        return 2

    replacement = video_path.read_bytes()
    if not replacement:
        print("Replacement video is empty.")
        return 2

    existing_video = _manifest_video(backup_dir)
    existing_backup = backup_dir / VIDEO_BACKUP
    if existing_video.get("original_offset") and not existing_backup.is_file():
        print(f"Original video backup is missing: {existing_backup}")
        return 2

    env, resfile = core.load_unity_env(assets, data_dir)
    try:
        clip, tree = _find_clip(env)
        external = dict(tree.get("m_ExternalResources") or {})
        old_offset = int(external.get("m_Offset", 0))
        old_size = int(external.get("m_Size", 0))
        if old_offset <= 0 or old_size <= 0:
            print("VideoClip has no external resource offset/size.")
            return 2
        current = resource.stat().st_size
        if old_offset + old_size > current:
            print(
                f"VideoClip payload is outside resources.resource "
                f"({old_offset}+{old_size} > {current})."
            )
            return 2

        if existing_video.get("original_offset") and existing_video.get("original_size"):
            original_offset = int(existing_video["original_offset"])
            original_size = int(existing_video["original_size"])
        else:
            original_offset, original_size = old_offset, old_size
        if original_offset + original_size > current:
            print(
                f"Original video payload is outside resources.resource "
                f"({original_offset}+{original_size} > {current})."
            )
            return 2

        mode = "overwrite" if len(replacement) <= original_size else "append"
        new_offset = (
            original_offset
            if mode == "overwrite"
            else ((current + ALIGN - 1) // ALIGN * ALIGN)
        )
        new_size = len(replacement)

        print(f"Video:      {video_path} ({len(replacement):,} bytes)")
        print(f"Current:    offset {old_offset:,}, size {old_size:,}")
        print(f"New:        offset {new_offset:,}, size {new_size:,} ({mode})")
        if args.dry_run:
            print("Dry run: no files written.")
            return 0

        if not args.yes:
            answer = input("Replace the opening video? [y/N] ").strip().lower()
            if answer not in ("y", "yes", "т", "так"):
                print("Cancelled.")
                return 1

        backup_video = _backup_video(backup_dir, resource, original_offset, original_size)
        backup_assets = backup_dir / core.RESOURCES_ASSET
        if not backup_assets.is_file():
            backup_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(assets, backup_assets)

        external["m_Offset"] = new_offset
        external["m_Size"] = new_size
        tree["m_ExternalResources"] = external
        clip.save_typetree(tree)
        assets_bytes = resfile.save()
    finally:
        core.close_unity_env(env)

    if mode == "overwrite":
        _write_at(resource, new_offset, replacement)
    else:
        actual = _append(resource, replacement)
        if actual != new_offset:
            raise RuntimeError(f"append offset changed: {actual} != {new_offset}")
    core.write_bytes_atomic(assets, assets_bytes)
    core.mark_patched(backup_dir, assets_bytes)

    try:
        _verify_video(assets, resource, data_dir, new_offset, new_size, replacement)
    except Exception as exc:
        print(f"! Video verification failed: {exc}")
        return 3

    manifest = core.read_manifest(backup_dir)
    manifest["video"] = {
        "name": VIDEO_NAME,
        "backup": VIDEO_BACKUP,
        "original_offset": original_offset,
        "original_size": original_size,
        "original_sha256": core.sha256_file(backup_video),
        "offset": new_offset,
        "size": new_size,
        "replacement_sha256": core.sha256_bytes(replacement),
        "replacement_name": video_path.name,
    }
    manifest["video_installed_at"] = core.datetime.now(core.timezone.utc).isoformat()
    core._write_manifest(backup_dir, manifest)

    print(f"Backup:     {backup_video}")
    print(f"Wrote:      {assets}")
    print(f"Wrote:      {resource}")
    print("Opening video replaced.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
