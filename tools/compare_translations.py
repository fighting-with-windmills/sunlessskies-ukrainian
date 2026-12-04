#!/usr/bin/env python3
"""Compare the canonical translation with an alternative model translation.

Reads two JSONL directories (same keys), prints a per-database summary, and
writes a Markdown report with side-by-side rows for every difference:

    python tools/compare_translations.py --alt work/alt/gemini-4-argon --db events --limit 50

The report defaults to ``<alt>/comparison.md``; nothing in ``translations/uk``
is modified.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools import core  # noqa: E402

DEFAULT_BASE = ROOT_DIR / "translations" / "uk"


def shorten(text: str, limit: int) -> str:
    text = text.replace("\r\n", "\n").strip()
    if limit and len(text) > limit:
        return text[:limit] + f"… (+{len(text) - limit} символів)"
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=DEFAULT_BASE)
    parser.add_argument("--alt", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, default=ROOT_DIR / "work" / "source")
    parser.add_argument("--db", action="append", default=[], help="database to compare (repeatable)")
    parser.add_argument("--limit", type=int, default=100, help="max differing rows per database in the report")
    parser.add_argument("--max-chars", type=int, default=600, help="truncate each text to this many characters (0 = no limit)")
    parser.add_argument("--output", type=Path, help="Markdown report path (default: <alt>/comparison.md)")
    args = parser.parse_args(argv)

    if not args.alt.is_dir():
        print(f"Alternative directory not found: {args.alt}")
        return 2
    output = args.output or (args.alt / "comparison.md")

    files = sorted(args.alt.glob("*.jsonl"))
    if args.db:
        wanted = set(args.db)
        files = [path for path in files if path.stem in wanted]
    if not files:
        print("No databases to compare.")
        return 2

    lines = [
        "# Порівняння перекладів",
        "",
        f"Канонічний: `{args.base}`",
        f"Альтернативний: `{args.alt}`",
        "",
        "| База | Ключів | Канон | Альт | Однакові | Різні | Порожні в альті | Лише в альті |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    details: list[str] = []
    totals = [0, 0, 0, 0, 0, 0, 0]

    for path in files:
        db = path.stem
        alt_rows = core.read_jsonl(path)
        base_path = args.base / path.name
        base_map = {}
        if base_path.is_file():
            base_map = {row["key"]: (row.get("uk") or "") for row in core.read_jsonl(base_path)}
        source_map = {}
        source_path = args.source_dir / path.name
        if source_path.is_file():
            source_map = {row["key"]: row.get("en") or "" for row in core.read_jsonl(source_path)}

        translated_base = sum(1 for value in base_map.values() if value)
        translated_alt = same = diff = empty_alt = only_alt = 0
        shown = 0
        db_header = False
        for row in alt_rows:
            key = row["key"]
            uk = row.get("uk") or ""
            if key not in base_map:
                only_alt += 1
            if not uk:
                empty_alt += 1
                continue
            translated_alt += 1
            if key not in base_map:
                continue
            base_uk = base_map.get(key, "")
            if not base_uk:
                continue
            if uk == base_uk:
                same += 1
                continue
            diff += 1
            if shown < args.limit:
                shown += 1
                if not db_header:
                    details.append(f"## {db}\n")
                    db_header = True
                en = source_map.get(key, "")
                details.append(f"### `{key}`\n")
                if en:
                    details.append(f"**EN:** {shorten(en, args.max_chars)}\n")
                details.append(f"**Канон:** {shorten(base_uk, args.max_chars)}\n")
                details.append(f"**Альт:** {shorten(uk, args.max_chars)}\n")

        lines.append(
            f"| {db} | {len(alt_rows)} | {translated_base} | {translated_alt} | "
            f"{same} | {diff} | {empty_alt} | {only_alt} |"
        )
        for index, value in enumerate(
            (len(alt_rows), translated_base, translated_alt, same, diff, empty_alt, only_alt)
        ):
            totals[index] += value
        print(
            f"{db:<12} keys {len(alt_rows):>6}  canon {translated_base:>6}  alt {translated_alt:>6}  "
            f"same {same:>6}  diff {diff:>6}  alt-empty {empty_alt:>6}"
        )
        if shown < diff:
            details.append(f"*Показано {shown} із {diff} розбіжностей для `{db}`.*\n")

    lines.append(
        f"| **Разом** | **{totals[0]}** | **{totals[1]}** | **{totals[2]}** | "
        f"**{totals[3]}** | **{totals[4]}** | **{totals[5]}** | **{totals[6]}** |"
    )
    lines.append("")
    lines.extend(details)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nReport: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
