"""clip_thumbs.py -- a small still of a clip, for lists (Merging's Upcoming Jobs).

``image://clipthumb/<url-encoded path>``: one frame from 40% into the clip (past
a black lead-in), scaled to THUMB_HEIGHT (72 px: the row's 36-px box at up to
200%), cached by path and modification time.
QML asks with ``asynchronous: true``, so Qt calls requestImage on its own
loader thread: nothing here runs on the UI thread, and a list is only ever
asked for its thumbnails when its rows are made -- not per frame of a job.

2026-12-31 (user: "my clip lists seem really slow to load"): OpenCV decoded every frame from the keyframe on, one still at a
time -- 1.1 s for a 1080p 10-bit source clip. ffmpeg takes the same frame now, on the graphics card (0.3 s; 0.12 s each three
at a time) while no job runs, on the processor during one. A list's next rows are read ahead, and the small stills are kept
in config/thumbs, so they are there at once the next time.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import subprocess
import threading
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import unquote

from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickImageProvider

logger = logging.getLogger("studio.clip_thumbs")

THUMB_HEIGHT = 72
#: How far into the clip the still is taken (a fade-in's first frames are black).
POSITION = 0.4
CACHE_SIZE = 400
#: Stills up to this height come through ffmpeg and are kept on disk; taller ones (Cinema mode's) are exact, by OpenCV.
SMALL = 360
#: ...at most this many on disk (about 5 KB each); the oldest go first.
KEEP_ON_DISK = 8000
#: Rows read ahead of the one asked for, and how many at once.
AHEAD, AT_ONCE = 8, 3
#: Set by the app: is a job running? Then the graphics card is left alone and nothing is read ahead.
busy: Callable[[], bool] = lambda: False
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
#: codecs the graphics card decodes; for others its start-up time would be lost
_GPU_CODECS = {"hevc", "hvc1", "hev1", "h264", "avc1", "x264", "av01", "vp09", "vp90"}

_gpu_fails = 0

_order: Dict[str, Tuple[List[str], int]] = {}
_order_lock = threading.Lock()


def note_order(paths: List[str]) -> None:
    """A list's rows, in order: asking for one still reads the next ones ahead."""
    paths = list(paths)
    with _order_lock:
        if len(_order) > 20000:
            _order.clear()
        for i, p in enumerate(paths):
            _order[os.path.normcase(os.path.abspath(p))] = (paths, i)


def _next_rows(path: str) -> List[str]:
    with _order_lock:
        paths, i = _order.get(os.path.normcase(os.path.abspath(path)), ([], 0))
    return paths[i + 1:i + 1 + AHEAD]


def _blank() -> QImage:
    image = QImage(2, 1, QImage.Format.Format_ARGB32)
    image.fill(0)
    return image


def holes_panel(path: str, w: int, h: int) -> Optional[Tuple[int, int, int, int]]:
    """(x, y, width, height) of a splat's warped frame with its holes, or None for a clip that isn't a splat
    (user, 2026-12-10: "always show the real frames with splat holes section"). Every layout has it at the bottom
    right (core/splatting/render_processor): _splatted2 [mask | right warp]; _splatted4 [left | depth] over
    [mask | right warp]; _splatted2D [L mask | L warp] over [R mask | R warp] -- the right eye's warp."""
    from studio.clip_queue import splat_panels
    across, down = splat_panels(path)
    if (across, down) == (1, 1):
        return None
    pw, ph = w // across, h // down
    return (across - 1) * pw, (down - 1) * ph, pw, ph


def _grab_cv2(path: str, height: int, frame_no: int = -1, part: str = "whole") -> Optional[QImage]:
    """cv2 seeks to the frame (decoding from the keyframe before it, at full
    size -- there is no smaller decode) and scales it down. Measured against
    ffmpeg decoding only that keyframe, scaled in the decoder (2026-09-27,
    1080p): 120 vs 111 ms a clip, the process start eating the saving -- so
    not worth a process per row."""
    import cv2
    cap = cv2.VideoCapture(path)
    try:
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if frame_no >= 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, min(frame_no, max(0, n - 1)) if n > 0 else frame_no)
        elif n > 1:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * POSITION))
        ok, frame = cap.read()
        if not ok and n > 1:                  # some files seek badly: take the first frame
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
    finally:
        cap.release()
    if not ok or frame is None:
        return None
    panel = holes_panel(path, frame.shape[1], frame.shape[0]) if part in ("whole", "right") else None
    if panel is not None:                         # a splat: its warped frame with the holes, whatever was asked
        x, y, pw, ph = panel
        frame = frame[y:y + ph, x:x + pw]
    elif part in ("left", "right"):               # one eye of a side-by-side
        half = frame.shape[1] // 2
        frame = frame[:, :half] if part == "left" else frame[:, half:2 * half]
    h, w = frame.shape[:2]
    width = max(1, int(round(w * height / float(h))))
    frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
    frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    return QImage(frame.data, width, height, 3 * width, QImage.Format.Format_RGB888).copy()


def _grab_ffmpeg(path: str, height: int, part: str) -> Optional[QImage]:
    """The still 40% in through ffmpeg, cropped and scaled by it; None when anything about it is off (OpenCV then)."""
    import cv2
    cap = cv2.VideoCapture(path)
    try:
        n, fps = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0), float(cap.get(cv2.CAP_PROP_FPS) or 0)
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        cc = int(cap.get(cv2.CAP_PROP_FOURCC) or 0)
    finally:
        cap.release()
    if n < 2 or fps <= 0 or w < 2 or h < 2:
        return None
    x, y, cw, ch = 0, 0, w, h
    panel = holes_panel(path, w, h) if part in ("whole", "right") else None
    if panel is not None:
        x, y, cw, ch = panel
    elif part in ("left", "right"):
        cw = w // 2
        x = 0 if part == "left" else cw
    width = max(1, int(round(cw * height / float(ch))))
    codec = "".join(chr((cc >> 8 * i) & 255) for i in range(4)).lower()

    def run(gpu: bool) -> Optional[bytes]:
        r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-threads", "1" if gpu else "2",
                            *(["-hwaccel", "cuda"] if gpu else []),
                            "-ss", f"{int(n * POSITION) / fps:.6f}", "-i", path, "-an", "-sn", "-frames:v", "1",
                            "-vf", f"crop={cw}:{ch}:{x}:{y}:exact=1,scale={width}:{height}:flags=area", "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-"], stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
                           creationflags=_NO_WINDOW)
        return r.stdout if len(r.stdout) == 3 * width * height else None

    global _gpu_fails
    gpu = codec in _GPU_CODECS and _gpu_fails < 3 and not busy()
    data = run(gpu)
    if data is None and gpu:                    # no NVIDIA card (ffmpeg gives up then), or one that won't take this clip
        data = run(False)
        _gpu_fails += data is not None          # three of those: not tried again until the next start
    if data is None:
        return None
    return QImage(data, width, height, 3 * width, QImage.Format.Format_RGB888).copy()


def grab(path: str, height: int = THUMB_HEIGHT, frame_no: int = -1, part: str = "whole") -> Optional[QImage]:
    """One frame of `path` (`frame_no`, or 40% in), `height` tall -- the whole frame, or the
    "left" / "right" half of a side-by-side -- or None when it cannot be read."""
    try:
        return _grab_cv2(path, height, frame_no, part)
    except Exception:
        logger.debug("No thumbnail for %s", path, exc_info=True)
        return None


class ClipThumbProvider(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        # one decode at a time: QML asks for many at once (a carousel, a list) and OpenCV readers opened in
        # parallel came back empty now and then (seen 2026-11-16 in Auto Convert's finished scenes)
        self._decode = threading.Lock()
        self._ahead: Dict[tuple, Future] = {}               # read ahead, waiting or being read
        self._pool: Optional[ThreadPoolExecutor] = None
        self._cache: "OrderedDict[tuple, QImage]" = OrderedDict()
        self._last: "OrderedDict[str, QImage]" = OrderedDict()   # by path, whatever its time
        self._lock = threading.Lock()

    @staticmethod
    def _kept_file(path: str, height: int, part: str) -> str:
        """Where the still is kept on disk: by the file's name, size and time, so a clip moved to finished/ has it too."""
        from studio import clip_facts, settings_store
        name = hashlib.sha1(f"1|{clip_facts.file_key(path)}|{height}|{part}".encode("utf-8", "replace")).hexdigest()[:24]
        return os.path.join(str(settings_store.CONFIG_DIR), "thumbs", name + ".jpg")

    def _make(self, path: str, height: int, frame_no: int, part: str) -> Optional[QImage]:
        """The still: from disk, else through ffmpeg (kept then), else by OpenCV."""
        if frame_no < 0 and height <= SMALL:
            try:
                kept = self._kept_file(path, height, part)
                image = QImage(kept)
                if not image.isNull():
                    return image
                image = _grab_ffmpeg(path, height, part)
                if image is not None:
                    self._keep(image, kept)
                    return image
            except Exception:
                logger.debug("No still through ffmpeg for %s", path, exc_info=True)
        with self._decode:
            return grab(path, height, frame_no, part)

    _tidied = False

    def _keep(self, image: QImage, kept: str) -> None:
        folder = os.path.dirname(kept)
        os.makedirs(folder, exist_ok=True)
        tmp = f"{kept}.{threading.get_ident()}.tmp"
        if image.save(tmp, "JPG", 90):
            os.replace(tmp, kept)
        if not self._tidied:                        # once a session
            self._tidied = True
            files = sorted((e for e in os.scandir(folder) if e.is_file()), key=lambda e: e.stat().st_mtime)
            for e in files[:max(0, len(files) - KEEP_ON_DISK)]:
                os.remove(e.path)

    def _put(self, key: tuple, image: Optional[QImage]) -> None:
        if image is not None:
            with self._lock:
                self._cache[key] = image
                while len(self._cache) > CACHE_SIZE:
                    self._cache.popitem(last=False)

    def _read_ahead(self, path: str) -> None:
        """The list's next rows, a few at a time, while no job runs."""
        if busy():
            return
        for p in _next_rows(path):
            try:
                key = (os.path.normcase(os.path.abspath(p)), os.path.getmtime(p), THUMB_HEIGHT, -1, "whole")
            except OSError:
                continue

            def work(p=p, key=key):
                try:
                    self._put(key, self._make(p, THUMB_HEIGHT, -1, "whole"))
                finally:
                    with self._lock:
                        self._ahead.pop(key, None)
            with self._lock:
                if key in self._cache or key in self._ahead or len(self._ahead) >= AHEAD:
                    continue
                if self._pool is None:
                    self._pool = ThreadPoolExecutor(AT_ONCE, thread_name_prefix="clip-stills")
                self._ahead[key] = self._pool.submit(work)

    def requestImage(self, image_id, size, requested_size):  # noqa: N802 (Qt API)
        # ``h<height>/<path>``: a taller frame than the list's (Auto Convert's Cinema mode fills the
        # window with one, user 2026-11-16); cached apart from the small ones. ``h<height>/f<frame>/<path>``:
        # that frame rather than the one 40 % in (Cinema mode's picked frame, user 2026-11-16)
        # ``h<height>/right/<path>``: only the right half (a splatted clip's warped eye -- its left half is
        # mostly black; Liquid Glass's folder faces, user 2026-12-07)
        image_id, height, frame_no, part = str(image_id), THUMB_HEIGHT, -1, "whole"
        m = re.match(r"h(\d{2,4})/", image_id)
        if m:
            height = max(16, min(2160, int(m.group(1))))
            image_id = image_id[m.end():]
            f = re.match(r"f(\d{1,9})/", image_id)
            if f:
                frame_no = int(f.group(1))
                image_id = image_id[f.end():]
            if image_id.startswith("right/"):
                part = "right"
                image_id = image_id[len("right/"):]
        path = unquote(image_id)
        asked = (os.path.normcase(os.path.abspath(path)), height, frame_no, part)
        # A clip the batch has moved to finished/ is read there, and one gone
        # altogether keeps the picture it had (audit 2026-09-28, minor: its
        # row turned blank when it was made again).
        if not os.path.exists(path):
            moved = os.path.join(os.path.dirname(path), "finished", os.path.basename(path))
            if os.path.isfile(moved):
                path = moved
        try:
            key = (os.path.normcase(os.path.abspath(path)), os.path.getmtime(path), height, frame_no, part)
        except OSError:
            key = None
        image = None
        if key is not None:
            with self._lock:
                image = self._cache.get(key)
                if image is not None:
                    self._cache.move_to_end(key)
                ahead = self._ahead.get(key)
                if ahead is not None and ahead.cancel():        # not begun: read here, now
                    self._ahead.pop(key, None)
                    ahead = None
            if (height, frame_no, part) == (THUMB_HEIGHT, -1, "whole"):
                self._read_ahead(path)
            if image is None and ahead is not None:
                try:
                    ahead.result(timeout=30)
                except Exception:
                    logger.debug("Reading %s ahead failed", path, exc_info=True)
                with self._lock:
                    image = self._cache.get(key)
            if image is None:
                image = self._make(path, height, frame_no, part)
                self._put(key, image)
        with self._lock:
            if image is not None:
                self._last[asked] = image
                self._last.move_to_end(asked)
                while len(self._last) > CACHE_SIZE:
                    self._last.popitem(last=False)
            else:
                image = self._last.get(asked)
        if image is None:
            image = _blank()
        if size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image


EDGE_HEIGHT = 324      # Fill Edges' tiles: up to 420 px wide (the size slider), sharp at 150%


class EdgeThumbProvider(QQuickImageProvider):
    """``image://edgethumb/<frame>/<whole|left|right>[/<version>]/<url-encoded path>``: one eye of a merged
    clip at the frame given (-1: 40% in), for Fill Edges' grid (user, 2026-10-14: see which
    clips have the dark strip). Cached by path, modification time, frame and half."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._cache: "OrderedDict[tuple, QImage]" = OrderedDict()
        self._lock = threading.Lock()

    def requestImage(self, image_id, size, requested_size):  # noqa: N802 (Qt API)
        image = None
        try:
            # the version (the file's mtime) is only there so a rewritten clip gets a new URL:
            # Qt caches stills by URL (bug sweep 2026-10-14); the cache here keys on the mtime itself
            # ``h<height>/...``: taller than the grid's (Draw Fill Line's window, user 2026-12-03)
            image_id, height = str(image_id), EDGE_HEIGHT
            hm = re.match(r"h(\d{2,4})/", image_id)
            if hm:
                height = max(16, min(2160, int(hm.group(1))))
                image_id = image_id[hm.end():]
            frame_s, part, rest = image_id.split("/", 2)
            ver, _sep, tail = rest.partition("/")
            enc = tail if _sep and ver.isdigit() else rest
            path = unquote(enc)
            key = (os.path.normcase(os.path.abspath(path)), os.path.getmtime(path), int(frame_s), part, height)
        except (ValueError, OSError):
            key = None
        if key is not None:
            with self._lock:
                image = self._cache.get(key)
            if image is None:
                image = grab(path, key[4], key[2], key[3])
                if image is not None:
                    with self._lock:
                        self._cache[key] = image
                        while len(self._cache) > CACHE_SIZE // 4:
                            self._cache.popitem(last=False)
        if image is None:
            image = _blank()
        if size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image
