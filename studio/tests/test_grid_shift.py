"""The convergence shift a splat bakes in, recorded beside it for M2S (core.common.grid_shift, 2026-11-10).

M2SVid's inpainting decays on a splat that convergence has moved: chunk by chunk, into faces blacked out
by frame 600 of a long clip. Splatting now writes every frame's shift beside its _splatted2, M2S takes the
splat back to the unshifted warp before it inpaints and moves its output forward again. These prove the
number written is the move the warp really makes, and that the file travels with its splat."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import numpy as np  # noqa: E402

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from core.common import grid_shift as G  # noqa: E402


class ShiftTests(unittest.TestCase):
    def test_the_number_is_splattings_own(self):
        """forward_warp: actual_max_disp_pixels = max_disp / 20 / 100 x width x tv_disp_comp, and the M2S warp
        moves by convergence x 2 x that (dependency_R m2s_backend: shift_px = convergence x scale_factor)."""
        self.assertAlmostEqual(G.shift_px(0.98, 31.0, 1408), 0.98 * 2 * (31.0 / 20 / 100) * 1408)
        self.assertAlmostEqual(G.shift_px(0.98, 31.0, 1408), 42.775, places=3)    # maypetegrieve00075459
        self.assertAlmostEqual(G.shift_px(0.5, 20.0, 1920, 1.2), 0.5 * 2 * 0.01 * 1920 * 1.2)
        self.assertEqual(G.shift_px(0.0, 31.0, 1408), 0.0)

    def test_the_m2s_warp_is_the_plain_one_moved_by_it(self):
        """The M2S warp at convergence c IS the warp at 0 moved right by shift_px -- so taking shift_px
        back out gives M2SVid the warp it was trained on."""
        try:
            import torch
            from dependency_R.m2s_backend.renderer import _translate_frame, build_m2s_warp_and_occlusion_from_depth
        except Exception as e:      # the _R tree is optional
            self.skipTest(f"no M2S backend: {e}")
        W, H, max_disp, conv = 96, 24, 31.0, 0.98
        rng = np.random.default_rng(4)
        left = torch.from_numpy(rng.random((1, 3, H, W), dtype=np.float32))
        depth = torch.from_numpy(np.tile(np.linspace(0.2, 0.9, W, dtype=np.float32), (1, 1, H, 1)))
        px = (max_disp / 20 / 100) * W           # what forward_warp hands the backend as max_disp_pixels
        at_c, _ = build_m2s_warp_and_occlusion_from_depth(left, depth, conv, px)
        at_0, _ = build_m2s_warp_and_occlusion_from_depth(left, depth, 0.0, px)
        moved = _translate_frame(at_0[0].permute(1, 2, 0).numpy(), G.shift_px(conv, max_disp, W), 0.0)
        self.assertTrue(np.allclose(moved, at_c[0].permute(1, 2, 0).numpy(), atol=1e-5))

    def test_written_and_read_beside_the_splat(self):
        with tempfile.TemporaryDirectory() as tmp:
            grid = os.path.join(tmp, "clip_1408_splatted2.mp4")
            self.assertIsNone(G.read(grid))                          # none yet: an older splat
            path = G.write(grid, [42.77512, 42.77512, 40.0])
            self.assertEqual(path, os.path.join(tmp, "clip_1408_splatted2.shift.json"))
            self.assertEqual(G.read(grid), [42.7751, 42.7751, 40.0])
            G.write(grid, [0.0])                                     # a re-splat replaces it whole
            self.assertEqual(G.read(grid), [0.0])
            Path(path).write_text("{not json", encoding="utf-8")
            self.assertIsNone(G.read(grid))                          # unreadable: run as an older splat
            self.assertFalse(os.path.exists(path + ".tmp"))

    def test_it_goes_where_its_splat_goes(self):
        from core.common.file_organizer import move_files_to_finished
        with tempfile.TemporaryDirectory() as tmp:
            grid = os.path.join(tmp, "clip_1408_splatted2.mp4")
            Path(grid).write_bytes(b"grid")
            G.write(grid, [1.0])
            other = os.path.join(tmp, "other_1408_splatted2.mp4")    # no shift beside it: nothing extra
            Path(other).write_bytes(b"grid")
            moved, failed, _ = move_files_to_finished([(grid, tmp), (other, tmp)])
            self.assertEqual((moved, failed), (2, 0))
            fin = os.path.join(tmp, "finished")
            self.assertTrue(os.path.isfile(os.path.join(fin, "clip_1408_splatted2.mp4")))
            self.assertEqual(G.read(os.path.join(fin, "clip_1408_splatted2.mp4")), [1.0])
            self.assertFalse(os.path.exists(G.path_for(grid)))
            self.assertEqual(sorted(os.listdir(fin)), ["clip_1408_splatted2.mp4", "clip_1408_splatted2.shift.json",
                                                       "other_1408_splatted2.mp4"])


if __name__ == "__main__":
    unittest.main()
