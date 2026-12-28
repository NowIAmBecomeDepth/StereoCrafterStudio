"""Close and grow a splat's hole mask before an inpainter sees it (StereoCrafter Studio, 2026-11-22).

A splat's hole band isn't solid: thin wavy lines of real pixels run through it (where a stretched
surface still lands a pixel). Inpainting V2 took those lines as picture to keep, and drew a reddish seam
along the band's background edge -- MJLovesPeter00136129, from frame ~81 (its second chunk). M2SVid does
this on purpose before its model: a closing (11 px at its ~1408 grid) fills the lines so the band is all
hole, then a 3 px grow makes the model repaint a little past the true edge, so any seam it draws falls
where Merging's blend doesn't show it.

Here the same two steps, with M2SVid's sizes scaled to the frame's width. A k x k rectangle, as
cv2.morphologyEx; the max filters run as a row pass and a column pass (a rectangle's max separates).
"""

from __future__ import annotations

import torch
import torch.nn.functional as F

#: M2SVid's sizes (inpaint_and_refine.py: closing kernel 11, dilation 3) at the grid width they assume
CLOSE_PX, GROW_PX, AT_WIDTH = 11, 3, 1408


def _odd(v: float) -> int:
    k = max(1, int(round(v)))
    return k if k % 2 else k + 1


def kernels(width: int) -> tuple:
    """(closing, grow) sizes for a frame `width` px wide: M2SVid's scaled, odd, at least 3 and 1."""
    s = width / AT_WIDTH
    return max(3, _odd(CLOSE_PX * s)), _odd(GROW_PX * s) if GROW_PX * s >= 1.5 else 1


def _max_filter(b: torch.Tensor, k: int) -> torch.Tensor:
    """k x k max over [N, 1, H, W], edges counting only what is inside."""
    if k <= 1:
        return b
    r = k // 2
    b = F.max_pool2d(F.pad(b, (r, r, 0, 0), value=float("-inf")), (1, k), stride=1)
    return F.max_pool2d(F.pad(b, (0, 0, r, r), value=float("-inf")), (k, 1), stride=1)


def close_and_grow(mask: torch.Tensor, threshold: float = 0.5) -> torch.Tensor:
    """V2's chunk mask, [1, C, T, H, W] float 0..1 (holes 1), closed then grown, as 0 / 1 in the same
    shape and dtype (every channel alike)."""
    _, c, t, h, w = mask.shape
    b = (mask[0].mean(dim=0) > threshold).to(torch.float32).unsqueeze(1)      # [T, 1, H, W]
    close, grow = kernels(w)
    b = -_max_filter(-_max_filter(b, close), close)                            # closing
    b = _max_filter(b, grow)                                                   # grow
    return b[:, 0].unsqueeze(0).unsqueeze(0).expand(1, c, t, h, w).to(mask.dtype).contiguous()


#: Grow Holes Outward (user, 2026-11-23): px at 1184 wide, scaled with the width (6 at 1920)
OUTWARD_PX, OUTWARD_AT_WIDTH = 4, 1184


def outward_px(width: int) -> int:
    """How far Grow Holes Outward reaches at `width`: 4 px at 1184, scaled, at least 1."""
    return max(1, int(round(OUTWARD_PX * width / OUTWARD_AT_WIDTH)))


def grow_toward(mask: torch.Tensor, px: int, side: str = "right", threshold: float = 0.5) -> torch.Tensor:
    """V2's chunk mask, [1, C, T, H, W] float 0..1 (holes 1), each hole grown `px` toward `side` only -- the
    background side (a right eye's hole: its right). V2 draws a thin line along the mask's outer edge (bendeath,
    deliverus, school powers 2026-11-23: 0..1 px past it); grown, that edge lies on wall Merging takes from the
    splat, not from V2, so the line doesn't reach the merged picture. The other edge, on the subject, stays put:
    growing both ways hands V2 the hair edge and makes strands. 0 / 1 out, the same shape and dtype."""
    if px <= 0:
        return mask
    _, c, t, h, w = mask.shape
    b = (mask[0].mean(dim=0) > threshold).to(torch.float32).unsqueeze(1)      # [T, 1, H, W]
    pad = (px, 0, 0, 0) if side == "right" else (0, px, 0, 0)                  # look left = spread right
    b = F.max_pool2d(F.pad(b, pad, value=0.0), (1, px + 1), stride=1)
    return b[:, 0].unsqueeze(0).unsqueeze(0).expand(1, c, t, h, w).to(mask.dtype).contiguous()
