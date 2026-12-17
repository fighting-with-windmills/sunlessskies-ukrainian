"""Regression tests: logger and debug output must remain English."""

from __future__ import annotations

import unittest

from tools import core


class LoggerEnglishTests(unittest.TestCase):
    def test_logger_keys_are_not_translated(self) -> None:
        keys = core.logger_code_keys()
        self.assertTrue(keys)
        translations = core.load_translations(core.ROOT_DIR / "translations" / "uk")
        translated = [
            key
            for key in sorted(keys)
            if (translations.get(key) or {}).get("uk", "").strip()
        ]
        self.assertEqual(translated, [])

    def test_logger_keys_are_protected(self) -> None:
        key = next(iter(core.logger_code_keys()))
        self.assertTrue(core.is_protected_code_key(key))
        self.assertFalse(core.is_protected_code_key("code:0000000000000000"))


if __name__ == "__main__":
    unittest.main()
