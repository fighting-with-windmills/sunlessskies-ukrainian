"""Runtime coverage: ingest probe/OCR findings and turn them into a work queue.

The probe writes raw JSONL records; this tool matches them against the
extracted source corpus and produces ``work/runtime/open.tsv``.  The release
gate already refuses to publish while that file is non-empty.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "work" / "runtime"
SOURCE = ROOT / "work" / "source"
TRANSLATIONS = ROOT / "translations" / "uk"
PROBE_DEFAULT = Path(r"D:\Games\SunlessSkies_t\BepInEx\probe")

FOUND = "found.jsonl"
OPEN = "open.tsv"
WHITELIST = "whitelist.tsv"
FIXED = "fixed.tsv"
SESSIONS = "sessions"

STATUSES = (
    "patch-miss",
    "keyed-empty",
    "unknown",
    "regressed",
)
CLOSED = ("fixed", "whitelisted")

TAG_RE = re.compile(r"<[^>]*>")
WS_RE = re.compile(r"\s+")


# --------------------------------------------------------------------------- #
# Text normalisation
# --------------------------------------------------------------------------- #


def sha256_text(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_unicode(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def normalize_ws(text: str) -> str:
    return WS_RE.sub(" ", normalize_unicode(text)).strip()


def strip_tags(text: str) -> str:
    return TAG_RE.sub("", text)


def match_forms(text: str) -> list[tuple[str, str]]:
    """Return (hash, form) candidates from most to least exact."""
    text = normalize_unicode(text)
    normalized = normalize_ws(text)
    plain = strip_tags(normalized)
    return [
        (sha256_text(text), "exact"),
        (sha256_text(normalized), "normalized"),
        (sha256_text(plain), "plain"),
    ]


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"{path}:{line_number}: invalid JSON: {exc}") from exc
        if isinstance(value, dict):
            rows.append(value)
    return rows


def append_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def load_sources(source_dir: Path = SOURCE) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Build exact / normalized / plain text indexes keyed by SHA-256."""
    indexes: dict[str, dict[str, list[dict[str, Any]]]] = {
        "exact": {},
        "normalized": {},
        "plain": {},
    }
    for path in sorted(source_dir.glob("*.jsonl")):
        for row in read_jsonl(path):
            en = row.get("en")
            if not isinstance(en, str) or not en:
                continue
            key = row.get("key") or ""
            db = row.get("db") or key.split(":", 1)[0]
            item = {"key": key, "db": db, "en": en}
            for form, value in (
                ("exact", en),
                ("normalized", normalize_ws(en)),
                ("plain", strip_tags(normalize_ws(en))),
            ):
                digest = sha256_text(value)
                indexes[form].setdefault(digest, []).append(item)
    return indexes


def load_translations(directory: Path = TRANSLATIONS) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(directory.glob("*.jsonl")):
        for row in read_jsonl(path):
            key = row.get("key")
            uk = row.get("uk")
            if isinstance(key, str) and isinstance(uk, str):
                result[key] = uk
    return result


def load_whitelist(path: Path) -> list[tuple[re.Pattern[str], str]]:
    rules: list[tuple[re.Pattern[str], str]] = []
    if not path.is_file():
        return rules
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t", 1)
        pattern = parts[0]
        reason = parts[1] if len(parts) > 1 else ""
        try:
            rules.append((re.compile(pattern), reason))
        except re.error as exc:
            raise SystemExit(f"{path}:{line_number}: bad regex: {exc}") from exc
    return rules


def load_fixed(path: Path) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    if not path.is_file():
        return result
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        digest, build = parts[0].strip(), parts[1].strip()
        note = parts[2] if len(parts) > 2 else ""
        if digest:
            result[digest] = {"build": build or "*", "note": note}
    return result


# --------------------------------------------------------------------------- #
# Ingest
# --------------------------------------------------------------------------- #


def default_sources(root: Path) -> list[Path]:
    paths = [root / SESSIONS, PROBE_DEFAULT]
    return [path for path in paths if path.is_dir()]


def ingest(root: Path = RUNTIME, sources: list[Path] | None = None) -> tuple[int, int]:
    """Append new probe records to found.jsonl. Returns (new, scanned)."""
    found_path = root / FOUND
    existing = read_jsonl(found_path)
    seen = {
        (
            row.get("hash"),
            row.get("scene") or "",
            row.get("path") or "",
            row.get("build") or "",
        )
        for row in existing
    }

    directories = sources if sources is not None else default_sources(root)
    new_rows: list[dict[str, Any]] = []
    scanned = 0
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.jsonl")):
            if path.name.startswith("."):
                continue
            for row in read_jsonl(path):
                text = row.get("text")
                if not isinstance(text, str) or not text.strip():
                    continue
                scanned += 1
                digest = row.get("hash")
                if not isinstance(digest, str) or not digest:
                    digest = sha256_text(text)
                record = {
                    "ts": row.get("ts"),
                    "build": row.get("build") or "",
                    "source": row.get("source") or "probe",
                    "scene": row.get("scene") or "",
                    "path": row.get("path") or "",
                    "text": text,
                    "hash": digest,
                }
                key = (record["hash"], record["scene"], record["path"], record["build"])
                if key in seen:
                    continue
                seen.add(key)
                new_rows.append(record)

    appended = append_jsonl(found_path, new_rows)
    return appended, scanned


# --------------------------------------------------------------------------- #
# Classification
# --------------------------------------------------------------------------- #


def _match_source(
    text: str, indexes: dict[str, dict[str, list[dict[str, Any]]]]
) -> tuple[list[dict[str, Any]], str]:
    for digest, form in match_forms(text):
        hits = indexes.get(form, {}).get(digest)
        if hits:
            return hits, form
    return [], "unknown"


def classify(
    root: Path = RUNTIME,
    source_dir: Path = SOURCE,
    translations_dir: Path = TRANSLATIONS,
    *,
    include_closed: bool = False,
) -> list[dict[str, Any]]:
    indexes = load_sources(source_dir)
    translations = load_translations(translations_dir)
    whitelist = load_whitelist(root / WHITELIST)
    fixed = load_fixed(root / FIXED)
    records = read_jsonl(root / FOUND)

    grouped: dict[str, dict[str, Any]] = {}
    for record in records:
        text = record.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        digest = record.get("hash")
        if not isinstance(digest, str) or not digest:
            digest = sha256_text(text)
        group = grouped.setdefault(
            digest,
            {
                "hash": digest,
                "text": text,
                "count": 0,
                "builds": set(),
                "scene": "",
                "path": "",
            },
        )
        group["count"] += 1
        if record.get("build"):
            group["builds"].add(str(record["build"]))
        if not group["scene"] and record.get("scene"):
            group["scene"] = str(record["scene"])
        if not group["path"] and record.get("path"):
            group["path"] = str(record["path"])

    rows: list[dict[str, Any]] = []
    for digest, group in grouped.items():
        text = group["text"]
        matches, form = _match_source(text, indexes)
        keys = [item["key"] for item in matches]
        dbs = sorted({item["db"] for item in matches})
        translated = any(translations.get(key, "").strip() for key in keys)

        status: str
        note: str
        if any(rule.search(text) for rule, _ in whitelist):
            status = "whitelisted"
            note = "whitelist"
        elif digest in fixed:
            entry = fixed[digest]
            build = entry["build"]
            observed = sorted(group["builds"])
            if build == "*" or not observed or build in observed:
                status = "fixed"
            else:
                status = "regressed"
            note = entry.get("note") or ""
        elif matches:
            if translated:
                status = "patch-miss"
                note = f"matched {form}; translation exists"
            else:
                status = "keyed-empty"
                note = f"matched {form}; no translation"
        else:
            status = "unknown"
            note = "not in corpus"

        row = {
            "status": status,
            "hash": digest,
            "count": group["count"],
            "build": ",".join(sorted(group["builds"])),
            "scene": group["scene"],
            "path": group["path"],
            "keys": keys,
            "dbs": dbs,
            "text": text,
            "note": note,
        }
        if status in CLOSED and not include_closed:
            continue
        rows.append(row)

    rows.sort(key=lambda row: (STATUSES.index(row["status"]) if row["status"] in STATUSES else 99, row["hash"]))
    return rows


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #


def _clean(value: str) -> str:
    return value.replace("\t", " ").replace("\r", " ").replace("\n", " ")


def write_open(rows: list[dict[str, Any]], path: Path = RUNTIME / OPEN) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(
            "status\thash\tcount\tbuild\tscene\tpath\tkeys\ttext\tnote\n"
        )
        for row in rows:
            handle.write(
                "\t".join(
                    [
                        row["status"],
                        row["hash"],
                        str(row["count"]),
                        _clean(row["build"]),
                        _clean(row["scene"]),
                        _clean(row["path"]),
                        _clean(",".join(row["keys"])),
                        json.dumps(row["text"], ensure_ascii=False),
                        _clean(row["note"]),
                    ]
                )
                + "\n"
            )
    return len(rows)


def counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    result: dict[str, int] = {status: 0 for status in STATUSES + CLOSED}
    for row in rows:
        result[row["status"]] = result.get(row["status"], 0) + 1
    return result


def print_report(rows: list[dict[str, Any]], *, as_json: bool = False) -> None:
    summary = counts(rows)
    if as_json:
        print(
            json.dumps(
                {
                    "counts": summary,
                    "rows": rows,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    total = sum(summary.values())
    print(f"Runtime findings: {total}")
    for status in STATUSES + CLOSED:
        print(f"  {status:12s} {summary.get(status, 0)}")
    for status in ("patch-miss", "keyed-empty", "unknown", "regressed"):
        items = [row for row in rows if row["status"] == status]
        if not items:
            continue
        print(f"\n{status} ({len(items)}):")
        for row in items[:20]:
            print(f"  {row['hash'][:12]}  {row['text'][:100]!r}")
            if row["keys"]:
                print(f"              {', '.join(row['keys'][:2])}")


def append_whitelist(root: Path, pattern: str, reason: str) -> None:
    try:
        re.compile(pattern)
    except re.error as exc:
        raise SystemExit(f"bad regex: {exc}") from exc
    path = root / WHITELIST
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{pattern}\t{reason}\n")


def append_fixed(root: Path, digest: str, build: str, note: str) -> None:
    path = root / FIXED
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{digest}\t{build or '*'}\t{note}\n")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    ingest_parser = sub.add_parser("ingest", help="Import probe/OCR session JSONL into found.jsonl")
    ingest_parser.add_argument("--runtime", type=Path, default=RUNTIME)
    ingest_parser.add_argument("--from", dest="sources", type=Path, action="append", default=None)

    report_parser = sub.add_parser("report", help="Classify findings and print a report")
    report_parser.add_argument("--runtime", type=Path, default=RUNTIME)
    report_parser.add_argument("--source", type=Path, default=SOURCE)
    report_parser.add_argument("--translations", type=Path, default=TRANSLATIONS)
    report_parser.add_argument("--json", action="store_true")

    open_parser = sub.add_parser("open", help="Write work/runtime/open.tsv")
    open_parser.add_argument("--runtime", type=Path, default=RUNTIME)
    open_parser.add_argument("--source", type=Path, default=SOURCE)
    open_parser.add_argument("--translations", type=Path, default=TRANSLATIONS)
    open_parser.add_argument("--check", action="store_true", help="Exit 1 when open findings exist")

    whitelist_parser = sub.add_parser("whitelist", help="Allow an intentional Latin string")
    whitelist_parser.add_argument("--pattern", required=True)
    whitelist_parser.add_argument("--reason", default="intentional Latin")
    whitelist_parser.add_argument("--runtime", type=Path, default=RUNTIME)

    close_parser = sub.add_parser("close", help="Mark a finding as fixed for a build")
    close_parser.add_argument("--hash", required=True)
    close_parser.add_argument("--build", default="*")
    close_parser.add_argument("--note", default="")
    close_parser.add_argument("--runtime", type=Path, default=RUNTIME)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "ingest":
        appended, scanned = ingest(args.runtime, args.sources)
        print(f"Scanned {scanned} record(s); appended {appended} new finding(s).")
        return 0

    if args.command == "report":
        rows = classify(args.runtime, args.source, args.translations, include_closed=True)
        print_report(rows, as_json=args.json)
        return 0

    if args.command == "open":
        rows = classify(args.runtime, args.source, args.translations, include_closed=False)
        count = write_open(rows, args.runtime / OPEN)
        print(f"Wrote {count} open finding(s) to {args.runtime / OPEN}.")
        if count:
            print_report(rows)
        if args.check and count:
            return 1
        return 0

    if args.command == "whitelist":
        append_whitelist(args.runtime, args.pattern, args.reason)
        print(f"Whitelisted: {args.pattern}")
        return 0

    if args.command == "close":
        append_fixed(args.runtime, args.hash, args.build, args.note)
        print(f"Marked {args.hash[:12]} fixed for build {args.build or '*'}.")
        return 0

    raise SystemExit(f"unknown command {args.command!r}")


if __name__ == "__main__":
    raise SystemExit(main())
