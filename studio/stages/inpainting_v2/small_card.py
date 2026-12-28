"""small_card.py -- Inpainting V2 on a card under 12 GB runs with Tiles 3 (user, 2026-11-28: "auto Tiles 3").

The 8 / 12 GB test (1184x640 eye, MMGP int8, FP8 Math, the Fewer-Steps LoRA): with Tiles 2 an 8 GB card's
steps spilled into shared memory (41-87 s a step against 21); with Tiles 3 the run stayed on the card (peak
4.85 GB, 0.9 GB free at the lowest) and finished. A 12 GB card is fine with Tiles 2. So a card under
SMALL_CARD_GB gets at least Tiles 3; a higher Tiles is left alone, and nothing changes on a bigger card.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: cards with less memory than this (GB, the card's total) run with at least SMALL_CARD_TILES
SMALL_CARD_GB = 11.0
SMALL_CARD_TILES = 3


def card_gb():
    """The first CUDA card's total memory in GB, None without one."""
    try:
        import torch
        if not torch.cuda.is_available():
            return None
        return torch.cuda.get_device_properties(0).total_memory / 1024 ** 3
    except Exception:
        return None


def tiles_for_card(tile_num: int, total_gb=None) -> int:
    """The Tiles to run with: at least SMALL_CARD_TILES on a card under SMALL_CARD_GB."""
    total = card_gb() if total_gb is None else total_gb
    if total is None or total >= SMALL_CARD_GB or tile_num >= SMALL_CARD_TILES:
        return tile_num
    logger.info("Tiles %d on this %.0f GB card (Tiles %d would spill out of its memory).",
                SMALL_CARD_TILES, total, tile_num)
    return SMALL_CARD_TILES
