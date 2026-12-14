"""Translation text must not contain stress marks or unsupported scripts."""

from __future__ import annotations

import json
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DISALLOWED_RANGES = (
    (0x3040, 0x30FF),  # Hiragana + Katakana
    (0x4E00, 0x9FFF),  # CJK unified ideographs
    (0xAC00, 0xD7AF),  # Hangul syllables
)


class TranslationGlyphTests(unittest.TestCase):
    def test_no_stress_marks_or_unsupported_scripts(self) -> None:
        problems: list[str] = []
        for path in sorted((ROOT / "translations" / "uk").glob("*.jsonl")):
            for lineno, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1
            ):
                if not line.strip():
                    continue
                row = json.loads(line)
                uk = row.get("uk") or ""
                for ch in uk:
                    if unicodedata.category(ch).startswith("M") or any(
                        low <= ord(ch) <= high for low, high in DISALLOWED_RANGES
                    ):
                        problems.append(
                            f"{path.name}:{lineno}:{row['key']}:U+{ord(ch):04X}"
                        )
                        break
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
