"""Code string literals that are compared with translated Quality.Name values.

Most literals that mirror a quality name are already translated in the code
corpus (``Date``, ``Terror``, the officer slots).  These tests pin the two
remaining cases and the chart-only region aliases.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tools import core, managed

ROOT = Path(__file__).resolve().parents[1]

LUCK_ID = 432
AFFILIATION_IDS = (131167, 131173, 131174, 131175)


def load(path: Path) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            rows[row["key"]] = row
    return rows


class QualityNameLiteralTests(unittest.TestCase):
    def setUp(self) -> None:
        self.code = load(ROOT / "translations" / "uk" / "code.jsonl")
        self.qualities = load(ROOT / "translations" / "uk" / "qualities.jsonl")

    def test_luck_literal_matches_quality_name(self) -> None:
        key = core.code_key("Luck")
        quality_key = f"qualities:Quality#{LUCK_ID}.Name"
        self.assertIn(key, self.code)
        self.assertIn(quality_key, self.qualities)
        self.assertEqual(self.code[key]["uk"], self.qualities[quality_key]["uk"])
        self.assertNotIn("Luck", core.CODE_LOGIC_STRINGS)

    def test_affiliation_literal_matches_quality_names(self) -> None:
        key = core.code_key("Affiliation")
        self.assertIn(key, self.code)
        translation = self.code[key]["uk"]
        self.assertTrue(translation.strip())
        for quality_id in AFFILIATION_IDS:
            quality_key = f"qualities:Quality#{quality_id}.Name"
            self.assertIn(quality_key, self.qualities)
            self.assertIn(
                translation,
                self.qualities[quality_key]["uk"],
                f"{quality_key} must contain the CharacterFinalPresenter marker",
            )
        self.assertNotIn("Affiliation", core.CODE_LOGIC_STRINGS)


class ChartRegionContextTests(unittest.TestCase):
    def test_only_chart_position_literals_are_translated(self) -> None:
        replacements = core.code_context_replacements()
        expected = {
            "Albion": "Альбіон",
            "Eleutheria": "Елевтерія",
            "Blue Kingdom": "Блакитне Царство",
        }
        for literal, translation in expected.items():
            self.assertEqual(
                replacements[(literal, core.CHART_REGION_CONTEXT)],
                translation,
            )

    def test_untranslated_region_disables_context_alias(self) -> None:
        replacements = core.code_context_replacements(
            {
                "ui:RegionData#1.Name": {"uk": "Альбіон"},
                "ui:RegionData#2.Name": {"uk": ""},
            }
        )
        self.assertIn(("Albion", core.CHART_REGION_CONTEXT), replacements)
        self.assertNotIn(("Eleutheria", core.CHART_REGION_CONTEXT), replacements)
        self.assertNotIn(("Blue Kingdom", core.CHART_REGION_CONTEXT), replacements)

    def test_other_methods_keep_english_literals(self) -> None:
        replacements = core.code_context_replacements()
        self.assertIsNone(
            managed._context_translation(
                "Albion",
                "ChartController.ReturnPositionWithRegionOffset",
                replacements,
            )
        )
        # The AE relay first-journey check compares translated region names.
        self.assertEqual(
            managed._context_translation(
                "Albion", "PlayerController.WarpGate", replacements
            ),
            "Альбіон",
        )
        self.assertEqual(
            managed._context_translation(
                "Eleutheria", "PlayerController.WarpGate", replacements
            ),
            "Елевтерія",
        )
        # The scene-name check in NodeZoneSpawner must remain English.
        self.assertIsNone(
            managed._context_translation(
                "The Blue Kingdom",
                "Skyless.Assets.Code.Skyless.Game.Spawning.NodeZoneSpawner.OnEnable",
                replacements,
            )
        )


class QualityArticleContextTests(unittest.TestCase):
    def test_indefinite_articles_are_empty_in_quantity_text(self) -> None:
        replacements = core.code_empty_replacements()
        context = "QualityQuantityExtensions.GetIndefiniteArticle"
        self.assertEqual(replacements[("a ", context)], "")
        self.assertEqual(replacements[("an ", context)], "")
        self.assertEqual(
            managed._context_translation("a ", context, replacements), ""
        )
        self.assertEqual(
            managed._context_translation("an ", context, replacements), ""
        )

    def test_article_replacement_does_not_touch_other_methods(self) -> None:
        replacements = core.code_empty_replacements()
        self.assertIsNone(
            managed._context_translation(
                "a ",
                "QualityQuantityExtensions.HasIndefiniteArticle",
                replacements,
            )
        )


class BazaarRefreshContextTests(unittest.TestCase):
    def test_refresh_fragments_are_translated_only_in_bazaar_presenter(self) -> None:
        replacements = core.code_context_replacements({})
        context = "BazaarPresenter.Initialize"
        self.assertEqual(
            managed._context_translation("New ", context, replacements), "нові "
        )
        self.assertEqual(
            managed._context_translation("prospects", context, replacements),
            "перспективи",
        )
        self.assertEqual(
            managed._context_translation("bargains", context, replacements),
            "оказії",
        )
        self.assertEqual(
            managed._context_translation(" available in ", context, replacements),
            " будуть доступні за ",
        )
        self.assertIsNone(
            managed._context_translation(
                "prospects", "ProspectRepository.get_Slug", replacements
            )
        )


if __name__ == "__main__":
    unittest.main()
