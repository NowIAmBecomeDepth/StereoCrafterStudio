"""A Wan 2.1 LoRA in the original repo's naming folded into a diffusers Wan / WanVACE transformer
(StereoCrafter Studio, 2026-11-22: Inpainting V2's Fewer-Steps LoRA).

lightx2v's step-distillation LoRA for Wan 2.1 T2V 14B (weights/lightx2v-distill; LORA_FILE below) lets the model
denoise in ~4 steps at guidance 1 -- V2 has no guidance pass already. diffusers can't load its keys, so the
deltas are added into the bf16 weights once, at load, BEFORE MMGP quantizes them to int8: then the run costs
nothing extra. Only the 40 main blocks and the embeddings carry it; VACE's own blocks stay as they are.

Its keys: <module>.lora_down.weight / lora_up.weight (rank r: W += s * up @ down), <module>.diff (a full
weight delta), <module>.diff_b (a bias delta); no alpha, so the scale is the strength alone.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Dict, Tuple

logger = logging.getLogger(__name__)

#: the LoRA, under the models folder
LORA_DIR = "lightx2v-distill"
#: Kijai's extraction of lightx2v's v2 step distill at rank 128 (user, 2026-11-22: "only include 128 rank"); the
#: repo (huggingface.co/Kijai/WanVideo_comfy, Lightx2v/) states no licence -- lightx2v's own model is Apache 2.0
LORA_FILE = "lightx2v_T2V_14B_cfg_step_distill_v2_lora_rank128_bf16.safetensors"

_ATTN = {"q": "to_q", "k": "to_k", "v": "to_v", "o": "to_out.0", "norm_q": "norm_q", "norm_k": "norm_k"}
_SIMPLE = {
    "text_embedding.0": "condition_embedder.text_embedder.linear_1",
    "text_embedding.2": "condition_embedder.text_embedder.linear_2",
    "time_embedding.0": "condition_embedder.time_embedder.linear_1",
    "time_embedding.2": "condition_embedder.time_embedder.linear_2",
    "time_projection.1": "condition_embedder.time_proj",
    "head.head": "proj_out",
    "patch_embedding": "patch_embedding",
}


def lora_dir() -> Path:
    from core import weights_paths
    return weights_paths.root() / LORA_DIR


def lora_path() -> Path:
    """The LoRA in the first models folder that has it (the chosen one, then <repo>/weights, as the Models
    page looks), else where the Models page downloads it."""
    from core import weights_paths
    for base in weights_paths.roots():
        p = base / LORA_DIR / LORA_FILE
        if p.is_file():
            return p
    return lora_dir() / LORA_FILE


def available() -> bool:
    return lora_path().is_file()


def map_module(wan_name: str) -> str:
    """The original Wan module name (no "diffusion_model." prefix) -> the diffusers one; "" when unknown."""
    if wan_name in _SIMPLE:
        return _SIMPLE[wan_name]
    m = re.fullmatch(r"blocks\.(\d+)\.(self_attn|cross_attn)\.(q|k|v|o|norm_q|norm_k)", wan_name)
    if m:
        return f"blocks.{m.group(1)}.{'attn1' if m.group(2) == 'self_attn' else 'attn2'}.{_ATTN[m.group(3)]}"
    m = re.fullmatch(r"blocks\.(\d+)\.ffn\.(0|2)", wan_name)
    if m:
        return f"blocks.{m.group(1)}.ffn.net.{'0.proj' if m.group(2) == '0' else '2'}"
    m = re.fullmatch(r"blocks\.(\d+)\.norm3", wan_name)          # the cross-attention norm: diffusers' norm2
    if m:
        return f"blocks.{m.group(1)}.norm2"
    return ""


def _group(keys) -> Dict[str, Dict[str, str]]:
    """{wan module: {"down"|"up"|"diff"|"diff_b": key}}."""
    out: Dict[str, Dict[str, str]] = {}
    for k in keys:
        name = k[len("diffusion_model."):] if k.startswith("diffusion_model.") else k
        for suffix, part in ((".lora_down.weight", "down"), (".lora_up.weight", "up"),
                             (".diff_b", "diff_b"), (".diff", "diff")):
            if name.endswith(suffix):
                out.setdefault(name[: -len(suffix)], {})[part] = k
                break
    return out


def _is_fp8(w) -> bool:
    """A torchao FP8 weight (Inpainting V2's FP8 resident copy: Float8WeightOnlyConfig on every Linear), not a
    plain tensor -- it can't be added to in place."""
    import torch
    return type(w) not in (torch.Tensor, torch.nn.Parameter) and hasattr(w, "dequantize")


def _requantize_fp8(module, weight_hp) -> None:
    """`module`'s weight replaced by `weight_hp` (bf16), quantized again as the FP8 copy was made (2026-11-28:
    the export ran torchao's quantize_(tf, Float8WeightOnlyConfig()), per enoky/StereoCrafter's
    export_fp8_transformer.py)."""
    import torch
    from torchao.quantization import Float8WeightOnlyConfig, quantize_
    module.weight = torch.nn.Parameter(weight_hp, requires_grad=False)
    quantize_(module, Float8WeightOnlyConfig())


def fuse(transformer, path=None, strength: float = 1.0) -> Tuple[int, int]:
    """Add the LoRA's deltas into `transformer`'s weights in place (bf16, CPU or GPU, before any quantizing).
    A torchao FP8 weight (FP8 resident, 2026-11-28) is taken back to bf16, the delta added, and quantized again
    the way the FP8 copy was made -- one layer at a time, so it needs no more memory than that layer.
    Returns (modules changed, LoRA modules with no counterpart). Raises if the file is missing."""
    import torch
    from safetensors import safe_open
    path = Path(path or lora_path())
    if not path.is_file():
        raise FileNotFoundError(f"Fewer-Steps LoRA not found: {path}")
    params = dict(transformer.named_parameters())
    modules = dict(transformer.named_modules())
    changed, missing, requantized = 0, [], 0
    s = float(strength)
    with safe_open(str(path), "pt", device="cpu") as f, torch.no_grad():
        for wan, parts in _group(f.keys()).items():
            target = map_module(wan)
            w = params.get(target + ".weight") if target else None
            if w is None:
                missing.append(wan)
                continue
            delta = None
            if "down" in parts and "up" in parts:
                down = f.get_tensor(parts["down"]).to(w.device, torch.float32)
                up = f.get_tensor(parts["up"]).to(w.device, torch.float32)
                delta = (up @ down).mul_(s)
            if "diff" in parts:
                d = f.get_tensor(parts["diff"]).to(w.device, torch.float32).mul_(s)
                delta = d if delta is None else delta.add_(d)
            if delta is not None and _is_fp8(w):
                hp = w.dequantize().to(torch.float32).add_(delta).to(torch.bfloat16)
                _requantize_fp8(modules[target], hp)
                del hp
                requantized += 1
            elif delta is not None:
                w.add_(delta.to(w.dtype))
            del delta
            if "diff_b" in parts:
                b = params.get(target + ".bias")
                if b is None:
                    missing.append(wan + " (bias)")
                else:
                    b.add_(f.get_tensor(parts["diff_b"]).to(b.device, torch.float32).mul_(s).to(b.dtype))
            changed += 1
    if missing:
        logger.warning("Fewer-Steps LoRA: %d module(s) with no counterpart, left out: %s", len(missing),
                       ", ".join(missing[:6]))
    logger.info("Fewer-Steps LoRA folded into the transformer: %d modules at strength %.2f%s.", changed, s,
                f" ({requantized} FP8 layers re-quantized)" if requantized else "")
    return changed, len(missing)
