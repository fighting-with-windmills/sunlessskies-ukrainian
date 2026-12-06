"""Regression tests for game-data fields that are logic keys, not display."""

from __future__ import annotations

import unittest

from tools import core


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


if __name__ == "__main__":
    unittest.main()
