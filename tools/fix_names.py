#!/usr/bin/env python3
"""Replace Latin proper names in finished translations with canonical forms.

The batch translator usually follows ``docs/names.tsv``, but long prompts and
dialogue-heavy rows sometimes keep a name in Latin. Re-translating such a row
risks changing good prose, so this tool only rewrites the names:

* finds rows whose Ukrainian text still contains a Latin name from the glossary;
* asks the model to substitute the canonical Ukrainian forms (inflected as the
  sentence requires) and to change nothing else;
* validates the result against the original English signature and writes it.

Example::

    python tools/fix_names.py --model gpt-6-luna
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools import core, go_api  # noqa: E402
from tools import translate_batch as tb  # noqa: E402

NAMES_PATH = ROOT_DIR / "docs" / "names.tsv"


def load_names(path: Path) -> list[tuple[str, str]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#") or "\t" not in line:
            continue
        en, uk = line.split("\t", 1)
        if en.strip() and uk.strip():
            rows.append((en.strip(), uk.strip()))
    return rows


def leaves(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from leaves(item)
    elif isinstance(value, str):
        yield value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--effort", default="low")
    parser.add_argument("--limit", type=int, default=0, help="max rows per run")
    parser.add_argument("--batch", type=int, default=4, help="rows per request")
    parser.add_argument("--source-dir", type=Path, default=ROOT_DIR / "work" / "source")
    parser.add_argument("--translations", type=Path, default=ROOT_DIR / "translations" / "uk")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    names = load_names(NAMES_PATH)
    name_patterns = [
        (re.compile(rf"(?<![A-Za-z]){re.escape(en)}(?![A-Za-z])"), en, uk)
        for en, uk in names
    ]

    system = """Ти редагуєш готовий український переклад гри Sunless Skies.
Тобі дають український текст і список власних назв, які в ньому залишилися
латиницею. Заміни КОЖНУ таку назву на подану українську форму, відмінюючи її
за потреби (родовий, місцевий тощо). Не змінюй нічого іншого: ні речення, ні
розділові знаки, ні теги <...>, ні плейсхолдери [qvd:...], ні переноси.
Якщо текст — JSON, збережи структуру та ключі без змін; перекладай лише
рядкові значення.
Відповідь — лише JSON: {"items":[{"id":1,"uk":"..."}]}.
"""

    client = None if args.dry_run else go_api.GoClient()
    total = 0
    updated = 0
    for path in sorted(args.translations.glob("*.jsonl")):
        db = path.stem
        source_path = args.source_dir / f"{db}.jsonl"
        if not source_path.is_file():
            continue
        source = {row["key"]: row for row in core.read_jsonl(source_path)}
        rows = core.read_jsonl(path)
        candidates = []
        for row in rows:
            uk = row.get("uk") or ""
            if not uk.strip():
                continue
            src = source.get(row["key"])
            if not src:
                continue
            texts = list(leaves(json.loads(uk))) if (src.get("sig") or {}).get("kind") == "json" else [uk]
            used = []
            for text in texts:
                for pattern, en, target in name_patterns:
                    if pattern.search(text) and (en, target) not in used:
                        used.append((en, target))
            if used:
                candidates.append((row, src, used))
        print(f"{db}: {len(candidates)} rows with Latin names")
        if args.dry_run:
            continue
        for start in range(0, len(candidates), args.batch):
            if args.limit and total >= args.limit:
                break
            chunk = candidates[start:start + args.batch]
            mappings = {}
            for _row, _src, used in chunk:
                for en, uk in used:
                    mappings.setdefault(en, uk)
            items = [
                {"id": index, "uk": row.get("uk"), "db": db,
                 "ctx": (src.get("ctx") or "")[:100]}
                for index, (row, src, _used) in enumerate(chunk, start=1)
            ]
            payload = {
                "names": [{"en": en, "uk": uk} for en, uk in mappings.items()],
                "items": items,
            }
            try:
                result = client.chat(
                    args.model,
                    system,
                    json.dumps(payload, ensure_ascii=False, indent=1),
                    max_tokens=16384,
                    extra={"reasoning_effort": args.effort},
                )
                fixed = tb.parse_response(result.text)
            except (go_api.GoError, ValueError) as exc:
                print(f"  {db} {start}: failed: {exc}")
                continue
            for index, (row, src, _used) in enumerate(chunk, start=1):
                new_uk = fixed.get(index)
                if not isinstance(new_uk, str) or not new_uk.strip():
                    continue
                ok, reason = core.validate_translation(src["en"], new_uk, src.get("sig"))
                if not ok:
                    print(f"  {row['key']}: rejected: {reason}")
                    continue
                row["uk"] = new_uk
                updated += 1
                total += 1
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                for row in rows:
                    f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            print(f"  {db}: {start + len(chunk)}/{len(candidates)}")
    print(f"Updated {updated} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
