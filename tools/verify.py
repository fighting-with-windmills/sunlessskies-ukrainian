#!/usr/bin/env python3
"""Validate translation JSONL against the extracted English source.

The translation files intentionally contain no English text: only stable keys,
source hashes, non-English signatures and the Ukrainian translation.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools import core  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=ROOT_DIR / "work" / "source")
    parser.add_argument("--translations", type=Path, default=ROOT_DIR / "translations" / "uk")
    parser.add_argument("--strict", action="store_true", help="Treat empty translations and unknown keys as errors")
    parser.add_argument("--json", action="store_true", help="Print a JSON report")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    translations = core.load_translations(args.translations)

    source: dict[str, dict] = {}
    if args.source_dir.is_dir():
        for path in sorted(args.source_dir.glob("*.jsonl")):
            for entry in core.read_jsonl(path):
                key = entry.get("key")
                if isinstance(key, str):
                    source[key] = entry

    errors: list[str] = []
    warnings: list[str] = []
    translated = 0
    empty = 0
    invalid = 0
    stale = 0
    unknown = 0

    by_db = defaultdict(lambda: {"total": 0, "translated": 0, "empty": 0, "invalid": 0, "stale": 0})
    for key, entry in source.items():
        by_db[entry.get("db", "?")]["total"] += 1

    for key, entry in translations.items():
        db = key.split(":", 1)[0]
        uk = entry.get("uk", entry.get("translation"))
        if not isinstance(uk, str) or not uk.strip():
            empty += 1
            by_db[db]["empty"] += 1
            if args.strict:
                errors.append(f"{key}: empty translation")
            continue

        src = source.get(key)
        if src is None:
            unknown += 1
            warnings.append(f"{key}: key is not present in the current source")
            if args.strict:
                errors.append(f"{key}: unknown key")
            continue

        if entry.get("hash") and entry["hash"] != src.get("hash"):
            stale += 1
            by_db[db]["stale"] += 1
            errors.append(f"{key}: source hash changed; re-translate this line")
            continue

        expected = entry.get("sig") or src.get("sig")
        ok, reason = core.validate_translation(src["en"], uk, expected)
        if not ok:
            invalid += 1
            by_db[db]["invalid"] += 1
            errors.append(f"{key}: {reason}")
            continue

        translated += 1
        by_db[db]["translated"] += 1

    coverage = (translated / len(source) * 100.0) if source else 0.0
    if args.json:
        print(
            json.dumps(
                {
                    "source_keys": len(source),
                    "translation_keys": len(translations),
                    "translated": translated,
                    "empty": empty,
                    "invalid": invalid,
                    "stale": stale,
                    "unknown": unknown,
                    "coverage_percent": round(coverage, 2),
                    "by_db": dict(by_db),
                    "errors": errors,
                    "warnings": warnings,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"Source keys:       {len(source)}")
        print(f"Translation keys:  {len(translations)}")
        print(f"Valid translated:  {translated} ({coverage:.1f}%)")
        print(f"Empty:             {empty}")
        print(f"Invalid:           {invalid}")
        print(f"Stale:             {stale}")
        print(f"Unknown keys:      {unknown}")
        if source:
            print("\nPer database:")
            for db in sorted(by_db):
                row = by_db[db]
                print(
                    f"  {db:10s} {row['translated']:>6}/{row['total']:<6} "
                    f"empty={row['empty']:<6} invalid={row['invalid']:<4} stale={row['stale']}"
                )
        if warnings:
            print(f"\nWarnings ({len(warnings)}):")
            for warning in warnings[:50]:
                print(f"  {warning}")
            if len(warnings) > 50:
                print(f"  ... {len(warnings) - 50} more")
        if errors:
            print(f"\nErrors ({len(errors)}):")
            for error in errors[:100]:
                print(f"  {error}")
            if len(errors) > 100:
                print(f"  ... {len(errors) - 100} more")

    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
