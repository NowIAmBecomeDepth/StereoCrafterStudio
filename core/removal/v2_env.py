"""v2_env.py -- Inpainting V2 as Edge Fill's third inpainter (user, 2026-11-22: "inpaint v2 seems to be
excellent at filling in the left edges. any way we can use that as an edge fill option on bad inpaint 1 clips?").

V2 is StereoCrafter2's fine-tuned Wan VACE 14B (studio/stages/inpainting_v2). Edge Fill hands it the same
windows it hands MiniMax-Remover -- frames 4n+1, sides multiples of 16, a mask of what to paint -- and V2_worker.py
paints them in a child of Studio (its own Python), so the ~13 GB of pinned RAM and the card go when it ends.
It runs as V2 does in Studio by default: MMGP streaming, SageAttention, FP8 Math where the card takes it, the
Fewer-Steps LoRA with LCM at 4 steps -- or 15 Euler steps when the LoRA's file isn't in the models folder.

V2 sees a wider crop than the other two (CROP_OF_HEIGHT): in V2's own runs it sees the whole frame, and that
may be part of why its edges look right.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

LABEL = "Inpainting V2"
#: Fewer-Steps LoRA + LCM (Inpainting V2's official settings, user 2026-11-22)
STEPS = 4
#: without the LoRA's file: undistilled V2 at Euler (V2's own guard: max(steps, 15))
STEPS_WITHOUT_LORA = 15
#: the crop's width as a share of the frame's height (Edge Fill's other inpainters: 512/1038)
CROP_OF_HEIGHT = 1.0
WORKER = Path(__file__).resolve().parent / "v2_worker.py"
REPO = Path(__file__).resolve().parents[2]


def available() -> bool:
    """Every file V2 loads is in the models folder."""
    try:
        from studio.stages.inpainting_v2 import weights as W
        return bool(W.installed())
    except Exception:
        return False


def lora_ready() -> bool:
    try:
        from core.common import wan_lora
        return bool(wan_lora.available())
    except Exception:
        return False


#: the steps Edge Fill's V2 Steps box takes, with the LoRA (user, 2026-11-24: "default 4 but user can type 1-6")
STEPS_RANGE = (1, 6)


def steps(requested=None) -> int:
    """The steps a V2 fill runs: `requested` with the LoRA when it is in STEPS_RANGE, else STEPS (as MiniMax's
    own steps do); without the LoRA the undistilled model's STEPS_WITHOUT_LORA, whatever was asked."""
    if not lora_ready():
        return STEPS_WITHOUT_LORA
    try:
        n = int(requested)
    except (TypeError, ValueError, OverflowError):
        return STEPS
    return n if STEPS_RANGE[0] <= n <= STEPS_RANGE[1] else STEPS


def python() -> str:
    """Studio's own Python: V2 runs in Studio's environment."""
    return sys.executable


def command(job_path: str):
    return [python(), "-u", str(WORKER), str(job_path)]


def missing_message() -> str:
    return "Inpainting V2's models aren't downloaded: download them on the Inpainting V2 page first."


def job(size, chunks, fp8: bool = True, steps_=None) -> dict:
    """The worker's job file, with the V2 settings tested on 2026-11-22 (user: "it should have all the settings we
    used today as default too"): MMGP streaming, Sage, FP8 Math, the Fewer-Steps LoRA at 1.0 with LCM at 4 steps,
    Close Holes, Steady Context (a window's frames shared with the one before come from that one's fill: each
    chunk's "prev_out" and "context")."""
    lora = lora_ready()
    return {"inpainter": "v2", "repo": str(REPO), "size": list(size), "seed": 42,
            "steps": steps(steps_), "sampler": "lcm" if lora else "euler",
            "distill": 1.0 if lora else 0.0, "fp8": bool(fp8), "offload": "mmgp", "sage": True,
            "close_holes": True, "steady_context": True,
            "offload_dir": os.path.join(os.path.dirname(str(chunks[0]["frames"])) if chunks else "", "_wan_offload"),
            "chunks": chunks}
