"""controller.py -- H3 (Depth Map's H3 tab; 2026-12-22) as QML sees it.

DVD's controller (studio/stages/dvd/controller.py) for H3Depth: its own folders and settings (config/h3.json),
Upcoming Jobs, chapters, Scene Cut's import, the job handoff Splatting imports from (recorded as DepthCrafter's) and
Splatting's "Rerun with H3". The model runs in H3's own process (runner.py), gone at the end of every batch.

In GpuJobs it is "depthcrafter_h3" (JOB_ID): its own id, so it never runs beside another stage; its logs go to
DepthCrafter's console tab.
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
from typing import Any, Dict, Optional

from PySide6.QtCore import Property, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtQml import QQmlPropertyMap

from core import weights_paths
from studio import chapter_paths, project_memory
from studio.gpu_jobs import wait_for_gpu
from studio.outcome import Outcome, verdict

from studio import model_catalog as C
from studio import settings_store
from . import runner as R
from . import settings as S

logger = logging.getLogger("h3depth")

#: the settings folder's file (config/h3.json)
OWNER = "h3"
#: whose chapter paths and job handoff it shares
STAGE = "depthcrafter"
#: its GpuJobs id (app.build)
JOB_ID = "depthcrafter_h3"

HELP: Dict[str, str] = {
    "input_dir_or_file": "A folder of videos to give depth maps, or a single video. Image sequences are "
                         "DepthCrafter's.",
    "output_dir": "Where the depth maps go: <clip>_depth.mp4, as DepthCrafter names them, so Splatting finds "
                  "them the same way. A map of another kind already there moves into its own folder inside this "
                  "one ('DepthCrafter', 'VDA', 'DVD'), so the new map shows in Splatting at once.",
    "model": "H3Depth D10: MiniMax's H3 video model turned into a depth estimator by Rowan, one step a window. It runs in its "
             "own environment and streams from RAM: an 8 GB card is enough, and it wants a lot of RAM.",
    "long_side": "The longer side H3 works at, a multiple of 32. The map is written at this size; Splatting scales it to "
                 "its own. 1280 is H3Depth's default, 1024 to 1280 is sharp, 512 is fast. Higher costs time and memory.",
    "window": "How many frames H3 sees at once (17 at a time, plus 5). Longer means fewer joins and steadier depth, for "
              "more graphics memory. 124 is the default. A clip that fits in one window has no joins.",
    "context": "Frames each window takes over from the one before. More holds the depth steadier where windows meet, and is "
               "slower. 39 is the default.",
    "handover": "How gradually a window's own depth scale fades in after a join: the shared part's last steps (of about 4 "
                "frames) are partly redrawn. 0 is a hard join; 5 is the default. It can't be longer than the Overlap.",
    "packing": "How finely H3 looks at motion. Normal packs 4 frames together, so small fast things (sparks, rain) can come "
               "out soft or go missing. Fine (2) takes about 1.9 times as long, Finest (1) about 3.4 times. Auto picks by "
               "the motion, moment by moment.",
    "sensitivity": "Auto only: higher picks the finer settings more often (sharper, slower), lower stays at Normal more. "
                   "0.25 to 4; 1 is the default.",
    "two_x": "Adds a second pass that doubles the map's size, using the clip's own picture for the edges: Size 1280 gives "
             "a 2560 map. It runs after the depth, so it takes longer.",
    "spark_attn": "Faster depth: H3 compares each part of the video in full only with the parts that matter most to it, and "
                  "with a summary of the rest. Saves about 10 seconds a window; near and far can shift very slightly.",
    "normalise_mode": "Whole clip: one depth range for the whole clip, as DepthCrafter does. EMA (iw3's): the range follows "
                      "the clip, eased by Decay and looking ahead Buffer frames, so a long clip whose depth range really "
                      "changes keeps using all of it.",
    "ema": "Decay: how slowly the range follows (0.9 is iw3's; closer to 1 is steadier). Buffer: how many frames ahead each "
           "frame's range looks (30 is iw3's).",
    "process_length": "Only the first this many frames of each clip; -1 for all of them.",
    "output_suffix": "Added to the clip's name: Splatting looks for _depth.",
    "output_format": "How the depth map is saved. H.265 10-bit lossless is the default, as DepthCrafter's maps. H.265 "
                     "10-bit: near-lossless, a fraction of the size. The 8-bit ones have 256 depth levels, so flat areas "
                     "can show steps once splatted. PNG: one greyscale picture a frame in a folder; Splatting reads the "
                     "videos, not the PNGs.",
    "move_to_finished": "On: each clip whose depth map is done moves into a 'finished' folder inside the input folder (a "
                        "failed one into 'failed'), so the next Start skips it. Off: the clips stay where they are, and "
                        "every Start runs them all again.",
}


class _QtHooks(R.H3Hooks):
    def __init__(self, ctl: "H3Controller"):
        self.ctl = ctl

    def status(self, text):
        self.ctl._sigStatus.emit(str(text))

    def progress(self, done, total):
        self.ctl._sigProgress.emit(int(done), int(total))

    def clip(self, filename, resolution, frames):
        self.ctl._sigClip.emit(str(filename), str(resolution), str(frames))

    def frames(self, done, total, phase):
        self.ctl._sigFrames.emit(int(done), int(total), str(phase))

    def speed(self, fps, seconds_left):
        self.ctl._sigSpeed.emit(float(fps), float(seconds_left))

    def made(self, source, map_path):
        if not self.ctl._test_run:
            self.ctl._sigMade.emit(str(source), str(map_path))

    def eta(self, clip, batch):
        self.ctl._sigEta.emit(float(clip), float(batch))


class H3Controller(QObject):
    stateChanged = Signal()
    infoChanged = Signal()
    framesChanged = Signal()
    sceneCutChanged = Signal()
    chapterChanged = Signal()
    weightsChanged = Signal()

    toast = Signal(str, str, str)
    fieldRejected = Signal(str)

    _sigStatus = Signal(str)
    _sigProgress = Signal(int, int)
    _sigClip = Signal(str, str, str)
    _sigFrames = Signal(int, int, str)
    _sigSpeed = Signal(float, float)
    _sigEta = Signal(float, float)
    _sigMade = Signal(str, str)
    _sigFinished = Signal(bool)
    _sigModels = Signal()

    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self._shell = shell
        self.splatting = None           # app.build: the clip a rerun replaced is reloaded there
        stored = settings_store.load(OWNER)
        self._map = QQmlPropertyMap(self)
        for key, value in S.normalise(stored).items():
            self._map.insert(key, value)
        self._last_good: Dict[str, Any] = self._values()
        self._map.valueChanged.connect(self._on_value_changed)
        from . import upscale as U
        self.queue = U.H3Queue(self._values, self)     # DepthCrafter's listing, with each clip's H3 map (the 2x icon)
        from studio import marker_mode
        marker_mode.attach(self, STAGE, self.queue)      # Resolve marker colours (2026-12-05)
        QTimer.singleShot(0, self.queue.rescan)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(600)
        self._save_timer.timeout.connect(self.save)

        self._task = ""
        self._status = "Ready"
        self._done = self._total = 0
        self._clip = ("N/A", "N/A", "N/A")
        self._frames = (0, 0, "")
        self._speed = (0.0, -1.0)              # the running pass's fps, seconds left (-1: not known yet)
        self._eta = (-1.0, -1.0)               # seconds left: the clip, the batch (eta.py)
        self._stop = threading.Event()
        self._stop_now = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._runner: Optional[R.H3Runner] = None
        self._test_run = False
        self._scene_cut_desc = ""

        self._chapters: list = []
        self._chapter_num = -1
        self._chapter_expected: Dict[str, str] = {}
        self._chapter_applying = False

        q = Qt.ConnectionType.QueuedConnection
        self._sigStatus.connect(self._on_status, q)
        self._sigProgress.connect(self._on_progress, q)
        self._sigClip.connect(self._on_clip, q)
        self._sigFrames.connect(self._on_frames, q)
        self._sigSpeed.connect(self._on_speed, q)
        self._sigEta.connect(self._on_eta, q)
        self._sigMade.connect(self.queue.note, q)
        self._sigFinished.connect(self._on_finished, q)
        self._sigModels.connect(self.weightsChanged, q)
        weights_paths.on_change(self._models_moved)         # set up, or another models folder (from any thread)

        shell.projectChanged.connect(self.refreshChapters)
        shell.projectChanged.connect(self.refreshSceneCut)
        from studio import project_memory
        project_memory.attach(self, OWNER, shell, ("input_dir_or_file_var", "output_dir"))
        self.refreshChapters()
        self.refreshSceneCut()

    def _models_moved(self) -> None:
        self._sigModels.emit()

    # ---- settings ---------------------------------------------------------------------------

    settings = Property(QObject, lambda self: self._map, constant=True)
    choices = Property("QVariantMap", lambda self: S.choices(), constant=True)
    help = Property("QVariantMap", lambda self: HELP, constant=True)
    jobClips = Property(QObject, lambda self: self.queue, constant=True)

    def _values(self) -> Dict[str, Any]:
        return {k: self._map.value(k) for k in self._map.keys()}

    def _on_value_changed(self, key: str, value: Any) -> None:
        default = S.DEFAULTS.get(key)
        if default is not None and not isinstance(default, (bool, str)):
            text = str(value).strip()
            try:
                if not math.isfinite(float(text)):
                    raise ValueError(text)
            except ValueError:
                self._map.insert(key, self._last_good.get(key, default))
                self.fieldRejected.emit(key)
                return
        coerced = S.coerce(key, value)
        if coerced != value or type(coerced) is not type(value):
            self._map.insert(key, coerced)
        self._last_good[key] = coerced
        if key == "two_x":
            self.weightsChanged.emit()
        if key == "input_dir_or_file_var" and not self._task and self._clip[0] != "N/A":
            self._clip = ("N/A", "N/A", "N/A")          # another input: the last job's clip isn't this one (2026-12-29)
            self.infoChanged.emit()
        if key in ("input_dir_or_file_var", "output_dir") and not self._chapter_applying:
            self._maybe_leave_chapter()
        self._save_timer.start()

    @Slot()
    def save(self) -> None:
        settings_store.save(OWNER, S.normalise(self._values()))
        self.queue.rescan()

    def _replace_all(self, data: Dict[str, Any]) -> None:
        clean = S.normalise(data)
        for key, value in clean.items():
            self._map.insert(key, value)
        self._last_good = dict(clean)
        self.weightsChanged.emit()
        self.save()

    @Slot()
    def resetDefaults(self) -> None:
        keep = {k: self._map.value(k) for k in ("input_dir_or_file_var", "output_dir")}
        self._replace_all({**S.DEFAULTS, **keep})
        self.toast.emit("info", "Settings reset",
                        "Every H3 setting is back to its default. Your folders were kept.")

    @Slot(str)
    def loadSettingsFrom(self, path: str) -> None:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._replace_all({**self._values(), **{k: v for k, v in data.items() if k in S.DEFAULTS}})
            self.toast.emit("success", "Settings loaded", os.path.basename(path))
        except Exception as e:
            logger.warning("Could not load settings from %s: %s", path, e)
            self.toast.emit("error", "Could not load settings", str(e))

    @Slot(str)
    def saveSettingsTo(self, path: str) -> None:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(S.normalise(self._values()), f, indent=4)
            self.toast.emit("success", "Settings saved", path)
        except Exception as e:
            self.toast.emit("error", "Could not save settings", str(e))

    # ---- what it needs ------------------------------------------------------------------------

    @Property(bool, notify=weightsChanged)
    def weightsInstalled(self):
        """H3's own ComfyUI and its model files are there (and the 2x head, with 2x Upscale on)."""
        return not R.missing(bool(self._map.value("two_x")))

    @Property(str, notify=weightsChanged)
    def missingText(self):
        gone = R.missing(bool(self._map.value("two_x")))
        return "" if not gone else ("H3 isn't set up yet: it downloads its models and builds an environment of its own, once.")

    #: its licence's page, and where Rowan takes reports of misuse (the File menu)
    licenceUrl = Property(str, lambda self: C.H3_LICENCE["url"], constant=True)
    reportUrl = Property(str, lambda self: C.H3_REPORT, constant=True)

    # ---- run state ----------------------------------------------------------------------------

    busy = Property(bool, lambda self: bool(self._task), notify=stateChanged)
    #: the job is 2x Upscale on finished maps (upscale)
    upscaling = Property(bool, lambda self: self._runner is not None and bool(self._runner.opts.get("upscale")), notify=stateChanged)
    status = Property(str, lambda self: self._status, notify=infoChanged)
    progressDone = Property(int, lambda self: self._done, notify=infoChanged)
    progressTotal = Property(int, lambda self: self._total, notify=infoChanged)
    clipName = Property(str, lambda self: self._clip[0], notify=infoChanged)
    clipResolution = Property(str, lambda self: self._clip[1], notify=infoChanged)
    clipFrames = Property(str, lambda self: self._clip[2], notify=infoChanged)
    framesDone = Property(int, lambda self: self._frames[0], notify=framesChanged)
    framesTotal = Property(int, lambda self: self._frames[1], notify=framesChanged)
    framesPhase = Property(str, lambda self: self._frames[2], notify=framesChanged)
    # the running pass's speed and time left (user, 2026-11-01), as the console's progress line has them
    fps = Property(float, lambda self: self._speed[0] if self._task else 0.0, notify=framesChanged)

    clipEta = Property(float, lambda self: self._eta[0], notify=framesChanged)
    batchEta = Property(float, lambda self: self._eta[1], notify=framesChanged)
    #: clips come after the running one: only then does the batch have an ETA of its own
    batchEtaShown = Property(bool, lambda self: bool(self._task) and self._total - self._done > 1, notify=infoChanged)

    @Slot(str, "QVariantMap", "QVariantList", "QVariantList", "QVariantList", int, result="QVariantMap")
    def price(self, _engine, opts, sizes, frames, skip, picked):
        """The time estimate shown while no job runs (DepthEstimate.qml's pricer)."""
        from . import eta as E
        try:
            return E.price(opts, sizes, frames, skip, picked, settings_store.load(E.OWNER))
        except Exception:
            logger.exception("H3's time estimate failed")
            return {}

    @Slot(float, float)
    def _on_eta(self, clip, batch):
        self._eta = (clip, batch)
        self.framesChanged.emit()

    @Property(str, notify=framesChanged)
    def timeLeft(self):
        left = self._speed[1]
        return R._clock(left) if self._task and left >= 0 else ""

    @Property(str, notify=infoChanged)
    def progressCount(self):
        current = self._done + 1 if self._task else self._done
        from studio import marker_run           # a colour's run: the whole run's count (2026-12-10)
        return marker_run.count_text(self, current, self._total)

    @Slot(str)
    def _on_status(self, text):
        self._status = text
        self.infoChanged.emit()

    @Slot(int, int)
    def _on_progress(self, done, total):
        self._done, self._total = done, total
        self.infoChanged.emit()

    @Slot(str, str, str)
    def _on_clip(self, name, res, frames):
        self._clip = (name, res, frames)
        self.infoChanged.emit()

    @Slot(int, int, str)
    def _on_frames(self, done, total, phase):
        self._frames = (done, total, phase)
        self.framesChanged.emit()

    @Slot(float, float)
    def _on_speed(self, fps, left):
        self._speed = (fps, left)
        self.framesChanged.emit()

    # ---- GpuJobs (studio/gpu_jobs.py) ---------------------------------------------------------

    def holds_gpu(self) -> bool:
        return False                    # the model goes at the end of every batch

    def release_gpu(self):
        return None

    def _claim(self) -> bool:
        jobs = getattr(self, "jobs", None)
        return jobs is None or jobs.claim(JOB_ID, self)

    # ---- commands -----------------------------------------------------------------------------

    @Slot()
    def startSelected(self) -> None:
        picked = self.queue.checked_paths()
        if not picked:
            self.toast.emit("warning", "Process Selected", "Tick the clips to process in Upcoming Jobs first.")
            return
        from studio import marker_run
        if marker_run.intercept(self, picked, lambda p: self.start(p)):      # a marker colour: chapter by chapter (2026-12-05)
            return
        self.start(picked)

    @Slot(str)
    def startClip(self, path: str) -> None:
        from studio import marker_run          # on a marker colour: with its chapter's folders (2026-12-07)
        if marker_run.route_clip(self, path, lambda p: self.startClip(p[0])):
            return
        if path:
            self.start([path])

    @Slot(str)
    def testClip(self, path: str) -> None:
        from studio import marker_run          # on a marker colour: with its chapter's folders (2026-12-07)
        if marker_run.route_clip(self, path, lambda p: self.testClip(p[0]), test=True):
            return
        if path:
            self.start([path], test=True)

    @Slot()
    def start(self, only=None, test: bool = False) -> None:
        """The batch -- or, from Upcoming Jobs, only the clips in `only`; `test`: a Test Render."""
        if only is None and not test:
            from studio import marker_run
            if marker_run.intercept(self, None, lambda p: self.start(p)):      # a marker colour: chapter by chapter (2026-12-05)
                return
        from studio.clip_queue import move_pending
        from studio.stages.depthcrafter.runner import InputError, discover_sources
        if project_memory.refuse_start(self) or move_pending(getattr(self, "queue", None), self.toast):
            return
        if self._thread is not None and self._thread.is_alive():
            self.toast.emit("warning", "Busy", "An H3 job is running. Please wait.")
            return
        self.save()
        opts = S.snapshot(self._values())
        if not self.weightsInstalled:
            self.toast.emit("error", "Cannot start",
                            self.missingText)
            return
        path = opts["input_dir_or_file_var"]
        try:
            specs, single = discover_sources(path)
        except InputError as e:
            self.toast.emit("error", "Cannot start", str(e))
            return
        if only:
            keys = {os.path.normcase(os.path.abspath(p)) for p in only}
            specs = [s for s in specs if os.path.normcase(os.path.abspath(s["path"])) in keys]
        if not specs:
            self._on_status("Nothing to process.")
            self.toast.emit("warning", "Nothing to process", f"No videos found in\n{path}")
            return
        if test:
            from studio import test_renders
            opts["output_dir"] = test_renders.folder(opts["output_dir"])
        runner = R.H3Runner(opts, _QtHooks(self), self._stop, move_originals=S.moves_finished(opts, single, test),
                             stop_now=self._stop_now)
        if not self._claim():
            self._on_status("Ready")
            return
        facts: Dict[str, tuple] = {}
        sizes, counts = list(self.queue.property("clipSizes") or []), list(self.queue.property("clipFrames") or [])
        for i, p in enumerate(self.queue.property("clipPaths") or []):
            wh = [int(x) for x in str(sizes[i] if i < len(sizes) else "").split("x") if x.isdigit()]
            if len(wh) == 2 and i < len(counts):
                facts[os.path.normcase(os.path.abspath(str(p)))] = (int(counts[i] or 0), *wh)
        runner.facts = {s["path"]: facts.get(os.path.normcase(os.path.abspath(s["path"])), (0, 0, 0)) for s in specs}
        self._launch(runner, specs, test)

    @Slot("QVariantList")
    def upscale(self, paths) -> None:
        """Upcoming Jobs' 2x icon and Upscale Map to 2x (user, 2026-12-23): these clips' 1x maps through H3's 2x step alone,
        each 2x map in the old one's place. The clips stay where they are."""
        from studio.clip_queue import move_pending
        from . import upscale as U
        if move_pending(self.queue, self.toast):
            return
        if self._thread is not None and self._thread.is_alive():
            self.toast.emit("warning", "Busy", "An H3 job is running. Please wait.")
            return
        gone = U.missing()
        if gone:
            self.toast.emit("error", "Cannot upscale", "Missing: " + ", ".join(os.path.basename(p) for p in gone))
            return
        specs = [{"path": p, "type": "video_file", "basename": os.path.splitext(os.path.basename(p))[0], "map": m}
                 for p, m in ((str(p), self.queue.upscaleMap(str(p))) for p in paths or []) if m]
        if not specs:
            self.toast.emit("warning", "Nothing to upscale", "No H3 map made without 2x Upscale was found for it.")
            self.queue.rescan()
            return
        opts = dict(S.snapshot(self._values()), upscale=True)
        runner = U.UpscaleRunner(opts, _QtHooks(self), self._stop, move_originals=False, stop_now=self._stop_now)
        if not self._claim():
            self._on_status("Ready")
            return
        self._launch(runner, specs, False)

    def _launch(self, runner, specs, test: bool) -> None:
        self.queue.new_job()
        from studio.stage_queue import note_clips     # what a stage queued behind this job takes (2026-12-28)
        note_clips(self, [s["path"] for s in specs])
        self._test_run = bool(test)
        self._runner = runner
        self._stop.clear()
        self._stop_now.clear()
        self._clip = ("N/A", "N/A", "N/A")
        self._frames = (0, 0, "")
        self._speed = (0.0, -1.0)
        self._eta = (-1.0, -1.0)
        self._done, self._total = 0, len(specs)
        self._task = "batch"
        self.queue.hold(True)
        self.stateChanged.emit()
        self.infoChanged.emit()
        self.framesChanged.emit()
        self._on_status(f"Starting {len(specs)} clip(s)...")

        def work():
            completed = False
            try:
                wait_for_gpu(self)
                completed = bool(runner.run_batch(specs))
            except Exception:
                logger.exception("H3 batch failed")
                self._sigStatus.emit("Error: the batch failed. See console.")
            finally:
                self._sigFinished.emit(completed and not self._stop_now.is_set())

        self._thread = threading.Thread(target=work, name="h3-batch", daemon=True)
        self._thread.start()

    @Slot(bool)
    def _on_finished(self, completed: bool) -> None:
        runner, self._runner = self._runner, None
        self._task = ""
        self._thread = None
        self.queue.hold(False)
        self.queue.rescan()
        outcome = runner.outcome if runner is not None else Outcome()
        if not completed and not outcome.error and not self._stop.is_set():
            outcome.error = "The batch ended with an error."
        stopped = self._stop.is_set()
        up = runner is not None and bool(runner.opts.get("upscale"))
        v = verdict("2x Upscale" if up else "H3", outcome, stopped=stopped)
        test, self._test_run = self._test_run, False
        if not test and not up and runner is not None:
            from studio import send_back
            send_back.restore_input(self, runner.opts.get("input_dir_or_file_var"))   # a rerun's one clip: done
        self._status = v.title
        self.stateChanged.emit()
        self.infoChanged.emit()
        if v.handoff and not test and not up and runner is not None:
            self._record_job_handoff(runner.opts)
        moved = [m for m in (runner.made if runner is not None else []) if m.get("set_aside")]
        text = v.text
        if test and runner is not None:
            text += f"\nIn {runner.opts.get('output_dir')}"
        if up and len(runner.made) == 1:
            text += f"\n{os.path.basename(runner.made[0]['map'])} is now the 2x map."
        if moved:
            text += ("\nThe map it replaced is kept in " + os.path.dirname(moved[0]["set_aside"])
                     if len(moved) == 1 else
                     f"\nThe {len(moved)} maps it replaced are kept in their own kind's folder.")
        if runner is not None and not up and runner.made and str(runner.opts.get("output_format", "")).startswith("PNG"):
            text += "\nSaved as PNG pictures: Splatting reads depth maps as videos, so pick a video Output Format for it."
        self.toast.emit(v.kind, ("Test render: " if test else "") + v.title, text)
        if runner is not None and not test:
            self._show_in_splatting(runner.made)

    def _show_in_splatting(self, made) -> None:
        """Splatting lists the new maps at once (user, 2026-10-25: "so it instantly shows the new results in
        splatting"). Its preview needs nothing: the claim made it let go of its clip (so the DepthCrafter map
        could move), and GpuJobs loads the clip it showed again after the job -- now with the new map."""
        sp = self.splatting
        if sp is None or not made:
            return
        try:
            sp.preview.queue.rescan()
        except Exception:
            logger.debug("Could not refresh Splatting's list after the run", exc_info=True)

    @Slot()
    def stop(self) -> None:
        """Stop now: the clip running is cut off (its map isn't written; the old one stays)."""
        from studio import marker_run
        marker_run.cancel(self)                 # a marker colour's chain ends here (2026-12-05)
        if self._thread is not None and self._thread.is_alive():
            logger.info("Stop requested: stopping now.")
            self._stop_now.set()
            self._stop.set()
            self._on_status("Stopping...")

    @Slot()
    def stopAfterClip(self) -> None:
        from studio import marker_run
        marker_run.cancel(self)                 # a marker colour's chain ends here (2026-12-05)
        if self._thread is not None and self._thread.is_alive():
            logger.info("Stop requested: stopping after the current clip.")
            self._stop.set()
            self._on_status("Stopping after the current clip...")

    @Slot(str)
    def restoreInputs(self, folder_type: str) -> None:
        from studio.stages.depthcrafter.runner import InputError, restore_input_files
        try:
            _restored, errors, msg = restore_input_files(self._map.value("input_dir_or_file_var"), folder_type)
            self._on_status(msg)
            self.toast.emit("warning" if errors else "success", f"Restore {folder_type.capitalize()}", msg)
        except InputError as e:
            self.toast.emit("error", f"Restore {folder_type.capitalize()}", str(e))
        self.queue.rescan()

    @Slot()
    def openOutputFolder(self) -> None:
        runner = self._runner
        folder = runner.opts.get("output_dir") if runner is not None else None
        err = self._shell.openFolder(folder or self._map.value("output_dir"))
        if err:
            self.toast.emit("warning", "Open Output Folder", err)

    def shutdown(self) -> None:
        self._save_timer.stop()
        self.save()
        if self._thread is not None and self._thread.is_alive():
            logger.info("Stopping H3 before exit...")
            self._stop_now.set()
            self._stop.set()
            self._thread.join(timeout=10)

    # ---- Splatting's "Rerun with H3" ------------------------------------------------------------

    @Slot(str, str)
    def loadForRerun(self, source: str, output: str) -> None:
        """That one clip as the input, the folder its depth map lives in as the output (as DepthCrafter's
        rerun). Start runs it; the map there moves into its kind's folder when the new one is written, and
        Splatting shows the clip afresh."""
        if self._task:
            self.toast.emit("warning", "H3 is busy", "Wait for its job to finish, then try again.")
            return
        source = os.path.normpath(source)
        output = os.path.normpath(output) if output else ""
        from studio import send_back
        send_back.remember_input(self, source)    # put back once this rerun has run (2026-11-18)
        for key, value in (("input_dir_or_file_var", source), ("output_dir", output)):
            if value:
                self._map.insert(key, value)
                self._last_good[key] = value
        self._maybe_leave_chapter()
        self.save()
        self.toast.emit("info", "Ready to re-run",
                        f"{os.path.basename(source)}\nOutput: {output or '(unchanged)'}\n"
                        "Check the settings, then press Start.")

    @Slot("QVariantMap")
    def takeBack(self, plan) -> None:
        """Splatting's "Rerun with H3" for one clip or its ticked ones (studio.send_back): one clip as
        loadForRerun, several ticked in the list."""
        from studio import send_back

        def set_field(key, value):
            self._map.insert(key, value)
            self._last_good[key] = value
        send_back.take_back(self, self.queue, dict(plan or {}), set_field)

    # ---- Scene Cut import and job handoff ---------------------------------------------------------

    @Property(str, notify=sceneCutChanged)
    def sceneCutDescription(self):
        return self._scene_cut_desc

    def _import_plan(self):
        """With a project open: the chapter Import from Scene Cut fills input and output from."""
        from core.ui.job_handoff import get_source_record
        return project_memory.import_plan(self, self._shell, STAGE, get_source_record(STAGE), ("source",),
                                          ("scenecut",))

    @Slot()
    def refreshSceneCut(self) -> None:
        self._scene_cut_desc = ""
        try:
            from core.ui.job_handoff import describe, get_source_record, in_project
            plan = self._import_plan()
            record = get_source_record(STAGE)
            if plan:
                self._scene_cut_desc = plan["description"]
            elif record and record.get("source") and in_project(record, self._shell.projectFolder, ("source",)):
                self._scene_cut_desc = describe(record) or record["source"]
        except Exception:
            logger.debug("Could not read the Scene Cut handoff", exc_info=True)
        self.sceneCutChanged.emit()

    @Slot()
    def importFromSceneCut(self) -> None:
        try:
            from core.ui.job_handoff import get_source_record, in_project
            plan = self._import_plan()
            if plan:                # the whole stage from one chapter of the project (2026-11-12)
                filled = project_memory.apply_import(self, plan)
                self._on_status(f"Imported {filled} from Scene Cut ({plan['name']}).")
                return
            record = get_source_record(STAGE) or {}
            source = record.get("source") if in_project(record, self._shell.projectFolder, ("source",)) else None
            if source:
                self._map.insert("input_dir_or_file_var", os.path.normpath(source))
                self._last_good["input_dir_or_file_var"] = os.path.normpath(source)
                self._maybe_leave_chapter()
                self._save_timer.start()
                unsure = project_memory.check_output(self)
                self._on_status("Imported source clips from Scene Cut."
                                + (" Pick its Output folder: the one set is a chapter's, or none." if unsure else ""))
        except Exception:
            logger.exception("Import from Scene Cut failed")

    def _record_job_handoff(self, opts: Optional[dict] = None) -> None:
        """Splatting's Import from DepthCrafter: this run's folders (its Start-time snapshot)."""
        opts = opts or {}
        try:
            from core.ui.job_handoff import record_job
            record_job(STAGE, {"source": opts.get("input_dir_or_file_var") or self._map.value("input_dir_or_file_var"),
                               "depth": opts.get("output_dir") or self._map.value("output_dir"),
                               "_origin": OWNER})
        except Exception:
            logger.debug("Could not record job handoff", exc_info=True)

    # ---- chapters (DepthCrafter's paths for a chapter; its own pick) ----------------------------

    chapters = Property("QVariantList", lambda self: self._chapters, notify=chapterChanged)
    chapterNum = Property(int, lambda self: self._chapter_num, notify=chapterChanged)
    hasProject = Property(bool, lambda self: bool(self._shell.projectFolder), notify=chapterChanged)
    # on the project with no chapter and no folders yet: Start is refused (project_memory)
    needsChapter = Property(bool, lambda self: project_memory.needs_chapter(self), notify=chapterChanged)

    @Slot()
    def useProjectFolders(self) -> None:
        """A folder's "Use <project>'s folder": this stage back on the open project."""
        project_memory.reland(self)

    @Slot()
    def refreshChapters(self) -> None:
        from studio import marker_mode
        self._chapters = marker_mode.stage_entries(self._shell)      # Resolve's marker colours first (2026-12-05)
        saved = self._shell.stageChapter(OWNER)
        nums = {c["num"] for c in self._chapters}
        self._chapter_num = saved.get("num", -1) if saved.get("num") in nums else -1
        if self._chapter_num >= 0:
            self._chapter_expected = self._shell.stagePaths(STAGE, self._chapter_num, saved.get("name", ""))
        self.chapterChanged.emit()

    #: the folders a chapter fills (marker_mode reads it; pickChapter writes them itself)
    _CHAPTER_FIELDS = (("input", "input_dir_or_file_var"), ("output", "output_dir"))

    @Slot(int)
    def pickChapter(self, num: int) -> None:
        from studio import marker_mode
        if marker_mode.pick(self, OWNER, num):      # a Resolve marker colour (2026-12-05)
            return
        if num < 0:
            self._chapter_num = -1
            self._chapter_expected = {}
            self._shell.setStageChapter(OWNER, {})
            self.chapterChanged.emit()
            return
        name = next((c["name"] for c in self._chapters if c["num"] == num), "")
        paths = self._shell.stagePaths(STAGE, num, name)
        self._chapter_applying = True
        try:
            for role, key in (("input", "input_dir_or_file_var"), ("output", "output_dir")):
                if paths.get(role):
                    value = os.path.normpath(paths[role])
                    self._map.insert(key, value)
                    self._last_good[key] = value
        finally:
            self._chapter_applying = False
        self._chapter_num = num
        self._chapter_expected = paths
        self._shell.setStageChapter(OWNER, {"num": num, "name": name})
        self._save_timer.start()
        self.chapterChanged.emit()
        if not getattr(self, "_restoring", False):
            self.toast.emit("info", "Chapter selected", f"{name}\nInput and output now point at this chapter.")

    def _maybe_leave_chapter(self) -> None:
        if self._chapter_num < 0:
            return
        exp = self._chapter_expected
        if not (chapter_paths.same_place(exp.get("input"), self._map.value("input_dir_or_file_var"))
                and chapter_paths.same_place(exp.get("output"), self._map.value("output_dir"))):
            self._chapter_num = -1
            self._shell.setStageChapter(OWNER, {})
            self.chapterChanged.emit()
