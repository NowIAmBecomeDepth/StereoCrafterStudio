"""sequencer.py -- Auto Convert's driver: runs the run file's steps one after another, unattended (Auto Convert, 2026-11-16).

The journal (journal.py) knows what is left to do; this asks each stage to do
it, watches it work, writes down what came of each clip, and moves on:

    Scene Cut -> DepthCrafter -> prepare -> Splatting -> Inpainting -> Merging -> final join

It never does the work itself. Each stage is reached through a StageAdapter --
start, busy, stop, what came out -- so the sequencer never has to know a stage
controller's own slots. The real adapters are wired in by the app; the tests
use fakes.

How it runs: one QTimer, every POLL_MS, and direct calls from the page's
buttons. No threads of its own, no waiting, no processEvents. While a stage
works the poll only reads the stage's busy flag, and nothing is published
unless a value really changed -- a job must never be slowed by the page
watching it (each redraw costs a running job VRAM swaps).

Stopping well: a pause finishes the clip in hand and leaves the rest pending
in the run file, so a resume -- even in a new session, after the app was
closed -- picks up exactly there. Anything the sequencer can't get past on its
own (a stage that won't start, a failed clip when the run stops on failures,
a stage already busy with something the user started) stops the run in
"attention" with the reason in plain words; Resume carries on from there.

While a run is running the PC is kept from going to sleep (Windows
SetThreadExecutionState), and allowed to again whenever it stops.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from studio.autoconvert.plan import CLIP_STAGES

logger = logging.getLogger("studio.autoconvert.sequencer")

#: Shown when an adapter has no name of its own.
STAGE_NAMES = {
    "scenecut": "Scene Cut",
    "depthcrafter": "DepthCrafter",
    "prepare": "Prepare",
    "splatting": "Splatting",
    "inpainting": "Inpainting",
    "merging": "Merging",
    "final": "Final Join",
}

#: The sequencer's states in which a stage is (being) driven.
ACTIVE = ("starting", "running", "pausing")
STATES = ("idle", "starting", "running", "pausing", "paused", "attention", "finished", "stopped")

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def keep_system_awake(on: bool) -> None:
    """Keeps Windows from sleeping while `on` (the display may still turn off);
    lets it sleep again when not. A no-op off Windows; never raises."""
    if sys.platform != "win32":
        return
    try:
        flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)
        ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(flags))
    except Exception:
        logger.debug("SetThreadExecutionState failed", exc_info=True)


class StageAdapter:
    """What the sequencer needs from one stage. Subclass it (or duck-type it).

    * ``start(clips)`` asks the stage to start on these clip ids ([] for
      scenecut and final). It may quietly not start -- the sequencer watches
      ``is_busy()`` rise -- but then ``problem()`` should say why: for the
      final join an unseen run with no problem counts as done.
    * ``results(clips)``, once idle: {clip: ("done", "") or ("failed", why)};
      a clip nothing is known of is left out.
    * ``clips()``, scenecut only: the clip ids it made, in order.
    """

    stage: str = ""
    name: str = ""

    def start(self, clips: List[str]) -> None:
        raise NotImplementedError

    def is_busy(self) -> bool:
        return False

    def stop_soft(self) -> None:
        """Finish the clip (or chunk) in hand, then stop."""

    def stop_now(self) -> None:
        """Stop as soon as possible."""

    def accept_2d(self, clips: List[str]) -> None:
        """final only: the failed clips the user said go into the movie in 2D."""

    def results(self, clips: List[str]) -> Dict[str, Tuple[str, str]]:
        return {}

    def clips(self) -> List[str]:
        return []

    def problem(self) -> str:
        return ""


class Sequencer(QObject):
    """Drives one Journal's run through the stage adapters."""

    changed = Signal()
    finished = Signal()
    #: The run stopped and needs the user; the reason in plain words.
    attention = Signal(str)

    POLL_MS = 1000
    #: How long a stage may take to go busy after start() before it is asked again.
    START_TIMEOUT_S = 60.0
    #: Extra starts per step for the clips a stage left without a result.
    RETRIES = 1
    #: While a stage works: every this many polls, which of its clips have their output already (user,
    #: 2026-11-16: "says scene 1 of x the whole time") -- for the page only; the run file is still written
    #: when the stage ends, so a half-written file never counts as done after a crash.
    LIVE_EVERY = 3
    #: How long a scene that failed is offered to be done again (user, 2026-12-27); unanswered, it is left for the
    #: question before the final join.
    OFFER_S = 120.0
    #: How long the files of the scenes to do again may take to be put back.
    PUT_BACK_S = 180.0
    #: a scene has just failed and is offered (its clip)
    offered = Signal(str)
    #: failed scenes to do again: their files are to be put back (again.move), then runAgain()
    redoWanted = Signal(object)

    def __init__(self, adapters: Dict[str, StageAdapter], parent: Optional[QObject] = None, *,
                 keep_awake: Callable[[bool], None] = keep_system_awake,
                 clock: Callable[[], float] = time.monotonic):
        super().__init__(parent)
        self._adapters: Dict[str, StageAdapter] = dict(adapters)
        self._keep_awake = keep_awake
        self._clock = clock
        self._journal: Any = None
        # published
        self._state = "idle"
        self._stage = ""
        self._reason = ""
        self._asking = False                   # waiting for the user's say on the scenes that failed
        self._summary: Dict[str, Any] = {}
        # the step in hand
        # None (between steps) | "starting" | "running" | "offer" (the step is done, a failed scene is offered)
        # | "putting" (the files of the scenes to do again are being put back)
        self._phase: Optional[str] = None
        self._offers: Dict[str, Dict[str, Any]] = {}      # clip -> {stage, error, until, until_ms, yes}
        self._left: set = set()                # the failed clips left for the end
        self._put_at = 0.0
        self._index = -1
        self._stage_id = ""
        self._adapter: Optional[StageAdapter] = None
        self._in_hand: List[str] = []
        self._live_done: set = set()           # clips of the step in hand whose output is there already
        self._live_polls = 0
        self._start_at = 0.0
        self._start_tries = 0
        self._retries_used = 0
        self._pause_kind: Optional[str] = None  # None | "soft" | "now"
        self._stopping = False
        # bookkeeping
        self._awake = False
        self._dirty = False
        self._touched = False
        self._signals: List[Tuple[str, Tuple[Any, ...]]] = []
        self._timer = QTimer(self)
        self._timer.setInterval(self.POLL_MS)
        self._timer.timeout.connect(self.tick)

    # ---- published values ----------------------------------------------------------------------------------------

    def _get_state(self) -> str:
        return self._state

    def _get_stage(self) -> str:
        return self._stage

    def _get_reason(self) -> str:
        return self._reason

    def _get_summary(self) -> Dict[str, Any]:
        return dict(self._summary)

    state = Property(str, _get_state, notify=changed)
    stage = Property(str, _get_stage, notify=changed)
    reason = Property(str, _get_reason, notify=changed)
    summary = Property("QVariantMap", _get_summary, notify=changed)

    @property
    def asking(self) -> bool:
        """The run stands before the final join with scenes that failed: runAgain() or keepIn2D() (user,
        2026-12-27). Its state is "attention"."""
        return self._asking

    def is_busy(self) -> bool:
        return self._state in ACTIVE

    def live(self) -> Dict[str, Any]:
        """The step in hand as the page shows it: {"stage", "clips" (in hand), "done" (of those, finished
        already)}; {} between steps."""
        if self._phase not in ("starting", "running") or not self._stage_id:
            return {}
        return {"stage": self._stage_id, "clips": list(self._in_hand), "done": set(self._live_done)}

    def _look_live(self) -> None:
        """Which clips in hand have their output already (the adapter's own results(), read-only)."""
        adapter = self._adapter
        if adapter is None or self._stage_id in ("scenecut", "final"):
            return
        left = [c for c in self._in_hand if c not in self._live_done]
        if not left:
            return
        try:
            res = adapter.results(left) or {}
        except Exception:
            logger.debug("Auto Convert: the live look failed", exc_info=True)
            return
        for c in left:
            status, error = self._parse(res.get(c))
            if status == "failed":
                self._offer(c, error)          # known already: asked now, done again once this step ends
        got = {c for c in left if self._parse(res.get(c))[0] == "done"}
        if got:
            self._live_done |= got
            self._dirty = True

    @property
    def journal(self) -> Any:
        return self._journal

    # ---- the page's buttons --------------------------------------------------------------------------------------

    def begin(self, journal: Any) -> None:
        """Runs `journal`. One that is paused, stopped, or left running or
        pausing by a crash is resumed where it got to."""
        self._guarded(self._begin, journal)

    @Slot()
    def pause(self) -> None:
        """Pause after the clip in hand."""
        self._guarded(self._request_pause, "soft")

    @Slot()
    def pauseNow(self) -> None:
        self._guarded(self._request_pause, "now")

    @Slot()
    def resume(self) -> None:
        self._guarded(self._resume)

    def runAgain(self, stages: Dict[str, str]) -> None:
        """The scenes that failed once more: {clip: the stage it begins from} (again.move put their files
        back), then on with the run. The answer to redoWanted, and to the question before the join."""
        self._guarded(self._run_again, dict(stages))

    def keepIn2D(self) -> None:
        """The scenes that failed go into the movie in 2D: on with the final join."""
        self._guarded(self._keep_in_2d)

    def redoOffered(self) -> None:
        """The failed scenes on offer: done again as soon as the step in hand ends."""
        self._guarded(self._answer_offers, True)

    def leaveOffered(self) -> None:
        """...or left for the question before the final join."""
        self._guarded(self._answer_offers, False)

    @Slot()
    def stop(self) -> None:
        """Stop the stage at once and mark the run stopped (it can still be resumed)."""
        self._guarded(self._stop)

    @Slot()
    def tick(self) -> None:
        """One poll (the timer's; tests call it directly)."""
        self._guarded(self._poll)

    # ---- guard and publishing ------------------------------------------------------------------------------------

    def _guarded(self, fn: Callable[..., None], *args: Any) -> None:
        """Nothing a button or the timer runs may raise: an error stops the run for the user."""
        self._touched = False
        try:
            fn(*args)
        except Exception as e:
            logger.exception("Auto Convert: unexpected error")
            try:
                self._attention(f"Something went wrong: {e}")
            except Exception:
                logger.exception("Auto Convert: could not stop after an error")
        finally:
            self._publish()

    def _publish(self) -> None:
        if self._touched and self._journal is not None:
            try:
                summary = self._journal.summary()
                if summary != self._summary:
                    self._summary = summary
                    self._dirty = True
            except Exception:
                logger.exception("Auto Convert: summary failed")
        self._touched = False
        if self._dirty:
            self._dirty = False
            self.changed.emit()
        signals, self._signals = self._signals, []
        for name, args in signals:
            getattr(self, name).emit(*args)

    def _set(self, **values: str) -> None:
        if values.get("state", "attention") != "attention" and self._asking:
            self._asking = False
            self._dirty = True
        for key, value in values.items():
            if getattr(self, "_" + key) != value:
                setattr(self, "_" + key, value)
                self._dirty = True

    def _set_awake(self, on: bool) -> None:
        if self._awake == on:
            return
        self._awake = on
        try:
            self._keep_awake(on)
        except Exception:
            logger.exception("Auto Convert: keep-awake call failed")

    def _wake(self) -> None:
        self._set_awake(True)
        self._timer.setInterval(self.POLL_MS)
        if not self._timer.isActive():
            self._timer.start()

    def _sleep(self) -> None:
        self._timer.stop()
        self._set_awake(False)

    # ---- slots' work ---------------------------------------------------------------------------------------------

    def _begin(self, journal: Any) -> None:
        if self._state in ACTIVE:
            logger.warning("Auto Convert: begin() while a run is %s; ignored", self._state)
            return
        self._journal = journal
        self._touched = True
        self._reset_step()
        if journal.state == "finished":
            self._finish()
            return
        if journal.state in ("paused", "stopped", "running", "pausing"):
            journal.resume()
        self._wake()
        self._set(state="starting", reason="")
        self._advance()

    def _resume(self) -> None:
        if self._journal is None or self._state not in ("paused", "attention", "stopped"):
            return
        self._touched = True
        self._journal.resume()
        self._reset_step()
        self._wake()
        self._set(state="starting", reason="")
        self._advance()

    def _run_again(self, stages: Dict[str, str]) -> None:
        if self._phase == "putting":
            self._again(stages)
            self._after_step()
            return
        if not self._asking or not stages:
            return
        self._again(stages)
        self._resume()

    def _again(self, stages: Dict[str, str]) -> None:
        for clip, stage in stages.items():
            self._journal.run_again(clip, stage)
            self._left.discard(clip)               # failing once more, it is offered once more
        self._offers = {}

    # ---- a failed scene offered while the run goes on (user, 2026-12-27) ----

    @property
    def offers(self) -> List[Dict[str, Any]]:
        """The failed scenes waiting for an answer: [{clip, stage, error, until_ms (the wall clock's)}]."""
        return [{"clip": c, "stage": o["stage"], "error": o["error"], "until_ms": o["until_ms"]}
                for c, o in self._offers.items() if not o["yes"]]

    @property
    def offer_waits(self) -> bool:
        """The step is done and the run stands still for the answer."""
        return self._phase == "offer"

    def _offer(self, clip: str, error: str) -> None:
        if self._journal.should_stop_after_failure() or clip in self._offers or clip in self._left:
            return
        self._offers[clip] = {"stage": self._stage_id, "error": error, "until": self._clock() + self.OFFER_S,
                              "until_ms": (time.time() + self.OFFER_S) * 1000.0, "yes": False}
        self._dirty = True
        self._signals.append(("offered", (clip,)))

    def _answer_offers(self, yes: bool) -> None:
        for clip in [c for c, o in self._offers.items() if not o["yes"]]:
            if yes:
                self._offers[clip]["yes"] = True
            else:
                self._leave(clip)
            self._dirty = True
        if self._phase == "offer":
            self._close_step()

    def _leave(self, clip: str) -> None:
        self._offers.pop(clip, None)
        self._left.add(clip)
        self._dirty = True

    def _expire_offers(self) -> None:
        now = self._clock()
        for clip in [c for c, o in self._offers.items() if not o["yes"] and now >= o["until"]]:
            logger.info("Auto Convert: %s left for the end; nobody answered.", clip)
            self._leave(clip)

    def _close_step(self) -> None:
        """The step's clips are all accounted for. Its failed ones offered first; with none waiting for an answer,
        the ones to do again are put back, or the step is over."""
        j, stage = self._journal, self._stage_id
        for clip in [c for c in self._offers if j.clip_status(stage, c)["status"] != "failed"]:
            self._offers.pop(clip)                 # it came out all right after all
        if self._pause_kind is None:
            for clip in j.steps()[self._index]["clips"]:
                entry = j.clip_status(stage, clip)
                if entry["status"] == "failed":
                    self._offer(clip, entry["error"])
            if self.offers:
                self._phase = "offer"
                self._dirty = True
                return
        for o in self.offers:                      # pausing: left for the end
            self._leave(o["clip"])
        if self._offers and not self._stopping:
            self._phase = "putting"
            self._put_at = self._clock()
            failed = {f["clip"]: f for f in j.failed_clips()}
            self._signals.append(("redoWanted", ([failed[c] for c in self._offers if c in failed],)))
            self._dirty = True
            return
        self._after_step()

    def _after_step(self) -> None:
        self._touched = True
        self._phase = None
        self._offers = {}
        self._journal.finish_step(self._index)     # not when one of its clips is to be done again
        if self._stopping or self._pause_kind is not None:
            self._settle()
        else:
            self._advance()

    def _keep_in_2d(self) -> None:
        if not self._asking:
            return
        self._journal.keep_2d([f["clip"] for f in self._journal.failed_clips()])
        self._resume()

    def _ask_failed(self, count: int) -> None:
        """Before the movie is joined: the scenes that failed, for the user to try again or keep in 2D."""
        self._attention(f"{count} scene couldn't be converted to 3D." if count == 1 else
                        f"{count} scenes couldn't be converted to 3D.")
        self._asking = True
        self._dirty = True

    def _request_pause(self, kind: str) -> None:
        if self._state not in ACTIVE:
            return
        stronger = kind == "now" and self._pause_kind == "soft"
        if self._pause_kind is not None and not stronger:
            return
        self._touched = True
        first = self._pause_kind is None
        self._pause_kind = kind
        if self._phase == "offer":
            self._close_step()
            return
        if self._phase == "putting":               # settles once the files are back
            self._set(state="pausing")
            return
        if self._phase is None:                    # between steps: at once
            self._settle()
            return
        if first and not self._stopping:
            self._journal.request_pause()
        self._set(state="pausing")
        if self._phase == "running" or self._adapter.is_busy():
            self._phase = "running"
            self._ask_stop()
        # else: not risen yet -- the next poll asks it to stop if it has, or settles

    def _stop(self) -> None:
        if self._journal is None or self._state in ("idle", "finished"):
            return
        self._touched = True
        self._stopping = True
        if self._journal.state in ("ready", "running", "pausing", "paused"):
            self._journal.stop()
        if self._state in ACTIVE:
            self._request_pause("now")
        else:
            self._settle()

    def _ask_stop(self) -> None:
        if self._pause_kind == "now":
            self._adapter.stop_now()
        else:
            self._adapter.stop_soft()

    # ---- the loop ------------------------------------------------------------------------------------------------

    def _poll(self) -> None:
        if self._state not in ACTIVE:
            self._timer.stop()
            return
        self._expire_offers()
        if self._phase is None:
            self._advance()
            return
        if self._phase == "offer":
            if not self.offers:
                self._close_step()
            return
        if self._phase == "putting":
            if self._clock() - self._put_at >= self.PUT_BACK_S:
                logger.warning("Auto Convert: the scenes to do again weren't put back in time; left for the end.")
                self._left |= set(self._offers)
                self._after_step()
            return
        adapter = self._adapter
        if self._phase == "running":
            if adapter.is_busy():
                self._live_polls += 1
                if self._live_polls >= self.LIVE_EVERY:
                    self._live_polls = 0
                    self._look_live()
                return                             # the whole poll while a stage works
            self._harvest()
            return
        # "starting": waiting for busy to rise
        if adapter.is_busy():
            self._touched = True
            self._phase = "running"
            if self._pause_kind is not None:
                self._ask_stop()
            else:
                self._set(state="running")
            return
        if self._pause_kind is not None:           # paused before it rose
            self._harvest()
            return
        if self._clock() - self._start_at < self.START_TIMEOUT_S:
            return
        self._touched = True
        if self._ran_unseen():
            self._harvest()
            return
        name = self._name(self._stage_id, adapter)
        if self._start_tries < 2:
            logger.info("Auto Convert: %s didn't start; asking again.", name)
            self._start_tries += 1
            self._start_at = self._clock()
            adapter.start(list(self._in_hand))
            return
        problem = self._problem(adapter)
        self._attention(f"{name} didn't start. {problem or 'Open its page to see why.'}")

    def _advance(self) -> None:
        """Starts the next step that has work, finishing the empty ones on the way."""
        self._touched = True
        j = self._journal
        for _ in range(len(j.steps()) + 1):
            step = j.next_step()
            if step is None:
                self._finish()
                return
            index, stage_id = step["index"], step["stage"]
            adapter = self._adapters.get(stage_id)
            name = self._name(stage_id, adapter)
            self._set(stage=name)
            if adapter is None:
                self._attention(f"Auto Convert has no way to run {name} yet.")
                return
            if stage_id in CLIP_STAGES:
                todo = j.todo(step)
                if not todo:
                    j.finish_step(index)
                    continue
            else:
                todo = []
                if stage_id == "scenecut" and j.clips_known and list(adapter.clips() or []) == j.clips:
                    j.finish_step(index)           # a resume right after Scene Cut finished
                    continue
            if stage_id == "final":
                bad = [f["clip"] for f in j.failed_clips()]
                if set(bad) - set(j.kept_2d()):
                    self._ask_failed(len(bad))
                    return
                adapter.accept_2d(bad)
            if adapter.is_busy():
                self._attention(f"{name} is already running. Wait for it or stop it, then Resume.")
                return
            self._index, self._stage_id, self._adapter = index, stage_id, adapter
            self._retries_used = 0
            j.begin_step(index)
            self._set(state="starting", reason="")
            self._launch(todo)
            return
        # Many empty steps in a row: the next tick carries on.

    def _launch(self, clips: List[str]) -> None:
        self._in_hand = list(clips)
        self._live_done = set()
        self._live_polls = 0
        self._start_tries = 1
        self._start_at = self._clock()
        self._phase = "starting"
        self._adapter.start(list(clips))

    def _ran_unseen(self) -> bool:
        """Busy never seen: did the stage run between two polls anyway (or have nothing to do)?"""
        adapter = self._adapter
        if self._stage_id == "scenecut":
            return bool(adapter.clips())
        if self._stage_id == "final":
            return not self._problem(adapter)
        if not self._in_hand:
            return False
        res = adapter.results(list(self._in_hand)) or {}
        return all(self._parse(res.get(c))[0] == "done" for c in self._in_hand)

    def _harvest(self) -> None:
        """The stage has gone idle: write down what came of it and go on."""
        self._touched = True
        self._phase = None
        self._live_done = set()
        if self._stage_id == "scenecut":
            self._harvest_scenecut()
        elif self._stage_id == "final":
            self._harvest_final()
        else:
            self._harvest_clips()

    def _harvest_clips(self) -> None:
        j, adapter, stage_id, index = self._journal, self._adapter, self._stage_id, self._index
        name = self._name(stage_id, adapter)
        clips = list(self._in_hand)
        res = adapter.results(list(clips)) or {}
        failed: List[Tuple[str, str]] = []
        missing: List[str] = []
        for clip in clips:
            status, error = self._parse(res.get(clip))
            if status is None:
                missing.append(clip)
                continue
            j.mark_clip(stage_id, clip, status, error)
            if status == "failed":
                failed.append((clip, error))
        if self._stopping:
            j.finish_step(index)
            self._settle()
            return
        if failed and j.should_stop_after_failure():
            self._fail_attention(failed[0], name)
            return
        if self._pause_kind is not None:
            self._close_step()
            return
        if missing:
            if self._retries_used < self.RETRIES:
                self._retries_used += 1
                logger.info("Auto Convert: %s left %d clip(s) without output; trying them again.", name, len(missing))
                self._set(state="starting")
                self._launch(missing)
                return
            for clip in missing:
                j.mark_clip(stage_id, clip, "failed", "No output was made.")
            if j.should_stop_after_failure():
                self._fail_attention((missing[0], "No output was made."), name)
                return
        self._set(state="running")                 # a stage that ran between two polls never got there
        self._close_step()

    def _harvest_scenecut(self) -> None:
        j, adapter = self._journal, self._adapter
        name = self._name("scenecut", adapter)
        clips = [str(c) for c in (adapter.clips() or [])]
        if clips:
            try:
                j.set_clips(clips)
            except ValueError as e:
                self._attention(f"{name} made a different set of clips from this run's. {e}")
                return
            j.finish_step(self._index)
            if self._stopping or self._pause_kind is not None:
                self._settle()
            else:
                self._advance()
            return
        if self._stopping or self._pause_kind is not None:
            self._settle()
            return
        self._attention(f"{name} made no clips. {self._problem(adapter)}".strip())

    def _harvest_final(self) -> None:
        j, adapter = self._journal, self._adapter
        problem = self._problem(adapter)
        if not problem:
            j.finish_step(self._index)
        if self._stopping or self._pause_kind is not None:
            self._settle()
            return
        if problem:
            self._attention(f"{self._name('final', adapter)} didn't finish. {problem}")
            return
        self._advance()

    # ---- ways of stopping ----------------------------------------------------------------------------------------

    def _settle(self) -> None:
        """A pause or stop has taken effect."""
        self._touched = True
        self._phase = None
        self._offers = {}
        if self._stopping:
            self._set(state="stopped", reason="")
        else:
            self._journal.paused()
            self._set(state="paused", reason="Paused as you asked.")
        self._pause_kind = None
        self._stopping = False
        self._sleep()

    def _fail_attention(self, failure: Tuple[str, str], name: str) -> None:
        clip, error = failure
        self._attention(f"{clip} failed in {name}: {error or 'no reason given'}")

    def _attention(self, reason: str) -> None:
        self._touched = True
        self._phase = None
        self._offers = {}
        self._pause_kind = None
        self._stopping = False
        j = self._journal
        if j is not None:
            try:
                if j.state in ("ready", "running", "pausing"):
                    j.paused()                     # the run file doesn't claim to be running
            except Exception:
                logger.exception("Auto Convert: could not mark the run paused")
        self._set(state="attention", reason=reason)
        logger.warning("Auto Convert needs attention: %s", reason)
        self._signals.append(("attention", (reason,)))
        self._sleep()

    def _finish(self) -> None:
        self._touched = True
        self._phase = None
        self._journal.finished()
        self._set(state="finished", stage="", reason="")
        self._signals.append(("finished", ()))
        self._sleep()

    # ---- helpers -------------------------------------------------------------------------------------------------

    def _reset_step(self) -> None:
        self._phase = None
        self._pause_kind = None
        self._stopping = False
        self._in_hand = []
        self._offers = {}
        self._left = set()

    @staticmethod
    def _name(stage_id: str, adapter: Optional[StageAdapter]) -> str:
        name = getattr(adapter, "name", "") if adapter is not None else ""
        return name or STAGE_NAMES.get(stage_id, stage_id)

    @staticmethod
    def _problem(adapter: Optional[StageAdapter]) -> str:
        fn = getattr(adapter, "problem", None)
        return str(fn() or "").strip() if callable(fn) else ""

    @staticmethod
    def _parse(got: Any) -> Tuple[Optional[str], str]:
        """(status, error) from one results() entry; (None, "") when it says nothing usable."""
        if not isinstance(got, (tuple, list)) or not got:
            return None, ""
        status = got[0]
        if status not in ("done", "failed", "skipped"):
            logger.warning("Auto Convert: a stage reported %r; read as no result", got)
            return None, ""
        error = str(got[1]) if len(got) > 1 and got[1] else ""
        return status, error
