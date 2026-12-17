#!/usr/bin/env python3
"""Batch-translate untranslated JSONL rows through the OpenCode Go API.

The script owns the mechanical part of the pipeline:

* collects rows whose ``uk`` is still empty;
* de-duplicates identical English strings inside a database (the same string
  appears in hundreds of events, so it is paid for and reviewed once);
* sends small batches with the style guide and glossary attached;
* validates every answer with :func:`tools.core.validate_translation`
  (tags, placeholders, JSON structure) and repairs the rejected items once;
* writes each finished batch back to ``translations/uk/<db>.jsonl`` so the run
  is resumable, and logs tokens/cost to ``work/translate/usage.jsonl``.

Examples::

    python tools/translate_batch.py --all --dry-run
    python tools/translate_batch.py --db code --model claude-haiku-5-5
    python tools/translate_batch.py --db events --model kimi-k3.1-pro --limit-words 20000
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools import core, go_api  # noqa: E402

GLOSSARY_PATH = ROOT_DIR / "docs" / "glossary.tsv"
NAMES_PATH = ROOT_DIR / "docs" / "names.tsv"
STYLE_GUIDE_PATH = ROOT_DIR / "docs" / "style-guide.md"
USAGE_LOG = ROOT_DIR / "work" / "translate" / "usage.jsonl"

WORD_RE = re.compile(r"[0-9A-Za-z\u00C0-\u024F\u0400-\u04FF][0-9A-Za-z\u00C0-\u024F\u0400-\u04FF'’\-]*")
TAG_RE = re.compile(r"<[^>]+>")
PLACEHOLDER_RE = re.compile(r"\[(?:qvd|dir):[^\]]+\]|\[COMPLETE\]|\[ALWAYS\]")


def word_count(text: str) -> int:
    return len(WORD_RE.findall(PLACEHOLDER_RE.sub(" ", TAG_RE.sub(" ", text))))


# ---------------------------------------------------------------------------
# Prompts


STYLE_RULES = """\
Ти — професійний український літературний перекладач. Перекладаєш гру
Sunless Skies: Sovereign Edition (вікторіанський «космічний стимпанк»,
всесвіт Fallen London). Потрібен живий літературний текст, а не калька.

РЕГІСТРИ (обирай за мовцем і контекстом):
1. Аристократія, Альбіон, Судді — високий стиль кінця XIX — початку XX ст.:
   «добродію», «вельмишановний», «ласкаве панство», складніший синтаксис.
2. Бюрократія, Міністерство Суспільної Пристойності — архаїчний канцелярит:
   «присутствіє», «відомство», «циркуляр», «належить засвідчити».
3. Низи, робітники, контрабандисти — колоритна розмовна мова початку XX ст.:
   «неборак», «бевзь», «подейкують», «халепа», «самовар», «рура».
4. Оповідь, містика, описи — класична перекладацька школа: образність,
   багатство синонімів, «направду», «химерний», «потойбіччя», «моторошний».

ОБОВ'ЯЗКОВО:
- Ніяких русизмів, кальок і суржику («являється», «приймати участь»,
  «на протязі», «слідуючий», «в якості», «співпадати» — заборонено).
- Збережи теги <i>, <b>, <color=...>, плейсхолдери [qvd:...], [dir:...],
  [COMPLETE], [ALWAYS], {0}, переноси \\n та подвійні пробіли на початку.
- Якщо рядок — JSON (починається з { або [), збережи структуру, ключі й типи;
  перекладай лише рядкові значення.
- Не перекладай технічні ідентифікатори: назви сцен, шляхи Prefabs/...,
  імена класів, ключі словників. Якщо сумніваєшся — поверни оригінал.
- Власні назви (імена людей, кораблів із префіксами HML/HMS, топоніми) не
  перекладай і не переінакшуй: «HML Wolverhampton» лишається «HML
  Wolverhampton», якщо назви немає в глосарії.
- Послідовно звертайся до гравця на «ви» (мала літера), якщо в оригіналі
  немає звання.
- Якщо стать персонажа вказана в оригіналі (she/he), узгоджуй із нею
  дієслова, дієприкметники й займенники; не змішуй роди в межах речення.
- Не додавай пояснень, коментарів чи лапок навколо перекладу.
- Українська пунктуація: «лапки», тире —, три крапки …
- Звертання до гравця — «ви» (мала літера), якщо в оригіналі немає звання.

Відповідь — ЛИШЕ валідний JSON без markdown:
{"items":[{"id":1,"uk":"..."}]}
"""


def load_glossary(path: Path = GLOSSARY_PATH) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split("\t")]
        while len(parts) < 4:
            parts.append("")
        rows.append((parts[0], parts[1], parts[2], parts[3]))
    return rows


def build_system_prompt(
    glossary: list[tuple[str, str, str, str]],
    names: list[tuple[str, str]] | None = None,
) -> str:
    lines = [STYLE_RULES, "\nГЛОСАРІЙ (вживай саме ці відповідники):"]
    for en, uk, forbidden, _note in glossary:
        if not en or not uk:
            continue
        extra = f" (не: {forbidden})" if forbidden else ""
        lines.append(f"- {en} → {uk}{extra}")
    if names:
        lines.append("\nВЛАСНІ НАЗВИ (канонічні форми, відмінюй за потреби):")
        for en, uk in names:
            lines.append(f"- {en} → {uk}")
    return "\n".join(lines)


def load_names(path: Path = NAMES_PATH) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "\t" not in line:
            continue
        en, uk = line.split("\t", 1)
        rows.append((en.strip(), uk.strip()))
    return rows


def build_user_prompt(items: list[dict]) -> str:
    payload = [
        {
            "id": item["id"],
            "db": item.get("db", ""),
            "ctx": (item.get("ctx") or "")[:160],
            "en": item["en"],
        }
        for item in items
    ]
    return json.dumps({"items": payload}, ensure_ascii=False, indent=1)


_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def parse_response(text: str) -> dict[int, str]:
    """Extract ``{id: uk}`` from a model answer, tolerating fences and prose."""
    cleaned = _FENCE_RE.sub("", text.strip())
    candidates = [cleaned]
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        candidates.append(cleaned[start:end + 1])
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start >= 0 and end > start:
        candidates.append(cleaned[start:end + 1])

    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict) and "items" in data:
            data = data["items"]
        if isinstance(data, dict) and "id" in data:
            data = [data]
        if isinstance(data, list):
            out: dict[int, str] = {}
            for entry in data:
                if not isinstance(entry, dict):
                    continue
                try:
                    item_id = int(entry["id"])
                except (KeyError, TypeError, ValueError):
                    continue
                uk = entry.get("uk", entry.get("translation"))
                if isinstance(uk, str):
                    out[item_id] = uk
            if out:
                return out
        if isinstance(data, dict):
            out = {}
            for key, value in data.items():
                try:
                    out[int(key)] = value
                except (TypeError, ValueError):
                    continue
            if out:
                return out
    raise ValueError("no JSON items in the response")


# ---------------------------------------------------------------------------
# Batching


def make_units(
    db: str,
    source_rows: list[dict],
    translation_rows: dict[str, dict],
    *,
    dedupe: bool,
) -> list[dict]:
    """Return pending translation units (one per unique source string)."""
    units: dict[str, dict] = {}
    for row in source_rows:
        key = row["key"]
        target = translation_rows.get(key)
        if target is None:
            continue
        if isinstance(target.get("uk"), str) and target["uk"].strip():
            continue
        en = row.get("en", "")
        if not en.strip():
            continue
        if db == core.CODE_DB and (
            core.is_protected_code_string(en) or core.is_protected_code_key(key)
        ):
            continue
        group_key = en if dedupe else key
        unit = units.get(group_key)
        if unit is None:
            unit = {
                "en": en,
                "db": db,
                "ctx": row.get("ctx", ""),
                "sig": row.get("sig"),
                "hash": row.get("hash"),
                "keys": [],
            }
            units[group_key] = unit
        unit["keys"].append(key)
    return list(units.values())


def plan_batches(units: list[dict], max_words: int, max_items: int) -> list[list[dict]]:
    batches: list[list[dict]] = []
    current: list[dict] = []
    words = 0
    for unit in units:
        unit_words = word_count(unit["en"])
        if current and (words + unit_words > max_words or len(current) >= max_items):
            batches.append(current)
            current = []
            words = 0
        current.append(unit)
        words += unit_words
        if unit_words > max_words:  # a single very long string
            batches.append(current)
            current = []
            words = 0
    if current:
        batches.append(current)
    return batches


# ---------------------------------------------------------------------------
# Translation


def translate_batch(
    client: go_api.GoClient,
    model: str,
    units: list[dict],
    system: str,
    *,
    temperature: float = 0.3,
    retries: int = 3,
    max_tokens: int = 32768,
    effort: str | None = "low",
) -> tuple[dict[str, str], dict]:
    """Translate one batch; return (source text -> uk, usage stats)."""
    items = [
        {
            "id": index,
            "db": unit["db"],
            "ctx": unit["ctx"],
            "en": unit["en"],
            "sig": unit["sig"],
            "hash": unit["hash"],
        }
        for index, unit in enumerate(units, start=1)
    ]
    system_prompt = system
    user_prompt = build_user_prompt(items)
    prompt_tokens = completion_tokens = 0
    allowance = None
    extra = {"reasoning_effort": effort} if effort else None

    def call(system_text: str, user_text: str, budget: int) -> dict[int, str]:
        nonlocal prompt_tokens, completion_tokens, allowance
        last_error: object = None
        attempts = max(2, retries)
        for attempt in range(attempts):
            try:
                result = client.chat(
                    model,
                    system_text,
                    user_text,
                    temperature=temperature,
                    max_tokens=budget,
                    extra=extra,
                )
            except go_api.GoError as exc:
                last_error = exc
                if exc.status is None or exc.status in (429, 500, 502, 503, 504):
                    time.sleep(3 * (attempt + 1))
                    continue
                raise
            prompt_tokens += result.prompt_tokens
            completion_tokens += result.completion_tokens
            allowance = result.allowance or allowance
            if not (result.text or "").strip():
                # Reasoning models can spend the whole budget on thinking.
                budget = min(budget * 2, 131072)
                last_error = "empty response"
                continue
            try:
                parsed = parse_response(result.text)
            except ValueError as exc:
                last_error = exc
                user_text = (
                    user_text
                    + "\n\nПоверни відповідь ЛИШЕ як JSON-об'єкт з полем items."
                )
                continue
            if parsed:
                return parsed
            last_error = "empty items"
        raise ValueError(f"no JSON items after {attempts} attempts: {last_error}")

    by_id = call(system_prompt, user_prompt, max_tokens)

    accepted: dict[str, str] = {}
    problems: list[tuple[dict, str]] = []
    identity = 0
    for index, unit in enumerate(units, start=1):
        uk = by_id.get(index)
        if uk is None:
            problems.append((unit, "missing from the answer"))
            continue
        if uk.strip() == unit["en"].strip():
            identity += 1
            continue
        ok, reason = core.validate_translation(unit["en"], uk, unit["sig"])
        if not ok:
            problems.append((unit, reason or "invalid"))
            continue
        accepted[unit["en"]] = uk

    if problems:
        repair_items = [
            {"id": index, "db": unit["db"], "ctx": unit["ctx"], "en": unit["en"]}
            for index, (unit, _reason) in enumerate(problems, start=1)
        ]
        repair_payload = {
            "instructions": (
                "Переклади ці рядки заново. Поле reason пояснює, що саме було "
                "не так у попередній відповіді. Поверни JSON-об'єкт з полем "
                "items, де кожен елемент має id та uk."
            ),
            "problems": [
                {"id": index, "reason": reason}
                for index, (_unit, reason) in enumerate(problems, start=1)
            ],
            "items": repair_items,
        }
        repair_prompt = json.dumps(repair_payload, ensure_ascii=False, indent=1)
        fixed = call(system_prompt, repair_prompt, max_tokens)
        for index, (unit, reason) in enumerate(problems, start=1):
            uk = fixed.get(index)
            if uk is None:
                continue
            ok, _ = core.validate_translation(unit["en"], uk, unit["sig"])
            if ok:
                accepted[unit["en"]] = uk

    usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cost_usd": go_api.cost_usd(model, prompt_tokens, completion_tokens),
        "allowance": allowance,
        "identity": identity,
    }
    return accepted, usage


# ---------------------------------------------------------------------------
# Files


def load_translation_rows(path: Path) -> tuple[list[dict], dict[str, dict]]:
    rows = core.read_jsonl(path)
    return rows, {row["key"]: row for row in rows}


def write_translation_rows(path: Path, rows: list[dict]) -> None:
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    core.write_bytes_atomic(path, text.encode("utf-8"))


def append_usage_log(record: dict) -> None:
    USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(USAGE_LOG, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# CLI


PRIORITY = ["ui", "code", "areas", "exchanges", "settings", "bargains", "prospects",
            "personas", "domiciles", "qualities", "events"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--db", action="append", help="database to translate (repeatable)")
    target.add_argument("--all", action="store_true", help="all databases, easiest first")
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--source-dir", type=Path, default=ROOT_DIR / "work" / "source")
    parser.add_argument("--translations", type=Path, default=ROOT_DIR / "translations" / "uk")
    parser.add_argument("--glossary", type=Path, default=GLOSSARY_PATH)
    parser.add_argument("--max-words", type=int, default=1200)
    parser.add_argument("--max-items", type=int, default=60)
    parser.add_argument("--limit-words", type=int, default=0, help="stop after this many new source words")
    parser.add_argument("--temperature", type=float, default=0.3)
    parser.add_argument("--effort", default="low", choices=["none", "minimal", "low", "medium", "high", "max"],
                        help="Reasoning effort for thinking models")
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--no-dedupe", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json-report", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    dbs = args.db or ([db for db in PRIORITY if (args.source_dir / f"{db}.jsonl").is_file()] if args.all else [])
    if not dbs:
        print("No databases selected.")
        return 2

    glossary = load_glossary(args.glossary)
    system = build_system_prompt(glossary, load_names())

    total_units = total_words = 0
    plans: list[tuple[str, Path, list[dict], list[dict], dict[str, dict]]] = []
    for db in dbs:
        source_path = args.source_dir / f"{db}.jsonl"
        translation_path = args.translations / f"{db}.jsonl"
        if not source_path.is_file() or not translation_path.is_file():
            print(f"  {db}: skipped (missing source or translation file)")
            continue
        source_rows = core.read_jsonl(source_path)
        rows, index = load_translation_rows(translation_path)
        units = make_units(db, source_rows, index, dedupe=not args.no_dedupe)
        if not units:
            print(f"  {db}: nothing to do")
            continue
        words = sum(word_count(unit["en"]) for unit in units)
        total_units += len(units)
        total_words += words
        plans.append((db, translation_path, rows, units, index))
        print(f"  {db}: {len(units)} units, {words:,} words")

    if not plans:
        print("Nothing to translate.")
        return 0

    print(f"\nTotal: {total_units:,} unique strings, {total_words:,} words")
    if args.dry_run:
        print("\nEstimated full-pass cost (for the whole pending volume):")
        for model in ("claude-haiku-5-5", "gpt-6-luna", "deepseek-v4.1-flash",
                      "deepseek-v4-pro", "kimi-k3.1-pro", "gemini-4-argon"):
            estimate = go_api.estimate_full_pass(total_words, model)
            if estimate:
                print(
                    f"  {model:<22} ~${estimate['cost_usd']:<7} "
                    f"({estimate['monthly_share_percent']}% of Go, "
                    f"{estimate['passes_per_month']} passes/month)"
                )
        print("\nDry run: nothing sent.")
        return 0

    client = go_api.GoClient()
    done_words = 0
    report: list[dict] = []

    def split_translate(batch: list[dict]) -> tuple[dict[str, str], dict]:
        """Translate one batch; split it in halves if the model keeps failing."""
        try:
            return translate_batch(
                client,
                args.model,
                batch,
                system,
                temperature=args.temperature,
                retries=args.retries,
                effort=args.effort,
            )
        except (go_api.GoError, ValueError) as exc:
            if len(batch) <= 1:
                raise
            middle = len(batch) // 2
            print(f"    splitting {len(batch)} -> {middle}+{len(batch) - middle} after {exc}")
            left, left_usage = split_translate(batch[:middle])
            right, right_usage = split_translate(batch[middle:])
            merged = dict(left)
            merged.update(right)
            usage: dict = {}
            for key in set(left_usage) | set(right_usage):
                if key == "allowance":
                    usage[key] = right_usage.get(key) or left_usage.get(key)
                else:
                    usage[key] = (left_usage.get(key) or 0) + (right_usage.get(key) or 0)
            return merged, usage

    for db, translation_path, rows, units, index in plans:
        if args.limit_words and done_words >= args.limit_words:
            break
        batches = plan_batches(units, args.max_words, args.max_items)
        print(f"\n{db}: {len(batches)} batches")
        written = 0
        for number, batch in enumerate(batches, start=1):
            if args.limit_words and done_words >= args.limit_words:
                break
            batch_words = sum(word_count(unit["en"]) for unit in batch)
            try:
                accepted, usage = split_translate(batch)
            except (go_api.GoError, ValueError) as exc:
                detail = ""
                body = getattr(exc, "body", "")
                if body:
                    detail = f": {body[:300]}"
                print(f"  batch {number}/{len(batches)}: FAILED: {exc}{detail}")
                report.append({"db": db, "batch": number, "error": str(exc)})
                continue

            applied = 0
            for unit in batch:
                uk = accepted.get(unit["en"])
                if uk is None:
                    continue
                for key in unit["keys"]:
                    row = index.get(key)
                    if row is None:
                        continue
                    row["uk"] = uk
                    row["hash"] = unit["hash"]
                    row["sig"] = unit["sig"]
                    applied += 1
            if applied:
                write_translation_rows(translation_path, rows)
                written += applied

            done_words += batch_words
            cost = usage.get("cost_usd")
            money = f"${cost:.4f}" if cost is not None else "n/a"
            print(
                f"  batch {number}/{len(batches)}: {batch_words:,} words, "
                f"{len(accepted)}/{len(batch)} translated, {applied} keys, {money}"
            )
            report.append(
                {
                    "db": db,
                    "batch": number,
                    "words": batch_words,
                    "accepted": len(accepted),
                    "requested": len(batch),
                    "keys": applied,
                    **usage,
                }
            )
            append_usage_log(
                {
                    "at": datetime.now(timezone.utc).isoformat(),
                    "model": args.model,
                    "db": db,
                    "batch": number,
                    "words": batch_words,
                    "accepted": len(accepted),
                    "requested": len(batch),
                    **usage,
                }
            )
        print(f"  {db}: {written} keys updated")

    spent = sum(r.get("cost_usd") or 0 for r in report if "cost_usd" in r)
    print(f"\nDone: {done_words:,} source words, ~${spent:.3f}")
    if args.json_report:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        args.json_report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
