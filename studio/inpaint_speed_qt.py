"""inpaint_speed_qt.py -- this PC's inpainting speed for QML (`InpaintSpeed`): what V1Estimate and V2Estimate multiply
their RTX 5060 Ti times by (studio/inpaint_speed.py; user, 2026-12-31). Read on a thread: the card's name comes from
nvidia-smi, which can take a moment at startup. Until it is in, 1.0."""

from __future__ import annotations

import logging
import threading

from PySide6.QtCore import Property, QObject, Signal

from studio import inpaint_speed

logger = logging.getLogger(__name__)


class InpaintSpeed(QObject):
    changed = Signal()
    _sigRead = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scales = {}
        self._sigRead.connect(self._on_read)
        inpaint_speed.listeners.append(self.refresh)

    def refresh(self) -> None:
        threading.Thread(target=self._read, name="inpaint-speed", daemon=True).start()

    def _read(self) -> None:
        try:
            got = {}
            for key in ("v1", "v1_tensorrt", "v2"):
                scale, whence = inpaint_speed.scale(key)
                got[key] = {"scale": scale, "rough": whence != "learned"}
            self._sigRead.emit(got)
        except RuntimeError:
            pass                                    # Studio closed meanwhile
        except Exception:
            logger.debug("This PC's inpainting speed wasn't read", exc_info=True)

    def _on_read(self, got) -> None:
        if got != self._scales:
            self._scales = got
            self.changed.emit()

    #: {"v1" | "v1_tensorrt" | "v2": {"scale": x the reference PC's time, "rough": not learned here yet}}
    scales = Property("QVariantMap", lambda self: dict(self._scales), notify=changed)
