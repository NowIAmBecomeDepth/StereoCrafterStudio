"""Auto Convert's page side (studio/autoconvert/controller.py): options saved and read back by a second
controller, junk repaired, the checklist worked out on a worker thread (rows, ready, a second Check while
one runs ignored, a check that raises said in a message), the Fix buttons' signals, Start refused until
ready, a whole fake run to "finished" with the view on progress, a paused run offered for resume by a new
controller, and Start over renaming the run file, never deleting it. Fake stages and a fake preflight;
every file in a temp folder, the real last_jobs.json untouched."""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Dict, List, Tuple

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
import studio.settings_store as ss  # noqa: E402
import core.ui.job_handoff as jh  # noqa: E402
from PySide6.QtCore import QCoreApplication  # noqa: E402

from studio.autoconvert import journal as J  # noqa: E402
from studio.autoconvert.controller import AutoConvert  # noqa: E402
from studio.autoconvert.plan import STAGES, Options  # noqa: E402
from studio.autoconvert.preflight import Check  # noqa: E402
from studio.autoconvert.sequencer import Sequencer, StageAdapter  # noqa: E402

_app = QCoreApplication.instance() or QCoreApplication([])
_REAL_RECORD = REPO / "last_jobs.json"
_RECORD_HASH = None


def _hash(p: Path):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def setUpModule():
    global _RECORD_HASH
    _RECORD_HASH = _hash(_REAL_RECORD)


def tearDownModule():
    assert _hash(_REAL_RECORD) == _RECORD_HASH, "the real last_jobs.json changed"


def wait_for(pred, timeout=5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if pred():
            return True
        time.sleep(0.005)
    QCoreApplication.processEvents()
    return pred()


class FakeStage(StageAdapter):
    """Busy for one poll after a start, then every clip done; Scene Cut makes CLIPS."""
    CLIPS = ["c01", "c02", "c03"]

    def __init__(self, stage: str, log: List[Tuple[str, List[str]]]):
        self.stage = stage
        self.log = log
        self.ticks = 0
        self.ran = False

    def start(self, clips):
        self.log.append((self.stage, list(clips)))
        self.ticks = 1
        self.ran = True

    def is_busy(self):
        if self.ticks > 0:
            self.ticks -= 1
            return True
        return False

    def stop_soft(self):
        pass

    def stop_now(self):
        self.ticks = 0

    def results(self, clips):
        return {c: ("done", "") for c in clips}

    def clips(self):
        return list(self.CLIPS) if self.stage == "scenecut" and self.ran else []


def good_rows(source, project_dir, options, busy_fn=None):
    return [Check("tools", "FFmpeg and graphics driver", "ok", "Ready."),
            Check("hdr", "Colour", "warn", "This video is tagged HDR."),
            Check("disk", "Disk space", "ok", "Needs about 191 GB, 2.0 TB free on F:."),
            Check("machine", "Graphics card", "ok" if not busy_fn() else "fail", busy_fn() or "Free.")]


def bad_rows(source, project_dir, options, busy_fn=None):
    return [Check("tools", "FFmpeg and graphics driver", "ok", "Ready."),
            Check("models:svd", "SVD (Inpainting)", "fail", "Missing.", "download:svd")]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="autoconvert-ctl-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        old_dir, old_rec = ss.CONFIG_DIR, jh._RECORD_PATH
        ss.CONFIG_DIR = Path(self.tmp) / "config"
        jh._RECORD_PATH = os.path.join(self.tmp, "last_jobs.json")
        self.addCleanup(setattr, ss, "CONFIG_DIR", old_dir)
        self.addCleanup(setattr, jh, "_RECORD_PATH", old_rec)
        self.project = os.path.join(self.tmp, "Movie Project")
        self.source = os.path.join(self.tmp, "movie.mkv")
        Path(self.source).write_bytes(b"not really a movie")
        self.log: List[Tuple[str, List[str]]] = []
        self.made: List[AutoConvert] = []

    def make(self, preflight_run=good_rows, busy="", adapters=True, **more) -> AutoConvert:
        stages = {s: FakeStage(s, self.log) for s in STAGES} if adapters else {}
        seq = Sequencer(stages, keep_awake=lambda on: None)
        # the movie's shapes: no ffmpeg pass over the fake movie (ShapesTest gives its own)
        more.setdefault("shapes_fn", lambda src, auto_crop=True, abort=None: {"shapes": ["16:9"]})
        more.setdefault("auto_crop_fn", lambda: True)
        ac = AutoConvert(stages, busy_fn=lambda: busy, preflight_run=preflight_run, sequencer=seq, **more)
        self.made.append(ac)
        self.messages: List[Tuple[str, str, str]] = []
        ac.message.connect(lambda k, t, x: self.messages.append((k, t, x)))
        return ac

    def fill(self, ac: AutoConvert) -> None:
        ac.setOption("source", self.source)
        ac.setOption("project_dir", self.project)
        self.assertTrue(wait_for(lambda: ac.property("shapesState") != "looking"), "the shapes never came back")

    @property
    def run_dir(self) -> str:
        """The run's own folder: the movie's, inside the Output folder (user, 2026-12-19)."""
        return os.path.join(self.project, "movie").replace("\\", "/")

    def check(self, ac: AutoConvert) -> None:
        ac.runChecks()
        self.assertTrue(wait_for(lambda: not ac.property("checking")), "the checks never came back")

    def drive(self, ac: AutoConvert, until, limit=200) -> None:
        for _ in range(limit):
            if until():
                return
            ac.sequencer.tick()
        self.fail(f"the run never got there (state {ac.property('state')}, reason {ac.property('reason')!r})")


class OptionsTest(Base):
    def test_round_trip_and_persistence(self):
        ac = self.make()
        self.fill(ac)
        ac.setOption("strength_mode", "fixed")
        ac.setOption("disparity", "35")            # typed in a text box
        ac.setOption("order", "groups")
        ac.setOption("group_size", 7)
        ac.setOption("keep_intermediates", False)
        ac.setOption("output_format", "Half SBS (Left-Right)")
        o = ac.property("options")
        self.assertEqual((o["strength_mode"], o["disparity"], o["order"], o["group_size"]), ("fixed", 35.0, "groups", 7))
        self.assertEqual(ac.property("optionProblems"), [])
        self.assertEqual(ac.store.value("disparity"), 35.0)
        again = self.make()
        o2 = again.property("options")
        self.assertEqual(o2, o)
        self.assertEqual(o2["source"], self.source)
        self.assertEqual(o2["project_dir"], self.project)

    def test_junk_repaired(self):
        ac = self.make()
        rejected = []
        ac.fieldRejected.connect(rejected.append)
        ac.setOption("order", "banana")
        ac.setOption("group_size", 0)
        ac.setOption("convergence", 7.5)
        ac.setOption("disparity", "lots")
        ac.setOption("no_such_option", 1)          # ignored, no error
        o = ac.property("options")
        self.assertEqual((o["order"], o["group_size"], o["convergence"], o["disparity"]), ("per_stage", 20, 0.5, 30.0))
        self.assertEqual(sorted(rejected), ["convergence", "disparity", "group_size", "order"])
        self.assertEqual(self.messages, [])
        self.assertIn("Choose the movie to convert.", ac.property("optionProblems"))

    def test_store_write_goes_through_set_option(self):
        ac = self.make()
        ac.store.setProperty("auto_max", "45")      # what a QML box's write looks like here
        ac.store.valueChanged.emit("auto_max", "45")
        self.assertEqual(ac.property("options")["auto_max"], 45.0)
        ac.store.valueChanged.emit("auto_max", "90")    # past plan.MAX_DISPARITY: held to 50 (user, 2026-11-16)
        self.assertEqual(ac.property("options")["auto_max"], 50.0)


class ChecksTest(Base):
    def test_rows_ready_and_disk_text(self):
        ac = self.make()
        self.fill(ac)
        self.assertFalse(ac.property("ready"))
        self.assertEqual(ac.property("diskText"), "")
        self.check(ac)
        rows = ac.property("checks")
        self.assertEqual([r["state"] for r in rows], ["ok", "warn", "ok", "ok"])
        self.assertEqual(set(rows[0]), {"id", "title", "state", "detail", "fix"})
        self.assertTrue(ac.property("ready"))
        self.assertEqual(ac.property("diskText"), "Needs about 191 GB")
        ac.setOption("keep_intermediates", False)   # other options: those rows no longer hold
        self.assertEqual(ac.property("checks"), [])
        self.assertFalse(ac.property("ready"))

    def test_disk_figure_before_convert(self):
        # the test movie run (2026-11-19): no figure on the setup page until Convert ran the checks
        probe = {"width": 1920, "height": 800, "frames": 1926, "fps": 24.0, "duration": 80.3}
        ac = self.make(probe_fn=lambda src: dict(probe))
        self.fill(ac)
        self.assertTrue(wait_for(lambda: ac.property("diskText") != ""), "no disk figure from the movie")
        self.assertEqual(ac.property("checks"), [])          # nothing was checked: worked out from the movie
        first = ac.property("diskText")
        self.assertRegex(first, r"^Needs about [\d.,]+ ?[KMGT]?B$")
        ac.setOption("keep_intermediates", not ac.property("options")["keep_intermediates"])
        self.assertNotEqual(ac.property("diskText"), first)  # the options it depends on move it
        self.check(ac)                                        # once checked, the checks' own figure
        self.assertEqual(ac.property("diskText"), "Needs about 191 GB")

    def test_busy_name_reaches_the_machine_row(self):
        ac = self.make(busy="Splatting")
        self.fill(ac)
        self.check(ac)
        self.assertEqual(ac.property("checks")[-1]["detail"], "Splatting")
        self.assertFalse(ac.property("ready"))

    def test_second_check_while_checking_ignored(self):
        gate = threading.Event()
        calls = []

        def slow(source, project_dir, options, busy_fn=None):
            calls.append(1)
            gate.wait(5)
            return good_rows(source, project_dir, options, busy_fn)

        ac = self.make(preflight_run=slow)
        self.fill(ac)
        ac.runChecks()
        self.assertTrue(ac.property("checking"))
        ac.runChecks()
        ac.runChecks()
        gate.set()
        self.assertTrue(wait_for(lambda: not ac.property("checking")))
        self.assertEqual(len(calls), 1)
        self.assertTrue(ac.property("ready"))

    def test_raising_preflight_said_in_a_message(self):
        def broken(*a, **k):
            raise RuntimeError("ffprobe fell over")

        ac = self.make(preflight_run=broken)
        self.fill(ac)
        self.check(ac)
        self.assertFalse(ac.property("checking"))
        self.assertFalse(ac.property("ready"))
        self.assertEqual(len(self.messages), 1)
        self.assertEqual(self.messages[0][0], "error")
        self.assertIn("ffprobe fell over", self.messages[0][2])

    def test_fix_signals(self):
        ac = self.make()
        models, folders = [], []
        ac.openModels.connect(models.append)
        ac.chooseFolder.connect(lambda: folders.append(1))
        ac.fix("download:svd")
        ac.fix("open_models")
        ac.fix("choose_folder")
        ac.fix("")
        ac.fix("nonsense")
        self.assertEqual(models, ["svd", ""])
        self.assertEqual(folders, [1])
        self.assertEqual(self.messages, [])


class RunTest(Base):
    def test_start_refused_when_not_ready(self):
        ac = self.make(preflight_run=bad_rows)
        self.fill(ac)
        self.assertFalse(ac.startRun())                 # not checked yet
        self.check(ac)
        self.assertFalse(ac.property("ready"))
        self.assertFalse(ac.startRun())
        self.assertFalse(J.Journal.exists(self.project))
        self.assertEqual(ac.property("view"), "setup")
        self.assertTrue(all(m[0] == "warning" for m in self.messages) and self.messages)

    def test_full_fake_run_to_finished(self):
        ac = self.make()
        self.fill(ac)
        finished = []
        ac.finished.connect(lambda: finished.append(1))
        views = []
        ac.viewChanged.connect(lambda: views.append(ac.property("view")))
        ac.setView("checklist")
        self.check(ac)
        self.assertTrue(ac.startRun())
        self.assertEqual(ac.property("view"), "progress")
        self.assertTrue(ac.property("busy"))
        self.drive(ac, lambda: ac.property("state") == "finished")
        self.assertEqual(finished, [1])
        self.assertFalse(ac.property("busy"))
        self.assertEqual(ac.property("view"), "progress")
        s = ac.property("summary")
        self.assertEqual((s["clips_finished"], s["clips_total"]), (3, 3))
        self.assertEqual([stage for stage, _c in self.log], list(STAGES))
        self.assertEqual(views[:2], ["checklist", "progress"])
        self.assertTrue(ac.property("canResume"))             # the run file stays
        self.assertEqual(ac.property("resumeSummary")["state"], "finished")
        ac.dismiss()
        self.assertEqual(ac.property("view"), "setup")

    def test_another_movie_never_reopens_the_last_finished_run(self):
        """User, 2026-11-16: Start on a different movie went straight to the last movie's finished screen --
        Cinema mode's project folder had stayed the last movie's, and its finished run was carried on."""
        ac = self.make()
        ac.setOption("source", self.source)              # Cinema mode: no folder picked, "<name> 3D" beside it
        self.assertTrue(wait_for(lambda: ac.property("shapesState") != "looking"))
        first = ac.property("options")["project_dir"]
        self.check(ac)
        self.assertTrue(ac.startRun())
        self.drive(ac, lambda: ac.property("state") == "finished")
        ac.dismiss()
        other = os.path.join(self.tmp, "other movie.mkv")
        Path(other).write_bytes(b"not really a movie either")
        ac.setOption("source", other)
        self.assertTrue(wait_for(lambda: ac.property("shapesState") != "looking"))
        self.assertNotEqual(ac.property("options")["project_dir"], first)
        self.assertTrue(ac.property("options")["project_dir"].endswith("other movie 3D"))
        self.assertFalse(ac.property("canResume"))
        self.check(ac)
        self.assertTrue(ac.startRun())
        self.assertNotEqual(ac.property("state"), "finished")
        self.assertEqual(ac.property("summary")["clips_finished"], 0)

    def test_hand_picked_folder_holding_another_movies_run(self):
        """An Output folder picked by hand stays; each movie runs in a folder of its own inside it (user,
        2026-12-19), so another movie never meets this one's run -- and a movie's folder holding another movie's run
        is never carried on as this one."""
        ac = self.make()
        self.fill(ac)
        self.check(ac)
        self.assertTrue(ac.startRun())
        self.drive(ac, lambda: ac.property("state") == "finished")
        self.assertTrue(J.Journal.exists(self.run_dir))
        self.assertFalse(J.Journal.exists(self.project), "nothing straight in the Output folder")
        ac.dismiss()
        other = os.path.join(self.tmp, "other movie.mkv")
        Path(other).write_bytes(b"not really a movie either")
        ac.setOption("source", other)
        self.assertTrue(wait_for(lambda: ac.property("shapesState") != "looking"))
        self.assertEqual(ac.property("options")["project_dir"], self.project)   # picked by hand: kept
        self.assertFalse(ac.property("canResume"))
        self.check(ac)
        self.assertTrue(ac.startRun())                     # its own folder, beside the first movie's
        self.drive(ac, lambda: ac.property("state") == "finished")
        self.assertTrue(J.Journal.exists(os.path.join(self.project, "other movie")))
        self.assertEqual(J.Journal.load(self.run_dir).options.source.replace("\\", "/"),
                         self.source.replace("\\", "/"), "the first movie's run untouched")
        ac.dismiss()
        # the movie's own folder holding another movie's run (moved there by hand): refused
        shutil.rmtree(os.path.join(self.project, "other movie"))
        shutil.copytree(self.run_dir, os.path.join(self.project, "other movie"))
        ac.setOption("project_dir", self.project)
        self.check(ac)
        self.assertFalse(ac.startRun())
        self.assertIn("another movie's", self.messages[-1][1])
        self.assertEqual(ac.property("view"), "setup")

    def test_no_adapters_stops_with_the_sequencer_reason(self):
        ac = self.make(adapters=False)
        self.fill(ac)
        said = []
        ac.attention.connect(said.append)
        self.check(ac)
        self.assertTrue(ac.startRun())
        self.assertEqual(ac.property("state"), "attention")
        self.assertEqual(said, ["Auto Convert has no way to run Scene Cut yet."])
        self.assertEqual(ac.property("reason"), said[0])
        self.assertEqual(ac.property("view"), "progress")
        self.assertIn(("warning", "Auto Convert needs you", said[0]), self.messages)

    def test_pause_then_resume_offered_to_a_new_controller(self):
        ac = self.make()
        self.fill(ac)
        self.check(ac)
        self.assertTrue(ac.startRun())
        self.drive(ac, lambda: ac.property("stage") == "DepthCrafter" and ac.property("state") == "running")
        ac.pause()
        self.drive(ac, lambda: ac.property("state") == "paused")
        self.assertEqual(ac.property("view"), "progress")
        fresh = self.make()
        self.assertEqual(fresh.property("options")["project_dir"], self.project)
        self.assertTrue(fresh.property("canResume"))
        r = fresh.property("resumeSummary")
        self.assertEqual(r["state"], "paused")
        self.assertEqual((r["clips_finished"], r["clips_total"]), (0, 3))
        self.assertEqual(r["stages"]["depthcrafter"]["done"], 3)
        self.assertEqual(fresh.property("view"), "setup")
        # Resume in the new session: checked, then started, carries on to the end
        self.check(fresh)
        self.assertTrue(fresh.startRun())
        self.drive(fresh, lambda: fresh.property("state") == "finished")
        self.assertEqual(fresh.property("summary")["clips_finished"], 3)

    def test_discard_renames_never_deletes(self):
        ac = self.make(adapters=False)
        self.fill(ac)
        self.check(ac)
        ac.startRun()                                    # stops at once: no Scene Cut adapter
        path = J.run_path(self.run_dir)
        before = Path(path).read_bytes()
        self.assertTrue(ac.property("canResume"))
        self.assertTrue(ac.discardRun())
        self.assertFalse(os.path.exists(path))
        self.assertEqual(Path(path + ".old").read_bytes(), before)
        self.assertFalse(ac.property("canResume"))
        self.assertEqual(ac.property("view"), "setup")
        # a second run set aside keeps the first one's copy too
        self.check(ac)
        ac.startRun()
        self.assertTrue(ac.discardRun())
        olds = sorted(n for n in os.listdir(self.run_dir) if n.startswith(J.RUN_FILE + ".old"))
        self.assertEqual(len(olds), 2)
        self.assertEqual(Path(path + ".old").read_bytes(), before)
        self.assertFalse(ac.discardRun())                 # nothing left to set aside

    def test_driving_while_the_run_is_active(self):
        """`driving` (the pages' gate for their own dialogs) is on from Start to the end of the run only."""
        ac = self.make()
        self.fill(ac)
        self.assertFalse(ac.property("driving"))
        self.check(ac)
        self.assertTrue(ac.startRun())
        self.assertTrue(ac.property("driving"))
        self.drive(ac, lambda: ac.property("stage") == "DepthCrafter" and ac.property("state") == "running")
        ac.pause()
        self.assertEqual(ac.property("state"), "pausing")
        self.assertTrue(ac.property("driving"))
        self.drive(ac, lambda: ac.property("state") == "paused")
        self.assertFalse(ac.property("driving"))
        ac.resume()
        self.assertTrue(ac.property("driving"))
        self.drive(ac, lambda: ac.property("state") == "finished")
        self.assertFalse(ac.property("driving"))

    def test_discard_refused_while_running(self):
        ac = self.make()
        self.fill(ac)
        self.check(ac)
        ac.startRun()
        self.assertTrue(ac.property("busy"))
        self.assertFalse(ac.discardRun())
        self.assertTrue(J.Journal.exists(self.run_dir))
        ac.stop()
        self.drive(ac, lambda: ac.property("state") == "stopped")


class HooksTest(Base):
    """The app's two hooks: retarget_fn (the adapters onto this run) and settings_fn (the stages' own checks)."""

    def test_retarget_gets_the_project_and_the_run_files_options(self):
        got = []
        ac = self.make(retarget_fn=lambda project, opts: got.append((project, opts)))
        self.fill(ac)
        ac.setOption("strength_mode", "fixed")
        self.check(ac)
        self.assertTrue(ac.startRun())
        self.assertEqual(len(got), 1)
        project, opts = got[0]
        self.assertEqual(project, self.run_dir)            # the movie's own folder in the Output folder
        self.assertIsInstance(opts, Options)
        self.assertEqual(opts.to_dict(), dict(ac.property("options"), project_dir=self.run_dir))
        self.assertEqual(opts.strength_mode, "fixed")
        self.drive(ac, lambda: ac.property("state") == "finished")

    def test_retarget_on_a_resumed_run_uses_the_run_file_not_the_screen(self):
        ac = self.make()
        self.fill(ac)
        self.check(ac)
        self.assertTrue(ac.startRun())
        self.drive(ac, lambda: ac.property("stage") == "DepthCrafter" and ac.property("state") == "running")
        ac.pause()
        self.drive(ac, lambda: ac.property("state") == "paused")
        got = []
        fresh = self.make(retarget_fn=lambda project, opts: got.append((project, opts)))
        fresh.setOption("strength_mode", "fixed")            # on screen now; the run file says auto
        fresh.setOption("disparity", "33")
        self.assertEqual(fresh.property("options")["strength_mode"], "fixed")
        self.check(fresh)
        self.assertTrue(fresh.startRun())
        self.assertEqual(len(got), 1)
        project, opts = got[0]
        self.assertEqual(project, self.run_dir)
        self.assertIsInstance(opts, Options)
        self.assertEqual(opts.strength_mode, "auto")
        self.assertNotEqual(opts.disparity, 33.0)
        self.assertEqual(opts.to_dict(), J.Journal.load(self.run_dir).options.to_dict())
        self.drive(fresh, lambda: fresh.property("state") == "finished")

    def test_settings_rows_answered_on_the_calling_thread(self):
        main = threading.get_ident()
        asked, threads, seen = [], [], []

        def settings_fn(opts):
            asked.append(dict(opts))

            def ok():
                threads.append(threading.get_ident())
                return ""

            def problem():
                threads.append(threading.get_ident())
                return "Merging's output format can't be joined."

            def broken():
                threads.append(threading.get_ident())
                raise RuntimeError("no such page")
            return [("Fine", ok), ("Merging", problem), ("Broken", broken)]

        def preflight_run(source, project_dir, options, busy_fn=None, **kw):
            seen.append((threading.get_ident(), kw))
            return good_rows(source, project_dir, options, busy_fn)

        ac = self.make(preflight_run=preflight_run, settings_fn=settings_fn)
        self.fill(ac)
        self.check(ac)
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0]["project_dir"], self.project)
        self.assertEqual(threads, [main, main, main])
        self.assertEqual(len(seen), 1)
        worker, kw = seen[0]
        self.assertNotEqual(worker, main)                   # preflight itself runs on the worker
        self.assertEqual(set(kw), {"settings_checks"})
        rows = kw["settings_checks"]
        self.assertEqual([t for t, _fn in rows], ["Fine", "Merging", "Broken"])
        answers = [fn() for _t, fn in rows]
        self.assertEqual(answers[:2], ["", "Merging's output format can't be joined."])
        self.assertTrue(answers[2].startswith("Couldn't check this"), answers[2])
        self.assertIn("no such page", answers[2])
        self.assertEqual(threads, [main, main, main])        # calling the settled rows asks nothing again
        self.assertTrue(ac.property("ready"))

    def test_no_settings_fn_no_settings_checks_keyword(self):
        seen = []

        def preflight_run(source, project_dir, options, busy_fn=None, **kw):
            seen.append(kw)
            return good_rows(source, project_dir, options, busy_fn)

        ac = self.make(preflight_run=preflight_run)
        self.fill(ac)
        self.check(ac)
        self.assertEqual(seen, [{}])
        self.assertTrue(ac.property("ready"))


class ShapesTest(Base):
    """The movie's aspect ratios (user, 2026-11-16): looked at on a worker when a movie is picked, kept per
    movie and Auto Crop setting, an old movie's late answer dropped, Check held while it looks."""

    def detector(self, shapes=("2.39:1", "1.85:1"), gate=None, fail=""):
        calls = []

        def fn(src, auto_crop=True, abort=None):
            calls.append((src, auto_crop, threading.current_thread() is threading.main_thread()))
            if gate is not None:
                gate.wait(5)
            if fail:
                raise ValueError(fail)
            return {"shapes": list(shapes)}
        return fn, calls

    def settle(self, ac):
        self.assertTrue(wait_for(lambda: ac.property("shapesState") != "looking"), "the shapes never came back")

    def test_found_on_a_worker_and_kept_for_the_movie(self):
        fn, calls = self.detector()
        ac = self.make(shapes_fn=fn)
        self.fill(ac)
        o = ac.property("options")
        self.assertEqual(o["movie_shapes"], ["2.39:1", "1.85:1"])
        self.assertEqual(o["movie_shapes_for"], self.source + "|crop")
        self.assertEqual(calls, [(self.source, True, False)])     # on a worker, with Auto Crop
        ac.detectShapes()                                         # the dialog opened again: not read again
        self.settle(ac)
        self.assertEqual(len(calls), 1)
        ac.redetectShapes()                                       # Look Again
        self.settle(ac)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.make(shapes_fn=fn).property("options")["movie_shapes"], ["2.39:1", "1.85:1"])

    def test_auto_crop_off_is_looked_at_again(self):
        crop = [False]
        fn, calls = self.detector(shapes=("16:9",))
        ac = self.make(shapes_fn=fn, auto_crop_fn=lambda: crop[0])
        self.fill(ac)
        self.assertEqual(calls[-1][1], False)
        self.assertTrue(ac.property("options")["movie_shapes_for"].endswith("|frame"))
        crop[0] = True                                            # Scene Cut's Auto Crop turned on since
        ac.detectShapes()
        self.settle(ac)
        self.assertEqual((len(calls), calls[-1][1]), (2, True))

    def test_another_movie_clears_them_and_a_late_answer_is_dropped(self):
        gate = threading.Event()
        fn, calls = self.detector(gate=gate)
        ac = self.make(shapes_fn=fn)
        ac.setOption("source", self.source)
        self.assertEqual(ac.property("shapesState"), "looking")
        self.assertIn("Looking for other aspect ratios in the movie...", ac.property("optionProblems"))
        other = os.path.join(self.tmp, "other.mkv")
        Path(other).write_bytes(b"x")
        quick, _calls2 = self.detector(shapes=("4:3",))
        ac._shapes_fn = quick
        ac.setOption("source", other)
        self.settle(ac)
        gate.set()                                                # the first movie's answer comes in late
        wait_for(lambda: False, timeout=0.2)
        o = ac.property("options")
        self.assertEqual((o["movie_shapes"], o["movie_shapes_for"]), (["4:3"], other + "|crop"))
        self.assertNotIn("Looking for other aspect ratios in the movie...", ac.property("optionProblems"))

    def test_failure_said_not_raised(self):
        fn, _calls = self.detector(fail="ffprobe couldn't read it")
        ac = self.make(shapes_fn=fn)
        self.fill(ac)
        self.assertEqual(ac.property("shapesState"), "failed")
        self.assertIn("couldn't read it", ac.property("shapesError"))
        self.assertEqual(ac.property("options")["movie_shapes"], [])
        self.assertEqual(self.messages, [])

    def test_shape_sizes_set_and_cleared(self):
        ac = self.make()
        ac.setShapeSize("dc", "1.85:1", "1024x576")
        ac.setShapeSize("inpaint", "4:3", "960x720")
        o = ac.property("options")
        self.assertEqual((o["dc_shape_sizes"], o["inpaint_shape_sizes"]), ({"1.85:1": "1024x576"}, {"4:3": "960x720"}))
        ac.setShapeSize("dc", "1.85:1", "")
        self.assertEqual(ac.property("options")["dc_shape_sizes"], {})
        self.assertEqual(self.make().property("options")["inpaint_shape_sizes"], {"4:3": "960x720"})


if __name__ == "__main__":
    unittest.main()
