"""Fill Sharpen: sharpen the inpainted picture after it is scaled to the output size, before it is blended in.

Asked for by carlobs (2026-12-03): his DaVinci Resolve merge template (SC_Merge+Conv+Sh) runs the low-res inpaint
through Resize -> ResolveFX Sharpen -> Grain before the shadow-masked merge; Studio's Merging had the grain but not
the sharpen, so an upscaled fill read softer than the real picture beside it. Sharpening and grain together are what
make the fill match.

The filter follows ResolveFX Sharpen's layout: a detail split into four bands (finest / fine / medium / large, each
an octave wider than the one before, built from Gaussian blurs of `radius` x 0.5, 1, 2, 4 px) added back with
`amount`. Band weights default to the template's (finest 0.05, the others 1). All channels are sharpened (its
Chroma 1). amount 0 = off, the frames come back untouched."""
from typing import Sequence

import torch
import torch.nn.functional as F

#: the template's Detail weights: finest, fine, medium, large
DEFAULT_BANDS = (0.05, 1.0, 1.0, 1.0)


def _gauss(x: torch.Tensor, sigma: float) -> torch.Tensor:
    """Separable Gaussian blur of an NCHW tensor, reflect-padded so the frame edge doesn't darken."""
    if sigma <= 0.05:
        return x
    r = max(1, int(sigma * 3 + 0.5))
    k = torch.arange(-r, r + 1, device=x.device, dtype=x.dtype)
    k = torch.exp(-(k * k) / (2 * sigma * sigma))
    k = k / k.sum()
    c = x.shape[1]
    r = min(r, x.shape[2] - 1, x.shape[3] - 1)
    if r < 1:
        return x
    k = k[(k.numel() // 2 - r):(k.numel() // 2 + r + 1)]
    k = k / k.sum()
    x = F.conv2d(F.pad(x, (r, r, 0, 0), mode="reflect"), k.view(1, 1, 1, -1).expand(c, 1, 1, -1), groups=c)
    return F.conv2d(F.pad(x, (0, 0, r, r), mode="reflect"), k.view(1, 1, -1, 1).expand(c, 1, -1, 1), groups=c)


def fill_sharpen(frames: torch.Tensor, amount: float, radius: float = 1.0,
                 bands: Sequence[float] = DEFAULT_BANDS) -> torch.Tensor:
    """frames: NCHW 0-1. Returns frames + amount * (weighted detail bands), clamped to 0-1."""
    amount = float(amount)
    if amount <= 1e-4 or frames.numel() == 0:
        return frames
    radius = max(0.1, float(radius))
    x = frames.float()
    blurs = [x] + [_gauss(x, radius * s) for s in (0.5, 1.0, 2.0, 4.0)]
    detail = torch.zeros_like(x)
    for i, w in enumerate(bands):
        if w:
            detail = detail + float(w) * (blurs[i] - blurs[i + 1])
    return (x + amount * detail).clamp(0.0, 1.0).to(frames.dtype)
