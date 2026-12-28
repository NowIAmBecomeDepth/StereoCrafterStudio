"""adapters.py -- Auto Convert's way into the real stages (Auto Convert, 2026-11-16).

The sequencer (sequencer.py) drives a run through StageAdapters -- start, busy, stop, what came of each
clip. Here is one for each stage, over the real stage controllers:

    scenecut      SceneCutAdapter      the whole movie, split flat into the project's Source Clips folder
    depthcrafter  DepthCrafterAdapter  its resume prompts answered so a run never waits on a dialog
    prepare       PrepareAdapter       each clip's convergence (and a fixed disparity) into its sidecar
    splatting     SplattingAdapter     Auto 3D or a fixed disparity; both splats Inpainting and Merging read
    inpainting    InpaintingAdapter    Inpainting V1
    merging       MergingAdapter       a clip without its original fails, never sits on a dialog
    final         FinalAdapter         Merge All to One Video over the project's merged clips

Each stage is put on the project the way the app does when the user opens a project and picks its
"Whole project" entry: the Shell's project folder, then the stage's own chapter pick (project_memory's
quiet pick), so every folder field is the stage's own, from Shell.stagePaths. The run's options go in
through the same path a page's control takes (the settings map, then the controller's own
_on_value_changed), so the stage's saved settings stay coherent.

Performance: nothing here works while a stage is busy. is_busy() is a flag read; results() (disk
lookups) is only asked once a stage is idle. After a start, busy is reported once whatever the stage
says, so a stage that finished between two polls is still seen to have run (the sequencer would
otherwise wait START_TIMEOUT_S for it) -- except when the start was refused with a reason.

Duck-typed throughout: the tests hand in fakes with the controllers' method and signal names.
"""

from __future__ import annotations

import gc
import json
import logging
import os
import re
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from core.common.atomic_json import read_json, write_json_atomic
from studio.autoconvert import project as P
from studio.autoconvert import plan
from studio.autoconvert import dc_auto
from studio.autoconvert.borrow import borrowed
from studio.autoconvert.plan import (AUTO_DILATE_LEFT, AUTO_DILATE_X, MAX_CONVERGENCE_STEP, STAGES,  # noqa: F401
                                     V2_MIN_DILATE_X, Options,
                                     parse_resolution)
from studio.autoconvert.sequencer import StageAdapter

logger = logging.getLogger("studio.autoconvert.adapters")

Result = Tuple[str, str]


def _fwd(path: Any) -> str:
    return str(path or "").replace("\\", "/").rstrip("/")


def _key(path: Any) -> str:
    return os.path.normcase(os.path.normpath(str(path or ""))) if path else ""


def _stem(path: str) -> str:
    base = os.path.basename(str(path).rstrip("/\\"))
    return base if os.path.isdir(path) else os.path.splitext(base)[0]


def busy_of(ctl: Any) -> bool:
    """A controller's busy flag: is_busy() where it has one, else its busy property (as gpu_jobs reads it)."""
    fn = getattr(ctl, "is_busy", None)
    if callable(fn):
        return bool(fn())
    return bool(getattr(ctl, "busy", False))


# ---- the movie's colour (user, 2026-11-17: HDR retag) -----------------------------------------------------------

#: what probes a movie (preflight.probe_source; the tests put their own here)
_probe: Optional[Callable[[str], Optional[dict]]] = None
_hdr_cache: Dict[Tuple[str, int, float], bool] = {}
#: the Colour Tags every stage writes for an HDR-tagged movie with Options.hdr_retag on
RETAG = "BT.709 L"


def source_is_hdr(path: str) -> bool:
    """The movie is tagged HDR (PQ or HLG): one ffprobe, kept per file (size + time)."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    key = (_key(path), st.st_size, st.st_mtime)
    if key not in _hdr_cache:
        from studio.autoconvert import preflight
        try:
            facts = (_probe or preflight.probe_source)(path) or {}
        except Exception:
            facts = {}
        _hdr_cache[key] = str(facts.get("color_transfer") or "").lower() in preflight.HDR_TRANSFERS
    return _hdr_cache[key]


def run_tags(options: Options) -> Optional[str]:
    """The Colour Tags this run gives every stage: Rec.709 for an HDR-tagged movie with hdr_retag on, else
    None (the stages' own setting stays)."""
    if options.hdr_retag and options.source and source_is_hdr(options.source):
        return RETAG
    return None


# ---- each merged scene checked (user, 2026-11-17) ------------------------------------------------------------

#: the checks' verdicts, beside the project's run file: {clip: {"merged", "size", "mtime", "why"}}
CHECKS_RECORD = ".autoconvert_checks.json"
#: a merged scene this many frames (or this share) away from its clip is cut short or padded
FRAME_SLACK, FRAME_SHARE = 2, 0.02
#: a depth map whose middle frame varies less than this (0..255) over a picture that varies more than
#: PICTURE_STD is flat: the scene came out with no depth
FLAT_STD, PICTURE_STD = 1.0, 8.0
FLAT_WHY = "Its depth map came out flat, so it would have no 3D."


def _middle_std(path: str) -> Optional[float]:
    """The grey standard deviation (0..255) of a video's middle frame, None when it can't be read."""
    try:
        import cv2
        cap = cv2.VideoCapture(path)
        try:
            n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if n > 1:
                cap.set(cv2.CAP_PROP_POS_FRAMES, n // 2)
            ok, frame = cap.read()
        finally:
            cap.release()
        if not ok or frame is None:
            return None
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        return float(grey.std())
    except Exception:
        return None


def check_scene(merged: str, source: str, depth: str) -> str:
    """Why a merged scene isn't right, "" when it is (or can't be told: only what is seen fails it): its
    length against its clip's, and a flat depth map under a picture with something in it."""
    from studio import merge_all
    try:
        got, want = merge_all.probe(merged)["frames"], merge_all.probe(source)["frames"]
        if want > 0 and got > 0 and abs(got - want) > max(FRAME_SLACK, FRAME_SHARE * want):
            return f"Its 3D video has {got} frames where the scene has {want}."
    except Exception:
        pass
    if depth:
        d, p = _middle_std(depth), _middle_std(source)
        if d is not None and p is not None and d < FLAT_STD and p > PICTURE_STD:
            return FLAT_WHY
    return ""


class SceneChecks:
    """The verdicts, kept per merged file (size + time) so each is worked out once."""

    def __init__(self, project: str):
        self.path = os.path.join(project, CHECKS_RECORD)
        try:
            got = read_json(self.path)
            self.rows = got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            self.rows = {}

    @staticmethod
    def _stamp(path: str) -> Optional[Tuple[int, float]]:
        try:
            st = os.stat(path)
            return st.st_size, round(st.st_mtime, 3)
        except OSError:
            return None

    def known(self, clip: str, merged: str) -> Optional[str]:
        """The verdict for this very file, None when it has none."""
        row = self.rows.get(clip)
        stamp = self._stamp(merged)
        if isinstance(row, dict) and stamp and row.get("merged") == _fwd(merged) and \
                (row.get("size"), row.get("mtime")) == stamp:
            return str(row.get("why") or "")
        return None

    def verdict(self, clip: str, merged: str, source: str, depth: str) -> str:
        got = self.known(clip, merged)
        if got is not None:
            return got
        why = check_scene(merged, source, depth)
        stamp = self._stamp(merged) or (0, 0.0)
        self.rows[clip] = {"merged": _fwd(merged), "size": stamp[0], "mtime": stamp[1], "why": why}
        if why:
            logger.warning("Auto Convert: %s kept in 2D: %s", clip, why)
        try:
            write_json_atomic(self.path, self.rows, indent=1)
        except OSError:
            logger.warning("Auto Convert: couldn't write %s", self.path, exc_info=True)
        return why


def ensure_project(shell: Any, project_dir: str) -> None:
    """The project open in the Shell, as the title bar's picker opens one: listed (addProject), then
    the Shell's project folder -- whose projectChanged lands every stage on it (project_memory)."""
    want = _fwd(project_dir)
    if shell is None:
        raise RuntimeError("Studio's project list isn't available.")
    add = getattr(shell, "addProject", None)
    if callable(add):
        try:
            add(want)
        except Exception:
            logger.debug("Auto Convert: addProject(%s) failed", want, exc_info=True)
    if _key(getattr(shell, "projectFolder", "")) != _key(want):
        shell.projectFolder = want


# ---- the shared part ---------------------------------------------------------------------------------------

class _ThreadBusy:
    """An adapter's own step as GpuJobs sees a claimant: busy while the step's thread runs (its is_busy has
    first-read effects meant for the sequencer, so GpuJobs reads _real_busy through this)."""

    def __init__(self, adapter):
        self._adapter = adapter

    def is_busy(self) -> bool:
        a = self._adapter
        return bool(a._in_start or a._real_busy())


def apply_setting(ctl: Any, key: str, value: Any, name: str = "") -> bool:
    """One setting, as a page control writes it: into the settings map, then the controller's own
    _on_value_changed (coercion, validation, side effects, the save timer). False when it was
    already so, or the stage has no such setting."""
    m = ctl._map
    if key not in set(m.keys()):
        logger.warning("Auto Convert: %s has no setting %r; left as it is.", name or "a stage", key)
        return False
    if m.value(key) == value:
        return False
    before = {k: m.value(k) for k in m.keys()}
    m.insert(key, value)
    handler = getattr(ctl, "_on_value_changed", None)
    if callable(handler):
        handler(key, value)
    else:
        setter = getattr(ctl, "_set", None)
        if callable(setter):
            setter(key, value)
    borrowed.note(ctl, before)            # the page's own, put back when the run isn't going any more
    return True


class ControllerAdapter(StageAdapter):
    """One stage controller as the sequencer sees it. Subclasses say how to start on clips (_launch),
    how to read busy (_real_busy), how to stop, and what a clip's result is (_result)."""

    stage = ""
    name = ""
    #: put the stage on the project's WHOLE entry before each start
    whole = True
    #: the stage's own settings the run sets: (key, value) pairs from apply_options()

    def __init__(self, controller: Any, shell: Any, project_dir: str, options: Any):
        self.ctl = controller
        self.shell = shell
        self.options = (options if isinstance(options, Options) else Options.from_dict(options)).resolved()
        self.project = _fwd(project_dir or self.options.project_dir)
        self._problem = ""            # this adapter's own reason (a refusal it found)
        self._refusal = ""            # a warning / error the stage said during start()
        self._error = ""              # the stage's last error since the last start
        self._warning = ""            # ...and its last warning
        self._listening = False       # the stage's notes are ours only after our start
        self._in_start = False
        self._first_read = False      # busy reported once after a start (see the module doc)
        self._driving = False         # the stage is running a start of ours
        self._failed: Dict[str, str] = {}
        self._index: Optional[P.ClipIndex] = None     # one listing of the folders while results are read
        for name in ("toast", "message"):
            sig = getattr(controller, name, None)
            if sig is not None and hasattr(sig, "connect"):
                sig.connect(self._on_note)

    # -- the stage's notes ---------------------------------------------------------------------------------

    def _on_note(self, kind: str, title: str = "", text: str = "") -> None:
        if not self._listening:
            return
        kind = str(kind or "").lower()
        said = ": ".join(t for t in (str(title or "").strip(), " ".join(str(text or "").split())) if t)
        if said:            # the page shows no dialog for it while Auto Convert drives: the log keeps it
            logger.info("Auto Convert: %s said (%s) %s", self.name, kind or "note", said)
        if kind == "error":
            self._error = said
        elif kind == "warning":
            self._warning = said
        if self._in_start and kind != "success":
            self._refusal = said                    # counted only if the stage didn't go busy

    def problem(self) -> str:
        return self._problem or self._refusal or self._error or self._warning

    def retarget(self, project_dir: str, options: Any) -> None:
        """This adapter onto another run (its project folder and options): for a Sequencer kept for the
        whole session -- build() once, retarget() before each begin()."""
        self.options = (options if isinstance(options, Options) else Options.from_dict(options)).resolved()
        self.project = _fwd(project_dir or self.options.project_dir)
        self._problem = self._refusal = self._error = self._warning = ""
        self._failed = {}
        self._first_read = self._driving = self._listening = False

    # -- the sequencer's calls -------------------------------------------------------------------------------

    def start(self, clips: List[str]) -> None:
        clips = [str(c) for c in clips]
        self._problem = self._refusal = self._error = self._warning = ""
        self._failed = {}
        self._listening = True
        self._first_read = True
        self._driving = False
        try:
            self.prepare_stage()
        except Exception as e:
            logger.exception("Auto Convert: %s couldn't be put on the project", self.name)
            self._problem = f"{self.name} couldn't be put on the project: {e}"
            self._first_read = False
            return
        self._index = P.ClipIndex(self.project)
        try:
            todo = [c for c in clips if not self._is_done(c)]
        finally:
            self._index = None
        if clips and not todo:
            logger.info("Auto Convert: %s has nothing left to do for these clips.", self.name)
            return                                  # busy once, then idle: harvested as done
        other = self._other_running()
        if other:
            self._problem = f"{other} is running; wait for it to finish or stop it, then Resume."
            self._first_read = False
            return
        self._in_start = True
        try:
            self._launch(todo)
        except Exception as e:
            logger.exception("Auto Convert: %s didn't start", self.name)
            self._problem = f"{self.name} didn't start: {e}"
        finally:
            self._in_start = False
        busy = self._real_busy()
        self._driving = busy or not (self._problem or self._refusal)
        if not busy and (self._problem or self._refusal):
            self._first_read = False                # refused, and says why: not seen as running

    def _claim_gpu(self, job_id: str, name: str) -> bool:
        """A step that runs its own thread (not a stage's job) claims the GPU through the stages' GpuJobs, as
        a stage does (user, 2026-11-19): the previews let go of theirs, come back once the step's thread has
        ended, and a stage job started by hand meanwhile is refused instead of competing. False: refused
        (self._problem says why). No GpuJobs (the tests' stand-ins): True."""
        jobs = getattr(self.ctl, "jobs", None)
        claim = getattr(jobs, "claim", None)
        if not callable(claim):
            return True
        owner = self.__dict__.get("_gpu_owner")
        if owner is None:
            owner = self._gpu_owner = _ThreadBusy(self)
        if claim(job_id, owner, name=name):
            return True
        self._problem = self._problem or f"{name}: another stage is running a job; wait for it to finish."
        return False

    def _wait_gpu(self) -> None:
        """From the step's thread, before it loads anything: the releases its claim asked for done."""
        wait = getattr(getattr(self.ctl, "jobs", None), "wait_for_releases", None)
        if callable(wait):
            try:
                wait()
            except Exception:
                logger.exception("Auto Convert: waiting for the GPU hand-over failed")

    def is_busy(self) -> bool:
        real = self._real_busy()
        if self._first_read:
            self._first_read = False
            return True
        if not real:
            self._driving = False
        return real

    def results(self, clips: List[str]) -> Dict[str, Result]:
        self._listening = False                     # the step is being harvested: later notes aren't ours
        out: Dict[str, Result] = {}
        self._index = P.ClipIndex(self.project)
        try:
            for clip in clips:
                got = self._failed_result(clip) or self._result(clip)
                if got is not None:
                    out[clip] = got
        finally:
            self._index = None
        return out

    def _outputs(self, clip: str) -> Dict[str, str]:
        """project.clip_outputs for one clip, over the shared listing while there is one."""
        return P.clip_outputs(self.project, clip, self._index)

    # -- for the subclasses ------------------------------------------------------------------------------------

    def prepare_stage(self) -> None:
        """The stage on the project's WHOLE entry and the run's options in: the project made (idempotent),
        opened in the Shell, the stage's chapter list read again and Whole project picked, quietly."""
        P.create(self.options.source, self.project)
        ensure_project(self.shell, self.project)
        refresh = getattr(self.ctl, "refreshChapters", None)
        if callable(refresh):
            refresh()
        if self.whole:
            self._pick_whole()
        self.apply_options()

    def _pick_whole(self) -> None:
        from core.ui.chapters import WHOLE
        from studio import project_memory
        project_memory._pick(self.ctl, WHOLE)          # the quiet pick a project switch makes
        if getattr(self.ctl, "_chapter_num", WHOLE) != WHOLE:
            raise RuntimeError("its Whole project entry couldn't be picked")

    def apply_options(self) -> None:
        """The run's options for this stage, set as the page's controls set them."""

    def _apply(self, key: str, value: Any) -> bool:
        """One setting, as a page control writes it (apply_setting)."""
        return apply_setting(self.ctl, key, value, self.name)

    def _values(self) -> Dict[str, Any]:
        return dict(self.ctl._values())

    def _other_running(self) -> str:
        """The name of another stage running a job of its own, through the stages' GpuJobs ("" when none,
        or no GpuJobs)."""
        jobs = getattr(self.ctl, "jobs", None)
        running = getattr(jobs, "running", None)
        if not callable(running):
            return ""
        try:
            entry = running()
        except Exception:
            return ""
        if entry and entry[2] is not self.ctl:
            return str(entry[1])
        return ""

    def _map_clips(self, todo: Sequence[str], listed: Sequence[str], key: Callable[[str], str],
                   where: str) -> List[str]:
        """The stage's own listed paths for these clip ids (matched by `key`, case-blind), in the list's
        order. None found: this adapter's problem says so and [] comes back."""
        want = {c.lower(): c for c in todo}
        paths, seen = [], set()
        for p in listed:
            k = str(key(p) or "").lower()
            if k in want and k not in seen:
                seen.add(k)
                paths.append(p)
        lost = [want[k] for k in want if k not in seen]
        if lost:
            logger.warning("Auto Convert: %s: %d clip(s) not in %s: %s", self.name, len(lost), where,
                           ", ".join(lost[:10]))
        if not paths:
            self._problem = (f"None of the {len(want)} clip(s) {self.name} was to work on is in {where}"
                             f"{' (' + ', '.join(lost[:3]) + ('...' if len(lost) > 3 else '') + ')' if lost else ''}.")
        return paths

    def _failed_result(self, clip: str) -> Optional[Result]:
        why = self._failed.get(clip)
        return ("failed", why) if why is not None else None

    def _is_done(self, clip: str) -> bool:
        got = self._result(clip)
        return bool(got) and got[0] == "done"

    def _launch(self, todo: List[str]) -> None:
        raise NotImplementedError

    def _real_busy(self) -> bool:
        return busy_of(self.ctl)

    def _result(self, clip: str) -> Optional[Result]:
        return None


# ---- Scene Cut ---------------------------------------------------------------------------------------------

#: Scene Cut's "Whole Movie (all chapters)" pick (studio/stages/scenecut/controller.py WHOLE_MOVIE).
SCENECUT_WHOLE_MOVIE = -2
#: What a finished Scene Cut run left: {"movie", "scenes", "finished"} -- the clip list is only taken as
#: the run's once Scene Cut said "Done!" for all of them (a stopped or partly failed split is not).
SCENECUT_RECORD = ".autoconvert_scenecut.json"
_DONE = re.compile(r"Done!\s+Found\s+(\d+)\s+scenes", re.IGNORECASE)


def credit_scenes(rows: Sequence[Any], spans: Sequence[Tuple[float, float]]) -> set:
    """The clip ids (lower case) of P.scene_times rows that are end credits; none when every row would be."""
    from studio.autoconvert import credits
    got = {r[0].lower() for r in rows if credits.is_credits(spans, r[3], r[4])} if spans else set()
    return got if len(got) < len(rows) else set()


class SceneCutAdapter(ControllerAdapter):
    """The whole movie through Scene Cut, its clips straight into the project's Source Clips folder:
    Split Video on, Split into chapters off (one flat folder, the user's choice)."""

    stage = "scenecut"
    name = "Scene Cut"
    whole = False                               # Scene Cut's own Whole Movie pick, below

    def __init__(self, controller: Any, shell: Any, project_dir: str, options: Any, trial_fn: Any = None):
        super().__init__(controller, shell, project_dir, options)
        # a test run (Options.trial): only its few scenes, cut by trialcut on a thread of ours, not Scene Cut
        # over the whole movie (user, 2026-11-17). `trial_fn`: trialcut.make's stand-in for the tests.
        self._trial_fn = trial_fn
        self._trial_thread: Optional[threading.Thread] = None
        self._trial_stop = threading.Event()

    @property
    def record_path(self) -> str:
        return os.path.join(self.project, SCENECUT_RECORD)

    def _auto_crop(self) -> bool:
        m = getattr(self.ctl, "_map", None)
        if m is not None and "auto_crop" in set(m.keys()):
            return bool(m.value("auto_crop"))
        return True

    def prepare_stage(self) -> None:
        if self.options.trial:
            P.create(self.options.source, self.project)
            ensure_project(self.shell, self.project)
            return
        P.create(self.options.source, self.project)
        ensure_project(self.shell, self.project)
        self.ctl.refreshChapters()
        # Whole Movie: output_dir is the project's Source folder (chapters.stage_paths("scenecut", ..., -1))
        self.ctl.pickChapter(SCENECUT_WHOLE_MOVIE)
        self.ctl.videoChosen(self.options.source)
        self._apply("split_video", True)
        self._apply("split_by_chapter", False)       # Whole Movie turned it on: one flat folder instead
        src = P.wanted_dirs(self.project)["source"]
        if _key(self.ctl._map.value("output_dir")) != _key(src):
            self._apply("output_dir", src)

    def _launch(self, todo: List[str]) -> None:
        try:
            if os.path.exists(self.record_path):
                os.remove(self.record_path)
        except OSError:
            logger.warning("Auto Convert: couldn't remove %s", self.record_path, exc_info=True)
        if self.options.trial:
            self._trial_stop.clear()
            self._trial_thread = threading.Thread(target=self._cut_trial, args=(self._auto_crop(),),
                                                  name="autoconvert-testscenes", daemon=True)
            self._trial_thread.start()
            return
        self.ctl.start()

    def _cut_trial(self, auto_crop: bool) -> None:
        """The test scenes, cut straight from the movie; the record Scene Cut's "Done!" would have written."""
        from studio.autoconvert import trialcut
        fn = self._trial_fn or trialcut.make
        start, end = self.options.time_range()
        spans = self.options.credit_spans()
        if end is None and spans:
            end = spans[0][0]                    # no test scene from credits that stay in 2D
        try:
            made = fn(self.options.source, P.wanted_dirs(self.project)["source"], self.project,
                      int(self.options.trial_scenes), self._trial_stop, auto_crop=auto_crop, start=start, end=end)
            write_json_atomic(self.record_path, {"movie": _fwd(self.options.source), "scenes": len(made),
                                                 "trial": True, "finished": time.strftime("%Y-%m-%dT%H:%M:%S")},
                              indent=1)
        except trialcut.Stopped:
            logger.info("Auto Convert: cutting the test scenes was stopped.")
        except Exception as e:
            logger.exception("Auto Convert: the test scenes couldn't be cut")
            self._problem = f"The test scenes couldn't be cut: {e}"

    def _real_busy(self) -> bool:
        if self.options.trial:
            t = self._trial_thread
            return t is not None and t.is_alive()
        return busy_of(self.ctl)

    def _on_note(self, kind: str, title: str = "", text: str = "") -> None:
        super()._on_note(kind, title, text)
        if not self._listening:
            return
        m = _DONE.search(str(text or ""))
        if m and str(kind or "").lower() == "info" and self._driving:      # our run's "Done!", no other
            try:
                write_json_atomic(self.record_path, {"movie": _fwd(self.options.source), "scenes": int(m.group(1)),
                                                     "finished": time.strftime("%Y-%m-%dT%H:%M:%S")}, indent=1)
            except OSError:
                logger.exception("Auto Convert: couldn't write %s", self.record_path)

    def stop_soft(self) -> None:
        if self.options.trial:
            self._trial_stop.set()
            return
        self.ctl.abortAfterScenes()

    def stop_now(self) -> None:
        if self.options.trial:
            self._trial_stop.set()
            return
        self.ctl.abort()

    def _record(self) -> Dict[str, Any]:
        try:
            got = read_json(self.record_path)
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    def clips(self) -> List[str]:
        """The clips Scene Cut made, in scene order -- once it finished them all (its "Done!"), and only
        when every scene 1..N is there; else [] and problem() says why."""
        rec = self._record()
        if not rec or _key(rec.get("movie")) != _key(self.options.source):
            return []
        found = P.scene_clips(self.project, self.options.source)
        if self.options.trial:
            # the test scenes that were cut (one that couldn't be is left out, not a gap to cut again)
            return [s for s, _n, _p in found]
        try:
            expected = int(rec.get("scenes") or 0)
        except (TypeError, ValueError):
            expected = 0
        gaps = P.missing_scenes([n for _s, n, _p in found], expected or None)
        if gaps or not found or (expected and len(found) != expected):
            shown = ", ".join(str(n) for n in gaps[:8]) + ("..." if len(gaps) > 8 else "")
            self._problem = (f"Scene Cut's clips for scene{'s' if len(gaps) != 1 else ''} {shown} are missing; "
                             "Resume runs Scene Cut again." if gaps else
                             "Scene Cut's clips don't match what it said it made; Resume runs Scene Cut again.")
            return []
        start, end = self.options.time_range()
        spans = self.options.credit_spans()
        if start is None and end is None and not spans:
            return [s for s, _n, _p in found]
        # a part of the movie (user, 2026-11-17): the scenes that show any of it
        rows = P.in_range(P.scene_times(self.project, self.options.source), start, end)
        if not rows:
            self._problem = "No scene falls between the start and end times; check them in Advanced settings."
        # the end credits stay in 2D (user, 2026-12-27): not this run's to convert; the join takes them as they are
        credit = credit_scenes(rows, spans)
        return [r[0] for r in rows if r[0].lower() not in credit]


# ---- DepthCrafter ------------------------------------------------------------------------------------------

#: DepthCrafter's prompts (studio/stages/depthcrafter/runner.py) and the answer an unattended run gives:
#: 1 Yes, 0 No, -1 Cancel (the controller's answerPrompt). Resume wherever resuming is offered -- that is
#: what makes a pause cheap; the rest so the clip is made rather than skipped (a skipped clip's source would
#: stay behind while its neighbours moved to finished/, and Splatting would never find it).
DC_ANSWERS = {
    "Resume From Latent Checkpoint?": 1,                 # runner.py:688 Yes: resume from the latents
    "Resume or Overwrite Finalized Segments?": 1,       # runner.py:780 Yes: redo only the failed segments
    "Resume Incomplete Segments?": 1,                   # runner.py:847 Yes: only the missing segments
    "Overwrite?": 1,                                    # runner.py:466 Yes: make the map again
    "Delete the Segments?": 1,                          # runner.py:804 Yes: unreadable record, start afresh
}


class DepthCrafterAdapter(ControllerAdapter):
    stage = "depthcrafter"
    name = "DepthCrafter"

    def __init__(self, controller: Any, shell: Any, project_dir: str, options: Any, *,
                 card_fn: Optional[Callable[[], Optional[float]]] = None):
        super().__init__(controller, shell, project_dir, options)
        self._given = options                   # before Quality's sizes: a small card has its own (dc_auto)
        self._card_fn = card_fn or dc_auto.card_gb
        self.answered: List[Tuple[str, int]] = []
        sig = getattr(controller, "promptRequested", None)
        if sig is not None:
            sig.connect(self._on_prompt)

    def prepare_stage(self) -> None:
        super().prepare_stage()
        # the run's own choice either way (user, 2026-11-16), so the page's last setting can't decide it
        self._apply("process_as_segments_var", bool(self.options.dc_segments))
        # the maps as the run says: 10-bit MP4 unless 8-bit was picked (user, 2026-11-16)
        fmt = self.options.depth_format
        self._apply("merge_output_format_var", fmt if fmt in plan.DEPTH_FORMATS else plan.DEPTH_FORMATS[0])  # 10-bit

    def retarget(self, project_dir: str, options: Any) -> None:
        super().retarget(project_dir, options)
        self._given = options

    def apply_options(self) -> None:
        """Options.dc_resolution (user, 2026-11-16): the run's size for every clip, so Auto Size goes off
        (it would give a clip of another shape its own shape's pick). "" leaves the page as it is. On a card under
        16 GB, Window and Overlap from the card too (dc_auto.py; user, 2026-12-28)."""
        given = self._given if isinstance(self._given, Options) else Options.from_dict(self._given)
        card = self._card_fn()
        self.options, values, notes = dc_auto.for_run(given, card, self._values())
        for note in notes:
            logger.warning("Auto Convert: DepthCrafter: %s", note)
        if values:
            logger.info("Auto Convert: DepthCrafter on a %.0f GB card: %s, Window %s, Overlap %s.", card,
                        self.options.dc_resolution or "the page's size", values["window_size"], values["overlap"])
        for key, value in values.items():
            self._apply(key, value)
        size = parse_resolution(self.options.dc_resolution, step=64)
        if size is not None:
            self._apply("auto_resolution_var", False)
            self._apply("target_width", size[0])
            self._apply("target_height", size[1])

    def _launch(self, todo: List[str]) -> None:
        from studio.clip_queue import dc_clips
        listed = dc_clips(self._values())
        paths = self._map_clips(todo, listed, _stem, "DepthCrafter's input folder")
        if paths:
            # a movie of more than one shape: each shape's own size, for this start only (user, 2026-11-16)
            shape_sizes = self.options.shape_sizes("dc", 64)
            if shape_sizes is None:
                self.ctl.start(paths)
            else:
                self.ctl.start(paths, shape_sizes=shape_sizes)

    def _real_busy(self) -> bool:
        return bool(getattr(self.ctl, "busy", False))

    def stop_soft(self) -> None:
        self.ctl.cancelAtSafePoint()

    def stop_now(self) -> None:
        self.ctl.cancel()

    def _on_prompt(self, title: str, message: str = "", allow_cancel: bool = True) -> None:
        """A run of ours asks: answered at once, through the controller's own answer slot."""
        if not self._driving:
            return
        code = DC_ANSWERS.get(str(title))
        if code is None:
            code = -1 if allow_cancel else 0
            logger.warning("Auto Convert: DepthCrafter asked %r, which it doesn't know; answered %s.", title,
                           "Cancel (the clip is skipped)" if code < 0 else "No")
            self._warning = f"DepthCrafter asked \"{title}\", which Auto Convert can't answer; that clip was skipped."
        else:
            logger.info("Auto Convert: DepthCrafter asked %r; answered %s.", title, {1: "Yes", 0: "No"}.get(code, code))
        self.answered.append((str(title), code))
        self.ctl.answerPrompt(code)

    def _result(self, clip: str) -> Optional[Result]:
        out = self._outputs(clip)
        if P.is_complete(out["depth"]):
            if self._left_unfinished(out["source"]):
                return None
            return "done", ""
        if out["source_failed"]:
            why = "DepthCrafter couldn't make its depth map"
            return "failed", why + (f" ({self._error})" if self._error else ".")
        return None


    def _left_unfinished(self, source: str) -> bool:
        """The map is written but the clip is still in the input folder, where DepthCrafter moves each
        source to finished/ as it ends. Seen on the GPU (2026-11-16): a Stop Now landing between the map
        being saved and the clip being finished ("Skipping finalization ... due to user cancellation")
        left it so, and Splatting -- which reads <source>/finished -- then couldn't find the clip. Such a
        clip isn't done: DepthCrafter takes it again (its "Overwrite?" is answered Yes) and finishes it."""
        if not source or not bool(self._values().get("move_to_finished", True)):
            return False
        index = self._index or P.ClipIndex(self.project)
        return os.path.normcase(os.path.normpath(os.path.dirname(source))) ==             os.path.normcase(os.path.normpath(index.dirs["source"]))


# ---- Prepare: each clip's 3D settings into its sidecar --------------------------------------------------------

#: Which clips Prepare has done, beside their sidecars (the project's DepthMaps folder).
PREPARED_RECORD = ".autoconvert_prepared.json"
#: How long a convergence model that failed to load keeps Prepare from starting again (the sequencer's
#: own retry comes at once; a Resume by the user, later, tries the model again).
UNAVAILABLE_S = 300.0
#: The page's sidecar keys whose setting is named otherwise (preview_engine.py:1943-1971,
#: GUI_SIDECAR_VAR_MAP, without the "_var"); every other sidecar key is the setting of its own name.
SIDECAR_SETTINGS = {
    "convergence_plane": "zero_disparity_anchor", "max_disparity": "max_disp", "gamma": "depth_gamma",
    "pop_out": "pop_amount",
}


def pick_convergence(mode: str, avg: float, peak: float, fallback: float) -> float:
    """The convergence a mode takes from the estimator's (average, peak), as the preview applies it
    (studio/stages/splatting/preview_engine.py:3328-3335; Hybrid is their mean, as
    core/splatting/convergence.py:224-236 calculate_hybrid_value)."""
    if mode == "Average":
        return float(avg)
    if mode == "Peak":
        return float(peak)
    if mode == "Hybrid":
        return (float(avg) + float(peak)) / 2.0
    return float(fallback)


def _num(value: Any, default: float) -> float:
    try:
        f = float(value)
        return f if f == f else default
    except (TypeError, ValueError):
        return default


def sidecar_data(values: Dict[str, Any], existing: Dict[str, Any], convergence: float,
                 disparity: Optional[float]) -> Dict[str, Any]:
    """A clip's sidecar as the preview's Save writes it -- every value the page holds, so the batch (which
    fills a sidecar's missing keys with the sidecar defaults, sidecar_manager.load_sidecar_data) renders
    with the page's settings -- plus this clip's convergence and, when given, its disparity. Mirrors
    preview_engine.py:5666-5746 (_save_current_sidecar_data): the mapped keys, Boost and Frame Break
    (always their amount, the rest while on), gamma to 2 places, the border width / bias as left /
    right, the auto borders; `existing` (load_sidecar_data's) keeps everything else, keyframes and
    dilate regions included."""
    from core.common.sidecar_manager import SidecarConfigManager
    mgr = SidecarConfigManager()
    data: Dict[str, Any] = {}
    for key, (kind, _default) in mgr.SIDECAR_KEY_MAP.items():
        setting = SIDECAR_SETTINGS.get(key, key)
        if setting not in values:
            continue
        v = values[setting]
        try:
            if kind is float:
                v = float(v)
            elif kind is int:
                v = int(float(v))
            elif kind is bool:
                v = v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "yes", "on")
        except (TypeError, ValueError):
            continue
        data[key] = v
    b_amt = _num(values.get("boost_amount"), 0.0)
    data["boost_amount"] = b_amt
    if b_amt > 0.0:
        data["boost_thresh"] = _num(values.get("boost_thresh"), 0.85)
        data["boost_curve"] = _num(values.get("boost_curve"), 2.0)
        data["boost_knee"] = _num(values.get("boost_knee"), 0.0)
        data["boost_prefilter_radius"] = int(_num(values.get("boost_prefilter_radius"), 0))
        data["boost_prefilter_eps"] = _num(values.get("boost_prefilter_eps"), 1e-3)
    fb = _num(values.get("frame_break_bars"), 0.0)
    data["frame_break_bars"] = fb
    if fb > 0.0:
        data["frame_break_thresh"] = _num(values.get("frame_break_thresh"), 1.0)
        data["frame_break_erode_left"] = _num(values.get("fb_erode_left"), 0.0)
        data["frame_break_erode_right"] = _num(values.get("fb_erode_right"), 0.0)
        data["frame_break_erode_global"] = _num(values.get("fb_erode_global"), 0.0)
        data["frame_break_edge_blur"] = _num(values.get("fb_edge_blur"), 0.0)
    data["gamma"] = float(f"{_num(values.get('depth_gamma'), 1.0):.2f}")
    data["depth_blur_left"] = int(round(_num(values.get("depth_blur_left"), 0.0)))
    left, right = mgr.calculate_borders_from_width_bias(_num(values.get("border_width"), 0.0),
                                                        _num(values.get("border_bias"), 0.0))
    data["left_border"], data["right_border"] = left, right
    data["auto_border_L"] = _num(values.get("auto_border_L"), 0.0)
    data["auto_border_R"] = _num(values.get("auto_border_R"), 0.0)
    data["convergence_plane"] = float(convergence)
    if disparity is not None:
        data["max_disparity"] = float(disparity)
    out = dict(existing or {})
    out.pop("stretch_corrections", None)          # Stretch Paint's, dropped from old sidecars (as the preview)
    out.update(data)
    return out


class EstimatorUnavailable(RuntimeError):
    """The convergence model couldn't be loaded."""


def real_estimator() -> Callable[..., Tuple[float, float]]:
    """The estimate callable Prepare uses by default: core.splatting.convergence's
    ConvergenceEstimatorWrapper, made (its model loaded) on the first call -- on Prepare's own thread,
    never at import -- with the arguments the preview's pre-pass gives it
    (preview_engine.py:2283-2291, _auto_converge_worker). close() drops the model."""
    holder: Dict[str, Any] = {}

    def estimate(rgb_path: str, depth_path: str, process_length: int, gamma: float, fallback: float,
                 stop_event: threading.Event) -> Tuple[float, float]:
        if "w" not in holder:
            from core.splatting.convergence import ConvergenceEstimatorWrapper
            w = ConvergenceEstimatorWrapper()
            if not w.is_model_loaded():
                raise EstimatorUnavailable("The auto convergence model couldn't be loaded (see the console); "
                                           "set convergence to Fixed, or reinstall Studio.")
            holder["w"] = w
        res = holder["w"].estimate_convergence(rgb_path=rgb_path, depth_path=depth_path,
                                               process_length=int(process_length), gamma=float(gamma),
                                               fallback_value=float(fallback), stop_event=stop_event,
                                               scan_borders=True)
        return float(res[0]), float(res[1])

    def close() -> None:
        holder.clear()
        gc.collect()
        torch = sys.modules.get("torch")
        try:
            if torch is not None and torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    estimate.close = close                       # type: ignore[attr-defined]
    return estimate


class PrepareAdapter(ControllerAdapter):
    """Each clip's 3D settings into its sidecar, before Splatting: its convergence (estimated, or the
    run's fixed value) and, with a fixed strength, its disparity -- Auto 3D's disparity is the Splatting
    batch's own. One clip at a time on its own thread; stops between clips (a stop now also cuts the
    estimate short). What is done is kept in <DepthMaps>/.autoconvert_prepared.json, so a resume
    redoes only what is left -- and a clip whose depth map has changed (its size or time) since."""

    stage = "prepare"
    name = "Prepare"
    whole = False

    def __init__(self, controller: Any, shell: Any, project_dir: str, options: Any,
                 estimate: Optional[Callable[..., Tuple[float, float]]] = None):
        """`controller`: Splatting's -- the sidecar takes the Splatting page's values. `estimate`:
        (rgb_path, depth_path, process_length, gamma, fallback, stop_event) -> (average, peak);
        default real_estimator()."""
        super().__init__(controller, shell, project_dir, options)
        self._estimate = estimate
        self._thread: Optional[threading.Thread] = None
        self._stop_soft = threading.Event()
        self._stop_now = threading.Event()
        self._lock = threading.Lock()
        self.estimated: List[str] = []           # the clips estimated (the tests read it)
        self._unavailable: Tuple[float, str] = (0.0, "")    # (when, why) the model last failed to load

    @property
    def record_path(self) -> str:
        return os.path.join(P.wanted_dirs(self.project)["depth"], PREPARED_RECORD)

    def prepare_stage(self) -> None:
        P.create(self.options.source, self.project)

    def _signature(self) -> Dict[str, Any]:
        o = self.options
        return {"convergence_mode": o.convergence_mode,
                "convergence": o.convergence if o.convergence_mode == "Fixed" else None,
                "strength_mode": o.strength_mode,
                "disparity": o.disparity if o.strength_mode == "fixed" else None,
                "smooth_cuts": bool(o.smooth_cuts) if o.convergence_mode != "Fixed" else None,
                # the run's own dilation is in every sidecar: new values prepare them again (2026-12-20)
                "dilate": [AUTO_DILATE_X, AUTO_DILATE_LEFT]}

    def _previous(self, clip: str, order: List[str]) -> Optional[float]:
        """The convergence of the nearest scene before `clip` already prepared for these options."""
        if clip not in order:
            return None
        record, sig = self._read_record(), self._signature()
        for before in reversed(order[:order.index(clip)]):
            entry = record.get(before)
            if isinstance(entry, dict) and entry.get("options") == sig and entry.get("convergence") is not None:
                return float(entry["convergence"])
        return None

    def _read_record(self) -> Dict[str, Any]:
        try:
            got = read_json(self.record_path)
        except (OSError, ValueError):
            return {}
        clips = got.get("clips") if isinstance(got, dict) else None
        return dict(clips) if isinstance(clips, dict) else {}

    def _write_entry(self, clip: str, entry: Dict[str, Any]) -> None:
        with self._lock:
            clips = self._read_record()
            clips[clip] = entry
            write_json_atomic(self.record_path, {"format": 1, "clips": clips}, indent=1)

    def _launch(self, todo: List[str]) -> None:
        o = self.options
        estimate = self._estimate
        when, why = self._unavailable
        if why and time.monotonic() - when < UNAVAILABLE_S:
            self._problem = why                   # a start now would only fail every clip
            return
        if o.convergence_mode != "Fixed" and estimate is None:
            from studio.autoconvert.preflight import CONVERGENCE_WEIGHTS
            if not os.path.isfile(str(CONVERGENCE_WEIGHTS)):
                self._problem = (f"The auto convergence model {CONVERGENCE_WEIGHTS.name} is missing from Studio's "
                                 "dependency folder; reinstall Studio, or set convergence to Fixed.")
                return
            estimate = real_estimator()
        # Claimed for this step's own thread (not Splatting's controller, which doesn't go busy for it): the
        # previews come back when the thread ends, and a stage job started by hand meanwhile is refused.
        if not self._claim_gpu("autoconvert_prepare", "Auto Convert (choosing each scene's 3D settings)"):
            return
        values = self._values()                  # the Splatting page's, read here on the UI thread
        fixed = self.options.fixed_gamma()
        if fixed is not None:
            values = dict(values, depth_gamma=f"{fixed:.2f}")   # the run's gamma into each sidecar (2026-11-19)
        values = dict(values, **auto_dilation())   # Auto Convert's own Dilate X / Left (user, 2026-12-20)
        self._stop_soft.clear()
        self._stop_now.clear()
        self._thread = threading.Thread(target=self._work, args=(list(todo), values, estimate),
                                        name="autoconvert-prepare", daemon=True)
        self._thread.start()

    def _real_busy(self) -> bool:
        t = self._thread
        return t is not None and t.is_alive()

    def stop_soft(self) -> None:
        self._stop_soft.set()

    def stop_now(self) -> None:
        self._stop_soft.set()
        self._stop_now.set()

    def _work(self, todo: List[str], values: Dict[str, Any], estimate) -> None:
        self._wait_gpu()
        try:
            # the film's scene order, for continuity across cuts (the scene before each one)
            order = [s for s, _n, _p in P.scene_clips(self.project, self.options.source)]
            for clip in todo:
                if self._stop_soft.is_set():
                    break
                try:
                    self._prepare_one(clip, values, estimate, order)
                except EstimatorUnavailable as e:
                    # not the clips' fault: they are left to do (a failure would be for good), and a
                    # start in the next few minutes is refused with the reason, so the run stops for the user
                    self._unavailable = (time.monotonic(), str(e))
                    self._problem = str(e)
                    break
                except Exception as e:
                    logger.exception("Auto Convert: Prepare failed on %s", clip)
                    self._failed[clip] = f"Its 3D settings couldn't be prepared: {e}"
        finally:
            close = getattr(estimate, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    logger.debug("Auto Convert: the estimator didn't close", exc_info=True)

    def _prepare_one(self, clip: str, values: Dict[str, Any], estimate, order: Optional[List[str]] = None) -> None:
        from core.common.sidecar_manager import SidecarConfigManager
        o = self.options
        out = P.clip_outputs(self.project, clip)
        depth, source = out["depth"], out["source"]
        if not P.is_complete(depth):
            self._failed[clip] = "It has no depth map."
            return
        fallback = _num(values.get("zero_disparity_anchor"), 0.5)
        if o.convergence_mode == "Fixed":
            convergence = float(o.convergence)
        else:
            if not source:
                self._failed[clip] = "Its clip isn't in Source Clips any more."
                return
            avg, peak = estimate(source, depth, int(_num(values.get("process_length"), -1)),
                                 _num(values.get("depth_gamma"), 1.0), fallback, self._stop_now)[:2]
            if self._stop_now.is_set():
                return                                # cut short: not done, a resume does it again
            self.estimated.append(clip)
            nothing = avg == fallback and peak == fallback
            if nothing:
                logger.warning("Auto Convert: no convergence found for %s; it keeps %.2f.", clip, fallback)
            convergence = pick_convergence(o.convergence_mode, avg, peak, fallback)
            raw = convergence
            prev = self._previous(clip, order or []) if o.smooth_cuts else None
            if prev is not None:
                # depth continuity across cuts (user, 2026-11-17): the screen plane never jumps more than
                # MAX_CONVERGENCE_STEP from the scene before; one with nothing found takes the scene before's
                step = MAX_CONVERGENCE_STEP
                convergence = prev if nothing else prev + max(-step, min(step, convergence - prev))
                if abs(convergence - raw) > 1e-6:
                    logger.info("Auto Convert: %s convergence %.3f -> %.3f (the scene before: %.3f).", clip, raw,
                                convergence, prev)
        disparity = float(o.disparity) if o.strength_mode == "fixed" else None
        mgr = SidecarConfigManager()
        path = out["sidecar"]
        existing = mgr.load_sidecar_data(path) if os.path.isfile(path) else {}
        if not mgr.save_sidecar_data(path, sidecar_data(values, existing, convergence, disparity)):
            self._failed[clip] = f"Its sidecar couldn't be written ({os.path.basename(path)})."
            return
        st = os.stat(depth)
        self._write_entry(clip, {"depth_size": st.st_size, "depth_mtime": st.st_mtime, "convergence": convergence,
                                 "disparity": disparity, "options": self._signature(),
                                 "finished": time.strftime("%Y-%m-%dT%H:%M:%S")})

    def _result(self, clip: str) -> Optional[Result]:
        ix = self._index
        record = getattr(ix, "prepared", None) if ix is not None else None
        if record is None:
            record = self._read_record()          # read once per lookup, not once a clip
            if ix is not None:
                ix.prepared = record
        entry = record.get(clip)
        if not isinstance(entry, dict) or entry.get("options") != self._signature():
            return None
        out = self._outputs(clip)
        if not out["depth"] or not os.path.isfile(out["sidecar"]):
            return None
        try:
            st = os.stat(out["depth"])
        except OSError:
            return None
        if st.st_size != entry.get("depth_size") or abs(st.st_mtime - float(entry.get("depth_mtime") or 0)) > 1e-3:
            return None                               # the map changed since: do it again
        return "done", ""


# ---- Splatting ---------------------------------------------------------------------------------------------

class SplattingAdapter(ControllerAdapter):
    """Splatting on the clips with its new startOnly: both outputs on (Inpainting reads the low-res
    splat, Merging the hi-res one), the depth folder plain (no Multi-Map: the sidecars Prepare wrote sit
    beside the maps), Auto 3D with the run's Min / Mid / Max or the run's fixed disparity."""

    stage = "splatting"
    name = "Splatting"

    def apply_options(self) -> None:
        o = self.options
        self._apply("enable_full_res", True)
        self._apply("enable_low_res", True)
        self._apply("multi_map", False)
        self._apply("dnxhr_fullres_split", bool(o.dnxhr))     # the run's DNxHR switch, either way
        tags = run_tags(o)
        if tags:
            self._apply("color_tags_mode", tags)               # an HDR-tagged movie as Rec.709 (2026-11-17)
        auto = o.strength_mode == "auto"
        self._apply("auto_strength", auto)
        if auto:
            self._apply("auto_strength_min", str(float(o.auto_min)))
            self._apply("auto_strength_mid", str(float(o.auto_mid)))
            self._apply("auto_strength_max", str(float(o.auto_max)))
        else:
            self._apply("max_disp", str(float(o.disparity)))
        if o.convergence_mode == "Fixed":
            self._apply("zero_disparity_anchor", str(float(o.convergence)))
        fixed = o.fixed_gamma()
        if fixed is not None:
            self._apply("depth_gamma", f"{fixed:.2f}")   # the run's gamma, Auto gamma not on (2026-11-19)
        for key, value in auto_dilation().items():   # its own Dilate X / Left, for clips without a sidecar too
            self._apply(key, value)
        size = parse_resolution(o.inpaint_resolution)
        if size is not None:
            self._apply("low_res_auto_size", False)    # the run's size for every clip, whatever its shape
            self._apply("pre_res_width", str(size[0]))
            self._apply("pre_res_height", str(size[1]))

    def _launch(self, todo: List[str]) -> None:
        from studio.clip_queue import splat_pairs
        start_only = getattr(self.ctl, "startOnly", None)
        if not callable(start_only):
            self._problem = "This Splatting can't run on chosen clips (it has no startOnly)."
            return
        listed = [v for v, _d in splat_pairs(self._values())]
        paths = self._map_clips(todo, listed, _stem, "Splatting's source clips (with a depth map)")
        if paths:
            # the low-res splat is what Inpainting works on: each shape's own size (user, 2026-11-16); Auto 3D's
            # gamma curve, for this start only
            extra = {}
            shape_sizes = self.options.shape_sizes("inpaint", 16)
            if shape_sizes is not None:
                extra["shape_sizes"] = shape_sizes
            gamma = self.options.gamma_curve()
            if gamma is not None:
                extra["auto_gamma"] = gamma
            start_only(paths, **extra)

    def _real_busy(self) -> bool:
        return bool(getattr(self.ctl, "busy", False))

    def stop_soft(self) -> None:
        """Stop After Clip (the clip rendering finishes); before the batch is running, Stop."""
        if not getattr(self.ctl, "stopAfterClip", False):
            self.ctl.toggleStopAfterClip()
        if not getattr(self.ctl, "stopAfterClip", False):
            self.ctl.stop()

    def stop_now(self) -> None:
        self.ctl.stop()

    def _result(self, clip: str) -> Optional[Result]:
        out = self._outputs(clip)
        if P.is_complete(out["hires"]) and P.is_complete(out["lowres"]):
            return "done", ""
        return None


# ---- Inpainting V1 -----------------------------------------------------------------------------------------

class InpaintingAdapter(ControllerAdapter):
    """Inpainting V1 on the clips' low-res splats, the hi-res ones blended in. Options.inpaint_resolution
    is the size of the low-res splat it inpaints -- Splatting's Low Res Width / Height, so the
    SplattingAdapter sets it (V1 has no size of its own: it works at its input's)."""

    stage = "inpainting"
    name = "Inpainting"

    def apply_options(self) -> None:
        self._apply("dnxhr_fullres_split", bool(self.options.dnxhr))   # the run's DNxHR switch, either way
        tags = run_tags(self.options)
        if tags:
            self._apply("color_tags", tags)                    # an HDR-tagged movie as Rec.709 (2026-11-17)
        # the hi-res blend by Inpaint Quality (user, 2026-11-19): on for Balanced and Best, off for Quick (the
        # low-res inpaint is the output, Merging still lays it in at full size); Quality "" leaves the page's
        if self.options.quality in ("quick", "balanced", "best"):
            self._apply("skip_hires_blend", self.options.quality == "quick")

    def _launch(self, todo: List[str]) -> None:
        from studio.clip_queue import inpaint_clips
        from studio.send_on import splat_base
        listed = inpaint_clips(self._values())
        paths = self._map_clips(todo, listed, splat_base, "Inpainting's input folder (the low-res splats)")
        if paths:
            self.ctl._start(paths)

    def _real_busy(self) -> bool:
        return bool(getattr(self.ctl, "busy", False))

    def stop_soft(self) -> None:
        self.ctl.stopAtChunk()

    def stop_now(self) -> None:
        self.ctl.stop()

    def _result(self, clip: str) -> Optional[Result]:
        out = self._outputs(clip)
        return ("done", "") if P.is_complete(out["inpainted"]) else None


# ---- Inpainting V2 -----------------------------------------------------------------------------------------

def auto_dilation() -> Dict[str, str]:
    """Auto Convert's Dilate X and Dilate Left, V1 and V2 alike (user, 2026-12-20), as the page holds them."""
    return {"depth_dilate_size_x": str(AUTO_DILATE_X), "depth_dilate_left": str(AUTO_DILATE_LEFT)}


def v2_dilate_x(value: Any) -> float:
    """Splatting's Dilate X for a V2 run: the page's, at least V2_MIN_DILATE_X (user, 2026-12-14)."""
    return max(V2_MIN_DILATE_X, _num(value, 0.0))


class InpaintingV2Adapter(ControllerAdapter):
    """Inpainting V2 (Wan VACE) on the clips' low-res splats: the higher-quality Inpaint engine (user, 2026-12-14).
    Its settings come from the card (v2_auto.py: MMGP streaming unless a bigger card's mode was picked, Tiles by
    the card's memory) and the run's steps (4, or 6). V2's encoding is Inpainting V1's (its Encoding Options), so
    the run's DNxHR switch and colour tags go onto V1's page, as InpaintingAdapter puts them."""

    stage = "inpainting"
    name = "Inpainting V2"

    def __init__(self, controller: Any, shell: Any, project_dir: str, options: Any, *,
                 card_fn: Optional[Callable[[], Optional[float]]] = None,
                 fp8_fn: Optional[Callable[[], bool]] = None):
        super().__init__(controller, shell, project_dir, options)
        from studio.autoconvert import v2_auto
        self._card_fn = card_fn or v2_auto.card_gb
        self._fp8_fn = fp8_fn or v2_auto.fp8_installed

    def apply_options(self) -> None:
        from studio.autoconvert import v2_auto
        card = self._card_fn()
        values, notes = v2_auto.settings_for(self.options, card, self._fp8_fn())
        for note in notes:
            logger.info("Auto Convert: Inpainting V2: %s", note)
        logger.info("Auto Convert: Inpainting V2 on a %s card: %s, %s steps, Tiles %s.",
                    f"{card:.0f} GB" if card else "unknown", values["offload_mode"], values["inference_steps"],
                    values["tile_num"])
        for key, value in values.items():
            self._apply(key, value)
        sib = getattr(self.ctl, "_sibling", None)       # Inpainting V1: V2 encodes with its Encoding Options
        if sib is not None and hasattr(sib, "_map"):
            apply_setting(sib, "dnxhr_fullres_split", bool(self.options.dnxhr), "Inpainting")
            tags = run_tags(self.options)
            if tags:
                apply_setting(sib, "color_tags", tags, "Inpainting")

    def _launch(self, todo: List[str]) -> None:
        from studio.clip_queue import inpaint_v2_clips
        from studio.send_on import splat_base
        listed = inpaint_v2_clips(self._values())
        paths = self._map_clips(todo, listed, splat_base, "Inpainting V2's input folder (the low-res splats)")
        if paths:
            # as Process Selected: only these clips, then the page's own Start (it loads the engine first)
            self.ctl._only = {os.path.normcase(os.path.abspath(p)) for p in paths}
            self.ctl._test = False
            self.ctl._begin()

    def _real_busy(self) -> bool:
        return bool(getattr(self.ctl, "busy", False))

    def stop_soft(self) -> None:
        """Stop After Clip; before the batch is running (the engine loading), Stop."""
        if not getattr(self.ctl, "stopAfterClip", False):
            self.ctl.toggleStopAfterClip()
        if not getattr(self.ctl, "stopAfterClip", False):
            self.ctl.stop()

    def stop_now(self) -> None:
        self.ctl.stop()

    def _result(self, clip: str) -> Optional[Result]:
        out = self._outputs(clip)
        return ("done", "") if P.is_complete(out["inpainted"]) else None


class InpaintingChoice(StageAdapter):
    """The run's Inpaint engine as one stage: V1 or V2 by Options.inpaint_engine, picked again at each retarget."""

    stage = "inpainting"

    def __init__(self, v1: InpaintingAdapter, v2: Optional[InpaintingV2Adapter], options: Any):
        self.v1, self.v2 = v1, v2
        self._pick(options)

    def _pick(self, options: Any) -> None:
        o = options if isinstance(options, Options) else Options.from_dict(options)
        self.current = self.v2 if (o.v2 and self.v2 is not None) else self.v1

    @property
    def name(self) -> str:                      # type: ignore[override]
        return self.current.name

    @property
    def ctl(self) -> Any:
        return self.current.ctl

    def __getattr__(self, attr: str) -> Any:
        # anything else (project, options, ...) is the engine in use's
        if attr in ("v1", "v2", "current"):
            raise AttributeError(attr)
        return getattr(self.current, attr)

    def retarget(self, project_dir: str, options: Any) -> None:
        for a in (self.v1, self.v2):
            if a is not None:
                a.retarget(project_dir, options)
        self._pick(options)

    def start(self, clips: List[str]) -> None:
        self.current.start(clips)

    def is_busy(self) -> bool:
        return self.current.is_busy()

    def stop_soft(self) -> None:
        self.current.stop_soft()

    def stop_now(self) -> None:
        self.current.stop_now()

    def results(self, clips: List[str]) -> Dict[str, Result]:
        return self.current.results(clips)

    def problem(self) -> str:
        return self.current.problem()


# ---- Merging -----------------------------------------------------------------------------------------------

#: Merging's Output Formats Merge All can join (its MERGED_RE: full_sbs, full_sbsx, half_sbs and the
#: Split L/R pair; studio/stages/merging/engine.py:2155-2179 names them). Anaglyph and Right-Eye Only
#: write names Merge All doesn't take.
JOINABLE_FORMATS = ("Full SBS (Left-Right)", "Split L/R Output", "Double SBS", "Half SBS (Left-Right)",
                    "Full SBS Cross-eye (Right-Left)")


class MergingAdapter(ControllerAdapter):
    stage = "merging"
    name = "Merging"

    def __init__(self, controller: Any, shell: Any, project_dir: str, options: Any):
        super().__init__(controller, shell, project_dir, options)
        self._todo: List[str] = []
        sig = getattr(controller, "missingOriginals", None)
        if sig is not None:
            sig.connect(self._on_missing)

    #: Merging makes every clip Full SBS; the final join makes the run's 3D format from them (user,
    #: 2026-11-16: anaglyphs and top-bottom, which Merging can't write or Merge All can't join)
    CLIP_FORMAT = "Full SBS (Left-Right)"

    def apply_options(self) -> None:
        self._apply("dnxhr_fullres_split", bool(self.options.dnxhr))   # the run's DNxHR switch, either way
        self._apply("output_format", self.CLIP_FORMAT)
        self._apply("pad_to_16_9", bool(self.options.pad_16_9))     # the run's bars, whatever the page has
        tags = run_tags(self.options)
        if tags:
            self._apply("color_tags", tags)                    # an HDR-tagged movie as Rec.709 (2026-11-17)

    def _launch(self, todo: List[str]) -> None:
        from studio.clip_queue import merge_clips, merge_core_name
        self._todo = list(todo)
        listed = merge_clips(self._values())
        paths = self._map_clips(todo, listed, merge_core_name, "Merging's inpainted folder (with their splats)")
        if paths:
            self.ctl.start(paths)

    def _on_missing(self, title: str = "", message: str = "") -> None:
        """Clips with no original: Merging asks (its page's dialog) and runs nothing. An unattended run
        never waits on it: those clips fail with the reason, the ask is cancelled, and the others are
        started again by the sequencer's retry."""
        if not self._listening:
            return
        missing = [str(m) for m in (getattr(self.ctl, "_asked_missing", None) or [])]
        by_lower = {c.lower(): c for c in self._todo}
        why = "There is no original clip for its left eye in Merging's Original folder."
        for core in missing:
            clip = by_lower.get(core.lower(), core)
            self._failed[clip] = why
        self._warning = " ".join(f"{title}: {message}".split()) if (title or message) else why
        logger.warning("Auto Convert: Merging found no original for %s; those fail, the rest go on.",
                       ", ".join(missing) or "some clips")
        self.ctl.cancelWithoutOriginals()

    def stop_soft(self) -> None:
        """Stop After Clip (the clip being merged finishes); before the batch is running, Stop."""
        if not getattr(self.ctl, "stopAfterClip", False):
            self.ctl.toggleStopAfterClip()
        if not getattr(self.ctl, "stopAfterClip", False):
            self.ctl.stop()

    def stop_now(self) -> None:
        self.ctl.stop()

    def _result(self, clip: str) -> Optional[Result]:
        out = self._outputs(clip)
        if not P.is_complete(out["merged"]):
            return None
        if self.options.check_scenes:
            ix = self._index
            checks = getattr(ix, "checks", None) if ix is not None else None
            if checks is None:
                checks = SceneChecks(self.project)
                if ix is not None:
                    ix.checks = checks
            why = checks.verdict(clip, out["merged"], out.get("source", ""), out.get("depth", ""))
            if why:
                return "failed", why                    # kept in 2D in the movie
        return "done", ""


# ---- the final join ----------------------------------------------------------------------------------------

def real_build(info: Dict[str, Any], opts: Dict[str, Any], override: bool, stop: threading.Event,
               on_build: Callable[[Any], None]) -> Dict[str, Any]:
    """Merge All to One Video's own steps, as Merging's mergeAllStart runs them on its thread
    (studio/stages/merging/controller.py:965-993): probe the pieces, plan, Build.run(). The result is
    Build.run's ({"outputs"} / {"error"} / {"stopped"})."""
    from studio import merge_all
    paths = [f for sc in info["scenes"] for f in sc["files"]]
    if override:
        paths += [sc["source"] for sc in info["scenes"] if not sc["kind"]]
    probes = merge_all.probe_all(paths, stop=stop)
    if stop.is_set():
        return {"stopped": True}
    plan = merge_all.plan_build(info, probes, override, pad_16_9=bool(opts.get("pad_16_9")))
    if "error" in plan:
        return plan
    build = merge_all.Build(info, plan, opts)
    on_build(build)
    if stop.is_set():
        build.stop()
    logger.info("Auto Convert: Merge All, %d scenes, %d frames, %d black, the %s way, into %s",
                len(plan["pieces"]), plan["frames"], plan["black"], plan["way"],
                ", ".join(merge_all.output_paths(info, opts)))
    return build.run()


class FinalAdapter(ControllerAdapter):
    """Merge All to One Video over the project's merged clips, in scene order, with the movie's own
    soundtrack, subtitles, chapter marks and tags. A clip with no merged video: with "skip" (a failed clip
    is skipped downstream) its own 2D picture, the same in both eyes, takes its place at its own length
    (black only if that clip can't be read), so the sound stays in step and the page's "kept in 2D" is
    true; with "stop" nothing is joined and problem() says which. Done once the movie file is there."""

    stage = "final"
    name = "Final Join"
    whole = False

    def __init__(self, controller: Any, shell: Any, project_dir: str, options: Any,
                 build_fn: Optional[Callable[..., Dict[str, Any]]] = None):
        """`controller`: Merging's (Merge All's settings, its GPU claim). `build_fn`: (info, opts,
        override, stop_event, on_build) -> Build.run's result; default real_build."""
        super().__init__(controller, shell, project_dir, options)
        self._build_fn = build_fn or real_build
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._build: Any = None
        self.result: Dict[str, Any] = {}
        self._accepted: set = set()
        self._credits: set = set()               # the end credits' clips: in 2D because the run says so

    def accept_2d(self, clips: List[str]) -> None:
        """The failed clips the user said go in in 2D, whatever "If a scene fails" is (2026-12-27)."""
        self._accepted = {str(c).lower() for c in clips}

    def prepare_stage(self) -> None:
        P.create(self.options.source, self.project)

    def scan(self) -> Dict[str, Any]:
        """The join's scene list in merge_all.scan's own form: every clip Scene Cut made, in scene order,
        each with its merged output (merge_all.scan_folder on the Merged folder) or missing."""
        from studio import merge_all
        merged = P.wanted_dirs(self.project)["merged"]
        scanned = merge_all.scan_folder(merged) if os.path.isdir(merged) else {"scenes": []}
        by_stem = {str(s["stem"]).lower(): s for s in scanned.get("scenes") or []}
        if self.options.check_scenes:
            # a merged scene its check turned down stays in 2D (user, 2026-11-17)
            checks = SceneChecks(self.project)
            for stem, row in list(by_stem.items()):
                clip = next((c for c in checks.rows if c.lower() == stem), "")
                if clip and (row.get("files") or []) and checks.known(clip, row["files"][0]):
                    del by_stem[stem]
        start, end = self.options.time_range()
        span = None
        self._credits = set()
        spans = self.options.credit_spans()
        if spans:
            whole = P.in_range(P.scene_times(self.project, self.options.source), start, end)
            self._credits = credit_scenes(whole, spans)
        if start is None and end is None:
            listed = P.scene_clips(self.project, self.options.source)
        else:
            rows = P.in_range(P.scene_times(self.project, self.options.source), start, end)
            listed = [(r[0], r[1], r[2]) for r in rows]
            if rows:
                span = (rows[0][3], sum(r[4] for r in rows))     # the sound: from the first scene, as long
        scenes = []
        for stem, _n, path in listed:
            row = by_stem.get(stem.lower())
            if row:
                scenes.append(dict(row, stem=stem, source=path, chapter=1, chapterName=""))
            else:
                scenes.append({"chapter": 1, "chapterName": "", "stem": stem, "source": path, "kind": "",
                               "files": []})
        missing = [s for s in scenes if not s["kind"]]
        name = os.path.splitext(os.path.basename(self.options.source))[0] or os.path.basename(self.project)
        return {"base": self.project, "name": name, "mergedRoot": _fwd(merged),
                "chapters": [{"num": 1, "name": "", "scenes": len(scenes), "missing": len(missing)}],
                "scenes": scenes, "missing": missing, "total": len(scenes), "span": span}

    def _launch(self, todo: List[str]) -> None:
        from studio import merge_all
        opts = merge_all.options_from(self._values())
        if os.path.isfile(self.options.source):
            opts["audio_file"] = self.options.source  # the movie's own soundtrack, whatever Merge All's was
        opts["output_folder"] = self.project          # the movie in the project folder, whatever Merge All's is
        opts.update(self.options.final_encoding())     # the run's encoding (Merge All's own settings untouched)
        opts["layout"] = self.options.final_layout     # the run's 3D format, from the clips' Full SBS
        opts["missing"] = "2d"                         # a scene that failed keeps its 2D picture, not black
        opts["carry"] = True                           # the movie's subtitles, chapter marks and tags too
        # Rec.709 tags on the finished video (an HDR movie keeps none only when its retag is off), and the
        # 3D layout in an MKV (user, 2026-11-17)
        hdr = source_is_hdr(self.options.source) if os.path.isfile(self.options.source) else False
        if not hdr or self.options.hdr_retag:
            opts["color_tags"] = "bt709"
        opts["stereo_tag"] = bool(self.options.stereo_tags)
        opts["pad_16_9"] = bool(self.options.pad_16_9)            # the scenes at their own size, 16:9 around
        # Claimed for this step's own thread (as mergeAllStart claims for Merge All): see PrepareAdapter
        if not self._claim_gpu("autoconvert_final", "Auto Convert (joining the finished movie)"):
            return
        self._stop.clear()
        self._build = None
        self.result = {}
        self._thread = threading.Thread(target=self._work, args=(opts,), name="autoconvert-final", daemon=True)
        self._thread.start()

    def _work(self, opts: Dict[str, Any]) -> None:
        self._wait_gpu()
        try:
            info = self.scan()
            if not info["scenes"]:
                self._problem = "No clips from Scene Cut were found in Source Clips."
                return
            plain = [s["stem"] for s in info["missing"]]
            missing = [m for m in plain if m.lower() not in self._credits]
            if len(plain) == len(info["scenes"]):
                self._problem = "No clip has a merged video yet."
                return
            refused = [m for m in missing if m.lower() not in self._accepted]
            if refused and self.options.on_fail != "skip":
                shown = ", ".join(refused[:5]) + ("..." if len(refused) > 5 else "")
                self._problem = f"{len(refused)} clip(s) have no merged video: {shown}."
                return
            if missing:
                logger.warning("Auto Convert: %d clip(s) have no merged video and stay in 2D in the movie: %s",
                               len(missing), ", ".join(missing))
            if info.get("span"):
                opts["audio_start"], opts["audio_duration"] = info["span"]     # a part of the movie
            result = self._build_fn(info, opts, bool(plain), self._stop, self._on_build) or {}
            self.result = dict(result, black=len(missing), missing=missing)
            if result.get("stopped"):
                self._problem = "The final join was stopped; nothing was written."
            elif result.get("error"):
                self._problem = f"Merge All couldn't join the clips: {result['error']}"
            else:
                outs = [o for o in result.get("outputs") or [] if P.is_complete(o)]
                if not outs or len(outs) != len(result.get("outputs") or []):
                    self._problem = "Merge All finished but the movie file isn't there."
        except Exception as e:
            logger.exception("Auto Convert: the final join failed")
            self._problem = f"The final join failed: {e}"
        finally:
            self._build = None

    def _on_build(self, build: Any) -> None:
        self._build = build

    def _real_busy(self) -> bool:
        t = self._thread
        return t is not None and t.is_alive()

    def stop_soft(self) -> None:
        """The movie being written is the one thing in hand: it finishes."""

    def stop_now(self) -> None:
        self._stop.set()
        build = self._build
        if build is not None:
            build.stop()

    def problem(self) -> str:
        return self._problem or self._refusal


# ---- all seven, and their start-time checks -----------------------------------------------------------------

def build(controllers: Dict[str, Any], shell: Any, project_dir: str, options: Any, *,
          estimate: Optional[Callable[..., Tuple[float, float]]] = None,
          build_fn: Optional[Callable[..., Dict[str, Any]]] = None) -> Dict[str, StageAdapter]:
    """{stage: its adapter} for plan.STAGES. `controllers`: {"scenecut", "depthcrafter", "splatting",
    "inpainting", "merging": the app's stage controllers}; Prepare works for Splatting (its page's
    values), the final join for Merging (Merge All's settings)."""
    c = controllers
    borrowed.stages(c)
    out: Dict[str, StageAdapter] = {
        "scenecut": SceneCutAdapter(c["scenecut"], shell, project_dir, options),
        "depthcrafter": DepthCrafterAdapter(c["depthcrafter"], shell, project_dir, options),
        "prepare": PrepareAdapter(c["splatting"], shell, project_dir, options, estimate=estimate),
        "splatting": SplattingAdapter(c["splatting"], shell, project_dir, options),
        "inpainting": InpaintingChoice(
            InpaintingAdapter(c["inpainting"], shell, project_dir, options),
            InpaintingV2Adapter(c["inpainting_v2"], shell, project_dir, options) if c.get("inpainting_v2") else None,
            options),
        "merging": MergingAdapter(c["merging"], shell, project_dir, options),
        "final": FinalAdapter(c["merging"], shell, project_dir, options, build_fn=build_fn),
    }
    assert tuple(out) == STAGES
    return out


def retarget(adapters: Dict[str, Any], project_dir: str, options: Any) -> None:
    """Every adapter build() made onto another run (see ControllerAdapter.retarget)."""
    for adapter in adapters.values():
        fn = getattr(adapter, "retarget", None)
        if callable(fn):
            fn(project_dir, options)


def _moving(queue: Any) -> bool:
    return bool(getattr(queue, "_moving", False))


def _queue_of(ctl: Any) -> Any:
    q = getattr(ctl, "queue", None)
    if q is None:
        q = getattr(getattr(ctl, "preview", None), "queue", None)
    return q


def _dc_check(ctl: Any, options: Optional[Options] = None) -> str:
    from studio.stages.depthcrafter import settings as S
    values = S.normalise(ctl._values())
    if options is not None:
        # as the run will have it: with segments, Overlap may be no more than half the Window
        values = dict(values, process_as_segments_var=bool(options.dc_segments))
        values.update(dc_auto.for_run(options, dc_auto.card_gb(), values)[1])      # and Window / Overlap by the card
    problem = S.window_overlap_problem(values)
    if problem:
        if options is not None and options.dc_segments:
            problem += (" Change DepthCrafter's Overlap, or untick Process as Segments in Auto Convert.")
        return problem
    if options is not None:
        problem = _sizes_problem(options.dc_resolution, options.dc_shape_sizes, options, 64)
        if problem:
            return "DepthCrafter resolution: " + problem
    fmt = str(options.depth_format if options is not None else values.get("merge_output_format_var") or "")
    if fmt not in ("main10_mp4", "main10_lossless_mp4"):
        return (f"DepthCrafter writes its depth maps as {fmt}; Auto Convert needs them as 10-bit video. Set "
                "DepthCrafter's output format to 10-bit MP4.")
    return ""


def _splat_check(ctl: Any, options: Options) -> str:
    values = ctl._values()
    backend = str(values.get("splat_backend") or "SC")
    if backend.upper().startswith("M2S"):
        return ("Splatting is set to the M2S warp, whose splats go in a folder of their own that Inpainting "
                "doesn't read. Set Splatting's warp back to SC for Auto Convert.")
    return _sizes_problem(options.inpaint_resolution, options.inpaint_shape_sizes, options, 16)


def _sizes_problem(main: str, others: Dict[str, str], options: Options, step: int) -> str:
    """The run's size for the main shape and each other shape the movie has: "" when they all parse."""
    for shape, text in [("", main)] + [(s, others.get(s, "")) for s in options.movie_shapes[1:]]:
        try:
            parse_resolution(text, step=step)
        except ValueError as e:
            return (f"{shape}: " if shape else "") + str(e)
    return ""


def _inpaint_v2_check(ctl: Any) -> str:
    from studio.stages.inpainting_v2.controller import weights_installed
    if not weights_installed():
        return "Inpainting V2's weights aren't all on this PC yet: Download V2 Weights on its page first."
    sib = getattr(ctl, "_sibling", None)
    if sib is not None and busy_of(sib):
        return "Inpainting V1 is running; wait for it to finish or stop it."
    if busy_of(ctl):
        return "Inpainting V2 is running; wait for it to finish or stop it."
    return ""


def _inpaint_check(ctl: Any) -> str:
    from studio.stages.inpainting import settings as S
    _kwargs, error = S.validate(S.normalise(ctl._values()))
    if error:
        return error
    sib = getattr(ctl, "sibling", None)
    if sib is not None and busy_of(sib):
        return "Inpainting V2 is running; wait for it to finish or stop it."
    return ""


def _merge_check(ctl: Any, options: Options) -> str:
    """Merging makes Full SBS clips for every run (MergingAdapter.CLIP_FORMAT); what's judged is the run's own
    3D output, which the final join makes from them."""
    from studio import merge_all
    if options.final_layout not in merge_all.LAYOUTS:
        return f"\"{options.final_layout}\" isn't a 3D output Studio can make."
    return ""


def _project_check(shell: Any, options: Options) -> str:
    from core.ui import chapters
    if shell is not None and not hasattr(shell, "projectFolder"):
        return "Studio's project list isn't available."
    folder = str(options.project_dir or "").strip()
    if folder and os.path.isdir(folder):
        if chapters.find_units(folder) not in ([""], []):
            return "This folder holds other projects or episodes; choose an empty folder for the conversion."
        if not chapters.is_flat(folder):
            return ("This folder's stage folders hold chapter folders; Auto Convert works in one flat project "
                    "folder. Choose an empty folder.")
    return ""


def _moving_check(controllers: Dict[str, Any]) -> str:
    names = {"depthcrafter": "DepthCrafter", "splatting": "Splatting", "inpainting": "Inpainting",
             "merging": "Merging"}
    for stage, name in names.items():
        ctl = controllers.get(stage)
        if ctl is not None and _moving(_queue_of(ctl)):
            return f"{name} is still moving clips to finished; wait a moment, then look again."
    return ""


def _busy_check(controllers: Dict[str, Any]) -> str:
    names = {"scenecut": "Scene Cut", "depthcrafter": "DepthCrafter", "splatting": "Splatting",
             "inpainting": "Inpainting", "inpainting_v2": "Inpainting V2", "merging": "Merging"}
    for stage, name in names.items():
        ctl = controllers.get(stage)
        try:
            if ctl is not None and busy_of(ctl):
                return f"{name} is running; wait for it to finish or stop it."
        except Exception:
            continue
    return ""


def settings_checks(controllers: Dict[str, Any], options: Any, shell: Any = None) -> List[Tuple[str, Callable[[], str]]]:
    """The checklist's settings rows (preflight.run(settings_checks=...)): each stage's own validator, and
    the start-time guards that would make a start refuse with nobody there to see it. Each callable
    returns "" or one plain sentence."""
    o = options if isinstance(options, Options) else Options.from_dict(options)
    c = controllers
    rows: List[Tuple[str, Callable[[], str]]] = []
    if c.get("depthcrafter") is not None:
        rows.append(("DepthCrafter settings", lambda: _dc_check(c["depthcrafter"], o)))
    if c.get("splatting") is not None:
        rows.append(("Splatting settings", lambda: _splat_check(c["splatting"], o)))
    if o.v2 and c.get("inpainting_v2") is not None:
        rows.append(("Inpainting V2 settings", lambda: _inpaint_v2_check(c["inpainting_v2"])))
    elif c.get("inpainting") is not None:
        rows.append(("Inpainting settings", lambda: _inpaint_check(c["inpainting"])))
    if c.get("merging") is not None:
        rows.append(("Merging settings", lambda: _merge_check(c["merging"], o)))
    rows.append(("Project folder layout", lambda: _project_check(shell, o)))
    rows.append(("Clips being moved", lambda: _moving_check(c)))
    rows.append(("Stages running", lambda: _busy_check(c)))
    return rows
