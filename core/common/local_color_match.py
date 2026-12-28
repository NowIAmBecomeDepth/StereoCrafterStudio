"""Local colour match for inpainted fills (StereoCrafter Studio; Merging's Local Color Match box).

Since 2026-11-27 it corrects each fill by the INPAINTER'S OWN ERROR measured on the real picture beside it.

Why (school powers00031873, maypetegrieve00075459): Inpainting V2 repaints the whole frame and lifts the picture
unevenly -- the wall beside MJ +4..+5 levels, beside Toby +0.5, the frame as a whole +1.7 -- and paints each fill to
match ITS OWN wall. Inside the inpaint every fill looks right; Merging swaps the wall back to the real one, so a fill
made for a lifted wall stands out (a light band beside MJ), and Color Transfer's one whole-frame shift can't fit both
sides (it pushed Toby's fill dark). V2's error can be measured directly: beside every hole there are real pixels where
the inpaint (after Color Transfer -- what Merging hands in) and the true picture can be compared. That error, smoothed,
is taken off the fill beside it, and off the few px Merging's dilate and blur blend in past the hole.

It never compares the fill with anything. The earlier versions matched each fill to the real picture beside it
(2026-11-21..27): what passed through the hole steered the correction, so objects warped on a pan, and another subject
on the hole's background side (May's robe beside Peter) muddied the fill. Here only how the inpainter rendered the real
picture next to the hole counts: steadier on pans (75459 f735-830: the correction changes 0.28 a frame vs 0.38 for the
tightened match and 1.17 for the first), Toby's band evened (-2.8..-5.7 -> -1.6..+0.2). What it can't reach: a fill the
inpainter painted lighter than even its OWN wall (part of MJ's band, +2..+3 left).

Read on the BACKGROUND side only -- the fill continues the background; for a right eye holes open with it to their
right (``side=+1``; a left eye or a flipped clip, -1) -- skipping a few px at the hole's edge (the splat's ragged edge,
the inpainter's halo). The splat's thin lines of real pixels inside a hole band are closed first, so the band's edge is
its real edge. Capped. Holes running off the frame edge are left alone (Edge Fill's job; reading there smeared the
left edge). All on the frames' own device, a chunk at once: [B, 3, H, W] float in [0, 1].
"""

from __future__ import annotations

import torch
import torch.nn.functional as F

#: at 1920 wide (scaled with the width): how far past a hole's background edge the real pixels are read, how many
#: next to the edge are skipped, and the smoothing of the measured error (also its reach into a wide hole)
_REACH_PX = 40
_SKIP_PX = 4
_SPREAD_PX = 40
#: gaps in a hole band (the splat's real-pixel lines) up to this wide are closed before the edge is found
_CLOSE_PX = 9
#: the most it moves a pixel (~15 levels), and the coverage of real pixels under which it fades out
_MAX_SHIFT = 0.06
_FULL_COVER = 0.02
#: how far past a hole the correction still applies (Merging's dilate + blur reach it), then fades
_APPLY_PX = 12


def _box(x: torch.Tensor, r: int, ry: int = None) -> torch.Tensor:
    """A (2r+1)^2 mean, twice (a tent), edges counting only what is inside. One row pass and one
    column pass each -- the same mean (sum and count both separate), 2(2r+1) reads a pixel, not
    (2r+1)^2: the square window doubled a whole merge's time (24 clips, 7 -> 14.6 min)."""
    ry = r if ry is None else ry
    if r <= 0 and ry <= 0:
        return x
    kx, ky = 2 * r + 1, 2 * ry + 1
    for _ in range(2):
        x = F.avg_pool2d(x, (1, kx), stride=1, padding=(0, r), count_include_pad=False)
        x = F.avg_pool2d(x, (ky, 1), stride=1, padding=(ry, 0), count_include_pad=False)
    return x


def _background_ring(hole: torch.Tensor, side: int, reach: int, skip: int) -> torch.Tensor:
    """Pixels `skip`..`reach` px beside a hole on its `side`, not in any hole: [B, 1, H, W] bool."""
    w = hole.shape[-1]
    ring = torch.zeros_like(hole)
    for d in range(skip, reach + 1):
        if d >= w:
            break
        if side > 0:            # the pixel d to the right of a hole pixel
            ring[..., d:] |= hole[..., :-d]
        else:
            ring[..., :-d] |= hole[..., d:]
    near = F.max_pool2d(hole.float(), 2 * skip + 1, stride=1, padding=skip) > 0
    return ring & ~near


def _edge_holes(hole: torch.Tensor, side: int) -> torch.Tensor:
    """Hole pixels whose row stays hole all the way to the frame edge on `side`: [B, 1, H, W] bool."""
    h = hole.to(torch.int32)
    if side > 0:
        return torch.flip(torch.cumprod(torch.flip(h, dims=[-1]), dim=-1), dims=[-1]).bool()
    return torch.cumprod(h, dim=-1).bool()


def _close_bands(hole: torch.Tensor, k: int) -> torch.Tensor:
    """`hole` with gaps up to k px across (3 rows tall) closed: the splat leaves 12-19 % thin real-pixel lines."""
    h = hole.float()
    c = F.max_pool2d(h, (3, k), stride=1, padding=(1, k // 2))
    c = -F.max_pool2d(-c, (3, k), stride=1, padding=(1, k // 2))
    return (c > 0.5) | hole


def local_color_match(inpainted: torch.Tensor, reference: torch.Tensor, mask: torch.Tensor,
                      side: int = 1, threshold: float = 0.5) -> torch.Tensor:
    """`inpainted` with each fill corrected by the inpaint's own error on the real picture beside it.

    inpainted, reference: [B, 3, H, W] float [0, 1] (the inpaint and the warped real eye, same size);
    mask: [B, 1, H, W] (or [B, 3, H, W]) float, the splat's hole mask, holes > `threshold`.
    side: +1 when the background lies right of the holes (a right eye), -1 left.
    Returns the corrected inpaint, same shape, device and dtype. Away from holes nothing moves."""
    if mask.shape[1] != 1:
        mask = mask.mean(dim=1, keepdim=True)
    hole = mask > threshold
    if not bool(hole.any()):
        return inpainted
    dt = inpainted.dtype
    ref = reference.to(dt)
    scale = max(0.25, inpainted.shape[-1] / 1920.0)
    reach, skip = max(2, round(_REACH_PX * scale)), max(1, round(_SKIP_PX * scale))
    spread, apply = max(2, round(_SPREAD_PX * scale)), max(1, round(_APPLY_PX * scale))
    sd = 1 if side >= 0 else -1
    hole = _close_bands(hole, max(3, round(_CLOSE_PX * scale) | 1))
    edge = _edge_holes(hole, 1) | _edge_holes(hole, -1)
    fill = (hole & ~edge).to(dt)
    if not bool(fill.any()):
        return inpainted
    ring = (_background_ring(fill > 0, sd, reach, skip) & ~hole).to(dt)
    # the inpainter's own error on the real picture beside each hole, smoothed; faded where there's little to read
    cover = _box(ring, spread)
    err = _box((inpainted - ref) * ring, spread) / cover.clamp_min(1e-6)
    shift = (-err * (cover / _FULL_COVER).clamp(0.0, 1.0)).clamp(-_MAX_SHIFT, _MAX_SHIFT)
    # on the hole and the few px Merging's dilate and blur reach past it, feathered; never beside an edge strip
    near = F.max_pool2d(fill, 2 * apply + 1, stride=1, padding=apply)
    near = F.avg_pool2d(near, 2 * apply + 1, stride=1, padding=apply, count_include_pad=False)
    near = torch.maximum(near, fill)
    if bool(edge.any()):
        near = near * (1 - F.max_pool2d(edge.to(dt), 2 * apply + 1, stride=1, padding=apply))
    return (inpainted + shift * near).clamp(0.0, 1.0)
