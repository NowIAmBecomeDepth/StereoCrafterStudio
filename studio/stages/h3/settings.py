"""settings.py -- H3's settings (Depth Map's H3 tab): defaults, coercion, run snapshot. Stored in config/h3.json.

DepthCrafter's key names for the folders, as DVD's (studio/stages/dvd/settings.py): the clip list, Send to Splatting
and a project's chapters read them the same way. The defaults are the pack's own (its H3 Video Depth node).
No Qt and no torch here.
"""

from __future__ import annotations

import math
from typing import Any, Dict

from core.vda.formats import FORMATS as OUTPUT_FORMATS
from core.vda.normalize import MODES as NORMALISE_MODES
from studio.default_folders import localize as _localize

AUTO = "Auto"
#: Motion Detail's menu -> the pack's frames per latent
PACKING = {AUTO: "auto", "Normal (4)": "4", "Fine (2)": "2", "Finest (1)": "1"}
#: Overlap's menu: the pack's context in latents -> the frames each window shares with the one before
CONTEXTS = {"5 frames": 2, "22 frames": 7, "39 frames": 12, "56 frames": 17}

DEFAULTS: Dict[str, Any] = {
    "input_dir_or_file_var": "./input_clips",
    "output_dir": "./output_depthmaps",
    "long_side": 1280,
    "window": 124,
    "context": "39 frames",
    "handover": 5,
    "packing": AUTO,
    "sensitivity": 1.0,
    "two_x": False,
    "spark_attn": False,
    "normalise_mode": "Whole clip",
    "ema_decay": 0.9,
    "ema_buffer": 30,
    "process_length": -1,
    "output_suffix": "_depth",
    "output_format": OUTPUT_FORMATS[0],
    "move_to_finished": True,
}
DEFAULTS = _localize(DEFAULTS)

LONG_SIDES = [512, 768, 1024, 1280, 1536, 1920]
WINDOWS = [73, 90, 107, 124, 141, 158, 175, 192]


def snap_side(v: float) -> int:
    return min(2048, max(256, int(round(v / 32.0)) * 32))


def snap_window(v: float) -> int:
    """17k + 5, 22 to 362: what H3's video VAE takes."""
    return 17 * min(21, max(1, int(round((v - 5) / 17.0)))) + 5


def choices() -> Dict[str, list]:
    return {"long_side": list(LONG_SIDES), "window": list(WINDOWS), "context": list(CONTEXTS), "packing": list(PACKING),
            "normalise_mode": list(NORMALISE_MODES), "output_format": list(OUTPUT_FORMATS)}


def coerce(key: str, value: Any) -> Any:
    """`value` as the type of the key's default, or the default if it won't go."""
    default = DEFAULTS.get(key)
    if default is None:
        return value
    try:
        if isinstance(default, bool):
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "yes", "on")
            return bool(value)
        if isinstance(default, (int, float)):
            number = float(value)
            if not math.isfinite(number):
                raise ValueError(value)
            if key == "long_side":
                return snap_side(number)
            if key == "window":
                return snap_window(number)
            if key == "handover":
                return min(15, max(0, int(number)))
            if key == "sensitivity":
                return min(4.0, max(0.25, number))
            if key == "ema_decay":
                return min(max(number, 0.0), 0.999)
            if key == "ema_buffer":
                return max(1, int(number))
            return int(number) if isinstance(default, int) else number
        text = "" if value is None else str(value)
        menu = choices().get(key)
        return text if menu is None or text in menu else default
    except (TypeError, ValueError, OverflowError):
        return default


def normalise(data: Dict[str, Any]) -> Dict[str, Any]:
    """Every known key present and correctly typed; unknown keys dropped."""
    out = dict(DEFAULTS)
    for key, value in (data or {}).items():
        if key in DEFAULTS:
            out[key] = coerce(key, value)
    return out


def moves_finished(opts: Dict[str, Any], single: bool, test: bool) -> bool:
    """As DepthCrafter's Resume: a folder's clips move into finished / failed; never a single clip or a Test Render."""
    return not single and not test and bool(opts.get("move_to_finished", True))


def snapshot(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Freeze everything a run reads. Taken on the UI thread at Start."""
    return normalise(settings)
