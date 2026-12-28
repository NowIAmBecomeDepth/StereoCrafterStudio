"""Auto Convert's Cinema mode, the logic under it (user, 2026-11-16): studio/autoconvert/simple.py over a real
run file (each scene's state for the strip -- done / now / partial / failed / waiting --, the progress over
the whole run, the time words), Options' Quality tiers (plan.Options.resolved), and the controller's side of
the mode: it's remembered, the simple controls set the real options (Depth -> Auto 3D's range, Comes out of
the screen -> convergence, For -> output format), a project folder beside a picked movie, the movie's facts,
Convert = the checklist then the start (only failures shown, nothing started while one stands), and the
scenes published as the run changes. Temp folders only; the real last_jobs.json untouched.

    python -m unittest studio.tests.test_autoconvert_simple
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
import studio.settings_store as ss  # noqa: E402
import core.ui.job_handoff as jh  # noqa: E402
from PySide6.QtCore import QCoreApplication  # noqa: E402

from studio.autoconvert import simple  # noqa: E402
from studio.autoconvert.controller import AutoConvert  # noqa: E402
from studio.autoconvert.journal import Journal  # noqa: E402
from studio.autoconvert.plan import CLIP_STAGES, STAGES, Options  # noqa: E402
from studio.autoconvert.preflight import Check  # noqa: E402
from studio.autoconvert.sequencer import Sequencer  # noqa: E402

_app = QCoreApplication.instance() or QCoreApplication([])
_REAL = REPO / "last_jobs.json"
_HASH = None


def _hash(p: Path):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def setUpModule():
    global _HASH
    _HASH = _hash(_REAL)


def tearDownModule():
    assert _hash(_REAL) == _HASH, "the real last_jobs.json changed"


def wait_for(pred, timeout=5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if pred():
            return True
        time.sleep(0.005)
    QCoreApplication.processEvents()
    return pred()


class _Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ac-simple-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        old_dir, old_rec = ss.CONFIG_DIR, jh._RECORD_PATH
        ss.CONFIG_DIR = Path(self.tmp) / "config"
        jh._RECORD_PATH = os.path.join(self.tmp, "last_jobs.json")
        self.addCleanup(setattr, ss, "CONFIG_DIR", old_dir)
        self.addCleanup(setattr, jh, "_RECORD_PATH", old_rec)
        self.movie = os.path.join(self.tmp, "Movies", "My Film.mkv")
        os.makedirs(os.path.dirname(self.movie))
        Path(self.movie).write_bytes(b"not really a movie")
        self.project = os.path.join(self.tmp, "Project")


class ScenesTest(_Temp):
    """10 scenes: 1-4 in 3D, 3 failed in Splatting, 5-6 depth + prepare done, 7 now in DepthCrafter."""

    def run_file(self, state_running=True) -> Journal:
        j = Journal.create(Options(source=self.movie, project_dir=self.project))
        j.begin_step(0)
        clips = [f"s{i:02d}" for i in range(1, 11)]
        j.set_clips(clips)
        j.finish_step(0)
        for stage in CLIP_STAGES:
            for k, c in enumerate(clips):
                if c == "s03" and stage == "splatting":
                    j.mark_clip(stage, c, "failed", "CUDA out of memory.")
                elif c == "s03" and CLIP_STAGES.index(stage) > CLIP_STAGES.index("splatting"):
                    continue
                elif k < 4 or (k < 6 and stage in ("depthcrafter", "prepare")):
                    j.mark_clip(stage, c, "done")
        if state_running:
            j.begin_step(1)
        return j

    def test_states(self):
        j = self.run_file()
        got = {s["clip"]: s["state"] for s in simple.scenes(j)}
        self.assertEqual([got[f"s{i:02d}"] for i in range(1, 11)],
                         ["done", "done", "failed", "done", "partial", "partial", "now", "waiting", "waiting", "waiting"])
        failed = next(s for s in simple.scenes(j) if s["state"] == "failed")
        self.assertEqual((failed["stage"], failed["error"]), ("splatting", "CUDA out of memory."))

    def test_no_now_while_paused(self):
        j = self.run_file()
        j.request_pause()
        j.paused()
        self.assertNotIn("now", [s["state"] for s in simple.scenes(j)])

    def test_progress_and_facts(self):
        j = self.run_file()
        del j._data["worked"]          # a run file from before working time was kept: by the clock, as before
        # 10 scenes x 5 stages + the join = 51 units: s01,s02,s04 x5, s03 x5 (failed counts as dealt with... in
        # splatting; inpainting and merging skipped later are still pending), s05,s06 x2
        p = simple.progress(j)
        self.assertGreater(p, 0.3)
        self.assertLess(p, 0.5)
        later = datetime.fromisoformat(j.summary()["created"]) + timedelta(hours=4)
        f = simple.facts(j, now=later)
        self.assertEqual((f["doing"], f["scene"], f["scenes"]), ("Creating depth map...", 7, 10))
        self.assertEqual(f["elapsed"], "4 h")
        self.assertTrue(f["left"].startswith("about ") and f["left"].endswith(" left"), f["left"])
        self.assertTrue(f["done_at"].startswith("done "), f["done_at"])

    def test_before_the_scenes(self):
        j = Journal.create(Options(source=self.movie, project_dir=self.project))
        self.assertEqual((simple.scenes(j), simple.progress(j)), ([], 0.0))
        self.assertEqual(simple.facts(j)["left"], "")

    def test_duration_words(self):
        self.assertEqual([simple.duration_text(s) for s in (20, 60 * 45, 3600 * 3, 3600 * 3 + 60 * 12)],
                         ["under a minute", "45 min", "3 h", "3 h 12 min"])


class QualityTest(unittest.TestCase):
    def test_tiers_per_shape(self):
        # DepthCrafter 768 wide whatever the Quality; Inpainting's height in the Quality's band (user, 2026-11-16)
        o = Options(quality="best", movie_shapes=["2.39:1", "4:3"]).resolved()
        self.assertEqual((o.dc_resolution, o.inpaint_resolution), ("768x320", "1568x656"))   # 2.39: Best 656 high
        self.assertEqual((o.dc_shape_sizes, o.inpaint_shape_sizes), ({"4:3": "768x576"}, {"4:3": "1024x768"}))

    def test_set_by_hand_wins_and_off_leaves_all(self):
        o = Options(quality="quick", movie_shapes=["16:9"], dc_resolution="640x384").resolved()
        self.assertEqual((o.dc_resolution, o.inpaint_resolution), ("640x384", "912x512"))
        self.assertEqual(Options(quality="", movie_shapes=["16:9"]).resolved().dc_resolution, "")
        self.assertEqual(Options.from_dict({"quality": "ultra"}).quality, "balanced")    # junk: the default


class ModeTest(_Temp):
    def make(self, preflight_run=None, **more):
        stages = {}
        seq = Sequencer(stages, keep_awake=lambda on: None)
        more.setdefault("shapes_fn", lambda src, auto_crop=True, abort=None: {"shapes": ["2.39:1"]})
        more.setdefault("auto_crop_fn", lambda: True)
        more.setdefault("length_fn", lambda path: 0.0)
        more.setdefault("top_luma_fn", lambda path: 0.2)
        more.setdefault("probe_fn", lambda src: {"duration": 6720.0, "width": 3840, "height": 1600,
                                                 "color_transfer": "smpte2084"})
        ac = AutoConvert(stages, busy_fn=lambda: "", sequencer=seq,
                         preflight_run=preflight_run or (lambda *a, **k: [Check("tools", "Tools", "ok", "Ready.")]),
                         **more)
        self.messages = []
        ac.message.connect(lambda k, t, x: self.messages.append((k, t, x)))
        return ac

    def test_remembered(self):
        ac = self.make()
        self.assertFalse(ac.property("simpleMode"))
        ac.setSimpleMode(True)
        self.assertTrue(self.make().property("simpleMode"))

    def test_movie_gives_folder_title_and_facts(self):
        ac = self.make()
        ac.setOption("source", self.movie)
        o = ac.property("options")
        self.assertEqual(o["project_dir"], os.path.join(os.path.dirname(self.movie), "My Film 3D").replace("\\", "/"))
        self.assertEqual(ac.property("movieTitle"), "My Film")
        self.assertTrue(wait_for(lambda: bool(ac.property("movieFacts"))))
        self.assertTrue(wait_for(lambda: "2.39:1" in ac.property("movieFacts")))
        self.assertEqual(ac.property("movieFacts"), "1 h 52 min  ·  3840 × 1600  ·  HDR  ·  2.39:1")
        ac.setOption("project_dir", self.project)
        other = os.path.join(self.tmp, "Movies", "Other.mkv")
        Path(other).write_bytes(b"x")
        ac.setOption("source", other)                      # a folder already chosen stays
        self.assertEqual(ac.property("options")["project_dir"], self.project)

    def test_title_from_the_files_own_tag(self):
        """The movie's title tag over its file name (user, 2026-11-16); none: the file name."""
        ac = self.make(probe_fn=lambda src: {"duration": 60.0, "width": 1920, "height": 800, "title": "Tears of Steel"})
        ac.setOption("source", self.movie)
        self.assertEqual(ac.property("movieTitle"), "My Film")          # until the movie is read
        self.assertTrue(wait_for(lambda: ac.property("movieTitle") == "Tears of Steel"), ac.property("movieTitle"))
        other = os.path.join(self.tmp, "Movies", "No Tag.mkv")
        Path(other).write_bytes(b"x")
        ac = self.make(probe_fn=lambda src: {"duration": 60.0, "width": 1920, "height": 800, "title": ""})
        ac.setOption("source", other)
        self.assertTrue(wait_for(lambda: bool(ac.property("movieFacts"))))
        self.assertEqual(ac.property("movieTitle"), "No Tag")

    def test_simple_controls(self):
        ac = self.make()
        ac.setDepthAmount(1.0)
        o = ac.property("options")
        # 70 x 0.35 = 24.5, rounded to even; Mid and Max held to plan.MAX_DISPARITY (user, 2026-11-16)
        self.assertEqual((o["strength_mode"], o["auto_min"], o["auto_mid"], o["auto_max"]), ("auto", 24.0, 50.0, 50.0))
        self.assertAlmostEqual(ac.property("depthAmount"), (50 - 15) / 55)
        ac.setDepthAmount(0.0)
        self.assertEqual(ac.property("options")["auto_mid"], 15.0)
        ac.setOption("strength_mode", "fixed")
        ac.setDepthAmount(0.5)
        self.assertEqual(ac.property("options")["disparity"], 42.0)
        for amount, mode in ((0.0, "Peak"), (0.45, "Hybrid"), (0.9, "Average")):
            ac.setPopAmount(amount)
            self.assertEqual(ac.property("options")["convergence_mode"], mode)
        ac.setOption("convergence_mode", "Fixed")
        self.assertEqual(ac.property("popAmount"), -1.0)
        self.assertEqual(ac.property("finalLayouts")[0], "Anaglyph Dubois")
        ac.setOption("final_layout", "Half TB")
        self.assertEqual(ac.property("options")["final_layout"], "Half TB")
        ac.setOption("final_layout", "Sideways")                      # not one of them: the default
        self.assertEqual(ac.property("options")["final_layout"], "Full SBS")

    def fill(self, ac):
        ac.setOption("source", self.movie)
        ac.setOption("project_dir", self.project)
        self.assertTrue(wait_for(lambda: ac.property("shapesState") != "looking"))

    def test_convert_shows_only_what_stops_it(self):
        rows = [Check("tools", "Tools", "ok", "Ready."), Check("hdr", "Colour", "warn", "HDR."),
                Check("models:svd", "SVD", "fail", "Missing.", "download:svd")]
        ac = self.make(preflight_run=lambda *a, **k: list(rows))
        self.fill(ac)
        ac.convert()
        self.assertTrue(wait_for(lambda: not ac.property("checking") and ac.property("convertTried")))
        self.assertEqual([b["id"] for b in ac.property("blockers")], ["models:svd"])
        self.assertEqual(ac.property("view"), "setup")
        ac.dismissBlockers()
        self.assertEqual(ac.property("blockers"), [])

    def test_convert_starts_when_nothing_stops_it(self):
        ac = self.make()
        self.fill(ac)
        ac.convert()
        # no stage adapters here: it starts, then stops at once on Scene Cut, saying so
        self.assertTrue(wait_for(lambda: ac.property("view") == "progress"))
        self.assertEqual(ac.property("blockers"), [])
        self.assertEqual(ac.property("state"), "attention")

    def test_convert_refuses_without_a_movie(self):
        ac = self.make()
        ac.convert()
        self.assertFalse(ac.property("checking"))
        self.assertEqual(self.messages[-1][1], "Not ready to start")

    def test_scenes_follow_the_run(self):
        ac = self.make()
        self.fill(ac)
        j = Journal.create(Options.from_dict(ac.property("options")))
        j.begin_step(0)
        j.set_clips(["a", "b"])
        j.finish_step(0)
        j.mark_clip("depthcrafter", "a", "done")
        j.begin_step(1)
        ac._journal = j
        ac._sync_scenes()
        self.assertEqual([s["state"] for s in ac.property("scenes")], ["partial", "now"])
        self.assertEqual(ac.property("runFacts")["doing"], "Creating depth map...")
        self.assertEqual(ac.finishedScenes(), [])

    def test_title_ink_follows_the_top_of_the_frame(self):
        import threading
        lumas = {}
        asked = []

        def top(path):
            asked.append(threading.current_thread() is threading.main_thread())
            return lumas.get(os.path.basename(path), 0.2)

        ac = self.make(top_luma_fn=top)
        ac.setSimpleMode(True)
        lumas["My Film.mkv"] = 0.8                        # a bright sky at the top
        ac.setOption("source", self.movie)
        self.assertTrue(wait_for(lambda: ac.property("headerDark")))
        self.assertEqual(set(asked), {False})             # read on a worker
        mid = os.path.join(self.tmp, "Movies", "Mid.mkv")
        Path(mid).write_bytes(b"x")
        lumas["Mid.mkv"] = 0.53                           # between the two lines: stays as it was
        ac.setOption("source", mid)
        wait_for(lambda: False, timeout=0.3)
        self.assertTrue(ac.property("headerDark"))
        dark = os.path.join(self.tmp, "Movies", "Night.mkv")
        Path(dark).write_bytes(b"x")
        lumas["Night.mkv"] = 0.1
        ac.setOption("source", dark)
        self.assertTrue(wait_for(lambda: not ac.property("headerDark")))
        ac.setOption("source", self.movie)                # known already: no second read
        self.assertTrue(wait_for(lambda: ac.property("headerDark")))
        self.assertEqual(len(asked), 3)
        # each end on its own: a bright sky on the right only turns the buttons black, not the name
        sky = os.path.join(self.tmp, "Movies", "Sky.mkv")
        Path(sky).write_bytes(b"x")
        lumas["Sky.mkv"] = (0.2, 0.85)
        ac.setOption("source", sky)
        # both ends at once: the movie before left both black, so waiting on the buttons alone passed before
        # Sky's read had landed (a race seen in a full run, 2026-11-16)
        self.assertTrue(wait_for(lambda: ac.property("captionsDark") and not ac.property("titleDark")))

    def test_scene_lengths_read_once_on_a_worker(self):
        import threading
        asked = []

        def length(path):
            asked.append((os.path.basename(path), threading.current_thread() is threading.main_thread()))
            return {"a.mp4": 4.0, "b.mp4": 12.5}.get(os.path.basename(path), 0.0)

        ac = self.make(length_fn=length)
        self.fill(ac)
        from studio.autoconvert import project as P
        dirs = P.create(self.movie, self.project)["dirs"]
        for c in ("a", "b"):
            Path(dirs["source"], c + ".mp4").write_bytes(b"x")
        j = Journal.create(Options.from_dict(ac.property("options")))
        j.begin_step(0)
        j.set_clips(["a", "b"])
        j.finish_step(0)
        j.begin_step(1)
        ac._journal = j
        ac._sync_scenes()
        self.assertTrue(wait_for(lambda: [s["len"] for s in ac.property("scenes")] == [4.0, 12.5]))
        self.assertEqual(sorted(asked), [("a.mp4", False), ("b.mp4", False)])
        j.mark_clip("depthcrafter", "a", "done")
        ac._sync_scenes()
        wait_for(lambda: False, timeout=0.2)
        self.assertEqual(len(asked), 2)                    # once a clip


class LevelTest(ScenesTest):
    """Each scene's colour: the furthest stage done or running on it (user, 2026-11-16)."""

    def test_levels(self):
        j = self.run_file()
        got = {s["clip"]: s["level"] for s in simple.scenes(j)}
        self.assertEqual([got[f"s{i:02d}"] for i in range(1, 11)],
                         ["merge", "merge", "", "merge", "depth", "depth", "depth", "", "", ""])
        j.mark_clip("splatting", "s05", "done")
        self.assertEqual({s["clip"]: s["level"] for s in simple.scenes(j)}["s05"], "splat")
        j.mark_clip("inpainting", "s05", "done")
        self.assertEqual({s["clip"]: s["level"] for s in simple.scenes(j)}["s05"], "inpaint")

    def test_base_is_the_furthest_step_done(self):
        # (user, 2026-11-19) each step fills a scene's whole bar; the step in hand fills over it in its colour
        j = self.run_file()
        sc = {s["clip"]: s for s in simple.scenes(j)}
        self.assertEqual(sc["s01"]["base"], "merge")
        self.assertEqual(sc["s05"]["base"], "depth")
        self.assertEqual(sc["s03"]["base"], "")
        j.mark_clip("splatting", "s05", "done")
        self.assertEqual({s["clip"]: s for s in simple.scenes(j)}["s05"]["base"], "splat")
        live = {"stage": "depthcrafter", "clips": [f"s{i:02d}" for i in range(7, 11)], "done": {"s07", "s08"}}
        sc = {s["clip"]: s for s in simple.scenes(j, live)}
        self.assertEqual((sc["s09"]["state"], sc["s09"]["base"], sc["s09"]["level"]), ("now", "", "depth"))
        self.assertEqual((sc["s07"]["state"], sc["s07"]["base"]), ("partial", "depth"))

    def test_live_moves_the_scene_on(self):
        j = self.run_file()
        clips = [f"s{i:02d}" for i in range(7, 11)]
        live = {"stage": "depthcrafter", "clips": clips, "done": {"s07", "s08"}}
        sc = {s["clip"]: s for s in simple.scenes(j, live)}
        self.assertEqual((sc["s07"]["state"], sc["s07"]["level"]), ("partial", "depth"))
        self.assertEqual((sc["s09"]["state"], sc["s09"]["level"]), ("now", "depth"))
        f = simple.facts(j, live=live)
        self.assertEqual((f["doing"], f["scene"]), ("Creating depth map...", 9))
        self.assertGreater(f["progress"], simple.progress(j))          # the live clips count too

    def test_the_words(self):
        self.assertEqual([simple.DOING[s] for s in ("depthcrafter", "splatting", "inpainting", "merging")],
                         ["Creating depth map...", "Splatting...", "Inpainting...", "Merging..."])


class EngineTest(ModeTest):
    """A TensorRT engine build shows as a little bar of its own (user, 2026-11-16)."""

    def test_engine_build_read_from_the_stage(self):
        import types
        state = {}
        fake = types.SimpleNamespace(build_state=lambda: dict(state))
        old = sys.modules.get("pipelines.trt_unet")
        sys.modules["pipelines.trt_unet"] = fake
        self.addCleanup(lambda: sys.modules.__setitem__("pipelines.trt_unet", old) if old is not None
                        else sys.modules.pop("pipelines.trt_unet", None))
        ac = self.make()
        ac._read_engine()
        self.assertEqual(ac.property("engineBuild"), {})
        import time as _t
        state.update(label="UNet", phase="Building", fraction=0.4, started=_t.time() - 130)
        ac._read_engine()
        self.assertEqual(ac.property("engineBuild"), {"label": "UNet", "phase": "Building", "fraction": 0.4,
                                                      "minutes": 2})
        state.clear()
        ac._read_engine()
        self.assertEqual(ac.property("engineBuild"), {})


class WorkedTimeTest(_Temp):
    """Time left from the time the run WORKED (2026-11-17): a pause or a night with Studio closed is no work,
    and each stage goes by what its own scenes took (before: elapsed since the run began x (1 - p) / p, every
    stage alike). A made-up clock (journal._mono)."""

    def setUp(self):
        super().setUp()
        from studio.autoconvert import journal as J
        self.clock = [1000.0]
        old = J._mono
        J._mono = lambda: self.clock[0]
        self.addCleanup(setattr, J, "_mono", old)

    def tick(self, seconds: float) -> None:
        self.clock[0] += seconds

    def started(self, n: int = 4):
        j = Journal.create(Options(source=self.movie, project_dir=self.project))
        j.begin_step(0)
        self.tick(60)                                      # Scene Cut: a minute
        clips = [f"s{i}" for i in range(1, n + 1)]
        j.set_clips(clips)
        j.finish_step(0)
        j.begin_step(1)
        return j, clips

    def test_a_pause_is_no_work(self):
        j, clips = self.started()
        self.tick(100)
        j.mark_clip("depthcrafter", clips[0], "done")
        j.request_pause()
        self.tick(5)                                       # finishing the scene in hand is work
        j.paused()
        self.tick(36000)                                   # a night paused
        j.resume()
        self.tick(20)
        w = j.worked()
        self.assertAlmostEqual(w["total"], 60 + 100 + 5 + 20)
        self.assertAlmostEqual(w["stages"]["scenecut"], 60)
        self.assertAlmostEqual(w["stages"]["depthcrafter"], 125)
        later = datetime.now() + timedelta(hours=10)
        self.assertEqual(simple.facts(j, now=later)["elapsed"], "3 min")
        again = Journal.load(self.project)                 # Studio closed: what was saved, nothing for the gap
        self.assertAlmostEqual(again.worked()["total"], 165)

    def test_time_left_by_each_stages_own_time(self):
        j, clips = self.started(4)
        for c in clips[:2]:
            self.tick(100)
            j.mark_clip("depthcrafter", c, "done")
        self.tick(30)                                      # the third scene has had 30 s
        unit = 200.0 / (simple.WEIGHTS["depthcrafter"] * 2)
        rest = sum(simple.WEIGHTS[s] for s in CLIP_STAGES[1:]) * unit
        want = 2 * 100 - 30 + 4 * rest + simple.FINAL_SHARE * 4 * (100 + rest)
        self.assertAlmostEqual(simple.remaining(j), want, places=3)
        self.tick(36000)                                   # time paused doesn't make it longer
        j.request_pause()
        j.paused()
        self.tick(36000)
        self.assertTrue(simple.facts(j)["left"].startswith("about "))
        self.assertLess(simple.remaining(j), want + 36000 + 1)

    def test_the_step_in_hands_share_for_the_live_time_left(self):
        # (user, 2026-11-19) the page swaps the step in hand's share for DepthCrafter / Inpainting's live estimate
        j, clips = self.started(4)
        for c in clips[:2]:
            self.tick(100)
            j.mark_clip("depthcrafter", c, "done")
        self.tick(30)
        parts = {}
        total = simple.remaining(j, parts=parts)
        self.assertAlmostEqual(parts["current"], 2 * 100 - 30, places=3)   # two depth maps left, one 30 s in
        f = simple.facts(j)
        self.assertAlmostEqual(f["left_s"], total, places=3)
        self.assertAlmostEqual(f["left_cur_s"], parts["current"], places=3)

    def test_nothing_to_go_by_yet(self):
        j, _clips = self.started()
        self.tick(500)
        self.assertIsNone(simple.remaining(j))             # no scene through any stage yet
        self.assertEqual(simple.facts(j)["left"], "")
        self.assertEqual(simple.facts(j)["left_s"], -1.0)            # the page's live time left: none either

    # the estimate as the starting point (user, 2026-12-14: "a live eta ... it should work with the 3 test scene
    # option too"): timing.estimate's stages, there from Scene Cut on
    PRIOR = {"seconds": 4000.0, "stages": {"scenecut": 100.0, "depthcrafter": 2000.0, "prepare": 0.0, "splatting": 400.0,
                                           "inpainting": 1200.0, "merging": 200.0, "final": 100.0}}

    def test_a_time_left_during_scene_cut_from_the_estimate(self):
        j = Journal.create(Options(source=self.movie, project_dir=self.project))
        j.begin_step(0)
        self.tick(40)                                      # Scene Cut 40 s in, no scenes known yet
        self.assertIsNone(simple.remaining(j))             # without the estimate: nothing to go by
        parts = {}
        self.assertAlmostEqual(simple.remaining(j, parts=parts, prior=self.PRIOR), 4000.0 - 40, places=3)
        self.assertAlmostEqual(parts["current"], 60.0, places=3)
        self.assertTrue(simple.facts(j, prior=self.PRIOR)["left"].startswith("about "))

    def test_the_first_scene_from_the_estimate_then_the_runs_own_time(self):
        j, clips = self.started(4)
        self.tick(100)                                     # the first depth map 100 s in
        per = {s: self.PRIOR["stages"][s] / 4 for s in CLIP_STAGES}
        want = 4 * sum(per.values()) - 100 + 100.0           # every scene by the estimate, less the 100 s had, + the join
        self.assertAlmostEqual(simple.remaining(j, prior=self.PRIOR), want, places=3)
        self.tick(300)
        j.mark_clip("depthcrafter", clips[0], "done")      # a depth map took 400 s: the stage goes by that now
        want = 3 * 400 + 4 * sum(per[s] for s in CLIP_STAGES[1:]) + 100.0
        self.assertAlmostEqual(simple.remaining(j, prior=self.PRIOR), want, places=3)

    def test_a_test_run_has_a_time_left_and_no_join(self):
        j = Journal.create(Options(source=self.movie, project_dir=self.project, trial=True, trial_scenes=3))
        self.assertIsNone(next((x for x in j.steps() if x["stage"] == "final"), None))
        j.begin_step(0)
        self.tick(20)
        clips = ["t1", "t2", "t3"]
        j.set_clips(clips)
        j.finish_step(0)
        j.begin_step(1)
        self.tick(50)
        per = {s: self.PRIOR["stages"][s] / 3 for s in CLIP_STAGES}
        self.assertAlmostEqual(simple.remaining(j, prior=self.PRIOR), 3 * sum(per.values()) - 50, places=3)
        for c in clips:
            j.mark_clip("depthcrafter", c, "done")
        self.assertEqual(simple.remaining(j) is None, False)   # without the estimate: by WEIGHTS, still no join
        w = simple.remaining(j)
        unit = 50.0 / (simple.WEIGHTS["depthcrafter"] * 3)
        self.assertAlmostEqual(w, 3 * unit * sum(simple.WEIGHTS[s] for s in CLIP_STAGES[1:]), places=3)


class TestScenesFolderTest(_Temp):
    """(user, 2026-12-14) the setup page's Open test scenes: the newest FINISHED test run of this movie."""

    def run_in(self, stamp: str, finished: bool, source=None):
        from studio.autoconvert.controller import trial_project
        folder = f"{self.project} - test scenes/{stamp}"
        j = Journal.create(Options(source=source or self.movie, project_dir=folder, trial=True, trial_scenes=2))
        j.set_clips(["t1", "t2"])
        if finished:
            j.finished()
        j.save()
        return folder

    def test_the_new_folder_names(self):
        # "<movie> (test)" (2026-12-14): found the same way, the newest run file first
        import time as _t
        from studio.autoconvert.controller import finished_tests, trial_project
        a = trial_project(self.project, self.movie)
        j = Journal.create(Options(source=self.movie, project_dir=a, trial=True, trial_scenes=3))
        j.set_clips(["t1", "t2", "t3"]); j.finished(); j.save()
        self.assertTrue(a.endswith("/My Film (test)"), a)
        self.assertEqual(finished_tests(self.project, self.movie)["run"], os.path.normpath(a))
        _t.sleep(0.05)
        b = trial_project(self.project, self.movie)
        self.assertTrue(b.endswith("/My Film (test 2)"), b)
        j = Journal.create(Options(source=self.movie, project_dir=b, trial=True, trial_scenes=1))
        j.set_clips(["t1"]); j.finished(); j.save()
        got = finished_tests(self.project, self.movie)
        self.assertEqual((got["run"], got["scenes"]), (os.path.normpath(b), 1))

    def test_the_newest_finished_one(self):
        # the older folders ("<project> - test scenes/<time>") are still found
        from studio.autoconvert.controller import finished_tests
        self.assertEqual(finished_tests(self.project, self.movie), {})            # none yet
        old = self.run_in("2026-12-01 100000", True)
        self.run_in("2026-12-10 100000", False)                                  # newer, not finished
        self.run_in("2026-12-12 100000", True, source=os.path.join(self.tmp, "Other.mkv"))   # another movie's
        got = finished_tests(self.project, self.movie)
        self.assertEqual(got["run"], os.path.normpath(old))
        self.assertEqual(got["scenes"], 2)
        self.assertTrue(got["folder"].startswith(os.path.normpath(old)))
        from studio.autoconvert import project as P
        merged = P.wanted_dirs(old)["merged"]
        os.makedirs(merged, exist_ok=True)
        self.assertEqual(finished_tests(self.project, self.movie)["folder"], os.path.normpath(merged))


class DefaultsTest(unittest.TestCase):
    """Defaults (user, 2026-11-16): DepthCrafter always 768 wide; Quality only Inpainting's size, a height band
    each, never over 768; the 3D output formats; Auto 3D's gamma."""

    def test_dc_always_768_wide(self):
        for q in ("quick", "balanced", "best"):
            o = Options(quality=q, movie_shapes=["2.39:1", "16:9"]).resolved()
            self.assertEqual(o.dc_resolution, "768x320")
            self.assertEqual(o.dc_shape_sizes, {"16:9": "768x448"})

    def test_inpaint_bands(self):
        from studio.autoconvert.plan import INPAINT_BANDS, inpaint_size
        for q, (lo, hi) in INPAINT_BANDS.items():
            for shape, ratio in (("2.39:1", 2.39), ("16:9", 16 / 9), ("1.85:1", 1.85), ("4:3", 4 / 3)):
                w, h = inpaint_size(ratio, (lo, hi))
                self.assertTrue(lo <= h <= hi <= 768, (q, shape, w, h))
                self.assertEqual((w % 16, h % 16), (0, 0))
                self.assertLess(abs(w / h - ratio), 0.02, (q, shape, w, h))
        self.assertEqual(inpaint_size(16 / 9, INPAINT_BANDS["best"]), (1280, 720))
        o = Options(quality="quick", movie_shapes=["16:9"]).resolved()
        self.assertEqual(o.inpaint_resolution, "912x512")

    def test_scope_heights(self):
        """2.39:1 (user, 2026-11-16): Best 656 high, Balanced 528, Quick 480; 16:9 keeps its bands."""
        got = {q: Options(quality=q, movie_shapes=["2.39:1", "16:9"]).resolved() for q in ("quick", "balanced", "best")}
        self.assertEqual({q: o.inpaint_resolution for q, o in got.items()},
                         {"quick": "1152x480", "balanced": "1264x528", "best": "1568x656"})
        self.assertEqual({q: o.inpaint_shape_sizes["16:9"] for q, o in got.items()},
                         {"quick": "912x512", "balanced": "1168x656", "best": "1280x720"})

    def test_depth_capped_at_50(self):
        """Depth never past 50 (user, 2026-11-16): a saved 80 comes back as 50."""
        o = Options.from_dict({"auto_max": 80, "auto_mid": 60, "disparity": 70, "auto_min": 5})
        self.assertEqual((o.auto_min, o.auto_mid, o.auto_max, o.disparity), (5.0, 50.0, 50.0, 50.0))
        self.assertTrue(Options().auto_max <= 50 and Options().disparity <= 50)

    def test_layouts_and_gamma(self):
        from studio.autoconvert.plan import FINAL_LAYOUTS
        from studio import merge_all
        self.assertEqual(Options().final_layout, "Full SBS")
        self.assertTrue(set(FINAL_LAYOUTS) <= set(merge_all.LAYOUTS))
        for layout in FINAL_LAYOUTS:
            graph, labels = merge_all._layout_graph("[in]", layout)
            self.assertTrue(graph.startswith("[in]") and labels[0] == "[v0]", layout)
        self.assertEqual(merge_all._layout_graph("[in]", "L and R files")[1], ["[v0]", "[v1]"])   # Split L/R
        self.assertIn("stereo3d=sbsl:arcd", merge_all._layout_graph("[in]", "Anaglyph Dubois")[0])
        self.assertIn("stereo3d=sbsl:aybd", merge_all._layout_graph("[in]", "Anaglyph Amber-Blue")[0])
        self.assertIn("stereo3d=sbsl:tbl,scale=iw:ih/2", merge_all._layout_graph("[in]", "Half TB")[0])
        self.assertEqual(Options().gamma_curve(), (1.40, 1.70, 1.95))
        self.assertIsNone(Options(strength_mode="fixed").gamma_curve())
        self.assertIsNone(Options(auto_gamma=False).gamma_curve())

    def test_layouts_through_ffmpeg(self):
        """Each layout's filter really runs in FFmpeg on a full side-by-side picture, at the size it should
        (Split L/R: two pictures, one per eye)."""
        import subprocess
        import tempfile
        from studio.autoconvert.plan import FINAL_LAYOUTS
        from studio import merge_all
        want = {"Full SBS": [(640, 180)], "Full TB": [(320, 360)], "Half SBS": [(320, 180)], "Half TB": [(320, 180)],
                "Anaglyph Dubois": [(320, 180)], "Anaglyph Amber-Blue": [(320, 180)],
                "Full SBS Cross-eye": [(640, 180)], "L and R files": [(320, 180), (320, 180)]}
        with tempfile.TemporaryDirectory() as tmp:
            for layout in FINAL_LAYOUTS:
                graph, labels = merge_all._layout_graph("[0:v]", layout)
                outs = [os.path.join(tmp, f"out{i}.gray") for i in range(len(labels))]
                cmd = ["ffmpeg", "-hide_banner", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x180:d=0.1",
                       "-filter_complex", graph]
                for label, out in zip(labels, outs):
                    cmd += ["-map", label, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", out]
                r = subprocess.run(cmd, capture_output=True)
                self.assertEqual(r.returncode, 0, (layout, r.stderr[-300:]))
                self.assertEqual([os.path.getsize(o) for o in outs], [w * h for w, h in want[layout]], layout)


class GammaTest(unittest.TestCase):
    """Auto 3D's gamma in the batch: the clip's closeness through 1.40 / 1.70 / 1.95 (user, 2026-11-16)."""

    def test_curve(self):
        import logging
        from core.splatting.batch_processing import BatchProcessor, ProcessingSettings
        settings = ProcessingSettings("", "", "", auto_gamma=True)
        bp = BatchProcessor.__new__(BatchProcessor)
        bp.logger = logging.getLogger("test")
        got = []
        for c in (0.0, 0.5, 1.0):
            vid = {}
            got.append(bp._auto_gamma(settings, c, vid, "clip"))
            self.assertEqual(vid["depth_gamma"], got[-1])
        self.assertEqual(got, [1.40, 1.70, 1.95])
        self.assertIsNone(bp._auto_gamma(ProcessingSettings("", "", ""), 0.5, {}, "clip"))   # off by default
        self.assertIsNone(bp._auto_gamma(settings, None, {}, "clip"))


if __name__ == "__main__":
    unittest.main()
