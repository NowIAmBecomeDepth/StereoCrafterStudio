"""settings.py -- Inpainting V2 (Wan VACE) settings.

Keys are v1's config keys (``config_inpaint_v2.json``), so seeding is a copy
and a settings file saved by either version loads in the other. Types follow
v1's tk variables, because the generated runner reads them through its
``*_var`` stand-ins exactly as v1 did: the six numeric fields are STRINGS
(v1 StringVars, parsed by v1's own ``_validate_and_gather`` at Start), the
toggles are bools.

No Qt, no Tk, no torch here.
"""

from __future__ import annotations

from typing import Any, Dict

from studio.default_folders import localize as _localize

#: v1 WanInpaintingGUI._init_vars fallbacks.
DEFAULTS: Dict[str, Any] = {
    "input_folder": "./output_splatted",
    "output_folder": "./completed_output",
    "frames_chunk": "81",
    "frames_overlap": "10",
    # 64, not v1's 128 (user, 2026-10-12): ~9% faster on a 97-frame 1408x768 clip, no seam at the blends
    "tile_overlap": "64",
    "tile_num": "2",
    "inference_steps": "3",   # with the Fewer-Steps LoRA + LCM (user, 2026-11-28; 4 from 2026-11-22, was 10)
    "seed": "0",
    "offload_mode": "MMGP streaming (int8)",   # user, 2026-10-18 (was Group offload)
    "use_sageattention": True,
    # Torch Compile on the page (user, 2026-10-11): each transformer block compiled
    "use_compile": False,
    # FP8 Math (user, 2026-10-31; fp8_matmul.py): the transformer's multiplies in FP8, MMGP streaming only
    # on by default (user, 2026-11-22, with the row fix that made it really run): RTX 40/50, else the normal way
    "use_fp8_matmul": True,
    # Int8 Math (user, 2026-11-23; int8_matmul.py): the same on RTX 20/30 cards (no FP8 there), int8 tensor
    # cores; the page offers whichever the card takes. Off until it has been measured on a real clip
    "use_int8_matmul": False,
    "free_text_encoder": True,
    "move_to_finished": True,
    # Close Holes (user, 2026-11-22; core/common/mask_close.py): M2SVid's closing + grow on the hole mask;
    # on by default and in Settings (the gear), not on the page (user, 2026-11-23)
    "close_holes": True,
    # Steady Context (user, 2026-11-22, a switch for an A/B): a chunk's overlap frames count as known picture
    "steady_context": False,
    # Grow Holes Outward (user, 2026-11-23, a switch; mask_close.grow_toward): each hole a few px further on its
    # background side only, so the line V2 draws on its mask's outer edge falls where Merging keeps the splat
    "grow_outward": False,
    # Inpaint Direction (user, 2026-11-28; reverse.py): Reverse runs the chunks from the clip's last frame to its
    # first, so the fill starts where the most is visible; the output still plays forward
    "inpaint_direction": "Forward",
    # ...and per clip (user, 2026-11-28): the clips marked "Inpaint in Reverse" in the clip list, by clip name
    "reverse_clips": [],
    # Fewer-Steps LoRA (user, 2026-11-22; core/common/wan_lora.py): lightx2v's step distillation, folded in
    # on by default with LCM and 4 steps (user, 2026-11-22: "make these settings official"); without its file in the
    # models folder the run goes without it, at 15 steps when fewer were set (engine: _validate_and_gather)
    "use_distill_lora": True,
    "distill_lora_strength": 1.0,
    # LCM sampler (2026-11-22): lightx2v's recommended sampler for the distilled LoRA, instead of Euler
    "use_lcm_sampler": True,
    # Clean Edges LoRA (user, 2026-12-08: "make it on by default, replace the original lora"; core/common/
    # wan_edge_lora.py): folded in with the Fewer-Steps LoRA, after it -- no switch of its own; False = the old fills
    "use_edge_lora": True,
}
# the "./" folders under <Videos>/StereoCrafter Studio, not Studio's own folder (release check 2026-10-17;
# studio/default_folders.py)
DEFAULTS = _localize(DEFAULTS)

#: Kept and written back untouched: v1's own window/theme state.
PASSTHROUGH = ("dark_mode_enabled", "frosted_glass", "window_geometry")

#: v1's offload option menu, in its order.
OFFLOAD_MODES = ["None", "Transformer only", "Group offload",
                 "Group offload (disk)", "FP8 resident", "MMGP streaming (int8)"]

#: The numeric fields: v1 StringVars, validated at Start by v1.
NUMERIC = ("frames_chunk", "frames_overlap", "tile_overlap", "tile_num", "inference_steps", "seed")

BOOLS = ("use_sageattention", "use_compile", "use_fp8_matmul", "use_int8_matmul", "free_text_encoder",
         "move_to_finished", "close_holes", "use_distill_lora", "use_lcm_sampler", "steady_context",
         "grow_outward", "use_edge_lora")
#: decimals, clamped (2026-11-22: the Fewer-Steps LoRA's strength, 0..2)
FLOATS = {"distill_lora_strength": (0.0, 2.0)}


#: the most tiles a side the page offers (user, 2026-12-13: 4 x 4 gone, "no one will need to go above 3x3"); a
#: higher saved value loads as this
TILE_MAX = 3

#: settings with a fixed set of values: anything else is the first
CHOICES = {"inpaint_direction": ("Forward", "Reverse")}


def coerce(key: str, value: Any) -> Any:
    if key == "reverse_clips":   # clip names, lower case, each once
        items = value if isinstance(value, (list, tuple)) else ([value] if value else [])
        return sorted({str(v).strip().lower() for v in items if str(v).strip()})
    if key in CHOICES:
        wanted = str(value or "").strip().lower()
        return next((c for c in CHOICES[key] if c.lower() == wanted), CHOICES[key][0])
    if key in BOOLS:
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if key in FLOATS:
        lo, hi = FLOATS[key]
        try:
            v = float(str(value).strip())
        except (TypeError, ValueError):
            v = float(DEFAULTS[key])
        return min(hi, max(lo, v))
    if key in NUMERIC:
        # v1 stores str(var.get()); a number from an older file becomes its text.
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        text = str(value).strip()
        # a slider writes v1's str(float), "81.0"; Start reads these with int() (user, 2026-12-11)
        whole, dot, frac = text.partition(".")
        if dot and frac and not frac.strip("0") and whole.lstrip("-").isdigit():
            text = whole
        if key == "tile_num" and text.isdigit() and int(text) > TILE_MAX:
            text = str(TILE_MAX)
        return text
    if key in DEFAULTS:
        return str(value)
    return value


def normalise(values: Dict[str, Any]) -> Dict[str, Any]:
    """Every DEFAULTS key with v1's type; passthrough keys kept as found."""
    out = {k: coerce(k, values.get(k, v)) for k, v in DEFAULTS.items()}
    for k in PASSTHROUGH:
        if k in values:
            out[k] = values[k]
    return out


def seed_from_v1(v1: Dict[str, Any]) -> Dict[str, Any]:
    """config_inpaint_v2.json -> v2's file: the same keys, v1's types."""
    return normalise(v1 or {})
