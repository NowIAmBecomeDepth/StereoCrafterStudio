"""Auto Convert's backdrop frame picker (studio/autoconvert/frames.py; user, 2026-11-16: "a closeup of nothing
or an unflattering shot or something in motion" never wins) and the controller's one pick per video. Frames are
made with numpy here: no footage, no GPU."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
import numpy as np  # noqa: E402

from studio.autoconvert import frames as F  # noqa: E402


def sharp_frame(seed=1):
    """A busy, well-lit, colourful picture: detail all over."""
    rng = np.random.default_rng(seed)
    img = np.full((360, 640, 3), 115, np.uint8)
    for _ in range(140):
        x, y = int(rng.integers(0, 600)), int(rng.integers(0, 330))
        img[y:y + 30, x:x + 40] = rng.integers(30, 230, 3)
    return img


def flat_frame(level=8):
    return np.full((360, 640, 3), level, np.uint8)


def blurred(img):
    import cv2
    return cv2.GaussianBlur(img, (0, 0), 9)


class FakeCap:
    """cv2.VideoCapture's surface over a list of frames."""

    def __init__(self, frames):
        self.frames, self.pos, self.released = frames, 0, False

    def get(self, prop):
        import cv2
        return float(len(self.frames)) if prop == cv2.CAP_PROP_FRAME_COUNT else 0.0

    def set(self, prop, value):
        self.pos = int(value)
        return True

    def read(self):
        if 0 <= self.pos < len(self.frames):
            f = self.frames[self.pos]
            self.pos += 1
            return True, f
        return False, None

    def release(self):
        self.released = True


class PickTest(unittest.TestCase):
    def test_candidates_spread_over_the_middle(self):
        self.assertEqual(F.candidates(1000, 10)[0], 100)
        self.assertEqual(F.candidates(1000, 10)[-1], 900)
        self.assertEqual(len(F.candidates(1000, 10)), 10)
        self.assertEqual(F.candidates(3, 10), [0, 1, 2])
        self.assertEqual(F.candidates(0, 10), [])

    def test_sharp_beats_blurred_and_black(self):
        good = sharp_frame()
        scored = [F.measures(flat_frame(), flat_frame()), F.measures(blurred(good), blurred(good)),
                  F.measures(good, good)]
        self.assertEqual(F.pick(scored), 2)
        self.assertEqual(F.pick([]), -1)

    def test_motion_loses_to_a_still_frame(self):
        a, b = sharp_frame(1), sharp_frame(2)
        moving = F.measures(a, b)                  # the frame 3 later is another picture
        still = F.measures(sharp_frame(3), sharp_frame(3))
        self.assertGreater(still["still"], moving["still"])

    def test_best_frame_on_a_video(self):
        # 100 frames: black everywhere except a sharp stretch around 60 %
        video = [flat_frame() for _ in range(100)]
        for i in range(55, 70):
            video[i] = sharp_frame()
        cap = FakeCap(video)
        got = F.best_frame("x.mp4", n=10, open_fn=lambda p: cap)
        self.assertTrue(55 <= got < 70, got)
        self.assertTrue(cap.released)
        every = F.ranked("x.mp4", n=10, open_fn=lambda p: FakeCap(video))
        self.assertEqual(len(every), 10)
        self.assertEqual(every[0], got)                  # best first, every candidate kept
        self.assertEqual(len(set(every)), 10)

    def test_unreadable_and_stopped(self):
        self.assertEqual(F.best_frame("x.mp4", open_fn=lambda p: FakeCap([])), -1)
        self.assertEqual(F.ranked("x.mp4", open_fn=lambda p: FakeCap([])), [])
        import threading
        stop = threading.Event(); stop.set()
        self.assertEqual(F.best_frame("x.mp4", stop=stop, open_fn=lambda p: FakeCap([sharp_frame()] * 20)), -1)


class GpuTest(unittest.TestCase):
    """ranked_gpu: the candidates through NVDEC (FFmpeg), one call up to 1080p, GPU_BATCH a call above; the CPU
    whenever the GPU can't (user, 2026-11-16: the setup page's movie on the GPU). FFmpeg is a stand-in here."""

    def fake_run(self, width, height, frames=2000, fail_after=None, short=False):
        import json
        import subprocess
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            if cmd[0] == "ffprobe":
                out = json.dumps({"streams": [{"width": width, "height": height, "avg_frame_rate": "24/1",
                                               "nb_frames": str(frames)}]})
                return subprocess.CompletedProcess(cmd, 0, out.encode(), b"")
            if fail_after is not None and len(calls) - 1 > fail_after:
                return subprocess.CompletedProcess(cmd, 1, b"", b"No NVDEC for this codec")
            n = cmd.count("-i")
            w = max(2, int(round(width * F.GPU_HEIGHT / height / 2)) * 2)
            pics = []
            for k in range(n):
                f = sharp_frame(k + 1) if k == 1 else flat_frame(40)
                f = np.ascontiguousarray(np.resize(f, (F.GPU_HEIGHT, w, 3)))
                pics += [f] * (F.STILL_GAP + 1)
            data = b"".join(p.tobytes() for p in pics)
            return subprocess.CompletedProcess(cmd, 0, data[:-10] if short else data, b"")
        return run, calls

    def test_one_call_for_1080p(self):
        run, calls = self.fake_run(1920, 800)
        got = F.ranked_gpu("m.mkv", 14, run=run, fallback=lambda *a: ["cpu"])
        ffmpeg = [c for c in calls if c[0] == "ffmpeg"]
        self.assertEqual(len(ffmpeg), 1)
        self.assertEqual(ffmpeg[0].count("-i"), 14)
        self.assertIn("cuda", ffmpeg[0])
        self.assertIn("scale_cuda", " ".join(ffmpeg[0]))
        self.assertEqual(len(got), 14)
        self.assertEqual(got[0], F.candidates(2000, 14)[1])       # the sharp one wins

    def test_batches_for_4k(self):
        run, calls = self.fake_run(3840, 2160)
        got = F.ranked_gpu("m.mkv", 14, run=run, fallback=lambda *a: ["cpu"])
        self.assertEqual([c.count("-i") for c in calls if c[0] == "ffmpeg"], [5, 5, 4])
        self.assertEqual(len(got), 14)

    def test_the_cpu_when_the_gpu_cant(self):
        for kw in ({"fail_after": 0}, {"short": True}):
            run, _calls = self.fake_run(1920, 1080, **kw)
            self.assertEqual(F.ranked_gpu("m.mkv", 14, run=run, fallback=lambda *a: ["cpu"]), ["cpu"], kw)

        def no_ffprobe(cmd, **kw):
            raise FileNotFoundError(2, "no ffprobe")
        self.assertEqual(F.ranked_gpu("m.mkv", 14, run=no_ffprobe, fallback=lambda *a: ["cpu"]), ["cpu"])


class ControllerPickTest(unittest.TestCase):
    """AutoConvert.backdropFrames: one pick per video, on a worker, in Cinema mode."""

    def setUp(self):
        from PySide6.QtCore import QCoreApplication
        self.app = QCoreApplication.instance() or QCoreApplication([])
        self.tmp = tempfile.mkdtemp(prefix="ac-frames-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.movie = os.path.join(self.tmp, "Film.mkv")
        Path(self.movie).write_bytes(b"x")

    def test_the_movie_on_the_gpu_only_on_the_setup_page(self):
        import time
        from studio.autoconvert.controller import AutoConvert
        from studio.autoconvert.sequencer import Sequencer
        used = []
        busy = [""]
        ac = AutoConvert({}, busy_fn=lambda: busy[0], sequencer=Sequencer({}, keep_awake=lambda on: None),
                         shapes_fn=lambda src, auto_crop=True, abort=None: {"shapes": ["16:9"]},
                         auto_crop_fn=lambda: True, probe_fn=lambda src: {"duration": 60.0},
                         length_fn=lambda p: 0.0, top_luma_fn=lambda p: 0.2,
                         frame_fn=lambda p, n: used.append(("cpu", os.path.basename(p))) or [5],
                         movie_frame_fn=lambda p, n: used.append(("gpu", os.path.basename(p))) or [7])
        ac.setSimpleMode(True)
        ac.setOption("source", self.movie)
        deadline = time.time() + 5
        while time.time() < deadline and not used:
            self.app.processEvents(); time.sleep(0.01)
        self.assertEqual(used, [("gpu", "Film.mkv")])
        other = os.path.join(self.tmp, "Other.mkv")
        Path(other).write_bytes(b"x")
        busy[0] = "DepthCrafter"                          # a stage job of the user's holds the GPU
        ac.setOption("source", other)
        deadline = time.time() + 5
        while time.time() < deadline and len(used) < 2:
            self.app.processEvents(); time.sleep(0.01)
        self.assertEqual(used[-1], ("cpu", "Other.mkv"))
        ac.setSimpleMode(False)

    def test_opened_in_cinema_mode_picks_without_a_switch(self):
        """Cinema mode is remembered: Studio opening in it must pick the backdrop's frame on its own (user,
        2026-11-16: it stayed on its first frame and "Don't like this frame?" never had any)."""
        import time
        import studio.settings_store as ss
        from studio.autoconvert.controller import AutoConvert
        from studio.autoconvert.sequencer import Sequencer
        ss.save("autoconvert_ui", {"simple": True})
        ss.save("autoconvert", dict(ss.load("autoconvert"), source=self.movie))
        used = []
        ac = AutoConvert({}, busy_fn=lambda: "", sequencer=Sequencer({}, keep_awake=lambda on: None),
                         shapes_fn=lambda src, auto_crop=True, abort=None: {"shapes": ["16:9"]},
                         auto_crop_fn=lambda: True, probe_fn=lambda src: {"duration": 60.0},
                         length_fn=lambda p: 0.0, top_luma_fn=lambda p: 0.2,
                         frame_fn=lambda p, n: used.append(os.path.basename(p)) or [9, 3])
        self.assertTrue(ac.property("simpleMode"))
        deadline = time.time() + 5
        while time.time() < deadline and ac.property("backdropFrames").get(self.movie) != 9:
            self.app.processEvents(); time.sleep(0.01)
        self.assertEqual(used, ["Film.mkv"])
        self.assertEqual(ac.property("backdropChoices").get(self.movie), [9, 3])
        ac.pickBackdrop()                                   # the strip asking again: known, not picked twice
        for _ in range(10):
            self.app.processEvents(); time.sleep(0.01)
        self.assertEqual(used, ["Film.mkv"])
        ac.setSimpleMode(False)

    def test_picked_once_on_a_worker(self):
        import threading
        import time
        from studio.autoconvert.controller import AutoConvert
        from studio.autoconvert.sequencer import Sequencer
        asked = []

        def pick(path, n):
            asked.append((os.path.basename(path), n, threading.current_thread() is threading.main_thread()))
            return [1234, 600, 2000]

        ac = AutoConvert({}, busy_fn=lambda: "", sequencer=Sequencer({}, keep_awake=lambda on: None),
                         shapes_fn=lambda src, auto_crop=True, abort=None: {"shapes": ["16:9"]},
                         auto_crop_fn=lambda: True, probe_fn=lambda src: {"duration": 60.0},
                         length_fn=lambda p: 0.0, top_luma_fn=lambda p: 0.2, frame_fn=pick)
        ac.setSimpleMode(True)
        ac.setOption("source", self.movie)
        deadline = time.time() + 5
        while time.time() < deadline and ac.property("backdropFrames").get(self.movie) != 1234:
            self.app.processEvents(); time.sleep(0.01)
        self.assertEqual(ac.property("backdropFrames").get(self.movie), 1234)
        self.assertEqual(asked, [("Film.mkv", F.MOVIE_CANDIDATES, False)])   # the movie's count, off the UI thread
        self.assertEqual(ac.property("backdropChoices").get(self.movie), [1234, 600, 2000])
        ac.chooseBackdrop(self.movie, 600)                                    # "Don't like this frame?"
        self.assertEqual(ac.property("backdropFrames").get(self.movie), 600)
        # (a fresh controller in Cinema mode picks its own on start: not counted in `asked`)
        again = AutoConvert({}, busy_fn=lambda: "", sequencer=Sequencer({}, keep_awake=lambda on: None),
                            frame_fn=lambda p, n: [1234, 600, 2000])
        self.assertEqual(again.property("backdropFrames").get(self.movie), 600)   # remembered
        import studio.settings_store as ss
        saved = ss.load("autoconvert_frames")
        self.assertEqual(saved["version"], F.VERSION)
        # the movie re-encoded under the same name: the old choice is forgotten
        time.sleep(1.1)
        Path(self.movie).write_bytes(b"another file")
        self.assertIsNone(again.property("backdropFrames").get(self.movie))
        # a choice saved under another picker version: forgotten on the next start
        ss.save("autoconvert_frames", dict(saved, version=F.VERSION - 1))
        older = AutoConvert({}, busy_fn=lambda: "", sequencer=Sequencer({}, keep_awake=lambda on: None),
                            frame_fn=lambda p, n: [1234, 600, 2000])
        self.assertEqual(older._chosen, {})                   # the old version's choice: forgotten
        ac.setOption("source", "")
        ac.setOption("source", self.movie)                                     # known: not picked again
        for _ in range(20):
            self.app.processEvents(); time.sleep(0.01)
        self.assertEqual(len(asked), 1)
        ac.setSimpleMode(False)


if __name__ == "__main__":
    unittest.main()
