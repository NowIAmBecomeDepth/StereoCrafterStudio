"""eta.py -- how long the running clip and the batch still need (user, 2026-12-22: DepthCrafter's ETA for H3 too).

H3 says something only when a window ends (minutes apart, never inside a one-window clip), so the time is worked out from
the windows a clip will take: a window of T frames costs T + 12 units (measured 2026-12-22 at 1280x544 on the 5060 Ti:
39, 73 and 124 frames = 45, 64, 117 to 135 s; 240 frames as 357 units = 316 s), in proportion to the picture's pixels.
The speed starts from what earlier clips at the same size and Motion Detail took (config/h3_eta.json), else that
measurement; each window the clip finishes then pulls it toward the clip's own.

No Qt, no torch. The runner calls it; `left()` is (clip, batch) in seconds.
"""

from __future__ import annotations

import math
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import settings as S

OWNER = "h3_eta"
BASE_PX = 1280 * 544
#: seconds: a unit of depth, a frame of the 2x pass, a frame of the encode -- each at BASE_PX of H3's own size
RATE, RATE_2X, RATE_ENCODE = 0.88, 0.4, 0.04
FIXED = 12
#: after the depth, each at BASE_PX: seconds a frame to look through the clip for the joins, a join, a frame to read the
#: depth's range (user, 2026-12-23: the finish of a long clip had no time and no progress)
RATE_SCAN, PER_JOIN, RATE_CHECK = 0.008, 0.25, 0.008
#: how much of the depth's time is left with Spark-Attn (2026-12-22: 10 s of 124 less)
SPARK = 0.92
#: once a batch: the model loading (measured 2026-12-22)
LOAD = 10.0
#: a clip whose size isn't read yet (or no clip at all) is priced as this one, as depth_cost.TYPICAL
TYPICAL = (260, 1920, 1080)


def map_size(w: int, h: int, long_side: int) -> Tuple[int, int]:
    """The size H3 works at (the pack's processing_size)."""
    s = long_side / max(w, h, 1)
    return max(32, round(w * s / 32) * 32), max(32, round(h * s / 32) * 32)


def plan(frames: int, window: int, context: int, per_latent: int = 4) -> List[int]:
    """The frames in each window, as the pack's run_depth lays them out. per_latent 2 / 1: each frame goes in 2 / 4 times."""
    n = max(1, frames) * 4 // per_latent
    k_win = max(1, (max(22, window) - 5) // 17)
    j = min(max(0, (context - 2) // 5), k_win - 1)
    need, held = 17 * k_win + 5, 17 * j + 5
    if n <= need:
        return [17 * max(1, math.ceil((n - 5) / 17)) + 5]
    out, n = [need], n - 17 * (k_win - j)
    while n > held:
        if n <= need:
            return out + [17 * (j + math.ceil((n - held) / 17)) + 5]
        out.append(need)
        n -= 17 * (k_win - j)
    return out


def written(window: int, windows: int, frames: int, length: int, context: int, handover: int, packed: float = 1.0) -> int:
    """The clip's frames written once window `window` of `windows` is through. Each window holds its last `handover` latents
    back for the next and the decoder its last two, so the first writes more than the others and the last one the rest
    (292 frames, 141 long, 17 latents shared: 119, 204, 292). packed: frames H3 sees a frame of the clip (Motion Detail)."""
    if window >= windows:
        return frames
    k = max(1, (max(22, length) - 5) // 17)
    j = min(max(0, (context - 2) // 5), k - 1)
    latents = 5 * k + 2 - max(0, min(handover, 5 * j + 1)) + (window - 1) * 5 * (k - j)
    return min(frames, int(17 * max(0, (latents - 7) // 5 + 1) / max(1.0, packed)))


class Eta:
    """clips: [(frames, width, height)] of the whole batch, in order; 0 where Upcoming Jobs hasn't read it yet."""

    def __init__(self, opts: Dict[str, Any], clips: List[tuple], rates: Optional[dict] = None,
                 clock: Callable[[], float] = time.monotonic):
        self.o, self.clips, self.clock = opts, list(clips), clock
        self.rates = {k: v for k, v in (rates or {}).items() if isinstance(v, (int, float)) and 0.01 < v < 100}
        self.per = {"4": 4, "2": 2, "1": 1}.get(S.PACKING[opts["packing"]], 4)
        self.mode = self.o["packing"] + (" spark" if self.o["spark_attn"] else "")
        self.index, self.phase = -1, ""

    # ---- what a clip costs -------------------------------------------------------------------

    def _limit(self, frames: int) -> int:
        cap = int(self.o["process_length"])
        return min(frames, cap) if cap > 0 else frames

    def _scale(self, w: int, h: int) -> float:
        a, b = map_size(w, h, self.o["long_side"])
        return a * b / BASE_PX

    def _key(self, w: int, h: int) -> str:
        a, b = map_size(w, h, self.o["long_side"])
        return f"{a}x{b}|{self.mode}"

    def _rate(self, w: int, h: int) -> float:
        """Seconds a unit at BASE_PX: this size's own, else the newest one kept with this Motion Detail."""
        got = self.rates.get(self._key(w, h))
        if got is None:
            def last(mode):
                return next((v for k, v in reversed(list(self.rates.items())) if k.endswith("|" + mode)), None)
            got = last(self.mode)
            if got is None:                     # Spark-Attn before its first clip: from the speed without it
                got = (last(self.o["packing"]) or RATE) * (SPARK if self.o["spark_attn"] else 1.0)
        return got

    def _units(self, frames: int) -> List[int]:
        return [t + FIXED for t in plan(frames, self.o["window"], S.CONTEXTS[self.o["context"]], self.per)]

    def _after(self, frames: int, scale: float) -> float:
        """The 2x pass and the finish."""
        return self._two(frames, scale) + self._finish(frames, scale)

    def _two(self, frames: int, scale: float) -> float:
        return frames * scale * self.rates.get("2x", RATE_2X) if self.o["two_x"] else 0.0

    def _finish(self, frames: int, scale: float) -> float:
        """The joins evened out (or the depth's range read) and the map written."""
        return frames * scale * (RATE_SCAN + RATE_ENCODE) * (4 if self.o["two_x"] else 1)

    def cost(self, frames: int, w: int, h: int) -> float:
        n = self._limit(frames)
        return sum(self._units(n)) * self._scale(w, h) * self._rate(w, h) + self._after(n, self._scale(w, h))

    def knows(self, w: int, h: int) -> bool:
        """A clip at this size and Motion Detail has run, so its speed is a real one (the 2x pass's too, when on)."""
        return self._key(w, h) in self.rates and (not self.o["two_x"] or "2x" in self.rates)

    def split(self, frames: int, w: int, h: int) -> List[Tuple[str, float]]:
        """cost(), by what takes the time."""
        n, scale = self._limit(frames), self._scale(w, h)
        after = [("2x", self._two(n, scale)), ("Finish", self._finish(n, scale))]
        return [("Depth", self.cost(frames, w, h) - sum(s for _n, s in after))] + [p for p in after if p[1] > 0]

    # ---- the running clip --------------------------------------------------------------------

    def clip(self, index: int, frames: int, w: int, h: int) -> None:
        self.index = index
        if 0 <= index < len(self.clips):
            self.clips[index] = (frames, w, h)
        self.n, self.w, self.h = self._limit(frames), w, h
        self.units = self._units(self.n)
        self.scale, self.speed = self._scale(w, h), self._rate(w, h)
        self.phase, self.at = "depth", self.clock()
        self.done = self.windows = 0
        self.depth_s = self.part = 0.0
        self.steps: Dict[str, float] = {}

    def window(self, windows: int, done: int, elapsed: float) -> None:
        """`windows` windows are through, `done` frames written, `elapsed` seconds since the first began."""
        self.windows, self.done, self.at = windows, done, self.clock()
        if windows > 0:
            self.depth_s = elapsed

    def pass2x(self, done: int, total: int) -> None:
        if self.phase != "2x":
            self.phase, self.at = "2x", self.clock()
        self.part = done / max(1, total)

    def finishing(self, joins: int) -> None:
        """The depth is made: the joins evened out (or only the range read), the map written -- seconds left of each."""
        px = self.scale * (4 if self.o["two_x"] else 1) * self.n
        self.phase = "finish"
        self.steps = {"joins": max(px * RATE_SCAN, joins * PER_JOIN) if joins else 0.0, "check": 0.0 if joins else px * RATE_CHECK,
                      "encode": px * RATE_ENCODE}
        self.whole, self.began = dict(self.steps), {}

    def step(self, name: str, done: int, total: int) -> None:
        """`done` of `total` frames through one of them; its own speed takes over as it goes on."""
        for k in list(self.steps):              # the ones before it are over
            if k == name:
                break
            self.steps[k] = 0.0
        if name not in self.steps:
            return
        share, now = done / max(1, total), self.clock()
        at, first = self.began.setdefault(name, (now, share))
        left = self.whole[name] * (1 - share)
        if share - first > 0.02:
            left = share * (now - at) / (share - first) * (1 - share) + (1 - share) * left
        self.steps[name] = left

    def _units_left(self) -> Tuple[float, float]:
        """(all the units left, those of the window running). Auto can pack finer than the plan: then the frames done
        so far say how much is left, not the plan."""
        if self.windows == 0:
            return sum(self.units), self.units[0]
        spent = sum(self.units[:self.windows]) + self.units[-1] * max(0, self.windows - len(self.units))
        by_plan = sum(self.units[self.windows:])
        share = self.windows / max(1, len(self.units))
        behind = self.done < self.n - 24 and (not by_plan or self.done < 0.75 * share * self.n)
        left = spent * (self.n - self.done) / max(1, self.done) if behind else by_plan
        return left, min(left, self.units[self.windows] if self.windows < len(self.units) else self.units[0])

    def left(self) -> Tuple[float, float]:
        """(the clip's seconds left, the batch's); -1 when there is nothing to say yet."""
        if self.index < 0 or not self.phase:
            return -1.0, -1.0
        since = self.clock() - self.at
        after = self._after(self.n, self.scale)
        if self.phase == "depth":
            left, running = self._units_left()
            per = self.speed * self.scale
            if self.windows > 0:
                spent = sum(self.units[:self.windows]) + self.units[-1] * max(0, self.windows - len(self.units))
                # the kept speed counts as one more window: a clip's first one runs slower than the rest
                per = (self.depth_s + per * self.units[0]) / (spent + self.units[0])
            now = left * per - min(since, 0.95 * running * per) + after     # overdue: "almost done", not below
        elif self.phase == "2x":
            now = after * (1 - self.part)
        else:
            now = sum(self.steps.values())
        known = [c for c in self.clips if c[0] > 0 and c[1] > 0]
        later = 0.0
        for f, w, h in self.clips[self.index + 1:]:
            if f > 0 and w > 0:
                later += self.cost(f, w, h)
            elif known:                     # not read yet: the mean of the ones that are
                later += sum(self.cost(*c) for c in known) / len(known)
        return max(1.0, now), max(1.0, now) + later

    # ---- what a finished clip taught ---------------------------------------------------------

    def learn(self, depth_s: float, two_x_s: float = 0.0) -> Dict[str, float]:
        """The clip is done: its real speed, half into what was kept. Returns the table to keep."""
        def keep(key, v):
            was = self.rates.pop(key, None)              # put back last: the newest
            self.rates[key] = round(v if was is None else 0.5 * was + 0.5 * v, 4)
        if depth_s > 0:
            keep(self._key(self.w, self.h), depth_s / (sum(self.units) * self.scale))
        if two_x_s > 0:
            keep("2x", two_x_s / (self.n * self.scale))
        return dict(self.rates)


# ---- before a job: the Progress foot's estimate (user, 2026-12-24) -------------------------------

TIPS = {"Depth": "H3 itself, one window after another. It grows with Size, and with Fine or Finest Motion Detail; Spark-Attn "
                 "brings it down.",
        "2x": "2x Upscale's own pass over the finished depth.",
        "Finish": "The joins between windows evened out, the depth's range read, and the map written."}


def price(opts: Dict[str, Any], sizes: List[Any], frames: List[Any], skip: List[Any], picked: int,
          rates: Optional[dict] = None) -> Dict[str, Any]:
    """The list's time, as DepthEstimate.qml reads it (depth_cost.price without the VRAM: H3 streams from RAM and fills
    whatever the card has). The parts are the clicked clip's; with none clicked, the whole list's."""
    eta = Eta(S.normalise(opts), [], rates)

    def one(i):
        m = re.search(r"(\d+)\D+(\d+)", str(sizes[i] if i < len(sizes) else ""))
        try:
            n = int(frames[i] or 0)
        except (TypeError, ValueError):
            n = 0
        return (n, int(m.group(1)), int(m.group(2))) if m and n > 0 else None

    rows = [one(i) for i in range(len(frames)) if not (i < len(skip) and skip[i])]
    known = [c for c in rows if c]
    mine = one(picked) if 0 <= picked < len(frames) else None
    shown = [mine] if mine else known or [TYPICAL]
    parts: Dict[str, float] = {}
    for c in shown:
        for name, s in eta.split(*c):
            parts[name] = parts.get(name, 0.0) + s
    first = shown[0]
    return {"parts": [{"name": k, "seconds": v, "tip": TIPS[k]} for k, v in parts.items()],
            "seconds": sum(parts.values()), "nf": eta._limit(first[0]), "chunks": len(eta._units(eta._limit(first[0]))),
            "rough": not all(eta.knows(w, h) for _n, w, h in shown), "picked": mine is not None,
            "listSeconds": sum(eta.cost(*c) for c in known) + (LOAD if known else 0.0), "listClips": len(rows),
            "listUnknown": len(rows) - len(known), "listFrameTotal": sum(eta._limit(c[0]) for c in known)}
