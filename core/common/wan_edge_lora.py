"""Inpainting V2's Clean Edges LoRA (user, 2026-12-08): a LoRA trained on this PC (F:/StereoCrafter Work/v2_train,
2000 steps on 4,000 known-truth holes beside people and things) so V2 fills a hole beside a subject with what is
BEHIND it -- no line traced along the hole beside hair, no glow of the face bleeding in, no invented ear or cheek --
and at the colour of the background beside it (V2's fills ran ~5 levels too bright).

It was trained on V2 WITH the Fewer-Steps LoRA folded in at 1.0 and V2's 5 LCM steps, so it goes in only with the
Fewer-Steps LoRA (user: "make it on by default, replace the original lora": the Fewer-Steps switch now folds both).
Like the Fewer-Steps LoRA, its deltas are added into the bf16 weights once, at load, before MMGP quantizes them:
the run costs nothing extra.

The file (weights/v2-clean-edges): per diffusers module of the 40 main blocks' self-attention (q, k, v, out) and
feed-forward, <module>.lora_A [r, in] and <module>.lora_B [out, r]; W += strength * lora_B @ lora_A.
Tests: studio/tests/test_wan_edge_lora.py.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Tuple

logger = logging.getLogger(__name__)

#: the LoRA, under the models folder
LORA_DIR = "v2-clean-edges"
LORA_FILE = "v2_clean_edges_r16.safetensors"


def lora_path() -> Path:
    """The LoRA in the first models folder that has it, else where it belongs in the chosen one."""
    from core import weights_paths
    for base in weights_paths.roots():
        p = base / LORA_DIR / LORA_FILE
        if p.is_file():
            return p
    return weights_paths.root() / LORA_DIR / LORA_FILE


def available() -> bool:
    return lora_path().is_file()


def fuse(transformer, path=None, strength: float = 1.0) -> Tuple[int, int]:
    """Add the LoRA's deltas into `transformer`'s weights in place (bf16, CPU or GPU, before any quantizing; a
    torchao FP8 weight is taken back to bf16, added to and quantized again, as wan_lora does). Returns (modules
    changed, modules with no counterpart). Raises if the file is missing."""
    import torch
    from safetensors import safe_open
    from core.common.wan_lora import _is_fp8, _requantize_fp8
    path = Path(path or lora_path())
    if not path.is_file():
        raise FileNotFoundError(f"Clean Edges LoRA not found: {path}")
    params = dict(transformer.named_parameters())
    modules = dict(transformer.named_modules())
    s = float(strength)
    changed, missing, requantized = 0, [], 0
    with safe_open(str(path), "pt", device="cpu") as f, torch.no_grad():
        names = sorted({k[: -len(".lora_A")] for k in f.keys() if k.endswith(".lora_A")})
        for name in names:
            w = params.get(name + ".weight")
            if w is None:
                missing.append(name)
                continue
            a = f.get_tensor(name + ".lora_A").to(w.device, torch.float32)
            b = f.get_tensor(name + ".lora_B").to(w.device, torch.float32)
            delta = (b @ a).mul_(s)
            if _is_fp8(w):
                hp = w.dequantize().to(torch.float32).add_(delta).to(torch.bfloat16)
                _requantize_fp8(modules[name], hp)
                del hp
                requantized += 1
            else:
                w.add_(delta.to(w.dtype))
            del a, b, delta
            changed += 1
    if missing:
        logger.warning("Clean Edges LoRA: %d module(s) with no counterpart, left out: %s", len(missing),
                       ", ".join(missing[:6]))
    logger.info("Clean Edges LoRA folded into the transformer: %d modules at strength %.2f%s.", changed, s,
                f" ({requantized} FP8 layers re-quantized)" if requantized else "")
    return changed, len(missing)
