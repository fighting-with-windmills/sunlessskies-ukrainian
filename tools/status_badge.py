#!/usr/bin/env python3
"""Generate the shields.io endpoint payload for the README status badge.

The payload contains only counts, never game text.  ``--check`` exits non-zero
when ``docs/status.json`` is stale, so the harness and CI can enforce that the
badge is updated in the same commit as the translations.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRANSLATIONS = ROOT / "translations" / "uk"
STATUS = ROOT / "docs" / "status.json"


def counts(directory: Path = TRANSLATIONS) -> tuple[int, int]:
    total = translated = 0
    for path in sorted(directory.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            total += 1
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row.get("uk"), str) and row["uk"].strip():
                translated += 1
    return total, translated


def payload(total: int, translated: int) -> dict[str, object]:
    percent = (translated / total * 100.0) if total else 0.0
    if percent >= 99.5:
        color = "brightgreen"
    elif percent >= 95.0:
        color = "green"
    elif percent >= 80.0:
        color = "yellowgreen"
    elif percent >= 50.0:
        color = "yellow"
    elif percent >= 25.0:
        color = "orange"
    else:
        color = "red"
    return {
        "schemaVersion": 1,
        "label": "переклад",
        "message": f"{percent:.1f}% ({translated} / {total})",
        "color": color,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if docs/status.json is stale")
    parser.add_argument("--directory", type=Path, default=TRANSLATIONS)
    parser.add_argument("--output", type=Path, default=STATUS)
    args = parser.parse_args(argv)

    total, translated = counts(args.directory)
    expected = payload(total, translated)
    if args.check:
        if not args.output.is_file():
            print(f"missing {args.output}; run tools/status_badge.py")
            return 1
        try:
            actual = json.loads(args.output.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(f"{args.output}: invalid JSON: {exc}")
            return 1
        if actual != expected:
            print(f"{args.output} is stale")
            print("expected:", json.dumps(expected, ensure_ascii=False))
            print("actual:  ", json.dumps(actual, ensure_ascii=False))
            return 1
        print(f"status badge OK: {expected['message']}")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(expected, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"wrote {args.output}: {expected['message']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
