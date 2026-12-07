"""Regression tests for game-data fields that are logic keys, not display."""

from __future__ import annotations

import unittest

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
