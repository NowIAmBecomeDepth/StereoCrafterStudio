"""joins.py -- evens out the depth step where two of H3's windows meet (user, 2026-12-22: "fix the pulse at the window joins").

A new window settles on slightly different contrast: near goes a little nearer and far a little farther, in one step, on the
first frames that are wholly its own (the frames the two windows share agree within 1 %, so they don't show it). Here the
same picture points are followed across the join with optical flow; what their depth does there beyond the shot's own trend
is the step, as a curve over the depth level. It is shared between the frames before the join and those after, the side
with more room taking more, each fading out toward the middle of its window, so the change is spread over many frames instead of a few.

All on the graphics card (user, 2026-12-23: "i only want cpu if it's literally impossible on gpu"): the optical flow, the
depth's scaling, the warps, the curve fits, each frame's range and the correction itself. The runner calls it on the finished
16-bit map, before the encode. Depth here is 0..1. A clip of one window has no joins: it is only read for its range.
"""

from __future__ import annotations

import bisect
import subprocess
import tempfile
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

KNOTS = np.linspace(0.0, 1.0, 11)
WIDE = 640                      # the measuring size
RAMP = (6, 3)                   # frames before / after the first new one in which the step happens
TREND = 7                       # frame pairs on each side that tell the shot's own trend
MOST = 0.08                     # a step past this is the shot, not a join (the largest join seen: 0.04)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def starts(keep: Sequence[bool], windows: int, window: int, context: int) -> List[int]:
    """The first frame of the clip that each window after the first drew without having seen the window before draw it.
    `keep`: the pack's PackedReader.keep (one per packed frame, True for the copy that is written); `context` in latents."""
    k = max(1, (max(22, window) - 5) // 17)
    j = min(max(0, (context - 2) // 5), k - 1)
    return [int(sum(keep[:17 * (k - j) * w + 17 * j + 5])) for w in range(1, windows)]


def device():
    import torch
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


_BEND = np.diff(np.eye(len(KNOTS)), 2, axis=0)


def _fit(level, change) -> np.ndarray:
    """The change (tensors, [n]) as a smooth curve over the level; the points that move by themselves (people, hands) are
    left out."""
    import torch
    k, n = len(KNOTS), len(level)
    x = level.clamp(0, 1) * (k - 1)
    i = x.long().clamp(max=k - 2)
    t = (x - i).float()
    a = torch.zeros((n, k), device=level.device)            # linear between the knots
    a.scatter_(1, i[:, None], (1 - t)[:, None])
    a.scatter_(1, i[:, None] + 1, t[:, None])
    # every depth level counts alike, however much of the picture it fills
    bins = (level.clamp(0, 1) * 10).long().clamp(max=9)
    base = 1.0 / torch.bincount(bins, minlength=10).clamp(min=n / 100).float()[bins]
    total = float(base.sum())
    hold = 0.5 * _BEND.T @ _BEND * total / 10 + 1e-3 * total * np.eye(k) / 10
    w = base
    for _ in range(12):
        aw = a * w[:, None]
        both = torch.cat([aw.T @ a, (aw.T @ change)[:, None]], 1).double().cpu().numpy()
        c = np.linalg.solve(both[:, :k] + hold, both[:, k])
        r = (change - a @ torch.from_numpy(c).to(a)).abs()
        w = base / (1 + (r / (1.5 * r.median() + 5e-4)) ** 2)
    # nearer or farther than anything in view: the nearest level that was, not a guess
    lo, hi = torch.quantile(level, torch.tensor([0.005, 0.995], device=level.device)).tolist()
    return np.interp(np.clip(KNOTS, lo, hi), KNOTS, c)


def _sample(im, fx, fy):
    """[n, c, h, w] read at each point moved by the flow."""
    import torch
    import torch.nn.functional as F
    h, w = im.shape[-2:]
    y, x = torch.meshgrid(torch.arange(h, device=im.device, dtype=torch.float32), torch.arange(w, device=im.device, dtype=torch.float32), indexing="ij")
    grid = torch.stack([(x + fx) / (w - 1) * 2 - 1, (y + fy) / (h - 1) * 2 - 1], -1)
    return F.grid_sample(im, grid, mode="bilinear", padding_mode="border", align_corners=True)


def _blur(sigma: float, device):
    import torch
    import torch.nn.functional as F
    r = int(np.ceil(sigma * 2))
    line = torch.exp(-0.5 * (torch.arange(-r, r + 1, device=device, dtype=torch.float32) / sigma) ** 2)

    def soft(x):
        n, c, h, w = x.shape
        q = min(r, h - 1, w - 1)
        k = line[r - q:r + q + 1]
        k = k / k.sum()
        x = F.pad(x.reshape(n * c, 1, h, w), (q, q, q, q), mode="replicate")
        return F.conv2d(F.conv2d(x, k.view(1, 1, 1, -1)), k.view(1, 1, -1, 1)).reshape(n, c, h, w)
    return soft


def flow(a, b):
    """[n, h, w] grey pictures (0..255) a -> b: the flow [n, 2, h, w], a(p) = b(p + flow). Lucas-Kanade over a pyramid down
    to half size, smoothed at every round. On 48 pairs of a shaky VHS clip it follows as many points there and back as
    OpenCV's DIS (58.4 % / 58.9 %) in 6 ms a pair instead of 14; SEA-RAFT 61 % in 81-101 ms (2026-12-23)."""
    import torch
    import torch.nn.functional as F
    pyr = [(a[:, None], b[:, None])]
    while min(pyr[-1][0].shape[-2:]) >= 32:
        pyr.append(tuple(F.avg_pool2d(x, 2, ceil_mode=True, count_include_pad=False) for x in pyr[-1]))
    window, smooth = _blur(4.0, a.device), _blur(6.0, a.device)
    fl = None
    for p, q in reversed(pyr[1:] or pyr):
        n, _, h, w = p.shape
        fl = p.new_zeros((n, 2, h, w)) if fl is None else F.interpolate(fl, size=(h, w), mode="bilinear", align_corners=False) * 2
        e = F.pad(p, (1, 1, 1, 1), mode="replicate")
        gx, gy = (e[..., 1:-1, 2:] - e[..., 1:-1, :-2]) / 2, (e[..., 2:, 1:-1] - e[..., :-2, 1:-1]) / 2
        xx, xy, yy = window(torch.cat([gx * gx, gx * gy, gy * gy], 1)).split(1, 1)
        xx, yy = xx + 0.5, yy + 0.5                 # nothing to hold on to: stay with the coarser level's answer
        det = xx * yy - xy * xy
        for _ in range(8):
            d = (p - _sample(q, fl[:, 0], fl[:, 1])).clamp(-40, 40)
            ex, ey = window(torch.cat([gx * d, gy * d], 1)).split(1, 1)
            fl = smooth(fl + torch.cat([yy * ex - xy * ey, xx * ey - xy * ex], 1).div(det).clamp(-1.5, 1.5))
    if len(pyr) > 1:
        fl = F.interpolate(fl, size=a.shape[-2:], mode="bilinear", align_corners=False) * 2
    return fl


class _Tracks:
    """The per-frame change of depth along the picture's own motion, as curves. depth(f), grey(f): [h, w] tensors, grey 0..255."""

    def __init__(self, depth: Callable, grey: Callable):
        self.depth, self.grey = depth, grey
        self.flows: Dict[int, tuple] = {}

    def follow(self, frames: Sequence[int]) -> "_Tracks":
        """Every pair's flow, there and back, a few pairs at once."""
        import torch
        frames = list(frames)
        for at in range(0, len(frames), 12):
            some = frames[at:at + 12]
            a, b = (torch.stack([self.grey(f - k) for f in some]) for k in (0, 1))
            there, back = flow(torch.cat([a, b]), torch.cat([b, a])).chunk(2)
            self.flows.update(zip(some, zip(there, back)))
        return self

    def pair(self, f: int) -> Optional[np.ndarray]:
        """Frame f - 1 -> f."""
        import torch
        import torch.nn.functional as F
        g0, g1, d0, d1 = self.grey(f - 1), self.grey(f), self.depth(f - 1), self.depth(f)
        dev, (h, w) = d1.device, d1.shape
        fl, back = self.flows[f]
        y, x = torch.meshgrid(torch.arange(h, device=dev, dtype=torch.float32), torch.arange(w, device=dev, dtype=torch.float32), indexing="ij")
        mx, my = x + fl[0], y + fl[1]
        inside = (mx > 2) & (my > 2) & (mx < w - 3) & (my < h - 3)
        big = lambda d: F.max_pool2d(d[None, None], 5, 1, 2)[0, 0]
        flat = lambda d: big(d) + big(-d) < 0.03
        b0, b1, was, pic, even = _sample(torch.stack([back[0], back[1], d0, g0, flat(d0).float()])[None], fl[:1], fl[1:])[0]
        ok = inside & (torch.hypot(fl[0] + b0, fl[1] + b1) < 1.0) & ((pic - g1).abs() < 12) & flat(d1) & (even > 0.99)
        ok[::2] = False
        if int(ok.sum()) < 0.02 * ok.numel():
            return None
        was = was[ok]
        return _fit(was, d1[ok] - was)


def measure(depth, grey, join: int, first: int, last: int) -> Optional[Tuple[int, np.ndarray]]:
    """(first frame of the ramp, [frames, knots]: how far the step has come at each) or None when it can't be told.
    `first` / `last`: the frames that may be looked at (the neighbouring joins' own ramps kept out)."""
    a, b = max(first + 1, join - RAMP[0]), min(last, join + RAMP[1])
    lo, hi = max(first + 1, a - TREND), min(last, b + TREND)
    tr = _Tracks(depth, grey).follow(range(lo, hi + 1))
    got = {f: tr.pair(f) for f in range(lo, hi + 1)}
    before = [got[f] for f in range(lo, a) if got[f] is not None]
    after = [got[f] for f in range(b + 1, hi + 1) if got[f] is not None]
    if b < join or len(before) + len(after) < 4 or any(got[f] is None for f in range(a, b + 1)):
        return None
    sides = [np.median(s, axis=0) for s in (before, after) if len(s) >= 2]
    trend = np.mean(sides, axis=0) if sides else np.median(before + after, axis=0)
    come = np.cumsum([got[f] - trend for f in range(a, b + 1)], axis=0)
    # each depth level by itself: only what stands clear of the shot's own movement there is the join's (an arm swinging
    # past keeps its depth while the wall behind it is evened out)
    noise = 1.48 * np.median(np.abs(np.array(before + after) - trend), axis=0) * np.sqrt(b - a + 1)
    if len(sides) == 2:                 # the shot moves otherwise after the join than before: the trend is unsure too
        noise = np.hypot(noise, 0.5 * np.abs(sides[0] - sides[1]) * (b - a + 1))
    end = np.abs(come[-1])
    trust = np.clip(1 - (noise / np.maximum(end, 1e-9)) ** 2, 0, 1) * (end <= MOST)
    if not (trust * end > 0.001).any():
        return None
    return a, come * trust


class Even:
    """The whole clip's correction: `at(f)` is the curve added to frame f."""

    def __init__(self, frames: int):
        self.n = frames
        self.steps: List[Tuple[int, np.ndarray, int, int]] = []     # ramp's first frame, its curves, room before / after
        self.missed: List[int] = []
        self.codes: List[Tuple[int, int]] = []      # each frame's lowest and highest 16-bit code, uncorrected

    def room(self, joins: List[int], i: int) -> Tuple[int, int]:
        """The frames join i may look at: its neighbours' own ramps kept out."""
        return (joins[i - 1] + RAMP[1] if i else 0), (joins[i + 1] - RAMP[0] if i + 1 < len(joins) else self.n - 1)

    def take(self, joins: List[int], found: list) -> None:
        """`found`: measure()'s answer for each join."""
        for i, (j, got) in enumerate(zip(joins, found)):
            if got is None:
                self.missed.append(j)
                continue
            a, come = got
            # it fades until the middle between two joins, where the neighbour's begins
            left = a - (joins[i - 1] + a) // 2 if i else a
            right = (joins[i + 1] + j) // 2 - (a + len(come)) if i + 1 < len(joins) else self.n - (a + len(come))
            self.steps.append((a, come, max(1, left), max(1, right)))

    def at(self, f: int) -> Optional[np.ndarray]:
        c = np.zeros(len(KNOTS))
        ease = lambda t: 0.5 - 0.5 * np.cos(np.pi * min(1.0, max(0.0, t)))
        # a join's curve has faded out by the middle to its neighbours: only the nearest ones count (a movie has over a thousand)
        k = bisect.bisect_right(self.steps, f, key=lambda s: s[0])
        for a, come, left, right in self.steps[max(0, k - 2):k + 2]:
            step, end, mine = come[-1], a + len(come), left / (left + right)
            if f < a:
                c += mine * step * ease(1 - (a - f) / left)
            elif f < end:
                c += mine * step - come[f - a]
            else:
                c -= (1 - mine) * step * ease(1 - (f - end + 1) / right)
        return c if np.abs(c).max() > 1e-5 else None

    def table(self, f: int) -> Optional[np.ndarray]:
        """The 65536 values frame f's 16-bit codes become, None: as they are. Never falls: near stays nearer than far."""
        c = self.at(f)
        if c is None:
            return None
        y = np.maximum.accumulate(np.clip(KNOTS + c, 0, 1))
        return (np.interp(np.arange(65536) / 65535.0, KNOTS, y) * 65535.0 + 0.5).astype(np.uint16)

    def apply(self, codes, first: int):
        """[n, h, w] int32 codes from frame `first` on, corrected, on their own device."""
        import torch
        for i in range(len(codes)):
            t = self.table(first + i)
            if t is not None:
                codes[i] = torch.from_numpy(t.astype(np.int32)).to(codes.device)[codes[i].long()]
        return codes

    def ranges(self) -> Tuple[List[float], List[float]]:
        """Each frame's lowest and highest depth after the correction (0..1)."""
        out = ([], [])
        for f, pair in enumerate(self.codes):
            t = self.table(f)
            for o, v in zip(out, pair):
                o.append(float(np.float32(v if t is None else t[v]) / np.float32(65535.0)))
        return out


def upload(data: bytes, h: int, w: int, device):
    """gray16le frames -> [n, h, w] int32 codes on the device."""
    import torch
    x = torch.from_numpy(np.frombuffer(data, np.int16).reshape(-1, h, w).copy())
    return x.to(device).int() & 0xFFFF


class Halted(Exception):
    """`stopped` said so while the joins were being worked out."""


def _pipe(args: List[str], err) -> subprocess.Popen:
    # passthrough: frames are counted, never re-timed
    return subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", *args, "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err, creationflags=NO_WINDOW)


def _said(proc: subprocess.Popen, err) -> str:
    """What ffmpeg wrote before it stopped sending, for the error."""
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        pass
    err.seek(0)
    text = " ".join(err.read().decode("utf-8", "replace").split())
    return f" (ffmpeg: {text[:200]}{' ... ' + text[-200:] if len(text) > 400 else text[200:]})" if text else ""


def even_out(raw: str, clip: str, frames: int, width: int, height: int, joins: List[int],
             progress: Callable[[int], None] = lambda frame: None, stopped: Callable[[], bool] = lambda: False) -> Even:
    """The correction for the finished depth `raw` of `clip`, and every frame's range, in one reading (user, 2026-12-23: 118
    joins, 10 minutes and not a word). progress(the frame up to which it's done)."""
    import torch
    import torch.nn.functional as F
    joins = sorted({j for j in joins if 1 < j < frames - 1})
    even, dev = Even(frames), device()
    w = min(WIDE, width) // 2 * 2
    h = max(2, round(height * w / width / 2) * 2)
    around = [(max(0, j - RAMP[0] - TREND - 1), min(frames - 1, j + RAMP[1] + TREND)) for j in joins]
    want = {f for a, b in around for f in range(a, b + 1)}
    size = width * height * 2
    errs = [tempfile.TemporaryFile() for _ in range(2)]
    procs = [_pipe(["-i", raw, "-pix_fmt", "gray16le"], errs[0])]
    last = max(want, default=-1)
    if joins:
        # every frame comes, the ones between the joins are dropped here: a select= naming each join fails past 100 of them in
        # ffmpeg 8.0.2 and later (a tester's 45-minute episode, 465 joins, 2026-12-24), and this is no slower
        # the card decodes the clip where it can (ffmpeg goes back to the processor by itself where it can't)
        procs.append(_pipe([*(["-hwaccel", "cuda"] if dev.type == "cuda" else []), "-i", clip, "-an", "-sn", "-vf",
                            f"scale={w}:{h}:flags=area", "-frames:v", str(last + 1), "-pix_fmt", "gray"], errs[1]))
    held: Dict[int, tuple] = {}
    found: list = []

    try:
        with torch.inference_mode():
            for at in range(0, frames, 8):
                if stopped():
                    raise Halted()
                n = min(8, frames - at)
                data = procs[0].stdout.read(size * n)
                if len(data) != size * n:
                    raise RuntimeError(f"the depth ended early, in frame {at + len(data) // size} of {frames}{_said(procs[0], errs[0])}")
                codes = upload(data, height, width, dev)
                lo, hi = torch.aminmax(codes.flatten(1), dim=1)
                even.codes += list(zip(lo.tolist(), hi.tolist()))
                mine = [f for f in range(at, at + n) if f in want]
                pics = {}
                for f in range(at, min(at + n, last + 1)):
                    g = procs[1].stdout.read(w * h)
                    if len(g) != w * h:
                        raise RuntimeError(f"frame {f} of the clip could not be read{_said(procs[1], errs[1])}")
                    if f in want:
                        pics[f] = g
                if mine:
                    small = codes[[f - at for f in mine]].float()[:, None] / 65535.0
                    if (h, w) != (height, width):
                        small = F.interpolate(small, size=(h, w), mode="bilinear", antialias=True, align_corners=False)
                    for f, d in zip(mine, small[:, 0]):
                        held[f] = (d.clone(), torch.frombuffer(bytearray(pics[f]), dtype=torch.uint8).view(h, w).to(dev).float())
                while len(found) < len(joins) and around[len(found)][1] < at + n:
                    if stopped():
                        raise Halted()
                    i = len(found)
                    found.append(measure(lambda f: held[f][0], lambda f: held[f][1], joins[i], *even.room(joins, i)))
                    keep = around[i + 1][0] if i + 1 < len(joins) else frames
                    for k in [k for k in held if k < keep]:
                        del held[k]
                progress(at + n)
        even.take(joins, found)
        return even
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
            p.stdout.close()
            p.wait()
        for e in errs:
            e.close()
