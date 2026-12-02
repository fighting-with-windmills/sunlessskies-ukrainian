#!/usr/bin/env python3
"""Blind evaluation of translation models on the project's own strings.

Builds a small stratified sample from ``work/source``, translates it with each
requested OpenCode Go model using the production prompt, and writes:

* ``work/eval/sample.jsonl``            - the English sample (local only)
* ``work/eval/results/<model>.jsonl``   - per-model translations + validity
* ``work/eval/blind.md``                - shuffled labels for blind review
* ``work/eval/mapping.json``            - label -> model (open after scoring)

Example::

    python tools/eval_models.py --models claude-haiku-5-5,gpt-6-luna,kimi-k3.1-pro,deepseek-v4.1-flash
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools import core, go_api  # noqa: E402
from tools import translate_batch as tb  # noqa: E402

EVAL_DIR = ROOT_DIR / "work" / "eval"

# database -> how many strings to take
SAMPLE_PLAN = {
    "events": 55,
    "qualities": 20,
    "code": 20,
    "ui": 15,
    "areas": 10,
    "bargains": 8,
    "prospects": 8,
}
MAX_SAMPLE_WORDS = 2600


def build_sample(source_dir: Path, seed: int) -> list[dict]:
    rng = random.Random(seed)
    sample: list[dict] = []
    words_used = 0
    for db, wanted in SAMPLE_PLAN.items():
        path = source_dir / f"{db}.jsonl"
        if not path.is_file():
            continue
        rows = [row for row in core.read_jsonl(path) if tb.word_count(row.get("en", "")) <= 90]
        rng.shuffle(rows)
        picked = 0
        for row in rows:
            words = tb.word_count(row["en"])
            if words_used + words > MAX_SAMPLE_WORDS:
                break
            sample.append(
                {
                    "db": db,
                    "key": row["key"],
                    "en": row["en"],
                    "ctx": row.get("ctx", ""),
                    "hash": row["hash"],
                    "sig": row.get("sig"),
                }
            )
            words_used += words
            picked += 1
            if picked >= wanted:
                break
    return sample


def run_model(model: str, sample: list[dict], system: str, out_path: Path, effort: str | None) -> dict:
    client = go_api.GoClient()
    batches = tb.plan_batches(sample, max_words=1100, max_items=40)
    results: list[dict] = []
    started = time.time()
    prompt_tokens = completion_tokens = 0
    cost = 0.0
    for number, batch in enumerate(batches, start=1):
        try:
            accepted, usage = tb.translate_batch(
                client,
                model,
                [{**unit, "keys": [unit["key"]]} for unit in batch],
                system,
                effort=effort,
            )
        except (go_api.GoError, ValueError) as exc:
            print(f"  {model} batch {number}: FAILED: {exc}")
            break
        prompt_tokens += usage["prompt_tokens"]
        completion_tokens += usage["completion_tokens"]
        cost += usage.get("cost_usd") or 0
        for row in batch:
            uk = accepted.get(row["en"])
            ok = uk is not None
            reason = None if ok else "not translated (missing or identical)"
            if ok:
                ok, reason = core.validate_translation(row["en"], uk, row.get("sig"))
            results.append({**row, "uk": uk or "", "valid": ok, "reason": reason})
        print(f"  {model} batch {number}/{len(batches)}: {len(accepted)}/{len(batch)}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        for row in results:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    elapsed = time.time() - started
    valid = sum(1 for row in results if row["valid"])
    print(
        f"{model}: {valid}/{len(results)} valid, ${cost:.3f}, {elapsed:.0f}s, "
        f"tokens {prompt_tokens}+{completion_tokens}"
    )
    return {
        "model": model,
        "valid": valid,
        "total": len(results),
        "cost_usd": round(cost, 4),
        "seconds": round(elapsed, 1),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
    }


def write_blind(sample: list[dict], results: dict[str, list[dict]], out_path: Path, seed: int) -> dict:
    rng = random.Random(seed)
    order = list(results)
    rng.shuffle(order)
    labels = {model: f"Модель {chr(ord('A') + i)}" for i, model in enumerate(order)}
    by_key = {model: {row["key"]: row for row in rows} for model, rows in results.items()}
    lines = [
        "# Сліпий тест перекладу",
        "",
        "Оцініть кожен варіант за 5-бальною шкалою: точність, стиль/регістр,",
        "природність української, відсутність русизмів. Не підглядайте в",
        "`mapping.json`, доки не виставите оцінки.",
        "",
    ]
    for index, row in enumerate(sample, start=1):
        lines.append(f"## {index}. [{row['db']}] {row['en']}")
        if row.get("ctx"):
            lines.append(f"*ctx: {row['ctx']}*")
        lines.append("")
        for model in order:
            uk = by_key[model].get(row["key"], {}).get("uk") or "—"
            lines.append(f"- **{labels[model]}:** {uk}")
        lines.append("")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {label: model for model, label in labels.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models",
        default="claude-haiku-5-5,gpt-6-luna,kimi-k3.1-pro,deepseek-v4.1-flash",
    )
    parser.add_argument("--source-dir", type=Path, default=ROOT_DIR / "work" / "source")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--effort", default="low", choices=["none", "minimal", "low", "medium", "high", "max"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    sample = build_sample(args.source_dir, args.seed)
    words = sum(tb.word_count(row["en"]) for row in sample)
    print(f"Sample: {len(sample)} strings, {words:,} words")
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    with open(EVAL_DIR / "sample.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for row in sample:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    if args.dry_run:
        for model in args.models.split(","):
            estimate = go_api.estimate_full_pass(words, model)
            print(f"  {model}: sample cost ~${estimate['cost_usd'] if estimate else '?'}")
        return 0

    system = tb.build_system_prompt(tb.load_glossary(), tb.load_names())
    results: dict[str, list[dict]] = {}
    summary = []
    for model in [m.strip() for m in args.models.split(",") if m.strip()]:
        out_path = EVAL_DIR / "results" / f"{model}.jsonl"
        summary.append(run_model(model, sample, system, out_path, args.effort))
        results[model] = core.read_jsonl(out_path)

    mapping = write_blind(sample, results, EVAL_DIR / "blind.md", args.seed)
    (EVAL_DIR / "mapping.json").write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (EVAL_DIR / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"\nBlind report: {EVAL_DIR / 'blind.md'}")
    print(f"Summary:      {EVAL_DIR / 'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
