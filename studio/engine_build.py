"""engine_build.py -- the TensorRT engine build under way, for the pages (user, 2026-11-20: "a loading bar for all
tensor rt engine creations in the console and the main page").

core.common.trt_progress hears every build (DepthCrafter, Inpainting, the Depth Map Editor's SAM 3, DVD's VAE,
ROSE) and calls its listeners on the building thread when a build starts, moves a whole percent, changes phase or
ends; this object carries that to the UI thread as one QVariantMap property. Nothing polls, so a running job's
window redraws only when the bar moves a percent.
"""

from __future__ import annotations

import time
from typing import Any, Dict

from PySide6.QtCore import Property, QObject, Signal

from core.common import trt_progress


class EngineBuild(QObject):
    changed = Signal()
    _sigState = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state: Dict[str, Any] = {}
        self._sigState.connect(self._on_state)           # queued when emitted off the UI thread
        trt_progress.LISTENERS.append(self._sigState.emit)
        self._on_state(trt_progress.state())

    def shutdown(self) -> None:
        try:
            trt_progress.LISTENERS.remove(self._sigState.emit)
        except ValueError:
            pass

    def _on_state(self, got: Dict) -> None:
        shown: Dict[str, Any] = {}
        if got:
            f = float(got.get("fraction", -1.0))
            shown = {"label": str(got.get("label") or "model"), "phase": str(got.get("phase") or ""),
                     "fraction": round(f, 2) if f >= 0 else -1.0,
                     "started": float(got.get("started") or time.time())}
        if shown != self._state:
            self._state = shown
            self.changed.emit()

    #: {} when no build is under way, else {label, phase, fraction (-1 = not known yet), started (epoch s)}
    state = Property("QVariantMap", lambda self: dict(self._state), notify=changed)
    active = Property(bool, lambda self: bool(self._state), notify=changed)
