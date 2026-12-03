"""Undo the Ukrainian localization of Sunless Skies.

    restore.cmd                 restore the game found on this computer
    restore.cmd --game-dir DIR  use this game folder
    restore.cmd --remove-backup also delete the backup afterwards
"""

from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_DIR = HERE.parent
for entry in (APP_DIR, HERE):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import detect  # noqa: E402
from tools import core  # noqa: E402


def say(message: str = "") -> None:
    print(message, flush=True)


def pause() -> None:
    try:
        input("Натисніть Enter, щоб закрити це вікно... ")
    except (EOFError, KeyboardInterrupt):
        pass


def clean_path(raw: str) -> Path:
    return Path(os.path.expandvars(raw.strip().strip('"').strip("'"))).expanduser()


def choose_game(args) -> Path | None:
    if args.game_dir:
        candidate = clean_path(str(args.game_dir))
        if detect.is_game_root(candidate):
            return candidate.resolve()
        say(f"! У теці {candidate} не знайдено встановленої гри.")
        return None
    env_dir = os.environ.get("SUNLESS_SKIES_DIR")
    if env_dir:
        candidate = clean_path(env_dir)
        if detect.is_game_root(candidate):
            return candidate.resolve()
    found = detect.find_game()
    if found:
        say(f"Гра: {found[1]}")
        return found[1]
    try:
        raw = input("Тека гри: ")
    except (EOFError, KeyboardInterrupt):
        return None
    candidate = clean_path(raw)
    return candidate.resolve() if detect.is_game_root(candidate) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", help="Тека з Sunless Skies.exe")
    parser.add_argument("--remove-backup", action="store_true",
                        help="Видалити резервну копію після відновлення")
    parser.add_argument("--yes", "-y", action="store_true", help="Без підтверджень")
    parser.add_argument("--pause", action="store_true", help="Чекати Enter у кінці")
    args = parser.parse_args(argv)

    if args.pause and os.name == "nt":
        try:
            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        except Exception:
            pass

    say()
    say("=" * 64)
    say("  Sunless Skies — відновлення оригіналу")
    say("=" * 64)
    say()

    game_dir = choose_game(args)
    if not game_dir:
        say("Гру не знайдено. Вкажіть теку через --game-dir.")
        return 2

    try:
        assets = core.find_assets_path(game_dir)
    except FileNotFoundError as exc:
        say(f"! {exc}")
        return 2

    dll = core.find_managed_dll(game_dir)
    backup_dir = core.backup_dir_for(game_dir)
    backup_assets = backup_dir / core.RESOURCES_ASSET
    backup_dll = core.managed_backup_path(backup_dir)
    backup_video = backup_dir / core.OPENING_VIDEO_BACKUP
    scene_backup_dir = backup_dir / core.SCENE_BACKUP_SUBDIR
    manifest = core.read_manifest(backup_dir)
    scene_entries = manifest.get("scenes") or {}
    video_entry = manifest.get("video") or {}
    has_scene_backups = any(
        (scene_backup_dir / name).is_file() for name in scene_entries
    )
    if (
        not backup_assets.is_file()
        and not backup_dll.is_file()
        and not has_scene_backups
        and not backup_video.is_file()
    ):
        say(f"Резервної копії немає: {backup_dir}")
        say("Можливо, локалізація не встановлювалася або копію вже видалено.")
        return 2

    todo: list[tuple[Path, Path, str]] = []

    if backup_assets.is_file():
        expected = manifest.get("assets_sha256")
        actual = core.sha256_file(backup_assets)
        if expected and expected != actual:
            say("! Контрольна сума резервної копії resources.assets не збігається.")
            say("  Відновлення скасовано, щоб не пошкодити гру.")
            return 3
        if not (assets.is_file() and core.sha256_file(assets) == actual):
            todo.append((assets, backup_assets, "resources.assets"))

    if backup_dll.is_file() and dll.is_file():
        expected = manifest.get("dll_sha256")
        actual = core.sha256_file(backup_dll)
        if expected and expected != actual:
            say("! Контрольна сума резервної копії Assembly-CSharp.dll не збігається.")
            say("  Відновлення скасовано, щоб не пошкодити гру.")
            return 3
        if core.sha256_file(dll) != actual:
            todo.append((dll, backup_dll, f"Managed/{core.MANAGED_DLL}"))

    for name, entry in scene_entries.items():
        backup = scene_backup_dir / name
        if not backup.is_file():
            continue
        expected = entry.get("sha256")
        actual = core.sha256_file(backup)
        if expected and expected != actual:
            say(f"! Контрольна сума резервної копії {name} не збігається.")
            say("  Відновлення скасовано, щоб не пошкодити гру.")
            return 3
        target = assets.parent / name
        if not target.is_file() or core.sha256_file(target) != actual:
            todo.append((target, backup, name))

    video_restore = False
    video_target = assets.parent / "resources.resource"
    video_offset = 0
    if backup_video.is_file() and video_entry and video_target.is_file():
        expected = video_entry.get("original_sha256")
        actual = core.sha256_file(backup_video)
        if expected and expected != actual:
            say("! Контрольна сума резервної копії opening video не збігається.")
            say("  Відновлення скасовано, щоб не пошкодити гру.")
            return 3
        video_offset = int(video_entry.get("original_offset", 0))
        size = backup_video.stat().st_size
        if video_offset > 0:
            with video_target.open("rb") as handle:
                handle.seek(video_offset)
                current_segment = handle.read(size)
            if current_segment != backup_video.read_bytes():
                video_restore = True

    if not todo and not video_restore:
        say("Файли гри вже збігаються з оригіналом — відновлення не потрібне.")
        if args.remove_backup:
            shutil.rmtree(backup_dir, ignore_errors=True)
            say(f"Резервну копію видалено: {backup_dir}")
        return 0

    for _target, _source, label in todo:
        say(f"Відновити: {label}")
    if video_restore:
        say("Відновити: opening video (resources.resource)")
    if not args.yes:
        try:
            answer = input("[y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer not in ("y", "yes", "т", "так"):
            say("Скасовано.")
            return 1

    if not os.access(assets.parent, os.W_OK):
        say("! Немає прав на запис у теку гри. Запустіть від імені адміністратора.")
        return 2

    for target, source_file, label in todo:
        core.write_bytes_atomic(target, source_file.read_bytes())
        say(f"Відновлено {label}.")
    if video_restore:
        with video_target.open("r+b") as handle:
            handle.seek(video_offset)
            handle.write(backup_video.read_bytes())
        say("Відновлено opening video.")

    if args.remove_backup:
        shutil.rmtree(backup_dir, ignore_errors=True)
        say(f"Резервну копію видалено: {backup_dir}")
    else:
        say(f"Резервна копія залишилася: {backup_dir}")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except KeyboardInterrupt:
        say()
        code = 130
    except Exception as exc:
        say()
        say(f"! Непередбачена помилка: {exc}")
        code = 2
    if "--pause" in sys.argv:
        pause()
    raise SystemExit(code)
