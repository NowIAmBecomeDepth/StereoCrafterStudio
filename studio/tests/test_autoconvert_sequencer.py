"""Auto Convert's sequencer (studio/autoconvert/sequencer.py) driven through scripted fake stages: a whole run in
both orders, Scene Cut's re-plan (and making nothing), a refused start retried once then stopped for the user, a
stage that finishes between two polls, failed clips skipped or stopping the run, clips left without output tried
once more, a soft pause resumed by a new sequencer on the reloaded run file, pause-now and stop, a stage already
busy, a missing stage, a stage that raises, keep-awake kept balanced, and no change signal from a quiet poll.
No real stage, no GPU; every run lives in a temp folder."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402

from studio.autoconvert.journal import Journal  # noqa: E402
from studio.autoconvert.plan import STAGES, Options  # noqa: E402
from studio.autoconvert.sequencer import ACTIVE, Sequencer, StageAdapter  # noqa: E402

FIVE = ["s01", "s02", "s03", "s04", "s05"]
NAMES = {"scenecut": "Scene Cut", "depthcrafter": "DepthCrafter", "prepare": "Prepare",
         "splatting": "Splatting", "inpainting": "Inpainting", "merging": "Merging", "final": "Final Join"}

_app = QCoreApplication.instance() or QCoreApplication([])


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class FakeAdapter(StageAdapter):
    """A scripted stage. `busy_ticks`: how many is_busy() calls answer True after a start; `refuse`: how many
    starts are quietly refused; `fail`: {clip: why}; `unreported`: {clip: how many runs leave it out};
    `instant`: finishes inside start() (busy never seen); `made`: the clips a scenecut run makes."""

    def __init__(self, stage: str, log: List[Tuple[str, List[str]]], *, busy_ticks: int = 2, refuse: int = 0,
                 refuse_problem: str = "", fail: Optional[Dict[str, str]] = None,
                 unreported: Optional[Dict[str, int]] = None, instant: bool = False,
                 made: Sequence[str] = (), made_before: Sequence[str] = (), stage_problem: str = "",
                 busy_always: bool = False, raise_on: str = ""):
        self.stage = stage
        self.name = NAMES[stage]
        self.log = log
        self.busy_ticks = busy_ticks
        self.refuse = refuse
        self.refuse_problem = refuse_problem
        self.fail = dict(fail or {})
        self.unreported = dict(unreported or {})
        self.instant = instant
        self.made = list(made)
        self._made = list(made_before)
        self.stage_problem = stage_problem
        self.busy_always = busy_always
        self.raise_on = raise_on
        self.calls: List[List[str]] = []
        self.soft_stops = 0
        self.hard_stops = 0
        self.outcome: Dict[str, Tuple[str, str]] = {}
        self._problem = ""
        self._busy_left = 0
        self._running: Optional[List[str]] = None
        self._stop_kind = ""

    # -- StageAdapter
    def start(self, clips):
        if self.raise_on == "start":
            raise RuntimeError("boom")
        self.calls.append(list(clips))
        self.log.append((self.stage, list(clips)))
        if self.refuse > 0:
            self.refuse -= 1
            self._problem = self.refuse_problem
            return
        self._problem = ""
        self._running = list(clips)
        self._stop_kind = ""
        if self.instant:
            self._end()
        else:
            self._busy_left = self.busy_ticks

    def is_busy(self):
        if self.raise_on == "busy" and self._running is not None:
            raise RuntimeError("busy broke")
        if self.busy_always:
            return True
        if self._busy_left > 0:
            self._busy_left -= 1
            return True
        if self._running is not None:
            self._end()
        return False

    def stop_soft(self):
        self.soft_stops += 1
        self._stop_kind = "soft"
        self._busy_left = min(self._busy_left, 1)

    def stop_now(self):
        self.hard_stops += 1
        self._stop_kind = "now"
        self._busy_left = min(self._busy_left, 1)

    def results(self, clips):
        return {c: self.outcome[c] for c in clips if c in self.outcome}

    def clips(self):
        return list(self._made)

    def problem(self):
        return self._problem or self.stage_problem

    # -- the script
    def _end(self):
        clips, self._running = self._running or [], None
        if self.stage == "scenecut":
            if self._stop_kind != "now":
                self._made = list(self.made)
            return
        if self._stop_kind == "now":
            return
        if self._stop_kind == "soft":
            clips = clips[:1]                      # the clip in hand
        for c in clips:
            if self.unreported.get(c, 0) > 0:
                self.unreported[c] -= 1
                continue
            self.outcome[c] = ("failed", self.fail[c]) if c in self.fail else ("done", "")


class SequencerTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="autoconvert-seq-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.project = os.path.join(self.tmp, "Movie")
        self.log: List[Tuple[str, List[str]]] = []
        self.awake: List[bool] = []
        self.clock = Clock()

    def journal(self, **kw) -> Journal:
        kw.setdefault("source", os.path.join(self.tmp, "movie.mkv"))
        kw.setdefault("project_dir", self.project)
        return Journal.create(Options(**kw))

    def adapters(self, skip: Sequence[str] = (), **per_stage) -> Dict[str, FakeAdapter]:
        out = {}
        for stage in STAGES:
            if stage in skip:
                continue
            kw = dict(per_stage.get(stage, {}))
            if stage == "scenecut":
                kw.setdefault("made", FIVE)
            out[stage] = FakeAdapter(stage, self.log, **kw)
        return out

    def sequencer(self, adapters) -> Sequencer:
        seq = Sequencer(adapters, keep_awake=self.awake.append, clock=self.clock)
        self.addCleanup(seq.deleteLater)
        self.changes = 0
        self.attentions: List[str] = []
        self.finishes = 0
        seq.changed.connect(self._on_changed)
        seq.attention.connect(self.attentions.append)
        seq.finished.connect(self._on_finished)
        return seq

    def _on_changed(self):
        self.changes += 1

    def _on_finished(self):
        self.finishes += 1

    def drive(self, seq: Sequencer, limit: int = 1000, clock_step: float = 0.0) -> None:
        """Ticks until the sequencer stops driving; fails past `limit` ticks. Nobody answers a failed scene's
        offer: its two minutes go by."""
        for _ in range(limit):
            if seq.offer_waits:
                self.clock.t += seq.OFFER_S
            if seq.state not in ACTIVE:
                return
            self.clock.t += clock_step
            seq.tick()
        self.fail(f"Sequencer still {seq.state} after {limit} ticks")

    def tick_until(self, seq: Sequencer, cond, limit: int = 200) -> None:
        for _ in range(limit):
            if cond():
                return
            seq.tick()
        self.fail("condition not reached")

    def assertBalanced(self):
        self.assertTrue(self.awake, "keep_awake never called")
        for i, on in enumerate(self.awake):
            self.assertEqual(on, i % 2 == 0, f"keep_awake calls not alternating: {self.awake}")
        self.assertFalse(self.awake[-1])


class FullRunTest(SequencerTestBase):
    def test_per_stage_runs_to_the_end(self):
        j = self.journal()
        seq = self.sequencer(self.adapters())
        seq.begin(j)
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        self.assertEqual(seq.stage, "")
        self.assertEqual(j.state, "finished")
        expected = [("scenecut", [])] + [(s, FIVE) for s in STAGES[1:-1]] + [("final", [])]
        self.assertEqual(self.log, expected)
        self.assertEqual(seq.summary["clips_finished"], 5)
        self.assertEqual(self.finishes, 1)
        self.assertFalse(seq.is_busy())
        self.assertEqual(self.awake, [True, False])

    def test_groups_of_two_over_five_clips(self):
        j = self.journal(order="groups", group_size=2)
        seq = self.sequencer(self.adapters())
        seq.begin(j)
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        expected = [("scenecut", [])]
        for group in (FIVE[0:2], FIVE[2:4], FIVE[4:]):
            expected += [(s, group) for s in STAGES[1:-1]]
        expected.append(("final", []))
        self.assertEqual(self.log, expected)
        self.assertBalanced()

    def test_runs_on_the_real_timer(self):
        old = Sequencer.POLL_MS
        Sequencer.POLL_MS = 5
        self.addCleanup(setattr, Sequencer, "POLL_MS", old)
        seq = self.sequencer(self.adapters())
        loop = QEventLoop()
        seq.finished.connect(loop.quit)
        seq.attention.connect(lambda _r: loop.quit())
        guard = QTimer()
        guard.setSingleShot(True)
        timed_out = []
        guard.timeout.connect(lambda: (timed_out.append(True), loop.quit()))
        guard.start(10000)
        seq.begin(self.journal())
        if seq.state in ACTIVE:
            loop.exec()
        guard.stop()
        self.assertFalse(timed_out, f"timed out in state {seq.state}")
        self.assertEqual(seq.state, "finished")
        self.assertEqual(len(self.log), 7)


class SceneCutTest(SequencerTestBase):
    def test_scenecut_clips_plan_the_run(self):
        j = self.journal()
        seq = self.sequencer(self.adapters())
        seq.begin(j)
        self.tick_until(seq, lambda: j.clips_known)
        self.assertEqual(j.clips, FIVE)
        self.assertEqual(len(j.steps()), 7)
        self.assertEqual(j.steps()[0]["status"], "done")

    def test_scenecut_making_nothing_needs_attention(self):
        j = self.journal()
        ad = self.adapters(scenecut={"made": [], "stage_problem": "The movie couldn't be read."})
        seq = self.sequencer(ad)
        seq.begin(j)
        self.drive(seq)
        self.assertEqual(seq.state, "attention")
        self.assertEqual(seq.reason, "Scene Cut made no clips. The movie couldn't be read.")
        self.assertEqual(self.attentions, [seq.reason])
        self.assertBalanced()

    def test_scenecut_already_made_the_same_clips_is_not_run_again(self):
        j = self.journal()
        j.begin_step(0)
        j.set_clips(FIVE)                          # crash before finish_step(0)
        ad = self.adapters(scenecut={"made_before": FIVE})
        seq = self.sequencer(ad)
        seq.begin(j)
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        self.assertEqual(ad["scenecut"].calls, [])


class StartTest(SequencerTestBase):
    def test_refused_start_is_retried_once_then_needs_attention(self):
        j = self.journal()
        ad = self.adapters(depthcrafter={"refuse": 2, "refuse_problem": "Another stage is running."})
        seq = self.sequencer(ad)
        seq.begin(j)
        self.tick_until(seq, lambda: len(ad["depthcrafter"].calls) == 1)
        for _ in range(5):                         # inside the timeout: just waits, never spins
            seq.tick()
        self.assertEqual(len(ad["depthcrafter"].calls), 1)
        self.assertEqual(seq.state, "starting")
        self.drive(seq, clock_step=31)
        self.assertEqual(seq.state, "attention")
        self.assertEqual(len(ad["depthcrafter"].calls), 2)
        self.assertEqual(seq.reason, "DepthCrafter didn't start. Another stage is running.")
        self.assertEqual(seq.stage, "DepthCrafter")
        self.assertEqual(j.state, "paused")
        self.assertEqual(self.awake, [True, False])
        seq.resume()
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        self.assertEqual(len(ad["depthcrafter"].calls), 3)
        self.assertBalanced()

    def test_refused_without_a_problem_points_to_the_page(self):
        ad = self.adapters(splatting={"refuse": 5})
        seq = self.sequencer(ad)
        seq.begin(self.journal())
        self.drive(seq, clock_step=31)
        self.assertEqual(seq.reason, "Splatting didn't start. Open its page to see why.")

    def test_instant_finish_with_every_clip_done_is_accepted(self):
        ad = self.adapters(prepare={"instant": True})
        seq = self.sequencer(ad)
        seq.begin(self.journal())
        self.tick_until(seq, lambda: ad["prepare"].calls)
        for _ in range(3):
            seq.tick()
        self.assertEqual(seq.state, "starting")
        self.drive(seq, clock_step=61)
        self.assertEqual(seq.state, "finished")
        self.assertEqual(ad["prepare"].calls, [FIVE])

    def test_stage_already_busy_needs_attention(self):
        ad = self.adapters(depthcrafter={"busy_always": True})
        seq = self.sequencer(ad)
        seq.begin(self.journal())
        self.drive(seq)
        self.assertEqual(seq.state, "attention")
        self.assertEqual(seq.reason, "DepthCrafter is already running. Wait for it or stop it, then Resume.")
        self.assertEqual(ad["depthcrafter"].calls, [])
        self.assertBalanced()

    def test_missing_adapter_needs_attention(self):
        seq = self.sequencer(self.adapters(skip=("prepare",)))
        seq.begin(self.journal())
        self.drive(seq)
        self.assertEqual(seq.state, "attention")
        self.assertEqual(seq.reason, "Auto Convert has no way to run Prepare yet.")
        self.assertBalanced()

    def test_a_raising_adapter_needs_attention_never_raises(self):
        ad = self.adapters(splatting={"raise_on": "start"})
        seq = self.sequencer(ad)
        seq.begin(self.journal())
        with self.assertLogs("studio.autoconvert.sequencer", "ERROR"):
            self.drive(seq)
        self.assertEqual(seq.state, "attention")
        self.assertEqual(seq.reason, "Something went wrong: boom")
        self.assertBalanced()

    def test_is_busy_raising_mid_run_needs_attention(self):
        ad = self.adapters(inpainting={"raise_on": "busy"})
        seq = self.sequencer(ad)
        seq.begin(self.journal())
        with self.assertLogs("studio.autoconvert.sequencer", "ERROR"):
            self.drive(seq)
        self.assertEqual(seq.state, "attention")
        self.assertEqual(seq.reason, "Something went wrong: busy broke")


class FailureTest(SequencerTestBase):
    def test_failed_clip_skipped_downstream(self):
        j = self.journal(on_fail="skip")
        ad = self.adapters(depthcrafter={"fail": {"s02": "out of memory"}})
        seq = self.sequencer(ad)
        seq.begin(j)
        self.drive(seq)
        self.assertTrue(seq.asking)                # asked before the join (user, 2026-12-27)
        self.assertEqual(ad["final"].calls, [])
        seq.keepIn2D()
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        rest = [c for c in FIVE if c != "s02"]
        for stage in STAGES[2:-1]:
            self.assertEqual(ad[stage].calls, [rest])
        self.assertEqual(j.clip_status("depthcrafter", "s02")["status"], "failed")
        self.assertEqual(j.clip_status("merging", "s02")["status"], "skipped")
        self.assertEqual(seq.summary["failed"], [{"clip": "s02", "stage": "depthcrafter", "error": "out of memory"}])
        self.assertEqual(self.attentions, ["1 scene couldn't be converted to 3D."])

    def test_failed_clip_stops_the_run_and_resume_goes_on(self):
        j = self.journal(on_fail="stop")
        ad = self.adapters(splatting={"fail": {"s04": "disk full"}})
        seq = self.sequencer(ad)
        seq.begin(j)
        self.drive(seq)
        self.assertEqual(seq.state, "attention")
        self.assertEqual(seq.reason, "s04 failed in Splatting: disk full")
        self.assertEqual(self.attentions, [seq.reason])
        self.assertEqual(ad["inpainting"].calls, [])
        seq.resume()
        self.drive(seq)
        self.assertTrue(seq.asking)
        seq.keepIn2D()
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        self.assertEqual(ad["splatting"].calls, [FIVE])
        self.assertEqual(ad["inpainting"].calls, [[c for c in FIVE if c != "s04"]])
        self.assertBalanced()

    def test_unreported_clips_get_one_more_go_then_fail(self):
        j = self.journal()
        ad = self.adapters(splatting={"unreported": {"s03": 99}}, inpainting={"unreported": {"s01": 1}})
        seq = self.sequencer(ad)
        seq.begin(j)
        self.drive(seq)
        seq.keepIn2D()
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        self.assertEqual(ad["splatting"].calls, [FIVE, ["s03"]])
        self.assertEqual(j.clip_status("splatting", "s03"),
                         {"status": "failed", "error": "No output was made.",
                          "finished": j.clip_status("splatting", "s03")["finished"]})
        self.assertEqual(ad["inpainting"].calls, [["s01", "s02", "s04", "s05"], ["s01"]])
        self.assertEqual(j.clip_status("inpainting", "s01")["status"], "done")
        self.assertEqual(j.clip_status("merging", "s03")["status"], "skipped")

    def test_unreported_clip_with_stop_on_fail_needs_attention(self):
        ad = self.adapters(merging={"unreported": {"s05": 99}})
        seq = self.sequencer(ad)
        seq.begin(self.journal(on_fail="stop"))
        self.drive(seq)
        self.assertEqual(seq.reason, "s05 failed in Merging: No output was made.")

    def test_final_join_problem_needs_attention(self):
        seq = self.sequencer(self.adapters(final={"stage_problem": "No space left on F:."}))
        seq.begin(self.journal())
        self.drive(seq)
        self.assertEqual(seq.state, "attention")
        self.assertEqual(seq.reason, "Final Join didn't finish. No space left on F:.")


class DoAgainTest(SequencerTestBase):
    """A failed scene offered for two minutes, then asked about before the join (user, 2026-12-27)."""

    def go(self, order="per_stage", **per_stage):
        self.j = self.journal(order=order, group_size=2)
        self.ad = self.adapters(**per_stage)
        seq = self.sequencer(self.ad)
        self.offered, self.wanted = [], []
        seq.offered.connect(self.offered.append)
        seq.redoWanted.connect(self.wanted.append)
        seq.begin(self.j)
        return seq

    def test_redo_in_time_runs_it_at_once(self):
        seq = self.go(splatting={"fail": {"s02": "out of memory"}})
        self.tick_until(seq, lambda: seq.offer_waits)
        self.assertEqual([(o["clip"], o["stage"], o["error"]) for o in seq.offers],
                         [("s02", "splatting", "out of memory")])
        self.assertEqual((self.offered, self.wanted, seq.is_busy()), (["s02"], [], True))
        self.ad["splatting"].fail.clear()
        seq.redoOffered()
        self.assertEqual([[f["clip"] for f in w] for w in self.wanted], [["s02"]])
        for _ in range(5):
            seq.tick()                             # its files are being put back: nothing starts
        self.assertEqual(self.ad["splatting"].calls, [FIVE])
        seq.runAgain({"s02": "splatting"})
        self.drive(seq)
        self.assertEqual((seq.state, seq.asking), ("finished", False))
        self.assertEqual(self.ad["splatting"].calls, [FIVE, ["s02"]])
        self.assertEqual(self.ad["inpainting"].calls, [FIVE])       # back in line with the others
        self.assertEqual(self.j.failed_clips(), [])
        self.assertBalanced()

    def test_redo_from_an_earlier_step(self):
        seq = self.go(merging={"fail": {"s02": "flat"}})
        self.tick_until(seq, lambda: seq.offer_waits)
        self.ad["merging"].fail.clear()
        seq.redoOffered()
        seq.runAgain({"s02": "depthcrafter"})
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        for stage in STAGES[1:-1]:
            self.assertEqual(self.ad[stage].calls, [FIVE, ["s02"]], stage)

    def test_shown_while_the_step_goes_on(self):
        seq = self.go(depthcrafter={"busy_ticks": 40})
        dc = self.ad["depthcrafter"]
        self.tick_until(seq, lambda: seq.stage == "DepthCrafter" and seq.state == "running")
        dc.outcome["s03"] = ("failed", "damaged")
        dc.fail["s03"] = "damaged"
        self.tick_until(seq, lambda: seq.offers)
        self.assertFalse(seq.offer_waits)
        seq.redoOffered()
        self.assertEqual((seq.offers, self.wanted, dc.soft_stops, dc.hard_stops), ([], [], 0, 0))
        self.tick_until(seq, lambda: self.wanted)
        self.assertEqual(self.offered, ["s03"])
        dc.fail.clear()
        seq.runAgain({"s03": "depthcrafter"})
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        self.assertEqual(dc.calls, [FIVE, ["s03"]])

    def test_no_answer_goes_on_after_two_minutes(self):
        seq = self.go(depthcrafter={"fail": {"s02": "x"}})
        self.tick_until(seq, lambda: seq.offer_waits)
        self.clock.t += 119
        seq.tick()
        self.assertTrue(seq.offer_waits)
        self.clock.t += 1
        self.tick_until(seq, lambda: seq.stage == "Prepare")
        self.assertEqual(seq.offers, [])
        self.drive(seq)
        self.assertTrue(seq.asking)
        self.assertEqual(self.offered, ["s02"])                      # offered once
        self.assertEqual(self.wanted, [])

    def test_failing_again_is_offered_again(self):
        seq = self.go(splatting={"fail": {"s02": "x"}})
        self.tick_until(seq, lambda: seq.offer_waits)
        seq.redoOffered()
        seq.runAgain({"s02": "splatting"})
        self.tick_until(seq, lambda: seq.offer_waits)
        self.assertEqual(self.offered, ["s02", "s02"])
        seq.leaveOffered()
        self.drive(seq)
        self.assertTrue(seq.asking)

    def test_files_not_put_back_goes_on(self):
        seq = self.go(splatting={"fail": {"s02": "x"}})
        self.tick_until(seq, lambda: seq.offer_waits)
        seq.redoOffered()
        self.clock.t += seq.PUT_BACK_S
        self.drive(seq)
        self.assertTrue(seq.asking)

    def test_pause_and_stop_while_it_is_offered(self):
        for how, state in (("pause", "paused"), ("stop", "stopped")):
            with self.subTest(how):
                self.project = os.path.join(self.tmp, how)
                seq = self.go(splatting={"fail": {"s02": "x"}})
                self.tick_until(seq, lambda: seq.offer_waits)
                getattr(seq, how)()
                self.assertEqual((seq.state, seq.offers), (state, []))
                seq.resume()
                self.drive(seq)
                self.assertTrue(seq.asking)

    def test_pause_after_redo_keeps_the_redo(self):
        seq = self.go(splatting={"fail": {"s02": "x"}})
        self.tick_until(seq, lambda: seq.offer_waits)
        self.ad["splatting"].fail.clear()
        seq.redoOffered()
        seq.pause()
        self.assertEqual(seq.state, "pausing")
        seq.runAgain({"s02": "splatting"})
        self.assertEqual(seq.state, "paused")
        seq.resume()
        self.drive(seq)
        self.assertEqual(seq.state, "finished")

    def test_asked_before_the_join_after_a_restart_too(self):
        for order in ("per_stage", "groups"):
            with self.subTest(order):
                self.project = os.path.join(self.tmp, order)
                seq = self.go(order, splatting={"fail": {"s02": "x", "s05": "y"}})
                self.drive(seq)
                self.assertEqual((seq.state, seq.asking, self.ad["final"].calls), ("attention", True, []))
                self.assertEqual(seq.reason, "2 scenes couldn't be converted to 3D.")
                # Studio closed and opened: asked again
                j = Journal.load(self.project)
                ad = self.adapters()
                seq = self.sequencer(ad)
                seq.begin(j)
                self.assertTrue(seq.asking)
                seq.resume()                       # not a way round the question
                self.assertTrue(seq.asking)
                seq.runAgain({"s02": "splatting", "s05": "splatting"})
                self.assertFalse(seq.asking)
                self.drive(seq)
                self.assertEqual((seq.state, len(ad["final"].calls)), ("finished", 1))
                self.assertEqual(sorted(sum(ad["splatting"].calls, [])), ["s02", "s05"])
                self.assertEqual(ad["depthcrafter"].calls, [])
                self.assertEqual(j.summary()["clips_finished"], 5)


class PauseTest(SequencerTestBase):
    def test_soft_pause_then_resume_after_a_restart(self):
        j = self.journal()
        ad = self.adapters(depthcrafter={"busy_ticks": 5})
        seq = self.sequencer(ad)
        seq.begin(j)
        self.tick_until(seq, lambda: seq.state == "running" and seq.stage == "DepthCrafter")
        seq.pause()
        self.assertEqual(seq.state, "pausing")
        self.assertEqual(j.state, "pausing")
        self.assertEqual(ad["depthcrafter"].soft_stops, 1)
        self.assertEqual(ad["depthcrafter"].hard_stops, 0)
        self.drive(seq)
        self.assertEqual(seq.state, "paused")
        self.assertEqual(j.state, "paused")
        dc_step = j.next_step()
        self.assertEqual(dc_step["stage"], "depthcrafter")
        self.assertEqual(j.todo(dc_step), FIVE[1:])
        self.assertEqual(self.awake, [True, False])

        # The app is closed and opened again: a new journal from disk, new stages, a new sequencer.
        back = Journal.load(self.project)
        self.assertEqual(back.state, "paused")
        first_log = list(self.log)
        self.log.clear()
        ad2 = self.adapters()
        seq2 = self.sequencer(ad2)
        seq2.begin(back)
        self.drive(seq2)
        self.assertEqual(seq2.state, "finished")
        self.assertEqual(ad2["scenecut"].calls, [])
        self.assertEqual(ad2["depthcrafter"].calls, [FIVE[1:]])
        self.assertEqual(first_log, [("scenecut", []), ("depthcrafter", FIVE)])
        self.assertEqual(back.summary()["clips_finished"], 5)
        self.assertEqual(self.awake, [True, False, True, False])

    def test_pause_now_stops_at_once(self):
        j = self.journal()
        ad = self.adapters(splatting={"busy_ticks": 5})
        seq = self.sequencer(ad)
        seq.begin(j)
        self.tick_until(seq, lambda: seq.state == "running" and seq.stage == "Splatting")
        seq.pauseNow()
        self.assertEqual(ad["splatting"].hard_stops, 1)
        self.assertEqual(ad["splatting"].soft_stops, 0)
        self.drive(seq)
        self.assertEqual(seq.state, "paused")
        self.assertEqual(j.todo(j.next_step()), FIVE)
        seq.resume()
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        self.assertEqual(ad["splatting"].calls, [FIVE, FIVE])
        self.assertBalanced()

    def test_soft_pause_made_stronger(self):
        ad = self.adapters(depthcrafter={"busy_ticks": 5})
        seq = self.sequencer(ad)
        seq.begin(self.journal())
        self.tick_until(seq, lambda: seq.state == "running" and seq.stage == "DepthCrafter")
        seq.pause()
        seq.pauseNow()
        self.assertEqual((ad["depthcrafter"].soft_stops, ad["depthcrafter"].hard_stops), (1, 1))
        self.drive(seq)
        self.assertEqual(seq.state, "paused")

    def test_stop_ends_stopped_and_can_resume(self):
        j = self.journal()
        ad = self.adapters(inpainting={"busy_ticks": 5})
        seq = self.sequencer(ad)
        seq.begin(j)
        self.tick_until(seq, lambda: seq.state == "running" and seq.stage == "Inpainting")
        seq.stop()
        self.assertEqual(ad["inpainting"].hard_stops, 1)
        self.assertEqual(j.state, "stopped")
        self.drive(seq)
        self.assertEqual(seq.state, "stopped")
        self.assertEqual(seq.reason, "")
        self.assertEqual(Journal.load(self.project).state, "stopped")
        seq.resume()
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        self.assertBalanced()

    def test_stop_while_paused_and_begin_on_a_stopped_run(self):
        j = self.journal()
        ad = self.adapters(depthcrafter={"busy_ticks": 5})
        seq = self.sequencer(ad)
        seq.begin(j)
        self.tick_until(seq, lambda: seq.state == "running" and seq.stage == "DepthCrafter")
        seq.pause()
        self.drive(seq)
        seq.stop()
        self.assertEqual(seq.state, "stopped")
        self.assertEqual(j.state, "stopped")
        seq2 = self.sequencer(self.adapters())
        seq2.begin(Journal.load(self.project))
        self.drive(seq2)
        self.assertEqual(seq2.state, "finished")
        self.assertBalanced()

    def test_pause_before_the_stage_rises(self):
        j = self.journal()
        ad = self.adapters(depthcrafter={"refuse": 1})
        seq = self.sequencer(ad)
        seq.begin(j)
        self.tick_until(seq, lambda: ad["depthcrafter"].calls)
        seq.pause()
        self.assertEqual(ad["depthcrafter"].soft_stops, 0)     # nothing running to stop
        seq.tick()
        self.assertEqual(seq.state, "paused")
        self.assertEqual(j.todo(j.next_step()), FIVE)

    def test_buttons_out_of_turn_do_nothing(self):
        seq = self.sequencer(self.adapters())
        seq.pause()
        seq.pauseNow()
        seq.resume()
        seq.stop()
        seq.tick()
        self.assertEqual(seq.state, "idle")
        self.assertEqual(self.changes, 0)
        self.assertEqual(self.awake, [])


class QuietTest(SequencerTestBase):
    def test_no_change_signal_from_quiet_polls(self):
        ad = self.adapters(depthcrafter={"busy_ticks": 40})
        seq = self.sequencer(ad)
        seq.begin(self.journal())
        self.tick_until(seq, lambda: seq.state == "running" and seq.stage == "DepthCrafter")
        before = self.changes
        summary = seq.summary
        for _ in range(20):
            seq.tick()
        self.assertEqual(self.changes, before)
        self.assertEqual(seq.summary, summary)
        self.assertEqual(seq.state, "running")

    def test_no_change_signal_while_waiting_to_start(self):
        ad = self.adapters(depthcrafter={"refuse": 9})
        seq = self.sequencer(ad)
        seq.begin(self.journal())
        self.tick_until(seq, lambda: ad["depthcrafter"].calls)
        before = self.changes
        for _ in range(20):
            seq.tick()
        self.assertEqual(self.changes, before)


class LiveTest(SequencerTestBase):
    """While a stage works the page follows it clip by clip (user, 2026-11-16: "says scene 1 of x the whole
    time"): live() has the clips whose output is there already; the run file still waits for the stage's end."""

    def test_finished_clips_seen_before_the_stage_ends(self):
        ads = self.adapters(depthcrafter={"busy_ticks": 10 ** 6})
        j = self.journal()
        seq = self.sequencer(ads)
        seq.begin(j)
        self.tick_until(seq, lambda: seq.live().get("stage") == "depthcrafter" and seq.state == "running")
        self.assertEqual(seq.live()["done"], set())
        ads["depthcrafter"].outcome[FIVE[0]] = ("done", "")
        ads["depthcrafter"].outcome[FIVE[1]] = ("failed", "no")         # only "done" counts early
        before = self.changes
        for _ in range(Sequencer.LIVE_EVERY):
            seq.tick()
        self.assertEqual(seq.live()["done"], {FIVE[0]})
        self.assertGreater(self.changes, before)                        # the page hears of it
        self.assertEqual(j.clip_status("depthcrafter", FIVE[0])["status"], "pending")   # the record waits
        self.assertEqual(seq.live()["clips"], FIVE)
        ads["depthcrafter"]._busy_left = 0
        self.tick_until(seq, lambda: seq.live().get("stage") != "depthcrafter")
        self.assertEqual(j.clip_status("depthcrafter", FIVE[0])["status"], "done")


if __name__ == "__main__":
    unittest.main()
