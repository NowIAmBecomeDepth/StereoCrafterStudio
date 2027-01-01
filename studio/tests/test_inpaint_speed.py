"""This PC's inpainting speed for Auto Mode's time estimate (studio/inpaint_speed.py; user, 2026-12-31: an RTX 5080 was
told the 5060 Ti's 9 h 53 min). No GPU; the settings go to a temp folder.

    python -m unittest studio.tests.test_inpaint_speed
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
import studio.tests  # noqa: E402,F401
from studio import inpaint_speed as I, settings_store  # noqa: E402
from studio.autoconvert import timing as T  # noqa: E402
from studio.autoconvert.plan import Options  # noqa: E402

FILM = {"frames": 6400, "duration": 267.0, "width": 1920, "height": 1080}


class SpeedTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        for p in (mock.patch.object(settings_store, "CONFIG_DIR", Path(self._dir.name)),
                  mock.patch.object(I, "_CARD", "NVIDIA GeForce RTX 5080")):
            p.start(); self.addCleanup(p.stop)

    def test_cards(self):
        self.assertAlmostEqual(I.card_scale("NVIDIA GeForce RTX 5060 Ti"), 1.0)
        self.assertLess(I.card_scale("NVIDIA GeForce RTX 5080"), 0.7)
        self.assertLess(I.card_scale("NVIDIA GeForce RTX 4070 Ti SUPER"), I.card_scale("NVIDIA GeForce RTX 4070 Ti"))
        self.assertLess(I.card_scale("NVIDIA GeForce RTX 4070 SUPER"), I.card_scale("NVIDIA GeForce RTX 4070"))
        self.assertGreater(I.card_scale("NVIDIA GeForce RTX 3060"), 1.5)
        self.assertGreater(I.card_scale("NVIDIA GeForce RTX 4080 Laptop GPU"), I.card_scale("NVIDIA GeForce RTX 4080"))
        self.assertIsNone(I.card_scale("NVIDIA RTX A6000"))

    def test_learned_beats_the_card_and_goes_with_it(self):
        self.assertEqual(I.scale("v1")[1], "card")
        I.learn("v1", 0.5, None)
        self.assertEqual(I.scale("v1"), (0.5, "learned"))
        self.assertEqual(I.scale("v2"), (0.5, "near"), "the other engine: this PC's own speed over the table's")
        I.learn("v1", 0.7, 0.5)
        self.assertAlmostEqual(I.scale("v1")[0], 0.6)
        I.learn("v1", 900.0, None)
        self.assertAlmostEqual(I.scale("v1")[0], 0.6, msg="nonsense is not learned")
        self.assertEqual(I.scale("v1", "NVIDIA GeForce RTX 3060")[1], "card", "another card starts over")

    def test_a_job_teaches_it(self):
        from studio.job_stats import JobStats
        now = [0.0]
        s = JobStats(); s._clock = lambda: now[0]
        s.begin("inpainting", "v1")
        s._on_batch_speed("inpainting", ("v1", lambda n: 10.0 * n))
        for frames, took in ((50, 3000.0), (40, 200.0), (80, 400.0), (20, 0.0)):    # the first clip: warm-up and builds
            s._batch_clip_started(frames)
            now[0] += took
        self.assertEqual(I.scale("v1"), (0.5, "learned"))

    def test_a_job_that_starts_over_has_no_model(self):
        from studio.job_stats import JobStats
        s = JobStats(); s.begin("inpainting", "v1")
        s._on_batch_speed("inpainting", ("v1", lambda n: 1.0))
        s.begin("inpainting", "v2")
        self.assertIsNone(s._speed)

    def test_the_pages_hear_of_it(self):
        import time
        from PySide6.QtCore import QCoreApplication
        app = QCoreApplication.instance() or QCoreApplication([])
        from studio.inpaint_speed_qt import InpaintSpeed
        with mock.patch.object(I, "listeners", []):
            s = InpaintSpeed()

            def wait(want):
                end = time.monotonic() + 5
                while not want() and time.monotonic() < end:
                    app.processEvents(); time.sleep(.01)
                return want()
            s.refresh()
            self.assertTrue(wait(lambda: s.scales.get("v2", {}).get("rough") is True))
            I.learn("v2", 0.6, None)
            self.assertTrue(wait(lambda: s.scales["v2"] == {"scale": 0.6, "rough": False}))
            self.assertEqual(s.scales["v1"], {"scale": 0.6, "rough": True})

    def test_the_estimate_follows(self):
        o = Options(source="m.mkv", project_dir="p")
        a = T.estimate(o, FILM, {}, card_gb=16.0)
        b = T.estimate(o, FILM, {}, card_gb=16.0, inpaint_scale=0.5, card_scale=0.5)
        self.assertLess(b["stages"]["inpainting"], 0.6 * a["stages"]["inpainting"])
        self.assertLess(b["stages"]["depthcrafter"], 0.6 * a["stages"]["depthcrafter"])
        self.assertEqual(a["stages"]["merging"], b["stages"]["merging"])
        rates = {k: {"768x448": 0.05} for k in ("head", "tail", "step")}
        c, d = (T.estimate(o, FILM, {}, card_gb=16.0, dc_rates=rates, card_scale=x) for x in (1.0, 0.5))
        self.assertEqual(c["stages"]["depthcrafter"], d["stages"]["depthcrafter"], "its own rates: not scaled again")


if __name__ == "__main__":
    unittest.main()
