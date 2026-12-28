"""grid_shift.py -- the convergence shift a splat has baked in, in a file beside it.

Splatting warps with (depth - convergence) * scale, which is the plain warp (depth * scale) moved right
by convergence * scale: the whole splat sits that many pixels off the left eye. M2SVid's model was
trained on unshifted warps (its own warping applies convergence only at merging), and on a shifted one
it redraws more, and its chunk-to-chunk feedback compounds that into faces blacked out by frame 600 of
a long clip (2026-11-10; the M2SVid GUI's author: it doesn't like altered convergence).

So a _splatted2 render writes ``<splat>.shift.json`` -- the shift of every frame, as keyframes and
Auto-Converge can move it -- and M2S takes the splat back to the unshifted warp before it inpaints and
moves the result forward again after.
"""

from __future__ import annotations

import json
import os
from typing import List, Optional, Sequence

SUFFIX = ".shift.json"


def shift_px(anchor: float, max_disp: float, width: int, tv_disp_comp: float = 1.0) -> float:
    """The right eye's move in pixels: convergence x Splatting's full disparity (forward_warp's
    actual_max_disp_pixels, x2 as the warp's disp_map has it)."""
    return float(anchor) * 2.0 * (float(max_disp) / 20.0 / 100.0) * float(width) * float(tv_disp_comp)


def path_for(video: str) -> str:
    return os.path.splitext(video)[0] + SUFFIX


def write(video: str, shifts: Sequence[float]) -> str:
    """The shifts of every frame of ``video``, beside it (written whole, then put in place)."""
    path = path_for(video)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "shift_px": [round(float(s), 4) for s in shifts]}, f)
    os.replace(tmp, path)
    return path


def read(video: str) -> Optional[List[float]]:
    """The shifts beside ``video``, or None when there are none (an older splat, or none recorded)."""
    try:
        with open(path_for(video), encoding="utf-8") as f:
            data = json.load(f)
        shifts = [float(s) for s in data.get("shift_px", [])]
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return shifts or None
