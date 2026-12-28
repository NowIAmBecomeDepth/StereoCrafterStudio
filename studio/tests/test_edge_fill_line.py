"""Edge Fill's Draw Fill Line (user, 2026-12-03: "a manual line option to edge fill, i define where the mask line
is for the inpainter to fill the rest to the edge"; core/removal/edge_fill.LINES): a line drawn on one eye of a
clip, kept beside the clips, stands in for the splat mask's strip -- each row's fill reaches from the edge to the
line, on every frame. No clips, no models: the line's helpers only, in a temp folder."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from core.removal import edge_fill as F  # noqa: E402


class CleanLine(unittest.TestCase):
    def test_kept_sorted_and_clamped(self):
        got = F.clean_line({"eye": "r", "edge": "LEFT", "points": [[0.1, 0.9], [-0.5, 0.1], [0.2, 1.5]]})
        self.assertEqual(got, {"eye": "R", "edge": "left", "points": [[0.0, 0.1], [0.1, 0.9], [0.2, 1.0]]})

    def test_not_a_line(self):
        for bad in ({"eye": "X", "edge": "left", "points": [[0, 0], [1, 1]]},
                    {"eye": "R", "edge": "top", "points": [[0, 0], [1, 1]]},
                    {"eye": "R", "edge": "left", "points": [[0, 0], [float("nan"), 1]]},
                    {"eye": "R", "edge": "left", "points": "nope"},
                    {"eye": "R", "edge": "left"}, None, 5):
            self.assertIsNone(F.clean_line(bad), bad)


class OnePoint(unittest.TestCase):
    def test_one_point_is_a_straight_line_down_the_frame(self):
        got = F.clean_line({"eye": "R", "edge": "left", "points": [[0.04, 0.37]]})
        self.assertEqual(got["points"], [[0.04, 0.0], [0.04, 1.0]])
        np.testing.assert_allclose(F.line_reach(got["points"], 1000, 50, "left"), 40.0, atol=1e-3)

    def test_no_points_is_not_a_line(self):
        self.assertIsNone(F.clean_line({"eye": "R", "edge": "left", "points": []}))


class Reach(unittest.TestCase):
    def test_left_edge_follows_the_line(self):
        r = F.line_reach([[0.0, 0.0], [0.1, 1.0]], 1000, 100, "left")
        self.assertEqual(r.shape, (100,))
        self.assertAlmostEqual(float(r[0]), 0.5, delta=0.6)      # row centres: 0.5 / 100 of the way down
        self.assertAlmostEqual(float(r[50]), 50.5, delta=0.6)
        self.assertTrue(np.all(np.diff(r) > 0))

    def test_right_edge_counts_from_the_right(self):
        r = F.line_reach([[0.9, 0.0], [0.9, 1.0]], 1000, 10, "right")
        np.testing.assert_allclose(r, 100.0, atol=1e-3)

    def test_held_level_past_the_ends(self):
        r = F.line_reach([[0.2, 0.4], [0.3, 0.6]], 100, 100, "left")
        np.testing.assert_allclose(r[:40], 20.0, atol=1e-3)
        np.testing.assert_allclose(r[61:], 30.0, atol=1e-3)

    def test_two_points_on_one_row(self):
        r = F.line_reach([[0.1, 0.5], [0.3, 0.5]], 100, 100, "left")
        self.assertTrue(np.all(np.isfinite(r)))


class Strips(unittest.TestCase):
    def test_measure_shaped_and_ends_on_the_line(self):
        line = F.clean_line({"eye": "R", "edge": "left", "points": [[0.05, 0.0], [0.05, 1.0]]})
        s = F.line_strips(line, 1920, 1038, 7)
        self.assertEqual(s["width"], 1920)
        self.assertEqual(s["eyes"], {"R": {"left": 96 - F.STRIP_PAD, "right": 0}})
        self.assertEqual(s["rows"]["R"]["left"].shape, (7, 1038))
        self.assertEqual(s["rows"]["R"]["right"].size, 0)
        # row_reach puts STRIP_PAD back: the fill reaches the line itself
        reach = F.row_reach(s["rows"]["R"]["left"], 1.0, 1038, 7, 500)
        np.testing.assert_allclose(reach, 96.0)
        # ...as worst() and edges_wanted() take a measure()'s
        self.assertEqual(F.worst(s)["px"], 96 - F.STRIP_PAD)

    def test_line_on_the_edge_reaches_nothing(self):
        line = F.clean_line({"eye": "L", "edge": "right", "points": [[1.0, 0.0], [1.0, 1.0]]})
        s = F.line_strips(line, 100, 10, 2)
        self.assertEqual(s["eyes"]["L"]["right"], 0)


class Kept(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_round_trip_and_removed_when_empty(self):
        line = F.clean_line({"eye": "R", "edge": "left", "points": [[0.1, 0.0], [0.2, 1.0]]})
        F.save_lines(self.dir, {"clip_1920_merged_full_sbs": line})
        self.assertEqual(F.load_lines(self.dir), {"clip_1920_merged_full_sbs": line})
        F.save_lines(self.dir, {})
        self.assertFalse((Path(self.dir) / F.LINES).exists())
        self.assertEqual(F.load_lines(self.dir), {})

    def test_damaged_file_reads_as_none(self):
        (Path(self.dir) / F.LINES).write_text("{not json", encoding="utf-8")
        self.assertEqual(F.load_lines(self.dir), {})
        (Path(self.dir) / F.LINES).write_text('{"a": {"eye": "R"}, "b": 3}', encoding="utf-8")
        self.assertEqual(F.load_lines(self.dir), {})


if __name__ == "__main__":
    unittest.main()
