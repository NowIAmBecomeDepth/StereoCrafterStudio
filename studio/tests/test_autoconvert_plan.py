"""Auto Convert's plan (studio/autoconvert/plan.py): the steps for both orders, exactly, and the options'
round trip, repair and problems. Pure Python: no files, no Qt, no GPU."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio.autoconvert import plan as P  # noqa: E402

FIVE = ["c03", "c01", "c10", "c02", "c05"]   # not sorted on purpose: the order given is kept
MIDDLE = ["depthcrafter", "prepare", "splatting", "inpainting", "merging"]


def seq(steps):
    return [(s.index, s.stage, s.clips, s.group) for s in steps]


class StagesTest(unittest.TestCase):
    def test_stage_names(self):
        self.assertEqual(P.STAGES, ("scenecut", "depthcrafter", "prepare", "splatting", "inpainting", "merging", "final"))
        self.assertEqual(P.CLIP_STAGES, tuple(MIDDLE))


class GroupsTest(unittest.TestCase):
    def test_groups_keep_order(self):
        self.assertEqual(P.groups(FIVE, 2), [["c03", "c01"], ["c10", "c02"], ["c05"]])
        self.assertEqual(P.groups(FIVE, 5), [FIVE])
        self.assertEqual(P.groups(FIVE, 99), [FIVE])
        self.assertEqual(P.groups([], 2), [])
        self.assertEqual(P.groups(FIVE, 0), [[c] for c in FIVE], "a size below 1 is taken as 1")


class StepsTest(unittest.TestCase):
    def opts(self, order):
        return P.Options(source="m.mkv", project_dir="p", order=order, group_size=2)

    def test_no_clips_only_scenecut(self):
        for order in P.ORDERS:
            self.assertEqual(seq(P.steps(self.opts(order), [])), [(0, "scenecut", (), 0)])

    def test_per_stage_one_clip(self):
        want = [(0, "scenecut", (), 0)] + [(i + 1, st, ("a",), 0) for i, st in enumerate(MIDDLE)] + [(6, "final", (), 0)]
        self.assertEqual(seq(P.steps(self.opts("per_stage"), ["a"])), want)

    def test_per_stage_five_clips(self):
        all5 = tuple(FIVE)
        want = [(0, "scenecut", (), 0)] + [(i + 1, st, all5, 0) for i, st in enumerate(MIDDLE)] + [(6, "final", (), 0)]
        self.assertEqual(seq(P.steps(self.opts("per_stage"), FIVE)), want)

    def test_groups_one_clip(self):
        want = [(0, "scenecut", (), 0)] + [(i + 1, st, ("a",), 1) for i, st in enumerate(MIDDLE)] + [(6, "final", (), 0)]
        self.assertEqual(seq(P.steps(self.opts("groups"), ["a"])), want)

    def test_groups_five_clips_by_two(self):
        want = [(0, "scenecut", (), 0)]
        for number, group in ((1, ("c03", "c01")), (2, ("c10", "c02")), (3, ("c05",))):
            for st in MIDDLE:
                want.append((len(want), st, group, number))
        want.append((16, "final", (), 0))
        self.assertEqual(seq(P.steps(self.opts("groups"), FIVE)), want)


class OptionsTest(unittest.TestCase):
    def test_defaults(self):
        o = P.Options()
        self.assertEqual((o.strength_mode, o.disparity, o.auto_min, o.auto_mid, o.auto_max),
                         ("auto", 30.0, 10.0, 30.0, 50.0))          # never past 50 (user, 2026-11-16)
        self.assertEqual((o.convergence_mode, o.convergence, o.inpaint_resolution, o.output_format),
                         ("Hybrid", 0.5, "", "Full SBS (Left-Right)"))     # For: VR & AR by default
        self.assertEqual((o.order, o.group_size, o.on_fail, o.keep_intermediates), ("per_stage", 20, "skip", True))

    def test_round_trip(self):
        o = P.Options(source="m.mkv", project_dir="p", strength_mode="fixed", disparity=33.5, convergence_mode="Fixed",
                      convergence=0.25, inpaint_resolution="1080", output_format="DNxHR", order="groups",
                      group_size=7, on_fail="stop", keep_intermediates=False)
        self.assertEqual(P.Options.from_dict(o.to_dict()), o)

    def test_junk_is_repaired_to_defaults(self):
        junk = {"source": 5, "project_dir": "p", "strength_mode": "loud", "disparity": "lots", "auto_min": None,
                "auto_mid": float("nan"), "auto_max": True, "convergence_mode": "hybrid", "convergence": 1.5,
                "inpaint_resolution": ["x"], "output_format": {}, "order": "random", "group_size": 0,
                "on_fail": "cry", "keep_intermediates": "yes", "something_new": 1}
        with self.assertLogs("studio.autoconvert.plan", "WARNING") as logs:
            o = P.Options.from_dict(junk)
        self.assertEqual(len(logs.output), 14, "every bad value said, the unknown key ignored quietly")
        want = P.Options(project_dir="p")
        self.assertEqual(o, want)

    def test_good_numbers_of_the_other_kind_are_kept(self):
        o = P.Options.from_dict({"disparity": 30, "group_size": 4.0, "convergence": 1})
        self.assertEqual((o.disparity, o.group_size, o.convergence), (30.0, 4, 1.0))
        self.assertIsInstance(o.disparity, float)
        self.assertIsInstance(o.group_size, int)
        with self.assertLogs("studio.autoconvert.plan", "WARNING"):
            self.assertEqual(P.Options.from_dict({"group_size": 2.5}).group_size, 20)

    def test_not_a_dict(self):
        for bad in (None, [], "x", 3):
            self.assertEqual(P.Options.from_dict(bad), P.Options())

    def test_problems(self):
        good = P.Options(source="m.mkv", project_dir="p")
        self.assertEqual(good.problems(), [])
        self.assertEqual(len(P.Options().problems()), 2, "no movie, no project folder")

        def one(**kw):
            o = P.Options(source="m.mkv", project_dir="p", **kw)
            found = o.problems()
            self.assertEqual(len(found), 1, (kw, found))
            return found[0]

        self.assertIn("below", one(auto_min=80.0, auto_max=80.0))
        self.assertIn("below", one(auto_min=90.0))
        self.assertIn("between", one(auto_mid=5.0))
        self.assertIn("between", one(auto_mid=81.0))
        self.assertIn("more than 0", one(strength_mode="fixed", disparity=0.0))
        self.assertIn("between 0 and 1", one(convergence=-0.1))
        self.assertIn("at least 1", one(group_size=0))
        self.assertIn("order", one(order="sideways"))
        self.assertIn("failure", one(on_fail="maybe"))
        self.assertIn("convergence mode", one(convergence_mode="Median"))
        self.assertEqual(P.Options(source="m", project_dir="p", strength_mode="fixed", auto_min=90.0).problems(), [],
                         "the auto range doesn't matter with a fixed disparity")
        for s in P.Options().problems():
            self.assertTrue(s.endswith("."), s)


class DcSegmentsOptionTest(unittest.TestCase):
    """DepthCrafter: Process as Segments (user, 2026-11-16)."""

    def test_off_by_default_round_trips_and_junk_is_repaired(self):
        self.assertIs(P.Options().dc_segments, False)
        self.assertIs(P.Options.from_dict(P.Options(dc_segments=True).to_dict()).dc_segments, True)
        with self.assertLogs("studio.autoconvert.plan", level="WARNING"):
            self.assertIs(P.Options.from_dict({"dc_segments": "yes"}).dc_segments, False)


class EncodingOptionsTest(unittest.TestCase):
    """Advanced settings' Encoding (user, 2026-11-16): 10-bit MP4 depth maps, the finished video H.265 in an
    MP4 (MKV an option), DNxHR off."""

    def test_defaults(self):
        o = P.Options()
        self.assertEqual((o.depth_format, o.final_codec, o.final_container, o.final_crf, o.dnxhr),
                         ("main10_mp4", "H.265", "MP4", 18, False))

    def test_round_trip_and_repair(self):
        # 8-bit maps are gone (user, 2026-12-19): a saved "mp4" comes back as 10-bit
        o = P.Options.from_dict({"final_container": "MKV", "depth_format": "mp4", "final_crf": 22, "dnxhr": True})
        self.assertEqual((o.final_container, o.depth_format, o.final_crf, o.dnxhr), ("MKV", "main10_mp4", 22, True))
        self.assertEqual(P.DEPTH_FORMATS, ("main10_mp4",))
        self.assertEqual(P.Options.from_dict(o.to_dict()), o)
        bad = P.Options.from_dict({"final_container": "AVI", "depth_format": "png_sequence", "final_codec": "DNxHR",
                                   "final_crf": "x", "dnxhr": "yes"})
        self.assertEqual((bad.final_container, bad.depth_format, bad.final_codec, bad.final_crf, bad.dnxhr),
                         ("MP4", "main10_mp4", "H.265", 18, False))

    def test_crf_out_of_range_is_a_problem(self):
        o = P.Options(source="m.mkv", project_dir="p", final_crf=60)
        self.assertTrue(any("CRF" in s for s in o.problems()))
        self.assertEqual(P.Options(source="m.mkv", project_dir="p", final_crf=51).problems(), [])

    def test_final_encoding(self):
        self.assertEqual(P.Options(final_container="MKV", final_crf=20).final_encoding(),
                         {"codec": "H.265", "container": "MKV", "bit_depth": "Auto", "quality": "Medium", "crf": "20",
                          "encoder": "Auto", "audio_codec": "Copy"})
        self.assertEqual(P.Options(dnxhr=True, final_codec="H.264").final_encoding(),
                         {"codec": "DNxHR", "container": "MOV", "audio_codec": "Copy"})


if __name__ == "__main__":
    unittest.main()
