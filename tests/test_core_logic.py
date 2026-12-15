"""Regression tests for game-data fields that are logic keys, not display."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from tools import asset_messages, core


class DeckNameTests(unittest.TestCase):
    def test_deck_name_is_not_translatable(self) -> None:
        seen: list[str] = []
        deck = {
            "__type__": "Deck",
            "Name": "Always",
            "Description": "Always",
            "Id": 15083,
        }

        def callback(obj, field, key, source):  # noqa: ANN001
            seen.append(field)

        core.walk_translatable(deck, "events", [], callback)
        self.assertNotIn("Name", seen)
        self.assertIn("Description", seen)
        self.assertIn(("Deck", "Name"), core.DATA_LOGIC_PATHS)


class QualityPluralNameTests(unittest.TestCase):
    @staticmethod
    def _quality(nature: int = 2) -> dict:
        return {
            "__type__": "Quality",
            "Id": 1,
            "Name": "A Shovel",
            "PluralName": None,
            "Nature": nature,
        }

    def test_empty_plural_name_is_emitted_only_for_things(self) -> None:
        seen: list[tuple[str, str, str]] = []

        def callback(obj, field, key, source):  # noqa: ANN001
            seen.append((field, key, source))

        core.walk_translatable(self._quality(2), "qualities", [], callback)
        self.assertIn(
            ("PluralName", "qualities:Quality#1.PluralName", ""),
            seen,
        )

        seen.clear()
        core.walk_translatable(self._quality(1), "qualities", [], callback)
        self.assertNotIn(
            ("PluralName", "qualities:Quality#1.PluralName", ""),
            seen,
        )

    def test_empty_plural_name_can_be_filled(self) -> None:
        items = [self._quality(2)]
        translations = {
            "qualities:Quality#1.PluralName": {
                "uk": "лопати",
                "hash": core.sha256_text(""),
                "sig": core.signature(""),
            }
        }
        report = core.apply_translations_to_items(items, "qualities", translations)
        self.assertEqual(items[0]["PluralName"], "лопати")
        self.assertEqual(report["applied"], 1)


class ScenePortCopyTests(unittest.TestCase):
    def test_bazaar_copy_text_is_extracted_from_port_behaviour(self) -> None:
        class Port:
            type = SimpleNamespace(name="MonoBehaviour")
            path_id = 1

            @staticmethod
            def read_typetree() -> dict[str, str]:
                return {
                    "LandmarkName": "New Winchester",
                    "BazaarCopyText": "Locomotive captains gather at the bazaar.",
                }

        env = SimpleNamespace(objects=[Port()])
        with mock.patch.object(
            core,
            "_script_full_name",
            return_value=(
                "Skyless.Assets.Code.Skyless.Game.Procedural_Generation."
                "SceneBehaviourScripts.PortBehaviour"
            ),
        ):
            fields = [entry[2] for entry in core._iter_scene_objects(env)]

        self.assertIn("LandmarkName", fields)
        self.assertIn("BazaarCopyText", fields)


class DiscoveryVerbTests(unittest.TestCase):
    def test_all_interaction_types_have_a_ukrainian_verb(self) -> None:
        # DiscoveryInteraction.Type: Interact, Loot, BreakOpen, SmashThrough.
        self.assertEqual(set(asset_messages.DISCOVERY_VERBS), {0, 1, 2, 3})
        self.assertEqual(asset_messages.DISCOVERY_VERBS[0], "взаємодіяти")
        self.assertEqual(asset_messages.DISCOVERY_VERBS[1], "обшукати")
        for verb in asset_messages.DISCOVERY_VERBS.values():
            self.assertTrue(verb.strip())
            self.assertTrue(all(not ("a" <= char.lower() <= "z") for char in verb))


if __name__ == "__main__":
    unittest.main()
