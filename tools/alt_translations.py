#!/usr/bin/env python3
"""Prepare and inspect a side translation directory for model experiments.

The canonical translation in ``translations/uk`` is never modified. ``init``
copies it to a separate directory and optionally clears ``uk`` for selected
databases, so a model can translate them from scratch:

    python tools/alt_translations.py init --dir work/alt/gemini-4-argon --db events
    python tools/alt_translations.py status --dir work/alt/gemini-4-argon
    python tools/alt_translations.py merge --dir work/alt/gemini-4-argon --out work/alt/gemini-4-argon-merged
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

DEFAULT_BASE = ROOT_DIR / "translations" / "uk"


def write_rows(path: Path, rows: list[dict]) -> None:
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows
    )
    core.write_bytes_atomic(path, text.encode("utf-8"))


def init_dir(target: Path, base: Path, dbs: list[str], force: bool) -> int:
    target = target.resolve()
    base = base.resolve()
    if target == base:
        print("The alternative directory must differ from --base.")
        return 2
    if not base.is_dir():
        print(f"Base translation directory not found: {base}")
        return 2
    if target.exists() and any(target.iterdir()) and not force:
        print(f"{target} is not empty; use --force to overwrite it.")
        return 2
    target.mkdir(parents=True, exist_ok=True)

    files = sorted(base.glob("*.jsonl"))
    if not files:
        print(f"No JSONL files in {base}")
        return 2
    known = {path.stem for path in files}
    unknown = [db for db in dbs if db not in known]
    if unknown:
        print(f"Unknown databases: {', '.join(unknown)}")
        return 2
    clear = set(dbs) if dbs else known

    cleared = 0
    for path in files:
        rows = core.read_jsonl(path)
        if path.stem in clear:
            for row in rows:
                row["uk"] = ""
                cleared += 1
        write_rows(target / path.name, rows)
        print(f"  {path.name}: {len(rows)} keys" + (" (cleared)" if path.stem in clear else ""))

    readme = target / "README.txt"
    readme.write_text(
        "Тимчасова тека перекладу для експерименту з моделлю.\n"
        f"База: {base}\n"
        f"Очищено бази: {', '.join(sorted(clear))}\n"
        "Канонічний переклад лежить у translations/uk і не змінюється.\n",
        encoding="utf-8",
    )
    print(f"\nCreated {target}: {cleared} rows cleared in {len(clear)} databases.")
    return 0


def merge_dir(target: Path, alt: Path, base: Path, force: bool) -> int:
    """Copy the canonical translation and overlay non-empty alternative rows."""
    target = target.resolve()
    alt = alt.resolve()
    base = base.resolve()
    if target in (base, alt):
        print("--out must differ from --dir and --base.")
        return 2
    if not alt.is_dir() or not base.is_dir():
        print("Directory not found: --dir or --base.")
        return 2
    if target.exists() and any(target.iterdir()) and not force:
        print(f"{target} is not empty; use --force to overwrite it.")
        return 2
    target.mkdir(parents=True, exist_ok=True)

    overlaid = 0
    for path in sorted(base.glob("*.jsonl")):
        rows = core.read_jsonl(path)
        alt_path = alt / path.name
        if alt_path.is_file():
            alt_rows = {row["key"]: row for row in core.read_jsonl(alt_path)}
            for row in rows:
                other = alt_rows.get(row["key"])
                if other is None:
                    continue
                uk = other.get("uk") or ""
                if uk.strip():
                    row["uk"] = uk
                    if other.get("hash"):
                        row["hash"] = other["hash"]
                    if other.get("sig"):
                        row["sig"] = other["sig"]
                    overlaid += 1
        write_rows(target / path.name, rows)
        print(f"  {path.name}: {len(rows)} keys")

    print(f"\nMerged into {target}: {overlaid} rows taken from the alternative.")
    return 0


def status(target: Path, base: Path) -> int:
    target = target.resolve()
    if not target.is_dir():
        print(f"Directory not found: {target}")
        return 2
    base = base.resolve()
    print(f"{'db':<12} {'keys':>7} {'translated':>11} {'empty':>7} {'same':>7} {'diff':>7}")
    for path in sorted(target.glob("*.jsonl")):
        rows = core.read_jsonl(path)
        base_rows = {}
        base_path = base / path.name
        if base_path.is_file():
            base_rows = {row["key"]: (row.get("uk") or "") for row in core.read_jsonl(base_path)}
        translated = empty = same = diff = 0
        for row in rows:
            uk = row.get("uk") or ""
            if not uk:
                empty += 1
                continue
            translated += 1
            other = base_rows.get(row["key"], "")
            if other:
                if other == uk:
                    same += 1
                else:
                    diff += 1
        print(f"{path.stem:<12} {len(rows):>7} {translated:>11} {empty:>7} {same:>7} {diff:>7}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="copy the canonical translation to a new directory")
    init.add_argument("--dir", type=Path, required=True, help="new alternative directory")
    init.add_argument("--base", type=Path, default=DEFAULT_BASE, help="canonical translation directory")
    init.add_argument("--db", action="append", default=[], help="database to clear for re-translation (repeatable)")
    init.add_argument("--force", action="store_true", help="overwrite a non-empty target")

    show = sub.add_parser("status", help="show progress of an alternative directory")
    show.add_argument("--dir", type=Path, required=True)
    show.add_argument("--base", type=Path, default=DEFAULT_BASE)

    merge = sub.add_parser("merge", help="overlay non-empty alternative rows onto the canonical translation")
    merge.add_argument("--dir", type=Path, required=True, help="alternative directory to read")
    merge.add_argument("--out", type=Path, required=True, help="new directory with canonical + overlaid rows")
    merge.add_argument("--base", type=Path, default=DEFAULT_BASE)
    merge.add_argument("--force", action="store_true", help="overwrite a non-empty target")

    args = parser.parse_args(argv)
    if args.command == "init":
        return init_dir(args.dir, args.base, args.db, args.force)
    if args.command == "merge":
        return merge_dir(args.out, args.dir, args.base, args.force)
    return status(args.dir, args.base)


if __name__ == "__main__":
    raise SystemExit(main())
