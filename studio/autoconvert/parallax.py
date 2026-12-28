"""parallax.py -- the setup page's frames in 3D (user, 2026-12-14: "fancify" idea 1, depth parallax): each frame of the
backdrop's slideshow gets its depth from Video Depth Anything Small, once, and the page's shader (parallax.frag)
shifts every pixel by its depth as the pointer moves and the frame sways -- the near things more, the far ones hardly
at all, so the still frame reads as a 3D scene before anything is converted.

Worked out on a worker while Cinema mode shows the movie and nothing else holds the GPU (the controller asks only
then, as for the Convergence picture), the model loaded once for all of a movie's frames. Each depth is kept as an
8-bit PNG (near = white) in Studio's settings folder under autoconvert_depth/, named for the movie as it is on disk
(frames.stamp) and the frame, so a frame is worked out once. The same full frame the backdrop shows (clip_thumbs'
grab, no bars cropped), so the depth lines up with it.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np

logger = logging.getLogger(__name__)

#: the frame the depth is read from: VDA works at 518 anyway, and a soft depth shifts cleaner
HEIGHT = 540


def folder() -> Path:
    from studio import settings_store
    return Path(settings_store.CONFIG_DIR) / "autoconvert_depth"


def depth_path(path: str, frame_no: int) -> Path:
    from studio.autoconvert.frames import stamp
    key = hashlib.sha1(f"{os.path.normcase(os.path.abspath(path))}|{stamp(path)}".encode("utf-8")).hexdigest()[:16]
    return folder() / f"{key}_{int(frame_no)}.png"


def known(path: str, frames: Sequence[int]) -> Dict[int, str]:
    """{frame: its depth PNG} for the frames already worked out."""
    out: Dict[int, str] = {}
    for f in frames:
        p = depth_path(path, f)
        if p.is_file():
            out[int(f)] = str(p).replace("\\", "/")
    return out


def _vda_batch(rgbs: List[np.ndarray]) -> List[np.ndarray]:
    """VDA Small's depth (raw, bigger is nearer) for each frame, the model loaded once and let go after."""
    import torch  # noqa: F401  (before anything that may pull decord in: the torch import order note)
    from core.vda import model as vda
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    m = vda.load("Small", mode="offline", device=device)
    try:
        return [np.asarray(vda.run_offline(m, rgb[None], 518, use_amp=device.type == "cuda")[0], np.float32)
                for rgb in rgbs]
    finally:
        vda.release(m)
        if device.type == "cuda":
            torch.cuda.empty_cache()


def build(path: str, frames: Sequence[int], stop: Optional[threading.Event] = None,
          depth_fn: Callable[[List[np.ndarray]], List[np.ndarray]] = _vda_batch,
          read_fn: Optional[Callable[[str, int, int], Optional[np.ndarray]]] = None) -> Dict[int, str]:
    """The depth PNG of each of `frames` not made yet; {frame: PNG} for all that are there after. Only on a CUDA
    GPU (the real VDA run): on the CPU six frames would hold the Convergence picture's lock for minutes, for a
    nicety -- the page then shows the frames flat."""
    import cv2
    if depth_fn is _vda_batch:
        import torch
        if not torch.cuda.is_available():
            return known(path, frames)
    from studio.autoconvert import relief
    read_fn = read_fn or relief.read_frame
    todo = [int(f) for f in frames if not depth_path(path, f).is_file()]
    rgbs, which = [], []
    for f in todo:
        if stop is not None and stop.is_set():
            return known(path, frames)
        rgb = read_fn(path, f, HEIGHT)
        if rgb is not None:
            rgbs.append(rgb)
            which.append(f)
    if rgbs:
        depths = depth_fn(rgbs)
        folder().mkdir(parents=True, exist_ok=True)
        for f, rgb, d in zip(which, rgbs, depths):
            d01 = relief.normalise(np.asarray(d, np.float32))
            d01 = cv2.resize(d01, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
            # a soft depth: steps between near and far stretch instead of tearing when shifted
            d01 = cv2.GaussianBlur(d01, (0, 0), 2.5)
            out = depth_path(path, f)
            tmp = out.with_suffix(".part.png")
            cv2.imwrite(str(tmp), np.clip(d01 * 255.0 + 0.5, 0, 255).astype(np.uint8))
            os.replace(tmp, out)
    return known(path, frames)


# ---- each frame's colour (user, 2026-12-14: "fancify" idea 2, the glass picks up the frame's colour) ----------------

def main_colour(rgb: np.ndarray) -> str:
    """A frame's main colour as "#rrggbb": the mean of its vivid pixels (saturation and brightness both past a
    quarter), weighted by how vivid; a grey frame's plain mean. Lifted toward a glow: never near black."""
    import cv2
    small = cv2.resize(rgb, (64, max(2, int(64 * rgb.shape[0] / max(1, rgb.shape[1])))), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV).reshape(-1, 3).astype(np.float32) / np.array([180.0, 255.0, 255.0])
    px = small.reshape(-1, 3).astype(np.float32)
    w = hsv[:, 1] * hsv[:, 2] * ((hsv[:, 1] > 0.25) & (hsv[:, 2] > 0.25))
    c = (px * w[:, None]).sum(0) / w.sum() if w.sum() > 1e-3 else px.mean(0)
    h, s, v = cv2.cvtColor(np.clip(c, 0, 255).astype(np.uint8)[None, None], cv2.COLOR_RGB2HSV)[0, 0]
    s, v = min(255, int(s * 1.15) + 10), max(150, int(v))          # a glow: a little more colour, never dark
    r, g, b2 = cv2.cvtColor(np.array([[[h, s, v]]], np.uint8), cv2.COLOR_HSV2RGB)[0, 0]
    return f"#{int(r):02x}{int(g):02x}{int(b2):02x}"


def colours(path: str, frames: Sequence[int], stop: Optional[threading.Event] = None,
            read_fn: Optional[Callable[[str, int, int], Optional[np.ndarray]]] = None) -> Dict[int, str]:
    """{frame: its main colour} for the frames that can be read (no GPU: a small frame each)."""
    from studio.autoconvert import relief
    read_fn = read_fn or relief.read_frame
    out: Dict[int, str] = {}
    for f in frames:
        if stop is not None and stop.is_set():
            break
        rgb = read_fn(path, int(f), 90)
        if rgb is not None:
            out[int(f)] = main_colour(rgb)
    return out
