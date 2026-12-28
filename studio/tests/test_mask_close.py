"""Inpainting V2's Close Holes (user, 2026-11-22; core/common/mask_close.py): the thin lines of real
picture through a splat's hole band are filled and the hole grown before the model sees it, as M2SVid
does -- V2 kept them and drew a reddish seam along the band's far edge (MJLovesPeter00136129 ~f81).

    python -m unittest studio.tests.test_mask_close
"""
from __future__ import annotations

import inspect
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import torch  # noqa: E402

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from core.common import mask_close as M  # noqa: E402


def _band(w=1184, h=120, t=3):
    """A 60 px hole band with a 1 px wavy line of real picture through it every 9 px -- the splat's look."""
    m = np.zeros((t, h, w), np.float32)
    m[:, :, 600:660] = 1.0
    for x in range(604, 656, 9):
        for y in range(h):
            m[:, y, x + int(2 * np.sin(y / 9))] = 0.0          # the wavy real lines
    return torch.from_numpy(m)[None, None].expand(1, 3, t, h, w).contiguous()


class MaskCloseTest(unittest.TestCase):
    def test_the_real_lines_through_a_band_are_filled(self):
        m = _band()
        self.assertGreater(int((m[0, 0, :, 10:-10, 600:660] < 0.5).sum()), 1000)   # lines there before
        out = M.close_and_grow(m)
        self.assertEqual(int((out[0, 0, :, 10:-10, 600:660] < 0.5).sum()), 0)

    def test_the_hole_grows_past_its_edge_and_no_further(self):
        out = M.close_and_grow(_band())
        _, grow = M.kernels(1184)
        r = grow // 2
        row = out[0, 0, 0, 60]
        self.assertTrue(bool((row[600 - r:660 + r] == 1).all()))                    # grown r px each side
        self.assertTrue(bool((row[:600 - r] == 0).all()) and bool((row[660 + r:] == 0).all()))

    def test_it_is_opencvs_closing_then_dilation(self):
        rng = np.random.default_rng(3)
        m = (rng.random((2, 80, 300)) > 0.55).astype(np.float32)
        out = M.close_and_grow(torch.from_numpy(m)[None, None].expand(1, 3, 2, 80, 300).contiguous())[0, 0].numpy()
        k, g = M.kernels(300)
        ref = np.stack([cv2.dilate(cv2.morphologyEx(f, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8)),
                                   np.ones((g, g), np.uint8)) for f in m])
        np.testing.assert_array_equal(out[:, 10:-10, 10:-10], ref[:, 10:-10, 10:-10])

    def test_sizes_follow_the_width(self):
        self.assertEqual(M.kernels(1408), (11, 3))                                  # M2SVid's own
        self.assertEqual(M.kernels(1184), (9, 3))
        self.assertEqual(M.kernels(1920), (15, 5))

    def test_v2_closes_only_when_asked(self):
        from studio.stages.inpainting_v2 import settings as S
        self.assertTrue(S.DEFAULTS["close_holes"])   # on by default since 2026-11-23 (user)
        self.assertIn("close_holes", S.BOOLS)
        src = (Path(__file__).resolve().parents[1] / "stages" / "inpainting_v2" / "engine.py").read_text(encoding="utf-8")
        self.assertIn("close_holes=False", src)                                     # run_inpaint takes it
        self.assertIn('params["close_holes"] = bool(self.close_holes_var.get())', src)
        self.assertIn("chunk_mask = close_and_grow(chunk_mask)", src)

    def test_a_chunk_checkpoint_knows_close_holes(self):
        """2026-11-22: a run restarted with Close Holes on resumed its first chunk from the checkpoint the
        cancelled run (Close Holes off) left -- frames 0-80 of 136713 weren't the test. Only when on, so
        checkpoints made without it still match."""
        src = (Path(__file__).resolve().parents[1] / "stages" / "inpainting_v2" / "engine.py").read_text(encoding="utf-8")
        key = src[src.index("checkpoints = ChunkCheckpoints(save_dir, video_name, chunk_signature("):]
        key = key[: key.index("eyes = (")]
        self.assertIn('**({"close_holes": True} if close_holes else {})', key)


if __name__ == "__main__":
    unittest.main()
