"""journal.py -- Auto Convert's run file: how far a run got, kept so it can stop and go on (Auto Convert, 2026-11-16).

A conversion runs for days. A pause, a crash or a power cut must cost at most
the clip that was being worked on, so every change -- a step begun, a clip
done or failed, a pause asked for -- is written at once to

    <project_dir>/.studio_autorun.json

atomically (core.common.atomic_json): the old file stays whole until the new
one is in place.

The run file holds the options, the clip list (once Scene Cut has made it),
the planned steps (plan.steps) with each one's status, and each clip's status
in each clip stage. On resume the sequencer asks next_step() for the first
step not done and todo() for the clips of it still to do -- so a stage starts
again with only what is left, never from the top.

A clip that failed (or was skipped) in one stage is skipped in every later
one: a clip without a depth map is never splatted.

No Qt here. The sequencer calls from the UI thread and jobs may report from
their own threads, so every method holds one lock.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Union

from core.common.atomic_json import read_json, write_json_atomic
from studio.autoconvert import plan
from studio.autoconvert.plan import CLIP_STAGES, Options, Step

logger = logging.getLogger("studio.autoconvert.journal")

RUN_FILE = ".studio_autorun.json"
FORMAT = 1
#: How many events the run file's log keeps.
LOG_LIMIT = 200

STEP_STATUSES = ("pending", "running", "done")
CLIP_STATUSES = ("pending", "done", "failed", "skipped")
STATES = ("ready", "running", "pausing", "paused", "finished", "stopped")

StepRef = Union[int, Step, Dict[str, Any]]


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


#: The clock working time is counted on (the tests put their own here).
_mono = time.monotonic
#: The run states in which time counts as work.
WORKING = ("running", "pausing")


def run_path(project_dir: str) -> str:
    return os.path.join(project_dir, RUN_FILE)


class Journal:
    """One Auto Convert run, mirrored to its run file after every change."""

    def __init__(self, data: Dict[str, Any], path: str):
        self._data = data
        self._path = path
        self._options = Options.from_dict(data.get("options"))
        self._lock = threading.RLock()
        # working time (see worked()): counted from one save to the next, in this session only
        self._tick: Optional[float] = None       # the clock at the last save
        self._tick_working = False                # ...whether the run was working then
        self._tick_stage = ""                     # ...and on which stage

    # ---- making and finding a run -------------------------------------------------------------------------------

    @classmethod
    def create(cls, options: Options, replace: bool = False) -> "Journal":
        """A new run, state "ready", only Scene Cut planned (the clips aren't known yet).
        ValueError when the options have problems, or when the project already has
        a run file and `replace` isn't set (a days-long run is never lost to a stray click)."""
        found = options.problems()
        if found:
            raise ValueError(" ".join(found))
        path = run_path(options.project_dir)
        if os.path.exists(path) and not replace:
            raise ValueError(f"An Auto Convert run already exists in {options.project_dir}.")
        os.makedirs(options.project_dir, exist_ok=True)
        now = _now()
        data = {
            "format": FORMAT,
            "state": "ready",
            "created": now,
            "updated": now,
            "worked": 0.0,
            "stage_worked": {},
            "stage_open": {},
            "options": options.to_dict(),
            "clips": None,
            "steps": [cls._step_dict(s) for s in plan.steps(options, [])],
            "clip_status": {},
            "log": [],
        }
        journal = cls(data, path)
        with journal._lock:
            journal._log("Run created.")
            journal.save()
        return journal

    @classmethod
    def load(cls, project_dir: str) -> Optional["Journal"]:
        """The project's run, or None when it has none. A run file that can't be
        read as one (broken JSON, a newer FORMAT, missing parts) is moved aside to
        .studio_autorun.json.bad and None returned. A file locked past the
        retries raises PermissionError: it may be whole, so it is left alone."""
        path = run_path(project_dir)
        try:
            data = read_json(path)
        except FileNotFoundError:
            return None
        except ValueError as e:
            cls._set_aside(path, f"not JSON ({e})")
            return None
        why = cls._unusable(data)
        if why:
            cls._set_aside(path, why)
            return None
        journal = cls(data, path)
        journal._data["options"] = journal._options.to_dict()
        return journal

    @staticmethod
    def exists(project_dir: str) -> bool:
        return os.path.isfile(run_path(project_dir))

    @staticmethod
    def _unusable(data: Any) -> str:
        """Why `data` isn't a run this version can carry on, or ""."""
        if not isinstance(data, dict):
            return "not a run"
        fmt = data.get("format")
        if not isinstance(fmt, int) or isinstance(fmt, bool):
            return "no format number"
        if fmt > FORMAT:
            return f"written by a newer Studio (format {fmt}, this one reads {FORMAT})"
        if data.get("state") not in STATES:
            return "unknown state"
        if not isinstance(data.get("options"), dict):
            return "no options"
        clips = data.get("clips")
        if clips is not None and not (isinstance(clips, list) and all(isinstance(c, str) for c in clips)):
            return "bad clip list"
        steps = data.get("steps")
        if not isinstance(steps, list) or not steps:
            return "no steps"
        for i, s in enumerate(steps):
            if not (isinstance(s, dict) and s.get("index") == i and s.get("stage") in plan.STAGES
                    and s.get("status") in STEP_STATUSES and isinstance(s.get("clips"), list)
                    and isinstance(s.get("group"), int)):
                return f"bad step {i}"
        if not isinstance(data.get("clip_status"), dict):
            return "no clip status"
        if not isinstance(data.get("log"), list):
            data["log"] = []
        for key in ("created", "updated"):
            if not isinstance(data.get(key), str):
                data[key] = _now()
        return ""

    @staticmethod
    def _set_aside(path: str, why: str) -> None:
        bad = path + ".bad"
        try:
            os.replace(path, bad)
            logger.warning("Auto Convert run file %s can't be used (%s): moved aside to %s", path, why, bad)
        except OSError as e:
            logger.warning("Auto Convert run file %s can't be used (%s) and couldn't be moved aside: %s", path, why, e)

    # ---- plain reads ---------------------------------------------------------------------------------------------

    @property
    def path(self) -> str:
        return self._path

    @property
    def options(self) -> Options:
        return Options.from_dict(self._options.to_dict())

    @property
    def state(self) -> str:
        with self._lock:
            return self._data["state"]

    @property
    def clips(self) -> List[str]:
        with self._lock:
            return list(self._data["clips"] or [])

    @property
    def clips_known(self) -> bool:
        with self._lock:
            return self._data["clips"] is not None

    def steps(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [self._copy(s) for s in self._data["steps"]]

    def log(self) -> List[Dict[str, str]]:
        with self._lock:
            return [dict(e) for e in self._data["log"]]

    def clip_status(self, stage: str, clip: str) -> Dict[str, str]:
        """{"status", "error", "finished"} for `clip` in `stage` (as stored)."""
        with self._lock:
            return dict(self._entry(stage, clip))

    # ---- planning -------------------------------------------------------------------------------------------------

    def set_clips(self, clips: Sequence[str]) -> None:
        """The clips Scene Cut made, in order: plans every step after Scene Cut.
        The same list again changes nothing; a different one once a clip stage has
        started raises ValueError (the work done would no longer match the plan)."""
        clips = [str(c) for c in clips]
        if len(set(clips)) != len(clips):
            raise ValueError("Two clips have the same name; each clip needs its own.")
        with self._lock:
            if self._data["clips"] == clips:
                return
            if self._clip_work_started():
                raise ValueError("The clip list can't change once clips have started converting.")
            scenecut = self._data["steps"][0]["status"]
            new_steps = [self._step_dict(s) for s in plan.steps(self._options, clips)]
            new_steps[0]["status"] = scenecut
            self._data["clips"] = clips
            self._data["steps"] = new_steps
            self._data["clip_status"] = {
                stage: {c: {"status": "pending", "error": "", "finished": ""} for c in clips}
                for stage in CLIP_STAGES
            }
            self._log(f"{len(clips)} clips found; {len(new_steps)} steps planned.")
            self.save()

    def _clip_work_started(self) -> bool:
        for s in self._data["steps"]:
            if s["stage"] != "scenecut" and s["status"] != "pending":
                return True
        for per_clip in self._data["clip_status"].values():
            if any(e.get("status") != "pending" for e in per_clip.values()):
                return True
        return False

    # ---- steps ---------------------------------------------------------------------------------------------------

    def next_step(self) -> Optional[Dict[str, Any]]:
        """The first step not done ({index, stage, clips, group, status}), or None when all are.
        A step left "running" by a crash comes back here as it is."""
        with self._lock:
            for s in self._data["steps"]:
                if s["status"] != "done":
                    return self._copy(s)
            return None

    def begin_step(self, index: int) -> None:
        with self._lock:
            s = self._step(index)
            if s["status"] == "done":
                raise ValueError(f"Step {index} ({s['stage']}) is already done.")
            if s["status"] != "running":
                s["status"] = "running"
                self._log(f"Started {self._step_name(s)}.")
            if self._data["state"] == "ready":
                self._data["state"] = "running"
            self.save()

    def finish_step(self, index: int) -> bool:
        """Marks the step done -- only once none of its clips is still pending in
        its stage. False (step left "running") when some are."""
        with self._lock:
            s = self._step(index)
            if s["status"] == "done":
                return True
            if s["stage"] in CLIP_STAGES:
                self._skip_after_failures(s)
                pending = [c for c in s["clips"] if self._entry(s["stage"], c)["status"] == "pending"]
                if pending:
                    self.save()
                    return False
            s["status"] = "done"
            self._log(f"Finished {self._step_name(s)}.")
            self.save()
            return True

    def todo(self, step: StepRef) -> List[str]:
        """The step's clips still pending in its stage, in order. A clip that failed
        or was skipped in an earlier stage is left out and recorded "skipped" here.
        [] for scenecut and final, which have no clips of their own."""
        with self._lock:
            s = self._step(self._index_of(step))
            if s["stage"] not in CLIP_STAGES:
                return []
            if self._skip_after_failures(s):
                self.save()
            return [c for c in s["clips"] if self._entry(s["stage"], c)["status"] == "pending"]

    def mark_clip(self, stage: str, clip: str, status: str, error: str = "") -> None:
        if status not in CLIP_STATUSES:
            raise ValueError(f"Unknown clip status {status!r}.")
        with self._lock:
            entry = self._entry(stage, clip)
            if status in ("done", "failed"):
                self._clock()                   # the time up to now went on this clip...
                opened = self._data.get("stage_open")
                if isinstance(opened, dict):
                    opened[stage] = 0.0         # ...so the stage's next clip starts from nothing
            entry["status"] = status
            entry["error"] = str(error or "")
            entry["finished"] = _now() if status != "pending" else ""
            if status == "failed":
                self._log(f"{clip} failed in {stage}: {entry['error'] or 'no reason given'}")
            elif status == "skipped":
                self._log(f"{clip} skipped in {stage}.")
            self.save()

    def _skip_after_failures(self, s: Dict[str, Any]) -> bool:
        """Records "skipped" for the step's pending clips that failed or were
        skipped in an earlier stage. True when anything changed."""
        stage = s["stage"]
        earlier = CLIP_STAGES[:CLIP_STAGES.index(stage)]
        changed = False
        for clip in s["clips"]:
            entry = self._entry(stage, clip)
            if entry["status"] != "pending":
                continue
            for before in earlier:
                prior = self._entry(before, clip)["status"]
                if prior in ("failed", "skipped"):
                    entry.update(status="skipped", error=f"{before} {prior}", finished=_now())
                    self._log(f"{clip} skipped in {stage}: {before} {prior}.")
                    changed = True
                    break
        return changed

    # ---- the scenes that failed, before the movie is joined (user, 2026-12-27) ------------------------------------

    def failed_clips(self) -> List[Dict[str, str]]:
        """The clips that won't be in 3D, in order: {"clip", "stage" (the one it failed in), "error"}."""
        with self._lock:
            out = []
            for clip in self._data["clips"] or []:
                bad = [(s, self._entry(s, clip)) for s in CLIP_STAGES]
                bad = [(s, e) for s, e in bad if e["status"] in ("failed", "skipped")]
                if bad:
                    stage, entry = next(((s, e) for s, e in bad if e["status"] == "failed"), bad[0])
                    out.append({"clip": clip, "stage": stage, "error": entry["error"]})
            return out

    def kept_2d(self) -> List[str]:
        """The failed clips the user said go into the movie in 2D."""
        with self._lock:
            kept = self._data.get("kept_2d")
            return [str(c) for c in kept] if isinstance(kept, list) else []

    def keep_2d(self, clips: Sequence[str]) -> None:
        with self._lock:
            self._data["kept_2d"] = [str(c) for c in clips]
            self._log(f"{len(clips)} clip(s) kept in 2D, as asked.")
            self.save()

    def run_again(self, clip: str, stage: str) -> None:
        """`clip` to do again from `stage` on: pending there and later, and the steps it is in open again."""
        with self._lock:
            again = CLIP_STAGES[CLIP_STAGES.index(stage):]
            for s in again:
                self._entry(s, clip).update(status="pending", error="", finished="")
            for s in self._data["steps"]:
                if s["stage"] in again and clip in s["clips"] and s["status"] == "done":
                    s["status"] = "pending"
            self._data["kept_2d"] = [c for c in self.kept_2d() if c != clip]
            self._log(f"{clip} runs again from {stage}.")
            self.save()

    # ---- run state -----------------------------------------------------------------------------------------------

    def request_pause(self) -> None:
        """A pause asked for: the sequencer finishes the clip in hand, then calls paused()."""
        self._set_state("pausing", "Pause asked for.", from_states=("ready", "running"))

    def paused(self) -> None:
        self._set_state("paused", "Paused.", from_states=("ready", "running", "pausing"))

    def resume(self) -> None:
        """Back to running. A step a crash left "running" stays so: next_step()
        returns it again and todo() gives what is left of it."""
        self._set_state("running", "Resumed.", from_states=("ready", "running", "pausing", "paused", "stopped"))

    def stop(self) -> None:
        self._set_state("stopped", "Stopped.", from_states=("ready", "running", "pausing", "paused"))

    def finished(self) -> None:
        self._set_state("finished", "Finished.", from_states=STATES)

    def _set_state(self, state: str, text: str, from_states: Sequence[str]) -> None:
        with self._lock:
            now = self._data["state"]
            if now == state:
                return
            if now not in from_states:
                raise ValueError(f"An Auto Convert run that is {now} can't become {state}.")
            self._data["state"] = state
            self._log(text)
            self.save()

    def should_stop_after_failure(self) -> bool:
        return self._options.on_fail == "stop"


    # ---- for the page --------------------------------------------------------------------------------------------

    def summary(self) -> Dict[str, Any]:
        """Where the run stands, for the UI. A clip waiting in a stage after one
        it failed in counts as skipped there already."""
        with self._lock:
            clips = self._data["clips"] or []
            steps = self._data["steps"]
            nxt = self.next_step()
            group_count = max((s["group"] for s in steps), default=0)
            stages: Dict[str, Dict[str, int]] = {}
            failed: List[Dict[str, str]] = []
            for i, stage in enumerate(CLIP_STAGES):
                counts = {"done": 0, "failed": 0, "skipped": 0, "pending": 0}
                for clip in clips:
                    entry = self._entry(stage, clip)
                    status = entry["status"]
                    if status == "pending" and any(
                            self._entry(b, clip)["status"] in ("failed", "skipped") for b in CLIP_STAGES[:i]):
                        status = "skipped"
                    counts[status] += 1
                    if entry["status"] == "failed":
                        failed.append({"clip": clip, "stage": stage, "error": entry["error"]})
                stages[stage] = counts
            return {
                "state": self._data["state"],
                "stage": nxt["stage"] if nxt else "",
                "group": nxt["group"] if nxt else 0,
                "group_count": group_count,
                "steps_done": sum(1 for s in steps if s["status"] == "done"),
                "steps_total": len(steps),
                "stages": stages,
                "clips_finished": stages["merging"]["done"] if clips else 0,
                "clips_total": len(clips),
                "failed": failed,
                "created": self._data["created"],
                "updated": self._data["updated"],
            }

    # ---- working time --------------------------------------------------------------------------------------------

    def _stretch(self) -> float:
        """Seconds worked since the last save (0 while paused, or before this session's first save)."""
        if self._tick is None or not self._tick_working:
            return 0.0
        return max(0.0, _mono() - self._tick)

    def _clock(self) -> None:
        """The stretch since the last save into the run's working time -- as the run was THEN (a pause
        that ends with this save was no work; a stage that ends with it gets the stretch)."""
        d = self._stretch()
        if d > 0:
            self._data["worked"] = self._seconds(self._data.get("worked")) + d
            if self._tick_stage:
                for key in ("stage_worked", "stage_open"):
                    per = self._data.get(key)
                    if not isinstance(per, dict):
                        per = self._data[key] = {}
                    per[self._tick_stage] = self._seconds(per.get(self._tick_stage)) + d
        self._tick = _mono()
        self._tick_working = self._data["state"] in WORKING
        self._tick_stage = next((s["stage"] for s in self._data["steps"] if s["status"] != "done"), "")

    @staticmethod
    def _seconds(value: Any) -> float:
        try:
            f = float(value)
        except (TypeError, ValueError):
            return 0.0
        return f if f == f and f >= 0 else 0.0

    def worked(self) -> Dict[str, Any]:
        """{"total": seconds this run has WORKED, "stages": {stage: seconds}, "open": {stage: seconds since
        its last clip ended (the scene in hand's, or one a Pause Now cut short)}} -- the time it stood
        paused, or Studio was closed, left out; the stretch in hand counted. "total" is None for a run file
        from before working time was kept."""
        with self._lock:
            if "worked" not in self._data:
                return {"total": None, "stages": {}, "open": {}}
            out = {}
            d = self._stretch()
            for key in ("stage_worked", "stage_open"):
                per = self._data.get(key)
                got = {str(k): self._seconds(v) for k, v in (per.items() if isinstance(per, dict) else ())}
                if d > 0 and self._tick_stage:
                    got[self._tick_stage] = got.get(self._tick_stage, 0.0) + d
                out[key] = got
            return {"total": self._seconds(self._data.get("worked")) + d, "stages": out["stage_worked"],
                    "open": out["stage_open"]}

    # ---- writing -------------------------------------------------------------------------------------------------

    def save(self) -> None:
        """The whole run to its file, atomically."""
        with self._lock:
            self._clock()
            self._data["updated"] = _now()
            write_json_atomic(self._path, self._data, indent=1)

    def _log(self, text: str) -> None:
        log = self._data["log"]
        log.append({"time": _now(), "text": text})
        del log[:-LOG_LIMIT]
        logger.info("Auto Convert: %s", text)

    # ---- helpers -------------------------------------------------------------------------------------------------

    @staticmethod
    def _step_dict(s: Step) -> Dict[str, Any]:
        return {"index": s.index, "stage": s.stage, "clips": list(s.clips), "group": s.group, "status": "pending"}

    @staticmethod
    def _copy(s: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(s)
        out["clips"] = list(s["clips"])
        return out

    @staticmethod
    def _step_name(s: Dict[str, Any]) -> str:
        name = s["stage"]
        if s["group"]:
            name += f" (group {s['group']})"
        return name

    @staticmethod
    def _index_of(step: StepRef) -> int:
        if isinstance(step, Step):
            return step.index
        if isinstance(step, dict):
            return int(step["index"])
        return int(step)

    def _step(self, index: int) -> Dict[str, Any]:
        steps = self._data["steps"]
        if not isinstance(index, int) or not 0 <= index < len(steps):
            raise IndexError(f"No step {index} in this run.")
        return steps[index]

    def _entry(self, stage: str, clip: str) -> Dict[str, str]:
        if stage not in CLIP_STAGES:
            raise ValueError(f"{stage!r} isn't a clip stage.")
        per_clip = self._data["clip_status"].setdefault(stage, {})
        if clip not in per_clip:
            if clip not in (self._data["clips"] or []):
                raise ValueError(f"{clip!r} isn't one of this run's clips.")
            per_clip[clip] = {"status": "pending", "error": "", "finished": ""}
        entry = per_clip[clip]
        if entry.get("status") not in CLIP_STATUSES:
            entry["status"] = "pending"
        entry.setdefault("error", "")
        entry.setdefault("finished", "")
        return entry
