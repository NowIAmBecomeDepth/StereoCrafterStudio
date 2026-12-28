"""stage_queue.py -- the next stage queued behind the one running (user, 2026-12-24: "if they inpainted, went to the
merge page and clicked the queue button, it would wait for inpaint to finish, then begin the merge stage").

While a stage runs, the Start button of the stage after it reads "Queue after <it>" (QueueStart.qml). Queued, that
stage starts by itself once the job has ended well, with its page's settings as they stand then, on the clips that job
worked on and no others (user, 2026-12-28: "take only the previous job's clips"; note_clips), in that job's chapter. A
stage can queue behind a queued one too, so a whole chain can be set up during the depth maps.

run_through() is the Depth Map pages' "Run Through to Merging": the clips listed there through every stage, only
those clips, each stage on the depth page's chapter (or, on folders picked by hand, on what the stage before made).

A job ended well when it said so (outcome.verdict) with something done, or already there, and wasn't stopped, stopped
after a clip or ended by an error. Anything else takes the queue down and says why: nothing starts on half a job. A
clip that failed doesn't stop the rest.

Everything runs on the UI thread; the timer only runs while something is queued, and only reads flags.
"""

from __future__ import annotations

import logging
import os
from collections import Counter
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

logger = logging.getLogger("studio.stage_queue")

POLL_MS = 500
#: how many looks a finished job has to say how it ended, and a start to go busy
GRACE = 6

#: the stage's place in the pipeline, by its key (its GpuJobs id; V2, which shares V1's, has its own here)
RANK = {"depthcrafter": 0, "depthcrafter_vda": 0, "depthcrafter_dvd": 0, "depthcrafter_h3": 0, "depthcrafter_blend": 0,
        "splatting": 1, "inpainting": 2, "inpainting_v2": 2, "inpainting_m2s": 2, "merging": 3}
#: shorter on a button
SHORT = {"Video Depth Anything": "VDA"}
ENGINES = ("inpainting", "inpainting_v2", "inpainting_m2s")      # InpaintingPage's tabs, in order


def _stem(path: str) -> str:
    name = os.path.basename(str(path).rstrip("/\\"))
    return name if os.path.isdir(path) else os.path.splitext(name)[0]


def waiting_clips(q) -> List[str]:
    """The clips a plain Start runs: the list's, Show Finished's rows aside."""
    return [p for p in q._paths if q._key(p) not in q._archived]


def note_clips(ctl, paths) -> None:
    """A job begins on `paths`: the stage queued behind it takes these clips. A marker colour's run is one job, its
    chapters' clips added up."""
    from studio import marker_run
    ch = marker_run._chains.get(id(ctl))
    clips = [str(p) for p in paths]
    if ch is not None:
        clips = ch.noted = getattr(ch, "noted", []) + clips
    ctl._run_clips = clips


def _busy(ctl) -> bool:
    """Running, a marker colour's pause between two chapters included."""
    from studio import marker_run
    from studio.gpu_jobs import _busy as busy
    return busy(ctl) or marker_run.running(ctl)


def _hands_on(ctl) -> bool:
    """The job running now is one the next stage can follow: not a Test Render, nor a side task."""
    if any(getattr(ctl, n, False) is True for n in ("_test_run", "_test", "_test_render")):
        return False
    return str(getattr(ctl, "_task", "") or "batch") == "batch"


def ended_well(outcome, stopped: bool) -> bool:
    return not (stopped or outcome.halted or outcome.error) and (outcome.done > 0 or outcome.skipped > 0)


class Step:
    def __init__(self, key: str, name: str, ctl, through: bool = False):
        self.key, self.name, self.ctl, self.through = key, name, ctl, through


class StageQueue(QObject):
    changed = Signal()
    toast = Signal(str, str, str)

    def __init__(self, shell, jobs, parent=None):
        super().__init__(parent)
        self._shell = shell
        self._jobs = jobs
        self.autoconvert = None                 # app.py: its own runs offer no queue
        self._stages: Dict[str, tuple] = {}     # key -> (display name, controller)
        self._steps: List[Step] = []            # still to start, in the pipeline's order
        self._watch: Optional[Step] = None      # the job they wait for
        self._ran = False                       # ...seen running
        self._idle = 0                          # looks since it wasn't (or hasn't been yet)
        self._started: Optional[Step] = None    # the step this queue started last (Merging's question is ours then)
        self._pending: Optional[Step] = None    # being put on its folders, about to start
        self._results: list = []                # (stage name, ended well) since the watch began
        self._through: Optional[dict] = None    # run_through's {"key", "ctl", "clips", "num"}
        self._carry: Optional[dict] = None      # the clips the next stage takes: the same, from the job before it
        self._engine = 0
        self._offers: Dict[str, str] = {}
        self._waiting: Dict[str, str] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)
        from studio import outcome
        outcome.RESULT_LISTENERS.append(self._on_result)

    def register(self, key: str, name: str, ctl) -> None:
        self._stages[key] = (SHORT.get(name, name), ctl)
        ctl.stateChanged.connect(self.refresh)
        if key == "inpainting_m2s":             # it has no verdict(): its own word for a run that went well
            ctl.toast.connect(lambda kind, *_a, n=self._stages[key][0]: self._results.append((n, kind == "success"))
                              if _a and str(_a[0]).startswith("M2S ") and "folders" not in str(_a[0]) else None)
        if key == "merging":
            ctl.missingOriginals.connect(self._on_missing)

    # ---- what the pages show -----------------------------------------------------------

    #: {stage key: the name its button can queue after}; {stage key: the name it is queued after}
    offers = Property("QVariantMap", lambda self: self._offers, notify=changed)
    waiting = Property("QVariantMap", lambda self: self._waiting, notify=changed)
    #: a Run Through to Merging with stages still to come
    through = Property(bool, lambda self: self._through is not None, notify=changed)
    #: Merging's question about missing originals is answered here: nobody may be there to
    answering = Property(bool, lambda self: self._started is not None and self._started.key == "merging", notify=changed)

    def _get_engine(self) -> int:
        return self._engine

    def _set_engine(self, v: int) -> None:
        if v != self._engine:
            self._engine = int(v)
            self.changed.emit()

    #: the Inpainting page's tab (V1, V2, M2S): the one Run Through uses
    inpaintEngine = Property(int, _get_engine, _set_engine, notify=changed)
    inpaintName = Property(str, lambda self: self._stages.get(self._engine_key(), ("Inpainting",))[0], notify=changed)

    def _engine_key(self) -> str:
        key = ENGINES[self._engine] if 0 <= self._engine < len(ENGINES) else ENGINES[0]
        return key if key in self._stages else ENGINES[0]

    def holds(self, ctl) -> bool:
        """`ctl` is at work or about to be, so its folders must stay as they are: running, queued (a step reads its
        chapter as it starts), the job a queue waits for, or lent to Auto Convert."""
        return (_busy(ctl) or bool(getattr(self.autoconvert, "driving", False))
                or any(s is not None and s.ctl is ctl for s in (*self._steps, self._watch, self._pending)))

    def _running(self) -> Optional[str]:
        return next((k for k, (_n, c) in self._stages.items() if _busy(c)), None)

    @Slot()
    def refresh(self) -> None:
        offers: Dict[str, str] = {}
        run = self._running()
        if run is not None and not getattr(self.autoconvert, "driving", False):
            # behind the stage running, or the last one queued behind it
            last, name = RANK[run], self._stages[run][0]
            if self._steps:
                last, name = RANK[self._steps[-1].key], self._steps[-1].name
            if _hands_on(self._stages[run][1]):
                offers = {k: name for k, r in RANK.items() if r == last + 1 and k in self._stages}
        waiting, before = {}, self._watch.name if self._watch else ""
        for s in self._steps:
            waiting[s.key], before = before, s.name
        if offers != self._offers or waiting != self._waiting:
            self._offers, self._waiting = offers, waiting
            self.changed.emit()

    # ---- queue / take out ----------------------------------------------------------------

    @Slot(str)
    def queue(self, key: str) -> None:
        self.refresh()
        after = self._offers.get(key)
        if not after:
            return
        name, ctl = self._stages[key]
        step = Step(key, name, ctl)

        def add():
            self.refresh()
            if self._offers.get(key) is None:       # asked, and the job ended meanwhile
                self.toast.emit("info", f"{name} not queued", f"{after} has ended: press Start instead.")
                return
            if self._watch is None:
                run = self._running()
                self._begin_watch(Step(run, *self._stages[run]), ran=True)
            self._steps.append(step)
            logger.info("%s queued: it starts when %s has finished.", name, after)
            self._timer.start()
            self.refresh()
        run = self._running()
        before = self._stages[run][1] if run is not None else ctl
        self._ask_redo(before if self._follows(ctl, before) else ctl, name, add)

    @staticmethod
    def _follows(ctl, before) -> bool:
        """A queued stage goes to the chapter (or marker colour) the job before it is on; a page on folders picked
        by hand stays on them."""
        return (getattr(before, "_run_clips", None) is not None and getattr(before, "_chapter_num", -1) != -1
                and getattr(ctl, "_chapter_num", -1) != -1)

    def _ask_redo(self, ctl, what: str, go) -> None:
        """A marker colour's run replaces its older files, and its Start asks first: asked now, while someone is here."""
        from studio.marker_mode import marker_of
        markers = getattr(self._shell, "markers", None)
        num = marker_of(ctl)
        if num is None or markers is None:
            go()
            return
        from studio.marker_sets import color_of
        markers.ask_redo(f"Queue the {color_of(num) or 'marked'} clips?",
                         f"{what} will redo this colour's clips when its turn comes, each in its own chapter's folders."
                         "\n\nThe old files will be moved to the Recycle Bin.", go)

    @Slot(str)
    def unqueue(self, key: str) -> None:
        """Out of the queue, and whatever waits behind it."""
        i = next((i for i, s in enumerate(self._steps) if s.key == key), None)
        if i is None:
            return
        gone = self._steps[i:]
        self._steps = self._steps[:i]
        logger.info("Taken out of the queue: %s.", ", ".join(s.name for s in gone))
        if not self._steps:
            self._clear()
        self.refresh()

    @Slot()
    def cancelThrough(self) -> None:
        self._clear()
        logger.info("Run Through to Merging cancelled: the job running now is the last.")
        self.refresh()

    def _clear(self) -> None:
        self._timer.stop()
        self._steps = []
        self._watch = self._pending = self._through = self._carry = None
        self._results = []
        self.changed.emit()

    def _drop(self, title: str, text: str) -> None:
        logger.warning("%s: %s", title, " ".join(text.split()))
        self._clear()
        self.refresh()
        self.toast.emit("warning", title, text)

    # ---- the wait ------------------------------------------------------------------------

    def _on_result(self, stage: str, outcome, stopped: bool) -> None:
        self._results.append((SHORT.get(stage, stage), ended_well(outcome, stopped)))      # from any thread

    def _begin_watch(self, step: Step, ran: bool = False) -> None:
        self._watch, self._ran, self._idle = step, ran, 0
        self._results = []

    def _poll(self) -> None:
        if self._pending is not None:
            self._launch_when_listed()
            return
        w = self._watch
        if w is None:
            self._timer.stop()
            return
        if _busy(w.ctl):
            self._ran, self._idle = True, 0
            return
        said = [ok for name, ok in list(self._results) if name == w.name]
        self._idle += 1
        if not said and self._idle < GRACE:
            return
        rest = " and ".join(s.name for s in self._steps)
        if not said and not self._ran:
            self._drop(f"{w.name} didn't start", (f"{rest} won't start either." if rest else "")
                       + " Start it on its page to see why.")
            return
        if not (said and said[-1]):
            if rest:
                self._drop("Queue stopped", f"{w.name} was stopped or didn't finish, so {rest} wasn't started.")
            else:
                self._clear()
                self.refresh()
            return
        if not self._steps:                     # the last one is done
            through = self._through is not None
            self._clear()
            self.refresh()
            if through:
                self.toast.emit("success", "Run Through finished", "The clips are through every stage, Merging included.")
            return
        if self._jobs.running() is not None:    # another job got in first: after it
            return
        self._pending = self._steps.pop(0)
        self._carry = self._through or self._carry_on(w)
        self._idle = 0
        try:
            self._prepare(self._pending)
        except Exception:
            logger.exception("%s could not be put on its folders", self._pending.name)
        self.refresh()
        self._launch_when_listed()

    # ---- the start -----------------------------------------------------------------------

    def _carry_on(self, w: Step) -> Optional[dict]:
        """The clips the job just ended worked on, by their source names; None when it can't say (then the next
        stage starts as its own Start would)."""
        from studio.send_on import splat_base
        paths = getattr(w.ctl, "_run_clips", None)
        if not paths:
            return None
        splats: Dict[str, str] = {}
        if w.key in ENGINES:
            self._inpainted_with = w.key
            splats = {b: p for p in paths if (b := splat_base(p))}
            known = {_stem(c).lower(): c for c in (self._carry or {}).get("clips", [])}
            paths = [known.get(b.lower(), b + ".mp4") for b in splats]
        if not paths:
            return None
        return {"key": w.key, "name": w.name, "ctl": w.ctl, "clips": list(paths), "splats": splats,
                "num": getattr(w.ctl, "_chapter_num", -1)}

    def _prepare(self, step: Step) -> None:
        """The stage's folders as they are now: the job before it moved its clips into finished/, or made the
        folder this one reads."""
        from studio import chapter_paths, project_memory
        ctl = step.ctl
        num = getattr(ctl, "_chapter_num", -1)
        if step.through:
            num = self._through["num"]
        elif self._carry is not None and self._follows(ctl, self._carry["ctl"]) and num != self._carry["num"]:
            num = self._carry["num"]
            logger.info("Queue: %s goes to %s's chapter.", step.name, self._carry["name"])
        if num != -1:
            ctl.refreshChapters()
            project_memory._pick(ctl, num)
        elif not step.through:
            now = {}
            for role, key in ctl._CHAPTER_FIELDS:
                v = str(ctl._map.value(key) or "")
                if role != "output" and v and chapter_paths.locate(v) != v:
                    now[key] = chapter_paths.locate(v).replace("\\", "/")
            project_memory._put_all(ctl, list(now), now)
        if step.key == "splatting" and not step.through and not _is_marker(ctl):
            self._splat_source(ctl)

    @staticmethod
    def _splat_source(ctl) -> None:
        """A depth job that left one clip behind (it failed) leaves that one in the folder and the others in
        finished/: the level whose clips have their depth maps."""
        from studio import chapter_paths, project_memory
        from studio.clip_queue import splat_pairs
        values = dict(ctl._values())
        src = str(values.get("input_source_clips") or "")
        if splat_pairs(values) or not os.path.isdir(src):
            return
        for folder in chapter_paths.finished_chain(chapter_paths._split_finished(src)[0]):
            if splat_pairs(dict(values, input_source_clips=folder)):
                project_memory._put_all(ctl, ["input_source_clips"], {"input_source_clips": folder.replace("\\", "/")})
                return

    def _launch_when_listed(self) -> None:
        step = self._pending
        if _is_marker(step.ctl):                # its Start runs the rows listed: wait for the list
            q = getattr(step.ctl, "_marker_queue", None)
            self._idle += 1
            if q is not None and (q._running or q._timer.isActive()) and self._idle < 60:
                return
        self._pending = None
        paths = None
        self._merge_paths = None
        if self._carry is not None and not (step.through and _is_marker(step.ctl)):
            try:
                paths = self._marker_rows(step) if _is_marker(step.ctl) else self._through_paths(step)
            except Exception:
                logger.exception("%s: its clips could not be listed", step.name)
                paths = []
            if not paths:
                self._drop("Run Through stopped" if step.through else "Queue stopped",
                           f"None of the clips turned up in {step.name}'s input folders.")
                return
            if len(paths) < len(self._carry["clips"]):
                logger.warning("%s: %d of the %d clips made it this far.", step.name, len(paths),
                               len(self._carry["clips"]))
        logger.info("Queue: starting %s%s.", step.name, f" on {len(paths)} clip(s)" if paths else "")
        self._begin_watch(step)
        self._started = step
        self._start(step, paths)
        self.refresh()
        self.changed.emit()

    @staticmethod
    def _start(step: Step, paths: Optional[List[str]]) -> None:
        from studio import marker_run
        ctl = step.ctl
        marker_run.CONFIRMED = True             # its question was asked when this was queued
        try:
            if paths and _is_marker(ctl):       # a colour: those rows, chapter by chapter
                run = {"inpainting": lambda p: ctl._start(p), "merging": lambda p: ctl.start(p)}.get(
                    step.key, lambda p: ctl._run_marked(p))
                marker_run.intercept(ctl, paths, run)
            elif paths is None:
                ctl.start()
            elif step.key == "inpainting":
                ctl._start(paths)
            elif step.key == "inpainting_m2s":
                ctl._only = {os.path.normcase(os.path.abspath(p)) for p in paths}
                ctl._redo = False
                ctl._begin()
            elif step.key == "merging":
                ctl.start(paths)
            else:                               # Splatting, Inpainting V2
                ctl._run_marked(paths)
        except Exception:
            logger.exception("%s did not start", step.name)
        finally:
            marker_run.CONFIRMED = False

    def _on_missing(self, *_a) -> None:
        """A Merging started from here has clips with no original: those are left out and the rest merged, as
        Auto Convert does -- its page's question would wait for somebody."""
        step = self._started
        if step is None or step.key != "merging" or self._watch is not step:
            return
        ctl = step.ctl
        missing = {str(m).lower() for m in (getattr(ctl, "_asked_missing", None) or [])}
        self._idle = 0

        def again():
            from studio.clip_queue import merge_clips, merge_core_name
            marker = _is_marker(ctl)
            ctl.cancelWithoutOriginals()
            left = [] if marker else [p for p in (self._merge_paths or merge_clips(ctl._values()))
                                      if merge_core_name(p).lower() not in missing]
            names = ", ".join(sorted(missing)[:4]) + ("..." if len(missing) > 4 else "")
            if not left:
                self._drop("Merging not started", f"No original clip was found for {names}.")
                return
            self.toast.emit("warning", "Some clips left out", f"No original clip was found for {names}. "
                            "The others are being merged.")
            self._begin_watch(step)
            self._start(step, left)
        QTimer.singleShot(0, again)

    _merge_paths: Optional[List[str]] = None

    # ---- Run Through to Merging ------------------------------------------------------------

    @Slot(str)
    def runThrough(self, key: str) -> None:
        """The Depth Map pages' menu: `key`'s listed clips, then Splatting, the Inpainting tab open and Merging."""
        name, ctl = self._stages.get(key, ("", None))
        if ctl is None or self._steps or self._watch is not None:
            return
        running = self._jobs.running()
        if running is not None:
            self.toast.emit("warning", "Another stage is running", f"Wait for {running[1]} to finish first.")
            return
        q = ctl.queue
        clips = [p for p in q._paths if q._key(p) not in q._archived]
        num = getattr(ctl, "_chapter_num", -1)
        steps = [Step(k, *self._stages[k], through=True) for k in ("splatting", self._engine_key(), "merging")]
        problem = "No clips are waiting in Upcoming Jobs." if not clips else self._through_problem(name, num, steps)
        if problem:
            self.toast.emit("warning", "Can't run through to Merging", problem)
            return

        def go():
            self._through = {"key": key, "name": name, "ctl": ctl, "clips": clips, "splats": {}, "num": num}
            self._steps = steps
            self._merge_paths = None
            first = Step(key, name, ctl)
            self._begin_watch(first)
            self._timer.start()
            self._start_depth(ctl)
            self.refresh()
            self.changed.emit()
            if _busy(ctl):
                n = len(clips)
                self.toast.emit("info", "Running through to Merging",
                                f"{n} clip{'s' if n != 1 else ''}: {name}, {steps[0].name}, {steps[1].name}, Merging, "
                                "each with its own page's settings.")
        self._ask_redo(ctl, "Every stage to Merging", go)

    @staticmethod
    def _start_depth(ctl) -> None:
        from studio import marker_run
        marker_run.CONFIRMED = True
        try:
            ctl.start()
        except Exception:
            logger.exception("The depth maps did not start")
        finally:
            marker_run.CONFIRMED = False

    def _through_problem(self, depth: str, num: int, steps: List[Step]) -> str:
        """What would only stop the run hours from now ("" when nothing)."""
        if not self._stages["splatting"][1]._map.value("enable_low_res"):
            return "Inpainting works on the Low Res splats: turn on Low Res in Splatting first."
        if steps[1].key == "inpainting_v2":
            from studio.stages.inpainting_v2 import controller as V2
            if not V2.weights_installed():
                return "Inpainting V2's weights aren't all on this PC yet: download them on its page, or pick V1."
        if num != -1:
            return ""
        for s in steps:                         # folders picked by hand: each stage writes where its page says
            out = next(k for r, k in s.ctl._CHAPTER_FIELDS if r == "output")
            if not str(s.ctl._map.value(out) or "").strip():
                return f"Set {s.name}'s Output folder first."
            if getattr(s.ctl, "_chapter_num", -1) != -1:
                return (f"{depth} is on folders picked by hand, but {s.name} is on a chapter and would write there. "
                        f"Pick a chapter on this page, or set {s.name}'s folders by hand too.")
        return ""

    def _made(self, key: str) -> Dict[str, Any]:
        """What the stages before `key` made: {clip: file it reads}, and the folders they lie in."""
        from studio import send_on
        depth_values = dict(self._carry["ctl"]._values())
        splat_values = dict(self._stages["splatting"][1]._values())
        folders: Dict[str, Counter] = {}

        def seen(field: str, path: str) -> None:
            if path:
                folders.setdefault(field, Counter())[os.path.dirname(path)] += 1
        for clip in self._carry["clips"]:
            src = send_on.find_clip(clip)
            if key == "splatting":
                depth = send_on.stage_result("depthcrafter", clip, depth_values)
                if src and depth:
                    seen("input_source_clips", src)
                    seen("input_depth_maps", depth)
                continue
            low, hi = send_on.splats_of(clip, splat_values)
            low = low or hi or self._carry["splats"].get(_stem(clip), "")
            if key == "merging":
                inp = self._stages[self._inpainted_with][1]
                made = send_on.inpainted_of(low or hi, inp._values()) if low or hi else ""
                if made:
                    seen("inpainted_folder", made)
                    seen("original_folder", src)
                    seen("mask_folder", hi or low)
            elif low or hi:
                seen("grid_folder" if key == "inpainting_m2s" else "input_folder", low or hi)
                seen("original_folder" if key == "inpainting_m2s" else "hires_blend_folder",
                     src if key == "inpainting_m2s" else hi)
        return {f: c.most_common(1)[0][0].replace("\\", "/") for f, c in folders.items()}

    _inpainted_with = "inpainting"

    def _through_paths(self, step: Step) -> List[str]:
        """The run's clips as this stage lists them, its folders put where the stage before left them when the
        chapter's own don't show them all. A stage queued by hand and on a chapter keeps it when the clips came from
        folders picked by hand: its output would go into that chapter."""
        from studio import project_memory
        if step.key in ENGINES:
            self._inpainted_with = step.key
        found = self._listed(step)
        hand = self._carry["num"] == -1
        if (step.through and hand) or (len(found) < len(self._carry["clips"])
                                       and (step.through or not hand or getattr(step.ctl, "_chapter_num", -1) == -1)):
            had = {k: step.ctl._map.value(k) for _r, k in step.ctl._CHAPTER_FIELDS}
            fields = {k: v for k, v in self._made(step.key).items() if k in had}
            project_memory._put_all(step.ctl, list(fields), fields)
            better = self._listed(step)
            if len(better) > len(found) or (step.through and len(better) == len(found)):
                found = better
            else:
                project_memory._put_all(step.ctl, list(fields), {k: had[k] for k in fields})
        paths = list(found.values())
        if step.key == "merging":
            self._merge_paths = paths
        return paths

    def _listed(self, step: Step) -> Dict[str, str]:
        """{clip: its file on this stage's list}; of two made from one clip, the newest."""
        from studio import clip_queue as Q
        from studio.send_on import splat_base
        values = dict(step.ctl._values())
        if step.key == "splatting":
            listed, name = [s for s, _d in Q.splat_pairs(values)], _stem
        elif step.key == "inpainting":
            listed, name = Q.inpaint_clips(values), splat_base
        elif step.key == "inpainting_v2":
            listed, name = Q.inpaint_v2_clips(values), splat_base
        elif step.key == "inpainting_m2s":
            listed, name = Q.inpaint_clips({"input_folder": values.get("grid_folder")}), splat_base
        else:
            listed, name = Q.merge_clips(values), Q.merge_core_name
        by: Dict[str, str] = {}
        for p in sorted(listed, key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0.0):
            by[str(name(p) or "").lower()] = p
        return {k: by[k] for k in (_stem(c).lower() for c in self._carry["clips"]) if k in by}

    def _marker_rows(self, step: Step) -> List[str]:
        """On a marker colour: the colour's rows that are the job's clips."""
        from studio.clip_queue import merge_core_name
        from studio.send_on import splat_base
        name = _stem if step.key == "splatting" else merge_core_name if step.key == "merging" else splat_base
        names = {_stem(c).lower() for c in self._carry["clips"]}
        q = step.ctl._marker_queue
        return [p for p in waiting_clips(q) if str(name(p) or "").lower() in names]


def _is_marker(ctl) -> bool:
    from studio.marker_mode import marker_of
    return marker_of(ctl) is not None
