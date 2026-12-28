"""frames.py -- the most watchable frame of a movie or a scene, for Cinema mode's backdrop (user, 2026-11-16:
"the random frames it picks for the background is lame ... a closeup of nothing or an unflattering shot or
something in motion").

Candidates are spread over 10 %..90 % of the video; each is scored on
  sharpness   variance of the Laplacian (motion blur and soft focus score low)
  exposure    mean luma near the middle, few crushed / clipped pixels
  contrast    luma spread
  colour      Hasler-Suesstrunk colourfulness
  spread      share of a 6x4 grid with real detail (a close-up of nothing has detail in one spot)
  stillness   small change to the frame 3 frames later (camera moves and fast action score low)
  face        a bonus for a face of a good size (2-25 % of the frame), none for one filling it
Each measure is ranked among the candidates (0..1) and weighted; a murky or blown-out frame never wins.
ranked() reads with OpenCV on the CPU; ranked_gpu() decodes the candidates with NVDEC through FFmpeg (the
setup page's movie, user 2026-11-16: nothing is running then) and falls back to ranked() when it can't. The
controller runs either on a worker, once a video. Prototype: prototypes/autoconvert_mode/frame_score.py.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence

logger = logging.getLogger("studio.autoconvert.frames")

WEIGHTS = {"sharp": 1.4, "expo": 1.0, "contrast": 0.8, "colour": 0.7, "spread": 1.2, "still": 1.0, "face": 0.8}
#: candidates: a scene's few seconds need fewer than a whole movie
SCENE_CANDIDATES = 10
MOVIE_CANDIDATES = 14
STILL_GAP = 3                                   # frames between a candidate and its stillness partner
#: how many of the best the "Don't like this frame?" strip offers (user, 2026-11-16)
CHOICES = 6
#: bumped whenever the scoring or the candidates change: frames saved under another version are forgotten
#: (user, 2026-11-16: "make it forget the frames it already picked up before the change")
VERSION = 2                                     # 2: equal measures share their rank


def stamp(path: str) -> str:
    """The file as it is now (size and modification time): a frame chosen for another file of the same name
    -- re-encoded, replaced -- is forgotten. "" when it can't be read."""
    try:
        st = os.stat(path)
    except OSError:
        return ""
    return f"{st.st_size}:{int(st.st_mtime)}"
_cascade = None


def _faces():
    global _cascade
    if _cascade is None:
        import cv2
        _cascade = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml"))
    return _cascade


def _small(frame, height: int = 360):
    import cv2
    return cv2.resize(frame, (max(1, int(frame.shape[1] * height / frame.shape[0])), height), interpolation=cv2.INTER_AREA)


def measures(frame, later=None) -> Dict[str, float]:
    """The raw measures of one BGR frame (and the frame STILL_GAP later, for stillness)."""
    import cv2
    import numpy as np
    s = _small(frame)
    g = cv2.cvtColor(s, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    clipped = float(((g < 0.03) | (g > 0.97)).mean())
    b, gr, r = [c.astype(np.float32) for c in cv2.split(s)]
    rg, yb = r - gr, 0.5 * (r + gr) - b
    edges = cv2.Canny((g * 255).astype(np.uint8), 60, 140)
    hh, ww = edges.shape
    cells = [edges[y * hh // 4:(y + 1) * hh // 4, x * ww // 6:(x + 1) * ww // 6].mean() for y in range(4) for x in range(6)]
    still = 0.0
    if later is not None:
        g2 = cv2.cvtColor(_small(later), cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
        if g2.shape == g.shape:
            still = -float(np.abs(g2 - g).mean())
    face = 0.0
    try:
        for (_x, _y, w, h) in _faces().detectMultiScale((g * 255).astype(np.uint8), 1.15, 5, minSize=(24, 24)):
            a = w * h / float(hh * ww)
            face = max(face, 1.0 if 0.02 <= a <= 0.25 else 0.3 if a < 0.02 else 0.0)
    except Exception:
        logger.debug("face detection unavailable", exc_info=True)
    return {"sharp": float(cv2.Laplacian(g, cv2.CV_32F).var()),
            "expo": float(1 - abs(float(g.mean()) - 0.45) * 2 - clipped * 2),
            "contrast": float(g.std()),
            "colour": float(np.sqrt(rg.std() ** 2 + yb.std() ** 2) + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2)),
            "spread": float(np.mean([c > 6 for c in cells])),
            "still": still, "face": face}


def _rank(values: Sequence[float]) -> List[float]:
    """Each value's place among them, 0..1; equal values share their places' mean (a run of identical frames
    must not outrank a better one by where they sit in the video)."""
    idx = sorted(range(len(values)), key=lambda i: values[i])
    out = [0.0] * len(values)
    top = max(1, len(values) - 1)
    k = 0
    while k < len(idx):
        j = k
        while j + 1 < len(idx) and values[idx[j + 1]] == values[idx[k]]:
            j += 1
        for m in range(k, j + 1):
            out[idx[m]] = (k + j) / 2 / top
        k = j + 1
    return out


def order(scored: Sequence[Dict[str, float]]) -> List[int]:
    """The candidates' indexes, best first (each measures()' dict); murky or blown-out ones always last."""
    if not scored:
        return []
    ranks = {k: _rank([m[k] for m in scored]) for k in WEIGHTS if k != "face"}
    scores = []
    for j, m in enumerate(scored):
        score = sum(WEIGHTS[k] * ranks[k][j] for k in ranks) + WEIGHTS["face"] * m["face"]
        if m["expo"] < 0.1:                     # murky or blown out: never first
            score -= 3
        scores.append(score)
    return sorted(range(len(scored)), key=lambda j: (-scores[j], j))


def pick(scored: Sequence[Dict[str, float]]) -> int:
    """The index of the best candidate among `scored`; -1 for none."""
    best = order(scored)
    return best[0] if best else -1


def candidates(total: int, n: int) -> List[int]:
    """n frame numbers spread over 10 %..90 % of `total` frames (fewer for a very short video)."""
    if total <= 0:
        return []
    n = max(1, min(n, total))
    if n == 1:
        return [total // 2]
    return sorted({min(total - 1, int(total * (0.1 + 0.8 * k / (n - 1)))) for k in range(n)})


def best_frame(path: str, n: int = SCENE_CANDIDATES, stop: Optional[threading.Event] = None,
               open_fn: Optional[Callable[[str], object]] = None) -> int:
    """The frame number of `path`'s most watchable frame, -1 when it can't be read (or `stop` was set)."""
    got = ranked(path, n, stop, open_fn)
    return got[0] if got else -1


# ---- the GPU's way: NVDEC through FFmpeg ----------------------------------------------------------------------

#: candidates decoded per FFmpeg call: each input opens its own NVDEC decoder and frame pool. Up to 1080p all
#: in one call (each call pays FFmpeg's CUDA start, ~1.5 s: measured 2026-11-16 on a 1080p H.264 movie, 14
#: frames 2.0 s in one call, 2.3 s in fives -- the CPU took 1.6 s); bigger pictures (a 4K HEVC pool is a
#: few hundred MB) GPU_BATCH a call
GPU_BATCH = 5
GPU_ONE_CALL_PIXELS = 1920 * 1080
GPU_HEIGHT = 360                                # the size measures() scores at anyway
GPU_TIMEOUT_S = 90
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def _probe(path: str, run: Callable[..., Any]) -> Optional[Dict[str, float]]:
    """{width, height, fps, frames} of the first video stream, from one ffprobe call; None when unreadable."""
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
           "stream=width,height,avg_frame_rate,r_frame_rate,nb_frames,duration:format=duration", "-of", "json", path]
    try:
        r = run(cmd, capture_output=True, timeout=30, creationflags=_NO_WINDOW)
        data = json.loads((r.stdout or b"{}").decode("utf-8", "replace") if isinstance(r.stdout, bytes) else r.stdout or "{}")
    except Exception:
        return None
    s = (data.get("streams") or [{}])[0]
    try:
        w, h = int(s.get("width") or 0), int(s.get("height") or 0)
        num, _, den = str(s.get("avg_frame_rate") or s.get("r_frame_rate") or "0/1").partition("/")
        fps = float(num) / float(den or 1) if float(den or 1) else 0.0
        frames = int(s.get("nb_frames") or 0)
        if frames <= 0:
            dur = float(s.get("duration") or (data.get("format") or {}).get("duration") or 0)
            frames = int(dur * fps)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if w <= 0 or h <= 0 or fps <= 0 or frames <= 0:
        return None
    return {"width": w, "height": h, "fps": fps, "frames": frames}


def gpu_command(path: str, times: Sequence[float], width: int, height: int, per: int = STILL_GAP + 1) -> List[str]:
    """One FFmpeg call: each time an input of its own (NVDEC, seeking from the keyframe before it), its first
    `per` frames scaled on the GPU to width x height, all joined in order, raw BGR on stdout."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    for t in times:
        cmd += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-ss", f"{max(0.0, t):.3f}", "-i", path]
    parts = [f"[{i}:v:0]trim=end_frame={per},setpts=PTS-STARTPTS,scale_cuda={width}:{height}:format=nv12,"
             f"hwdownload,format=nv12[v{i}]" for i in range(len(times))]
    joined = "".join(f"[v{i}]" for i in range(len(times)))
    graph = ";".join(parts) + f";{joined}concat=n={len(times)}:v=1:a=0,format=bgr24[out]"
    return cmd + ["-filter_complex", graph, "-map", "[out]", "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"]


def ranked_gpu(path: str, n: int = MOVIE_CANDIDATES, stop: Optional[threading.Event] = None,
               run: Callable[..., Any] = subprocess.run, fallback: Optional[Callable[..., List[int]]] = None) -> List[int]:
    """ranked() with the candidates decoded on the GPU (NVDEC + scale_cuda, GPU_BATCH a call). Anything that
    goes wrong -- no NVIDIA GPU, a codec NVDEC can't take, a short read -- falls back to ranked() on the CPU."""
    import numpy as np
    fallback = fallback or ranked
    info = _probe(path, run)
    if info is None:
        return fallback(path, n, stop)
    width = max(2, int(round(info["width"] * GPU_HEIGHT / info["height"] / 2)) * 2)
    per = STILL_GAP + 1
    size = width * GPU_HEIGHT * 3
    chosen = candidates(info["frames"], n)
    batch_size = len(chosen) if info["width"] * info["height"] <= GPU_ONE_CALL_PIXELS else GPU_BATCH
    frames_at, scored = [], []
    try:
        for k in range(0, len(chosen), max(1, batch_size)):
            if stop is not None and stop.is_set():
                return []
            batch = chosen[k:k + max(1, batch_size)]
            r = run(gpu_command(path, [f / info["fps"] for f in batch], width, GPU_HEIGHT, per),
                    capture_output=True, timeout=GPU_TIMEOUT_S, creationflags=_NO_WINDOW)
            data = r.stdout or b""
            if getattr(r, "returncode", 1) != 0 or len(data) != size * per * len(batch):
                logger.info("Auto Convert: the GPU couldn't read %s (%s); the CPU picks its frame instead", path,
                            (getattr(r, "stderr", b"") or b"")[-300:].decode("utf-8", "replace").strip() or
                            f"{len(data)} bytes for {len(batch)} frames")
                return fallback(path, n, stop)
            pics = np.frombuffer(data, np.uint8).reshape(len(batch) * per, GPU_HEIGHT, width, 3)
            for j, f in enumerate(batch):
                frames_at.append(f)
                scored.append(measures(pics[j * per], pics[j * per + per - 1]))
    except Exception:
        logger.info("Auto Convert: the GPU couldn't read %s; the CPU picks its frame instead", path, exc_info=True)
        return fallback(path, n, stop)
    return [frames_at[j] for j in order(scored)]


def ranked(path: str, n: int = SCENE_CANDIDATES, stop: Optional[threading.Event] = None,
           open_fn: Optional[Callable[[str], object]] = None) -> List[int]:
    """`path`'s candidate frame numbers, the most watchable first; [] when it can't be read (or `stop`)."""
    import cv2
    cap = (open_fn or cv2.VideoCapture)(path)
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        frames, scored = [], []
        for i in candidates(total, n):
            if stop is not None and stop.is_set():
                return []
            cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            ok, f = cap.read()
            if not ok or f is None:
                continue
            later = None
            for _ in range(STILL_GAP):          # read on, cheaper than a second seek
                ok2, nxt = cap.read()
                if ok2:
                    later = nxt
            frames.append(i)
            scored.append(measures(f, later))
        return [frames[j] for j in order(scored)]
    except Exception:
        logger.warning("Auto Convert: no frame picked for %s", path, exc_info=True)
        return []
    finally:
        try:
            cap.release()
        except Exception:
            pass
