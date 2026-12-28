"""trt_progress.py -- the TensorRT engine build under way, for the console and the pages (user, 2026-11-20: "a
loading bar for all tensor rt engine creations in the console and the main page").

Every build reports here: DepthCrafter's and Inpainting's (pipelines.trt_unet.build_engine), the Depth Map
Editor's SAM 3 (the same), DVD's VAE (core.dvd.vae_trt) and ROSE's transformer (core.removal.rose_trt, in ROSE's
own Python -- its worker passes the numbers back on its output and the parent reports them here).

* the console: a '\\r' bar (core.common.cli_utils.draw_progress_bar), which Studio's console draws as a bar, a
  whole percent at a time, ended with a newline when the build ends;
* the pages: listeners called (on the building thread) when a build starts, moves a whole percent, changes
  phase, or ends -- studio.engine_build turns them into a Qt property. Nothing polls.

The fraction is TensorRT's own (IProgressMonitor, TensorRT 10+): the share of the outermost phase's steps. -1
while it isn't known (the export before TensorRT starts, an older TensorRT). No torch or Qt here.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Dict, List

logger = logging.getLogger(__name__)

_STATE: Dict = {}
_LOCK = threading.Lock()
#: called with a copy of the state ({} when the build ends), on the building thread
LISTENERS: List[Callable[[Dict], None]] = []
#: the console bar's last whole percent (-1: none drawn yet)
_DRAWN = [-1]
#: False keeps the console bar off (a process whose stdout is a channel, as ROSE's worker's is)
CONSOLE = [True]
#: builds begun since the process started: a timer that compares it before and after a piece of work knows a
#: build fell in it (user, 2026-12-18: DepthCrafter learned its 768x320 rates from a clip that built an engine)
_BUILDS = [0]
#: the engine files of a set built one after another (DVD's VAE: six a size), in order; [] when there is no set
_SET: List[str] = []


def engine_set(names=()) -> None:
    """The builds that follow are a set: these engine files, in this order. engine_set() once it is over."""
    with _LOCK:
        _SET[:] = [str(n) for n in names]


def builds() -> int:
    """How many builds have begun in this process (any thread)."""
    with _LOCK:
        return _BUILDS[0]


def state() -> Dict:
    """A copy of the build under way: {label, name, phase, fraction (-1 = not known), started, set (the engine files
    of its set, in order; [] when it is on its own)}; {} when none."""
    with _LOCK:
        return dict(_STATE)


def _tell(got: Dict) -> None:
    for fn in list(LISTENERS):
        try:
            fn(dict(got))
        except Exception:
            logger.debug("An engine-build listener failed", exc_info=True)


def begin(label: str, name: str = "", phase: str = "Exporting the model") -> None:
    """A build starts: `label` says what for ("UNet", "DVD's VAE"), `name` the engine file."""
    with _LOCK:
        _STATE.clear()
        _STATE.update(label=str(label), name=str(name), phase=str(phase), fraction=-1.0, started=time.time(),
                      set=list(_SET) if str(name) in _SET else [])
        _BUILDS[0] += 1
        got = dict(_STATE)
    _DRAWN[0] = -1
    _tell(got)


def update(phase=None, fraction=None) -> None:
    """The build's phase and / or fraction (0-1, -1 unknown). Listeners and the console hear of a new phase or a
    new whole percent only."""
    with _LOCK:
        if not _STATE:
            return
        old_pct = _pct(_STATE.get("fraction", -1.0))
        old_phase = _STATE.get("phase")
        if phase is not None:
            _STATE["phase"] = str(phase)
        if fraction is not None:
            _STATE["fraction"] = max(-1.0, min(1.0, float(fraction)))
        got = dict(_STATE)
    if _pct(got["fraction"]) != old_pct or got["phase"] != old_phase:
        _draw(got)
        _tell(got)


def end() -> None:
    """The build is over (built or failed)."""
    with _LOCK:
        was = bool(_STATE)
        _STATE.clear()
    if _DRAWN[0] >= 0:
        _finish_line()
    if was:
        _tell({})


def _pct(f) -> int:
    return int(f * 100) if f is not None and f >= 0 else -1


def _draw(got: Dict) -> None:
    pct = _pct(got.get("fraction", -1.0))
    if not CONSOLE[0] or pct < 0 or pct == _DRAWN[0]:
        return
    try:
        import sys
        from core.common.cli_utils import draw_progress_bar
        if pct >= 100:
            pct = 99                                 # the newline comes with end(): a phase may follow
        draw_progress_bar(pct, 100, bar_length=40, prefix=f"  TensorRT {got.get('label', '')} engine:",
                          suffix=str(got.get("phase", "")), keep_suffix=True)
        _DRAWN[0] = pct
        sys.stdout.flush()
    except Exception:
        logger.debug("No console bar for the engine build", exc_info=True)


def _finish_line() -> None:
    _DRAWN[0] = -1
    if not CONSOLE[0]:
        return
    try:
        import sys
        sys.stdout.write("\n")
        sys.stdout.flush()
    except Exception:
        pass


class building:
    """with building(label, name): begin() ... end(), whatever happens in between."""

    def __init__(self, label: str, name: str = ""):
        self.label, self.name = label, name

    def __enter__(self):
        begin(self.label, self.name)
        return self

    def __exit__(self, *exc):
        end()
        return False


def monitor(on_progress: Callable[[str, float], None] = None):
    """A TensorRT IProgressMonitor (TensorRT 10+) reporting the outermost phase's share of steps -- to update()
    here, or to `on_progress(phase, fraction)` (ROSE's worker: its numbers go back on its output). None when this
    TensorRT has no monitor. Never cancels a build."""
    import tensorrt as trt
    if not hasattr(trt, "IProgressMonitor"):
        return None
    report = on_progress or (lambda phase, fraction: update(phase=phase, fraction=fraction))

    class _Monitor(trt.IProgressMonitor):
        def __init__(self):
            trt.IProgressMonitor.__init__(self)
            self.top = None
            self.steps = 0

        def phase_start(self, phase_name, parent_phase, num_steps):
            if parent_phase is None:
                self.top, self.steps = phase_name, max(1, int(num_steps))
                report(str(phase_name), 0.0)

        def step_complete(self, phase_name, step):
            if phase_name == self.top:
                report(str(phase_name), min(1.0, (int(step) + 1) / self.steps))
            return True

        def phase_finish(self, phase_name):
            if phase_name == self.top:
                report(str(phase_name), 1.0)

    return _Monitor()


def attach(config, on_progress: Callable[[str, float], None] = None):
    """The monitor on a builder config, where this TensorRT has one; the build goes on without it otherwise.
    Returns it: the caller keeps it until the build is done (TensorRT holds no reference of its own)."""
    try:
        m = monitor(on_progress)
        if m is not None:
            config.progress_monitor = m
        return m
    except Exception:
        logger.debug("TensorRT: no progress monitor", exc_info=True)
        return None
