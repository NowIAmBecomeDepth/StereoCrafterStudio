"""Auto Convert's disk estimate (studio/autoconvert/disk.py): how much a run puts on the project's drive, and
the most it holds at once. Plain arithmetic: these pin its shape -- it never shrinks as the film grows, the
groups order never needs more than per_stage, keeping everything never needs less -- not its rates, which
are estimates still to be measured on a real run."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio.autoconvert import disk as D  # noqa: E402

FILM = dict(width=1920, height=1080, frames=172800)          # two hours at 24 fps
MODES = [dict(keep_intermediates=True), dict(keep_intermediates=False, order="per_stage"),
         dict(keep_intermediates=False, order="groups"), dict(keep_intermediates=False, order="groups", clips=900),
         dict(keep_intermediates=False, order="groups", clips=12)]


class DiskEstimateTest(unittest.TestCase):
    def test_every_item_is_there(self):
        est = D.estimate(**FILM)
        for key in (*D.ITEMS, "peak", "total_written"):
            self.assertIn(key, est)
            self.assertIsInstance(est[key], int)
            self.assertGreater(est[key], 0, key)
        self.assertEqual(est["total_written"], sum(est[k] for k in D.ITEMS))

    def test_a_two_hour_1080p_film_is_in_a_sensible_range(self):
        peak = D.estimate(**FILM)["peak"]
        self.assertGreater(peak, 50e9)
        self.assertLess(peak, 2e12)

    def test_nothing_to_convert_needs_nothing(self):
        est = D.estimate(1920, 1080, 0)
        self.assertEqual(est["peak"], 0)
        self.assertEqual(est["total_written"], 0)

    def test_more_frames_or_pixels_never_needs_less(self):
        sizes = [(640, 360), (1280, 720), (1920, 800), (1920, 1080), (3840, 1600), (3840, 2160)]
        for mode in MODES:
            with self.subTest(mode=mode):
                last = None
                for frames in (0, 1, 100, 5000, 172800, 300000):
                    est = D.estimate(1920, 1080, frames, **mode)
                    if last is not None:
                        for key in est:
                            self.assertGreaterEqual(est[key], last[key], f"{key} at {frames} frames")
                    last = est
                for w, h in sizes:
                    base = D.estimate(w, h, 10000, **mode)
                    wider = D.estimate(w + 16, h, 10000, **mode)
                    taller = D.estimate(w, h + 16, 10000, **mode)
                    for key in base:
                        self.assertGreaterEqual(wider[key], base[key], f"{key} wider than {w}x{h}")
                        self.assertGreaterEqual(taller[key], base[key], f"{key} taller than {w}x{h}")

    def test_groups_never_need_more_than_per_stage(self):
        for clips in (0, 1, 5, 19, 20, 21, 200, 2000):
            for size in (1, 5, 20, 100):
                with self.subTest(clips=clips, group_size=size):
                    per = D.estimate(**FILM, clips=clips, group_size=size, keep_intermediates=False)["peak"]
                    grp = D.estimate(**FILM, clips=clips, group_size=size, keep_intermediates=False,
                                     order="groups")["peak"]
                    self.assertLessEqual(grp, per)
        many = D.estimate(**FILM, clips=1000, group_size=20, keep_intermediates=False, order="groups")["peak"]
        per = D.estimate(**FILM, clips=1000, group_size=20, keep_intermediates=False)["peak"]
        self.assertLess(many, per, "with many clips one group's intermediates are a small share")

    def test_keeping_everything_never_needs_less(self):
        for order in ("per_stage", "groups"):
            for clips in (0, 10, 500):
                with self.subTest(order=order, clips=clips):
                    keep = D.estimate(**FILM, order=order, clips=clips, keep_intermediates=True)["peak"]
                    drop = D.estimate(**FILM, order=order, clips=clips, keep_intermediates=False)["peak"]
                    self.assertGreaterEqual(keep, drop)
                    self.assertEqual(keep, D.estimate(**FILM, order=order, clips=clips)["total_written"])

    def test_per_stage_keeps_what_merging_still_reads(self):
        """Merging reads the source clips, the hi-res splats and the inpainted clips: all three are on disk
        with the merged clips and the final video when it finishes."""
        est = D.estimate(**FILM, keep_intermediates=False)
        floor = sum(est[k] for k in ("source_clips", "splats_hires", "inpainted", "merged", "final"))
        self.assertGreaterEqual(est["peak"], floor)
        self.assertLess(est["peak"], est["total_written"])

    def test_rates_override(self):
        base = D.estimate(**FILM)
        twice = D.estimate(**FILM, rates={"source_clips": D.RATES["source_clips"] * 2, "nonsense": 9.0})
        self.assertAlmostEqual(twice["source_clips"] / base["source_clips"], 2.0, places=5)
        self.assertEqual(twice["merged"], base["merged"])
        self.assertGreater(twice["peak"], base["peak"])
        self.assertEqual(D.RATES["source_clips"], 0.50, "an override never changes the table")

    def test_inpaint_height_and_panels(self):
        low = D.estimate(**FILM, inpaint_height=720)["splats_lowres"]
        default = D.estimate(**FILM)["splats_lowres"]
        self.assertLess(low, default)
        self.assertEqual(D.estimate(**FILM, inpaint_height=1080)["splats_lowres"], default)
        self.assertGreater(D.estimate(**FILM, panels=4)["splats_hires"], D.estimate(**FILM)["splats_hires"])

    def test_human(self):
        self.assertEqual(D.human(412e9), "412 GB")
        self.assertEqual(D.human(1.8e12), "1.8 TB")
        self.assertEqual(D.human(999.9e9), "1.0 TB")
        self.assertEqual(D.human(1.5e9), "1.5 GB")
        self.assertEqual(D.human(650e6), "650 MB")
        self.assertEqual(D.human(0), "0 GB")


if __name__ == "__main__":
    unittest.main()
