"""subject_track.py -- Fill Reach's Track Person: SAM 3 follows one person through the clip (user, 2026-11-25:
"how can we apply sam3 to track a person so only their hole is ever highlighted throughout the whole clip").

The Fill Reach window's clicks on the person (a subject box: its points on one frame, in the source frame's 0..1)
go to SAM 3 -- the Depth Map Editor's own engine (core/depthedit/sam3_backend.Sam3Engine) -- which tracks them both
ways through the source clip. Each frame's mask is kept at most fill_reach.SUBJECT_STORE_W wide and written beside
the clip's sidecar (fill_reach.subjects_path); the preview and the render read it from there.

A job of its own: it claims the GPU through GpuJobs as a guest ("fillreach_track"), so a stage started meanwhile is
refused, and every other stage holding GPU memory lets go first -- all but Splatting, whose preview the user is
tracking from. SAM 3 is unloaded when the track ends, stopped or not (GPU first, tight release).
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any, Dict, Optional

from PySide6.QtCore import Property, QObject, Signal, Slot

logger = logging.getLogger("studio.splatting.subject_track")

#: the GpuJobs guest id and the name its refusals use
JOB_ID = "fillreach_track"
JOB_NAME = "Fill Reach: Track Person"


def store_size(source: str) -> tuple:
    """(h, w) the masks are kept at: the source's shape, at most fill_reach.SUBJECT_STORE_W wide."""
    from core.common import fill_reach as fr
    w = h = 0
    try:
        import cv2
        cap = cv2.VideoCapture(source)
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        cap.release()
    except Exception:
        pass
    if w <= 0 or h <= 0:
        return 0, 0
    if w > fr.SUBJECT_STORE_W:
        h, w = max(1, int(round(h * fr.SUBJECT_STORE_W / w))), fr.SUBJECT_STORE_W
    return h, w


def why_not(args: Dict[str, Any]) -> str:
    """Why a track can't start ("" when it can): the clip, the clicks, and SAM 3 on this PC."""
    source, sidecar = str(args.get("source") or ""), str(args.get("sidecar") or "")
    points = list(args.get("points") or [])
    if not source or not os.path.isfile(source):
        return "Load the clip in the preview first: its source video wasn't found."
    if not sidecar:
        return "The clip has no sidecar to keep the person in yet -- move a dial or add a box first."
    if not any(int(p[2]) for p in points if len(p) >= 3):
        return "Click the person first (left-click); right-clicks mark what isn't them."
    from core.depthedit import sam3_backend as sam
    if sam.missing_packages():
        return "SAM 3 isn't installed on this PC (" + ", ".join(sam.missing_packages()) + ")."
    if not sam.vendored_present():
        return "SAM 3's code isn't in third_party/sam3."
    if not sam.weights_present():
        return "SAM 3's weights aren't on this PC yet: download them in the Depth Map Editor (Extra tab) first."
    if not sam.cuda_available():
        return "SAM 3 needs an NVIDIA GPU with CUDA; none is available."
    return ""


class SubjectTracker(QObject):
    """One track at a time. Its properties drive the Fill Reach window's Track button, bar and status line."""

    changed = Signal()
    #: (ok, message, box id): the window reloads the masks and says how it went
    finished = Signal(bool, str, int)
    _sig_progress = Signal(int, int, str)
    _sig_done = Signal(bool, str, int)

    def __init__(self, preview=None):
        super().__init__(preview)
        self._pv = preview
        self._busy = False
        self._done = 0
        self._total = 0
        self._status = ""
        self._box = -1
        self._cancel = threading.Event()
        self._engine = None
        self._thread: Optional[threading.Thread] = None
        self._sig_progress.connect(self._on_progress)
        self._sig_done.connect(self._on_done)

    # ---- what the window reads ---------------------------------------------------------------

    busy = Property(bool, lambda self: self._busy, notify=changed)
    progress = Property(float, lambda self: (self._done / self._total) if self._total else 0.0, notify=changed)
    status = Property(str, lambda self: self._status, notify=changed)
    box = Property(int, lambda self: self._box, notify=changed)

    def is_busy(self) -> bool:
        """GpuJobs: the guest job runs (other claims are refused meanwhile)."""
        return self._busy

    # ---- the job -----------------------------------------------------------------------------

    def _jobs(self):
        owner = self._pv.parent() if self._pv is not None else None
        return getattr(owner, "jobs", None) if owner is not None else None

    @Slot("QVariantMap")
    def track(self, args) -> None:
        """Track the subject box args["box"] from its clicks (args: source, sidecar, box, frame, points)."""
        args = dict(args or {})
        box = int(args.get("box", -1))
        if self._busy:
            return
        why = why_not(args)
        if why:
            self.finished.emit(False, why, box)
            return
        jobs = self._jobs()
        if jobs is not None:
            running = jobs.running()
            if running is not None:
                self.finished.emit(False, f"{running[1]} is processing: wait for it to finish, then track.", box)
                return
            if not jobs.claim(JOB_ID, self, name=JOB_NAME, keep=("splatting",)):
                self.finished.emit(False, "Another job is running: wait for it to finish, then track.", box)
                return
        self._busy, self._done, self._total, self._box = True, 0, 0, box
        self._status = "Loading SAM 3…"
        self._cancel.clear()
        self.changed.emit()
        self._thread = threading.Thread(target=self._run, args=(args,), name="fillreach-track", daemon=True)
        self._thread.start()

    @Slot()
    def stop(self) -> None:
        if not self._busy:
            return
        self._cancel.set()
        eng = self._engine
        if eng is not None:
            try:
                eng.cancel()
            except Exception:
                pass
        self._status = "Stopping…"
        self.changed.emit()

    def _run(self, args: Dict[str, Any]) -> None:
        from core.common import fill_reach as fr
        from core.depthedit import sam3_backend as sam
        box = int(args.get("box", -1))
        source, sidecar = str(args["source"]), str(args["sidecar"])
        points = [(float(p[0]), float(p[1]), int(p[2])) for p in args.get("points") or [] if len(p) >= 3]
        jobs = self._jobs()
        if jobs is not None:
            jobs.wait_for_releases()
        eng = sam.Sam3Engine()
        self._engine = eng
        try:
            h, w = store_size(source)
            if not h:
                self._sig_done.emit(False, f"{os.path.basename(source)} can't be read.", box)
                return
            self._sig_progress.emit(0, 0, f"Loading {sam.model_label()} and the clip…")
            n = eng.open(source, offload_frames=True)
            frame = min(max(0, int(args.get("frame", 0))), max(0, n - 1))
            eng.add_points(frame, 1, [(x, y) for x, y, _l in points], [l for _x, _y, l in points])
            masks: Dict[int, Any] = {}
            done = 0
            self._sig_progress.emit(0, n, "Tracking…")
            for f, result in eng.propagate("both"):
                if self._cancel.is_set():
                    break
                if 0 <= f < n:
                    masks[f] = sam.union_mask(result, h, w)
                done += 1
                if done % 4 == 0:
                    self._sig_progress.emit(min(done, n), n, f"Tracking… frame {f + 1}")
            if self._cancel.is_set():
                self._sig_done.emit(False, "Tracking stopped; the person keeps the masks they had.", box)
                return
            fr.save_subject(fr.subjects_path(sidecar), box, masks, points, shape=(h, w))
            seen = sum(1 for m in masks.values() if m is not None)
            self._sig_done.emit(True, f"Tracked through {n} frames: the person is in {seen}.", box)
        except Exception as e:
            logger.exception("Fill Reach: Track Person failed")
            self._sig_done.emit(False, f"Tracking failed: {e}", box)
        finally:
            self._engine = None
            try:
                eng.unload()                       # SAM 3 off the GPU whatever happened
            except Exception:
                logger.debug("SAM 3 unload raised", exc_info=True)

    def _on_progress(self, done: int, total: int, text: str) -> None:
        self._done, self._total, self._status = int(done), int(total), str(text)
        self.changed.emit()

    def _on_done(self, ok: bool, message: str, box: int) -> None:
        self._busy = False
        self._status = message
        self._done = self._total if ok else self._done
        self.changed.emit()
        logger.info("Fill Reach: %s", message)
        self.finished.emit(bool(ok), str(message), int(box))
