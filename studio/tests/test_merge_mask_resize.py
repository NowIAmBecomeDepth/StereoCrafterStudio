"""Merging never resamples a mask that is already full size (user, 2026-12-09, MJLovesPeter00134205: flickering dark
dots outlining V2's holes). _merge_resize_inpaint resized the hi-res splat's mask together with the inpaint: a V2
inpaint (1408x768) has another aspect than 1920x1038, so the full-size mask went to 1903 wide and back with bilinear,
and a comb of 1-px stripes lost its hole pixels' full weight (~0.86) -- the warp's black showed through. V1's
full-size inpaints skipped the resize, so V1 merges were clean. A mask that isn't full size is still resized.

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_merge_mask_resize -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data

import torch  # noqa: E402

H, W = 1038, 1920


def _comb_mask():
    m = torch.zeros(1, 1, H, W)
    m[..., :, 600:700] = 1.0
    m[..., :, 600:700:3] = 0.0          # 1-px stripes of real picture through the hole band
    return m


class _Case:
    module = None

    def resize(self, inp, mask):
        eng = self.module.MergingEngine
        return eng._merge_resize_inpaint(None, inp, mask, H, W)

    def test_a_full_size_mask_is_left_exactly_as_it_is(self):
        mask = _comb_mask()
        inp, out = self.resize(torch.rand(1, 3, 768, 1408), mask.clone())
        self.assertEqual(tuple(inp.shape[-2:]), (H, W))
        self.assertTrue(torch.equal(out, mask), "the full-size mask was resampled")
        self.assertEqual(float(out[0, 0, 500, 601]), 1.0)    # a hole pixel beside a stripe keeps its full weight

    def test_a_smaller_mask_is_still_brought_to_full_size(self):
        inp, out = self.resize(torch.rand(1, 3, 768, 1408), torch.ones(1, 1, 768, 1408))
        self.assertEqual(tuple(out.shape[-2:]), (H, W))


class RenderTest(_Case, unittest.TestCase):
    from studio.stages.merging import engine as module


class PreviewTest(_Case, unittest.TestCase):
    from studio.stages.merging import preview_engine as module

    def test_the_preview_callback_keeps_a_full_size_mask_too(self):
        src = (Path(__file__).resolve().parents[1] / "stages" / "merging" / "preview_engine.py").read_text(encoding="utf-8")
        cb = src[src.index("def _preview_processing_callback"):]
        cb = cb[: cb.index("# ... (Mask processing) ...")]
        self.assertIn("_mask_full = tuple(mask.shape[-2:]) == (hires_H, hires_W)", cb)
        self.assertEqual(cb.count("if not _mask_full:"), 2)


if __name__ == "__main__":
    unittest.main()
