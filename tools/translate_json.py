#!/usr/bin/env python3
"""Translate large JSON-valued rows in chunks.

Some ``qualities`` fields are JSON objects with dozens or hundreds of string
leaves (up to ~4 000 words). Sending one such object to a model in a single
request is unreliable: the answer gets truncated or loses keys. This tool
splits the object into sub-objects of the same shape, translates them
separately, merges the results and validates the merged JSON against the
original signature.

Example::

    python tools/translate_json.py --db qualities --model gpt-6-luna --min-words 600
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools import core, go_api  # noqa: E402
from tools import translate_batch as tb  # noqa: E402


def leaves(value, prefix: tuple[str, ...] = ()):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from leaves(item, prefix + (str(key),))
    else:
        yield prefix, value


def get_path(value, path):
    for key in path:
        value = value[key]
    return value


def build_subset(value, paths):
    out: dict = {}
    for path in paths:
        cursor = out
        for key in path[:-1]:
            cursor = cursor.setdefault(key, {})
        cursor[path[-1]] = get_path(value, path)
    return out


def merge_into(target: dict, part: dict) -> None:
    for key, value in part.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            merge_into(target[key], value)
        else:
            target[key] = value


def chunk_paths(paths, texts, max_words):
    groups: list[list[tuple[str, ...]]] = []
    current: list[tuple[str, ...]] = []
    words = 0
    for path in paths:
        count = tb.word_count(texts[path])
        if current and words + count > max_words:
            groups.append(current)
            current = []
            words = 0
        current.append(path)
        words += count
    if current:
        groups.append(current)
    return groups


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="qualities")
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--min-words", type=int, default=600)
    parser.add_argument("--chunk-words", type=int, default=500)
    parser.add_argument("--effort", default="low")
    parser.add_argument("--limit-words", type=int, default=0)
    parser.add_argument("--source-dir", type=Path, default=ROOT_DIR / "work" / "source")
    parser.add_argument("--translations", type=Path, default=ROOT_DIR / "translations" / "uk")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    source_path = args.source_dir / f"{args.db}.jsonl"
    translation_path = args.translations / f"{args.db}.jsonl"
    src = core.read_jsonl(source_path)
    rows = core.read_jsonl(translation_path)
    index = {row["key"]: row for row in rows}

    targets = []
    for row in src:
        target = index.get(row["key"])
        if target is None or (target.get("uk") or "").strip():
            continue
        if (row.get("sig") or {}).get("kind") != "json":
            continue
        words = tb.word_count(row["en"])
        if words < args.min_words:
            continue
        targets.append((row, target, words))

    total_words = sum(words for _row, _target, words in targets)
    print(f"{args.db}: {len(targets)} large JSON rows, {total_words:,} words")
    if args.dry_run or not targets:
        return 0

    client = go_api.GoClient()
    system = tb.build_system_prompt(tb.load_glossary(), tb.load_names())
    done_words = 0
    updated = 0
    spent = 0.0

    for row, target, words in targets:
        if args.limit_words and done_words >= args.limit_words:
            break
        obj = json.loads(row["en"])
        flat = list(leaves(obj))
        texts = {path: text for path, text in flat if isinstance(text, str)}
        paths = [path for path, _text in flat if isinstance(_text, str)]
        groups = chunk_paths(paths, texts, args.chunk_words)
        merged: dict = {}
        failed = False
        for number, group in enumerate(groups, start=1):
            subset = build_subset(obj, group)
            if all(not str(texts[path]).strip() for path in group):
                merge_into(merged, subset)
                continue
            subset_text = json.dumps(subset, ensure_ascii=False)
            subset_sig = core.signature(subset_text)
            unit = {
                "id": 1,
                "db": args.db,
                "ctx": row.get("ctx", "")[:120],
                "en": subset_text,
                "sig": subset_sig,
                "hash": core.sha256_text(subset_text),
            }
            try:
                accepted, usage = tb.translate_batch(
                    client, args.model, [unit], system, effort=args.effort
                )
            except (go_api.GoError, ValueError) as exc:
                print(f"  {row['key']}: chunk {number}/{len(groups)} failed: {exc}")
                failed = True
                break
            spent += usage.get("cost_usd") or 0
            translation = accepted.get(subset_text)
            if translation is None:
                print(f"  {row['key']}: chunk {number}/{len(groups)} rejected")
                failed = True
                break
            try:
                part = json.loads(translation)
            except ValueError:
                failed = True
                break
            merge_into(merged, part)
            print(f"  {row['key']}: chunk {number}/{len(groups)} ok ({len(group)} leaves)")
        if failed:
            continue
        merged_text = json.dumps(merged, ensure_ascii=False, separators=(",", ":"))
        ok, reason = core.validate_translation(row["en"], merged_text, row.get("sig"))
        if not ok:
            print(f"  {row['key']}: merged JSON rejected: {reason}")
            continue
        target["uk"] = merged_text
        updated += 1
        done_words += words
        with open(translation_path, "w", encoding="utf-8", newline="\n") as f:
            for item in rows:
                f.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")

    print(f"Updated {updated} rows, ~{done_words:,} words, ${spent:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
