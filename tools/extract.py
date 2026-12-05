#!/usr/bin/env python3
"""Extract the nine Sunless Skies text databases into JSONL/CSV.

Examples:
    python tools/extract.py --game-dir "D:\\Games\\SunlessSkies"
    python tools/extract.py --assets "D:\\Games\\SunlessSkies\\Sunless Skies_Data\\resources.assets"
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools import core  # noqa: E402


def _require_pristine(assets: Path) -> None:
    """Refuse to extract from a game copy that is already patched.

    Extracting the patched file would record the Ukrainian text as the English
    source, silently destroying every hash in the translation files.
    """
    backup_dir = core.backup_dir_for(assets.parent.parent)
    manifest = core.read_manifest(backup_dir)
    if manifest.get("patched_sha256") and core.sha256_file(assets) == manifest["patched_sha256"]:
        raise SystemExit(
            f"{assets} already contains the localization.\n"
            "Restore the original files first (tools/restore.py), then extract."
        )
    dll = core.find_managed_dll(assets.parent.parent)
    if dll.is_file():
        try:
            from tools import managed

            if managed.Assembly.from_path(dll).pe.is_patched:
                raise SystemExit(
                    f"{dll} already contains the localization.\n"
                    "Restore the original files first (tools/restore.py), then extract."
                )
        except SystemExit:
            raise
        except Exception:
            pass

    for scene in core.find_scene_files(assets.parent.parent):
        if core.scene_status(backup_dir, scene.name, scene.read_bytes()) == "patched":
            raise SystemExit(
                f"{scene} already contains the localization.\n"
                "Restore the original files first (tools/restore.py), then extract."
            )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--game-dir", type=Path, help="Path to the Sunless Skies installation")
    source.add_argument("--assets", type=Path, help="Path to Sunless Skies_Data/resources.assets")
    parser.add_argument("--source-dir", type=Path, default=ROOT_DIR / "work" / "source")
    parser.add_argument("--csv-dir", type=Path, default=ROOT_DIR / "work" / "translate")
    parser.add_argument("--no-csv", action="store_true", help="Do not write the translator CSV export")
    parser.add_argument(
        "--skeleton-dir",
        type=Path,
        default=None,
        help="Optionally write empty translations/uk/*.jsonl skeletons",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    assets = args.assets or core.find_assets_path(args.game_dir)
    _require_pristine(assets)
    print(f"Reading {assets}")
    text_assets = core.load_text_assets(assets)

    args.source_dir.mkdir(parents=True, exist_ok=True)
    if not args.no_csv:
        args.csv_dir.mkdir(parents=True, exist_ok=True)
    if args.skeleton_dir:
        args.skeleton_dir.mkdir(parents=True, exist_ok=True)

    total_entries = 0
    total_chars = 0
    kept_total = 0
    for db in sorted(text_assets):
        entries = list(core.iter_entries({db: text_assets[db]}))
        source_path = args.source_dir / f"{db}.jsonl"
        core.write_jsonl(source_path, entries)
        total_entries += len(entries)
        total_chars += sum(len(e["en"]) for e in entries)

        if not args.no_csv:
            with open(args.csv_dir / f"{db}.csv", "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=["key", "db", "ctx", "en", "uk"])
                writer.writeheader()
                for entry in entries:
                    writer.writerow(
                        {
                            "key": entry["key"],
                            "db": entry["db"],
                            "ctx": entry["ctx"],
                            "en": entry["en"],
                            "uk": "",
                        }
                    )

        if args.skeleton_dir:
            _, kept = core.write_skeleton_jsonl(
                args.skeleton_dir / f"{db}.jsonl", entries
            )
            kept_total += kept

        json_count = sum(1 for e in entries if e["sig"]["kind"] == "json")
        print(
            f"  {db:10s} {len(entries):>6} entries  "
            f"{len(text_assets[db]):>9} bytes  {json_count:>4} JSON"
        )

    ui_entries = list(core.iter_ui_entries(assets))
    if ui_entries:
        core.write_jsonl(args.source_dir / "ui.jsonl", ui_entries)
        if not args.no_csv:
            with open(args.csv_dir / "ui.csv", "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=["key", "db", "ctx", "en", "uk"])
                writer.writeheader()
                for entry in ui_entries:
                    writer.writerow(
                        {
                            "key": entry["key"],
                            "db": entry["db"],
                            "ctx": entry["ctx"],
                            "en": entry["en"],
                            "uk": "",
                        }
                    )
        if args.skeleton_dir:
            _, kept = core.write_skeleton_jsonl(
                args.skeleton_dir / "ui.jsonl", ui_entries
            )
            kept_total += kept
        total_entries += len(ui_entries)
        total_chars += sum(len(e["en"]) for e in ui_entries)
        print(f"  {'ui':10s} {len(ui_entries):>6} entries  (TextMeshPro/UGUI labels)")

    scene_entries: list[dict] = []
    for scene in core.find_scene_files(assets.parent.parent):
        scene_entries.extend(core.iter_scene_entries(scene))
    if scene_entries:
        core.write_jsonl(args.source_dir / "scenes.jsonl", scene_entries)
        if not args.no_csv:
            with open(args.csv_dir / "scenes.csv", "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=["key", "db", "ctx", "en", "uk"])
                writer.writeheader()
                for entry in scene_entries:
                    writer.writerow(
                        {
                            "key": entry["key"],
                            "db": entry["db"],
                            "ctx": entry["ctx"],
                            "en": entry["en"],
                            "uk": "",
                        }
                    )
        if args.skeleton_dir:
            _, kept = core.write_skeleton_jsonl(
                args.skeleton_dir / "scenes.jsonl", scene_entries
            )
            kept_total += kept
        total_entries += len(scene_entries)
        total_chars += sum(len(e["en"]) for e in scene_entries)
        print(f"  {'scenes':10s} {len(scene_entries):>6} entries  (level* scene text)")

    from tools import scenedata

    chart_entries = list(scenedata.iter_entries(assets))
    if chart_entries:
        core.write_jsonl(args.source_dir / "scenedata.jsonl", chart_entries)
        if not args.no_csv:
            with open(args.csv_dir / "scenedata.csv", "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=["key", "db", "ctx", "en", "uk"])
                writer.writeheader()
                for entry in chart_entries:
                    writer.writerow(
                        {
                            "key": entry["key"],
                            "db": entry["db"],
                            "ctx": entry["ctx"],
                            "en": entry["en"],
                            "uk": "",
                        }
                    )
        if args.skeleton_dir:
            _, kept = core.write_skeleton_jsonl(
                args.skeleton_dir / "scenedata.jsonl", chart_entries
            )
            kept_total += kept
        total_entries += len(chart_entries)
        total_chars += sum(len(e["en"]) for e in chart_entries)
        print(
            f"  {'scenedata':10s} {len(chart_entries):>6} entries  "
            "(chart labels/descriptions)"
        )

    dll = core.find_managed_dll(assets.parent.parent)
    if dll.is_file():
        code_entries = list(core.iter_code_entries(dll))
        if code_entries:
            core.write_jsonl(args.source_dir / "code.jsonl", code_entries)
            if not args.no_csv:
                with open(args.csv_dir / "code.csv", "w", encoding="utf-8-sig", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=["key", "db", "ctx", "en", "uk"])
                    writer.writeheader()
                    for entry in code_entries:
                        writer.writerow(
                            {
                                "key": entry["key"],
                                "db": entry["db"],
                                "ctx": entry["ctx"],
                                "en": entry["en"],
                                "uk": "",
                            }
                        )
            if args.skeleton_dir:
                _, kept = core.write_skeleton_jsonl(
                    args.skeleton_dir / "code.jsonl", code_entries
                )
                kept_total += kept
            total_entries += len(code_entries)
            total_chars += sum(len(e["en"]) for e in code_entries)
            print(f"  {'code':10s} {len(code_entries):>6} entries  (C# string literals)")

    print(f"\nWrote {total_entries} entries ({total_chars:,} source characters)")
    print(f"Source JSONL: {args.source_dir}")
    if args.skeleton_dir:
        print(f"Translation skeletons: {args.skeleton_dir} ({kept_total} existing translations kept)")
    if not args.no_csv:
        print(f"Translator CSV: {args.csv_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
