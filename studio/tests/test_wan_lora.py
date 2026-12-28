"""Inpainting V2's Fewer-Steps LoRA (user, 2026-11-22; core/common/wan_lora.py): lightx2v's step-distillation
LoRA, in the original Wan naming, folded into a diffusers WanVACE transformer at load. The names map onto
StereoCrafter2's layers; a fold adds exactly strength x (up @ down) plus the full and bias deltas; strength 0
and VACE's own blocks stay untouched; the setting is on by default (with LCM and 4 steps, 2026-11-22), its
strength clamped, and a copy without the file runs without it at 15 Euler steps.

The fold test reads the real LoRA file when it's in the models folder, else it skips.

    python -m unittest studio.tests.test_wan_lora
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import torch  # noqa: E402

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from core.common import wan_lora as L  # noqa: E402

REAL = Path(__file__).resolve().parents[2] / "weights" / L.LORA_DIR / L.LORA_FILE


class MapTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(L.map_module("blocks.7.self_attn.q"), "blocks.7.attn1.to_q")
        self.assertEqual(L.map_module("blocks.7.cross_attn.o"), "blocks.7.attn2.to_out.0")
        self.assertEqual(L.map_module("blocks.7.cross_attn.norm_k"), "blocks.7.attn2.norm_k")
        self.assertEqual(L.map_module("blocks.39.ffn.0"), "blocks.39.ffn.net.0.proj")
        self.assertEqual(L.map_module("blocks.39.ffn.2"), "blocks.39.ffn.net.2")
        self.assertEqual(L.map_module("blocks.3.norm3"), "blocks.3.norm2")            # the cross-attention norm
        self.assertEqual(L.map_module("head.head"), "proj_out")
        self.assertEqual(L.map_module("time_embedding.2"), "condition_embedder.time_embedder.linear_2")
        self.assertEqual(L.map_module("vace_blocks.0.proj_in"), "")


class _Tiny(torch.nn.Module):
    """StereoCrafter2's block 0 query and FFN-in layers, its proj_out and a VACE block layer, at their real
    shapes, filled with known values."""
    def __init__(self):
        super().__init__()
        def lin(o, i):
            m = torch.nn.Linear(i, o)
            torch.nn.init.constant_(m.weight, 0.01)
            torch.nn.init.constant_(m.bias, 0.0)
            return m
        self.blocks = torch.nn.ModuleList([torch.nn.Module()])
        self.blocks[0].attn1 = torch.nn.Module()
        self.blocks[0].attn1.to_q = lin(5120, 5120)
        self.blocks[0].ffn = torch.nn.Module()
        self.blocks[0].ffn.net = torch.nn.ModuleList([torch.nn.Module(), torch.nn.Identity(), torch.nn.Identity()])
        self.blocks[0].ffn.net[0].proj = lin(13824, 5120)
        self.vace_blocks = torch.nn.ModuleList([torch.nn.Module()])
        self.vace_blocks[0].proj_out = lin(5120, 5120)


@unittest.skipUnless(REAL.is_file(), "the Fewer-Steps LoRA isn't in the models folder")
class FuseTest(unittest.TestCase):
    def test_the_fold_is_exactly_strength_times_the_delta(self):
        from safetensors import safe_open
        m = _Tiny()
        before_vace = m.vace_blocks[0].proj_out.weight.clone()
        changed, _missing = L.fuse(m, REAL, strength=0.5)
        self.assertEqual(changed, 2)                                      # the two layers this model has
        with safe_open(str(REAL), "pt", device="cpu") as f:
            up = f.get_tensor("diffusion_model.blocks.0.self_attn.q.lora_up.weight").float()
            down = f.get_tensor("diffusion_model.blocks.0.self_attn.q.lora_down.weight").float()
            db = f.get_tensor("diffusion_model.blocks.0.self_attn.q.diff_b").float()
        want = 0.01 + 0.5 * (up @ down)
        self.assertLess(float((m.blocks[0].attn1.to_q.weight - want).abs().max()), 1e-5)
        self.assertLess(float((m.blocks[0].attn1.to_q.bias - 0.5 * db).abs().max()), 1e-6)
        self.assertTrue(torch.equal(m.vace_blocks[0].proj_out.weight, before_vace))   # VACE's own: untouched

    def test_strength_zero_changes_nothing(self):
        m = _Tiny()
        w = m.blocks[0].ffn.net[0].proj.weight.clone()
        L.fuse(m, REAL, strength=0.0)
        self.assertTrue(torch.equal(m.blocks[0].ffn.net[0].proj.weight, w))

    def test_every_lora_module_has_a_stereocrafter2_layer(self):
        from safetensors import safe_open
        sc2 = REAL.parents[1] / "StereoCrafter2" / "diffusion_pytorch_model.safetensors"
        if not sc2.is_file():
            self.skipTest("StereoCrafter2 isn't in the models folder")
        with safe_open(str(sc2), "pt", device="cpu") as f:
            shapes = {k: f.get_slice(k).get_shape() for k in f.keys()}
        with safe_open(str(REAL), "pt", device="cpu") as f:
            for wan, parts in L._group(f.keys()).items():
                t = L.map_module(wan)
                self.assertIn(t + ".weight", shapes, wan)
                if "up" in parts:
                    up, down = f.get_slice(parts["up"]).get_shape(), f.get_slice(parts["down"]).get_shape()
                    self.assertEqual([up[0], down[1]], shapes[t + ".weight"], wan)


class SettingTest(unittest.TestCase):
    def test_official_defaults_strength_clamped(self):
        from studio.stages.inpainting_v2 import settings as S
        self.assertIs(S.DEFAULTS["use_distill_lora"], True)
        self.assertIs(S.DEFAULTS["use_lcm_sampler"], True)
        self.assertIs(S.DEFAULTS["use_fp8_matmul"], True)
        self.assertEqual(str(S.DEFAULTS["inference_steps"]), "3")   # 3 since 2026-11-28 (user)
        self.assertEqual(L.LORA_FILE, "lightx2v_T2V_14B_cfg_step_distill_v2_lora_rank128_bf16.safetensors")
        self.assertEqual(S.normalise({})["distill_lora_strength"], 1.0)
        self.assertEqual(S.normalise({"distill_lora_strength": "5"})["distill_lora_strength"], 2.0)
        self.assertEqual(S.normalise({"distill_lora_strength": "x"})["distill_lora_strength"], 1.0)

    def test_the_engine_folds_it_before_mmgp_and_keys_the_reload(self):
        src = (Path(__file__).resolve().parents[1] / "stages" / "inpainting_v2" / "engine.py").read_text(encoding="utf-8")
        fold, mmgp = src.index("fuse(transformer, strength=distill_strength)"), src.index("offloadobj = mmgp_offload.profile(")
        self.assertLess(fold, mmgp)                                       # folded before int8
        key = src[src.index("engine_key = (pre_trained"):]
        key = key[: key.index(")") + 1]
        self.assertIn("distill", key)                                     # a change of strength reloads

    def test_no_lora_file_no_fold_and_15_euler_steps(self):
        """The LoRA is on by default; a copy without its file mustn't run 4 steps of an undistilled model."""
        src = (Path(__file__).resolve().parents[1] / "stages" / "inpainting_v2" / "engine.py").read_text(encoding="utf-8")
        self.assertIn("if self.use_distill_lora_var.get() and _lora_available()", src)
        g = src[src.index("if not _lora_available():"):][:600]
        self.assertIn('params["inference_steps"] = max(params["inference_steps"], 15)', g)
        self.assertIn('params["sampler"] = "euler"', g)

    def test_fp8_resident_folds_it_too(self):
        """2026-11-28: FP8 resident loads a pre-quantized model; the LoRA went nowhere, yet the run went at its
        3-4 LCM steps. Now its FP8 layers take the fold after the model is on the GPU."""
        src = (Path(__file__).resolve().parents[1] / "stages" / "inpainting_v2" / "engine.py").read_text(encoding="utf-8")
        fp8 = src[src.index("transformer = _load_fp8_transformer(fp8_dir).to(device)"):][:400]
        self.assertIn("if distill_strength:", fp8)
        self.assertIn("fuse(transformer, strength=distill_strength)", fp8)


class Fp8FoldTest(unittest.TestCase):
    """FP8 resident's copy is torchao's Float8WeightOnlyConfig on every Linear (enoky/StereoCrafter's
    export_fp8_transformer.py); a fold into it lands as the bf16 fold, quantized the same way (2026-11-28).
    A made-up LoRA file at tiny shapes, on the CPU."""

    def setUp(self):
        import tempfile
        from safetensors.torch import save_file
        torch.manual_seed(0)
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "lora.safetensors"
        save_file({
            "diffusion_model.blocks.0.self_attn.q.lora_up.weight": torch.randn(64, 8, dtype=torch.bfloat16) * 0.05,
            "diffusion_model.blocks.0.self_attn.q.lora_down.weight": torch.randn(8, 64, dtype=torch.bfloat16) * 0.05,
            "diffusion_model.blocks.0.self_attn.q.diff_b": torch.randn(64, dtype=torch.bfloat16) * 0.01,
            "diffusion_model.blocks.0.self_attn.norm_q.diff": torch.randn(64, dtype=torch.bfloat16) * 0.01,
        }, str(self.path))

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def model():
        m = torch.nn.Module()
        m.blocks = torch.nn.ModuleList([torch.nn.Module()])
        m.blocks[0].attn1 = torch.nn.Module()
        m.blocks[0].attn1.to_q = torch.nn.Linear(64, 64)
        m.blocks[0].attn1.norm_q = torch.nn.RMSNorm(64)
        return m.to(torch.bfloat16)

    def test_fold_into_fp8_matches_the_bf16_fold(self):
        from torchao.quantization import Float8WeightOnlyConfig, quantize_
        plain = self.model()
        fp8 = self.model()
        fp8.load_state_dict(plain.state_dict())
        quantize_(fp8, Float8WeightOnlyConfig())
        self.assertTrue(L._is_fp8(fp8.blocks[0].attn1.to_q.weight))
        self.assertFalse(L._is_fp8(plain.blocks[0].attn1.to_q.weight))
        old = fp8.blocks[0].attn1.to_q.weight.dequantize().float().clone()
        self.assertEqual(L.fuse(plain, self.path, strength=1.0), (2, 0))
        self.assertEqual(L.fuse(fp8, self.path, strength=1.0), (2, 0))
        w = fp8.blocks[0].attn1.to_q.weight
        self.assertTrue(L._is_fp8(w))                                   # still FP8, as the copy was made
        want = plain.blocks[0].attn1.to_q.weight.float()
        got = w.dequantize().float()
        moved = (want - old).norm().item()
        self.assertGreater(moved, 0.0)
        self.assertLess((got - want).norm().item() / want.norm().item(), 0.06)   # FP8's own rounding only
        self.assertTrue(torch.equal(fp8.blocks[0].attn1.to_q.bias, plain.blocks[0].attn1.to_q.bias))
        self.assertTrue(torch.equal(fp8.blocks[0].attn1.norm_q.weight, plain.blocks[0].attn1.norm_q.weight))
        y = fp8.blocks[0].attn1.to_q(torch.randn(3, 64, dtype=torch.bfloat16))   # it still runs
        self.assertEqual(tuple(y.shape), (3, 64))


class CatalogTest(unittest.TestCase):
    """The Models page downloads it (user, 2026-11-22) to exactly where V2 loads it from, in any models folder."""
    def test_the_models_page_downloads_what_v2_loads(self):
        from studio import model_catalog as C
        part = C.PARTS["distill_lora"]
        self.assertEqual(part.folder, L.LORA_DIR)
        self.assertEqual(part.files[0][0], L.LORA_FILE)               # a plain file: no Lightx2v/ subfolder
        self.assertTrue(part.url.endswith("/" + L.LORA_FILE) and "/resolve/main/" not in part.url)   # pinned
        self.assertIn("distill_lora", C.MODELS_BY_KEY)

    def test_found_in_the_fallback_folder_too(self):
        import tempfile
        from core import weights_paths
        saved = (weights_paths.root(), weights_paths.roots)
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            (Path(b) / L.LORA_DIR).mkdir()
            (Path(b) / L.LORA_DIR / L.LORA_FILE).write_bytes(b"x")
            weights_paths.roots = lambda: [Path(a), Path(b)]
            try:
                self.assertEqual(L.lora_path(), Path(b) / L.LORA_DIR / L.LORA_FILE)
                self.assertTrue(L.available())
            finally:
                weights_paths.roots = saved[1]


class LcmStepTest(unittest.TestCase):
    """The LCM sampler (2026-11-22): the clean sample the model predicts, x0 = x - sigma * v, re-noised to the next
    level from the run's seeded generator; the last step is Euler's (no noise left to add)."""
    def setUp(self):
        from studio.stages.inpainting_v2 import engine as E
        self.s = E.FlowMatchScheduler()
        self.s.set_timesteps(num_inference_steps=5, denoising_strength=1.0)

    def test_lcm_renoises_the_predicted_clean_sample(self):
        x, v = torch.randn(1, 4, 2, 8, 8), torch.randn(1, 4, 2, 8, 8)
        self.s.sampler = "lcm"
        t = self.s.timesteps[1]
        sig, nxt = float(self.s.sigmas[1]), float(self.s.sigmas[2])
        torch.manual_seed(7)
        got = self.s.step(v, t, x)
        torch.manual_seed(7)
        want = (1 - nxt) * (x - v * sig) + nxt * torch.randn(x.shape)
        self.assertLess(float((got - want).abs().max()), 1e-5)
        self.s.sampler = "euler"
        self.assertLess(float((self.s.step(v, t, x) - (x + v * (nxt - sig))).abs().max()), 1e-6)

    def test_the_last_step_is_eulers(self):
        x, v = torch.randn(1, 4, 2, 8, 8), torch.randn(1, 4, 2, 8, 8)
        t = self.s.timesteps[-1]
        self.s.sampler = "lcm"
        a = self.s.step(v, t, x)
        self.s.sampler = "euler"
        self.assertTrue(torch.allclose(a, self.s.step(v, t, x)))


if __name__ == "__main__":
    unittest.main()
