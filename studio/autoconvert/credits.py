"""credits.py -- a movie's end credits, found before anything is cut (Auto Convert; user, 2026-12-27: "give the option
to keep the end credits 2D at the setup page ... find it before even cutting so it can give an updated time estimate").

    chapter   a chapter mark named for the credits says where they begin (user, 2026-12-27: "it could also literally
              go off the chapter if its in the movie file"): only what follows it is looked at, a short roll counts
              (NAMED_SPAN_S), and the credits start exactly there
    look      without one, the movie's last part (TAIL of it, at least TAIL_MIN_S): one frame every STEP_S, decoded
              and shrunk by NVDEC when the GPU is free
    read      a frame is TEXT when nothing in it but thin bright strokes stands out from one flat background;
              BLANK when nothing stands out at all; else a PICTURE
    spans     stretches of TEXT (blanks between allowed) of MIN_SPAN_S or more. A list, not one start: a scene in the
              middle of the credits or after them is a picture and is still converted

What it leaves alone on purpose: credits over moving pictures, and credits beside a picture -- those have something to
convert. That holds inside a "Credits" chapter too: it often has a scene in it ("End Titles / A Wedding").

Measured 2026-12-27 on 19 films (1080p to 4K HDR, three with a credits chapter): every plain credit roll found, no
other scene taken; credits over artwork (Tears of Steel) only in part.
Reading the shrunk frames is 2-5 ms each on the CPU, 180 of them under a second: starting CUDA in Studio's own process
for that costs more than the work, so only the decode and the shrink are the GPU's. No Qt here.
"""

from __future__ import annotations

import logging
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, List, Optional, Sequence, Tuple

logger = logging.getLogger("studio.autoconvert.credits")

STEP_S = 5.0
TAIL, TAIL_MIN_S = 0.15, 900.0
MIN_SPAN_S, NAMED_SPAN_S = 40.0, 15.0
WIDTH, HEIGHT = 480, 270
TEXT, BLANK, PICTURE = "T", ".", "#"
#: how much brighter than its surroundings a stroke is; how far from the background's level a thing stands out
STROKE, STANDS_OUT = 22, 14
#: the most of the frame that may stand out without being strokes, and the least the strokes cover
MAX_SOLID, MIN_STROKES = 0.03, 0.0015
#: a scene is the credits' when this much of it lies in them and no more than this many seconds don't
INSIDE, OUTSIDE_S = 0.8, 12.0
BATCH, PARALLEL = 6, 3
_NAMED = re.compile(r"\b(end|closing|final)\s+(credits?|titles?)\b|^\W*credits?\W*$", re.I)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0

Span = Tuple[float, float]


def read_frame(grey: Any) -> str:
    """TEXT, BLANK or PICTURE for one grey frame (WIDTH x HEIGHT, 8-bit)."""
    import cv2
    import numpy as np
    f = cv2.GaussianBlur(grey, (3, 3), 0)
    level = int(np.convolve(np.bincount(f.ravel(), minlength=256), np.ones(13), "same").argmax())
    strokes = cv2.morphologyEx(f, cv2.MORPH_TOPHAT, np.ones((11, 11), np.uint8)) > STROKE
    near = cv2.dilate(strokes.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    solid = (np.abs(f.astype(np.int16) - level) > STANDS_OUT) & ~near
    if float(solid.mean()) >= MAX_SOLID:
        return PICTURE
    # a line of text runs along a row: strokes in three or more 8-pixel columns of one 9-pixel band
    bands = strokes.reshape(HEIGHT // 9, 9, WIDTH).any(1).reshape(HEIGHT // 9, WIDTH // 8, 8).any(2)
    if float(strokes.mean()) >= MIN_STROKES and bool((bands.sum(1) >= 3).any()):
        return TEXT
    return BLANK


def spans_of(times: Sequence[float], marks: Sequence[str], duration: float,
             chapter: Optional[float] = None) -> List[Span]:
    """The credits' stretches from the frames as read. One lone PICTURE between two TEXTs is let through.
    `chapter`: where the movie's own credits chapter starts, `times` beginning there."""
    m = list(marks)
    for i in range(1, len(m) - 1):
        if m[i] == PICTURE and m[i - 1] == TEXT and m[i + 1] == TEXT:
            m[i] = TEXT
    least = MIN_SPAN_S if chapter is None else NAMED_SPAN_S
    out: List[Span] = []
    i = 0
    while i < len(m):
        if m[i] != TEXT:
            i += 1
            continue
        k = i
        while k < len(m) and m[k] != PICTURE:
            k += 1
        # a frame is the keyframe before its time, so the change lies before the first frame that shows it
        start = max(0.0, times[i] - STEP_S)
        if chapter is not None and PICTURE not in m[:i]:
            start = chapter                         # the chapter's own start, any black before the first line too
        end = times[k] if k < len(m) else duration
        text = sum(1 for x in m[i:k] if x == TEXT)
        if end - start >= least and text * STEP_S >= least / 2 and text * 2 >= k - i:
            out.append((round(start, 1), round(end, 1)))
        i = k
    return out


def chapter_start(duration: float, chapters: Sequence[Tuple[float, float, str]]) -> Optional[float]:
    """Where the first chapter named for the credits starts, in the movie's second half ("Opening credits" isn't one)."""
    return next((float(s) for s, _e, title in chapters if s > duration / 2 and _NAMED.search(str(title or ""))), None)


def look_from(duration: float) -> float:
    """Where the look starts with no such chapter: the last TAIL of the movie."""
    return duration - min(duration / 2, max(TAIL_MIN_S, TAIL * duration))


def command(path: str, times: Sequence[float], gpu: bool) -> List[str]:
    """One FFmpeg call: the keyframe at each time, shrunk (on the GPU when it decodes), as grey bytes on stdout."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    for t in times:
        cmd += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"] if gpu else ["-threads", "1"]
        cmd += ["-noaccurate_seek", "-ss", f"{max(0.0, t):.3f}", "-i", path]
    shrink = (f"scale_cuda={WIDTH}:{HEIGHT}:format=nv12,hwdownload,format=nv12" if gpu
              else f"scale={WIDTH}:{HEIGHT}:flags=area")
    parts = [f"[{i}:v:0]trim=end_frame=1,{shrink},format=gray,setpts=0[c{i}]" for i in range(len(times))]
    graph = ";".join(parts) + ";" + "".join(f"[c{i}]" for i in range(len(times))) + f"concat=n={len(times)}:v=1:a=0[o]"
    return cmd + ["-filter_complex", graph, "-map", "[o]", "-an", "-sn", "-fps_mode", "passthrough",
                  "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"]


def detect(path: str, duration: float, gpu: bool = False, abort: Any = None,
           run: Callable[..., Any] = subprocess.run,
           chapters: Optional[Sequence[Tuple[float, float, str]]] = None) -> Optional[List[Span]]:
    """The end credits as [(start s, end s)], [] when none were found, None when stopped by `abort`. ValueError when
    the movie's last part can't be read. `gpu`: NVDEC may decode (nothing else of Studio's is using the GPU)."""
    import numpy as np
    if duration <= 0:
        raise ValueError("The movie's length couldn't be read.")
    if chapters is None:
        from core.scenecut.movie_chapters import read_markers
        chapters = read_markers(path)
    named = chapter_start(duration, chapters)
    first = look_from(duration) if named is None else named
    times = [first + STEP_S * k for k in range(int((duration - 1.0 - first) / STEP_S) + 1)]
    batches = [times[k:k + BATCH] for k in range(0, len(times), BATCH)]
    size = WIDTH * HEIGHT

    def stopped() -> bool:
        return abort is not None and abort.is_set()

    def frames(batch: Sequence[float], use_gpu: bool) -> Optional[List[str]]:
        try:
            r = run(command(path, batch, use_gpu), capture_output=True, timeout=120, creationflags=_NO_WINDOW)
        except Exception as e:
            logger.info("Auto Convert: a look for the credits couldn't run (%s): %s", "GPU" if use_gpu else "CPU", e)
            return None
        data = getattr(r, "stdout", b"") or b""
        if len(data) != size * len(batch):
            return None
        return [read_frame(p) for p in np.frombuffer(data, np.uint8).reshape(len(batch), HEIGHT, WIDTH)]

    def one(batch: Sequence[float]) -> List[Tuple[float, str]]:
        for use_gpu in ((True, False) if gpu else (False,)):
            if stopped():
                return []
            got = frames(batch, use_gpu)
            if got is not None:
                return list(zip(batch, got))
        # one bad moment (the very end, a damaged spot) doesn't lose its neighbours
        out = []
        for t in batch:
            got = None if stopped() else frames([t], False)
            if got is not None:
                out.append((t, got[0]))
        return out

    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        read = [row for part in pool.map(one, batches) for row in part]
    if stopped():
        return None
    if len(read) * 2 < len(times):
        raise ValueError("The movie's last part couldn't be read.")
    found = spans_of([t for t, _m in read], [m for _t, m in read], duration, named)
    logger.info("Auto Convert: end credits %s", ", ".join(f"{a:.0f}-{b:.0f} s" for a, b in found) or "not found")
    return found


# ---- the spans as the run's options keep them, and what they cover ---------------------------------------------

def pack(spans: Sequence[Span]) -> List[str]:
    return [f"{a:.1f}-{b:.1f}" for a, b in spans]


def unpack(rows: Sequence[str]) -> List[Span]:
    out: List[Span] = []
    for row in rows:
        try:
            a, b = (float(x) for x in str(row).split("-"))
        except ValueError:
            continue
        if 0 <= a < b:
            out.append((a, b))
    return out


def covered(spans: Sequence[Span], start: float, end: float) -> float:
    """Seconds of [start, end) inside the spans."""
    return sum(max(0.0, min(end, b) - max(start, a)) for a, b in spans)


def is_credits(spans: Sequence[Span], start: float, seconds: float) -> bool:
    """Whether a scene is the credits': nearly all of it lies in them."""
    if seconds <= 0:
        return False
    inside = covered(spans, start, start + seconds)
    return inside >= INSIDE * seconds and seconds - inside <= OUTSIDE_S
