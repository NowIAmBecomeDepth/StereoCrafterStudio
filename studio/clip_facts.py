"""clip_facts.py -- a clip's frame count and size from its header, read once for every list (user, 2026-12-31: "my clip
lists seem really slow to load especially when theres a lot of clips").

Each stage's list opened every clip twice (the count, then the size), and DepthCrafter, VDA, DVD, H3 and Splatting each did
it again for the same clips, at every start. One reading now, shared by all of them and kept in config/clip_facts.json.
The key is the file's name, size and time, not its folder: a clip moved into finished/ is still known.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import zlib
from typing import Dict, Optional, Tuple

logger = logging.getLogger("studio.clip_facts")

#: frames, width, height, pixel aspect (width / height)
Facts = Tuple[int, int, int, float]
NOTHING: Facts = (0, 0, 0, 1.0)
KEEP = 20000

_lock = threading.Lock()
_reading = [threading.Lock() for _ in range(16)]        # two lists after the same clip: the second waits for the first
_known: Dict[str, Facts] = {}
_loaded_from: Optional[str] = None
_dirty = False


def file_key(path: str) -> str:
    """The file itself, wherever it is moved to. Raises OSError when it isn't there."""
    st = os.stat(path)
    return f"{os.path.normcase(os.path.basename(path))}|{st.st_size}|{st.st_mtime_ns}"


def _file() -> str:
    from studio import settings_store
    return os.path.join(str(settings_store.CONFIG_DIR), "clip_facts.json")


def _load() -> None:
    """Under _lock: what earlier sessions read, once (again when a test moves the settings folder)."""
    global _loaded_from, _dirty
    path = _file()
    if _loaded_from == path:
        return
    _loaded_from, _dirty = path, False
    _known.clear()
    try:
        with open(path, "r", encoding="utf-8") as f:
            for k, v in json.load(f).items():
                _known[str(k)] = (int(v[0]), int(v[1]), int(v[2]), float(v[3]))
    except FileNotFoundError:
        pass
    except Exception:
        logger.debug("The kept clip facts could not be read; they are read from the clips again", exc_info=True)
        _known.clear()


def _open(path: str) -> Facts:
    try:
        import cv2
        cap = cv2.VideoCapture(path)
        try:
            n = max(0, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0))
            w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            num = cap.get(getattr(cv2, "CAP_PROP_SAR_NUM", 40)) or 0
            den = cap.get(getattr(cv2, "CAP_PROP_SAR_DEN", 41)) or 0
        finally:
            cap.release()
        return n, w, h, num / den if num > 0 and den > 0 else 1.0
    except Exception:
        return NOTHING


def read(path: str) -> Facts:
    """The clip's facts; zeros when it is gone or unreadable (that is not kept: it may still be being written)."""
    global _dirty
    try:
        key = file_key(path)
    except OSError:
        return NOTHING
    with _lock:
        _load()
        hit = _known.get(key)
    if hit is not None:
        return hit
    with _reading[zlib.crc32(key.encode("utf-8", "replace")) % len(_reading)]:
        with _lock:
            hit = _known.get(key)
        if hit is None:
            hit = _open(path)
            if hit[0] > 0 and hit[1] > 0 and hit[2] > 0:
                with _lock:
                    _known[key] = hit
                    _dirty = True
    return hit


def save() -> None:
    """Called at the end of a list's scan, on its thread."""
    global _dirty
    with _lock:
        if not _dirty or _loaded_from is None:
            return
        for k in list(_known)[:max(0, len(_known) - KEEP)]:
            del _known[k]
        path, tmp = _loaded_from, _loaded_from + ".tmp"
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(_known, f, separators=(",", ":"))
            os.replace(tmp, path)
            _dirty = False
        except OSError:
            logger.debug("The clip facts could not be kept", exc_info=True)
