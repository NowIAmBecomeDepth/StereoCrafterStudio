"""Inpainting V2's Grow Holes Outward (user, 2026-11-23): each hole a few px further on its background side only.

V2 draws a thin line along its mask's outer edge (bendeath, deliverus, school powers). Grown toward the background
(a right eye's hole: right), that edge lies on wall Merging takes from the splat, so the line stays out of the
merged picture; the subject's edge stays where it was (growing both ways handed V2 the hair edge).

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_v2_grow_outward -v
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

import numpy as np  # noqa: E402
import torch  # noqa: E402

from core.common import mask_close as MC  # noqa: E402


def _cols(mask):
    """[1, C, T, H, W] -> the hole's columns in frame 0, row 0."""
    return [int(x) for x in torch.nonzero(mask[0, 0, 0, 0] > 0.5).flatten()]


class GrowTowardTest(unittest.TestCase):
    def setUp(self):
        self.m = torch.zeros(1, 3, 2, 4, 20)
        self.m[..., 6:9] = 1.0

    def test_right_only(self):
        out = MC.grow_toward(self.m, 4, "right")
        self.assertEqual(_cols(out), list(range(6, 13)))       # left edge where it was, 4 more on the right

    def test_left_only(self):
        self.assertEqual(_cols(MC.grow_toward(self.m, 4, "left")), list(range(2, 9)))

    def test_shape_dtype_and_every_channel(self):
        out = MC.grow_toward(self.m.half(), 2)
        self.assertEqual(out.shape, self.m.shape)
        self.assertEqual(out.dtype, torch.float16)
        self.assertTrue(torch.equal(out[0, 0], out[0, 2]))
        self.assertEqual(set(out.unique().tolist()), {0.0, 1.0})

    def test_stops_at_the_frame_edge(self):
        m = torch.zeros(1, 1, 1, 1, 10)
        m[..., 8:] = 1.0
        self.assertEqual(_cols(MC.grow_toward(m, 4)), [8, 9])

    def test_zero_is_a_no_op(self):
        self.assertIs(MC.grow_toward(self.m, 0), self.m)

    def test_reach_follows_the_width(self):
        self.assertEqual(MC.outward_px(1184), 4)
        self.assertEqual(MC.outward_px(1920), 6)
        self.assertEqual(MC.outward_px(64), 1)


class EngineTest(unittest.TestCase):
    """Through the real run_inpaint loop, with the resume test's fakes."""

    def setUp(self):
        from studio.tests.test_inpainting_v2_layout import E, _MemoryWriter, _fake_denoise
        self.E, self.Writer = E, _MemoryWriter
        self.tmp = tempfile.mkdtemp(prefix="v2grow_")
        self.cols = []

        def recording(cond, mask, *a, **k):
            self.cols.append(_cols(mask))
            return _fake_denoise(cond, mask, *a, **k)

        self._saved = (E.spatial_tiled_process, E.StreamingVideoWriter)
        E.spatial_tiled_process = recording
        E.StreamingVideoWriter = _MemoryWriter

    def tearDown(self):
        self.E.spatial_tiled_process, self.E.StreamingVideoWriter = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_clip(self, **kw):
        from studio.tests.test_inpainting_v2_layout import EYE_H, EYE_W, _FakeEngine, _write
        t = 9
        mask = np.zeros((t, EYE_H, EYE_W, 3), np.uint8)
        warp = np.full((t, EYE_H, EYE_W, 3), 200, np.uint8)
        mask[:, :, 20:30] = 255
        path = os.path.join(self.tmp, f"c_{EYE_W}_splatted2.mp4")
        _write(path, np.concatenate([mask, warp], 2))
        self.Writer.written = {}
        self.E.run_inpaint(_FakeEngine(), path, os.path.join(self.tmp, "out"), prompt="", free_text_encoder=False,
                           frames_chunk=9, frames_overlap=4, tile_overlap=0, tile_num=1, inference_steps=1, seed=1, **kw)
        return EYE_W

    def test_off_the_hole_as_the_splat_has_it(self):
        self.run_clip()
        self.assertEqual(self.cols[0], list(range(20, 30)))

    def test_on_the_right_edge_moves_the_left_doesnt(self):
        """Fails without the patch (run_inpaint has no grow_outward)."""
        w = self.run_clip(grow_outward=True)
        self.assertEqual(self.cols[0], list(range(20, 30 + MC.outward_px(w))))


class SettingsTest(unittest.TestCase):
    def test_off_by_default_and_a_bool(self):
        from studio.stages.inpainting_v2 import settings as S
        self.assertIs(S.DEFAULTS["grow_outward"], False)
        self.assertIn("grow_outward", S.BOOLS)


if __name__ == "__main__":
    unittest.main()
