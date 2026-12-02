#!/usr/bin/env python3
"""Apply the Ukrainian translation and Cyrillic font fallbacks in place.

Examples:
    python tools/apply.py --game-dir "D:\\Games\\Sunless Skies" --dry-run
    python tools/apply.py --game-dir "D:\\Games\\Sunless Skies"
    python tools/apply.py --assets "...\\resources.assets" --output patched.assets

``resources.assets`` holds the text databases and static labels; the labels the
game builds in code live in ``Managed/Assembly-CSharp.dll`` and are patched too
when ``--game-dir`` is used.
"""

from __future__ import annotations

import argparse
import json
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
    source.add_argument("--game-dir", type=Path, help="Path to the Sunless Skies installation")
    source.add_argument("--assets", type=Path, help="Path to resources.assets")
    parser.add_argument(
        "--translations",
        type=Path,
        default=ROOT_DIR / "translations" / "uk",
        help="Directory with translations/uk/*.jsonl",
    )
    parser.add_argument("--output", type=Path, help="Write patched assets here instead of in place")
    parser.add_argument("--dry-run", action="store_true", help="Apply in memory but do not write")
    parser.add_argument("--force", action="store_true", help="Apply stale translations and overwrite mismatched backups")
    parser.add_argument("--no-fonts", action="store_true", help="Do not patch TMP font fallbacks")
    parser.add_argument("--backup-dir", type=Path, default=None, help="Backup directory (default: <game>/_uk_backup)")
    parser.add_argument("--json-report", type=Path, help="Write a machine-readable report")
    parser.add_argument("--yes", action="store_true", help="Do not ask for confirmation")
    return parser


def _confirm(question: str) -> bool:
    try:
        answer = input(f"{question} [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes", "т", "так")


def _report_counts(report: dict | None) -> tuple[int, int, int]:
    if not report:
        return 0, 0, 0
    return (
        report.get("applied", 0),
        len(report.get("invalid", [])),
        len(report.get("stale", [])),
    )


def _print_summary(reports: dict, font_report: dict, code_report: dict | None) -> tuple[int, int, int]:
    total_applied = total_invalid = total_stale = 0
    for db, report in reports.items():
        if db == "_unused_translation_keys":
            continue
        applied, invalid, stale = _report_counts(report)
        total_applied += applied
        total_invalid += invalid
        total_stale += stale
        if applied or invalid or stale:
            print(
                f"  {db:10s} applied={applied:<6} invalid={invalid:<4} "
                f"stale={stale:<4} missing={report.get('missing', 0)}"
            )
    if code_report is not None:
        applied, invalid, stale = _report_counts(code_report)
        total_applied += applied
        total_invalid += invalid
        total_stale += stale
        if applied or invalid or stale:
            print(
                f"  {'code':10s} applied={applied:<6} invalid={invalid:<4} "
                f"stale={stale:<4} missing={code_report.get('missing', 0)}"
            )
    print(
        f"Text: applied {total_applied}, invalid {total_invalid}, stale {total_stale}"
    )
    unused = reports.get("_unused_translation_keys", [])
    if unused:
        print(f"Unused translation keys: {len(unused)} (first: {unused[:3]})")

    print(f"Font fallbacks changed: {len(font_report.get('changes', []))}")
    for change in font_report.get("changes", []):
        print(f"  {change}")
    if font_report.get("missing_targets"):
        print(f"  Missing font assets: {font_report['missing_targets']}")
    if font_report.get("missing_fallbacks"):
        print(f"  Missing fallback fonts: {font_report['missing_fallbacks']}")
    return total_applied, total_invalid, total_stale


def _verify_assets(path: Path) -> None:
    text_assets = core.load_text_assets(path)
    for db in core.TEXT_ASSET_NAMES:
        core.parse_db(text_assets[db], db)


def _verify_dll(path: Path) -> None:
    from tools import managed

    assembly = managed.Assembly.from_path(path)
    if not assembly.pe.is_patched:
        raise RuntimeError(f"{path} does not contain the localization section")
    if not assembly.strings:
        raise RuntimeError(f"{path} has no readable ldstr strings")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    translations = core.load_translations(args.translations)
    if not translations:
        print(f"No translations found in {args.translations}")
        return 2

    in_place = args.game_dir is not None and args.output is None
    if in_place:
        print(f"Reading game in {args.game_dir}")
        try:
            result = core.patch_game(
                args.game_dir,
                translations,
                force=args.force,
                font_fallbacks=not args.no_fonts,
            )
        except RuntimeError as exc:
            print(f"! {exc}")
            return 3
        assets = result["assets_path"]
        reports = result["text_reports"]
        font_report = result["font_report"]
        code_report = result["code_report"]
        dll_patched = result["dll_patched"]
        dll_current = result.get("dll_current")
        patched_bytes = result["assets_patched"]
    else:
        assets = args.assets or core.find_assets_path(args.game_dir)
        print(f"Reading {assets}")
        patched_bytes, reports, font_report = core.patch_assets(
            assets,
            translations,
            force=args.force,
            font_fallbacks=not args.no_fonts,
        )
        code_report = None
        dll_patched = None
        dll_current = None

    print(f"Loaded {len(translations)} translation entries")
    total_applied, total_invalid, total_stale = _print_summary(
        reports, font_report, code_report
    )

    dll_changed = dll_patched is not None and dll_patched != dll_current
    if dll_changed:
        print(f"Assembly-CSharp.dll: {len(dll_current)} -> {len(dll_patched)} bytes")

    if total_invalid:
        print("Invalid translations were not applied. Run tools/verify.py for details.")
    if total_stale and not args.force:
        print("Stale translations were not applied. Re-extract the source or use --force.")
    if patched_bytes is None and not dll_changed:
        print("Nothing to change.")
        return 1 if (total_invalid or total_stale) else 0

    if args.dry_run:
        print("Dry run: no files written.")
        return 0

    if not in_place:
        if args.game_dir is None:
            print("--output is required when using --assets")
            return 2
        output = args.output
        output.parent.mkdir(parents=True, exist_ok=True)
        assert patched_bytes is not None
        core.write_bytes_atomic(output, patched_bytes)
        print(f"Wrote {output} ({len(patched_bytes)} bytes)")
        report = {
            "assets": str(output),
            "text_applied": total_applied,
            "text_invalid": total_invalid,
            "text_stale": total_stale,
            "font_changes": font_report.get("changes", []),
            "text_reports": reports,
        }
        if args.json_report:
            args.json_report.parent.mkdir(parents=True, exist_ok=True)
            args.json_report.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"Report: {args.json_report}")
        return 0

    if not args.yes and not _confirm(
        f"Patch {assets} and Managed/{core.MANAGED_DLL} in place? A backup will be created."
    ):
        print("Cancelled.")
        return 1

    backup_dir = args.backup_dir or core.backup_dir_for(args.game_dir)
    # Back up every file before the first write, so a failure leaves the game intact.
    if patched_bytes is not None:
        backup, status = core.prepare_backup(
            backup_dir, result["assets_current"], force=args.force
        )
        print(f"Backup: {backup} ({status})")
    if dll_changed:
        backup, status = core.prepare_managed_backup(
            backup_dir, dll_current, force=args.force
        )
        print(f"Backup: {backup} ({status})")

    if patched_bytes is not None:
        core.write_bytes_atomic(assets, patched_bytes)
        print(f"Wrote {assets} ({len(patched_bytes)} bytes)")
        core.mark_patched(backup_dir, patched_bytes)
    if dll_changed:
        dll_path = result["dll_path"]
        core.write_bytes_atomic(dll_path, dll_patched)
        print(f"Wrote {dll_path} ({len(dll_patched)} bytes)")
        core.mark_managed_patched(backup_dir, dll_patched)

    # Re-read from disk and make sure both patched files still parse.
    if patched_bytes is not None:
        _verify_assets(assets)
        print("Verified patched TextAssets parse successfully.")
    if dll_changed:
        _verify_dll(result["dll_path"])
        print("Verified patched Assembly-CSharp.dll strings read back.")
    if patched_bytes is not None and dll_changed:
        print("Hint: run the game and check the title screen.")

    report = {
        "assets": str(assets),
        "dll": str(result.get("dll_path") or ""),
        "text_applied": total_applied,
        "text_invalid": total_invalid,
        "text_stale": total_stale,
        "font_changes": font_report.get("changes", []),
        "text_reports": reports,
        "code_report": code_report,
    }
    if args.json_report:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        args.json_report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=list) + "\n",
            encoding="utf-8",
        )
        print(f"Report: {args.json_report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
