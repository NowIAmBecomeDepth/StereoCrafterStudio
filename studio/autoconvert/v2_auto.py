"""v2_auto.py -- Inpainting V2's settings for an Auto Convert run, picked from the card (user, 2026-12-14: "it will
automatically adjust inpaint settings depending on vram capacity, mmgp as default").

What a run sets on the V2 page, from Options and the card's memory:

    offload_mode        "auto" = MMGP streaming (int8) on every card; a mode picked by hand runs when the card has
                        the memory it needs (MIN_GB) -- FP8 resident also needs its own download -- else MMGP
    inference_steps     Options.v2_steps (4, or 6 for High quality)
    tile_num            at least small_card.SMALL_CARD_TILES on a card under SMALL_CARD_GB (the 8 GB test spilled
                        with Tiles 2), else 2
    use_distill_lora    on, with the LCM sampler: 4 and 6 steps are the Fewer-Steps LoRA's (without it the engine
    use_lcm_sampler     runs 15)

No Qt and no torch: the card's memory comes from nvidia-smi (model_catalog.gpu_total_gb).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

MMGP = "MMGP streaming (int8)"
#: the card memory (GB) a mode needs, from the V2 page's own offload tip (engine.OFFLOAD_TIP); modes not listed
#: stream from RAM and run on any card
MIN_GB = {"None": 28.0, "Transformer only": 24.0, "FP8 resident": 20.0}
#: CUDA reports a "24 GB" card as ~23.99; a card this close to a mode's figure counts as having it
SLACK_GB = 0.5


def offload_for(picked: str, card_gb: Optional[float], fp8_installed: bool = True) -> Tuple[str, str]:
    """(the offload mode to run, why it isn't the one picked -- "" when it is)."""
    if not picked or picked == "auto":
        return MMGP, ""
    need = MIN_GB.get(picked)
    if need is not None:
        if card_gb is None:
            return MMGP, f"{picked} needs a {need:.0f} GB card and this PC's card couldn't be read; MMGP streaming runs."
        if card_gb + SLACK_GB < need:
            return MMGP, (f"{picked} needs a {need:.0f} GB card; this one has {card_gb:.0f} GB, so MMGP "
                          "streaming runs.")
    if picked == "FP8 resident" and not fp8_installed:
        return MMGP, "FP8 resident needs the StereoCrafter2-FP8 download (Settings > Studio > Models); MMGP streaming runs."
    return picked, ""


def tiles_for(card_gb: Optional[float]) -> int:
    from studio.stages.inpainting_v2.small_card import SMALL_CARD_GB, SMALL_CARD_TILES
    if card_gb is not None and card_gb < SMALL_CARD_GB:
        return SMALL_CARD_TILES
    return 2


def settings_for(options: Any, card_gb: Optional[float], fp8_installed: bool = True) -> Tuple[Dict[str, Any], List[str]]:
    """({V2 page key: value}, notes for the log) for a run with these Options on this card."""
    offload, why = offload_for(str(getattr(options, "v2_offload", "auto") or "auto"), card_gb, fp8_installed)
    out = {
        "offload_mode": offload,
        "inference_steps": str(int(getattr(options, "v2_steps", 4) or 4)),
        "tile_num": str(tiles_for(card_gb)),
        "use_distill_lora": True,
        "use_lcm_sampler": True,
    }
    return out, [why] if why else []


def card_gb() -> Optional[float]:
    try:
        from studio.model_catalog import gpu_total_gb
        return gpu_total_gb()
    except Exception:
        return None


def fp8_installed() -> bool:
    try:
        from studio.stages.inpainting_v2 import weights as W
        return W.installed((W.FP8,))
    except Exception:
        return False
