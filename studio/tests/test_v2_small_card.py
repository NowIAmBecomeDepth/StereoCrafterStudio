"""Inpainting V2 on a card under 12 GB runs with Tiles 3 (user, 2026-11-28: "auto Tiles 3";
studio/stages/inpainting_v2/small_card.py). The 8 / 12 GB test: Tiles 2 spilled on 8 GB, Tiles 3 stayed on the card."""
import unittest
from pathlib import Path

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio.stages.inpainting_v2 import small_card as SC

REPO = Path(__file__).resolve().parents[2]


class SmallCardTest(unittest.TestCase):
    def test_8_and_10_gb_cards_get_tiles_3(self):
        self.assertEqual(SC.tiles_for_card(2, total_gb=7.6), 3)   # an 8 GB card as CUDA reports it
        self.assertEqual(SC.tiles_for_card(1, total_gb=8.0), 3)
        self.assertEqual(SC.tiles_for_card(2, total_gb=10.0), 3)  # 10 GB (untested, smaller than 12)

    def test_12_gb_and_up_keep_the_setting(self):
        self.assertEqual(SC.tiles_for_card(2, total_gb=11.99), 2)  # the 12 GB test finished with Tiles 2
        self.assertEqual(SC.tiles_for_card(2, total_gb=15.93), 2)
        self.assertEqual(SC.tiles_for_card(1, total_gb=24.0), 1)

    def test_a_higher_tiles_is_left_alone(self):
        self.assertEqual(SC.tiles_for_card(4, total_gb=7.6), 4)

    def test_no_card_no_change(self):
        orig = SC.card_gb
        SC.card_gb = lambda: None
        try:
            self.assertEqual(SC.tiles_for_card(2), 2)
        finally:
            SC.card_gb = orig

    def test_engine_runs_the_tiles_it_picks(self):
        src = (REPO / "studio/stages/inpainting_v2/engine.py").read_text(encoding="utf-8")
        gather = src[src.index("    def _validate_and_gather"):]
        gather = gather[:gather.index("\n    def ", 10)]
        self.assertIn('params["tile_num"] = tiles_for_card(params["tile_num"])', gather)
        self.assertLess(gather.index('("tile_num", self.tile_num_var, 1)'), gather.index("tiles_for_card(params"))


if __name__ == "__main__":
    unittest.main()
