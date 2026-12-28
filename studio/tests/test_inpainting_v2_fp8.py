"""Inpainting V2's FP8 Math (user, 2026-10-31; studio/stages/inpainting_v2/fp8_matmul.py):

  * switched on, a quanto int8 linear (what MMGP streams) multiplies in FP8: close to the normal
    result (FP8's own rounding, a few % on random data) and counted; a plain bf16 weight, a small
    batch and anything switched off go the normal way, unchanged;
  * the setting is off by default and a bool;
  * the chunk checkpoints' signature carries it only while it's on (earlier checkpoints still match).

The maths need an RTX 40 / 50 card (FP8 matmuls) and skip elsewhere.

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_inpainting_v2_fp8 -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data

import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402

from studio.stages.inpainting_v2 import fp8_matmul as M  # noqa: E402
from studio.stages.inpainting_v2 import resume as R  # noqa: E402
from studio.stages.inpainting_v2 import settings as S  # noqa: E402


def _fp8_card() -> bool:
    return torch.cuda.is_available() and torch.cuda.get_device_capability() >= (8, 9)


@unittest.skipUnless(_fp8_card(), "needs an RTX 40 / 50 series card")
class Fp8LinearTest(unittest.TestCase):
    def setUp(self):
        from optimum.quanto import freeze, qint8, quantize
        torch.manual_seed(0)
        lin = torch.nn.Linear(512, 768).cuda().to(torch.bfloat16)
        self.w = lin.weight.detach().clone()
        self.x = torch.randn(2, 64, 512, device="cuda", dtype=torch.bfloat16)
        with torch.no_grad():
            self.ref = F.linear(self.x, self.w, lin.bias).float()
            m = torch.nn.Sequential(lin)
            quantize(m, weights=qint8)
            freeze(m)
        self.q = m[0]

    def tearDown(self):
        M.uninstall()

    def err(self, y):
        return ((y.float() - self.ref).norm() / self.ref.norm()).item()

    def test_on_an_int8_linear_runs_fp8(self):
        M.set_enabled(True)
        n = M.calls
        with torch.no_grad():
            y = F.linear(self.x, self.q.qweight, self.q.bias)
        self.assertEqual(M.calls, n + 1)
        self.assertEqual(y.shape, (2, 64, 768))
        self.assertEqual(y.dtype, torch.bfloat16)
        self.assertLess(self.err(y), 0.06)

    def test_a_tiles_odd_row_count_still_runs_fp8(self):
        """V2's tile is 20,664 rows -- 8 over a multiple of 16. Unpadded, every multiply went bf16 and FP8 Math did
        nothing (2026-11-22: the step profile showed bf16 gemms only)."""
        M.set_enabled(True)
        x = torch.randn(1, 2072, 512, device="cuda", dtype=torch.bfloat16)       # 2072 = 16 x 129 + 8
        n = M.calls
        with torch.no_grad():
            y = F.linear(x, self.q.qweight, self.q.bias)
            ref = F.linear(x, self.w, self.q.bias).float()
        self.assertEqual(M.calls, n + 1)
        self.assertEqual(y.shape, (1, 2072, 768))
        self.assertLess(((y.float() - ref).norm() / ref.norm()).item(), 0.06)

    def test_int8_weights_go_straight_in(self):
        """2026-11-28: the int8 values into FP8 with quanto's row scales in the kernel -- no bf16 copy of the
        weight, no max scan of it -- and at least as close to bf16 as the tensor-scaled path."""
        M.set_enabled(True)
        x = torch.randn(1, 2072, 512, device="cuda", dtype=torch.bfloat16)
        with torch.no_grad():
            ref = F.linear(x, self.w, self.q.bias).float()
            fast = M.fp8_linear_q(x, self.q.qweight, self.q.bias)
            old = M.fp8_linear(x, self.q.qweight.dequantize().to(torch.bfloat16), self.q.bias)
        if fast is None and M._rowwise_ok is False:
            # torch 2.13 on an RTX 50 (sm_120): "Rowwise scaling is not currently supported on your device" --
            # that card takes MXFP8 instead (MxLinearTest)
            self.skipTest("the row-scaled kernel refuses on this card")
        self.assertIsNotNone(fast, "the row-scaled kernel refused on this card")
        self.assertTrue(M._rowwise_ok)
        e_fast = ((fast.float() - ref).norm() / ref.norm()).item()
        e_old = ((old.float() - ref).norm() / ref.norm()).item()
        self.assertLess(e_fast, 0.06)
        self.assertLessEqual(e_fast, e_old * 1.1)

    def test_off_the_normal_way(self):
        M.set_enabled(True)
        M.set_enabled(False)
        n = M.calls
        with torch.no_grad():
            y = F.linear(self.x, self.q.qweight, self.q.bias)
            want = self.q.qweight.dequantize()
        self.assertEqual(M.calls, n)
        self.assertLess(self.err(y), 0.02)                  # int8's own error only
        self.assertIsNotNone(want)

    def test_plain_weights_and_small_batches_untouched(self):
        M.set_enabled(True)
        n = M.calls
        with torch.no_grad():
            plain = F.linear(self.x, self.w)
            small = F.linear(self.x[:, :3], self.q.qweight)     # 6 rows: not a multiple of 16
        self.assertEqual(M.calls, n)
        self.assertTrue(torch.equal(plain, torch.matmul(self.x, self.w.t())) or self.err(plain) < 1e-2)
        self.assertEqual(small.shape, (2, 3, 768))

    def test_uninstall_restores_linear(self):
        orig = F.linear
        M.set_enabled(True)
        self.assertIsNot(torch.nn.functional.linear, orig)
        M.uninstall()
        self.assertIs(torch.nn.functional.linear, orig)
        self.assertFalse(M.enabled())


@unittest.skipUnless(_fp8_card(), "needs an RTX 40 / 50 series card")
class Fp8TensorScaledIntTest(unittest.TestCase):
    """2026-12-07: where the row-scaled kernel is refused (sm_120 for certain; likely RTX 40 too) and MXFP8 isn't
    there, FP8 Math no longer rebuilds each weight in bf16: the int8 values straight in, quanto's row scale after."""

    setUp = Fp8LinearTest.setUp
    tearDown = Fp8LinearTest.tearDown
    err = Fp8LinearTest.err

    def test_int8_straight_in_as_close_as_the_bf16_rebuild(self):
        x = torch.randn(1, 2072, 512, device="cuda", dtype=torch.bfloat16)      # a tile's odd row count
        with torch.no_grad():
            ref = F.linear(x, self.w, self.q.bias).float()
            t = M.fp8_linear_t(x, self.q.qweight, self.q.bias)
            old = M.fp8_linear(x, self.q.qweight.dequantize().to(torch.bfloat16), self.q.bias)
        self.assertIsNotNone(t)
        self.assertEqual(t.shape, (1, 2072, 768))
        e_t = ((t.float() - ref).norm() / ref.norm()).item()
        e_old = ((old.float() - ref).norm() / ref.norm()).item()
        self.assertLess(e_t, 0.06)
        self.assertLessEqual(e_t, e_old * 1.5)

    def test_the_path_a_card_without_rowwise_or_mxfp8_takes(self):
        M.set_enabled(True)
        M._mx_ok, M._rowwise_ok = False, False          # an RTX 40 that refuses the row-scaled kernel
        seen = []
        orig = M.fp8_linear
        M.fp8_linear = lambda *a, **k: seen.append(1) or orig(*a, **k)
        try:
            n = M.calls
            with torch.no_grad():
                y = F.linear(self.x, self.q.qweight, self.q.bias)
        finally:
            M.fp8_linear = orig
        self.assertEqual(M.calls, n + 1)
        self.assertEqual(seen, [], "the weight was rebuilt in bf16 (the old fallback)")
        self.assertLess(self.err(y), 0.06)


@unittest.skipUnless(M.mx_supported(), "needs a Blackwell card (RTX 50)")
class MxLinearTest(unittest.TestCase):
    """2026-12-07: on Blackwell FP8 Math multiplies in MXFP8 -- 1.25x a V2 step on the 5060 Ti, where the row-scaled
    kernel never ran (torch refuses it on sm_120) and every multiply rebuilt its weight in bf16."""

    setUp = Fp8LinearTest.setUp
    tearDown = Fp8LinearTest.tearDown
    err = Fp8LinearTest.err

    def test_blackwell_multiplies_in_mxfp8(self):
        M.set_enabled(True)
        n = M.calls
        x = torch.randn(1, 2072, 512, device="cuda", dtype=torch.bfloat16)      # a tile's odd row count
        with torch.no_grad():
            y = F.linear(x, self.q.qweight, self.q.bias)
            ref = F.linear(x, self.w, self.q.bias).float()
        self.assertEqual(M.calls, n + 1)
        self.assertTrue(M._mx_ok, "MXFP8 didn't run on this Blackwell card")
        self.assertEqual(y.shape, (1, 2072, 768))
        self.assertEqual(y.dtype, torch.bfloat16)
        self.assertLess(((y.float() - ref).norm() / ref.norm()).item(), 0.06)

    def test_as_close_as_the_fp8_it_replaces(self):
        M.set_enabled(True)
        with torch.no_grad():
            mx = M.mx_linear_q(self.x, self.q.qweight, self.q.bias)
            old = M.fp8_linear(self.x, self.q.qweight.dequantize().to(torch.bfloat16), self.q.bias)
        self.assertIsNotNone(mx)
        self.assertLess(self.err(mx), self.err(old) * 1.5)
        self.assertLess(self.err(mx), 0.06)

    def test_a_refusing_kernel_falls_back_to_fp8(self):
        M.set_enabled(True)
        orig = F.scaled_mm

        def refuse(*a, **k):
            raise RuntimeError("not on this card")
        F.scaled_mm = refuse
        try:
            n = M.calls
            with torch.no_grad():
                y = F.linear(self.x, self.q.qweight, self.q.bias)
        finally:
            F.scaled_mm = orig
        self.assertIs(M._mx_ok, False)
        self.assertEqual(M.calls, n + 1)                    # still FP8 Math, by the FP8 path
        self.assertLess(self.err(y), 0.06)

    def test_small_batches_untouched(self):
        M.set_enabled(True)
        n = M.calls
        with torch.no_grad():
            small = F.linear(self.x[:, :3], self.q.qweight)
        self.assertEqual(M.calls, n)
        self.assertEqual(small.shape, (2, 3, 768))


class SettingTest(unittest.TestCase):
    def test_on_by_default_and_a_bool(self):
        """On by default since 2026-11-22 (the official settings); a card without FP8 refuses it below."""
        self.assertIs(S.DEFAULTS["use_fp8_matmul"], True)
        self.assertIs(S.normalise({"use_fp8_matmul": "false"})["use_fp8_matmul"], False)
        self.assertIs(S.normalise({})["use_fp8_matmul"], True)

    def test_refused_without_an_fp8_card(self):
        saved = M.supported
        M.supported = lambda: False
        try:
            self.assertFalse(M.set_enabled(True))
            self.assertFalse(M.enabled())
        finally:
            M.supported = saved


class SignatureTest(unittest.TestCase):
    def sig(self):
        return R.signature(__file__, frames_chunk=81, frames_overlap=10, tile_num=2, tile_overlap=64,
                           inference_steps=5, seed=0, prompt="", is_dual_input=True, total_frames=81, model={})

    def tearDown(self):
        M._enabled = False

    def test_marked_only_while_on(self):
        M._enabled = False
        off = self.sig()
        self.assertNotIn("fp8_matmul", off)
        M._enabled = True
        on = self.sig()
        self.assertTrue(on.get("fp8_matmul"))
        self.assertNotEqual(on, off)


if __name__ == "__main__":
    unittest.main()
