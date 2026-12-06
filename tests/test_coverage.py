"""Tests for the runtime coverage tool (stdlib only)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tools import coverage


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )


class NormalizationTests(unittest.TestCase):
    def test_whitespace_and_tags(self) -> None:
        text = "  <b>Hello</b>\r\n\r\nworld  "
        self.assertEqual(coverage.normalize_ws(text), "<b>Hello</b> world")
        self.assertEqual(coverage.strip_tags(coverage.normalize_ws(text)), "Hello world")

    def test_match_forms_include_plain(self) -> None:
        forms = coverage.match_forms("<i>Hello</i>  world")
        self.assertEqual(forms[-1][1], "plain")
        self.assertEqual(
            forms[-1][0], coverage.sha256_text("Hello world")
        )


class ClassifyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "work" / "source"
        self.translations = self.root / "translations" / "uk"
        self.runtime = self.root / "work" / "runtime"

        _write_jsonl(
            self.source / "events.jsonl",
            [
                {"key": "events:E1", "db": "events", "en": "The Driver boards."},
                {"key": "events:E2", "db": "events", "en": "<b>BUGS</b> and help."},
                {"key": "events:E3", "db": "events", "en": "Fixed line."},
                {"key": "events:E4", "db": "events", "en": "Regressed line."},
            ],
        )
        _write_jsonl(
            self.translations / "events.jsonl",
            [
                {"key": "events:E1", "uk": "Машиніст сходить на борт."},
                {"key": "events:E2", "uk": ""},
                {"key": "events:E3", "uk": "Виправлено."},
                {"key": "events:E4", "uk": "Регрес."},
            ],
        )

        records = [
            {"text": "The Driver boards.", "build": "b1", "scene": "level1"},
            {"text": "<b>BUGS</b> and help.", "build": "b1", "scene": "level1"},
            {"text": "A brand new English line.", "build": "b1", "scene": "level2"},
            {"text": "HIC SVNT DRACONES", "build": "b1", "scene": "level2"},
            {"text": "Fixed line.", "build": "b1", "scene": "level3"},
            {"text": "Regressed line.", "build": "b2", "scene": "level4"},
        ]
        _write_jsonl(self.runtime / "found.jsonl", records)
        (self.runtime / "fixed.tsv").write_text(
            f"{coverage.sha256_text('Fixed line.')}\tb1\tfixed in b1\n"
            f"{coverage.sha256_text('Regressed line.')}\tb1\tfixed in b1\n",
            encoding="utf-8",
        )
        coverage.append_whitelist(self.runtime, r"HIC SVNT DRACONES", "diegetic Latin")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _classify(self, include_closed: bool = True) -> list[dict]:
        return coverage.classify(
            self.runtime,
            self.source,
            self.translations,
            include_closed=include_closed,
        )

    def test_statuses(self) -> None:
        rows = self._classify()
        by_text = {row["text"]: row["status"] for row in rows}
        self.assertEqual(by_text["The Driver boards."], "patch-miss")
        self.assertEqual(by_text["<b>BUGS</b> and help."], "keyed-empty")
        self.assertEqual(by_text["A brand new English line."], "unknown")
        self.assertEqual(by_text["HIC SVNT DRACONES"], "whitelisted")
        self.assertEqual(by_text["Fixed line."], "fixed")
        self.assertEqual(by_text["Regressed line."], "regressed")

    def test_open_excludes_closed(self) -> None:
        rows = self._classify(include_closed=False)
        statuses = {row["status"] for row in rows}
        self.assertNotIn("fixed", statuses)
        self.assertNotIn("whitelisted", statuses)
        self.assertIn("patch-miss", statuses)
        self.assertIn("unknown", statuses)
        self.assertIn("regressed", statuses)

    def test_open_file_has_no_literal_newlines(self) -> None:
        rows = self._classify(include_closed=False)
        path = self.runtime / "open.tsv"
        coverage.write_open(rows, path)
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), len(rows) + 1)
        for line in lines[1:]:
            self.assertEqual(line.count("\t"), 8)


class IngestTests(unittest.TestCase):
    def test_deduplicates_across_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "work" / "runtime"
            sessions = root / "sessions"
            _write_jsonl(
                sessions / "session-1.jsonl",
                [
                    {"text": "Hello world", "scene": "level1", "path": "A/B", "build": "b1"},
                    {"text": "Hello world", "scene": "level1", "path": "A/B", "build": "b1"},
                ],
            )
            first, scanned = coverage.ingest(root, [sessions])
            second, _ = coverage.ingest(root, [sessions])
            self.assertEqual(first, 1)
            self.assertEqual(scanned, 2)
            self.assertEqual(second, 0)
            found = coverage.read_jsonl(root / "found.jsonl")
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["hash"], coverage.sha256_text("Hello world"))


if __name__ == "__main__":
    unittest.main()
