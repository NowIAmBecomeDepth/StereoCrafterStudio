"""The end credits kept in 2D (credits.py; user, 2026-12-27): what counts as credits, the chapter mark, what a run
leaves out, and the setup page's look. No real footage: drawn frames and a stand-in for FFmpeg."""
import os
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cv2
import numpy as np

import studio.tests  # noqa: F401  (Studio's data goes to a temp folder, before any project import)
from studio.autoconvert import adapters as A, credits as C, preflight, timing
from studio.autoconvert.plan import Options
import test_autoconvert_adapters as TA
import test_autoconvert_controller as TC


def roll(level=0, lines=9):
    f = np.full((C.HEIGHT, C.WIDTH), level, np.uint8)
    for i in range(lines):
        cv2.putText(f, "Second Unit   JANE EXAMPLE", (130, 30 + 24 * i), 0, 0.4, min(255, level + 190), 1)
    return f


def picture():
    y, x = np.mgrid[0:C.HEIGHT, 0:C.WIDTH]
    return ((np.sin(x / 40) + np.cos(y / 30) + 2) * 60).astype(np.uint8)


class ReadTest(unittest.TestCase):
    def test_frames(self):
        both = picture(); both[roll() > 60] = 255
        for want, f in ((C.TEXT, roll()), (C.TEXT, roll(40, 2)), (C.BLANK, np.zeros((270, 480), np.uint8)),
                        (C.PICTURE, picture()), (C.PICTURE, both)):
            self.assertEqual(C.read_frame(f), want)

    def spans(self, marks, chapter=None, at=0.0):
        t = [at + C.STEP_S * i for i in range(len(marks))]
        return C.spans_of(t, marks, t[-1] + C.STEP_S, chapter)

    def test_spans(self):
        self.assertEqual(self.spans("####" + "T" * 12), [(15.0, 80.0)])
        self.assertEqual(self.spans("####" + "T" * 5 + "#####"), [])                  # a title card or a dark scene
        self.assertEqual(self.spans("####" + "." * 20), [])                            # black alone
        self.assertEqual(self.spans("##" + "T" * 10 + "####" + "T" * 10), [(5.0, 60.0), (75.0, 130.0)])
        self.assertEqual(len(self.spans("##" + "T" * 6 + "#" + "T" * 6)), 1)           # one misread frame

    def test_the_chapter_says_where(self):
        self.assertEqual(self.spans("..TTTT####", 100.0, 100.0), [(100.0, 130.0)])
        self.assertEqual(self.spans("####TTTTTT", 100.0, 100.0), [(115.0, 150.0)])     # a scene first: still converted
        marks = [(0, 60, "Opening Credits"), (5214, 5694, "End Titles / A Wedding")]
        self.assertEqual(C.chapter_start(5694, marks), 5214)
        for title in ("Credits", "End Credits", "Closing titles", "end credit"):
            self.assertEqual(C.chapter_start(100, [(90, 100, title)]), 90)
        for title in ("Chapter 16", "Street Credit", "The End", ""):
            self.assertIsNone(C.chapter_start(100, [(90, 100, title)]))


class DetectTest(unittest.TestCase):
    def run_with(self, at, refuse_gpu=False, broken=False):
        self.calls = []

        def run(cmd, **kw):
            times = [float(cmd[i + 1]) for i, c in enumerate(cmd) if c == "-ss"]
            self.calls.append(("cuda" in cmd, times))
            if broken or (refuse_gpu and "cuda" in cmd):
                return SimpleNamespace(stdout=b"", returncode=1)
            return SimpleNamespace(stdout=b"".join((roll() if t >= at else picture()).tobytes() for t in times))
        return run

    def test_found(self):
        self.assertEqual(C.detect("m", 6000, run=self.run_with(5700), chapters=[]), [(5695.0, 6000)])
        self.assertGreaterEqual(min(min(t) for _g, t in self.calls), 5100)
        self.assertEqual(C.detect("m", 6000, run=self.run_with(9999), chapters=[]), [])

    def test_only_the_chapter_is_read(self):
        got = C.detect("m", 6000, run=self.run_with(5700), chapters=[(5702.5, 6000, "Credits")])
        self.assertEqual(got, [(5702.5, 6000)])
        self.assertGreaterEqual(min(min(t) for _g, t in self.calls), 5702)

    def test_gpu_refused_falls_back(self):
        self.assertEqual(C.detect("m", 6000, gpu=True, run=self.run_with(5700, True), chapters=[]), [(5695.0, 6000)])
        self.assertTrue(any(g for g, _t in self.calls))

    def test_unreadable_and_stopped(self):
        with self.assertRaises(ValueError):
            C.detect("m", 6000, run=self.run_with(0, broken=True), chapters=[])
        stop = threading.Event(); stop.set()
        self.assertIsNone(C.detect("m", 6000, run=self.run_with(0), chapters=[], abort=stop))


class RunTest(TA._Base):
    """Scenes of 100 s each, the credits from 300 s on."""

    def setUp(self):
        super().setUp()
        old = A.P.scene_times
        self.addCleanup(setattr, A.P, "scene_times", old)
        A.P.scene_times = lambda project, movie: [(c, i + 1, f"{self.dirs['source']}/{c}.mp4", 100.0 * i, 100.0)
                                                  for i, c in enumerate(TA.FIVE)]

    def opts(self, **kw):
        kw = {"credits_2d": True, "credits_for": self.movie, "credits_found": ["300.0-500.0"], **kw}
        return self.options(**kw)

    def test_scene_cut_leaves_them_out(self):
        for c in TA.FIVE:
            TA.write(f"{self.dirs['source']}/{c}.mp4")
        for want, kw in ((TA.FIVE[:3], {}), (TA.FIVE, {"credits_2d": False}), (TA.FIVE, {"credits_for": "other.mkv"}),
                         (TA.FIVE[:4], {"credits_found": ["330.0-500.0"]}),            # 30 s of scene 4 isn't credits
                         (TA.FIVE[:3], {"credits_found": ["308.0-500.0"]}),
                         (TA.FIVE, {"credits_found": ["0.0-500.0"]}),                  # never the whole movie
                         (TA.FIVE[1:3], {"start_time": "150"})):
            ad = A.SceneCutAdapter(self.fakes()["scenecut"], self.shell, self.project, self.opts(**kw))
            ad._record = lambda: {"movie": self.movie, "scenes": 5}
            self.assertEqual(ad.clips(), list(want), kw)

    def test_the_join_takes_them_in_2d(self):
        for c in TA.FIVE:
            TA.write(f"{self.dirs['source']}/finished/finished/{c}.mp4")
        for c in TA.FIVE[:3]:
            TA.write(f"{self.dirs['merged']}/{c}_1920_merged_full_sbs.mp4")
        log = []
        fk = self.fakes()
        ad = A.FinalAdapter(fk["merging"], self.shell, self.project, self.opts(on_fail="stop"),
                            build_fn=TA.fake_build(log))
        self.run_stage(ad, [])
        self.assertEqual(ad.problem(), "")
        self.assertEqual((log[-1]["scenes"], log[-1]["black"], log[-1]["override"]), (TA.FIVE, TA.FIVE[3:], True))
        self.assertEqual(ad.result["missing"], [])                                     # nothing failed
        os.remove(f"{self.dirs['merged']}/{TA.FIVE[1]}_1920_merged_full_sbs.mp4")      # a scene that did fail
        self.run_stage(ad, [])
        self.assertIn(TA.FIVE[1], ad.problem())
        self.assertNotIn(TA.FIVE[4], ad.problem())

    def test_time_and_space(self):
        probe = {"frames": 144000, "duration": 6000.0, "width": 1920, "height": 1080}
        on = self.opts(credits_found=["5400.0-6000.0"])
        off = self.opts(credits_2d=False)
        a, b = timing.estimate(on, probe), timing.estimate(off, probe)
        self.assertAlmostEqual(a["stages"]["inpainting"] / b["stages"]["inpainting"], 0.9, delta=0.02)
        self.assertEqual(a["stages"]["final"], b["stages"]["final"])
        need = []
        for o in (on, off):
            preflight.check_disk(self.project, probe, o.to_dict(),
                                 estimate_fn=lambda w, h, n, **k: need.append(n) or {"peak": 1})
        self.assertEqual(need, [129600, 144000])


class PageTest(TC.Base):
    def looked(self, ac):
        self.assertTrue(TC.wait_for(lambda: ac.property("creditsState") != "looking"))

    def test_looked_for_when_asked(self):
        calls, gate = [], threading.Event()

        def fn(src, seconds, gpu=False, abort=None):
            calls.append(src); gate.wait(5)
            return [(5000.0, 5175.0)]
        ac = self.make(credits_fn=fn)
        self.fill(ac)
        self.assertEqual((calls, ac.property("creditsText")), ([], ""))                # off: nothing is read
        ac.setOption("credits_2d", True)
        self.assertEqual(ac.property("creditsText"), "Looking for the end credits...")
        self.assertIn("Looking for the end credits...", ac.property("optionProblems"))
        gate.set(); self.looked(ac)
        self.assertEqual(ac.property("creditsText"), "Found at 1:23:20, 2:55 long. They stay in 2D.")
        self.assertEqual(ac.property("optionProblems"), [])
        ac.setOption("credits_2d", False)
        self.assertEqual((ac.property("creditsText"), ac._opts.credit_spans()), ("", []))
        ac.setOption("credits_2d", True)
        self.assertEqual(len(calls), 1)                                                # kept for this movie
        other = os.path.join(self.tmp, "other.mkv"); Path(other).write_bytes(b"x")
        ac.setOption("source", other); self.looked(ac)
        self.assertEqual(len(calls), 2)

    def test_none_or_unreadable_says_so(self):
        ac = self.make(credits_fn=lambda *a, **k: [])
        self.fill(ac); ac.setOption("credits_2d", True); self.looked(ac)
        self.assertIn("No end credits found", ac.property("creditsText"))

        def bad(*a, **k): raise ValueError("no")
        ac._credits_fn = bad
        ac.lookForCredits(); self.looked(ac)
        self.assertIn("couldn't be looked for", ac.property("creditsText"))
        self.assertEqual(ac.property("optionProblems"), [])                            # Convert isn't held up


if __name__ == "__main__":
    unittest.main()
