"""Merging's own settings for Inpainting V2's clips (user, 2026-11-23: "set it for v2 inpaints only").

V2 brightens the picture it keeps by ~4 levels but paints its fill at about the right level; Merging's global
colour transfer then pulls the whole V2 frame down, fill and all, and pastes that fill beside the REAL wall: a
band 4-5 levels darker (bendeath). Local Color Match (core/common/local_color_match) brings each fill to the
picture beside it (-1.0..+0.1, worst channel 3.3-3.6). And a shorter shadow keeps less of V2's fill on the real
wall past the hole, where its faint edge line was carried in (edge line 1.39 -> 1.07, seam no harder).

V2 marks each clip it inpaints with {"inpainter": "v2"} in <clip>.fssidecar beside its output -- the clip sidecar
Merging already reads from the inpainted folder. For a marked clip, Merging turns Local Color Match on and uses
the medium shadow below, unless the clip's sidecar sets its own shadow values. Other clips merge as the page says.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Optional

logger = logging.getLogger(__name__)

#: the mark V2 leaves in a clip's sidecar
KEY, VALUE = "inpainter", "v2"
#: Merging's shadow for V2 clips: 5 steps of 3 px (~15 px) instead of the page's (the user's: 10 x 5 px, ~50 px)
V2_SHADOW = {"shadow_shift": 3, "shadow_opacity_decay": 0.15}


def is_v2(sidecar: Optional[dict]) -> bool:
    return (sidecar or {}).get(KEY) == VALUE


def with_v2_defaults(sidecar: Optional[dict]) -> dict:
    """A V2 clip's sidecar with V2's shadow underneath its own values; anything else as it is."""
    sidecar = dict(sidecar or {})
    return {**V2_SHADOW, **sidecar} if is_v2(sidecar) else sidecar


def core_name(input_path: str) -> Optional[str]:
    """The clip's core name from a splat's file name ("bendeath00061581_1184_splatted2.mp4" -> "bendeath00061581")."""
    m = re.match(r"^(.+?)_\d+_splatted\w*\.\w+$", os.path.basename(input_path))
    return m.group(1) if m else None


def mark(output_dir: str, input_path: str) -> Optional[str]:
    """Write the V2 mark into <core>.fssidecar in `output_dir`, keeping what's there. Returns its path."""
    core = core_name(input_path)
    if not core:
        return None
    from core.common.atomic_json import read_json, write_json_atomic
    path = os.path.join(output_dir, f"{core}.fssidecar")
    data = {}
    if os.path.exists(path):
        try:
            data = read_json(path) or {}
        except Exception:
            logger.warning("V2 mark: couldn't read %s; leaving it alone", path, exc_info=True)
            return None
    if data.get(KEY) == VALUE:
        return path
    data[KEY] = VALUE
    write_json_atomic(path, data)
    return path
