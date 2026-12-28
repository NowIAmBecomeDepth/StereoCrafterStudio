"""dc_auto.py -- DepthCrafter's Window, Overlap and (small cards) size for an Auto Mode run, picked from the card
(user, 2026-12-28: "Auto Mode sets window, overlap and, on 8 GB, size from the card").

    16 GB and up, or a card that can't be read     DepthCrafter's page as it is
    12 GB                                          Window / Overlap for the run's size
    under 11.5 GB                                  the same from the 8 GB figures, and Quality's size brought down to
                                                   SMALL_PIXELS (768x448 fits no useful window there)

The figures come from DepthCrafter's own runs on a 16 GB card with only a 12 GB card's 10.5 GB, or an 8 GB card's
6.8 GB, left free (.claude/HANDOFF.md, 2026-10-30), CPU Offload "model": 768x448 ran at 60 with TensorRT and 40
without on 12 GB; 704x384 / 768x320 at 40 with it (0.33 / 0.82 GB to spare) and 30 without on 8 GB. The other sizes are
scaled by their pixels, not run. Overlap keeps the user's 120 / 100: 5/6 of the Window.

A size set by hand (Advanced) is kept; its Window is worked out for it. No Qt and no torch.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

#: from this up the page's own settings run (a 16 GB card reads 15.99)
FULL_GB = 15.0
#: from this up, the 12 GB figures; below, the 8 GB ones
MID_GB = 11.5
#: the most pixels the 8 GB runs held: 704x384
SMALL_PIXELS = 704 * 384
#: {(12 GB card, TensorRT): {size: window}}, and the pixels x frames other sizes are worked out from
WINDOWS: Dict[Tuple[bool, bool], Dict[Tuple[int, int], int]] = {
    (True, True): {(768, 448): 60, (768, 320): 80, (768, 576): 44},
    (True, False): {(768, 448): 40, (768, 320): 52, (768, 576): 28},
    (False, True): {(704, 384): 32, (768, 320): 36, (576, 448): 32},
    (False, False): {(704, 384): 28, (768, 320): 30, (576, 448): 28},
}
BUDGET = {(True, True): 768 * 448 * 60, (True, False): 768 * 448 * 40,
          (False, True): 768 * 320 * 40, (False, False): 704 * 384 * 30}
SAFETY = 0.93
MIN_WINDOW, MAX_WINDOW = 16, 80


def by_card(card_gb: Optional[float]) -> bool:
    """The card decides (it is read, and smaller than the page's settings are meant for)."""
    return card_gb is not None and 0 < card_gb < FULL_GB


def small(card_gb: Optional[float]) -> bool:
    return by_card(card_gb) and card_gb < MID_GB


def size_for(ratio: float) -> Tuple[int, int]:
    """A small card's size for a picture shape: the most pixels up to SMALL_PIXELS within 5% of it, else the nearest."""
    sizes = [(w, h) for w in range(320, 769, 64) for h in range(192, 769, 64) if w * h <= SMALL_PIXELS]
    off = lambda s: abs(s[0] / s[1] / ratio - 1.0)
    close = [s for s in sizes if off(s) <= 0.05]
    return max(close, key=lambda s: (s[0] * s[1], -off(s))) if close else min(sizes, key=off)


def window_for(card_gb: float, size: Tuple[int, int], tensorrt: bool) -> int:
    row = (card_gb >= MID_GB, bool(tensorrt))
    known = WINDOWS[row].get((int(size[0]), int(size[1])))
    if known:
        return known
    frames = BUDGET[row] * SAFETY / max(1, size[0] * size[1])
    return max(MIN_WINDOW, min(MAX_WINDOW, int(frames // 4) * 4))


def settings_for(card_gb: Optional[float], sizes: List[Tuple[int, int]], page: Mapping[str, Any],
                 segments: bool = False) -> Tuple[Dict[str, Any], List[str]]:
    """({DepthCrafter page key: value}, notes for the log); {} where the page's own settings run. `sizes`: every size
    this run works at (one Window for all of them: the largest picture's)."""
    if not by_card(card_gb) or not sizes:
        return {}, []
    trt = bool(page.get("use_tensorrt_var"))
    window = min(window_for(card_gb, s, trt) for s in sizes)
    overlap = window * 5 // 6
    if segments:                        # the segments' merge takes half the Window at most
        overlap = min(overlap, window // 2)
    out: Dict[str, Any] = {"window_size": window, "overlap": overlap}
    if str(page.get("cpu_offload") or "none") == "none":
        out["cpu_offload"] = "model"    # what the figures were taken with
    notes = []
    big = max(sizes, key=lambda s: s[0] * s[1])
    if small(card_gb) and big[0] * big[1] > SMALL_PIXELS:
        notes.append(f"{big[0]}x{big[1]} is more than an 8 GB card holds; clear DepthCrafter's Resolution in "
                     "Advanced settings to let the card pick it.")
    if card_gb < 7.5:
        notes.append(f"DepthCrafter hasn't been tried on a {card_gb:.0f} GB card; the 8 GB settings run.")
    return out, notes


def for_run(options: Any, card_gb: Optional[float], page: Mapping[str, Any]) -> Tuple[Any, Dict[str, Any], List[str]]:
    """(the options with their sizes filled in for this card, settings_for's values, notes) for a run."""
    from studio.autoconvert.plan import parse_resolution
    ready = options.resolved(card_gb)

    def parse(text: Any) -> Optional[Tuple[int, int]]:
        try:
            return parse_resolution(text, step=64)
        except ValueError:
            return None                 # the checklist says so before a start
    main = parse(ready.dc_resolution)
    if main is None:
        try:
            main = int(float(page.get("target_width"))), int(float(page.get("target_height")))
        except (TypeError, ValueError):
            main = (768, 448)
    others = [parse(ready.dc_shape_sizes.get(s, "")) for s in ready.movie_shapes[1:]]
    sizes = [main] + [s for s in others if s]
    values, notes = settings_for(card_gb, sizes, page, bool(ready.dc_segments))
    return ready, values, notes


def card_gb() -> Optional[float]:
    from studio.autoconvert import v2_auto
    return v2_auto.card_gb()
