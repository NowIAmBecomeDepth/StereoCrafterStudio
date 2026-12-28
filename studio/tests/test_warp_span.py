"""The forward warp's occlusion weights past a ~255 px disparity span (bug
sweep 2026-10-09 #15): 1.414 ** span overflowed float32 and the foreground
came out NaN -- a 3840-wide render at Disparity 67 or more. A wider span is
now compressed; up to 240 px the result is exactly what it was.

Needs CUDA (the warp kernel); tiny tensors.

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_warp_span -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data

try:
    import torch  # noqa: E402
    CUDA = torch.cuda.is_available()
except Exception:  # pragma: no cover
    CUDA = False

W, H = 800, 8
BG, FG = 0.2, 0.9


@unittest.skipUnless(CUDA, "needs CUDA")
class WideSpanTests(unittest.TestCase):
    def warp(self, fg_disp):
        """A grey background at disparity 0, a bright stripe at 500..520 with
        `fg_disp`: it lands on the background at 500 - fg_disp."""
        from core.splatting.forward_warp import ForwardWarpStereo
        im = torch.full((1, 3, H, W), BG, device="cuda")
        im[..., 500:520] = FG
        disp = torch.zeros((1, 1, H, W), device="cuda")
        disp[..., 500:520] = float(fg_disp)
        res, _occ = ForwardWarpStereo(occlu_map=True).cuda()(im, disp)
        return res, 500 - fg_disp

    def test_a_300_px_span_is_finite_and_the_nearest_wins(self):
        res, at = self.warp(300)
        self.assertFalse(torch.isnan(res).any().item(), "NaN in the warp")
        landed = res[0, :, :H - 1, at + 2:at + 18]     # (the kernel leaves the last row empty, always)
        self.assertGreater(float(landed.min()), FG - 0.01, "the background showed through the foreground")

    def test_up_to_the_cap_nothing_changes(self):
        from core.splatting import forward_warp as FW
        capped, _ = self.warp(200)
        real = FW._WEIGHT_SPAN
        FW._WEIGHT_SPAN = 1e9                     # no compression: the weights as they always were
        try:
            uncapped, _ = self.warp(200)
        finally:
            FW._WEIGHT_SPAN = real
        self.assertTrue(torch.equal(capped, uncapped))



class FrameEdgeTests(unittest.TestCase):
    """The frame's edges (user, 2026-12-19: a grey line down the right eye's right edge): the warp dropped every
    pixel without all four splat neighbours in the frame, so the last row and column (and a pixel shifted just past
    the left edge) came out as holes that Inpainting V2 filled grey. Now every real pixel lands, and a real hole keeps
    its width. Runs on the CPU too (the PyTorch warp)."""

    def warp(self, disp_value, w=8, h=6):
        from core.splatting.forward_warp import ForwardWarpStereo
        im = torch.arange(float(w)).repeat(1, 3, h, 1)
        disp = torch.full((1, 1, h, w), float(disp_value))
        return ForwardWarpStereo(occlu_map=True)(im, disp)

    def test_no_shift_no_holes_bottom_row_and_last_column_too(self):
        res, occ = self.warp(0.0)
        self.assertEqual(tuple(res.shape), (1, 3, 6, 8))
        self.assertEqual(float(occ.max()), 0.0, occ[0, 0])
        self.assertTrue(torch.equal(res[0, 0, -1], torch.arange(8.)), "the bottom row lands")
        self.assertTrue(torch.equal(res[0, 0, :, -1], torch.full((6,), 7.)), "the last column lands")

    def test_real_holes_keep_their_width(self):
        _res, occ = self.warp(2.0)                              # left by 2: two columns with nothing behind them
        self.assertTrue(torch.equal(occ[0, 0, :, -2:], torch.ones(6, 2)))
        self.assertEqual(float(occ[0, 0, :, :-2].max()), 0.0)
        _res, occ = self.warp(-1.0)                             # right by 1: one at the left edge
        self.assertTrue(torch.equal(occ[0, 0, :, 0], torch.ones(6)))
        self.assertEqual(float(occ[0, 0, :, 1:].max()), 0.0)
        res, occ = self.warp(0.5)                               # half a pixel: half a hole, the picture moved
        self.assertAlmostEqual(float(occ[0, 0, 0, -1]), 0.5, places=5)
        self.assertEqual(float(occ[0, 0, :, :-1].max()), 0.0, "nothing lost at the left edge")
        self.assertAlmostEqual(float(res[0, 0, 0, 0]), 0.5, places=5)

    def test_the_nearer_still_wins(self):
        from core.splatting.forward_warp import ForwardWarpStereo
        im = torch.full((1, 3, 4, 16), 0.2)
        im[..., 10:12] = 0.9
        disp = torch.zeros((1, 1, 4, 16))
        disp[..., 10:12] = 4.0                                  # lands on the background at 6..7
        res, _occ = ForwardWarpStereo(occlu_map=True)(im, disp)
        # the nearer weighs 1.414 per px more (4 px: 4x the background), as before the border
        self.assertAlmostEqual(float(res[0, 0, 0, 6]), (4 * 0.9 + 0.2) / 5, places=2)
        self.assertEqual(float(res[0, 0, 0, 10:12].max()), 0.0, "the hole it left behind")


if __name__ == "__main__":
    unittest.main()
