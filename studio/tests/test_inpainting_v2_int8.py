"""Inpainting V2's Int8 Math (user, 2026-11-23): FP8 Math's sibling for RTX 20/30 cards, on their int8 cores.

The card decides which switch the page shows (math_kind, from nvidia-smi's compute capability); the multiply
uses MMGP's quanto int8 weight as stored and rounds the activations to int8 one row at a time.

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_inpainting_v2_int8 -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data

import torch  # noqa: E402

from studio.stages.inpainting_v2 import int8_matmul as M  # noqa: E402


def _quanto_linear(n, k, seed=0):
    from optimum.quanto import QLinear, freeze, qint8
    g = torch.Generator().manual_seed(seed)
    lin = torch.nn.Linear(k, n, dtype=torch.bfloat16)
    with torch.no_grad():
        lin.weight.copy_(torch.randn(n, k, generator=g) * 0.05)
        lin.bias.copy_(torch.randn(n, generator=g) * 0.1)
    q = QLinear.from_module(lin, weights=qint8)
    freeze(q)
    return q


def _int_mm_on_cpu() -> bool:
    try:
        torch._int_mm(torch.ones(32, 8, dtype=torch.int8), torch.ones(8, 8, dtype=torch.int8))
        return True
    except Exception:
        return False


class MathKindTest(unittest.TestCase):
    def test_the_card_picks_the_switch(self):
        for caps, kind in [(("7.5",), "int8"), (("8.0",), "int8"), (("8.6",), "int8"), (("8.7",), "int8"),
                           (("8.9",), "fp8"), (("9.0",), "fp8"), (("12.0",), "fp8"),
                           (("6.1",), ""), ((), ""), (("junk",), ""), (("8.6", "12.0"), "int8")]:
            self.assertEqual(M.math_kind(caps), kind, caps)


class Int8LinearTest(unittest.TestCase):
    def setUp(self):
        if not _int_mm_on_cpu():
            self.skipTest("torch._int_mm has no CPU kernel in this torch")

    def test_close_to_mmgps_bf16_multiply(self):
        q = _quanto_linear(64, 96)
        g = torch.Generator().manual_seed(3)
        x = torch.randn(2, 37, 96, generator=g).to(torch.bfloat16)    # 74 rows: padded to a multiple of 8
        parts = M._int8_parts(q.weight)
        self.assertIsNotNone(parts)
        y = M.int8_linear(x, parts[0], parts[1], q.bias)
        ref = torch.nn.functional.linear(x.float(), q.weight.dequantize().float(), q.bias.float())
        self.assertEqual(y.shape, (2, 37, 64))
        self.assertEqual(y.dtype, torch.bfloat16)
        rel = float((y.float() - ref).norm() / ref.norm())
        self.assertLess(rel, 0.02, rel)

    def test_a_row_with_large_values_doesnt_spoil_the_others(self):
        """One scale per row: a token 1000x larger leaves the rest as accurate as before."""
        q = _quanto_linear(32, 64, seed=1)
        parts = M._int8_parts(q.weight)
        g = torch.Generator().manual_seed(4)
        x = torch.randn(24, 64, generator=g).to(torch.bfloat16)
        x_big = x.clone()
        x_big[0] *= 1000
        ref = torch.nn.functional.linear(x.float(), q.weight.dequantize().float())
        a = M.int8_linear(x, *parts)[1:].float()
        b = M.int8_linear(x_big, *parts)[1:].float()
        self.assertTrue(torch.allclose(a, b), "the other rows changed")
        self.assertLess(float((b - ref[1:]).norm() / ref[1:].norm()), 0.02)

    def test_outlier_channels_dont_spoil_the_rest(self):
        """A transformer's few large channels: done in bf16, the int8 part stays fine (2026-11-23: 5.2 % off -> 0.49 %
        at V2's shapes on the GPU)."""
        q = _quanto_linear(64, 400, seed=2)
        parts = M._int8_parts(q.weight)
        g = torch.Generator().manual_seed(5)
        x = torch.randn(64, 400, generator=g)
        x[:, torch.randperm(400, generator=g)[:4]] *= 20       # 1 % of the channels, 20x
        x = x.to(torch.bfloat16)
        ref = torch.nn.functional.linear(x.float(), q.weight.dequantize().float())
        rel = lambda y: float((y.float() - ref).norm() / ref.norm())
        saved = M.OUTLIER_SHARE
        try:
            M.OUTLIER_SHARE = 0.0
            without = rel(M.int8_linear(x, *parts))
        finally:
            M.OUTLIER_SHARE = saved
        with_split = rel(M.int8_linear(x, *parts))
        self.assertLess(with_split, 0.02, with_split)
        self.assertLess(with_split, without / 3, (with_split, without))

    def test_slices_give_the_same_result(self):
        q = _quanto_linear(16, 32)
        parts = M._int8_parts(q.weight)
        x = torch.randn(100, 32).to(torch.bfloat16)
        whole = M.int8_linear(x, *parts)
        saved, M.ROWS = M.ROWS, 24
        try:
            sliced = M.int8_linear(x, *parts)
        finally:
            M.ROWS = saved
        self.assertTrue(torch.equal(whole, sliced))

    def test_shapes_the_kernel_wont_take_go_the_normal_way(self):
        q = _quanto_linear(12, 32)                       # 12 outputs: not a multiple of 8
        self.assertIsNone(M.int8_linear(torch.randn(20, 32).to(torch.bfloat16), *M._int8_parts(q.weight)))


class WeightTest(unittest.TestCase):
    def test_only_a_quanto_int8_weight_with_row_scales(self):
        q = _quanto_linear(16, 32)
        data, scale = M._int8_parts(q.weight)
        self.assertEqual(data.dtype, torch.int8)
        self.assertEqual(tuple(scale.shape), (16,))
        self.assertIsNone(M._int8_parts(torch.randn(16, 32)))


class SettingsTest(unittest.TestCase):
    def test_off_by_default_and_a_bool(self):
        from studio.stages.inpainting_v2 import settings as S
        self.assertIs(S.DEFAULTS["use_int8_matmul"], False)
        self.assertIn("use_int8_matmul", S.BOOLS)
        self.assertIs(S.normalise({"use_int8_matmul": "true"})["use_int8_matmul"], True)


class ResumeTest(unittest.TestCase):
    """A chunk made with Int8 Math isn't resumed into a run without it, nor the other way."""

    def sig(self):
        from studio.stages.inpainting_v2 import resume
        return resume.signature(__file__, frames_chunk=81, frames_overlap=10, tile_num=2, tile_overlap=128,
                                inference_steps=4, seed=0, prompt="", is_dual_input=False, total_frames=100,
                                model={})

    def test_marked_only_when_on(self):
        saved = M._enabled
        try:
            M._enabled = False
            self.assertNotIn("int8_matmul", self.sig())
            M._enabled = True
            self.assertIs(self.sig().get("int8_matmul"), True)
        finally:
            M._enabled = saved


if __name__ == "__main__":
    unittest.main()
