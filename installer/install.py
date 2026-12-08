"""Console installer for the Ukrainian localization of Sunless Skies.

The distributed archive bundles CPython, UnityPy and the translation, so the
target computer needs neither Python nor .NET. The installer patches the
player's own game copy in place and keeps a backup next to it.

    install.cmd                     patch the game found on this computer
    install.cmd --game-dir DIR      use this game folder
    install.cmd --check             dry run: show what would change
    restore.cmd                     undo the localization
"""

from __future__ import annotations

import argparse
import ctypes
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_DIR = HERE.parent
DEFAULT_TRANSLATIONS = APP_DIR / "translations" / "uk"
DEFAULT_VIDEO = APP_DIR / "video" / "opening.m4v"
EXE_NAME = "Sunless Skies.exe"
MIN_FREE_BYTES = 400 * 1024 * 1024

# Allow both `python installer/install.py` and the bundled `app/installer` layout.
for entry in (APP_DIR, HERE):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import detect  # noqa: E402  (local module next to this file)
from tools import core  # noqa: E402


# ---------------------------------------------------------------------------
# Console helpers


def say(message: str = "") -> None:
    print(message, flush=True)


def header(title: str) -> None:
    say()
    say("=" * 64)
    say(f"  {title}")
    say("=" * 64)
    say()


class ProgressBar:
    """Animated console progress bar for the slow in-memory patch build."""

    def __init__(self, label: str = "Готую файли гри", width: int = 24) -> None:
        self.label = label
        self.width = width
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._start = time.monotonic()
        self._stage_start = self._start
        self._stage_label = label
        self._completed = 0.0
        self._total = 5
        self._interactive = sys.stdout.isatty()
        self._last_len = 0
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        if self._interactive:
            self._thread.start()
        else:
            say(f"{self.label}...")

    def set_stage(self, label: str, completed: float, total: int = 5) -> None:
        with self._lock:
            changed = label != self._stage_label
            self._stage_label = label
            self._stage_start = time.monotonic()
            self._completed = float(completed)
            self._total = max(int(total), 1)
        if changed and not self._interactive:
            say(f"{label}...")

    def _run(self) -> None:
        while not self._stop.wait(0.12):
            now = time.monotonic()
            with self._lock:
                label = self._stage_label
                stage_start = self._stage_start
                completed = self._completed
                total = self._total
            elapsed = now - self._start
            # Advance smoothly inside the current stage without ever going
            # backwards; a very long stage approaches, but does not reach, its
            # end until the next stage starts.
            sub = 0.85 * (1.0 - math.exp(-(now - stage_start) / 15.0))
            fraction = min(0.99, (completed + sub) / max(total, 1))
            filled = int(fraction * self.width)
            bar = "#" * filled + "-" * (self.width - filled)
            line = f"{label} [{bar}] {fraction * 100:3.0f}%  {elapsed:4.1f} с"
            pad = max(0, self._last_len - len(line))
            sys.stdout.write("\r" + line + (" " * pad))
            sys.stdout.flush()
            self._last_len = len(line)

    def finish(self, label: str = "Готово") -> None:
        self._stop.set()
        elapsed = time.monotonic() - self._start
        if self._interactive:
            self._thread.join(timeout=1.0)
            line = f"{label} [{'#' * self.width}] 100%  {elapsed:4.1f} с"
            pad = max(0, self._last_len - len(line))
            sys.stdout.write("\r" + line + (" " * pad) + "\n")
            sys.stdout.flush()
        else:
            say(f"{label} ({elapsed:.1f} с)")


def pause() -> None:
    try:
        input("Натисніть Enter, щоб закрити це вікно... ")
    except (EOFError, KeyboardInterrupt):
        pass


def is_windows() -> bool:
    return os.name == "nt"


def is_admin() -> bool:
    if not is_windows():
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def can_write(folder: Path) -> bool:
    probe = folder / ".uk_write_probe"
    try:
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def relaunch_elevated(argv: list[str]) -> int:
    say("Потрібні права адміністратора, щоб змінити файли гри.")
    say("Зараз Windows покаже запит UAC — погодьтеся, будь ласка.")
    say()
    args = [argument for argument in argv if argument != "--elevated"]
    if "--pause" not in args:
        args.append("--pause")
    args.append("--elevated")
    params = subprocess.list2cmdline([str(Path(__file__).resolve()), *args])
    try:
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, params, str(APP_DIR), 1
        )
    except Exception as exc:  # pragma: no cover - defensive
        say(f"! Не вдалося підвищити права: {exc}")
        return 2
    if result <= 32:
        say("! Запит на права адміністратора скасовано.")
        return 2
    return 0


def is_game_running() -> bool:
    if not is_windows():
        return False
    try:
        output = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}", "/NH"],
            capture_output=True,
            text=True,
            encoding="oem",
            errors="replace",
            timeout=15,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return EXE_NAME.lower() in (output or "").lower()


# ---------------------------------------------------------------------------
# Game discovery


def clean_path(raw: str) -> Path:
    text = raw.strip().strip('"').strip("'").strip()
    return Path(os.path.expandvars(text)).expanduser()


def ask_for_game_dir() -> Path | None:
    say("Не вдалося знайти гру автоматично.")
    say("Вкажіть теку, де лежить Sunless Skies.exe (можна перетягнути її сюди).")
    while True:
        try:
            raw = input("Тека гри: ")
        except (EOFError, KeyboardInterrupt):
            say()
            return None
        if not raw.strip():
            return None
        candidate = clean_path(raw)
        if detect.is_game_root(candidate):
            return candidate.resolve()
        say(f"  ! У теці {candidate} немає <{EXE_NAME}> та <*_Data/resources.assets>.")


def choose_game(args) -> tuple[str, Path] | None:
    if args.game_dir:
        candidate = clean_path(str(args.game_dir))
        if detect.is_game_root(candidate):
            return "вказана вручну", candidate.resolve()
        say(f"! У теці {candidate} не знайдено встановленої гри.")
        return None

    env_dir = os.environ.get("SUNLESS_SKIES_DIR")
    if env_dir:
        candidate = clean_path(env_dir)
        if detect.is_game_root(candidate):
            return "змінна середовища", candidate.resolve()

    found = detect.find_game()
    if found:
        return found
    if args.no_prompt:
        return None
    manual = ask_for_game_dir()
    if manual:
        return "вказана вручну", manual
    return None


# ---------------------------------------------------------------------------
# Install


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", help="Тека з Sunless Skies.exe")
    parser.add_argument("--translations", type=Path, default=DEFAULT_TRANSLATIONS)
    parser.add_argument("--video", type=Path, default=None,
                        help="Замінити вступне відео цим файлом (типово app/video/opening.m4v)")
    parser.add_argument("--no-video", action="store_true",
                        help="Не замінювати вступне відео")
    parser.add_argument("--check", "--dry-run", dest="dry_run", action="store_true",
                        help="Нічого не записувати, лише показати результат")
    parser.add_argument("--force", action="store_true",
                        help="Вважати поточні файли гри чистою копією")
    parser.add_argument("--no-fonts", action="store_true",
                        help="Не додавати кириличні fallback-шрифти")
    parser.add_argument("--yes", "-y", action="store_true", help="Без підтверджень")
    parser.add_argument("--no-prompt", action="store_true",
                        help="Не питати теку гри, якщо автопошук не спрацював")
    parser.add_argument("--pause", action="store_true", help="Чекати Enter у кінці")
    parser.add_argument("--elevated", action="store_true", help=argparse.SUPPRESS)
    return parser


def _describe_status(status: str) -> str:
    return {
        "none": "резервної копії ще немає (перше встановлення)",
        "clean": "поточний файл збігається з резервною копією",
        "patched": "у грі вже стоїть наша попередня версія",
        "mismatch": "поточний файл не збігається з резервною копією",
    }.get(status, status)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.pause:
        # Make sure Cyrillic prints correctly in the bundled console.
        if is_windows():
            try:
                ctypes.windll.kernel32.SetConsoleOutputCP(65001)
                ctypes.windll.kernel32.SetConsoleCP(65001)
            except Exception:
                pass

    header("Sunless Skies — українська локалізація")
    say("Патчер змінює лише файли вашої власної копії гри.")
    say("Перед зміною створюється резервна копія в теці гри.")
    say()

    chosen = choose_game(args)
    if not chosen:
        say("Гру не знайдено. Запустіть інсталятор із параметром:")
        say('  install.cmd --game-dir "D:\\Games\\Sunless Skies"')
        return 2
    store, game_dir = chosen
    say(f"Гра:      {game_dir}")
    say(f"Джерело:  {store}")

    try:
        assets = core.find_assets_path(game_dir)
    except FileNotFoundError as exc:
        say(f"! {exc}")
        return 2
    say(f"Файл:     {assets}")
    say()

    if not assets.is_file() or assets.stat().st_size < 10 * 1024 * 1024:
        say("! resources.assets виглядає пошкодженим або неповним.")
        return 2

    if is_game_running():
        say("! Sunless Skies зараз запущена. Закрийте гру й повторіть.")
        return 2

    translations = core.load_translations(args.translations)
    if not translations:
        say(f"! Не знайдено перекладу в {args.translations}.")
        say("  Переконайтеся, що архів розпаковано повністю.")
        return 2
    say(f"Записів перекладу: {len(translations)}")

    video_path: Path | None = None
    if not args.no_video:
        video_path = args.video or (DEFAULT_VIDEO if DEFAULT_VIDEO.is_file() else None)
        if video_path is not None:
            video_path = Path(video_path)
            if not video_path.is_file():
                say(f"! Не знайдено відео для заміни: {video_path}")
                return 2
            say(f"Вступне відео: {video_path}")

    backup_dir = core.backup_dir_for(game_dir)
    say()
    progress = ProgressBar("Готую файли гри")
    progress.start()
    try:
        result = core.patch_game(
            game_dir,
            translations,
            force=args.force,
            font_fallbacks=not args.no_fonts,
            progress=progress.set_stage,
        )
    except RuntimeError as exc:
        progress.finish("Помилка")
        say()
        say("Схоже, гру оновили або файли змінив інший мод.")
        say(f"  {exc}")
        say("Безпечні варіанти:")
        say("  1) спершу відновити оригінал:  restore.cmd")
        say("  2) якщо ви впевнені, що поточні файли чисті, запустіть з --force")
        return 2
    except BaseException:
        progress.finish("Помилка")
        raise
    progress.finish("Готово")

    reports = result["text_reports"]
    font_report = result["font_report"]
    code_report = result["code_report"]
    patched_bytes = result["assets_patched"]
    dll_patched = result["dll_patched"]
    dll_current = result.get("dll_current")
    dll_changed = dll_patched is not None and dll_patched != dll_current
    scene_patches = result.get("scene_patches", [])
    scene_changed_count = sum(1 for patch in scene_patches if patch["patched"] is not None)
    scene_changed = scene_changed_count > 0
    extra_asset_patches = result.get("extra_asset_patches", [])
    extra_changed_count = sum(1 for patch in extra_asset_patches if patch["patched"] is not None)
    extra_changed = extra_changed_count > 0
    scene_applied, scene_invalid, scene_stale = 0, 0, 0
    for patch in scene_patches:
        report = patch.get("report") or {}
        scene_applied += report.get("applied", 0)
        scene_invalid += len(report.get("invalid", []))
        scene_stale += len(report.get("stale", []))
    extra_applied, extra_invalid, extra_stale = 0, 0, 0
    for patch in extra_asset_patches:
        report = patch.get("report") or {}
        extra_applied += report.get("applied", 0)
        extra_invalid += len(report.get("invalid", []))
        extra_stale += len(report.get("stale", []))

    status = result["assets_status"]
    dll_status = result.get("dll_status", "none")
    say(f"Стан:     {_describe_status(status)}")
    if result.get("dll_path"):
        say(f"Код гри:  {_describe_status(dll_status)}")
    say()

    free = shutil.disk_usage(assets.parent).free
    if free < MIN_FREE_BYTES:
        say(f"! Мало вільного місця: {free // (1024 * 1024)} МБ.")
        return 2

    if not can_write(assets.parent):
        if is_windows() and not is_admin():
            return relaunch_elevated([argument for argument in (argv or sys.argv[1:]) if argument != "--elevated"])
        say("! Немає прав на запис у теку гри.")
        return 2

    applied = sum(r.get("applied", 0) for db, r in reports.items() if db != "_unused_translation_keys")
    invalid = sum(len(r.get("invalid", [])) for db, r in reports.items() if db != "_unused_translation_keys")
    stale = sum(len(r.get("stale", [])) for db, r in reports.items() if db != "_unused_translation_keys")
    if code_report:
        applied += code_report.get("applied", 0)
        invalid += len(code_report.get("invalid", []))
        stale += len(code_report.get("stale", []))
    applied += scene_applied
    invalid += scene_invalid
    stale += scene_stale
    applied += extra_applied
    invalid += extra_invalid
    stale += extra_stale
    say(f"Буде застосовано рядків: {applied}")
    if scene_changed:
        say(f"Сцен із текстом: {scene_changed_count} файлів ({scene_applied} рядків)")
    if extra_changed:
        say(f"Додаткових асетів: {extra_changed_count} файлів ({extra_applied} рядків)")
    if invalid:
        say(f"Відхилено (не збережено теги/плейсхолдери): {invalid}")
        for db, report in reports.items():
            if db == "_unused_translation_keys":
                continue
            for problem in report.get("invalid", [])[:3]:
                say(f"  - {problem['key']}: {problem['reason']}")
        if code_report:
            for problem in code_report.get("invalid", [])[:3]:
                say(f"  - {problem['key']}: {problem['reason']}")
    if stale:
        say(f"Застарілих рядків (англійський текст змінився): {stale}")
    if font_report.get("changes"):
        say(f"Шрифтових виправлень: {len(font_report['changes'])}")

    if patched_bytes is None and not dll_changed and not scene_changed and not extra_changed and video_path is None:
        say()
        if status == "patched":
            say("Локалізація вже встановлена — змін немає.")
        else:
            say("Немає що змінювати.")
        return 0

    if args.dry_run:
        say()
        if video_path is not None:
            say(f"Буде замінено вступне відео: {video_path.name}")
        say("Перевірка завершена. Файли не змінено (--check).")
        return 0

    say()
    if not args.yes:
        try:
            question = "Застосувати локалізацію та замінити відео?" if video_path else "Застосувати локалізацію?"
            answer = input(f"{question} [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer not in ("y", "yes", "т", "так"):
            say("Скасовано.")
            return 1

    say()
    say("Створюю резервну копію...")
    if patched_bytes is not None:
        core.prepare_backup(backup_dir, result["assets_current"], force=args.force)
        say(f"  {backup_dir / core.RESOURCES_ASSET}")
    if dll_changed:
        core.prepare_managed_backup(backup_dir, dll_current, force=args.force)
        say(f"  {core.managed_backup_path(backup_dir)}")
    for patch in scene_patches:
        if patch["patched"] is None:
            continue
        core.prepare_scene_backup(
            backup_dir, patch["name"], patch["current"], force=args.force
        )
    if scene_changed:
        say(f"  {backup_dir / core.SCENE_BACKUP_SUBDIR} ({scene_changed_count} файлів)")
    for patch in extra_asset_patches:
        if patch["patched"] is None:
            continue
        core.prepare_extra_asset_backup(
            backup_dir, patch["name"], patch["current"]
        )
    if extra_changed:
        say(f"  {backup_dir / core.EXTRA_ASSET_SUBDIR} ({extra_changed_count} файлів)")

    say("Записую оновлені файли...")
    try:
        if patched_bytes is not None:
            core.write_bytes_atomic(assets, patched_bytes)
            core.mark_patched(backup_dir, patched_bytes)
        if dll_changed:
            core.write_bytes_atomic(result["dll_path"], dll_patched)
            core.mark_managed_patched(backup_dir, dll_patched)
        for patch in scene_patches:
            if patch["patched"] is None:
                continue
            core.write_bytes_atomic(patch["path"], patch["patched"])
            core.mark_scene_patched(backup_dir, patch["name"], patch["patched"])
        for patch in extra_asset_patches:
            if patch["patched"] is None:
                continue
            core.write_bytes_atomic(patch["path"], patch["patched"])
            core.mark_extra_asset_patched(backup_dir, patch["name"], patch["patched"])
    except OSError as exc:
        say(f"! Не вдалося записати файл: {exc}")
        say("  Резервна копія залишилася на місці; запустіть restore.cmd.")
        return 2

    say("Перевіряю результат...")
    if patched_bytes is not None:
        verify_assets = core.load_text_assets(assets)
        for db in core.TEXT_ASSET_NAMES:
            core.parse_db(verify_assets[db], db)
    if dll_changed:
        from tools import managed

        managed.Assembly.from_path(result["dll_path"])
    if scene_changed:
        for patch in scene_patches:
            if patch["patched"] is None:
                continue
            env, _ = core.load_scene_env(patch["path"], patch["path"].parent)
            core.close_unity_env(env)
    if extra_changed:
        from tools import asset_messages

        for patch in extra_asset_patches:
            if patch["patched"] is None:
                continue
            asset_messages.verify_file(patch["path"])

    if video_path is not None:
        say("Замінюю вступне відео...")
        from tools import video as video_tool

        code = video_tool.main(
            [
                "--game-dir",
                str(game_dir),
                "--video",
                str(video_path),
                "--backup-dir",
                str(backup_dir),
                "--yes",
            ]
        )
        if code:
            return code
        verify_assets = core.load_text_assets(assets)
        for db in core.TEXT_ASSET_NAMES:
            core.parse_db(verify_assets[db], db)

    say()
    say("Готово! Локалізацію встановлено.")
    if video_path is not None:
        say("Вступне відео також замінено.")
    if dll_changed:
        say("Тексти інтерфейсу, які гра збирає в коді, також перекладено.")
    say()
    say("Щоб повернути англійську версію, запустіть restore.cmd")
    say("(резервна копія зберігається в теці гри).")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except KeyboardInterrupt:
        say()
        say("Перервано.")
        code = 130
    except Exception as exc:  # keep the window readable on unexpected errors
        say()
        say(f"! Непередбачена помилка: {exc}")
        say("Надішліть, будь ласка, цей текст розробнику.")
        code = 2
    if "--pause" in sys.argv:
        pause()
    raise SystemExit(code)
