"""vae_decode.py -- Inpainting V2's VAE decode in tiles when the card is short (user, 2026-11-28).

V2 decoded each chunk's frames whole. On a 1184x640 eye that allocates ~8.3 GB, and PyTorch reserves 12.3 GB for it
(its blocks fragment; measured 2026-11-28, Wan2.1 VACE's VAE in bf16, 81 frames), so an 8 GB card ran out of memory
there and the clip failed, and a 12 GB card spilled into shared memory -- or, on a second run with 10.1 GB free,
failed with a cuDNN error rather than an out-of-memory one. So the estimate is the reserved figure, not the allocated one. diffusers' own tiled decode needs
~1.6 GB for the same chunk: 256 px tiles blended over 64 px. Tiled against whole on real V2 output: 0.22 levels
on average (the VAE itself loses 1.45 against the frames it was given), no seam to see at 3x.

So: whole when the card has room for it (bit-identical to before), in tiles when it hasn't, and in tiles again
if a whole decode runs out anyway. Speed isn't the reason -- tiled is ~1.7x slower than a whole decode that fits.

LightVAE (user, 2026-12-04; core/common/light_vae.py): with its file in the models folder the chunk is decoded by
LightVAE Pro instead -- 81 frames at 1184x640 in 9.7 s and 3.6 GB against Wan's 27.8 s and 12.3 GB, 44.7 dB from
Wan's picture. Without the file, or if it
runs out of memory, Wan's own decoder as above. set_light() at each Start (controller._start_now).
"""
from __future__ import annotations

import logging

import torch

logger = logging.getLogger(__name__)

#: GB a whole decode needs, per million pixels of a frame: PyTorch's reserved peak, 12.3 GB at 1184x640 (measured).
WHOLE_GB_PER_MPX = 12.3 / (1184 * 640 / 1e6)
#: room kept beyond the estimate
MARGIN = 1.05

_last_tiled = None
#: "pro" / "lite": decode with LightVAE when its file is there; None: Wan's own decoder (set_light)
_light = None
_light_note = None


def whole_needs_gb(height: int, width: int) -> float:
    """GB a whole (untiled) decode of frames height x width needs, with the margin."""
    return WHOLE_GB_PER_MPX * (height * width / 1e6) * MARGIN


def free_gb(device=None) -> float:
    """GB the decode can have: the card's free memory plus what PyTorch holds cached and unused."""
    free, _ = torch.cuda.mem_get_info(device)
    cached = torch.cuda.memory_reserved(device) - torch.cuda.memory_allocated(device)
    return (free + max(cached, 0)) / 1024 ** 3


def should_tile(height: int, width: int, free: float) -> bool:
    return free < whole_needs_gb(height, width)


def _note(tiled: bool, height: int, width: int, free: float) -> None:
    global _last_tiled
    if tiled != _last_tiled:
        _last_tiled = tiled
        if tiled:
            logger.info("VAE decode in tiles: %.1f GB free, a whole %dx%d decode needs ~%.1f GB.",
                        free, width, height, whole_needs_gb(height, width))
        else:
            logger.info("VAE decode whole (%.1f GB free).", free)


def set_light(variant) -> None:
    """The decoder for the next run: "pro" / "lite" (LightVAE, when its file is in the models folder) or None."""
    global _light, _light_note
    _light = variant if variant in ("pro", "lite") else None
    _light_note = None


def light() -> str | None:
    return _light


def release_light() -> None:
    """Drop LightVAE's decoder (V2's Release GPU Memory, the end of a batch)."""
    from core.common import light_vae
    light_vae.release()


def _say_light(text: str) -> None:
    global _light_note
    if text != _light_note:
        _light_note = text
        logger.info(text)


def _decode_light(latents: torch.Tensor):
    """LightVAE's decode of the raw latents, or None to use Wan's own decoder."""
    if _light is None:
        return None
    from core.common import light_vae
    dec = light_vae.get(_light, device=latents.device)
    name = "LightVAE " + _light.capitalize()
    if dec is None:
        _say_light(f"{name} isn't in the models folder (Settings > Studio > Models > LightVAE): "
                   "decoding with Wan's own VAE.")
        return None
    try:
        out = dec.decode(latents)
    except torch.OutOfMemoryError:
        torch.cuda.empty_cache()
        _say_light(f"{name} ran out of graphics memory: decoding with Wan's own VAE.")
        return None
    _say_light(f"VAE decode with {name}.")
    return out


def decode(vae, latents: torch.Tensor, free: float | None = None) -> torch.Tensor:
    """vae.decode(latents)[0], in tiles when the card hasn't room for a whole decode (free: GB, measured when None);
    LightVAE's decode instead when set_light chose one and its file is there."""
    out = _decode_light(latents)
    if out is not None:
        return out.to(latents.dtype)
    scale = int(getattr(vae, "spatial_compression_ratio", 8) or 8)
    height, width = latents.shape[-2] * scale, latents.shape[-1] * scale
    tiled = False
    if free is None and latents.is_cuda:
        torch.cuda.empty_cache()
        free = free_gb(latents.device)
    if free is not None:
        tiled = should_tile(height, width, free)
        _note(tiled, height, width, free)
    try:
        if tiled:
            vae.enable_tiling()
        try:
            return vae.decode(latents, return_dict=False)[0]
        except torch.OutOfMemoryError:
            if tiled:
                raise
            logger.info("VAE decode ran out of memory whole -- decoding this chunk in tiles.")
            torch.cuda.empty_cache()
            vae.enable_tiling()
            return vae.decode(latents, return_dict=False)[0]
    finally:
        vae.disable_tiling()
