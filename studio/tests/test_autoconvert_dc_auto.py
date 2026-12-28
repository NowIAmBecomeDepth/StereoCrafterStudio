"""Auto Mode sets DepthCrafter's Window, Overlap and, on 8 GB, its size from the card (studio/autoconvert/dc_auto.py;
user, 2026-12-28). No Qt, no GPU, no files.

    python -m unittest studio.tests.test_autoconvert_dc_auto
"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

import studio.tests  # noqa: E402,F401
from studio.autoconvert import dc_auto as D  # noqa: E402
from studio.autoconvert import timing as T  # noqa: E402
from studio.autoconvert.plan import Options  # noqa: E402

PAGE = {"window_size": 120, "overlap": 100, "cpu_offload": "model", "use_tensorrt_var": True,
        "target_width": 768, "target_height": 448}
OFF = dict(PAGE, use_tensorrt_var=False)


def run(card, page=PAGE, **kw):
    kw.setdefault("quality", "balanced")
    o, values, notes = D.for_run(Options(**kw), card, page)
    return o.dc_resolution, values.get("window_size"), values.get("overlap"), notes


class CardTest(unittest.TestCase):
    def test_big_or_unknown_card_leaves_the_page(self):
        for card in (None, 15.99, 24.0, 32.0):
            self.assertEqual(run(card, movie_shapes=["16:9"]), ("768x448", None, None, []))

    def test_what_the_user_was_told(self):
        for card, page, shape, want in (
                (12.0, PAGE, "16:9", ("768x448", 60, 50)), (12.0, OFF, "16:9", ("768x448", 40, 33)),
                (12.0, PAGE, "2.39:1", ("768x320", 80, 66)), (12.0, OFF, "2.39:1", ("768x320", 52, 43)),
                (12.0, PAGE, "4:3", ("768x576", 44, 36)), (12.0, OFF, "4:3", ("768x576", 28, 23)),
                (8.0, PAGE, "16:9", ("704x384", 32, 26)), (8.0, OFF, "1.85:1", ("704x384", 28, 23)),
                (8.0, PAGE, "2.39:1", ("768x320", 36, 30)), (8.0, OFF, "2.39:1", ("768x320", 30, 25)),
                (8.0, PAGE, "4:3", ("576x448", 32, 26)), (8.0, OFF, "4:3", ("576x448", 28, 23))):
            with self.subTest(card=card, shape=shape, trt=page["use_tensorrt_var"]):
                self.assertEqual(run(card, page, movie_shapes=[shape])[:3], want)

    def test_every_shape_fits_a_small_card(self):
        from studio.resolution_presets import CUSTOM_RATIOS, ratio_value
        for shape in CUSTOM_RATIOS:
            w, h = D.size_for(ratio_value(shape))
            self.assertLessEqual(w * h, D.SMALL_PIXELS, shape)
            self.assertEqual((w % 64, h % 64), (0, 0))
            self.assertLess(abs(w / h / ratio_value(shape) - 1), 0.051, shape)

    def test_no_window_past_what_ran(self):
        for (mid, trt), budget in D.BUDGET.items():
            for w in range(320, 1281, 64):
                for h in range(192, 769, 64):
                    n = D.window_for(12.0 if mid else 8.0, (w, h), trt)
                    if n > D.MIN_WINDOW:
                        self.assertLessEqual(n * w * h, budget, (mid, trt, w, h))

    def test_two_shapes_share_the_larger_ones_window(self):
        o, values, _ = D.for_run(Options(quality="best", movie_shapes=["2.39:1", "4:3"]), 12.0, PAGE)
        self.assertEqual((o.dc_resolution, o.dc_shape_sizes), ("768x320", {"4:3": "768x576"}))
        self.assertEqual(values["window_size"], 44)

    def test_a_size_set_by_hand_is_kept(self):
        size, window, _, notes = run(8.0, movie_shapes=["16:9"], dc_resolution="768x448")
        self.assertEqual((size, window), ("768x448", 24))
        self.assertTrue(notes)
        self.assertEqual(run(8.0, movie_shapes=["16:9"], dc_resolution="640x384")[0], "640x384")

    def test_segments_overlap_no_more_than_half(self):
        from studio.stages.depthcrafter import settings as S
        for card in (8.0, 12.0):
            for page in (PAGE, OFF):
                _, values, _ = D.for_run(Options(quality="best", movie_shapes=["16:9"], dc_segments=True), card, page)
                self.assertEqual(S.window_overlap_problem(dict(values, process_as_segments_var=True)), "")

    def test_offload_none_is_not_run_on_a_small_card(self):
        self.assertEqual(D.settings_for(12.0, [(768, 448)], dict(PAGE, cpu_offload="none"))[0]["cpu_offload"], "model")
        self.assertNotIn("cpu_offload", D.settings_for(12.0, [(768, 448)], dict(PAGE, cpu_offload="sequential"))[0])

    def test_the_time_estimate_uses_them(self):
        film = {"frames": 172800, "duration": 7200.0, "width": 1920, "height": 1080}
        def dc(card, **page):
            return T.estimate(Options(quality="best", movie_shapes=["16:9"]), film,
                              {"depthcrafter": dict(PAGE, use_tensorrt_var=False, inference_steps=5, **page)},
                              card_gb=card)["stages"]["depthcrafter"]
        self.assertAlmostEqual(dc(12.0), dc(12.0, window_size=40, overlap=33))
        self.assertEqual(dc(12.0), dc(16.0, window_size=40, overlap=33))
        self.assertLess(dc(8.0), dc(12.0))                   # the smaller size


if __name__ == "__main__":
    unittest.main()
