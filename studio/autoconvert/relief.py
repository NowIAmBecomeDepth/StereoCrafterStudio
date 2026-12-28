"""The Convergence and Depth popups' picture (user, 2026-11-16 mockup; built 2026-11-17: "the convergence slider
animation", then "a similar thing but for the depth slider", then "have the convergence and depth strength be
connected"): the backdrop's frame lifted into 3D by its own depth, seen at an angle, as deep as the Depth setting
says, with a glass SCREEN plane where Convergence puts it -- what is in front of the plane comes out at you, what is
behind it sits behind the screen. Both popups show the same thing; each moves its own setting and keeps the other's.

Worked out ONCE a frame, on a worker (`build`): the frame's depth from Video Depth Anything Small (the GPU only
while nothing else holds it), then the frame drawn at each of DEPTH_LEVELS -- stretched about its average depth,
one fit for all, so it deepens in place -- as two pictures the popups' shader reads: `depths[i]` (the frame as
seen, alpha = covered) and `levels[i]` (each pixel's depth, 0 far .. 1 near: the convergence at which it sits on
the screen), with the plane's corners at that depth for every convergence (0..1 in 0.01s) in `quads[i]`. The
popups blend the two levels either side of the depth; moving either slider changes only the shader's inputs --
no Python, no new picture.

Convergence as Splatting has it: the depth level that sits at the screen. 0: the farthest depth at the screen
(everything comes out); 1: the nearest (everything behind). Average / Peak / Hybrid are this frame's mean depth,
its near end (95th percentile) and between: a guide to where the modes put the screen, not the run's own
estimate (that reads each scene's frames through U2NETP).

The look is the mockup's relief.py (its GIF): yaw -38, pitch 14; here with a flatter perspective, the deepest
level's box (and so the plane's whole travel at every depth) fitted inside the picture, the points on steep depth
steps left out (no curtains), and every point's square written far to near in one pass (the mockup's per-corner
passes let the far wall show through).
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

#: the popup picture, drawn at 2x (shown 360 x 200)
OW, OH = 720, 400
#: the frame's width as points (its height follows the shape)
GW = 900
YAW, PITCH = math.radians(-38), math.radians(14)
CAM = 4000.0                            # far back: the plane's travel stays near one size, the picture big
DEPTH_SPAN = GW * 0.55
#: drawn at SS x the picture, then brought down
SS = 2
#: each point a SPLAT x SPLAT square of the 2x picture: wide enough that a slope turned away shows no grid
SPLAT = 4
#: a depth step steeper than this (of 0..1 a point) leaves its points out: no curtain between near and far
STEP_CUT = 0.012
#: the deepest level's box is fitted inside the picture this far clear of its edges (0..1 of it)
MARGIN = 0.03
#: the frame is drawn at these depths (Auto Convert's disparity, plan.MAX_DISPARITY at most); the popups blend
#: the two either side of the Depth setting
DEPTH_LEVELS = (1, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50)
#: the disparity DEPTH_SPAN stands for: the span at another is DEPTH_SPAN x d / this
DEPTH_REF = 30.0
#: the plane's corners at these convergences (0, 0.01 .. 1)
STEPS = 101
#: the Gamma slider's picture (user, 2026-11-19): the frame at the Depth in hand drawn at each of these gammas,
#: the two either side of the slider blended -- plan.GAMMA_RANGE's ends, a quarter apart
GAMMA_LEVELS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5)


@dataclass
class Relief:
    #: at each of DEPTH_LEVELS: the frame as seen, (OH, OW, 4) uint8 RGBA (straight alpha)
    depths: List[object] = field(default_factory=list)
    #: ...each pixel's depth, (OH, OW) uint8: 0 far .. 255 near
    levels: List[object] = field(default_factory=list)
    #: ...the SCREEN plane's corners: STEPS x 4 corners x (x, y), 0..1 of the picture
    quads: List[List[float]] = field(default_factory=list)
    average: float = 0.5
    peak: float = 0.5
    #: the depth gamma it's drawn at (Splatting's 1 - (1 - depth)^gamma), and the frame and its depth to draw it
    #: again at another (CPU only: the depth was the GPU's part)
    gamma: float = 1.0
    source: Optional[Tuple[object, object]] = None


def apply_gamma(lv, gamma: float):
    """Splatting's depth gamma on levels 0 far .. 1 near: above 1 the back gets more of the range, below 1 the front."""
    g = float(gamma or 1.0)
    return lv if abs(g - 1.0) < 1e-6 else 1.0 - np.power(np.clip(1.0 - lv, 0.0, 1.0), g)


def _view(x, y, z):
    """Scene points (x, y centred, z: DEPTH_SPAN / 2 the turn's centre, bigger farther) seen at the angle: (x, y)
    before fitting to the picture, and their view depth (bigger is farther)."""
    cy, sy, cp, sp = math.cos(YAW), math.sin(YAW), math.cos(PITCH), math.sin(PITCH)
    zc = z - DEPTH_SPAN / 2
    x1 = x * cy + zc * sy
    z1 = -x * sy + zc * cy
    y1 = y * cp - z1 * sp
    z2 = y * sp + z1 * cp
    f = CAM / (CAM + z2)
    return x1 * f, y1 * f, z2


def _corners(gh: int):
    m = 9.0
    return [(-GW / 2 - m, -gh / 2 - m), (GW / 2 + m, -gh / 2 - m), (GW / 2 + m, gh / 2 + m), (-GW / 2 - m, gh / 2 + m)]


def _fit(gh: int, zs) -> Tuple[float, float, float]:
    """(scale, x, y) that puts the frame's box at every depth of `zs` inside the picture, MARGIN clear."""
    xs, ys = [], []
    for zp in zs:
        for cx, cy in _corners(gh):
            vx, vy, _ = _view(cx, cy, zp)
            xs.append(vx)
            ys.append(vy)
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    sc = min(OW * (1 - 2 * MARGIN) / w, OH * (1 - 2 * MARGIN) / h)
    return sc, OW / 2 - sc * (max(xs) + min(xs)) / 2, OH / 2 - sc * (max(ys) + min(ys)) / 2


def _project(x, y, z, fit):
    """Scene points -> picture pixels (x, y) and their view depth."""
    vx, vy, z2 = _view(x, y, z)
    sc, ox, oy = fit
    return ox + vx * sc, oy + vy * sc, z2


def depth_z(lv, d: float, average: float):
    """Scene z of depth levels `lv` (0 far .. 1 near) at disparity `d`: stretched about the frame's average depth,
    which stays at the turn's centre, so the picture deepens in place -- near comes out, far goes back. The plane
    at convergence c sits at depth_z(c, d, average): a pixel is in front of it exactly when its level is above c,
    at every depth."""
    return DEPTH_SPAN / 2 + (average - lv) * DEPTH_SPAN * d / DEPTH_REF


def plane_quads(gh: int, d: float, average: float, fit) -> List[float]:
    """The SCREEN plane's four corners (top-left, top-right, bottom-right, bottom-left), 0..1 of the picture, at
    disparity `d`, for each of STEPS convergences: STEPS * 8 numbers."""
    # every corner of every step at once (2026-11-19: the per-point Python loop, ~400 projections a picture,
    # crawled while the window was busy -- the Gamma slider's nine pictures took tens of seconds)
    zp = depth_z(np.arange(STEPS, dtype=np.float64) / (STEPS - 1), d, average)[:, None]       # (STEPS, 1)
    cs = np.array(_corners(gh), dtype=np.float64)                                            # (4, 2)
    cx = np.broadcast_to(cs[None, :, 0], (STEPS, 4))
    cy = np.broadcast_to(cs[None, :, 1], (STEPS, 4))
    sc, ox, oy = fit
    cyaw, syaw, cp, sp = math.cos(YAW), math.sin(YAW), math.cos(PITCH), math.sin(PITCH)
    zc = zp - DEPTH_SPAN / 2
    x1 = cx * cyaw + zc * syaw
    z1 = -cx * syaw + zc * cyaw
    y1 = cy * cp - z1 * sp
    z2 = cy * sp + z1 * cp
    f = CAM / (CAM + z2)
    px, py = ox + x1 * f * sc, oy + y1 * f * sc
    xy = np.stack([np.round(px / OW, 5), np.round(py / OH, 5)], axis=-1)                     # (STEPS, 4, 2)
    return [float(v) for v in xy.reshape(-1)]


def normalise(depth: np.ndarray) -> np.ndarray:
    """Raw depth (bigger is nearer) -> 0 far .. 1 near, the 1st..99th percentiles stretched."""
    d = depth.astype(np.float32)
    lo, hi = np.percentile(d, 1), np.percentile(d, 99)
    if hi - lo < 1e-6:
        return np.full_like(d, 0.5)
    return np.clip((d - lo) / (hi - lo), 0.0, 1.0)


def _draw(cols: np.ndarray, X: np.ndarray, Y: np.ndarray, lv: np.ndarray, z: np.ndarray, fit):
    """The points (colours, centred x / y, depth level, scene z) seen at the angle -> (RGBA, level), OH x OW.
    Drawn at SS x and brought down; every point's SPLAT square written far to near in ONE pass (a corner at a
    time, a far point's later corner overwrote a near point's earlier one: the sky showed through faces)."""
    import cv2

    W2, H2 = OW * SS, OH * SS
    px, py, pz = _project(X, Y, z, fit)
    order = np.argsort(-pz, kind="stable")               # far first: the near ones are written last and win
    xi = np.clip((px[order] * SS).astype(np.int32), 0, W2 - SPLAT)
    yi = np.clip((py[order] * SS).astype(np.int32), 0, H2 - SPLAT)
    color = np.zeros((H2, W2, 3), np.uint8)
    hit = np.zeros((H2, W2), np.uint8)
    level = np.zeros((H2, W2), np.float32)
    off = np.array([dy * W2 + dx for dy in range(SPLAT) for dx in range(SPLAT)], np.int64)
    idx = ((yi.astype(np.int64) * W2 + xi)[:, None] + off[None, :]).ravel()
    color.reshape(-1, 3)[idx] = np.repeat(cols[order], len(off), axis=0)
    level.reshape(-1)[idx] = np.repeat(lv[order], len(off))
    hit.reshape(-1)[idx] = 255
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))   # what the steps of a slope leave open
    closed = cv2.morphologyEx(hit, cv2.MORPH_CLOSE, k)
    gaps = (closed > 0) & (hit == 0)
    if gaps.any():
        color[gaps] = cv2.dilate(color, k)[gaps]
        level[gaps] = cv2.erode(np.where(hit > 0, level, 1.0).astype(np.float32), k)[gaps]   # the farther side
    small = lambda arr: cv2.resize(arr, (OW, OH), interpolation=cv2.INTER_AREA)
    rgba = np.ascontiguousarray(np.dstack([small(color), small(closed)]))
    level = np.ascontiguousarray((np.clip(cv2.resize(level, (OW, OH), interpolation=cv2.INTER_NEAREST), 0, 1)
                                  * 255 + 0.5).astype(np.uint8))
    return rgba, level


def _kernel_offsets():
    """The (dy, dx) of _draw's 9 x 9 ellipse (cv2.getStructuringElement's own)."""
    import cv2
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    return [(int(y) - 4, int(x) - 4) for y, x in zip(*np.nonzero(k))]


def _shift_reduce(t, offsets, op, pad):
    """Max or min of `t` ([C, H, W]) over the kernel's offsets, outside the picture as `pad` (cv2.dilate /
    erode with the morphology default border: it never wins)."""
    import torch
    _c, h, w = t.shape
    p = torch.nn.functional.pad(t[None], (4, 4, 4, 4), value=float(pad))[0]
    out = None
    for dy, dx in offsets:
        s = p[:, 4 + dy:4 + dy + h, 4 + dx:4 + dx + w]
        out = s.clone() if out is None else (torch.maximum(out, s) if op == "max" else torch.minimum(out, s))
    return out


def _draw_gpu(cols, X, Y, lv, z, fit, device):
    """_draw on the GPU (user, 2026-11-19: the CPU drawing made the Gamma slider stutter): the same points on the
    same pixels (placed in numpy, as _draw places them), each pixel the nearest point's -- the one _draw's far-to-near
    pass writes last, ties to the later point -- then the same hole-closing and the same 2 x downscale. ~0.2 s a
    picture on the CPU, milliseconds here."""
    import torch

    W2, H2 = OW * SS, OH * SS
    px, py, pz = _project(X, Y, z, fit)
    pz_t = torch.as_tensor(np.ascontiguousarray(pz), device=device)
    order = torch.sort(-pz_t, stable=True).indices            # far first, as _draw's argsort
    n = order.numel()
    rank = torch.empty(n, dtype=torch.int64, device=device)
    rank[order] = torch.arange(n, device=device)              # each point's place in the pass: later wins
    xi = torch.clamp(torch.as_tensor(np.ascontiguousarray(px), device=device).mul(SS).to(torch.int32), 0, W2 - SPLAT)
    yi = torch.clamp(torch.as_tensor(np.ascontiguousarray(py), device=device).mul(SS).to(torch.int32), 0, H2 - SPLAT)
    base = yi.to(torch.int64) * W2 + xi.to(torch.int64)
    off = torch.tensor([dy * W2 + dx for dy in range(SPLAT) for dx in range(SPLAT)], dtype=torch.int64, device=device)
    pix = (base[:, None] + off[None, :]).reshape(-1)
    win = torch.full((H2 * W2,), -1, dtype=torch.int64, device=device)
    win.scatter_reduce_(0, pix, rank[:, None].expand(-1, off.numel()).reshape(-1), reduce="amax")
    hit = win >= 0
    who = order[win.clamp(min=0)]                              # the winning point
    cols_t = torch.as_tensor(np.ascontiguousarray(cols), device=device)
    lv_t = torch.as_tensor(np.ascontiguousarray(lv, dtype=np.float32), device=device)
    color = torch.where(hit[:, None], cols_t[who], torch.zeros((), dtype=torch.uint8, device=device))
    color = color.reshape(H2, W2, 3).permute(2, 0, 1).contiguous()                    # [3, H, W] uint8
    level = torch.where(hit, lv_t[who], torch.zeros((), device=device)).reshape(1, H2, W2)
    hit8 = (hit.to(torch.uint8) * 255).reshape(1, H2, W2)
    offs = _kernel_offsets()
    closed = _shift_reduce(_shift_reduce(hit8, offs, "max", 0), offs, "min", 255)   # MORPH_CLOSE
    gaps = (closed[0] > 0) & (hit8[0] == 0)
    if bool(gaps.any()):
        color = torch.where(gaps[None], _shift_reduce(color, offs, "max", 0), color)
        far = torch.where(hit8 > 0, level, torch.ones((), device=device))
        level = torch.where(gaps[None], _shift_reduce(far, offs, "min", 1.0e30), level)

    def area(t8):                                              # cv2 INTER_AREA at exactly 1/2: (a+b+c+d+2) >> 2
        s = t8.to(torch.int32)
        s = s[:, 0::2, 0::2] + s[:, 0::2, 1::2] + s[:, 1::2, 0::2] + s[:, 1::2, 1::2]
        return ((s + 2) >> 2).to(torch.uint8)

    rgba = torch.cat([area(color), area(closed)], 0).permute(1, 2, 0).contiguous().cpu().numpy()
    small = level[0, 0::2, 0::2]                               # INTER_NEAREST at 1/2
    level8 = (small.clamp(0, 1) * 255 + 0.5).to(torch.uint8).cpu().numpy()
    return np.ascontiguousarray(rgba), np.ascontiguousarray(level8)


def gpu_device():
    """CUDA for the drawing when torch has it, else None (the CPU drawing)."""
    try:
        import torch
        return torch.device("cuda") if torch.cuda.is_available() else None
    except Exception:
        return None


def render(rgb: np.ndarray, depth01: np.ndarray, depth_levels=DEPTH_LEVELS, gamma: float = 1.0,
           gammas=None, fit_top: Optional[float] = None, device=None) -> Relief:
    """The frame (H, W, 3 uint8 RGB) and its depth (any size, 0 far .. 1 near) -> the popups' pictures at each
    of `depth_levels`, the depth through `gamma` first. The points on a steep depth step are left out, so a near
    subject stands clear of what is behind it instead of trailing a dotted curtain to it. `gammas`: instead, the
    frame at depth_levels[0] once for each of these gammas (the Gamma slider's picture); `fit_top`: the depth the
    picture is fitted for (the deepest level's, so these sit exactly as the Depth pictures do). `device`: draw on
    that GPU (_draw_gpu), None on the CPU (_draw); a GPU drawing that fails falls back to the CPU."""
    import cv2

    gh = max(2, int(round(GW * rgb.shape[0] / rgb.shape[1])))
    img = cv2.resize(rgb, (GW, gh), interpolation=cv2.INTER_AREA)
    dep = cv2.resize(depth01.astype(np.float32), (GW, gh), interpolation=cv2.INTER_AREA)
    average = float(dep.mean())
    peak = float(np.percentile(dep, 95))
    dep = cv2.GaussianBlur(dep, (0, 0), 1.2)
    gx = cv2.Sobel(dep, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    gy = cv2.Sobel(dep, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    keep = (np.hypot(gx, gy) < STEP_CUT).ravel()

    ys, xs = np.mgrid[0:gh, 0:GW].astype(np.float32)
    X, Y = (xs - GW / 2).ravel()[keep], (ys - gh / 2).ravel()[keep]
    raw = dep.ravel()[keep]
    cols = img.reshape(-1, 3)[keep]
    top = float(fit_top) if fit_top else max(depth_levels)

    def one(g: float, d: float, out: Relief) -> None:
        lv = apply_gamma(raw, g)
        av = float(apply_gamma(dep, g).mean())
        fit = _fit(gh, [depth_z(0.0, top, av), depth_z(1.0, top, av)])   # the deepest one fits: all do
        rgba = level = None
        if device is not None:
            try:
                rgba, level = _draw_gpu(cols, X, Y, lv, depth_z(lv, d, av), fit, device)
            except Exception:
                logger.warning("The 3D picture couldn't be drawn on the GPU; drawing it on the CPU", exc_info=True)
        if rgba is None:
            rgba, level = _draw(cols, X, Y, lv, depth_z(lv, d, av), fit)
        out.depths.append(rgba)
        out.levels.append(level)
        out.quads.append(plane_quads(gh, d, av, fit))

    g0 = float(gamma or 1.0)
    out = Relief(average=round(float(apply_gamma(dep, g0).mean()), 3),
                 peak=round(float(np.percentile(apply_gamma(dep, g0), 95)), 3), gamma=g0, source=(rgb, depth01))
    if gammas:
        for g in gammas:
            one(float(g), float(depth_levels[0]), out)
    else:
        for d in depth_levels:
            one(g0, float(d), out)
    return out


def read_frame(path: str, frame_no: int, height: int = 540) -> Optional[np.ndarray]:
    """One frame of a video, RGB, `height` high (-1: 40 % in, as the backdrop's own fallback)."""
    import cv2

    cap = cv2.VideoCapture(path)
    try:
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if frame_no < 0 and n > 1:
            frame_no = int(n * 0.4)
        if frame_no >= 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, min(frame_no, max(0, n - 1)) if n > 0 else frame_no)
        ok, frame = cap.read()
    finally:
        cap.release()
    if not ok or frame is None:
        return None
    h, w = frame.shape[:2]
    frame = cv2.resize(frame, (max(2, int(round(w * height / h))), height), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


def vda_depth(rgb: np.ndarray, use_gpu: bool = True) -> np.ndarray:
    """The frame's depth (raw, bigger is nearer) from Video Depth Anything Small, the model let go after.
    Raises core.vda.model.ModelsMissing when Small isn't in the models folder."""
    import torch  # noqa: F401  (before anything that may pull decord in: see the torch import order note)
    from core.vda import model as vda

    device = torch.device("cuda" if use_gpu and torch.cuda.is_available() else "cpu")
    m = vda.load("Small", mode="offline", device=device)
    try:
        depth = vda.run_offline(m, rgb[None], 518, use_amp=device.type == "cuda")
        return np.asarray(depth[0], np.float32)
    finally:
        vda.release(m)
        if device.type == "cuda":
            torch.cuda.empty_cache()


# ---- black bars (user, 2026-11-17: "remove any black bars ... so they don't show up as black warped blobs") ----

#: a row / column is bar when this share of it is under BAR_LUMA (0..255); a bar may hold rows only BAR_LOOSE dark
#: (burned-in subtitles) as long as a fully dark row lies further in
BAR_LUMA, BAR_SHARE, BAR_LOOSE = 28, 0.97, 0.5
#: the two bars of a pair (top / bottom, left / right) within this share of the picture of each other -- a dark sky
#: at the top alone is picture, not a letterbox
BAR_EVEN = 0.04
#: never more than this share of the frame taken off a side; a frame dark all over stays whole
BAR_MAX = 0.4


def _bar_run(share: np.ndarray) -> int:
    """How deep the bar at the start of `share` (each row's dark share) goes: the rows from the edge that are at
    least BAR_LOOSE dark, up to the last fully dark (BAR_SHARE) one among them."""
    off = np.flatnonzero(share < BAR_LOOSE)
    run = int(off[0]) if off.size else int(share.size)
    strict = np.flatnonzero(share[:run] >= BAR_SHARE)
    return int(strict[-1]) + 1 if strict.size else 0


def bar_edges(rgb: np.ndarray) -> Tuple[int, int, int, int]:
    """(top, bottom, left, right): how many rows / columns of black bar each side of the frame has, 0 where there
    is none. A side's bar counts only with a bar of about its size on the other side (letterbox, pillarbox)."""
    grey = rgb[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    dark = grey < BAR_LUMA
    h, w = grey.shape
    rows, cols = dark.mean(axis=1), dark.mean(axis=0)
    out = []
    for a, b, size in ((_bar_run(rows), _bar_run(rows[::-1]), h), (_bar_run(cols), _bar_run(cols[::-1]), w)):
        if a >= size or max(a, b) > BAR_MAX * size or abs(a - b) > max(2, BAR_EVEN * size) or min(a, b) < 2:
            a = b = 0                            # all dark, too much, one-sided or none: no bars on this axis
        out += [a, b]
    return out[0], out[1], out[2], out[3]


def crop_bars(rgb: np.ndarray) -> np.ndarray:
    """The frame without its black bars (a little more taken so no dark edge row is left), else as it is."""
    top, bottom, left, right = bar_edges(rgb)
    if not (top or bottom or left or right):
        return rgb
    pad = lambda n: n + 2 if n else 0               # noqa: E731 -- the soft row where bar meets picture
    h, w = rgb.shape[:2]
    return np.ascontiguousarray(rgb[pad(top):h - pad(bottom), pad(left):w - pad(right)])


def build(path: str, frame_no: int, depth_fn: Callable[[np.ndarray], np.ndarray] = vda_depth,
          read_fn: Callable[[str, int], Optional[np.ndarray]] = read_frame) -> Tuple[Optional[Relief], str]:
    """The popup's picture for `path`'s frame: (Relief, "") or (None, why not). The frame's black bars come off
    first: drawn in 3D they were warped black blobs (user, 2026-11-17)."""
    rgb = read_fn(path, frame_no)
    if rgb is None:
        return None, "The frame couldn't be read."
    rgb = crop_bars(rgb)
    try:
        depth = depth_fn(rgb)
    except Exception as e:                       # ModelsMissing among them: say it, the popup shows the words
        if type(e).__name__ == "ModelsMissing":
            return None, "Needs Video Depth Anything Small: get it in Settings > Studio > Models."
        logger.warning("Auto Convert: no depth for the Convergence picture of %s", path, exc_info=True)
        return None, "The frame's depth couldn't be worked out."
    # drawn on the GPU too when the depth was (it's only asked for while the GPU is free): 2026-11-19
    device = gpu_device() if depth_fn is vda_depth else None
    return render(rgb, normalise(depth), device=device), ""


# ---- to QML: the pictures through an image provider ("image://relief/<id>/depth/<i>" and ".../level/<i>") ------

_published: dict = {}
_next_id = [0]


def publish(r: Relief) -> str:
    """Keeps `r`'s pictures for the provider under a new id (only the latest three: a frame's are ~16 MB; the
    Depth pictures, the Gamma slider's, and the one replacing either)."""
    _next_id[0] += 1
    pid = f"r{_next_id[0]}"
    _published[pid] = r
    for old in sorted(_published, key=lambda k: int(k[1:]))[:-3]:
        _published.pop(old, None)
    return pid


def provider():
    from PySide6.QtGui import QImage
    from PySide6.QtQuick import QQuickImageProvider

    class ReliefProvider(QQuickImageProvider):
        def __init__(self):
            super().__init__(QQuickImageProvider.ImageType.Image)

        def requestImage(self, image_id, size, requested_size):  # noqa: N802 (Qt API)
            pid, _, part = str(image_id).partition("/")
            r = _published.get(pid)
            if r is None:
                img = QImage(2, 2, QImage.Format.Format_RGBA8888)
                img.fill(0)
            else:
                # "<id>/depth/<i>": the frame at DEPTH_LEVELS[i] (straight alpha: the shader multiplies it in);
                # "<id>/level/<i>": each pixel's depth there
                kind, _, i = part.partition("/")
                n = int(i) if i.isdigit() else -1
                if kind == "level" and 0 <= n < len(r.levels):
                    a = r.levels[n]
                    img = QImage(a.data, a.shape[1], a.shape[0], a.shape[1], QImage.Format.Format_Grayscale8).copy()
                elif kind == "depth" and 0 <= n < len(r.depths):
                    a = r.depths[n]
                    img = QImage(a.data, a.shape[1], a.shape[0], 4 * a.shape[1], QImage.Format.Format_RGBA8888).copy()
                else:
                    img = QImage(2, 2, QImage.Format.Format_RGBA8888)
                    img.fill(0)
            if size is not None:
                size.setWidth(img.width())
                size.setHeight(img.height())
            return img

    return ReliefProvider()
