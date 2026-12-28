"""Inpainting V2 as Edge Fill's third Inpainter (user, 2026-11-22: "inpaint v2 seems to be excellent at filling in
the left edges ... use that as an edge fill option on bad inpaint 1 clips"; "it should have all the settings we used
today as default too").

Without the GPU: test_edge_fill's made-up clips and stand-in worker for the fill; a fake engine for the worker's
own window (what V2 is handed: the hole greyed, Close Holes, the window before's frames as known picture).

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_edge_fill_v2 -v
"""

from __future__ import annotations

import json
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first
import numpy as np  # noqa: E402
import torch  # noqa: E402

from core.removal import edge_fill as F, erase as E, v2_env, v2_worker  # noqa: E402
from studio.tests import test_edge_fill as T  # noqa: E402  -- the module, so its tests aren't collected here
FILL, H, N, W, _fake_worker = T.FILL, T.H, T.N, T.W, T._fake_worker


class V2FillTest(unittest.TestCase):
    setUp = T.EdgeFillTest.setUp
    tearDown = T.EdgeFillTest.tearDown

    def _fill(self, worker, lora=True, steps=50, **patches):
        g = F.find_groups(self.out)[0]
        with mock.patch.object(E, "_run_worker", worker), \
                mock.patch.object(v2_env, "available", lambda: True), \
                mock.patch.object(v2_env, "lora_ready", lambda: lora), \
                mock.patch.object(F.rose_env, "ready", lambda: False), \
                mock.patch("core.common.recycle_bin.send_to_recycle_bin", lambda p: False):
            for target, name, value in patches.get("extra", ()):
                mock.patch.object(target, name, value).start()
            try:
                return g, F.fill(g, F.find_mask(g, self.masks), lambda *a: None, threading.Event(), steps=steps,
                                 grain=False, settings={}, inpainter=v2_env.LABEL)
            finally:
                mock.patch.stopall()
                self._no_copy.start()
                self._no_depth.start()

    def test_it_paints_the_strip_with_todays_v2_settings(self):
        g, r = self._fill(_fake_worker)
        job = _fake_worker.calls[0]
        self.assertEqual(job["inpainter"], "v2")
        self.assertEqual((job["steps"], job["sampler"], job["distill"]), (4, "lcm", 1.0), "LoRA + LCM at 4 steps")
        self.assertTrue(job["fp8"] and job["sage"] and job["close_holes"] and job["steady_context"])
        self.assertEqual(job["offload"], "mmgp")
        self.assertNotIn("rose_dir", job)
        after = list(E._reader(g.files["R"], W, H, "rgb24"))
        fill = after[N // 2][:, :r["edges"][0]["strip"] - 2].reshape(-1, 3).mean(axis=0)
        self.assertLess(np.abs(fill - FILL).max(), 25, "the strip is the inpainter's")

    def test_without_the_lora_it_runs_15_euler_steps(self):
        self._fill(_fake_worker, lora=False)
        job = _fake_worker.calls[0]
        self.assertEqual((job["steps"], job["sampler"], job["distill"]), (15, "euler", 0.0))

    def test_its_steps_box_sets_the_steps(self):
        """V2's own Steps (user, 2026-11-24): 1-6 as typed, anything else (ROSE's 50) its 4; 15 without the LoRA."""
        for asked, runs in ((1, 1), (6, 6), (2, 2), (7, 4), (0, 4), (None, 4)):
            _fake_worker.calls.clear()
            self._fill(_fake_worker, steps=asked)
            self.assertEqual(_fake_worker.calls[0]["steps"], runs, f"asked {asked}")
        _fake_worker.calls.clear()
        self._fill(_fake_worker, lora=False, steps=2)
        self.assertEqual(_fake_worker.calls[0]["steps"], 15)

    def test_it_sees_a_wider_crop(self):
        widths = []

        def worker(job_path, *a, **k):
            with open(job_path, encoding="utf-8") as f:
                widths.append(np.load(json.load(f)["chunks"][0]["frames"]).shape[2])
            _fake_worker(job_path, *a, **k)
        self._fill(worker)                                     # this clip: the grain band's floor decides
        self._fill(worker, extra=[(v2_env, "CROP_OF_HEIGHT", 2.2)])
        self.assertGreater(widths[1], widths[0], "V2's own crop share is used")

    def test_each_window_names_the_one_before_for_steady_context(self):
        """Two overlapping windows: the second carries the first's fill file and the frames they share."""
        def two(flags, window=E.WINDOW, overlap=E.OVERLAP, context=0):
            return [(0, 9), (3, 9)]
        self._fill(_fake_worker, extra=[(E, "plan_windows", two)])
        chunks = _fake_worker.calls[0]["chunks"]
        first, second = chunks[0], chunks[1]
        self.assertNotIn("prev_out", first)
        self.assertEqual(second["prev_out"], first["out"])
        self.assertEqual(second["context"], 6)

    def test_not_downloaded_says_where_to_get_it(self):
        g = F.find_groups(self.out)[0]
        with mock.patch.object(v2_env, "available", lambda: False):
            with self.assertRaises(RuntimeError) as cm:
                F.fill(g, F.find_mask(g, self.masks), lambda *a: None, threading.Event(), settings={},
                       inpainter=v2_env.LABEL)
        self.assertIn("Inpainting V2 page", str(cm.exception))

    def test_the_runner_starts_v2s_worker(self):
        fake = os.path.join(self.tmp, "fake_v2.py")
        with open(fake, "w", encoding="utf-8") as f:
            f.write("import json, sys\nimport numpy as np\njob = json.load(open(sys.argv[1]))\n"
                    "for k, c in enumerate(job['chunks'], 1):\n"
                    "    print('CHUNK', k, len(job['chunks']), flush=True)\n"
                    "    for s in range(1, job['steps'] + 1):\n        print('STEP', s, job['steps'], flush=True)\n"
                    "    np.save(c['out'], np.load(c['frames']))\n    print('DONE', k, flush=True)\n")
        paths = {s: os.path.join(self.tmp, f"{s}.npy") for s in ("f", "m", "o")}
        np.save(paths["f"], np.zeros((5, 16, 16, 3), np.uint8))
        np.save(paths["m"], np.zeros((5, 16, 16), np.uint8))
        jp = os.path.join(self.tmp, "job.json")
        with open(jp, "w", encoding="utf-8") as f:
            json.dump({"inpainter": "v2", "steps": 4,
                       "chunks": [{"frames": paths["f"], "masks": paths["m"], "out": paths["o"]}]}, f)
        said = []

        def no_rose():
            raise AssertionError("ROSE's Python started")
        with mock.patch.object(v2_env, "command", lambda p: [sys.executable, "-u", fake, p]), \
                mock.patch.object(E.rose_env, "python", no_rose):
            E._run_worker(jp, 1, 4, lambda f, t: said.append(t), threading.Event(), 0.0, 1.0)
        self.assertTrue(os.path.isfile(paths["o"]))
        self.assertTrue(said and all(t.startswith("Inpainting V2:") for t in said), said)
        self.assertIn("step 4 of 4", said[-1])


class _FakeVae:
    class config:
        z_dim = 16
        latents_mean = [0.0] * 16
        latents_std = [1.0] * 16
    dtype = torch.float32

    def decode(self, latents, return_dict=False):
        return (self.seen * 2 - 1,)               # the conditioning V2 was handed, as its "picture"


class _FakeEngine:
    vae_scale_factor_spatial, vae_scale_factor_temporal, transformer_patch_size = 8, 4, 2
    transformer = videoprocessor = None

    def __init__(self):
        self.vae = _FakeVae()


class _FakeE:
    def __init__(self, engine):
        self.engine, self.masks = engine, []

    def spatial_tiled_process(self, cond, mask, tile_num, tile_overlap, *a, **k):
        self.engine.vae.seen = cond.clone()
        self.masks.append(mask.clone())
        _, _, f, h, w = cond.shape
        return torch.zeros(1, 16, (f - 1) // 4 + 1, h // 8, w // 8)


class WorkerWindowTest(unittest.TestCase):
    """v2_worker.paint: what V2 is handed for one window."""

    def setUp(self):
        self.frames = np.full((9, 32, 48, 3), 200, np.uint8)
        self.masks = np.zeros((9, 32, 48), bool)
        self.masks[:, :, :16] = True
        self.masks[:, 2::4, 4:8] = False           # thin lines of real picture through the hole, as splats have

    def run_paint(self, **kw):
        engine = _FakeEngine()
        fake = _FakeE(engine)
        out = v2_worker.paint(engine, fake, self.frames, self.masks, None, None, torch, **kw)
        return out, fake.masks[0]

    def test_the_hole_is_greyed_and_the_rest_kept(self):
        out, _ = self.run_paint()
        self.assertEqual((out.shape, out.dtype), (self.frames.shape, np.uint8))
        self.assertTrue((np.abs(out[:, :, 9:16].astype(int) - 128) <= 1).all(), "the hole greyed, as V2 does")
        self.assertTrue((out[:, :, 20:] == 200).all())

    def test_close_holes_fills_the_thin_lines(self):
        _, plain = self.run_paint()
        _, closed = self.run_paint(close_holes=True)
        self.assertEqual(float(plain[0, 0, 0, 2, 5]), 0.0)
        self.assertEqual(float(closed[0, 0, 0, 2, 5]), 1.0)

    def test_steady_context_hands_the_window_befores_frames_as_known(self):
        before = np.full((6, 32, 48, 3), 60, np.uint8)
        out, mask = self.run_paint(context=before[-4:])
        self.assertTrue((mask[0, :, :4] == 0).all(), "the shared frames are known, not holes")
        self.assertTrue((mask[0, 0, 4:, :, 9:16] == 1).all(), "the new frames' hole is still painted")
        self.assertTrue((np.abs(out[:4].astype(int) - 60) <= 1).all(), "the shared frames are the fill before")


class SettingsTest(unittest.TestCase):
    def test_the_choice(self):
        from studio.stages.edgefill import settings as ES
        self.assertIn("Inpainting V2", ES.INPAINTERS)
        self.assertEqual(ES.INPAINTERS, list(F.INPAINTERS))
        self.assertEqual(ES.INPAINTERS[0], "MiniMax-Remover", "the default stays first")
        self.assertEqual(ES.coerce("inpainter", "Inpainting V2"), "Inpainting V2")
        o = ES.fill_options({**ES.DEFAULTS, "inpainter": "Inpainting V2"})
        self.assertTrue(ES.describe(o).startswith("Inpainting V2,"), ES.describe(o))

    def test_its_steps(self):
        from studio.stages.edgefill import settings as ES
        self.assertEqual(ES.DEFAULTS["v2_steps"], 4)
        self.assertEqual(ES.V2_STEPS_RANGE, v2_env.STEPS_RANGE)
        self.assertIn("v2_steps", ES.CLIP_KEYS, "a clip's sidecar keeps it")
        self.assertEqual([ES.coerce("v2_steps", v) for v in ("1", "6", "9", "0", "x")], [1, 6, 6, 1, 4])
        o = ES.fill_options({**ES.DEFAULTS, "inpainter": "Inpainting V2", "v2_steps": 2, "steps": 50})
        self.assertEqual(o["steps"], 2)
        self.assertIn("2 steps", ES.describe(o))
        self.assertEqual(ES.fill_options({**ES.DEFAULTS, "v2_steps": 2})["steps"], 6, "ROSE keeps its own")


if __name__ == "__main__":
    unittest.main()
