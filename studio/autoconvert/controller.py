"""controller.py -- Auto Convert's page side: what Cinema mode (AutoConvertMode.qml) shows and the buttons it presses
(Auto Convert, 2026-11-16).

The dialog has three views, and this object holds what each one needs:

    setup       the options (plan.Options), saved in config/autoconvert.json as they change
    checklist   preflight.run's rows, worked out on a worker thread (ffprobe can take seconds)
    progress    the sequencer's state, stage, reason and summary, forwarded as they change

It never drives a stage itself: the Sequencer does, through the stage adapters handed in (none yet, so a
run today stops at once with the sequencer's own "Auto Convert has no way to run Scene Cut yet.").
Nothing here polls or redraws on its own; every value is published only when it really changed, so the
dialog left open over a days-long run costs the job nothing. No slot ever raises into QML: an error is
logged and said in plain words through `message`.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import Property, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtQml import QQmlPropertyMap

from studio import settings_store
from studio.autoconvert import frames, library, plan, preflight, shapes, simple
from studio.autoconvert import credits
from studio.autoconvert.journal import Journal, run_path
from studio.autoconvert.plan import Options
from studio.autoconvert.borrow import borrowed
from studio.autoconvert.sequencer import ACTIVE, STAGE_NAMES, Sequencer

logger = logging.getLogger("studio.autoconvert.controller")

#: The settings file's owner: config/autoconvert.json.
OWNER = "autoconvert"
VIEWS = ("setup", "checklist", "progress")
#: The sequencer's states in which the run (once loaded) is shown, not the setup.
SHOWN_STATES = ACTIVE + ("paused", "attention", "finished", "stopped")

#: "Needs about 191 GB" out of the disk row's detail.
_NEED = re.compile(r"Needs about [\d.,]+ ?[KMGT]?B")


def _output_formats() -> List[str]:
    """Merging's Output Format list (read from its settings, never changed here); [] if it won't load."""
    try:
        from studio.stages.merging.settings import OUTPUT_FORMATS
        return [str(f) for f in OUTPUT_FORMATS]
    except Exception:
        logger.exception("Auto Convert: Merging's output formats could not be read")
        return []


#: how often a run looks for a TensorRT build under way
ENGINE_POLL_MS = 2000


#: How many movies the recent list keeps (user, 2026-11-17)
RECENT_MAX = 8
#: What a dropped file may be to be taken as the movie
MOVIE_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".m2ts", ".ts", ".webm", ".m4v"}


def _trial_frames(j: Any) -> Optional[List[int]]:
    """A test run's scenes as trialcut cut them (each one's frames, from its record), None before they are: the
    estimate then prices each by its own length (user, 2026-12-18: 657 frames where 288 were guessed)."""
    from core.common.atomic_json import read_json
    from studio.autoconvert import trialcut
    try:
        rec = read_json(os.path.join(j.options.project_dir, trialcut.TRIAL_RECORD))
        got = [int(s.get("frames") or 0) for s in (rec.get("scenes") or []) if isinstance(s, dict)]
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    return [n for n in got if n > 0] or None


def _trial_stem(project_dir: str, source: str) -> tuple:
    """(the folder test runs go in, the movie's name): beside the movie's project, named after the movie's file."""
    base = str(project_dir or "").rstrip("/\\")
    parent = os.path.dirname(base) or base
    stem = os.path.splitext(os.path.basename(str(source or "")))[0] or os.path.basename(base)
    return parent, stem


def trial_project(project_dir: str, source: str = "") -> str:
    """A test run's own folder, beside the movie's project: "<movie> (test)" (user, 2026-12-14: "name the project
    folder as the movie plus (test) instead of the date and other numbers"). A try never goes into another's
    folder: when that one is taken, "<movie> (test 2)", "(test 3)"... (the earlier tries are kept, never removed)."""
    parent, stem = _trial_stem(project_dir, source)
    n = 1
    while True:
        folder = os.path.join(parent, f"{stem} (test)" if n == 1 else f"{stem} (test {n})")
        try:
            taken = os.path.isdir(folder) and any(os.scandir(folder))
        except OSError:
            taken = os.path.exists(folder)
        if not taken and not (os.path.exists(folder) and not os.path.isdir(folder)):
            return folder.replace("\\", "/")
        n += 1


def finished_tests(project_dir: str, source: str) -> Dict[str, Any]:
    """The newest test run of `source` that finished, beside `project_dir` (trial_project's folders): {folder: its
    finished 3D scenes' folder, run: the test run's own folder, scenes: how many} -- {} when there is none
    (user, 2026-12-14: "if the movie detects it had test scenes done add a button to open the output folder")."""
    if not project_dir:
        return {}
    runs: List[str] = []
    # "<movie> (test)", "(test 2)"... beside the project (2026-12-14); and the older "<project> - test scenes/<time>"
    parent, stem = _trial_stem(project_dir, source)
    pat = re.compile(r"^" + re.escape(stem) + r" \(test(?: \d+)?\)$", re.IGNORECASE)
    try:
        runs += [e.path for e in os.scandir(parent) if e.is_dir() and pat.match(e.name)]
    except OSError:
        pass
    old = str(project_dir).rstrip("/\\") + " - test scenes"
    try:
        runs += [e.path for e in os.scandir(old) if e.is_dir()] if os.path.isdir(old) else []
    except OSError:
        pass

    def when(run: str) -> float:
        try:
            return os.path.getmtime(run_path(run))
        except OSError:
            return 0.0
    runs.sort(key=when, reverse=True)                     # the newest run file first
    from studio.autoconvert import project as P
    for run in runs:
        try:
            if not Journal.exists(run):
                continue
            j = Journal.load(run)
            if j is None or not _same_path(j.options.source, source) or j.state != "finished":
                continue
            merged = P.wanted_dirs(run).get("merged", "")
            return {"folder": os.path.normpath(merged if merged and os.path.isdir(merged) else run),
                    "run": os.path.normpath(run), "scenes": len(j.clips)}
        except Exception:
            logger.exception("Auto Convert: the test run in %s could not be read", run)
    return {}


def _clip_seconds(path: str) -> float:
    """A video's length in seconds: its frame count over its rate, read from the header with OpenCV (a few
    ms; an ffprobe process takes seconds on Windows, and a film has thousands of scenes), ffprobe's format
    duration when OpenCV can't say; 0 when neither can read it."""
    try:
        import cv2
        cap = cv2.VideoCapture(path)
        try:
            frames, fps = cap.get(cv2.CAP_PROP_FRAME_COUNT), cap.get(cv2.CAP_PROP_FPS)
        finally:
            cap.release()
        if frames > 0 and fps > 0:
            return float(frames) / float(fps)
    except Exception:
        pass
    import subprocess
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
        return float(out) if out else 0.0
    except Exception:
        return 0.0


#: Above this the top of the frame is bright: the title bar's text turns black; it turns white again only below
#: HEADER_LIGHT, so a frame near the line never makes it flicker. 0..1 luma, as the frame is (before the shade).
HEADER_DARK = 0.58
HEADER_LIGHT = 0.48


def _top_luma(path: str) -> Tuple[float, float]:
    """The mean luma (0..1) of the top eighth of a video's frame (40 % in, as the backdrop shows it) under the
    title bar's two ends: its left third (the name) and its right third (the buttons). (-1, -1) when it can't be
    read."""
    try:
        from studio.clip_thumbs import grab
        img = grab(path, 90)
        if img is None or img.isNull():
            return -1.0, -1.0
        w, h = img.width(), img.height()
        rows = max(1, h // 8)

        def mean(x0: int, x1: int) -> float:
            total, n = 0.0, 0
            for y in range(0, rows, 2):
                for x in range(x0, x1, 3):
                    c = img.pixelColor(x, y)
                    total += 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()
                    n += 1
            return total / n if n else -1.0
        return mean(0, w // 3), mean(w - w // 3, w)
    except Exception:
        logger.debug("No top brightness for %s", path, exc_info=True)
        return -1.0, -1.0


def _number(field: str, value: Any) -> Any:
    """A typed number ("35", " 0.5 ") as the field's kind, so a text box can set a number field;
    anything else is handed on as it is, for Options.from_dict to judge."""
    default = getattr(Options(), field, None)
    if isinstance(default, bool) or not isinstance(default, (int, float)) or not isinstance(value, str):
        return value
    try:
        f = float(value.strip())
    except ValueError:
        return value
    if isinstance(default, int):
        return int(f) if f.is_integer() else value
    return f


def auto_project(source: str) -> str:
    """Cinema mode's project folder for a movie: "<name> 3D" beside it."""
    stem = os.path.splitext(os.path.basename(source))[0]
    return os.path.join(os.path.dirname(source), f"{stem} 3D").replace("\\", "/")


def _same_path(a: str, b: str) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def movie_folder(output: str, source: str) -> str:
    """The run's own folder in the Output folder: "<output>/<movie's name>" (user, 2026-12-19: "have it create a main
    project folder inside the output folder ... that way the output folder can stay the same"), so each movie's stage
    folders and finished movie sit in a folder of its own. The folder itself when it is the movie's already -- the
    "<name> 3D" picked beside the movie, one named for it -- or holds this movie's run from before (a run started
    straight in the Output folder carries on there)."""
    out = str(output or "").rstrip("/\\")
    if not out or not source:
        return str(output or "")
    stem = os.path.splitext(os.path.basename(source))[0]
    if not stem or _same_path(out, auto_project(source)) or os.path.basename(out) == stem:
        return out.replace("\\", "/")
    try:
        from core.common.atomic_json import read_json
        rec = read_json(run_path(out)) if os.path.isfile(run_path(out)) else None
        if isinstance(rec, dict) and _same_path(str((rec.get("options") or {}).get("source") or ""), source):
            return out.replace("\\", "/")
    except (OSError, ValueError):
        pass
    return os.path.join(out, stem).replace("\\", "/")


def _clock(seconds: float) -> str:
    """5728.4 -> "1:35:28"; 175 -> "2:55"."""
    s = int(round(seconds))
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class AutoConvert(QObject):
    """Exposed to QML as `AutoConvert`."""

    optionsChanged = Signal()
    checksChanged = Signal()
    #: the setup page's "Needs about ..." (the checks', else worked out from the movie and the options)
    diskChanged = Signal()
    runChanged = Signal()
    resumeChanged = Signal()
    viewChanged = Signal()
    #: the run stopped and needs the user (the sequencer's reason)
    attention = Signal(str)
    finished = Signal()
    #: a scene has just failed and is offered to be done again (its clip)
    sceneFailed = Signal(str)
    #: the test scenes are done and the run paused for them (user, 2026-11-17)
    trialReady = Signal()
    #: the taskbar button's bar (taskbarState / taskbarValue)
    taskbarChanged = Signal()
    recentChanged = Signal()
    #: (kind, title, text): the dialog shows it as a toast
    message = Signal(str, str, str)
    #: a checklist Fix: open the Models window ("" = as it is, else at that model's row)
    openModels = Signal(str)
    #: a checklist Fix: choose another project folder
    chooseFolder = Signal()
    #: a typed value that couldn't be used (the TextBox shakes)
    fieldRejected = Signal(str)
    _sigChecks = Signal(object, int)
    _sigAgain = Signal(object, object, object)
    _sigChecksFailed = Signal(str, int)
    #: the movie's aspect ratios: looking / found / couldn't (user, 2026-11-16)
    shapesChanged = Signal()
    #: Cinema mode (user, 2026-11-16): the simple page instead of the stages, and what it shows of a run
    modeChanged = Signal()
    sceneChanged = Signal()
    #: a TensorRT engine being built in the stage in hand (user, 2026-11-16: "a temp extra little loading bar")
    engineChanged = Signal()
    movieChanged = Signal()
    _sigMovie = Signal(str, object)
    _sigLengths = Signal(object)
    #: the title bar over the frame: black text while the top of the frame is bright (user, 2026-11-16)
    headerChanged = Signal()
    _sigHeader = Signal(str, object)
    #: the backdrop's picked frame for a video (frames.best_frame), by path (user, 2026-11-16)
    framesChanged = Signal()
    _sigFrame = Signal(str, object)
    #: the Convergence popup's 3D picture of the backdrop's frame (relief.py; user, 2026-11-17)
    reliefChanged = Signal()
    _sigRelief = Signal(str, object, str)
    #: the slideshow frames' depths or colours are in (parallax.py)
    depthsChanged = Signal()
    _sigDepths = Signal(str, object)
    _sigColours = Signal(str, object)
    #: the Gamma slider's picture: the frame at the Depth in hand at each relief.GAMMA_LEVELS (user, 2026-11-19)
    gammaReliefChanged = Signal()
    _sigGammaRelief = Signal(str, object)
    _sigRegamma = Signal(str, object)
    #: the movie's year / title / description (Wikipedia) and Studio's copy of its poster arrived
    _sigInfo = Signal(str, object)
    _sigShapes = Signal(object, str, int)
    _sigShapesFailed = Signal(str, int)
    creditsChanged = Signal()
    _sigCredits = Signal(object, str, str, int)      # spans, the movie, why it failed ("" = it didn't), gen

    def __init__(self, adapters: Optional[Dict[str, Any]] = None, parent: Optional[QObject] = None, *,
                 busy_fn: Optional[Callable[[], str]] = None,
                 preflight_run: Callable[..., List[preflight.Check]] = preflight.run,
                 sequencer: Optional[Sequencer] = None,
                 retarget_fn: Optional[Callable[[str, Dict[str, Any]], None]] = None,
                 settings_fn: Optional[Callable[[Dict[str, Any]], List[Any]]] = None,
                 shapes_fn: Callable[..., Any] = shapes.detect,
                 credits_fn: Callable[..., Any] = credits.detect,
                 auto_crop_fn: Optional[Callable[[], bool]] = None,
                 probe_fn: Callable[[str], Any] = preflight.probe_source,
                 length_fn: Optional[Callable[[str], float]] = None,
                 top_luma_fn: Optional[Callable[[str], Any]] = None,
                 frame_fn: Optional[Callable[[str, int], Any]] = None,
                 movie_frame_fn: Optional[Callable[[str, int], Any]] = None,
                 lookup_fn: Optional[Callable[[str, str], Any]] = None,
                 file_poster_fn: Optional[Callable[[str, Any], str]] = None,
                 relief_fn: Optional[Callable[[str, int], Any]] = None):
        super().__init__(parent)
        # the most watchable frame of the movie and of each scene, for the backdrop: once a video, on a worker,
        # one at a time (CPU decode, never the GPU: a running job keeps it)
        # what Studio keeps about the movie (library.py): Wikipedia's year / title / description, the poster
        self._lookup_fn = lookup_fn or library.look_up
        self._file_poster_fn = file_poster_fn or library.extract_file_poster
        self._info: Dict[str, Dict[str, Any]] = {}
        self._info_asked: set = set()
        self._frame_fn = frame_fn or frames.ranked
        # the setup page's movie: on the GPU (user, 2026-11-16) -- nothing of ours runs then; the scenes during
        # a run stay on the CPU (the job has the GPU). A test's frame_fn stands for both.
        self._movie_frame_fn = movie_frame_fn or (frame_fn if frame_fn is not None else frames.ranked_gpu)
        self._frames: Dict[str, int] = {}
        self._choices: Dict[str, List[int]] = {}    # the best few of each video, for "Don't like this frame?"
        # the frame the user chose for a video (user, 2026-11-16), kept across sessions -- only while the
        # picker is the same version and the file the same one (size + time); anything older is forgotten
        self._chosen: Dict[str, int] = {}
        self._chosen_stamps: Dict[str, str] = {}
        try:
            saved = settings_store.load("autoconvert_frames")
            if saved.get("version") == frames.VERSION:
                for path, row in (saved.get("chosen") or {}).items():
                    if isinstance(row, dict) and isinstance(row.get("frame"), (int, float)) and row.get("stamp"):
                        self._chosen[str(path)] = int(row["frame"])
                        self._chosen_stamps[str(path)] = str(row["stamp"])
            elif saved:
                logger.info("Auto Convert: backdrop frames chosen under another picker version forgotten")
        except Exception:
            logger.exception("Auto Convert: the chosen backdrop frames could not be read")
        self._frames_asked: set = set()
        self._frame_lock = threading.Lock()
        # the Convergence popup's picture (relief.build: the frame's depth on the GPU, then its 3D view), once a
        # frame, while nothing else holds the GPU. None (tests): the popup says it has none.
        self._relief_fn = relief_fn
        self._relief_key = ""               # "<path>|<frame>" of the picture asked for / shown
        self._relief_state = ""             # "" | "working" | "ready" | "busy" | "failed"
        self._relief_note = ""
        self._relief_info: Dict[str, Any] = {}
        self._relief_obj: Any = None            # the Relief shown (its frame and depth: drawn again at a gamma)
        self._gamma_key = ""                    # "<relief key>|<depth level>" of the Gamma slider's pictures
        self._gamma_state = ""                  # "" | "working" | "ready"
        self._gamma_info: Dict[str, Any] = {}
        self._relief_lock = threading.Lock()
        self._depths: Dict[str, Dict[int, str]] = {}     # {movie: {frame: its depth PNG}} (parallax.py)
        self._depths_asked: set = set()
        self._colours: Dict[str, Dict[int, str]] = {}    # {movie: {frame: "#rrggbb"}} (parallax.colours)
        # the brightness (0..1) of the top of the frame behind the title bar -- its left (the name) and its right
        # (the buttons) apart: a bright sky on one side only is common -- per frame, read on a worker
        self._top_luma_fn = top_luma_fn or _top_luma
        self._header_dark = [False, False]
        self._header_lumas: Dict[str, Any] = {}
        self._header_asked: set = set()
        # each scene's length in seconds, for the strip (user, 2026-11-16: a segment per scene, as long as
        # the scene): read once per clip on a worker, by path
        self._length_fn = length_fn or _clip_seconds
        self._lengths: Dict[str, float] = {}
        self._measuring = False
        # ---- Cinema mode
        self._probe_fn = probe_fn
        self._disk_cache: Tuple[Any, str] = (None, "")
        for sig in (self.checksChanged, self.movieChanged, self.optionsChanged):
            sig.connect(self.diskChanged)
        self._simple = False
        self._recent: List[str] = []                # the movies picked lately, newest first (user, 2026-11-17)
        try:
            ui = settings_store.load("autoconvert_ui")
            self._simple = bool(ui.get("simple", False))
            self._recent = [str(p) for p in (ui.get("recent") or []) if isinstance(p, str)][:RECENT_MAX]
        except Exception:
            logger.exception("Auto Convert: its mode could not be read")
        self._taskbar = ("", 0.0)
        self._scenes: List[Dict[str, Any]] = []
        self._facts: Dict[str, Any] = {}
        self._now_source = ""
        self._movie: Dict[str, Any] = {}          # {"for": source, "facts": "1 h 52 min · 3840 × 1600 · HDR"}
        self._go_after_checks = False              # Convert: start as soon as the checks pass
        self._tried = False                        # Convert was pressed and the checks found problems
        #: the movie's aspect ratios (shapes.detect), on a worker thread
        self._shapes_fn = shapes_fn
        #: Scene Cut's Auto Crop as the run will have it (off: every clip keeps the movie's frame)
        self._auto_crop_fn = auto_crop_fn or self._scene_cut_crops
        self._shapes_state = ""            # "" | "looking" | "failed"
        self._shapes_error = ""
        self._shapes_gen = 0
        self._shapes_abort: Optional[threading.Event] = None
        #: the end credits to leave in 2D (credits.detect), on a worker thread too
        self._credits_fn = credits_fn
        self._credits_state = ""           # "" | "looking" | "failed"
        self._credits_error = ""
        self._credits_gen = 0
        self._credits_abort: Optional[threading.Event] = None
        #: the adapters onto this run's project and options, right before the sequencer begins
        self._retarget_fn = retarget_fn
        #: the checklist's stage-settings rows: [(title, callable -> "" or a problem)]
        self._settings_fn = settings_fn
        self._busy_fn: Callable[[], str] = busy_fn or (lambda: "")
        self._preflight_run = preflight_run
        self._seq = sequencer if sequencer is not None else Sequencer(adapters or {}, self)
        self._formats = _output_formats()
        # ---- options
        self._opts = Options()
        try:
            self._opts = Options.from_dict(settings_store.load(OWNER))
        except Exception:
            logger.exception("Auto Convert: its settings could not be read; starting from the defaults")
        self._store = QQmlPropertyMap(self)
        for key, value in self._opts.to_dict().items():
            self._store.insert(key, value)
        self._store.valueChanged.connect(self._on_store_written)
        # ---- checklist
        self._checks: List[preflight.Check] = []
        self._rows: List[Dict[str, Any]] = []
        self._checking = False
        self._gen = 0                       # bumped by every option change: a late answer for old options is dropped
        # ---- run
        self._journal: Optional[Journal] = None      # the run this session drives (or drove)
        self._preparing_again = False
        self._nav = "setup"
        self._run = self._run_values()
        self._view = self._compute_view()
        self._can_resume = False
        self._resume: Dict[str, Any] = {}
        q = Qt.ConnectionType.QueuedConnection
        self._sigAgain.connect(self._on_again, q)
        self._sigChecks.connect(self._on_checks, q)
        self._sigChecksFailed.connect(self._on_checks_failed, q)
        self._sigShapes.connect(self._on_shapes, q)
        self._sigShapesFailed.connect(self._on_shapes_failed, q)
        self._sigCredits.connect(self._on_credits, q)
        self._sigMovie.connect(self._on_movie, q)
        self._sigLengths.connect(self._on_lengths, q)
        self._sigHeader.connect(self._on_header, q)
        self._sigFrame.connect(self._on_frame, q)
        self._sigRelief.connect(self._on_relief, q)
        self._sigDepths.connect(self._on_depths, q)
        self._sigColours.connect(self._on_colours, q)
        self._sigGammaRelief.connect(self._on_gamma_relief, q)
        self._sigRegamma.connect(self._on_regamma, q)
        # the Depth / Convergence pictures drawn again at the run's gamma once it settles (CPU, ~2 s)
        self._regamma_timer = QTimer(self)
        self._regamma_timer.setSingleShot(True)
        self._regamma_timer.setInterval(500)
        self._regamma_timer.timeout.connect(self._regamma)
        self.optionsChanged.connect(lambda: self._regamma_timer.start() if self._relief_obj is not None else None)
        self._sigInfo.connect(self._on_info, q)
        self._seq.changed.connect(self._on_seq_changed)
        # the engine build: read every ENGINE_POLL_MS only while a run of ours goes on (the build's own state,
        # a dict copy; the page redraws only when its words change)
        self._engine: Dict[str, Any] = {}
        self._engine_timer = QTimer(self)
        self._engine_timer.setInterval(ENGINE_POLL_MS)
        self._engine_timer.timeout.connect(self._read_engine)
        self._seq.attention.connect(self._on_attention)
        self._seq.offered.connect(self._on_offered)
        self._seq.redoWanted.connect(self._put_back)
        self._seq.finished.connect(self._on_finished)
        self._refresh_resume()
        # opened in Cinema mode (it's remembered): wake it once the window is up, as switching it on does
        if self._simple:
            QTimer.singleShot(0, self._wake_simple)

    # ---- the guard -------------------------------------------------------------------------------------------

    def _safe(self, title: str, fn: Callable[..., Any], *args: Any, default: Any = None) -> Any:
        """fn(*args); an error is logged and said through `message`, never raised into QML."""
        try:
            return fn(*args)
        except Exception as e:
            logger.exception("Auto Convert: %s", title)
            try:
                self.message.emit("error", title, f"{e}" or e.__class__.__name__)
            except Exception:
                logger.exception("Auto Convert: could not report an error")
            return default

    # ---- options ---------------------------------------------------------------------------------------------

    def _get_options(self) -> Dict[str, Any]:
        return self._opts.to_dict()

    options = Property("QVariantMap", _get_options, notify=optionsChanged)
    #: the options as a property map, for the app's store-bound boxes (TextBox, SpinField)
    store = Property(QObject, lambda self: self._store, constant=True)
    def _problems(self) -> List[str]:
        out = list(self._opts.problems())
        if self._shapes_state == "looking":
            out.append("Looking for other aspect ratios in the movie...")
        if self._credits_state == "looking":
            out.append("Looking for the end credits...")
        return out

    optionProblems = Property("QVariantList", _problems, notify=optionsChanged)
    strengthModes = Property("QVariantList", lambda self: list(plan.STRENGTH_MODES), constant=True)
    convergenceModes = Property("QVariantList", lambda self: list(plan.CONVERGENCE_MODES), constant=True)
    orders = Property("QVariantList", lambda self: list(plan.ORDERS), constant=True)
    onFailChoices = Property("QVariantList", lambda self: list(plan.ON_FAIL), constant=True)
    outputFormats = Property("QVariantList", lambda self: list(self._formats), constant=True)
    clipStages = Property("QVariantList", lambda self: list(plan.CLIP_STAGES), constant=True)
    #: Advanced settings' Encoding lists (user, 2026-11-16), by option name
    encodingChoices = Property("QVariantMap", lambda self: {
        "depth_format": list(plan.DEPTH_FORMATS), "final_codec": list(plan.FINAL_CODECS),
        "final_container": list(plan.FINAL_CONTAINERS), "final_bit_depth": list(plan.FINAL_BIT_DEPTHS),
        "final_preset": list(plan.FINAL_PRESETS), "final_encoder": list(plan.FINAL_ENCODERS),
        "final_audio": list(plan.FINAL_AUDIO)}, constant=True)
    stageNames = Property("QVariantMap", lambda self: dict(STAGE_NAMES), constant=True)

    @Slot(str, "QVariant")
    def setOption(self, key: str, value: Any) -> None:
        self._safe("Couldn't change that option", self._set_option, key, value)

    def _set_option(self, key: str, value: Any) -> None:
        current = self._opts.to_dict()
        if key not in current:
            logger.warning("Auto Convert: no option %r; ignored", key)
            return
        given = _number(key, value)
        if isinstance(given, str) and isinstance(current[key], str) and key in ("source", "project_dir"):
            given = given.strip()
        changes = {key: given}
        if key == "source" and given != current["source"]:
            changes.update(movie_shapes=[], movie_shapes_for="",   # another movie: its shapes looked at again
                           credits_found=[], credits_for="")
            # Cinema mode asks for no folder: one beside the movie, named for it (Advanced can change it). It
            # follows the movie while it's still the last movie's own (user, 2026-11-16: Start on another movie
            # reopened the last one's finished run -- its folder had stayed); a folder picked by hand stays.
            old = current["project_dir"]
            if given and (not old or (current["source"] and _same_path(old, auto_project(current["source"])))):
                changes["project_dir"] = auto_project(given)
        opts = Options.from_dict(dict(current, **changes))
        got = getattr(opts, key)
        if got != given or isinstance(given, bool) != isinstance(got, bool):
            self.fieldRejected.emit(key)
        self._store.insert(key, got)             # the box shows what was kept (insert: no valueChanged back)
        if opts == self._opts:
            return
        self._take_options(opts)
        if key in ("project_dir", "source"):     # Resume is only for this movie's run in this folder
            self._refresh_resume()
        if key == "source" and got:
            self._remember(got)
        if key == "source":
            self._detect_shapes(False)
            self._read_movie()
            self._check_header()
        if key in ("source", "credits_2d"):
            self._look_for_credits(False)

    def _project(self) -> str:
        """The run's own folder for the options on screen (movie_folder in the Output folder)."""
        return movie_folder(self._opts.project_dir, self._opts.source)

    def _take_options(self, opts: Options) -> None:
        """New options in: the store, the file, a checklist made for the old ones dropped."""
        for k, v in opts.to_dict().items():
            if self._store.value(k) != v:
                self._store.insert(k, v)
        self._opts = opts
        self._gen += 1
        if self._checks or self._checking:
            self._checks, self._rows = [], []    # rows for other options say nothing about these
            self._checking = False
            self.checksChanged.emit()
        try:
            settings_store.save(OWNER, opts.to_dict())
        except Exception:
            logger.exception("Auto Convert: its settings could not be saved")
        self.optionsChanged.emit()
        self.movieChanged.emit()                 # the title falls back to the file name until the movie is read

    @Slot(str, str, str)
    def setShapeSize(self, which: str, shape: str, size: str) -> None:
        """One other shape's size: `which` "dc" or "inpaint", size "WxH" ("" = the stage's Auto Size pick)."""
        self._safe("Couldn't change that size", self._set_shape_size, which, shape, size)

    def _set_shape_size(self, which: str, shape: str, size: str) -> None:
        key = "dc_shape_sizes" if which == "dc" else "inpaint_shape_sizes"
        sizes = dict(getattr(self._opts, key))
        if size:
            sizes[str(shape)] = str(size)
        else:
            sizes.pop(str(shape), None)
        self._set_option(key, sizes)

    def _set_many(self, changes: Dict[str, Any]) -> None:
        """Several options at once (the simple controls set a few together)."""
        opts = Options.from_dict(dict(self._opts.to_dict(), **changes))
        if opts != self._opts:
            self._take_options(opts)

    # ---- Cinema mode: the simple page (user, 2026-11-16) --------------------------------------------------

    simpleMode = Property(bool, lambda self: self._simple, notify=modeChanged)

    @Slot(bool)
    def setSimpleMode(self, on: bool) -> None:
        on = bool(on)
        if on == self._simple:
            return
        self._simple = on
        self._save_ui()
        self.modeChanged.emit()
        if on:
            self._wake_simple()

    def _save_ui(self) -> None:
        try:
            settings_store.save("autoconvert_ui", {"simple": self._simple, "recent": list(self._recent)})
        except Exception:
            logger.exception("Auto Convert: its mode could not be saved")

    # ---- recent movies (user, 2026-11-17) ----

    def _remember(self, path: str) -> None:
        path = str(path).replace("\\", "/")
        recent = [path] + [p for p in self._recent if not _same_path(p, path)]
        recent = recent[:RECENT_MAX]
        if recent != self._recent:
            self._recent = recent
            self._save_ui()
            self.recentChanged.emit()

    def _recent_rows(self) -> List[Dict[str, Any]]:
        rows = []
        for p in self._recent:
            stem = os.path.splitext(os.path.basename(p))[0]
            info = library.load(p) if os.path.isfile(p) else {}
            rows.append({"path": p, "title": (info or {}).get("title") or library.display_name(stem),
                         "here": os.path.isfile(p), "current": _same_path(p, self._opts.source)})
        return rows

    recentMovies = Property("QVariantList", _recent_rows, notify=recentChanged)

    @Slot(str)
    def forgetRecent(self, path: str) -> None:
        recent = [p for p in self._recent if not _same_path(p, path)]
        if recent != self._recent:
            self._recent = recent
            self._save_ui()
            self.recentChanged.emit()

    @Slot(str, result=bool)
    def dropMovie(self, url_or_path: str) -> bool:
        """A file dropped on the page (a file:/// URL or a path): taken as the movie when it is a video."""
        text = str(url_or_path or "")
        if text.startswith("file:"):
            text = QUrl(text).toLocalFile()
        text = text.replace("\\", "/")
        if not os.path.isfile(text) or os.path.splitext(text)[1].lower() not in MOVIE_EXTS:
            self.message.emit("warning", "Not a movie", "Drop a video file (" + ", ".join(sorted(MOVIE_EXTS)) + ").")
            return False
        if self._seq.is_busy():
            return False
        self.setOption("source", text)
        return True

    def _wake_simple(self) -> None:
        """Cinema mode showing: its movie read, its shapes, the scenes, the backdrop's frame picked. Also when
        Studio opens in it (the mode is remembered): nothing ran then until the mode was switched (user,
        2026-11-16: the backdrop stayed on its first frame, "Don't like this frame?" never had any)."""
        if not self._simple:
            return
        self.detectShapes()
        self._safe("Couldn't look for the end credits", self._look_for_credits, False)
        self._read_movie()
        self._sync_scenes()
        self._check_header()

    @Slot()
    def pickBackdrop(self) -> None:
        """The backdrop's frames picked now if they aren't (yet): "Don't like this frame?" asks as it opens."""
        self._safe("Couldn't look for other frames", self._pick_frame, self._backdrop_path())

    #: Depth (0..1): Auto 3D's range from one slider -- Mid 15..70, Min 0.35 and Max 1.9 times Mid (all at
    #: most plan.MAX_DISPARITY: Options.from_dict holds them to it)
    def _depth(self) -> float:
        o = self._opts
        if o.strength_mode != "auto":
            return max(0.0, min(1.0, (float(o.disparity) - 15) / 55))
        return max(0.0, min(1.0, (float(o.auto_mid) - 15) / 55))

    depthAmount = Property(float, _depth, notify=optionsChanged)

    @Slot(float)
    def setDepthAmount(self, amount: float) -> None:
        self._safe("Couldn't change the depth", self._set_depth, amount)

    def _set_depth(self, amount: float) -> None:
        mid = round(15 + 55 * max(0.0, min(1.0, float(amount))))
        if self._opts.strength_mode != "auto":
            self._set_many({"disparity": float(mid)})
        else:
            self._set_many({"auto_mid": float(mid), "auto_min": float(max(1, round(mid * 0.35))),
                            "auto_max": float(round(mid * 1.9))})

    #: Comes out of the screen: 0 Peak (the nearest at the screen: nothing comes out), 0.5 Hybrid, 1 Average;
    #: -1 while Convergence is Fixed (Advanced settings own it then)
    _POP = {"Peak": 0.0, "Hybrid": 0.5, "Average": 1.0}

    popAmount = Property(float, lambda self: self._POP.get(self._opts.convergence_mode, -1.0), notify=optionsChanged)

    @Slot(float)
    def setPopAmount(self, amount: float) -> None:
        mode = min(self._POP, key=lambda m: abs(self._POP[m] - float(amount)))
        self.setOption("convergence_mode", mode)

    #: For: what it's watched on -> Merging's output format; -1 for any other format (Advanced owns it)
    #: the finished movie's 3D format: the page's cards, in plan.FINAL_LAYOUTS' order (user, 2026-11-16)
    finalLayouts = Property("QVariantList", lambda self: list(plan.FINAL_LAYOUTS), constant=True)

    qualities = Property("QVariantList", lambda self: list(plan.QUALITIES[1:]), constant=True)

    # ---- Inpainting V2 as the higher-quality Inpaint engine (user, 2026-12-14) ----
    #: the offload drop-down's entries, "auto" (MMGP streaming) first
    v2Offloads = Property("QVariantList", lambda self: list(plan.V2_OFFLOADS), constant=True)

    def _v2_plan(self) -> Dict[str, Any]:
        """What a V2 run on this PC's card would set: {gb (0 unknown), offload, steps, tiles, note, ready}."""
        from studio.autoconvert import v2_auto
        try:
            gb = v2_auto.card_gb()
            values, notes = v2_auto.settings_for(self._opts, gb, v2_auto.fp8_installed())
            from studio.stages.inpainting_v2.controller import weights_installed
            ready = bool(weights_installed())
        except Exception:
            logger.exception("Auto Convert: V2's settings for this card couldn't be worked out")
            return {"gb": 0.0, "offload": v2_auto.MMGP, "steps": int(self._opts.v2_steps), "tiles": 2,
                    "note": "", "ready": False}
        return {"gb": float(gb or 0.0), "offload": values["offload_mode"], "steps": int(values["inference_steps"]),
                "tiles": int(values["tile_num"]), "note": notes[0] if notes else "", "ready": ready}

    v2Plan = Property("QVariantMap", lambda self: self._v2_plan(), notify=optionsChanged)

    # ---- how long it will take, before Convert (user, 2026-12-14: "a time estimate ... that adjusts depending on
    # the settings"; timing.py) ----
    def _stage_values(self) -> Dict[str, Dict[str, Any]]:
        """The DepthCrafter / Inpainting / Inpainting V2 pages' settings as they are now (their saved file without
        the app's controllers: the tests' stand-ins)."""
        ads = getattr(self._seq, "_adapters", {}) or {}
        ctls = {"depthcrafter": getattr(ads.get("depthcrafter"), "ctl", None)}
        ip = ads.get("inpainting")
        ctls["inpainting"] = getattr(getattr(ip, "v1", ip), "ctl", None)
        ctls["inpainting_v2"] = getattr(getattr(ip, "v2", None), "ctl", None)
        out: Dict[str, Dict[str, Any]] = {}
        for owner, ctl in ctls.items():
            try:
                out[owner] = dict(ctl._values()) if ctl is not None and hasattr(ctl, "_values") \
                    else dict(settings_store.load(owner) or {})
            except Exception:
                out[owner] = {}
        return out

    def _estimate(self, opts: Options, scene_frames: Optional[List[int]] = None) -> Optional[Dict[str, Any]]:
        """timing.estimate for these options on the movie read (None until it has been, or for another movie);
        `scene_frames`: a test run's scenes as cut."""
        from studio.autoconvert import timing, v2_auto
        probe = self._movie.get("probe") if self._movie.get("for") == opts.source else None
        if not probe:
            return None
        try:
            def rates(owner: str, names: Dict[str, str]) -> Dict[str, Any]:
                saved = settings_store.load(owner) or {}
                return {k: dict(saved.get(n) or {}) for k, n in names.items()}
            values = self._stage_values()
            dc_rates = rates("depthcrafter_eta", {"head": "head_seconds_per_frame", "tail": "tail_seconds_per_frame",
                                                  "step": "step_seconds_per_frame"})
            inp_rates = rates("inpainting_eta", {"tail": "tail_seconds_per_frame"})
            eight_bit = False
            if opts.v2:
                from studio.stages.inpainting_v2.int8_matmul import math_kind
                kind = math_kind()
                v2v = values.get("inpainting_v2") or {}
                eight_bit = bool(v2v.get("use_int8_matmul")) if kind == "int8" else bool(v2v.get("use_fp8_matmul", True)) and kind == "fp8"
            from studio import inpaint_speed
            scale, self._speed_from = inpaint_speed.scale(inpaint_speed.engine_key(opts.v2, values.get("inpainting")))
            return timing.estimate(opts, probe, values, card_gb=v2_auto.card_gb(), inpaint_scale=scale,
                                   card_scale=inpaint_speed.card_scale(inpaint_speed.card_name()) or 1.0,
                                   dc_rates=dc_rates, inpaint_rates=inp_rates,
                                   fp8_installed=v2_auto.fp8_installed() if opts.v2 else False,
                                   eight_bit=eight_bit, scene_frames=scene_frames)
        except Exception:
            logger.exception("Auto Convert: no time estimate")
            return None

    def _run_prior(self, j: Journal) -> Optional[Dict[str, Any]]:
        """The estimate for the run `j` (its own options: a test run's scenes, its range, V1 or V2), worked out once
        a run and kept -- the time left starts from it (simple.remaining's `prior`)."""
        cut = _trial_frames(j) if j.options.trial and j.clips else None
        try:
            key = (id(j), json.dumps(j.options.to_dict(), sort_keys=True, default=str),
                   self._movie.get("for") if self._movie.get("probe") else None, tuple(cut or ()))
        except Exception:
            return None
        if getattr(self, "_prior_key", None) != key:
            self._prior_key = key
            self._prior = self._estimate(j.options, cut)
        return self._prior

    def _time_estimate(self) -> Dict[str, Any]:
        """{text, tip, seconds}: "" text until the movie has been read."""
        from studio.autoconvert import timing
        got = self._estimate(self._opts)
        if not got:
            return {"text": "", "tip": "", "seconds": -1.0}
        names = (("scenecut", "Finding the scenes"), ("depthcrafter", "Depth maps"), ("prepare", "Each scene's 3D"),
                 ("splatting", "Splatting"), ("inpainting", "Inpainting V2" if self._opts.v2 else "Inpainting"),
                 ("merging", "Merging"), ("final", "Joining the movie"))
        lines = [f"{label}: {timing.text(got['stages'][k])[6:]}" for k, label in names if got["stages"].get(k, 0) > 0]
        what = (f"{self._opts.trial_scenes} test scene{'s' if self._opts.trial_scenes != 1 else ''}" if self._opts.trial
                else f"about {got['scenes']} scenes")
        tip = (f"A rough estimate for {what} on this PC, from the speeds its stages have run at; it follows the settings "
               "-- Inpaint Quality and Engine, V2's steps and offload, the depth and inpaint sizes. Once the run is "
               "going, the time left is worked out from the run itself.\n\n" + "\n".join(lines))
        if getattr(self, "_speed_from", "learned") != "learned":
            tip = (f"A rough estimate for {what} on this PC, from the speeds its stages have run at; it follows the settings "
                   "-- Inpaint Quality and Engine, V2's steps and offload, the depth and inpaint sizes. Once the run is "
                   "going, the time left is worked out from the run itself.\n\nInpainting is a guess for your graphics "
                   "card until it has run here once. Try a few scenes first and Studio learns its real speed.\n\n"
                   + "\n".join(lines))
        return {"text": timing.text(got["seconds"]), "tip": tip, "seconds": float(got["seconds"])}

    # (diskChanged: the options, the movie read, the checks -- as the disk figure)
    timeEstimate = Property("QVariantMap", lambda self: self._time_estimate(), notify=diskChanged)

    # the movie: its name and what it is, for the page's title -- the file's own title tag when it has one
    # (user, 2026-11-16), else the file name
    def _movie_title(self) -> str:
        if not self._opts.source:
            return ""
        found = self._info.get(self._opts.source) or {}
        ep = self._episode()
        if found.get("title") and not ep:
            return found["title"]
        tag = self._movie.get("title", "") if self._movie.get("for") == self._opts.source else ""
        stem = os.path.splitext(os.path.basename(self._opts.source))[0]
        if ep:
            # a TV episode: its show, then its own title (user, 2026-11-19: only the episode's title showed)
            show = found.get("title") or ep["show"]
            return f"{show} – {ep['title']}" if ep["title"] else show
        # not found on Wikipedia: the file's own title, or its name, CLEANED -- never the raw release name
        # (user, 2026-11-16: "some movies still show the raw file name in the title")
        return library.display_name(stem, tag)

    def _episode(self) -> Optional[Dict[str, str]]:
        """library.episode for the movie on the page (its name and its tags as read), None for a film."""
        if not self._opts.source:
            return None
        mine = self._movie.get("for") == self._opts.source
        stem = os.path.splitext(os.path.basename(self._opts.source))[0]
        return library.episode(stem, self._movie.get("title", "") if mine else "",
                               self._movie.get("show", "") if mine else "")

    movieTitle = Property(str, _movie_title, notify=movieChanged)
    def _movie_facts(self) -> str:
        if self._movie.get("for") != self._opts.source:
            return ""
        year = (self._info.get(self._opts.source) or {}).get("year", "")
        ep = self._episode()
        code = ep["code"] if ep else ""
        return "  ·  ".join(x for x in (code, year, self._movie.get("facts", "")) if x)

    movieFacts = Property(str, _movie_facts, notify=movieChanged)

    def _read_movie(self) -> None:
        source = self._opts.source
        if not source or not os.path.isfile(source) or self._movie.get("for") == source:
            return
        fn = self._probe_fn

        def work() -> None:
            try:
                self._sigMovie.emit(source, fn(source))
            except Exception:
                logger.exception("Auto Convert: the movie couldn't be read")

        threading.Thread(target=work, name="autoconvert-movie", daemon=True).start()

    def _on_movie(self, source: str, facts: Any) -> None:
        parts = []
        f = facts or {}
        if f.get("duration"):
            parts.append(simple.duration_text(float(f["duration"])))
        if f.get("width") and f.get("height"):
            parts.append(f"{f['width']} × {f['height']}")
        if str(f.get("color_transfer") or "") in ("smpte2084", "arib-std-b67"):
            parts.append("HDR")
        if len(self._opts.movie_shapes) > 1:
            parts.append(" + ".join(self._opts.movie_shapes))
        elif self._opts.movie_shapes:
            parts.append(self._opts.movie_shapes[0])
        self._movie = {"for": source, "facts": "  ·  ".join(parts), "title": str(f.get("title") or "").strip(),
                       "show": str(f.get("show") or "").strip(), "probe": dict(f)}
        self.movieChanged.emit()
        self._fetch_info(source, self._movie["title"])

    # ---- the movie's year, title, description and poster (user, 2026-11-16; library.py) ------------------

    def _info_for(self, path: str) -> Dict[str, Any]:
        if path and path not in self._info:
            self._info[path] = library.load(path)
        return self._info.get(path, {})

    def _movie_info(self) -> Dict[str, Any]:
        src = self._opts.source
        if not src:
            return {}
        d = self._info_for(src)
        poster = library.poster_path(src)
        return {"title": d.get("title", ""), "year": d.get("year", ""), "description": d.get("description", ""),
                "url": d.get("url", ""), "posterFrom": d.get("poster_from", ""),
                "fileHasPoster": bool(d.get("file_has_poster")),
                # a new URL whenever the copy changes: Qt keeps pictures by URL
                "poster": (QUrl.fromLocalFile(poster).toString() + f"?v={int(d.get('poster_time', 0) * 1000)}")
                          if poster else "",
                "looking": src in self._info_asked}

    movieInfo = Property("QVariantMap", _movie_info, notify=movieChanged)

    def _fetch_info(self, source: str, tag_title: str = "", force_lookup: bool = False) -> None:
        """Once per movie, on a worker: Wikipedia's year / title / description (while look_up_movie is on;
        a film not found is tried again a day later) and the movie file's own cover art, copied into Studio."""
        if not source or source in self._info_asked or not os.path.isfile(source):
            return
        kept = self._info_for(source)
        want_lookup = self._opts.look_up_movie and (force_lookup or not kept.get("looked_up") or (
            not kept.get("title") and time.time() - float(kept.get("looked_up") or 0) > 86400) or (
            kept.get("title") and kept.get("description_kind") != library.DESCRIPTION_KIND))
        want_poster = "poster_from" not in kept
        if not want_lookup and not want_poster:
            return
        self._info_asked.add(source)
        self.movieChanged.emit()
        lookup, file_poster = self._lookup_fn, self._file_poster_fn
        stem = os.path.splitext(os.path.basename(source))[0]

        ep = library.episode(stem, tag_title, self._movie.get("show", "") if self._movie.get("for") == source else "")

        def work() -> None:
            try:
                if want_lookup:
                    q = library.search_name(stem, tag_title)
                    try:
                        if ep:
                            # a TV episode: the SHOW, as a TV series (its episode title found no film)
                            try:
                                found = lookup(ep["show"], "", tv=True) or {}
                            except TypeError:          # a lookup without tv (the tests' own)
                                found = lookup(ep["show"], "") or {}
                        else:
                            found = lookup(q["name"], q["year"]) or {}
                    except Exception as e:
                        logger.info("Auto Convert: Wikipedia didn't answer for %r: %s", q["name"], e)
                        found = None
                    if found is not None:          # an answer (found or not): don't ask again today
                        library.save(source, dict(found and {k: found.get(k, "") for k in
                                                              ("title", "year", "description", "url")} or
                                                  {"title": "", "year": "", "description": "", "url": ""},
                                                  looked_up=time.time(), description_kind=library.DESCRIPTION_KIND))
                    # on the page at once: the poster below can take a moment (user, 2026-11-16: the file
                    # name showed while the cover art was still being read)
                    self._sigInfo.emit(source, dict(library.load(source), _more=want_poster))
                if want_poster:
                    raw = file_poster(source, library.folder(source))
                    library.save(source, {"file_has_poster": bool(raw)})
                    if not (raw and library.keep_poster(source, raw, "file")):
                        library.save(source, {"poster_from": kept.get("poster_from_before") or "none"}
                                     if not library.poster_path(source) else {"poster_from": "user"})
            except Exception:
                logger.warning("Auto Convert: the movie's info couldn't be kept", exc_info=True)
            self._sigInfo.emit(source, library.load(source))

        threading.Thread(target=work, name="autoconvert-info", daemon=True).start()

    def _on_info(self, source: str, data: Any) -> None:
        data = dict(data or {})
        if not data.pop("_more", False):          # the worker's last word for this movie
            self._info_asked.discard(source)
        self._info[source] = data
        self.movieChanged.emit()

    @Slot(str)
    def choosePoster(self, image_path: str) -> None:
        """A picture the user picked as the movie's poster: COPIED into Studio (the original may go)."""
        src = self._opts.source
        if not src or not image_path:
            return
        got = self._safe("Couldn't use that picture", library.keep_poster, src, image_path.replace("\\", "/"), "user")
        if not got:
            self.message.emit("warning", "Not a picture", "That file couldn't be read as a picture.")
        self._info[src] = library.load(src)
        self.movieChanged.emit()

    @Slot()
    def usePosterFromFile(self) -> None:
        """The cover art inside the movie file again (when it has some)."""
        src = self._opts.source
        if not src:
            return
        library.clear(src, "poster_from")          # not tried yet: the worker takes the file's again
        self._info[src] = library.load(src)
        self._fetch_info(src, self._movie.get("title", "") if self._movie.get("for") == src else "")

    @Slot()
    def removePoster(self) -> None:
        src = self._opts.source
        if not src:
            return
        self._safe("Couldn't remove the poster", library.forget_poster, src)
        self._info[src] = library.load(src)
        self.movieChanged.emit()

    @Slot()
    def lookUpAgain(self) -> None:
        """Wikipedia asked again for this movie (Advanced settings' switch turned on, or a retry)."""
        src = self._opts.source
        if src:
            self._fetch_info(src, self._movie.get("title", "") if self._movie.get("for") == src else "", True)

    # Convert: the checklist first, then the start -- the page shows only what stops it
    convertTried = Property(bool, lambda self: self._tried, notify=checksChanged)
    blockers = Property("QVariantList", lambda self: [dict(r) for r in self._rows if r["state"] == "fail"]
                        if self._tried else [], notify=checksChanged)

    @Slot()
    def convert(self) -> None:
        self._safe("Couldn't start Auto Convert", self._convert, False)

    @Slot()
    def tryScenes(self) -> None:
        """Convert, the test scenes first (user, 2026-11-17): a few scenes through every step, then a pause."""
        self._safe("Couldn't start Auto Convert", self._convert, True)

    def _convert(self, trial: bool = False) -> None:
        if self._seq.is_busy():
            return
        if bool(self._opts.trial) != bool(trial):
            self._set_many({"trial": bool(trial)})     # for this start only: a later Convert is a whole one
        problems = self._problems()
        if problems:
            self.message.emit("warning", "Not ready to start", problems[0])
            return
        self._go_after_checks = True
        self._tried = False
        self._checks, self._rows = [], []
        self.checksChanged.emit()
        self._run_checks()

    @Slot()
    def dismissBlockers(self) -> None:
        if self._tried:
            self._tried = False
            self.checksChanged.emit()

    # the run, as the page shows it
    scenes = Property("QVariantList", lambda self: list(self._scenes), notify=sceneChanged)
    runFacts = Property("QVariantMap", lambda self: dict(self._facts), notify=sceneChanged)
    nowSource = Property(str, lambda self: self._now_source, notify=sceneChanged)

    def _shown_journal(self) -> Optional[Journal]:
        return self._journal

    def _sync_scenes(self) -> None:
        j = self._shown_journal()
        if j is None:
            new_scenes, new_facts, now_src = [], {}, ""
        else:
            live = self._seq.live() if self._seq.journal is j else {}
            new_scenes = simple.scenes(j, live)
            for sc in new_scenes:
                sc["len"] = self._lengths.get(sc["clip"], 0.0)
            new_facts = simple.facts(j, live=live, prior=self._run_prior(j))
            now_clip = next((x["clip"] for x in new_scenes if x["state"] == "now"), "")
            # the scene in hand; between scenes (or paused) the last one stays, so the picture never jumps back
            # to the movie's own frame
            now_src = self._now_source if (not now_clip or now_clip == self._facts.get("_now")) else ""
            if now_clip and not now_src:
                now_src = self._scene_file(now_clip, "source")
            if not now_clip:
                now_clip = self._facts.get("_now", "")
            new_facts["_now"] = now_clip
        if (new_scenes, new_facts, now_src) != (self._scenes, self._facts, self._now_source):
            self._scenes, self._facts, self._now_source = new_scenes, new_facts, now_src
            self.sceneChanged.emit()
        self._sync_taskbar()
        self._check_header()
        if j is not None:
            self._measure([sc["clip"] for sc in new_scenes if sc["clip"] not in self._lengths])

    def _measure(self, clips: List[str]) -> None:
        """The scenes' lengths, read on a worker (one ffprobe a clip, once); the strip draws equal segments
        until they come back."""
        if not clips or self._measuring:
            return
        self._measuring = True
        # the project read here; the worker touches no Qt object, only the files (one listing for them all)
        project = self._journal.options.project_dir if self._journal is not None else self._project()
        fn = self._length_fn

        def work() -> None:
            got: Dict[str, float] = {}
            try:
                from studio.autoconvert import project as P
                index = P.ClipIndex(project)
                for clip in clips:
                    try:
                        path = P.clip_outputs(project, clip, index).get("source", "")
                        got[clip] = float(fn(path)) if path else 0.0
                    except Exception:
                        got[clip] = 0.0
            except Exception:
                logger.exception("Auto Convert: the scenes' lengths couldn't be read")
            finally:
                self._sigLengths.emit(got)

        threading.Thread(target=work, name="autoconvert-lengths", daemon=True).start()

    def _on_lengths(self, got: Any) -> None:
        self._measuring = False
        self._lengths.update({str(k): float(v) for k, v in dict(got or {}).items()})
        self._safe("Couldn't show the scenes", self._sync_scenes)

    def _scene_file(self, clip: str, which: str) -> str:
        try:
            from studio.autoconvert import project as P
            return P.clip_outputs(self._project() if self._journal is None else
                                  self._journal.options.project_dir, clip).get(which, "")
        except Exception:
            logger.debug("Auto Convert: no %s for %s", which, clip, exc_info=True)
            return ""

    @Slot(str, result="QVariantMap")
    def sceneFiles(self, clip: str) -> Dict[str, str]:
        """A scene's files (its source clip, its merged 3D clip...) for the page's scene card."""
        try:
            from studio.autoconvert import project as P
            project = self._journal.options.project_dir if self._journal is not None else self._project()
            return P.clip_outputs(project, str(clip))
        except Exception:
            logger.exception("Auto Convert: %s's files couldn't be found", clip)
            return {}

    @Slot(result="QVariantList")
    def finishedScenes(self) -> List[Dict[str, str]]:
        """The scenes in 3D so far, in order: {clip, source, merged} -- the finished-scenes page."""
        try:
            from studio.autoconvert import project as P
            project = self._journal.options.project_dir if self._journal is not None else self._project()
            index = P.ClipIndex(project)
            out = []
            for sc in self._scenes:
                if sc["state"] != "done":
                    continue
                files = P.clip_outputs(project, sc["clip"], index)
                if files.get("merged"):
                    out.append({"clip": sc["clip"], "source": files.get("source", ""), "merged": files["merged"]})
            return out
        except Exception:
            logger.exception("Auto Convert: the finished scenes couldn't be listed")
            return []

    @Slot(str)
    def openPath(self, path: str) -> None:
        """A finished scene in the system's player, or a folder in Explorer."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if path and os.path.exists(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    @Slot()
    def openProject(self) -> None:
        project = self._journal.options.project_dir if self._journal is not None else self._project()
        self.openPath(project)

    # ---- the title bar over the frame: black text on a bright top (user, 2026-11-16) ----------------------

    #: black text over a bright top: the name (left) and the buttons (right) each on their own
    titleDark = Property(bool, lambda self: self._header_dark[0] and not self._motion, notify=headerChanged)
    captionsDark = Property(bool, lambda self: self._header_dark[1] and not self._motion, notify=headerChanged)
    headerDark = Property(bool, lambda self: any(self._header_dark) and not self._motion, notify=headerChanged)

    # the setup page's frames moving (user, 2026-12-14: "animate the background frames in the setup page"): the top
    # was measured on one frame, so while they cycle the title bar stays white over its shade, readable on any
    _motion = False

    @Slot(bool)
    def setBackdropMotion(self, on: bool) -> None:
        if bool(on) != self._motion:
            self._motion = bool(on)
            self.headerChanged.emit()

    def _backdrop_path(self) -> str:
        """The video whose frame is behind the title bar now: the scene in hand while the run shows, else the
        movie."""
        if self._view == "progress" and self._now_source:
            return self._now_source
        return self._opts.source or ""

    #: {video path: its frame number} -- the one the user chose, else the picked one (-1: none could be
    #: picked, the 40 % frame stays)
    def _backdrop_frames(self) -> Dict[str, int]:
        out = dict(self._frames)
        for path, frame in self._chosen.items():
            if self._chosen_stamps.get(path) == frames.stamp(path):    # the same file it was chosen for
                out[path] = frame
        return out

    backdropFrames = Property("QVariantMap", _backdrop_frames, notify=framesChanged)
    #: {video path: [frame numbers]}: the best few, best first -- what "Don't like this frame?" offers
    backdropChoices = Property("QVariantMap", lambda self: {k: list(v) for k, v in self._choices.items()},
                               notify=framesChanged)

    @Slot(str, int)
    def chooseBackdrop(self, path: str, frame: int) -> None:
        """The user's own frame for this video (from "Don't like this frame?"), remembered."""
        if not path:
            return
        self._chosen[str(path)] = int(frame)
        self._chosen_stamps[str(path)] = frames.stamp(path)
        try:
            settings_store.save("autoconvert_frames", {
                "version": frames.VERSION,
                "chosen": {p: {"frame": f, "stamp": self._chosen_stamps.get(p, "")} for p, f in self._chosen.items()}})
        except Exception:
            logger.exception("Auto Convert: the chosen backdrop frame could not be saved")
        self.framesChanged.emit()
        self._maybe_relief()

    def _pick_frame(self, path: str) -> None:
        if not path or path in self._frames or path in self._frames_asked or not os.path.isfile(path):
            return
        self._frames_asked.add(path)
        movie = path == self._opts.source
        n = frames.MOVIE_CANDIDATES if movie else frames.SCENE_CANDIDATES
        # the GPU only for the movie, and only while no run of ours and no stage job holds it
        gpu_free = movie and self._view != "progress" and not self._run.get("busy") and not self._busy_fn()
        fn, lock = (self._movie_frame_fn if gpu_free else self._frame_fn), self._frame_lock

        def work() -> None:
            got: List[int] = []
            with lock:
                try:
                    out = fn(path, n)
                    got = [int(out)] if isinstance(out, (int, float)) else [int(x) for x in out or []]
                except Exception:
                    logger.warning("Auto Convert: no backdrop frame picked for %s", path, exc_info=True)
            self._sigFrame.emit(path, got)

        threading.Thread(target=work, name="autoconvert-frame", daemon=True).start()

    def _on_frame(self, path: str, ranked: Any) -> None:
        self._frames_asked.discard(path)
        ranked = [int(f) for f in ranked or [] if int(f) >= 0]
        self._frames[path] = ranked[0] if ranked else -1
        self._choices[path] = ranked[:frames.CHOICES]
        self.framesChanged.emit()
        if path == self._opts.source:
            self._maybe_relief()
            self._maybe_depths(path)

    # ---- the Convergence popup's 3D picture (user, 2026-11-17) -----------------------------------------------

    def _relief_target(self) -> Tuple[str, int]:
        path = self._opts.source or ""
        return path, int(self._backdrop_frames().get(path, -1)) if path else -1

    def _gpu_free(self) -> bool:
        return self._view != "progress" and not self._run.get("busy") and not self._busy_fn()

    def _relief_values(self) -> Dict[str, Any]:
        out = {"state": self._relief_state, "note": self._relief_note}
        if self._relief_state == "ready":
            out.update(self._relief_info)
        return out

    #: {state: "" | "working" | "ready" | "busy" | "failed", note, and when ready: key (the image provider's
    #: id), depths (the disparities of the levels: pictures "<key>/depth/<i>" + "<key>/level/<i>"), quads (per
    #: level: relief.STEPS x 4 corners x (x, y), 0..1), average / peak (this frame's depth levels)}
    reliefInfo = Property("QVariantMap", _relief_values, notify=reliefChanged)

    def _maybe_relief(self) -> None:
        """Worked out ahead while Cinema mode shows the movie and the GPU is free: the popup opens at once."""
        if self._simple and self._relief_fn is not None and self._gpu_free():
            self.wantRelief()

    # ---- the setup page's frames in 3D (user, 2026-12-14; parallax.py) ----------------------------------------------
    def _maybe_depths(self, path: str) -> None:
        """Each slideshow frame's depth, worked out once on a worker while Cinema mode shows the movie and the GPU is
        free (as the Convergence picture: the same lock, so the two never load VDA at once)."""
        from studio.autoconvert import parallax
        frames_ = list(self._choices.get(path) or [])
        if not frames_ or not self._simple:
            return
        have = parallax.known(path, frames_)
        if have != self._depths.get(path):
            self._depths[path] = have
            self.depthsChanged.emit()
        if path not in self._colours:                   # each frame's colour: no GPU, a small frame each
            self._colours[path] = {}

            def colour_work() -> None:
                got: Dict[int, str] = {}
                try:
                    got = parallax.colours(path, frames_)
                except Exception:
                    logger.debug("Auto Convert: no colours for the backdrop's frames of %s", path, exc_info=True)
                self._sigColours.emit(path, got)

            threading.Thread(target=colour_work, name="autoconvert-colours", daemon=True).start()
        if len(have) == len(frames_) or path in self._depths_asked or not self._gpu_free():
            return
        self._depths_asked.add(path)
        lock = self._relief_lock

        def work() -> None:
            got: Dict[int, str] = {}
            with lock:
                try:
                    got = parallax.build(path, frames_)
                except Exception:
                    logger.warning("Auto Convert: no depth for the backdrop's frames of %s", path, exc_info=True)
            self._sigDepths.emit(path, got)

        threading.Thread(target=work, name="autoconvert-depths", daemon=True).start()

    def _on_depths(self, path: str, got: Any) -> None:
        self._depths_asked.discard(path)
        if got:
            self._depths[path] = {int(k): str(v) for k, v in dict(got).items()}
            self.depthsChanged.emit()

    def _on_colours(self, path: str, got: Any) -> None:
        self._colours[path] = {int(k): str(v) for k, v in dict(got or {}).items()}
        self.depthsChanged.emit()

    #: {movie: {frame: "#rrggbb"}} -- QML's map keys are strings
    backdropColors = Property("QVariantMap", lambda self: {
        p: {str(f): c for f, c in d.items()} for p, d in self._colours.items()}, notify=depthsChanged)

    #: {movie: {frame: "file:///...png"}} -- QML's map keys are strings
    backdropDepths = Property("QVariantMap", lambda self: {
        p: {str(f): QUrl.fromLocalFile(v).toString() for f, v in d.items()} for p, d in self._depths.items()},
        notify=depthsChanged)

    @Slot()
    def wantRelief(self) -> None:
        """The popup is opening (or about to): its picture for the backdrop's frame now, if it isn't (being)
        made. Not while a run or a stage job holds the GPU -- it waits ("busy") and is asked again next open."""
        path, frame = self._relief_target()
        if self._relief_fn is None or not path or not os.path.isfile(path):
            return
        key = f"{path}|{frame}"
        if key == self._relief_key and self._relief_state in ("working", "ready", "failed"):
            return
        if not self._gpu_free():
            self._relief_key, self._relief_state = key, "busy"
            self._relief_note = "The 3D picture waits while the GPU is busy."
            self.reliefChanged.emit()
            return
        self._relief_key, self._relief_state, self._relief_note = key, "working", "Working out the frame's depth..."
        self.reliefChanged.emit()
        fn, lock = self._relief_fn, self._relief_lock

        def work() -> None:
            got, why = None, ""
            with lock:
                try:
                    got, why = fn(path, frame)
                except Exception:
                    logger.warning("Auto Convert: no Convergence picture for %s", path, exc_info=True)
                    why = "The 3D picture couldn't be made."
            self._sigRelief.emit(key, got, why)

        threading.Thread(target=work, name="autoconvert-relief", daemon=True).start()

    def _on_relief(self, key: str, got: Any, why: str) -> None:
        if key != self._relief_key:            # another frame was asked for meanwhile
            return
        if got is None:
            self._relief_state, self._relief_note = "failed", why or "The 3D picture couldn't be made."
        else:
            self._show_relief(got)
            self._relief_state, self._relief_note = "ready", ""
            self._regamma_timer.start()            # at the run's gamma, if it isn't 1
        self.reliefChanged.emit()

    def _show_relief(self, got: Any, keep_gamma: bool = False) -> None:
        """`keep_gamma`: the same frame drawn again at another gamma -- the Gamma slider's pictures (at fixed
        gammas) still hold (user, 2026-11-19: thrown away mid-drag, the view jumped and they were drawn again)."""
        from studio.autoconvert import relief
        self._relief_obj = got
        pid = relief.publish(got)
        self._relief_info = {"key": pid, "quads": [list(q) for q in got.quads], "average": got.average,
                             "peak": got.peak, "gamma": float(getattr(got, "gamma", 1.0) or 1.0),
                             # the disparity each level's pictures stand for, in order
                             "depths": list(relief.DEPTH_LEVELS[:len(got.depths)])}
        if not keep_gamma:
            self._gamma_key, self._gamma_state, self._gamma_info = "", "", {}
            self.gammaReliefChanged.emit()

    # ---- the pictures at the run's gamma (user, 2026-11-19: the Gamma slider moves the same picture) ----

    def _preview_gamma(self) -> float:
        """The gamma the pictures show: the run's own (Auto gamma off, or one depth for all), else an ordinary
        scene's (Auto gamma's Mid)."""
        fixed = self._opts.fixed_gamma()
        return float(fixed) if fixed is not None else float(self._opts.gamma_mid)

    @Slot(bool)
    def holdRegamma(self, on: bool) -> None:
        """The Gamma slider is held (True) / let go: the Depth pictures are drawn again at the new gamma only once
        it's let go -- ~2 s of drawing in Studio's own Python made the drag stutter (user, 2026-11-19)."""
        self._regamma_held = bool(on)
        if on:
            self._regamma_timer.stop()
        elif self._relief_obj is not None:
            self._regamma_timer.start()

    def _regamma(self) -> None:
        if getattr(self, "_regamma_held", False):
            return
        got = self._relief_obj
        if got is None or getattr(got, "source", None) is None or self._relief_state != "ready":
            return
        g = round(self._preview_gamma(), 3)
        if abs(float(getattr(got, "gamma", 1.0)) - g) < 1e-3:
            return
        key = self._relief_key
        gpu = self._gpu_free()                     # on the GPU only while nothing else holds it (2026-11-19)

        def work() -> None:
            from studio.autoconvert import relief
            try:
                with self._relief_lock:            # one drawing at a time: two at once hung (OpenCV, 2026-11-19)
                    again = relief.render(*got.source, gamma=g, device=relief.gpu_device() if gpu else None)
            except Exception:
                logger.warning("Auto Convert: the 3D picture couldn't be drawn at gamma %.2f", g, exc_info=True)
                return
            self._sigRegamma.emit(key, again)

        threading.Thread(target=work, name="autoconvert-regamma", daemon=True).start()

    def _on_regamma(self, key: str, again: Any) -> None:
        if key != self._relief_key or self._relief_state != "ready":
            return
        self._show_relief(again, keep_gamma=True)
        self.reliefChanged.emit()
        self._regamma_timer.start()                # the gamma moved on meanwhile: once more

    @Slot(float)
    def wantGammaRelief(self, depth: float) -> None:
        """The Gamma slider's picture: the frame at the Depth level nearest `depth`, at each relief.GAMMA_LEVELS
        (CPU, ~2 s; once a frame and level)."""
        from studio.autoconvert import relief
        got = self._relief_obj
        if got is None or getattr(got, "source", None) is None or self._relief_state != "ready":
            return
        level = min(relief.DEPTH_LEVELS, key=lambda d: abs(d - float(depth)))
        key = f"{self._relief_key}|{level}"
        if key == self._gamma_key and self._gamma_state in ("working", "ready"):
            return
        self._gamma_key, self._gamma_state, self._gamma_info = key, "working", {}
        self.gammaReliefChanged.emit()
        gpu = self._gpu_free()                     # on the GPU only while nothing else holds it (2026-11-19)

        def work() -> None:
            try:
                with self._relief_lock:            # one drawing at a time (see _regamma)
                    made = relief.render(*got.source, depth_levels=(level,), gammas=relief.GAMMA_LEVELS,
                                         fit_top=max(relief.DEPTH_LEVELS),
                                         device=relief.gpu_device() if gpu else None)
            except Exception:
                logger.warning("Auto Convert: the Gamma picture couldn't be drawn", exc_info=True)
                made = None
            self._sigGammaRelief.emit(key, made)

        threading.Thread(target=work, name="autoconvert-gamma-relief", daemon=True).start()

    def _on_gamma_relief(self, key: str, made: Any) -> None:
        if key != self._gamma_key:
            return
        if made is None:
            self._gamma_state = ""
        else:
            from studio.autoconvert import relief
            pid = relief.publish(made)
            self._gamma_info = {"key": pid, "quads": [list(q) for q in made.quads], "average": made.average,
                                "peak": made.peak, "depths": list(relief.GAMMA_LEVELS[:len(made.depths)]),
                                "level": float(key.rsplit("|", 1)[-1])}
            self._gamma_state = "ready"
        self.gammaReliefChanged.emit()

    def _gamma_relief_values(self) -> Dict[str, Any]:
        out = {"state": self._gamma_state}
        if self._gamma_state == "ready":
            out.update(self._gamma_info)
        return out

    #: as reliefInfo, its levels relief.GAMMA_LEVELS (the pictures "<key>/depth/<i>" at gamma depths[i]) at the
    #: Depth level `level`
    gammaReliefInfo = Property("QVariantMap", _gamma_relief_values, notify=gammaReliefChanged)

    def _check_header(self) -> None:
        if not self._simple:
            return
        path = self._backdrop_path()
        if not path:
            return
        self._pick_frame(path)
        if path in self._header_lumas:
            self._apply_header(self._header_lumas[path])
            return
        if path in self._header_asked or not os.path.isfile(path):
            return
        self._header_asked.add(path)
        fn = self._top_luma_fn

        def work() -> None:
            try:
                got = fn(path)
                if isinstance(got, (int, float)):
                    lumas = (float(got), float(got))
                else:
                    lumas = (float(got[0]), float(got[1]))
            except Exception:
                lumas = (-1.0, -1.0)
            self._sigHeader.emit(path, lumas)

        threading.Thread(target=work, name="autoconvert-header", daemon=True).start()

    def _on_header(self, path: str, lumas: Any) -> None:
        self._header_asked.discard(path)
        self._header_lumas[path] = tuple(lumas)
        if path == self._backdrop_path():
            self._apply_header(self._header_lumas[path])

    def _apply_header(self, lumas: Any) -> None:
        dark = list(self._header_dark)
        for i, luma in enumerate(lumas):
            if luma < 0:
                continue
            if luma > HEADER_DARK:
                dark[i] = True
            elif luma < HEADER_LIGHT:
                dark[i] = False
        if dark != self._header_dark:
            self._header_dark = dark
            self.headerChanged.emit()

    # ---- the movie's aspect ratios (user, 2026-11-16) ------------------------------------------------------

    def _scene_cut_crops(self) -> bool:
        """Scene Cut's Auto Crop as its page has it now (the run uses the page's setting)."""
        ad = getattr(self._seq, "_adapters", {}).get("scenecut")
        m = getattr(getattr(ad, "ctl", None), "_map", None)
        if m is not None and "auto_crop" in set(m.keys()):
            return bool(m.value("auto_crop"))
        try:
            return bool(settings_store.load("scenecut").get("auto_crop", True))
        except Exception:
            return True

    def _shapes_key(self) -> str:
        """What a detection was for: the movie, and whether Scene Cut crops (its shapes differ by it)."""
        return f"{self._opts.source}|{'crop' if self._auto_crop_fn() else 'frame'}"

    shapesState = Property(str, lambda self: self._shapes_state, notify=shapesChanged)
    shapesError = Property(str, lambda self: self._shapes_error, notify=shapesChanged)

    @Slot()
    def detectShapes(self) -> None:
        """The dialog opened: the movie's shapes looked at, unless they already were (for this movie and
        Scene Cut's Auto Crop as it is now)."""
        self._safe("Couldn't read the movie's aspect ratios", self._detect_shapes, False)

    @Slot()
    def redetectShapes(self) -> None:
        self._safe("Couldn't read the movie's aspect ratios", self._detect_shapes, True)

    def _detect_shapes(self, force: bool) -> None:
        source = self._opts.source
        if self._shapes_abort is not None:
            self._shapes_abort.set()              # one for another movie: its answer is dropped
            self._shapes_abort = None
        self._shapes_gen += 1
        gen = self._shapes_gen
        if not source or not os.path.isfile(source) or self._seq.is_busy():
            self._set_shapes_state("", "")
            return
        key = self._shapes_key()
        if not force and self._opts.movie_shapes and self._opts.movie_shapes_for == key:
            self._set_shapes_state("", "")
            return
        crop = key.endswith("|crop")
        abort = threading.Event()
        self._shapes_abort = abort
        self._set_shapes_state("looking", "")
        fn = self._shapes_fn
        gpu_free = not self._run.get("busy") and not self._busy_fn()

        def work() -> None:
            try:
                # NVDEC for the samples while nothing of Studio's holds the GPU (the setup page; a stage job
                # of the user's, or our run, keeps it on the CPU)
                more = {"gpu": gpu_free} if fn is shapes.detect else {}
                got = fn(source, auto_crop=crop, abort=abort, **more)
                if got is not None and not abort.is_set():
                    self._sigShapes.emit(got, key, gen)
            except Exception as e:
                logger.exception("Auto Convert: the movie's aspect ratios could not be read")
                self._sigShapesFailed.emit(f"{e}" or e.__class__.__name__, gen)

        threading.Thread(target=work, name="autoconvert-shapes", daemon=True).start()

    def _set_shapes_state(self, state: str, error: str) -> None:
        if (state, error) != (self._shapes_state, self._shapes_error):
            was_looking = self._shapes_state == "looking"
            self._shapes_state, self._shapes_error = state, error
            self.shapesChanged.emit()
            if was_looking != (state == "looking"):
                self.optionsChanged.emit()        # optionProblems says "Looking..." while it looks

    def _on_shapes(self, got: Any, key: str, gen: int) -> None:
        self._safe("Couldn't show the movie's aspect ratios", self._take_shapes, got, key, gen)

    def _take_shapes(self, got: Any, key: str, gen: int) -> None:
        if gen != self._shapes_gen:
            return
        self._shapes_abort = None
        found = [str(x) for x in (got or {}).get("shapes", []) if x]
        if key.split("|")[0] == self._opts.source:
            self._take_options(Options.from_dict(dict(self._opts.to_dict(), movie_shapes=found,
                                                      movie_shapes_for=key)))
            if self._movie.get("for") == self._opts.source:      # the title line names the shapes too
                self._movie = {}
                self._read_movie()
        self._set_shapes_state("", "")

    def _on_shapes_failed(self, why: str, gen: int) -> None:
        if gen != self._shapes_gen:
            return
        self._shapes_abort = None
        self._set_shapes_state("failed", why)

    # ---- the end credits, kept in 2D when asked (user, 2026-12-27; credits.py) --------------------------------

    creditsState = Property(str, lambda self: self._credits_state, notify=creditsChanged)

    @Slot()
    def lookForCredits(self) -> None:
        """Look again."""
        self._safe("Couldn't look for the end credits", self._look_for_credits, True)

    def _look_for_credits(self, force: bool) -> None:
        if self._credits_abort is not None:
            self._credits_abort.set()             # one for another movie, or turned off meanwhile
            self._credits_abort = None
        self._credits_gen += 1
        gen, source = self._credits_gen, self._opts.source
        if (not self._opts.credits_2d or not source or not os.path.isfile(source) or self._seq.is_busy()
                or (self._opts.credits_known() and not force)):
            self._set_credits_state("", "")
            return
        abort = threading.Event()
        self._credits_abort = abort
        self._set_credits_state("looking", "")
        fn = self._credits_fn
        gpu_free = not self._run.get("busy") and not self._busy_fn()

        def work() -> None:
            try:
                got = fn(source, shapes.length_of(source), gpu=gpu_free, abort=abort)
                if got is not None and not abort.is_set():
                    self._sigCredits.emit(credits.pack(got), source, "", gen)
            except Exception as e:
                logger.exception("Auto Convert: the end credits couldn't be looked for")
                self._sigCredits.emit([], source, f"{e}" or e.__class__.__name__, gen)

        threading.Thread(target=work, name="autoconvert-credits", daemon=True).start()

    def _set_credits_state(self, state: str, error: str) -> None:
        was = self._credits_state
        self._credits_state, self._credits_error = state, error
        self.creditsChanged.emit()
        if (was == "looking") != (state == "looking"):
            self.optionsChanged.emit()            # optionProblems says "Looking..." while it looks

    def _on_credits(self, rows: Any, source: str, why: str, gen: int) -> None:
        if gen != self._credits_gen:
            return
        self._credits_abort = None
        if not why and source == self._opts.source:
            self._safe("Couldn't take the end credits", self._take_options, Options.from_dict(
                dict(self._opts.to_dict(), credits_found=[str(r) for r in rows], credits_for=source)))
        self._set_credits_state("failed" if why else "", why)

    def _credits_text(self) -> str:
        """The line under "Keep end credits in 2D"; "" while it's off or there is no movie."""
        if not self._opts.credits_2d or not self._opts.source:
            return ""
        if self._credits_state == "looking":
            return "Looking for the end credits..."
        if self._credits_state == "failed":
            return "The end credits couldn't be looked for, so the whole movie will be converted."
        if not self._opts.credits_known():
            return ""
        spans = self._opts.credit_spans()
        if not spans:
            return "No end credits found, so the whole movie will be converted."
        start, total = _clock(spans[0][0]), _clock(sum(b - a for a, b in spans))
        return (f"Found at {start}, {total} long. They stay in 2D." if len(spans) == 1
                else f"Found from {start}, in {len(spans)} parts, {total} in all. They stay in 2D.")

    creditsText = Property(str, _credits_text, notify=creditsChanged)

    def _on_store_written(self, key: str, value: Any) -> None:
        self.setOption(key, value)

    # ---- the checklist ---------------------------------------------------------------------------------------

    checks = Property("QVariantList", lambda self: [dict(r) for r in self._rows], notify=checksChanged)
    checking = Property(bool, lambda self: self._checking, notify=checksChanged)

    def _is_ready(self) -> bool:
        return bool(self._checks) and preflight.ready(self._checks) and not self._problems()

    ready = Property(bool, _is_ready, notify=checksChanged)

    def _disk_text(self) -> str:
        row = next((c for c in self._checks if c.id == "disk"), None)
        if row is None:
            row = self._disk_ahead()
        m = _NEED.search(row.detail) if row is not None else None
        return m.group(0) if m else ""

    def _disk_ahead(self) -> Optional[preflight.Check]:
        """The disk check before Convert (the test movie run, 2026-11-19: the setup page had no figure until
        the checks ran, and they run only when Convert is pressed): the same estimate from the movie as read
        for the page and the options as they are, worked out once for each."""
        probe = self._movie.get("probe") if self._movie.get("for") == self._opts.source else None
        if not probe or not probe.get("frames"):
            return None
        opts = self._opts.to_dict()
        key = (self._opts.source, self._project(), repr(sorted(opts.items())))
        if self._disk_cache[0] != key:
            try:
                row = preflight.check_disk(self._project(), probe, opts)
            except Exception:
                logger.debug("Auto Convert: no disk figure ahead of the checks", exc_info=True)
                row = None
            self._disk_cache = (key, row)
        return self._disk_cache[1]

    diskText = Property(str, _disk_text, notify=diskChanged)

    @Slot()
    def runChecks(self) -> None:
        self._safe("Couldn't check", self._run_checks)

    def _run_checks(self) -> None:
        if self._checking:
            return
        opts = self._opts.to_dict()
        # asked here, on the UI thread: the stages' busy flags are theirs to read, not a worker's
        busy = str(self._busy_fn() or "")
        # the stages' own validators read their pages' values: answered here too, the worker gets the answers
        settled: List[Any] = []
        for title, check in (self._settings_fn(opts) if self._settings_fn else []):
            try:
                answer = str(check() or "")
            except Exception as e:
                logger.exception("Auto Convert: the check '%s' failed", title)
                answer = f"Couldn't check this: {e}"
            settled.append((title, lambda a=answer: a))
        gen = self._gen
        self._checking = True
        self.checksChanged.emit()
        fn = self._preflight_run
        project = self._project()                # the run's own folder (movie_folder), the checks' project

        def work() -> None:
            try:
                extra = {"settings_checks": settled} if settled else {}
                rows = fn(opts["source"], project, opts, busy_fn=lambda: busy, **extra)
                self._sigChecks.emit(list(rows or []), gen)
            except Exception as e:
                logger.exception("Auto Convert: the checks failed")
                self._sigChecksFailed.emit(f"{e}" or e.__class__.__name__, gen)

        threading.Thread(target=work, name="autoconvert-checks", daemon=True).start()

    def _on_checks(self, rows: List[Any], gen: int) -> None:
        self._safe("Couldn't show the checks", self._take_checks, rows, gen)

    def _take_checks(self, rows: List[Any], gen: int) -> None:
        if gen != self._gen:
            return                                # the options changed meanwhile: _set_option cleared them
        checks = [r for r in rows if isinstance(r, preflight.Check)]
        self._checks = checks
        self._rows = [{"id": c.id, "title": c.title, "state": c.state, "detail": c.detail, "fix": c.fix}
                      for c in checks]
        self._checking = False
        go, self._go_after_checks = self._go_after_checks, False
        if go:
            self._tried = not self._is_ready()      # the page shows the problems only when they stop the start
        self.checksChanged.emit()
        if go and not self._tried:
            self.startRun()

    def _on_checks_failed(self, why: str, gen: int) -> None:
        self._go_after_checks = False
        if gen == self._gen:
            self._checks, self._rows = [], []
        self._checking = False
        self.checksChanged.emit()
        self.message.emit("error", "Couldn't check", f"The checks stopped with an error: {why}")

    @Slot(str)
    def fix(self, key: str) -> None:
        self._safe("Couldn't open that", self._fix, key)

    def _fix(self, key: str) -> None:
        key = str(key or "")
        if key.startswith("download:"):
            self.openModels.emit(key.split(":", 1)[1])
        elif key == "open_models":
            self.openModels.emit("")
        elif key == "choose_folder":
            self.chooseFolder.emit()
        elif key:
            logger.warning("Auto Convert: no fix %r", key)

    # ---- the run ---------------------------------------------------------------------------------------------

    def _run_values(self) -> Dict[str, Any]:
        return {"state": self._seq.state, "stage": self._seq.stage, "reason": self._seq.reason,
                "summary": self._seq.summary, "busy": self._seq.is_busy(), "asking": self._seq.asking,
                "offers": self._seq.offers, "offer_waits": self._seq.offer_waits}

    # ---- the scenes that failed, asked about before the movie is joined (user, 2026-12-27) ----

    #: the run stands before the final join with scenes that failed: the page's pop-up asks
    askFailed = Property(bool, lambda self: bool(self._run.get("asking")), notify=runChanged)
    #: their files are being put back for another go (a worker)
    preparingAgain = Property(bool, lambda self: self._preparing_again, notify=runChanged)

    @Slot(result="QVariantList")
    def failedScenes(self) -> List[Dict[str, Any]]:
        """[{clip, number, stage (its name), error, source}] in order, for the pop-up."""
        j = self._journal
        if j is None:
            return []
        try:
            from studio.autoconvert import project as P
            index = P.ClipIndex(j.options.project_dir)
            order = {c: i + 1 for i, c in enumerate(j.clips)}
            out = []
            for f in j.failed_clips():
                files = P.clip_outputs(j.options.project_dir, f["clip"], index)
                out.append({"clip": f["clip"], "number": order.get(f["clip"], 0),
                            "stage": STAGE_NAMES.get(f["stage"], f["stage"]), "error": f["error"],
                            "source": files.get("source") or files.get("source_failed") or ""})
            return out
        except Exception:
            logger.exception("Auto Convert: the failed scenes couldn't be listed")
            return []

    @Slot()
    def runFailedAgain(self) -> None:
        """Every failed scene once more, from the step that went wrong; the movie is joined after."""
        self._safe("Couldn't run them again", self._run_failed_again)

    def _run_failed_again(self) -> None:
        j = self._journal
        if j is None or not self._seq.asking or self._preparing_again:
            return
        self._put_back(j.failed_clips())

    # a scene that has just failed, offered for two minutes while the run goes on (user, 2026-12-27)

    #: [{clip, stage, error, until_ms}] on offer now
    failedOffers = Property("QVariantList", lambda self: list(self._run.get("offers") or []), notify=runChanged)
    #: the step is over and the run stands still for the answer (else a stage is at work: nothing may tick then)
    offerWaits = Property(bool, lambda self: bool(self._run.get("offer_waits")), notify=runChanged)

    @Slot()
    def redoOffered(self) -> None:
        self._safe("Couldn't run it again", self._seq.redoOffered)

    @Slot()
    def leaveOffered(self) -> None:
        self._safe("Couldn't leave it for the end", self._seq.leaveOffered)

    def _on_offered(self, clip: str) -> None:
        self.sceneFailed.emit(clip)
        if not self._simple:                        # the card is on Auto Mode's page
            self.message.emit("warning", "A scene couldn't be converted",
                              "Switch to Auto Mode within 2 minutes to run it again.")

    def _put_back(self, failed: List[Dict[str, str]]) -> None:
        """The scenes' files made ready for another go on a worker (again.move), then the sequencer's runAgain."""
        j = self._journal
        project = j.options.project_dir
        self._preparing_again = True
        self.runChanged.emit()

        def work() -> None:
            stages: Dict[str, str] = {}
            problems: List[str] = []
            for f in failed:
                try:
                    from studio.autoconvert import again
                    stages[f["clip"]] = again.move(project, f["clip"], f["stage"], f["error"])
                except Exception as e:
                    logger.warning("Auto Convert: %s couldn't be put back: %s", f["clip"], e, exc_info=True)
                    problems.append(f"{f['clip']}: {e}")
            self._sigAgain.emit(j, stages, problems)

        threading.Thread(target=work, name="autoconvert-again", daemon=True).start()

    def _on_again(self, journal: Any, stages: Dict[str, str], problems: List[str]) -> None:
        self._preparing_again = False
        self.runChanged.emit()
        if problems:
            self.message.emit("warning", "Some scenes can't run again", "\n".join(problems[:5]))
        if journal is self._journal:
            self._safe("Couldn't run them again", self._seq.runAgain, stages)

    @Slot()
    def keepFailedIn2D(self) -> None:
        """The failed scenes go into the movie in 2D, and it is joined."""
        if self._journal is not None and not self._preparing_again:
            self._safe("Couldn't finish the movie", self._seq.keepIn2D)

    state = Property(str, lambda self: self._run["state"], notify=runChanged)
    stage = Property(str, lambda self: self._run["stage"], notify=runChanged)
    reason = Property(str, lambda self: self._run["reason"], notify=runChanged)
    summary = Property("QVariantMap", lambda self: dict(self._run["summary"]), notify=runChanged)
    busy = Property(bool, lambda self: self._run["busy"], notify=runChanged)
    #: Auto Convert is driving the stages (the run is starting, running or pausing): the stage pages open
    #: none of their own dialogs then -- Scene Cut's result, DepthCrafter's prompts, Merging's messages and
    #: missing originals are the adapters' to answer, and they go to the log
    driving = Property(bool, lambda self: self._run["busy"], notify=runChanged)
    canResume = Property(bool, lambda self: self._can_resume, notify=resumeChanged)
    #: the movie's finished test scenes, if any (finished_tests): {folder, run, scenes}
    _tests: Dict[str, Any] = {}
    testScenes = Property("QVariantMap", lambda self: dict(self._tests), notify=resumeChanged)

    @Slot()
    def openTestScenes(self) -> None:
        self.openPath(self._tests.get("folder", ""))
    resumeSummary = Property("QVariantMap", lambda self: dict(self._resume), notify=resumeChanged)

    engineBuild = Property("QVariantMap", lambda self: dict(self._engine), notify=engineChanged)

    def _read_engine(self) -> None:
        """The TensorRT build under way, if any: {label, phase, fraction (-1 unknown), minutes}. Read from
        pipelines.trt_unet only when a stage has loaded it (never imports torch here)."""
        got: Dict[str, Any] = {}
        mod = sys.modules.get("pipelines.trt_unet")
        shared = sys.modules.get("core.common.trt_progress")      # ROSE's and DVD's builds too (2026-11-20)
        try:
            state = mod.build_state() if mod is not None and hasattr(mod, "build_state") else {}
            if not state and shared is not None:
                state = shared.state()
        except Exception:
            state = {}
        if state:
            got = {"label": str(state.get("label") or "engine"), "phase": str(state.get("phase") or ""),
                   "fraction": round(float(state.get("fraction", -1.0)), 2),
                   "minutes": int(max(0.0, time.time() - float(state.get("started") or time.time())) // 60)}
        if got != self._engine:
            self._engine = got
            self.engineChanged.emit()
        if not self._seq.is_busy() and not got:
            self._engine_timer.stop()

    def _on_seq_changed(self) -> None:
        if self._seq.is_busy() and not self._engine_timer.isActive():
            self._engine_timer.start()
        if self._seq.state not in ACTIVE:       # paused, stopped, finished...: the pages' own settings back (user, 2026-12-21)
            self._safe("Couldn't put the pages' own settings back", borrowed.give_back)
        self._safe("Couldn't show the run", self._sync_run)

    def _sync_run(self) -> None:
        now = self._run_values()
        if now != self._run:
            was = self._run
            self._run = now
            self.runChanged.emit()
            if was["state"] != now["state"] and not now["busy"]:
                self._refresh_resume()
        self._sync_view()
        self._sync_scenes()

    def _on_attention(self, reason: str) -> None:
        self.attention.emit(reason)
        self.message.emit("warning", "Auto Convert needs you", reason)

    def _on_finished(self) -> None:
        self.finished.emit()
        if self._journal is not None and self._journal.options.trial:
            self.trialReady.emit()
            self.message.emit("success", "Test scenes ready",
                              "Watch them in View finished 3D scenes, then Convert the whole movie.")
            return
        self.message.emit("success", "Auto Convert finished", "Every clip has been through every stage.")

    #: the run on the page is a test run (its own folder, a few scenes, nothing joined)
    trialRun = Property(bool, lambda self: bool(self._journal is not None and self._journal.options.trial),
                        notify=runChanged)

    @Slot()
    def convertWhole(self) -> None:
        """After the test scenes: back to the movie's own project, and Convert."""
        if self._seq.is_busy():
            return
        self._journal = None
        self._nav = "setup"
        self._sync_view()
        self.runChanged.emit()
        self._safe("Couldn't start Auto Convert", self._convert, False)

    # ---- the taskbar button (user, 2026-11-17) ----

    def _sync_taskbar(self) -> None:
        state = self._run["state"]
        look = {"running": "normal", "starting": "normal", "pausing": "normal", "paused": "paused",
                "attention": "error"}.get(state, "") if self._journal is not None else ""
        value = float(self._facts.get("progress") or 0.0)
        if look == "normal" and not self._scenes:
            look = "busy"                            # Scene Cut: no scenes yet to count
        now = (look, round(value, 3))
        if now != self._taskbar:
            self._taskbar = now
            self.taskbarChanged.emit()

    taskbarState = Property(str, lambda self: self._taskbar[0], notify=taskbarChanged)
    taskbarValue = Property(float, lambda self: self._taskbar[1], notify=taskbarChanged)

    def _refresh_resume(self) -> None:
        can, summary = False, {}
        project = self._project()
        try:
            if project and Journal.exists(project):
                can = True
                if self._journal is not None and os.path.normcase(os.path.abspath(self._journal.path)) == \
                        os.path.normcase(os.path.abspath(run_path(project))):
                    summary = self._journal.summary()
                else:
                    j = Journal.load(project)      # one that can't be read is moved aside as .bad
                    if j is None or not _same_path(j.options.source, self._opts.source):
                        can = False                # nor another movie's (user, 2026-11-16)
                    else:
                        summary = j.summary()
        except Exception:
            logger.exception("Auto Convert: the run file in %s could not be read", project)
        try:
            tests = finished_tests(project, self._opts.source) if self._opts.source else {}
        except Exception:
            logger.exception("Auto Convert: the test runs beside %s could not be read", project)
            tests = {}
        if can != self._can_resume or summary != self._resume or tests != self._tests:
            self._can_resume, self._resume, self._tests = can, summary, tests
            self.resumeChanged.emit()

    @Slot(result=bool)
    def startRun(self) -> bool:
        return bool(self._safe("Couldn't start Auto Convert", self._start_run, default=False))

    def _start_run(self) -> bool:
        if self._seq.is_busy():
            return False
        if not self._is_ready():
            self.message.emit("warning", "Not ready to start",
                              "Check first, and sort out every row marked as a problem.")
            return False
        project = self._project()
        if self._opts.trial:
            # a test run: a new folder of its own beside the project, whose files never mix with the movie's run
            trial = Options.from_dict(dict(self._opts.to_dict(), project_dir=trial_project(project, self._opts.source)))
            journal = Journal.create(trial)
            self._set_many({"trial": False})        # the next Convert is the whole movie
            return self._begin_journal(journal)
        journal = Journal.load(project) if Journal.exists(project) else None
        if journal is not None and not _same_path(journal.options.source, self._opts.source):
            # the folder holds another movie's run: never carry that one on as this one
            self.message.emit("warning", "This project folder is another movie's",
                              f"It holds the run for {os.path.basename(journal.options.source)}. Choose another "
                              "project folder in Advanced settings, or start over to set that run aside.")
            return False
        if journal is None:
            journal = Journal.create(Options.from_dict(dict(self._opts.to_dict(), project_dir=project)))
        return self._begin_journal(journal)

    def _begin_journal(self, journal: Journal) -> bool:
        self._journal = journal
        if self._retarget_fn is not None:
            # a resumed run goes on with the options in its run file, not the ones on screen; a test run in its
            # own folder
            self._retarget_fn(journal.options.project_dir, journal.options)
        self._seq.begin(journal)
        self._sync_run()
        self._refresh_resume()
        return True

    @Slot()
    def pause(self) -> None:
        self._safe("Couldn't pause", self._seq.pause)

    @Slot()
    def pauseNow(self) -> None:
        self._safe("Couldn't pause", self._seq.pauseNow)

    @Slot()
    def resume(self) -> None:
        if self._journal is None:
            return
        self._safe("Couldn't resume", self._seq.resume)

    @Slot()
    def stop(self) -> None:
        if self._journal is None:
            return
        self._safe("Couldn't stop", self._seq.stop)

    @Slot(result=bool)
    def discardRun(self) -> bool:
        return bool(self._safe("Couldn't start over", self._discard_run, default=False))

    def _discard_run(self) -> bool:
        """The project's run file set aside (renamed, never deleted), so the next Start is a new run."""
        if self._seq.is_busy():
            self.message.emit("warning", "Auto Convert is running", "Pause or stop it before starting over.")
            return False
        project = self._project()
        path = run_path(project) if project else ""
        if not path or not os.path.isfile(path):
            self._refresh_resume()
            return False
        old = path + ".old"
        if os.path.exists(old):                  # an earlier one set aside stays too
            old = f"{path}.old-{time.strftime('%Y%m%d-%H%M%S')}"
        os.replace(path, old)
        logger.info("Auto Convert: the run in %s was set aside as %s.", project, os.path.basename(old))
        self._journal = None
        self._checks, self._rows = [], []
        self.checksChanged.emit()
        self._refresh_resume()
        self._sync_view()
        return True

    @Slot()
    def dismiss(self) -> None:
        """A run that is over (finished or stopped) put away: the dialog goes back to the setup. The run file
        stays, so Resume / Start over are offered there."""
        if self._seq.is_busy() or self._journal is None:
            return
        if self._run["state"] not in ("finished", "stopped"):
            return
        self._journal = None
        self._nav = "setup"
        self._refresh_resume()
        self._sync_view()

    # ---- the view --------------------------------------------------------------------------------------------

    def _compute_view(self) -> str:
        if self._journal is not None and (self._seq.is_busy() or self._run["state"] in SHOWN_STATES):
            return "progress"
        return self._nav if self._nav in ("setup", "checklist") else "setup"

    def _sync_view(self) -> None:
        view = self._compute_view()
        if view != self._view:
            self._view = view
            self.viewChanged.emit()
            self._check_header()

    view = Property(str, lambda self: self._view, notify=viewChanged)

    @Slot(str)
    def setView(self, view: str) -> None:
        if view not in ("setup", "checklist"):
            return
        self._nav = view
        self._sync_view()

    # ---- for app.py ------------------------------------------------------------------------------------------

    @property
    def sequencer(self) -> Sequencer:
        return self._seq
