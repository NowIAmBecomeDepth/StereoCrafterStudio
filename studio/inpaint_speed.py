"""inpaint_speed.py -- how fast this PC inpaints against the PC Auto Mode's time estimate was measured on (user,
2026-12-31: a tester's RTX 5080 was told 9 h 53 min for a 4-minute film, the figure an RTX 5060 Ti would get).

autoconvert/timing.py prices Inpainting with models fitted on an RTX 5060 Ti. `scale` is what to multiply them by:

    learned     every Inpainting job, by hand or Auto Mode's, times its clips against the same model at the job's own
                size and settings (JobStats.batch_speed) and keeps the ratio in config/inpainting_speed.json, by engine
                (V1, V1 with TensorRT, V2) and with the card's name: another card starts over
    the card    until then, from CARD_SPEED -- the cards' published compute and memory speeds, NOT measured in Studio

The Inpainting pages' own estimates (V1Estimate / V2Estimate.qml) read the same figures through inpaint_speed_qt.py.

No Qt, no torch: the card's name comes from nvidia-smi, once.
"""

from __future__ import annotations

import logging
import re
import subprocess
from typing import Any, Callable, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

OWNER = "inpainting_speed"

#: speed against an RTX 5060 Ti, rough
CARD_SPEED = {
    "5090": 3.0, "5080": 2.1, "5070 TI": 1.75, "5070": 1.35, "5060 TI": 1.0, "5060": 0.85, "5050": 0.55,
    "4090": 2.4, "4080 SUPER": 1.75, "4080": 1.7, "4070 TI SUPER": 1.55, "4070 TI": 1.35, "4070 SUPER": 1.25,
    "4070": 1.1, "4060 TI": 0.8, "4060": 0.6, "4050": 0.45,
    "3090 TI": 1.4, "3090": 1.3, "3080 TI": 1.25, "3080": 1.1, "3070 TI": 0.8, "3070": 0.75, "3060 TI": 0.65,
    "3060": 0.5, "3050": 0.35,
    "2080 TI": 0.6, "2080 SUPER": 0.45, "2080": 0.42, "2070 SUPER": 0.38, "2070": 0.33, "2060 SUPER": 0.32, "2060": 0.28,
}
LAPTOP = 0.7            # a laptop's card of the same name, about
FIXED_SHARE = 0.2       # of the reference time that a faster card doesn't shorten (offload copies, the disk, the CPU)
LIMITS = (0.05, 20.0)   # a ratio outside these is a mistake, not a speed

_CARD: Optional[str] = None
listeners: list = []     # called after a job taught a speed (on JobStats' thread, the UI's)


def card_name() -> str:
    """The first NVIDIA card's name, "" without one."""
    global _CARD
    if _CARD is None:
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True,
                                 text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            _CARD = next((s.strip() for s in out.splitlines() if s.strip()), "")
        except (OSError, subprocess.SubprocessError):
            _CARD = ""
    return _CARD


def card_scale(name: str) -> Optional[float]:
    """The time a card takes against the reference's, from its name; None for one not in the table."""
    m = re.search(r"\bRTX\s*(\d{4})(?:\s*(TI))?(?:\s*(SUPER))?\b", str(name).upper())
    if not m:
        return None
    speed = CARD_SPEED.get(" ".join(x for x in m.groups() if x))
    if speed is None:
        return None
    if "LAPTOP" in str(name).upper() or "MOBILE" in str(name).upper():
        speed *= LAPTOP
    return FIXED_SHARE + (1.0 - FIXED_SHARE) / speed


def engine_key(v2: bool, values: Optional[Mapping[str, Any]]) -> str:
    return "v2" if v2 else "v1_tensorrt" if (values or {}).get("use_tensorrt") else "v1"


def _kept(card: str) -> dict:
    from studio import settings_store
    try:
        saved = settings_store.load(OWNER) or {}
        if str(saved.get("card", "")) != card:
            return {}
        return {str(k): float(v) for k, v in dict(saved.get("scale") or {}).items() if LIMITS[0] <= float(v) <= LIMITS[1]}
    except (TypeError, ValueError, AttributeError):
        return {}


def scale(key: str, card: Optional[str] = None) -> Tuple[float, str]:
    """(what to multiply timing's Inpainting by, where it is from): "learned" this engine's own jobs here, "near" the
    PC's other engine, "card" the table, "" nothing known (1.0)."""
    name = card_name() if card is None else card
    kept = _kept(name)
    if key in kept:
        return kept[key], "learned"
    near = [k for k in (("v1_tensorrt", "v2") if key == "v1" else ("v1", "v2") if key == "v1_tensorrt"
                        else ("v1_tensorrt", "v1")) if k in kept]
    if near:
        return kept[near[0]], "near"
    got = card_scale(name)
    return (got, "card") if got is not None else (1.0, "")


def learn(key: str, ratio: float, before: Optional[float], card: Optional[str] = None) -> None:
    """A job's ratio so far, meaned with the one known before the job (None: none)."""
    if not LIMITS[0] <= ratio <= LIMITS[1]:
        return
    name = card_name() if card is None else card
    kept = _kept(name)
    kept[key] = round(ratio if before is None else (ratio + before) / 2, 4)
    from studio import settings_store
    settings_store.save(OWNER, {"card": name, "scale": kept})
    for told in list(listeners):
        told()


def job_model(paths, values: Mapping[str, Any], v2: bool, eight_bit: bool = True) -> Optional[Tuple[str, Callable[[int], float]]]:
    """(engine key, frames -> the reference PC's seconds) for a job: its clips' size (one eye's; the commonest of the first few) and
    its settings. None when no size is known."""
    from collections import Counter
    from studio.autoconvert import timing
    from studio.clip_queue import clip_size
    known = Counter(s for s in (clip_size(str(p), {}) for p in list(paths or [])[:5]) if s)
    if not known:
        return None
    w, h = (int(x) for x in known.most_common(1)[0][0].split("x"))
    values = dict(values)
    if v2:
        return "v2", lambda n: timing.v2_seconds(w, h, n, values, eight_bit)
    return engine_key(False, values), lambda n: timing.v1_seconds(w, h, n, values)
