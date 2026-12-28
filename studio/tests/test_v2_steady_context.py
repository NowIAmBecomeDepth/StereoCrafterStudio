"""Inpainting V2's Steady Context and padded last chunk, through the real run_inpaint loop.

User, 2026-11-22: the fill jumped where a chunk starts (135473 f152 new stray hairs and a moved cheek line;
ThinkHero f436 a helmet side out of nothing). A chunk's overlap frames carried the frames already made, but
their holes stayed holes, so the model redrew them. Steady Context (a switch, off by default) marks them known.
Also: a clip that ends a few frames into a chunk is padded with its last frame, not run as a tiny tail.
Cross-fade (2026-11-25, maypetegrieve00075459): with Steady Context off, each chunk's last overlap frames are
held back and dissolve into the next chunk's redraw of them, instead of a hard cut where the next chunk starts.

Tiny lossless clips; the model's parts are the resume test's fakes (test_inpainting_v2_layout's harness).

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_v2_steady_context -v
"""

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
from studio.tests.test_inpainting_v2_layout import E, _MemoryWriter, _FakeEngine, _eye, _fake_denoise, _write  # noqa: E402

import numpy as np  # noqa: E402
import torch  # noqa: E402

SETTINGS = dict(frames_chunk=17, frames_overlap=4, tile_overlap=0, tile_num=1, inference_steps=3, seed=7)


class SteadyContextTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v2steady_")
        self.out = os.path.join(self.tmp, "out")
        self.masks, self.conds = [], []

        def recording(cond, mask, *a, **k):
            self.masks.append(mask[0, 0].mean(dim=(1, 2)).numpy().copy())  # each frame's hole share
            self.conds.append(cond.clone())
            return _fake_denoise(cond, mask, *a, **k)

        self._saved = (E.spatial_tiled_process, E.StreamingVideoWriter)
        E.spatial_tiled_process = recording
        E.StreamingVideoWriter = _MemoryWriter

    def tearDown(self):
        E.spatial_tiled_process, E.StreamingVideoWriter = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_clip(self, frames, **kw):
        mask, warp = _eye(frames, 90, 20)
        path = os.path.join(self.tmp, f"c{frames}_64_splatted2.mp4")
        if not os.path.exists(path):
            _write(path, np.concatenate([mask, warp], 2))
        _MemoryWriter.written = {}
        self.masks, self.conds = [], []
        E.run_inpaint(_FakeEngine(), path, self.out, prompt="", free_text_encoder=False, **SETTINGS, **kw)
        return next(iter(_MemoryWriter.written.values()))

    def test_off_the_overlap_frames_are_still_holes(self):
        self.run_clip(30)
        self.assertGreater(len(self.masks), 1)
        self.assertTrue((self.masks[1][:4] > 0).all(), self.masks[1])

    def test_on_the_overlap_frames_are_known_and_the_new_frames_still_holes(self):
        """Fails without the patch (run_inpaint has no steady_context)."""
        self.run_clip(30, steady_context=True)
        self.assertGreater(len(self.masks), 1)
        self.assertTrue((self.masks[0] > 0).all(), "the first chunk has no context to keep")
        second = self.masks[1]
        overlap = 4
        self.assertTrue((second[:overlap] == 0).all(), second)
        self.assertTrue((second[overlap:] > 0).all(), second)

    def test_off_the_overlap_frames_are_the_splat_painted_afresh(self):
        """Cross-fade: handed V2's last fill, a chunk copied it and jumped at its first new frame. Fails before."""
        self.run_clip(30)
        first, second = self.conds[0], self.conds[1]
        self.assertTrue(torch.equal(second[:, :, :4], first[:, :, 13:17]), "the splat, its holes grey")

    def test_a_padded_last_chunk_writes_exactly_the_clips_frames(self):
        """31 frames, chunk 17: the last chunk runs past the end; the output still has 31 frames."""
        out = self.run_clip(31)
        self.assertEqual(len(out), 31)
        lengths = [len(m) for m in self.masks]
        self.assertTrue(all(n % 4 == 1 and n <= 17 for n in lengths), lengths)


class CrossFadeTest(unittest.TestCase):
    """Each chunk's fill a level apart (a fake model adding 0.2 a chunk): a hard cut jumps ~51 levels at once."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v2xfade_")
        self.calls = 0

        def offset(cond, mask, *a, **k):
            lat = _fake_denoise(cond, mask, *a, **k)
            lat[:, :3] += 0.4 * self.calls      # decoded: +0.2 = +51 levels a chunk
            self.calls += 1
            return lat

        self._saved = (E.spatial_tiled_process, E.StreamingVideoWriter)
        E.spatial_tiled_process = offset
        E.StreamingVideoWriter = _MemoryWriter

    def tearDown(self):
        E.spatial_tiled_process, E.StreamingVideoWriter = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_clip(self, frames=30, **kw):
        mask, warp = _eye(frames, 40, 20)
        warp[:] = 60                             # a still picture: only the chunks' own levels change
        path = os.path.join(self.tmp, f"x{frames}_64_splatted2.mp4")
        _write(path, np.concatenate([mask, warp], 2))
        _MemoryWriter.written = {}
        self.calls = 0
        E.run_inpaint(_FakeEngine(), path, os.path.join(self.tmp, "out"), prompt="", free_text_encoder=False,
                      **SETTINGS, **kw)
        out = np.stack(next(iter(_MemoryWriter.written.values()))).astype(float)
        return out, np.diff(out.mean(axis=(1, 2, 3)))

    def test_off_the_join_dissolves_over_the_overlap(self):
        """Fails on the hard cut (one ~51-level jump)."""
        out, steps = self.run_clip()
        self.assertEqual(self.calls, 2)
        self.assertEqual(len(out), 30, "every frame written once, the held ones too")
        self.assertGreater(out[-1].mean() - out[0].mean(), 40, "the second chunk's level reached")
        self.assertLess(np.abs(steps).max(), 15, steps.round(1))
        self.assertGreaterEqual(int((steps > 5).sum()), 4, "spread over the 4 overlap frames")

    def test_a_clip_of_many_chunks_keeps_every_frame(self):
        out, steps = self.run_clip(frames=61)
        self.assertGreater(self.calls, 3)
        self.assertEqual(len(out), 61)
        # each join is 50-65 levels here (the fake's level grows through the overlap); cut, one frame takes it all
        self.assertLess(np.abs(steps).max(), 25, steps.round(1))

    def test_steady_context_on_is_unchanged(self):
        out, steps = self.run_clip(steady_context=True)
        self.assertEqual(len(out), 30)
        self.assertGreater(np.abs(steps).max(), 30, "no cross-fade with Steady Context: it carries the fill")


class SettingsTest(unittest.TestCase):
    def test_off_by_default_and_a_bool(self):
        from studio.stages.inpainting_v2 import settings as S
        self.assertIs(S.DEFAULTS["steady_context"], False)
        self.assertIn("steady_context", S.BOOLS)


if __name__ == "__main__":
    unittest.main()
