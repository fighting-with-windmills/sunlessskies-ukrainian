#!/usr/bin/env python3
"""Validate ``translations/uk/*.jsonl`` without case-insensitive JSON quirks.

PowerShell's ``ConvertFrom-Json`` treats object keys case-insensitively, so it
rejects valid game data that contains both ``name`` and ``Name``.  This script
uses Python's case-sensitive ``json`` module instead.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=Path("translations/uk"))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    files = sorted(args.directory.glob("*.jsonl"))
    if not files:
        print(f"No translation files in {args.directory}", file=sys.stderr)
        return 2

    keys: set[str] = set()
    translated = empty = 0
    for path in files:
        with path.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                where = f"{path.name}:{line_number}"
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError as exc:
                    print(f"{where}: invalid JSON: {exc}", file=sys.stderr)
                    return 1
                if not isinstance(entry, dict):
                    print(f"{where}: row must be a JSON object", file=sys.stderr)
                    return 1
                key = entry.get("key")
                if not isinstance(key, str) or not key:
                    print(f"{where}: missing key", file=sys.stderr)
                    return 1
                if key in keys:
                    print(f"{where}: duplicate key {key}", file=sys.stderr)
                    return 1
                keys.add(key)
                if "en" in entry:
                    print(f"{where}: English source must not be committed", file=sys.stderr)
                    return 1
                uk = entry.get("uk")
                if not isinstance(uk, str):
                    print(f"{where}: missing or non-string uk field", file=sys.stderr)
                    return 1
                if uk.strip():
                    translated += 1
                else:
                    empty += 1

    print(
        f"JSONL OK: {len(files)} files, {len(keys)} keys, "
        f"{translated} translated, {empty} untranslated"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
