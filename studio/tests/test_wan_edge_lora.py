"""Inpainting V2's Clean Edges LoRA (user, 2026-12-08; core/common/wan_edge_lora.py): trained on this PC on top of
the Fewer-Steps LoRA, folded in after it at load -- on by default with it, never without it. A fold adds exactly
strength x (lora_B @ lora_A) to each named layer and leaves the rest; the engine folds it in both load paths (bf16
before MMGP, FP8 resident), keys the reload and the chunk checkpoints with it, and only with the Fewer-Steps LoRA on.

The real-file test reads weights/v2-clean-edges when it's there, else it skips.

    python -m unittest studio.tests.test_wan_edge_lora
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import torch  # noqa: E402

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from core.common import wan_edge_lora as EL  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
REAL = REPO / "weights" / EL.LORA_DIR / EL.LORA_FILE
ENGINE = REPO / "studio" / "stages" / "inpainting_v2" / "engine.py"


class _Tiny(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.blocks = torch.nn.ModuleList([torch.nn.Module()])
        self.blocks[0].attn1 = torch.nn.Module()
        self.blocks[0].attn1.to_q = torch.nn.Linear(6, 4, bias=False)
        self.blocks[0].attn1.to_k = torch.nn.Linear(6, 4, bias=False)
        torch.nn.init.constant_(self.blocks[0].attn1.to_q.weight, 0.25)
        torch.nn.init.constant_(self.blocks[0].attn1.to_k.weight, 0.5)


def _file(tmp):
    from safetensors.torch import save_file
    g = torch.Generator().manual_seed(3)
    sd = {"blocks.0.attn1.to_q.lora_A": torch.randn(2, 6, generator=g),
          "blocks.0.attn1.to_q.lora_B": torch.randn(4, 2, generator=g),
          "blocks.9.attn1.to_q.lora_A": torch.randn(2, 6, generator=g),       # no such layer here
          "blocks.9.attn1.to_q.lora_B": torch.randn(4, 2, generator=g)}
    p = Path(tmp) / "edge.safetensors"
    save_file(sd, str(p))
    return p, sd


class CatalogTest(unittest.TestCase):
    """The Models page downloads it (user, 2026-12-27) to exactly where V2 loads it from, pinned to one upload."""
    def test_the_models_page_downloads_what_v2_loads(self):
        from studio import model_catalog as C
        part = C.PARTS["edge_lora"]
        self.assertEqual((part.folder, part.files[0][0]), (EL.LORA_DIR, EL.LORA_FILE))
        self.assertRegex(part.revision, r"^[0-9a-f]{40}$")
        self.assertIn("LICENSE", [n for n, _s in part.extras])
        self.assertIs(C.MODELS_BY_KEY["edge_lora"].parts[0], part)


class FoldTest(unittest.TestCase):
    def test_the_fold_is_exactly_strength_times_b_at_a(self):
        with tempfile.TemporaryDirectory() as tmp:
            p, sd = _file(tmp)
            m = _Tiny()
            k0 = m.blocks[0].attn1.to_k.weight.clone()
            changed, missing = EL.fuse(m, p, strength=0.5)
        self.assertEqual((changed, missing), (1, 1))
        want = 0.25 + 0.5 * (sd["blocks.0.attn1.to_q.lora_B"] @ sd["blocks.0.attn1.to_q.lora_A"])
        self.assertLess(float((m.blocks[0].attn1.to_q.weight - want).abs().max()), 1e-6)
        self.assertTrue(torch.equal(m.blocks[0].attn1.to_k.weight, k0))      # a layer it doesn't name: untouched

    def test_a_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            EL.fuse(_Tiny(), Path(tempfile.gettempdir()) / "no_such_edge_lora.safetensors")


@unittest.skipUnless(REAL.is_file(), "the Clean Edges LoRA isn't in the models folder")
class RealFileTest(unittest.TestCase):
    def test_every_layer_it_names_is_a_stereocrafter2_layer_of_its_shape(self):
        from safetensors import safe_open
        sc2 = REAL.parents[1] / "StereoCrafter2" / "diffusion_pytorch_model.safetensors"
        if not sc2.is_file():
            self.skipTest("StereoCrafter2 isn't in the models folder")
        with safe_open(str(sc2), "pt", device="cpu") as f:
            shapes = {k: f.get_slice(k).get_shape() for k in f.keys()}
        with safe_open(str(REAL), "pt", device="cpu") as f:
            names = sorted({k[: -len(".lora_A")] for k in f.keys() if k.endswith(".lora_A")})
            self.assertEqual(len(names), 240)                                 # 40 blocks x q, k, v, out, ffn in/out
            for n in names:
                a, b = f.get_slice(n + ".lora_A").get_shape(), f.get_slice(n + ".lora_B").get_shape()
                self.assertEqual([b[0], a[1]], shapes[n + ".weight"], n)


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.src = ENGINE.read_text(encoding="utf-8")

    def test_on_by_default(self):
        from studio.stages.inpainting_v2 import settings as S
        self.assertIs(S.DEFAULTS["use_edge_lora"], True)
        self.assertIs(S.normalise({})["use_edge_lora"], True)
        self.assertIs(S.normalise({"use_edge_lora": False})["use_edge_lora"], False)

    def test_folded_after_the_fewer_steps_lora_in_both_load_paths_before_mmgp(self):
        s = self.src
        mmgp = s.index("offloadobj = mmgp_offload.profile(")
        fp8 = s.index("Folding in the Clean Edges LoRA (FP8)")
        bf16 = s.index('"Folding in the Clean Edges LoRA..."')
        self.assertLess(s.index("Folding in the Fewer-Steps LoRA (FP8)"), fp8)
        self.assertLess(s.index('"Folding in the Fewer-Steps LoRA..."'), bf16)
        self.assertLess(bf16, mmgp)
        self.assertIn("edge_strength=0.0", s[s.index("def load_models("):][:2000])

    def test_only_with_the_fewer_steps_lora_and_keyed(self):
        s = self.src
        self.assertIn("edge = 1.0 if (distill and self.use_edge_lora_var.get() and _edge_available()) else 0.0", s)
        key = s[s.index("engine_key = (pre_trained"):]
        self.assertIn("edge", key[: key.index(")") + 1])                    # a change reloads the model
        self.assertIn("edge_strength=edge", s)
        self.assertIn('**({"edge": getattr(engine, "edge_lora", 0)} if getattr(engine, "edge_lora", 0) else {})', s)


if __name__ == "__main__":
    unittest.main()
