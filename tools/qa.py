#!/usr/bin/env python3
"""Quality checks for the translation files beyond ``verify.py``.

``verify.py`` answers "is this row structurally valid?". ``qa.py`` answers
"is the corpus consistent?":

* the same English string must have one translation (per database);
* the glossary terms from ``docs/glossary.tsv`` are used;
* blacklisted calques/Russisms from ``docs/qa-blacklist.txt`` are absent;
* code strings that are identifiers are not translated;
* short UI labels do not grow enough to break the layout.

Output is a report with errors (must fix) and warnings (review). Exit code 1
when there are errors, or warnings with ``--strict``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools import core  # noqa: E402

GLOSSARY_PATH = ROOT_DIR / "docs" / "glossary.tsv"
BLACKLIST_PATH = ROOT_DIR / "docs" / "qa-blacklist.txt"
NAMES_PATH = ROOT_DIR / "docs" / "names.tsv"

IDENTIFIER_CTX = re.compile(
    r"LoadScene|SceneManager|get_PrefabPath|Resources\.Load|Prefabs/|\.Init\(|"
    r"GetComponent|AddComponent|Resources/",
    re.IGNORECASE,
)

TY_FORMS = re.compile(r"\b(ти|твій|твоя|твоє|твої|тебе|тобі|тобою)\b", re.IGNORECASE)
YOU_RE = re.compile(r"\byou\b", re.IGNORECASE)


def load_glossary(path: Path) -> list[tuple[str, str, str, str]]:
    rows = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split("\t")]
        while len(parts) < 4:
            parts.append("")
        rows.append(tuple(parts[:4]))
    return rows


def load_names(path: Path) -> list[tuple[str, str]]:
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


def load_blacklist(path: Path) -> list[tuple[str, str]]:
    rows = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "\t" in line:
            phrase, note = line.split("\t", 1)
        else:
            phrase, note = line, ""
        rows.append((phrase.strip(), note.strip()))
    return rows


def source_has_term(source: str, term: str) -> bool:
    if not term:
        return False
    if term[0].isupper():
        pattern = rf"(?<![A-Za-z]){re.escape(term)}(?![A-Za-z])"
        return re.search(pattern, source) is not None
    return term.lower() in source.lower()


def translation_has_term(translation: str, term: str) -> bool:
    folded = translation.casefold()
    lemma = term.casefold()
    if lemma in folded:
        return True
    if len(lemma) >= 4:  # allow simple inflection: локомотив -> локомотива
        return lemma[:4] in folded
    return False


def contains_phrase(translation: str, phrase: str) -> bool:
    """Whole-word match for a forbidden variant (avoids 'да' inside 'вода')."""
    pattern = (
        rf"(?<![0-9A-Za-z\u00C0-\u024F\u0400-\u04FF\u2019\u02BC']){re.escape(phrase)}"
        rf"(?![0-9A-Za-z\u00C0-\u024F\u0400-\u04FF])"
    )
    return re.search(pattern, translation, re.IGNORECASE) is not None


UI_STOP_TERMS = {
    "Continue", "Resume", "Back", "Exit", "Save", "Load", "Delete", "Apply",
    "Cancel", "Yes", "No", "New Game", "Load Game", "Options", "Credits",
    "Settings", "Quit", "Retry", "Restart",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=ROOT_DIR / "work" / "source")
    parser.add_argument("--translations", type=Path, default=ROOT_DIR / "translations" / "uk")
    parser.add_argument("--glossary", type=Path, default=GLOSSARY_PATH)
    parser.add_argument("--blacklist", type=Path, default=BLACKLIST_PATH)
    parser.add_argument("--names", type=Path, default=NAMES_PATH)
    parser.add_argument("--strict", action="store_true", help="Warnings are fatal")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--max-items", type=int, default=40)
    args = parser.parse_args(argv)

    glossary = load_glossary(args.glossary)
    blacklist = load_blacklist(args.blacklist)
    names = load_names(args.names)
    translations = core.load_translations(args.translations)

    source: dict[str, dict] = {}
    for path in sorted(args.source_dir.glob("*.jsonl")):
        for row in core.read_jsonl(path):
            source[row["key"]] = row

    errors: list[dict] = []
    warnings: list[dict] = []
    by_db = defaultdict(lambda: Counter())

    duplicates: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    stats = Counter()

    for key, entry in translations.items():
        uk = entry.get("uk", entry.get("translation"))
        db = key.split(":", 1)[0]
        if not isinstance(uk, str) or not uk.strip():
            by_db[db]["empty"] += 1
            continue
        src = source.get(key)
        if src is None:
            continue
        en = src["en"]
        stats["translated"] += 1

        # Empty source fields exist for explicit overrides such as
        # Quality.PluralName; they are not duplicates of one another.
        if en.strip():
            duplicates[(db, en)][uk].add(key)

        # 1. identifiers and logger output must stay English
        if db == "code" and (
            core.is_protected_code_string(en) or core.is_protected_code_key(key)
        ):
            errors.append(
                {
                    "kind": "protected",
                    "key": key,
                    "en": en,
                    "uk": uk,
                    "message": "scene name / asset path / logger message must not be translated",
                }
            )
        elif db == "code" and IDENTIFIER_CTX.search(src.get("ctx") or ""):
            errors.append(
                {
                    "kind": "identifier",
                    "key": key,
                    "ctx": src.get("ctx"),
                    "en": en,
                    "uk": uk,
                    "message": "looks like a scene/prefab identifier and must not be translated",
                }
            )

        # 2. blacklisted calques
        for phrase, note in blacklist:
            if contains_phrase(uk, phrase):
                warnings.append(
                    {
                        "kind": "calque",
                        "key": key,
                        "phrase": phrase,
                        "note": note,
                        "uk": uk[:160],
                    }
                )

        # 3. glossary coverage
        for term_en, term_uk, forbidden, note in glossary:
            if not term_en or not term_uk:
                continue
            if not source_has_term(en, term_en):
                continue
            if "no-check" in (note or ""):
                continue
            if forbidden:
                for variant in forbidden.split("|"):
                    variant = variant.strip()
                    if variant and contains_phrase(uk, variant):
                        warnings.append(
                            {
                                "kind": "glossary-forbidden",
                                "key": key,
                                "term": term_en,
                                "variant": variant,
                                "uk": uk[:160],
                            }
                        )
            if term_en in UI_STOP_TERMS:
                continue
            stems = []
            stem_match = re.search(r"stems=([^\s;]+)", note or "")
            if stem_match:
                stems = [stem for stem in stem_match.group(1).split("|") if stem]
            # Some Ukrainian terms inflect with a different stem
            # (Рубіж -> Рубежу, Рубежем), so the glossary may list stems.
            if stems:
                found = any(stem.casefold() in uk.casefold() for stem in stems)
            else:
                found = translation_has_term(uk, term_uk)
            if not found:
                warnings.append(
                    {
                        "kind": "glossary-missing",
                        "key": key,
                        "term": term_en,
                        "expected": term_uk,
                        "uk": uk[:160],
                    }
                )

        # 4. UI label growth
        if db in ("ui", "code") and len(en) < 80 and len(uk) > max(24, int(len(en) * 1.6)):
            warnings.append(
                {
                    "kind": "ui-length",
                    "key": key,
                    "en_length": len(en),
                    "uk_length": len(uk),
                    "uk": uk[:160],
                }
            )

        # 5. address consistency: English "you" should normally be "ви".
        # Direct speech in «...» may deliberately use ти, so ignore it there.
        narration = re.sub(r"«[^»]*»", " ", uk)
        if YOU_RE.search(en) and TY_FORMS.search(narration):
            warnings.append(
                {
                    "kind": "address",
                    "key": key,
                    "uk": uk[:160],
                    "message": "English uses 'you' but the translation uses ти-forms",
                }
            )

        # 6. canonical proper names must not stay in Latin script
        for name_en, _name_uk in names:
            if (
                len(name_en) >= 4
                and name_en in uk
                and re.search(
                    rf"(?<![A-Za-z]){re.escape(name_en)}(?![A-Za-z])", uk
                )
            ):
                warnings.append(
                    {
                        "kind": "name-latin",
                        "key": key,
                        "name": name_en,
                        "uk": uk[:160],
                    }
                )
                break

    # 5. duplicate consistency
    for (db, en), variants in duplicates.items():
        if len(variants) > 1:
            errors.append(
                {
                    "kind": "duplicate",
                    "db": db,
                    "en": en,
                    "count": len(variants),
                    "variants": [
                        {"uk": uk, "keys": sorted(keys)[:3]}
                        for uk, keys in list(variants.items())[:4]
                    ],
                }
            )

    errors_by_kind = Counter(item["kind"] for item in errors)
    warnings_by_kind = Counter(item["kind"] for item in warnings)

    if args.json:
        print(
            json.dumps(
                {
                    "translated": stats["translated"],
                    "errors": errors,
                    "warnings": warnings,
                    "errors_by_kind": dict(errors_by_kind),
                    "warnings_by_kind": dict(warnings_by_kind),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"Translated rows checked: {stats['translated']}")
        print(f"Errors:   {len(errors)}  {dict(errors_by_kind)}")
        print(f"Warnings: {len(warnings)}  {dict(warnings_by_kind)}")
        for title, items in (("Errors", errors), ("Warnings", warnings)):
            if not items:
                continue
            print(f"\n{title}:")
            for item in items[: args.max_items]:
                if item["kind"] == "duplicate":
                    print(f"  duplicate [{item['db']}] {item['en'][:70]!r} -> {item['count']} variants")
                    for variant in item["variants"]:
                        print(f"      {variant['uk'][:70]!r}  ({variant['keys'][0]})")
                elif item["kind"] == "identifier":
                    print(f"  identifier {item['key']}: {item['en'][:60]!r} -> {item['uk'][:60]!r}")
                elif item["kind"] == "calque":
                    print(f"  calque {item['key']}: {item['phrase']!r} in {item['uk'][:60]!r}")
                elif item["kind"] == "glossary-missing":
                    print(f"  glossary {item['key']}: expected {item['expected']!r} in {item['uk'][:60]!r}")
                elif item["kind"] == "glossary-forbidden":
                    print(f"  glossary {item['key']}: forbidden {item['variant']!r} in {item['uk'][:60]!r}")
                else:
                    print(f"  {item['kind']} {item.get('key')}: {item.get('uk', '')[:70]!r}")
            if len(items) > args.max_items:
                print(f"  ... {len(items) - args.max_items} more")

    if errors:
        return 1
    if warnings and args.strict:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
