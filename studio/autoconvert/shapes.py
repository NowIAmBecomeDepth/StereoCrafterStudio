"""shapes.py -- the aspect ratios a movie's clips will come out at (Auto Convert, user 2026-11-16).

Scene Cut's Auto Crop (core/scenecut/autocrop.py) cuts each shot to its own picture, so a film whose
picture switches (IMAX sequences at 1.90:1 in a 2.39:1 film, a 4:3 flashback in a 16:9 show) gives clips
of more than one shape -- and each shape wants its own DepthCrafter and Inpainting size. This reads the
movie the way Auto Crop will: one keyframes-only cropdetect pass, the bar sizes many keyframes share, and
each one's shape as the stages class it (studio/resolution_presets.ratio_class). The main shape is the
one most keyframes showed.

FAST (user, 2026-11-16: "make that scan as fast as possible"): the page only needs WHICH shapes the movie has,
not every shot's box (Scene Cut's own Auto Crop still reads every keyframe when it runs). So it samples:
SAMPLES points spread over the film, ONE frame decoded at each (-noaccurate_seek: the keyframe there), in
small batches run side by side, NVDEC when the GPU is free; the same cropdetect and the same bar-size count
as the full pass. The full keyframe pass (autocrop.keyframe_boxes) read the whole file: 7+ minutes on an
89 GB 4K HEVC MKV, Convert waiting all the while.

With Scene Cut's Auto Crop off every clip keeps the movie's frame: one shape, no pass. No Qt here.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from core.scenecut import autocrop
from studio import resolution_presets as RP

logger = logging.getLogger("studio.autoconvert.shapes")

#: points read across the film: a shape on 3 of them counts (MIN_SHOWN), so one shown for ~2.5 % of the film
#: or more is found; a shorter one still gets a size when its clips run (the stage's Auto Size pick)
SAMPLES = 120
MIN_SHOWN = 3
#: frames per FFmpeg call, and calls at once (each input opens its own decoder: small batches, side by side).
#: Measured 2026-11-16 on an 89 GB 4K HEVC MKV, 120 points: GPU 8 x 3 about 10 s (12 x 1: 18 s, 8 x 4: 29 s --
#: NVDEC crowded); CPU 4 x 8 about 31 s. The full keyframe pass it replaces took 898 s, and found the same.
BATCH = 8
PARALLEL = 3
CPU_BATCH = 4
GPU_FROM_PIXELS = 1920 * 1088
CPU_PARALLEL = 8
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def sample_times(duration: float, n: int = SAMPLES) -> List[float]:
    """n points over 2 %..98 % of the film (its first and last moments are titles and black)."""
    if duration <= 0 or n <= 0:
        return []
    if n == 1:
        return [duration / 2]
    return [duration * (0.02 + 0.96 * k / (n - 1)) for k in range(n)]


def batch_command(path: str, times: Sequence[float], gpu: bool) -> List[str]:
    """One FFmpeg call: each time an input of its own, seeking to the keyframe there (no decode to the exact
    time), its one frame through cropdetect -- on the GPU, decoded by NVDEC and brought down as 8-bit (the
    limit is a fraction: the same for 8- and 10-bit)."""
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-nostdin"]
    for t in times:
        if gpu:
            cmd += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
        cmd += ["-noaccurate_seek", "-ss", f"{max(0.0, t):.3f}", "-i", path]
    crop = f"cropdetect=limit={autocrop.LIMIT:.4f}:round=2:reset=1:skip=0"
    pre = "scale_cuda=format=nv12,hwdownload,format=nv12," if gpu else ""
    parts = [f"[{i}:v:0]trim=end_frame=1,{pre}{crop}[c{i}]" for i in range(len(times))]
    graph = ";".join(parts) + ";" + "".join(f"[c{i}]" for i in range(len(times))) + f"concat=n={len(times)}:v=1:a=0[o]"
    return cmd + ["-filter_complex", graph, "-map", "[o]", "-an", "-sn", "-f", "null", "-"]


def sampled_boxes(path: str, frame_w: int, frame_h: int, duration: float, gpu: bool = False, abort=None,
                  n: int = SAMPLES, run: Callable[..., object] = subprocess.run) -> List[autocrop.Box]:
    """The picture box of one frame at each of n points (black frames left out, as the full pass does).
    A batch the GPU can't read is read again on the CPU."""
    times = sample_times(duration, n)
    size, workers = (BATCH, PARALLEL) if gpu else (CPU_BATCH, CPU_PARALLEL)
    batches = [times[k:k + size] for k in range(0, len(times), size)]

    def one(batch: Sequence[float]) -> List[autocrop.Box]:
        if abort is not None and abort.is_set():
            return []
        for use_gpu in ((True, False) if gpu else (False,)):
            try:
                r = run(batch_command(path, batch, use_gpu), capture_output=True, text=True, errors="replace",
                        timeout=120, creationflags=_NO_WINDOW)
            except Exception as e:
                logger.info("Auto Convert: a shape batch couldn't run (%s): %s", "GPU" if use_gpu else "CPU", e)
                continue
            got = autocrop._parse(getattr(r, "stderr", "") or "", frame_w, frame_h)
            if getattr(r, "returncode", 1) == 0 or got:
                return [b for _t, b in got]
            if use_gpu:
                logger.info("Auto Convert: the GPU couldn't read a shape batch of %s; the CPU reads it", path)
        return []

    with ThreadPoolExecutor(max_workers=workers) as pool:
        found = list(pool.map(one, batches))
    return [b for part in found for b in part]


def _duration(path: str) -> float:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW).stdout
        return float(out.strip().splitlines()[0])
    except Exception:
        return 0.0


def length_of(path: str) -> float:
    """The movie's length in seconds; 0 when it can't be read."""
    return _duration(path)


def classify(counted: Sequence[Tuple[autocrop.Box, int]], frame_w: int, frame_h: int,
             sar: float = 1.0) -> List[Tuple[str, int]]:
    """[(shape, keyframes)] from autocrop.bar_size_counts, the most shown first. A box Auto Crop would
    leave whole (within MIN_CUT of the frame on both axes) counts as the frame's own shape."""
    counts: Dict[str, int] = {}
    for (x1, y1, x2, y2), n in counted:
        w, h = x2 - x1, y2 - y1
        if (frame_w - w) < autocrop.MIN_CUT * frame_w and (frame_h - h) < autocrop.MIN_CUT * frame_h:
            w, h = frame_w, frame_h
        shape = RP.ratio_class(w * sar / h) if w > 0 and h > 0 else None
        if shape:
            counts[shape] = counts.get(shape, 0) + int(n)
    return sorted(counts.items(), key=lambda kv: (-kv[1], RP.CUSTOM_RATIOS.index(kv[0])))


def detect(video_path: str, auto_crop: bool = True, abort=None, gpu: bool = False) -> Optional[Dict[str, object]]:
    """{"shapes": [main, other, ...], "counts": {shape: frames}, "frame": the frame's own shape}, or None when
    stopped by `abort`. ValueError when the movie can't be read. `gpu`: NVDEC may decode the samples (nothing
    else of Studio's is using the GPU)."""
    frame_w, frame_h = autocrop.frame_size(video_path)
    if frame_w <= 0 or frame_h <= 0:
        raise ValueError("The movie's picture size couldn't be read.")
    display = RP.video_ratio(video_path) or frame_w / frame_h
    sar = display / (frame_w / frame_h)
    frame_shape = RP.ratio_class(display) or ""
    if not auto_crop:
        return {"shapes": [frame_shape], "counts": {}, "frame": frame_shape}
    duration = _duration(video_path)
    # the GPU only past 1080p: below it the CPU is quicker (measured 2026-11-16: a 1080p H.264 movie 6.2 s on
    # the CPU, 10.1 s on the GPU -- NVDEC's start costs more than it saves; a 4K HEVC one 9.2 s GPU, 30.9 s CPU)
    gpu = gpu and frame_w * frame_h > GPU_FROM_PIXELS
    if duration > 0:
        boxes = sampled_boxes(video_path, frame_w, frame_h, duration, gpu=gpu, abort=abort)
    else:                                   # no duration to spread samples over: the full keyframe pass
        boxes = [b for _t, b in autocrop.keyframe_boxes(video_path, frame_w, frame_h, abort)]
    if abort is not None and abort.is_set():
        return None
    counted = autocrop.bar_size_counts(boxes, MIN_SHOWN, frame_w, frame_h) if boxes else []
    ranked = classify(counted, frame_w, frame_h, sar)
    if not ranked:
        ranked = [(frame_shape, 0)]
    logger.info("Auto Convert: %s has %s (%d frames read, %s).", video_path,
                ", ".join(f"{s} ({n})" for s, n in ranked), len(boxes), "the GPU where it could" if gpu else "CPU")
    return {"shapes": [s for s, _n in ranked], "counts": dict(ranked), "frame": frame_shape}
