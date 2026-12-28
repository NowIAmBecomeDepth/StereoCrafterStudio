"""The Depth Map stage's VRAM and time estimate (studio/depth_cost.py; user, 2026-12-21): near what was measured, up
with the settings that cost more, and a finished job's real peak and speed kept -- a stopped one's not. No GPU, no
torch; Studio's settings redirected.

    python -m unittest studio.tests.test_depth_cost
"""

from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PySide6.QtCore import QCoreApplication, QObject, Signal

import studio.tests  # noqa: E402,F401  -- the settings and the job record go to a temp folder, before the project loads
from studio import depth_cost as D, settings_store

DC = {"target_width": 768, "target_height": 448, "window_size": 120, "overlap": 100, "inference_steps": 5,
      "cpu_offload": "model", "process_length": -1}
DVD = {"input_size": 480, "width": 896, "window": 81, "overlap": 9}
VDA = {"model_size": "Large", "input_size": 518, "use_fp16": True, "run_mode": "Online"}


def total(engine, opts, w=1920, h=1080, n=300, **kw):
    return D.clip(engine, opts, w, h, n, **kw)["total"]


class Prices(unittest.TestCase):
    def test_near_the_measured_runs(self):
        self.assertAlmostEqual(total("depthcrafter", DC), 9.3, delta=0.5)
        self.assertAlmostEqual(total("dvd", DVD), 9.7, delta=1.2)
        self.assertAlmostEqual(total("dvd", dict(DVD, use_tensorrt=True)), 12.1, delta=1.2)
        self.assertAlmostEqual(total("vda", VDA, 1920, 800), 12.0, delta=1.2)
        self.assertAlmostEqual(total("vda", dict(VDA, model_size="Base"), 1920, 800), 6.0, delta=0.8)

    def test_dearer_settings_cost_more(self):
        self.assertGreater(total("depthcrafter", DC), total("depthcrafter", dict(DC, window_size=60, overlap=45)))
        self.assertGreater(total("depthcrafter", dict(DC, target_width=1024, target_height=576)), total("depthcrafter", DC))
        self.assertLess(total("dvd", dict(DVD, use_lightvae=True)), total("dvd", DVD))
        self.assertGreater(total("vda", dict(VDA, use_fp16=False)), total("vda", VDA))

    def test_dvd_past_the_card_is_priced_in_tiles(self):
        big = dict(DVD, input_size=576, width=1280, use_tensorrt=True)       # 4:3 -> 1280x960 (user, 2026-12-23: 26 GB)
        self.assertLess(total("dvd", big, 1440, 1080), 14.0)
        self.assertGreater(total("dvd", big, 1440, 1080), 12.0)              # the model and its window still count
        self.assertEqual(D._dvd_tile(480, 896, 81, False, 16.0), (1.0, 1.0))
        share, work = D._dvd_tile(720, 1344, 81, True, 16.0)                 # the 704x720 tiles that job really used
        self.assertAlmostEqual(share, 704 / 1344)
        self.assertGreater(work, 1.0)
        self.assertGreater(D._dvd_tile(960, 1280, 81, False, 8.0)[1], D._dvd_tile(960, 1280, 81, False, 16.0)[1])

    def test_max_frames_shortens_the_clip(self):
        self.assertEqual(D.clip("depthcrafter", dict(DC, process_length=50), 1920, 1080, 300)["frames"], 50)

    def test_the_list(self):
        sizes, frames = ["1920x1080", "1920x1080", "", "1920x1080"], [100, 300, 0, 500]
        got = D.price("vda", VDA, sizes, frames, [False, False, False, True])
        self.assertEqual((got["listClips"], got["listUnknown"], got["listFrameTotal"], got["picked"]), (3, 1, 400, False))
        one = D.price("vda", VDA, sizes, frames, [], picked=0)
        self.assertTrue(one["picked"])
        self.assertEqual(one["nf"], 100)

    def test_an_empty_list_prices_a_typical_clip(self):
        got = D.price("dvd", DVD, [], [], [])
        self.assertGreater(got["total"], 0)
        self.assertEqual((got["listClips"], got["listSeconds"]), (0, 0))


class FakeCtl(QObject):
    stateChanged = Signal()

    def __init__(self, opts):
        super().__init__()
        self.busy, self._opts, self._runner = False, opts, None
        self._stop = threading.Event()

    def _values(self):
        return self._opts

    def run(self, timings, stop=False):
        self._runner = SimpleNamespace(timings=timings)
        self.busy = True
        self.stateChanged.emit()
        if stop:
            self._stop.set()
        self.busy = False
        self.stateChanged.emit()


class Kept(unittest.TestCase):
    def setUp(self):
        self.app = QCoreApplication.instance() or QCoreApplication([])
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(settings_store, "CONFIG_DIR", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        self.ctl = FakeCtl(VDA)
        self.cost = D.DepthCost({"vda": self.ctl})
        t = mock.patch.object(D, "_torch", return_value=SimpleNamespace(cuda=SimpleNamespace(
            reset_peak_memory_stats=lambda: None, max_memory_allocated=lambda: 9 * D.GB, memory_reserved=lambda: 9 * D.GB)))
        t.start()
        self.addCleanup(t.stop)

    def ask(self):
        return self.cost.price("vda", VDA, ["1920x1080"], [300], [False], 0)

    def test_a_finished_job_corrects_the_estimate_and_is_kept(self):
        before = self.ask()
        self.assertTrue(before["rough"])
        self.ctl.run([(300, 2 * before["seconds"], 1920, 1080)])
        after = self.ask()
        self.assertFalse(after["rough"])
        self.assertAlmostEqual(after["total"], 9.0, delta=0.05)
        self.assertAlmostEqual(after["seconds"], 2 * before["seconds"], delta=0.1)
        self.assertEqual(self.cost._rev, 1)
        again = D.DepthCost({"vda": FakeCtl(VDA)}).price("vda", VDA, ["1920x1080"], [300], [False], 0)
        self.assertAlmostEqual(again["total"], 9.0, delta=0.05)

    def test_a_stopped_job_keeps_nothing(self):
        before = self.ask()
        self.ctl.run([(300, 1000.0, 1920, 1080)], stop=True)
        self.assertEqual(self.ask(), before)

    def test_a_job_that_built_an_engine_keeps_nothing(self):
        before = self.ask()
        with mock.patch.object(D, "_builds", side_effect=[0, 1, 1, 1]):
            self.ctl.run([(300, 1000.0, 1920, 1080)])
        self.assertEqual(self.ask(), before)

    def test_runs_kept_before_that_are_dropped(self):
        key = D.clip("vda", VDA, 1920, 1080, 300)["key"]
        before = self.ask()
        settings_store.save("depth_runs", {"vda": {key: {"flags": "Large|fp16|", "gb_ratio": 1.8}}})
        got = D.DepthCost({"vda": FakeCtl(VDA)}).price("vda", VDA, ["1920x1080"], [300], [False], 0)
        self.assertEqual(got, before)


if __name__ == "__main__":
    unittest.main()
