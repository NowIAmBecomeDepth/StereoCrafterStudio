"""Fill Sharpen (carlobs, 2026-12-03): the scaled inpaint sharpened before the blend, as his Resolve merge does.

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_fill_sharpen -v
"""
from __future__ import annotations

import inspect
import unittest

import torch

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from core.common.fill_sharpen import fill_sharpen
from studio.stages.merging import settings as S


class FillSharpenTests(unittest.TestCase):
    def setUp(self):
        g = torch.Generator().manual_seed(1)
        self.img = torch.rand(2, 3, 48, 64, generator=g) * 0.5 + 0.25

    def test_off_returns_the_frames_untouched(self):
        self.assertIs(fill_sharpen(self.img, 0.0), self.img)

    def test_flat_picture_stays_flat(self):
        flat = torch.full((1, 3, 32, 32), 0.4)
        self.assertLess(float((fill_sharpen(flat, 2.0, 1.5) - flat).abs().max()), 1e-5)

    def test_an_edge_gets_more_contrast(self):
        soft = torch.zeros(1, 1, 16, 40)
        soft[..., 20:] = 1.0
        soft = torch.nn.functional.avg_pool2d(torch.nn.functional.pad(soft, (3, 3, 0, 0), mode="replicate"), (1, 7), 1)
        soft = soft * 0.5 + 0.25
        out = fill_sharpen(soft, 1.0, 1.0)
        # the dark side of the edge darker, the bright side brighter, far from it the same
        self.assertLess(float(out[0, 0, 8, 18]), float(soft[0, 0, 8, 18]))
        self.assertGreater(float(out[0, 0, 8, 21]), float(soft[0, 0, 8, 21]))
        self.assertAlmostEqual(float(out[0, 0, 8, 2]), float(soft[0, 0, 8, 2]), places=3)

    def test_stronger_amount_sharpens_more(self):
        d1 = (fill_sharpen(self.img, 0.5) - self.img).abs().mean()
        d2 = (fill_sharpen(self.img, 1.5) - self.img).abs().mean()
        self.assertGreater(float(d2), float(d1))
        self.assertEqual(fill_sharpen(self.img, 1.0).shape, self.img.shape)

    def test_stays_in_range(self):
        out = fill_sharpen(torch.rand(1, 3, 20, 20), 3.0, 2.0)
        self.assertGreaterEqual(float(out.min()), 0.0)
        self.assertLessEqual(float(out.max()), 1.0)


class FillSharpenPlumbingTests(unittest.TestCase):
    def test_off_by_default_and_handed_to_the_engine(self):
        self.assertEqual(S.DEFAULTS["fill_sharpen"], 0.0)
        self.assertEqual(S.DEFAULTS["fill_sharpen_radius"], 1.0)
        vals = dict(S.DEFAULTS, fill_sharpen=1.25, fill_sharpen_radius=2.0)
        out = S.for_engine(vals)
        self.assertEqual((out["fill_sharpen"], out["fill_sharpen_radius"]), (1.25, 2.0))

    def test_engine_and_preview_sharpen_after_the_resize(self):
        from studio.stages.merging import engine as E
        from studio.stages.merging import preview_engine as P
        batch = inspect.getsource(E.MergingEngine.run_batch_process)
        self.assertEqual(batch.count("fill_sharpen(inpainted"), 1)          # the right-eye merge
        self.assertEqual(batch.count("fill_sharpen(dual_"), 2)               # both eyes of a dual inpaint
        self.assertLess(batch.index("_merge_resize_inpaint("), batch.index("fill_sharpen(inpainted"))
        self.assertLess(batch.index("fill_sharpen(inpainted"), batch.index("process_blend_mask(mask"))
        self.assertIn("fill_sharpen", inspect.getsource(E.MergingEngine.get_current_settings))
        # per clip (2026-12-03): the clip's sidecar value wins, as for the other Mask Processing dials
        self.assertNotIn('settings["fill_sharpen"]', batch.replace('clip_settings["fill_sharpen"]', ""))
        self.assertEqual(E.resolve_mask_params({"fill_sharpen": 0.0, "fill_sharpen_radius": 1.0},
                                               {"fill_sharpen": "1.5", "fill_sharpen_radius": 2})["fill_sharpen"], 1.5)
        cb = inspect.getsource(P.MergingPreviewEngine._preview_processing_callback) if hasattr(P, "MergingPreviewEngine") else ""
        src = inspect.getsource(P)
        self.assertGreaterEqual(src.count("fill_sharpen("), 4)
        if cb:
            self.assertLess(cb.index("fill_sharpen(inpainted"), cb.index("blended_frame = right_eye_original"))


if __name__ == "__main__":
    unittest.main()
