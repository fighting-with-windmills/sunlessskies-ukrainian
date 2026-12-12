"""Officer HUD slots use Quality.Name as a switch key in code.

The translated quality names and the translated code literals must match, or
OfficerHudPresenter cannot assign the officer icons.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tools import core

ROOT = Path(__file__).resolve().parents[1]

CODE_TO_QUALITY = {
    "code:54aa9f7df3de3a47": 131168,  # First Officer
    "code:5382776cd51dcb7e": 131171,  # Quartermaster
    "code:910e6dadb3c51a9b": 131170,  # Signaller
    "code:a6548c898b826485": 131169,  # Chief Engineer
    "code:612a2d03fcae41b8": 131172,  # Mascot
}


def load(path: Path) -> dict[str, dict]:
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            rows[row["key"]] = row
    return rows


class OfficerSlotTests(unittest.TestCase):
    def test_code_switch_matches_quality_names(self) -> None:
        code = load(ROOT / "translations" / "uk" / "code.jsonl")
        qualities = load(ROOT / "translations" / "uk" / "qualities.jsonl")
        for code_key, quality_id in CODE_TO_QUALITY.items():
            quality_key = f"qualities:Quality#{quality_id}.Name"
            self.assertIn(code_key, code)
            self.assertIn(quality_key, qualities)
            self.assertTrue(code[code_key]["uk"].strip())
            self.assertEqual(
                code[code_key]["uk"],
                qualities[quality_key]["uk"],
                f"Officer slot mismatch for {quality_key}",
            )

    def test_slot_literals_are_patchable(self) -> None:
        for text in (
            "First Officer",
            "Quartermaster",
            "Signaller",
            "Chief Engineer",
            "Mascot",
        ):
            self.assertFalse(
                core.is_protected_code_string(text),
                f"{text} must stay patchable: OfficerHudPresenter compares it "
                "with the translated Quality.Name",
            )


if __name__ == "__main__":
    unittest.main()
