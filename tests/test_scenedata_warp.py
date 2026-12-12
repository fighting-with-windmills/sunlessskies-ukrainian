"""RegionData.Name, SceneData.WarpTo and [MOVE_TO_REGION] must stay in sync."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from tools import core, scenedata


class _FakeType:
    name = "MonoBehaviour"


class _FakeRegion:
    type = _FakeType()
    path_id = 37261

    def __init__(self, name: str) -> None:
        self.name = name

    def read_typetree(self):
        return {"Name": self.name}


class _FakeEnv:
    def __init__(self, name: str = "Albion") -> None:
        self.objects = [_FakeRegion(name)]


SCRIPT = (
    "Skyless.Assets.Code.Skyless.Game.Procedural_Generation.Classes.RegionData"
)


class RegionAliasTests(unittest.TestCase):
    def test_region_alias_uses_translated_region_name(self) -> None:
        translations = {
            "ui:RegionData#37261.Name": {"uk": "Альбіон"},
        }
        with patch.object(scenedata.core, "_script_full_name", return_value=SCRIPT):
            aliases = scenedata._region_aliases(_FakeEnv(), translations)
        self.assertEqual(aliases, {"Albion": "Альбіон"})

    def test_already_translated_region_keeps_english_alias(self) -> None:
        translations = {
            "ui:RegionData#37261.Name": {"uk": "Альбіон"},
        }
        with (
            patch.object(scenedata.core, "_script_full_name", return_value=SCRIPT),
            patch.object(
                scenedata.core,
                "canon_name_map",
                return_value={"Albion": "Альбіон"},
            ),
        ):
            aliases = scenedata._region_aliases(_FakeEnv("Альбіон"), translations)
        self.assertEqual(aliases, {"Альбіон": "Альбіон", "Albion": "Альбіон"})

    def test_untranslated_region_has_no_alias(self) -> None:
        translations = {
            "ui:RegionData#37261.Name": {"uk": ""},
        }
        with patch.object(scenedata.core, "_script_full_name", return_value=SCRIPT):
            aliases = scenedata._region_aliases(_FakeEnv(), translations)
        self.assertEqual(aliases, {})


class MoveRegionAliasTests(unittest.TestCase):
    def test_move_to_region_is_rewritten(self) -> None:
        items = [
            {
                "ChildBranches": [
                    {
                        "DefaultEvent": {"ExoticEffects": "[MOVE_TO_REGION],Albion"},
                        "RareDefaultEvent": {
                            "ExoticEffects": "[MOVE_TO_REGION],The Reach"
                        },
                    }
                ]
            }
        ]
        changed = core.apply_move_region_aliases(
            items,
            {"Albion": "Альбіон", "The Reach": "Рубіж"},
        )
        self.assertEqual(changed, 2)
        self.assertEqual(
            items[0]["ChildBranches"][0]["DefaultEvent"]["ExoticEffects"],
            "[MOVE_TO_REGION],Альбіон",
        )
        self.assertEqual(
            items[0]["ChildBranches"][0]["RareDefaultEvent"]["ExoticEffects"],
            "[MOVE_TO_REGION],Рубіж",
        )

    def test_unknown_region_is_left_alone(self) -> None:
        items = [{"ExoticEffects": "[MOVE_TO_REGION],Nowhere"}]
        changed = core.apply_move_region_aliases(items, {"Albion": "Альбіон"})
        self.assertEqual(changed, 0)
        self.assertEqual(items[0]["ExoticEffects"], "[MOVE_TO_REGION],Nowhere")


if __name__ == "__main__":
    unittest.main()
