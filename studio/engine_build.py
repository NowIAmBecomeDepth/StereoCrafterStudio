"""engine_build.py -- the TensorRT engine build under way, for the pages (user, 2026-11-20: "a loading bar for all
tensor rt engine creations in the console and the main page").

core.common.trt_progress hears every build (DepthCrafter, Inpainting, the Depth Map Editor's SAM 3, DVD's VAE,
ROSE) and calls its listeners on the building thread when a build starts, moves a whole percent, changes phase or
ends; this object carries that to the UI thread as one QVariantMap property. Nothing polls, so a running job's
window redraws only when the bar moves a percent (and once if a build passes the time it was expected to take).

A finished build's time is kept (autoconvert.timing.learn_build), so the next one's estimate is this PC's own (user,
2026-12-22: Studio's ETA ran out long before a UNet engine was built).
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict

from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, Signal

from core.common import trt_progress


class EngineBuild(QObject):
    changed = Signal()
    _sigState = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state: Dict[str, Any] = {}
        self._building = ("", 0.0)                       # the engine file being built, when it began
        self._late = QTimer(self)
        self._late.setSingleShot(True)
        self._late.timeout.connect(self._on_late)
        self._sigState.connect(self._on_state)           # queued when emitted off the UI thread
        trt_progress.LISTENERS.append(self._sigState.emit)
        self._on_state(trt_progress.state())

    def shutdown(self) -> None:
        try:
            trt_progress.LISTENERS.remove(self._sigState.emit)
        except ValueError:
            pass

    def _on_late(self) -> None:
        if self._state:
            self._state = {**self._state, "late": True}
            self.changed.emit()

    def _follow(self, got: Dict) -> None:
        """A build began, or the one before is over: its time kept if its file is there, the next one's expected."""
        from studio.autoconvert import timing
        now = (str(got.get("name") or ""), float(got.get("started") or 0.0)) if got else ("", 0.0)
        if now == self._building:
            return
        (name, started), self._building = self._building, now
        self._late.stop()
        if name and started > 0:
            try:                                         # the file's own time: this may run some seconds after
                took = os.path.getmtime(os.path.join(timing.engine_dir(), name)) - started
                if took > 0:
                    timing.learn_build(name, took)
            except OSError:
                pass                                     # stopped or failed: no engine
        self._expected = timing.build_seconds(now[0]) if now[0] else 0.0
        if self._expected > 0 and QCoreApplication.instance() is not None:
            self._late.start(int(max(0.0, self._expected - (time.time() - now[1])) * 1000))

    def _set_left(self, got: Dict, after) -> float:
        """Seconds until the set's last engine is built; -1 when one of them isn't timed (user, 2026-12-24: DVD's)."""
        from studio.autoconvert import timing
        rest = [timing.build_seconds(n) for n in after]
        if self._expected <= 0 or not all(rest):
            return -1.0
        return max(0.0, self._expected - (time.time() - float(got.get("started") or time.time()))) + sum(rest)

    def _on_state(self, got: Dict) -> None:
        self._follow(got)
        shown: Dict[str, Any] = {}
        if got:
            f = float(got.get("fraction", -1.0))
            names = list(got.get("set") or [])
            at = names.index(got["name"]) if got.get("name") in names else -1
            shown = {"label": str(got.get("label") or "model"), "phase": str(got.get("phase") or ""),
                     "fraction": round(f, 2) if f >= 0 else -1.0,
                     "started": float(got.get("started") or time.time()), "expected": float(self._expected),
                     "late": bool(self._state.get("late")) and self._state.get("started") == got.get("started"),
                     "index": at + 1, "count": len(names) if at >= 0 else 0,
                     "left": self._set_left(got, names[at + 1:]) if at >= 0 else -1.0}
        if shown != self._state:
            self._state = shown
            self.changed.emit()

    #: {} when no build is under way, else {label, phase, fraction (-1 = not known yet), started (epoch s),
    #: expected (seconds, 0 = not known), late (it has had longer than that), index / count (which of its set it is;
    #: 0 when it is on its own), left (seconds until the whole set is built, as of the bar's last move; -1 = not known)}
    state = Property("QVariantMap", lambda self: dict(self._state), notify=changed)
    active = Property(bool, lambda self: bool(self._state), notify=changed)
