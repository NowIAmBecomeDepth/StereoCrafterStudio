"""Auto Convert doing more on its own (user, 2026-11-17): depth continuity across cuts, the HDR retag, each
merged scene checked, interlaced / variable frame rate warned about, test scenes first, a part of the movie,
recent movies and a dropped file, the taskbar's bar, what Pause now costs. Over the real adapters with the
stage fakes of test_autoconvert_adapters, the sequencer with test_autoconvert_sequencer's fake adapters, and
real FFmpeg for the scene check. Temp folders only.

    python -m unittest studio.tests.test_autoconvert_automation
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio.autoconvert import adapters as A  # noqa: E402
from studio.autoconvert import plan as PL  # noqa: E402
from studio.autoconvert import preflight as PF  # noqa: E402
from studio.autoconvert import project as P  # noqa: E402
from studio.autoconvert import simple  # noqa: E402
from studio.autoconvert import trialcut as TC  # noqa: E402
from studio.autoconvert.journal import Journal  # noqa: E402
from studio.autoconvert.plan import CLIP_STAGES, STAGES, Options  # noqa: E402
from studio.tests.test_autoconvert_adapters import FIVE, _Base, fake_build, write  # noqa: E402
from studio.tests.test_autoconvert_preflight import SDR_8BIT, runner  # noqa: E402
from studio.tests.test_autoconvert_sequencer import FIVE as SEQ_FIVE  # noqa: E402
from studio.tests.test_autoconvert_sequencer import SequencerTestBase  # noqa: E402
from studio.tests import test_autoconvert_simple as TS  # noqa: E402  (a module: its TestCases aren't run here)


# ---- the plan: times, test scenes ---------------------------------------------------------------------------

class PlanTest(unittest.TestCase):
    def test_times(self):
        for text, want in (("1:23:45", 5025.0), ("83:20", 5000.0), ("95", 95.0), ("95s", 95.0),
                           ("1h 20m 5s", 4805.0), ("2m", 120.0), ("", None), ("0:01.5", 1.5)):
            self.assertEqual(PL.parse_time(text), want, text)
        for bad in ("abc", "1:75", "-5"):
            with self.assertRaises(ValueError, msg=bad):
                PL.parse_time(bad)

    def test_time_problems(self):
        o = Options(source="m", project_dir="p", start_time="10:00", end_time="5:00")
        self.assertIn("The end time must come after the start time.", o.problems())
        self.assertTrue(any(p.startswith("Start time") for p in Options(source="m", project_dir="p",
                                                                         start_time="soon").problems()))
        self.assertEqual(Options(source="m", project_dir="p", start_time="1:00", end_time="").time_range(), (60.0, None))

    def test_a_test_run_is_its_scenes_every_step_nothing_joined(self):
        ten = [f"s{i}" for i in range(1, 11)]
        steps = PL.steps(Options(source="m", project_dir="p", trial=True, trial_scenes=2, order="groups"), ten[:2])
        self.assertEqual([(s.stage, s.clips) for s in steps],
                         [("scenecut", ())] + [(st, tuple(ten[:2])) for st in CLIP_STAGES])
        self.assertIn("Test scenes: from 1 to 3.", Options(source="m", project_dir="p", trial_scenes=4).problems())


# ---- a test run: its scenes through every step, then finished (no join) -----------------------------------

class TrialRunTest(SequencerTestBase):
    def test_finishes_after_merging(self):
        j = self.journal(trial=True, trial_scenes=2)
        seq = self.sequencer(self.adapters(scenecut={"made": SEQ_FIVE[:2]}))
        seq.begin(j)
        self.drive(seq)
        self.assertEqual(seq.state, "finished")
        self.assertEqual(self.log, [("scenecut", [])] + [(s, SEQ_FIVE[:2]) for s in CLIP_STAGES])
        self.assertEqual(simple.progress(j), 1.0, "a run with no join still reaches 100 %")


# ---- the test scenes themselves (trialcut.py) ------------------------------------------------------------

class TrialCutTest(unittest.TestCase):
    def test_moments_spread_through_the_movie(self):
        import random
        pts = TC.pick_points(6000.0, 3, random.Random(1))
        self.assertEqual(len(pts), 3)
        lo, hi = 0.05 * 6000, 0.95 * 6000
        band = (hi - lo) / 3
        for k, pt in enumerate(pts):
            self.assertTrue(lo + band * k < pt < lo + band * (k + 1), (k, pt))
        self.assertTrue(all(600 <= pt <= 900 for pt in TC.pick_points(6000.0, 3, random.Random(2), 600, 900)))
        self.assertNotEqual(pts, TC.pick_points(6000.0, 3, random.Random(3)), "random each try")

    def test_scenes_of_48_frames_or_more_first(self):
        win = (40.0, 160.0)
        # the moment's own scene is long enough: it
        self.assertEqual(TC.scene_span(100.0, [95.0, 104.0], 7200, 24, win), (95.0, 104.0))
        # its own is 24 frames: the nearest whole scene of 48 or more
        self.assertEqual(TC.scene_span(100.0, [99.5, 100.5, 101.0, 106.0], 7200, 24, win), (101.0, 106.0))
        # the nearest long one is only the window's cut-off edge (100.5-104): a whole one further off wins, its
        # 12 s nearest the moment
        self.assertEqual(TC.scene_span(100.0, [42.0, 54.0, 98.0, 99.5, 100.5], 7200, 24, (40.0, 104.0)), (86.0, 98.0))
        # a whole scene nearer than the edge: it
        self.assertEqual(TC.scene_span(100.0, [99.5, 100.5, 101.0, 104.0], 7200, 24, (40.0, 110.0)), (101.0, 104.0))
        # none that long: the longest there is
        self.assertEqual(TC.scene_span(100.0, [99.9, 100.2, 100.8], 7200, 24, (99.5, 101.0)), (100.2, 100.8))
        # a long scene: MAX_SCENE_S around the moment
        s, e = TC.scene_span(100.0, [50.0, 150.0], 7200, 24, win)
        self.assertEqual((e - s, s <= 100.0 < e), (TC.MAX_SCENE_S, True))

    def _film(self):
        """Three shots (3 s, 1 s, 3 s at 24 fps): cuts at frames 72 and 96."""
        tmp = tempfile.mkdtemp(prefix="ac-trialcut-")
        self.addCleanup(shutil.rmtree, tmp, True)
        movie = os.path.join(tmp, "Film.mkv")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=3",
                        "-f", "lavfi", "-i", "color=c=red:s=320x180:r=24:d=1",
                        "-f", "lavfi", "-i", "mandelbrot=s=320x180:r=24",
                        "-filter_complex", "[2:v]trim=duration=3,setpts=PTS-STARTPTS,format=yuv420p[c];"
                        "[0:v]format=yuv420p[a];[1:v]format=yuv420p[b];[a][b][c]concat=n=3:v=1[v]",
                        "-map", "[v]", "-c:v", "libx264", "-g", "12", movie], check=True)
        old = TC.pick_points
        TC.pick_points = lambda duration, n, rng, start=None, end=None: [3.5]
        self.addCleanup(setattr, TC, "pick_points", old)
        return tmp, movie

    def _cut_and_check(self, tmp, movie):
        """A moment in the 1 s shot (24 frames) gets a whole 3 s neighbour; frame-exact, 10-bit HEVC, named as
        Scene Cut's clips; a resume keeps what is cut."""
        out = os.path.join(tmp, "src")
        made = TC.make(movie, out, tmp, 1, threading.Event(), auto_crop=False)
        self.assertEqual([os.path.basename(m) for m in made], ["Film-Scene-0001.mp4"])
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                            "stream=codec_name,pix_fmt,nb_read_frames", "-of", "json", made[0]],
                           capture_output=True, text=True, check=True)
        s = json.loads(r.stdout)["streams"][0]
        self.assertEqual((s["codec_name"], s["pix_fmt"]), ("hevc", "yuv420p10le"))
        self.assertEqual(int(s["nb_read_frames"]), 72, "one whole 3 s shot, not the 1 s one the moment fell in")
        mtime = os.path.getmtime(made[0])
        TC.make(movie, out, tmp, 1, threading.Event(), auto_crop=False)
        self.assertEqual(os.path.getmtime(made[0]), mtime, "a resume keeps a scene already cut")

    def _patch(self, obj, name, value):
        old = getattr(obj, name)
        setattr(obj, name, value)
        self.addCleanup(setattr, obj, name, old)

    def test_cut_from_a_real_movie_autoshot_cuts(self):
        """AutoShot's cuts pick the scene; FFmpeg's scdet never runs (user, 2026-12-18: scdet missed dissolves and
        a scope film's hard cuts)."""
        tmp, movie = self._film()
        asked = []

        def cuts(self_, mv, start, length, fps, stop):
            asked.append((round(start, 3), round(length, 3)))
            return [3.0, 4.0]
        self._patch(TC.AutoShot, "cuts", cuts)
        self._patch(TC, "find_cuts", lambda *a, **k: self.fail("scdet ran though AutoShot had the cuts"))
        self._cut_and_check(tmp, movie)
        self.assertEqual(len(asked), 1, "the window looked at once; the resume looks at none")
        self.assertEqual(asked[0][0], 0.0)

    def test_cut_from_a_real_movie_scdet_when_autoshot_cant(self):
        tmp, movie = self._film()
        self._patch(TC.AutoShot, "cuts", lambda self_, *a: None)
        self._cut_and_check(tmp, movie)

    def test_autoshot_window_is_frame_exact(self):
        """The frames AutoShot reads are the ones cut_command would cut: frame k of the window is frame first + k
        (the red shot is the movie's frames 72..95)."""
        tmp, movie = self._film()
        import numpy as np
        got = np.concatenate(list(TC.window_frames(movie, 60, 48, 24.0, threading.Event())))
        self.assertEqual(len(got), 48)
        red = [k for k, f in enumerate(got) if f[..., 0].mean() > 200 and f[..., 1].mean() < 40]
        self.assertEqual((red[0], red[-1], len(red)), (12, 35, 24))

    def test_cuts_snap_to_the_sharpest_frame(self):
        """AutoShot's peak on the old shot's last frame moves to the new shot's first (user, 2026-12-18: a test
        scene opened on a frame of the shot before); at most SNAP_RADIUS frames; a peak already right stays."""
        import numpy as np
        f = np.zeros((40, 27, 48, 3), np.uint8)
        f[11:] = 90                                 # a cut at 11 (frame 11 is the new shot's first)
        f[30:] = 200                                # and one at 30
        chunks = [f[:25], f[25:]]
        self.assertEqual(TC.snap_cuts([10, 30], chunks), [11, 30])
        self.assertEqual(TC.snap_cuts([9], chunks), [11], "two frames off: still found")
        self.assertEqual(TC.snap_cuts([10], []), [10])

    def test_autoshot_peaks_to_movie_seconds_and_fallback(self):
        """A peak at window frame f is a cut at (first + f) / fps; one at frame 0 is the window's edge, not a
        cut. AutoShot failing to load: None, and None for every window after (scdet instead), nothing held."""
        import numpy as np
        from core.scenecut import detection as D
        preds = np.zeros(240)
        preds[[0, 50, 51, 130]] = [0.9, 0.5, 0.8, 0.3]
        loads = []
        self._patch(D, "_autoshot_load_model", lambda w, d: loads.append(w) or ("model", "cpu"))
        self._patch(D, "_autoshot_predict_from_stream",
                    lambda gen, model, device, abort_flag=None: (preds, len(preds)))
        shots = TC.AutoShot()
        self.assertEqual(shots.cuts("m.mkv", 100.0, 10.0, 24.0, threading.Event()),
                         [round(2451 / 24, 6), round(2530 / 24, 6)])
        shots.cuts("m.mkv", 200.0, 10.0, 24.0, threading.Event())
        self.assertEqual(len(loads), 1, "loaded once for every window")
        shots.close()
        self.assertIsNone(shots.model)

        def broken(w, d):
            raise FileNotFoundError("no weights")
        self._patch(D, "_autoshot_load_model", broken)
        shots = TC.AutoShot()
        self.assertIsNone(shots.cuts("m.mkv", 100.0, 10.0, 24.0, threading.Event()))
        self.assertTrue(shots.failed)
        self.assertIsNone(shots.cuts("m.mkv", 200.0, 10.0, 24.0, threading.Event()))
        # a stop during the read: Stopped, not the scdet fallback
        self._patch(D, "_autoshot_load_model", lambda w, d: ("model", "cpu"))

        def stopped(gen, model, device, abort_flag=None):
            abort_flag.set()
            raise InterruptedError
        self._patch(D, "_autoshot_predict_from_stream", stopped)
        shots = TC.AutoShot()
        with self.assertRaises(TC.Stopped):
            shots.cuts("m.mkv", 100.0, 10.0, 24.0, threading.Event())
        self.assertFalse(shots.failed)


class TrialFramesTest(unittest.TestCase):
    def test_the_estimate_reads_the_cut_scenes(self):
        """controller._trial_frames: each test scene's frames from trialcut's record (user, 2026-12-18: the run's
        estimate guessed 288 frames for 657), None before they are cut."""
        import types
        from studio.autoconvert.controller import _trial_frames
        tmp = tempfile.mkdtemp(prefix="ac-trialframes-")
        self.addCleanup(shutil.rmtree, tmp, True)
        j = types.SimpleNamespace(options=types.SimpleNamespace(project_dir=tmp))
        self.assertIsNone(_trial_frames(j))
        with open(os.path.join(tmp, TC.TRIAL_RECORD), "w", encoding="utf-8") as f:
            json.dump({"movie": "m.mkv", "picks": [1, 2, 3], "scenes": []}, f)
        self.assertIsNone(_trial_frames(j))
        with open(os.path.join(tmp, TC.TRIAL_RECORD), "w", encoding="utf-8") as f:
            json.dump({"movie": "m.mkv", "picks": [1, 2, 3], "scenes": [{"scene": 1, "frames": 81},
                       {"scene": 2, "frames": 288}, {"scene": 3, "frames": 288}]}, f)
        self.assertEqual(_trial_frames(j), [81, 288, 288])


class MovieFolderTest(unittest.TestCase):
    """Each movie in a folder of its own inside the Output folder (user, 2026-12-19: "auto mode > <movie> > stage
    folders and output movie"); a run already straight in the folder carries on there."""

    def test_folders(self):
        from studio.autoconvert.controller import auto_project, movie_folder
        tmp = tempfile.mkdtemp(prefix="ac-moviefolder-")
        self.addCleanup(shutil.rmtree, tmp, True)
        out = tmp.replace("\\", "/") + "/auto mode"
        movie = "C:/Films/Marvel One-Shot_ Team Thor_ Part 1.mp4"
        self.assertEqual(movie_folder(out, movie), out + "/Marvel One-Shot_ Team Thor_ Part 1")
        self.assertEqual(movie_folder(out + "/", movie), out + "/Marvel One-Shot_ Team Thor_ Part 1")
        self.assertEqual(movie_folder(auto_project(movie), movie), auto_project(movie), "the default beside it")
        self.assertEqual(movie_folder(out + "/Marvel One-Shot_ Team Thor_ Part 1", movie),
                         out + "/Marvel One-Shot_ Team Thor_ Part 1", "already the movie's")
        self.assertEqual(movie_folder("", movie), "")
        self.assertEqual(movie_folder(out, ""), out)
        # a run of this movie straight in the Output folder (before 2026-12-19): it stays there; another movie's
        # run there doesn't keep this one out of its own folder
        os.makedirs(out)
        with open(os.path.join(out, ".studio_autorun.json"), "w", encoding="utf-8") as f:
            json.dump({"options": {"source": movie}}, f)
        self.assertEqual(movie_folder(out, movie), out)
        other = "C:/Films/Another.mkv"
        self.assertEqual(movie_folder(out, other), out + "/Another")


class TrialSceneCutTest(_Base):
    def test_only_the_test_scenes_scene_cut_never_runs(self):
        calls = []

        def fake_make(movie, out_dir, record_dir, n, stop, auto_crop=True, start=None, end=None):
            calls.append((n, auto_crop))
            return [write(f"{out_dir}/Movie-Scene-{k:04d}.mp4") for k in range(1, n + 1)]
        fk = self.fakes()
        ad = A.SceneCutAdapter(fk["scenecut"], self.shell, self.project, self.options(trial=True, trial_scenes=3),
                               trial_fn=fake_make)
        self.run_stage(ad, [])
        self.assertEqual(calls, [(3, True)])
        self.assertEqual(ad.clips(), FIVE[:3])
        self.assertNotIn(("start",), [c[:1] for c in fk["scenecut"].calls], "Scene Cut itself never started")


# ---- Prepare: the screen plane held across cuts ------------------------------------------------------------

def per_clip_estimate(values):
    """(average, peak) by clip: {clip number: (avg, peak)}."""
    def est(rgb, depth, process_length, gamma, fallback, stop_event):
        n = int(os.path.basename(rgb).split("-")[-1].split(".")[0])
        return values[n] + (None, None)
    return est


class ContinuityTest(_Base):
    def setUp(self):
        super().setUp()
        self.fk = self.fakes()
        for c in FIVE[:3]:
            write(f"{self.dirs['source']}/finished/{c}.mp4")
            write(f"{self.dirs['depth']}/{c}_depth.mp4")

    def planes(self, **opts):
        values = {1: (0.2, 0.2), 2: (0.8, 0.8), 3: (0.5, 0.5)}     # 3: nothing found (= the page's 0.5)
        ad = A.PrepareAdapter(self.fk["splatting"], self.shell, self.project,
                              self.options(convergence_mode="Average", **opts), estimate=per_clip_estimate(values))
        self.assertEqual(self.run_stage(ad, FIVE[:3]), {c: ("done", "") for c in FIVE[:3]})
        out = []
        for c in FIVE[:3]:
            with open(f"{self.dirs['depth']}/{c}_depth.fssidecar", encoding="utf-8") as f:
                out.append(round(json.load(f)["convergence_plane"], 4))
        return out

    def test_held_within_a_step_and_nothing_found_takes_the_scene_before(self):
        self.assertEqual(self.planes(), [0.2, 0.35, 0.35])

    def test_off_each_scene_its_own(self):
        self.assertEqual(self.planes(smooth_cuts=False), [0.2, 0.8, 0.5])


# ---- HDR retag ---------------------------------------------------------------------------------------------

class HdrRetagTest(_Base):
    def setUp(self):
        super().setUp()
        old = A._probe
        A._probe = lambda path: {"color_transfer": "smpte2084"}
        A._hdr_cache.clear()
        self.addCleanup(setattr, A, "_probe", old)
        self.addCleanup(A._hdr_cache.clear)

    def tags_after(self, **opts):
        fk = self.fakes()
        for stage, cls in (("splatting", A.SplattingAdapter), ("inpainting", A.InpaintingAdapter),
                           ("merging", A.MergingAdapter)):
            cls(fk[stage], self.shell, self.project, self.options(**opts)).prepare_stage()
        return (fk["splatting"]._map.value("color_tags_mode"), fk["inpainting"]._map.value("color_tags"),
                fk["merging"]._map.value("color_tags"))

    def test_every_step_tagged_rec709(self):
        self.assertEqual(self.tags_after(), ("BT.709 L", "BT.709 L", "BT.709 L"))

    def test_off_the_stages_own(self):
        self.assertEqual(self.tags_after(hdr_retag=False), ("Auto", "Auto", "Auto"))

    def test_sdr_movie_left_alone(self):
        A._probe = lambda path: {"color_transfer": "bt709"}
        A._hdr_cache.clear()
        self.assertEqual(self.tags_after(), ("Auto", "Auto", "Auto"))

    def test_the_finished_video(self):
        for c in FIVE[:2]:
            write(f"{self.dirs['source']}/finished/finished/{c}.mp4")
            write(f"{self.dirs['merged']}/{c}_1920_merged_full_sbs.mp4")
        for retag, want in ((True, "bt709"), (False, None)):
            seen = []

            def build(info, opts, override, stop, on_build):
                seen.append(dict(opts))
                return fake_build([])(info, opts, override, stop, on_build)
            ad = A.FinalAdapter(self.fakes()["merging"], self.shell, self.project, self.options(hdr_retag=retag),
                                build_fn=build)
            self.run_stage(ad, [])
            self.assertEqual((seen[0].get("color_tags"), seen[0].get("stereo_tag")), (want, True), retag)


# ---- each merged scene checked -------------------------------------------------------------------------------

def _video(path, frames, src="testsrc2=s=160x90:r=24"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", src,
                    "-frames:v", str(frames), "-c:v", "libx264", "-pix_fmt", "yuv420p", path], check=True)
    return path


class SceneCheckTest(_Base):
    def test_real_videos(self):
        d = os.path.join(self.root, "videos")
        src = _video(os.path.join(d, "src.mp4"), 24)
        self.assertEqual(A.check_scene(_video(os.path.join(d, "ok.mp4"), 24), src, _video(os.path.join(d, "dep.mp4"), 24)), "")
        self.assertIn("12 frames where the scene has 24", A.check_scene(_video(os.path.join(d, "short.mp4"), 12), src, ""))
        flat = _video(os.path.join(d, "flat.mp4"), 24, "color=c=gray:s=160x90:r=24")
        self.assertIn("flat", A.check_scene(os.path.join(d, "ok.mp4"), src, flat))
        # a flat picture (a black scene) may have a flat map: not failed
        black = _video(os.path.join(d, "black.mp4"), 24, "color=c=black:s=160x90:r=24")
        self.assertEqual(A.check_scene(os.path.join(d, "ok.mp4"), black, flat), "")
        self.assertEqual(A.check_scene("nothing.mp4", "nothing.mp4", ""), "", "what can't be read never fails")

    def test_a_scene_turned_down_stays_in_2d(self):
        calls = []
        old = A.check_scene
        A.check_scene = lambda m, s, d: calls.append(m) or ("Its depth map came out flat, so it would have no 3D."
                                                            if "0002" in m else "")
        self.addCleanup(setattr, A, "check_scene", old)
        for c in FIVE[:3]:
            write(f"{self.dirs['source']}/finished/finished/{c}.mp4")
            write(f"{self.dirs['merged']}/{c}_1920_merged_full_sbs.mp4")
        ad = A.MergingAdapter(self.fakes()["merging"], self.shell, self.project, self.options())
        res = ad.results(FIVE[:3])
        self.assertEqual(res[FIVE[1]], ("failed", "Its depth map came out flat, so it would have no 3D."))
        self.assertEqual((res[FIVE[0]], res[FIVE[2]]), (("done", ""), ("done", "")))
        self.assertEqual(len(calls), 3)
        ad.results(FIVE[:3])
        self.assertEqual(len(calls), 3, "each merged file is checked once")
        fin = A.FinalAdapter(self.fakes()["merging"], self.shell, self.project, self.options())
        self.assertEqual([s["stem"] for s in fin.scan()["missing"]], [FIVE[1]], "the join puts its 2D picture in")
        off = A.MergingAdapter(self.fakes()["merging"], self.shell, self.project, self.options(check_scenes=False))
        self.assertEqual(off.results(FIVE[1:2]), {FIVE[1]: ("done", "")})


# ---- a part of the movie ---------------------------------------------------------------------------------

class PartOfTheMovieTest(_Base):
    def setUp(self):
        super().setUp()
        old = P.clip_seconds
        P.clip_seconds = lambda path: 10.0                        # five scenes of 10 s: 0, 10, 20, 30, 40
        self.addCleanup(setattr, P, "clip_seconds", old)
        for c in FIVE:
            write(f"{self.dirs['source']}/{c}.mp4")

    def test_scene_times_and_the_range(self):
        rows = P.scene_times(self.project, self.movie)
        self.assertEqual([(r[0], r[3], r[4]) for r in rows], [(c, 10.0 * i, 10.0) for i, c in enumerate(FIVE)])
        self.assertEqual([r[0] for r in P.in_range(rows, 15, 32)], FIVE[1:4])
        self.assertEqual([r[0] for r in P.in_range(rows, None, 10)], FIVE[:1])
        self.assertEqual(len(P.in_range(rows, None, None)), 5)

    def test_scene_cut_hands_on_only_those(self):
        sc = A.SceneCutAdapter(self.fakes()["scenecut"], self.shell, self.project,
                               self.options(start_time="0:15", end_time="0:32"))
        with open(sc.record_path, "w", encoding="utf-8") as f:
            json.dump({"movie": self.movie.replace("\\", "/"), "scenes": 5}, f)
        self.assertEqual(sc.clips(), FIVE[1:4])
        sc = A.SceneCutAdapter(self.fakes()["scenecut"], self.shell, self.project,
                               self.options(start_time="5:00"))
        self.assertEqual(sc.clips(), [])
        self.assertIn("No scene falls between", sc.problem())

    def test_the_join_and_its_sound(self):
        for c in FIVE:
            write(f"{self.dirs['merged']}/{c}_1920_merged_full_sbs.mp4")
        seen = []

        def build(info, opts, override, stop, on_build):
            seen.append((dict(opts), [s["stem"] for s in info["scenes"]]))
            return fake_build([])(info, opts, override, stop, on_build)
        ad = A.FinalAdapter(self.fakes()["merging"], self.shell, self.project,
                            self.options(start_time="15", end_time="32"), build_fn=build)
        self.run_stage(ad, [])
        opts, stems = seen[0]
        self.assertEqual(stems, FIVE[1:4])
        self.assertEqual((opts["audio_start"], opts["audio_duration"]), (10.0, 30.0))


# ---- the checklist: interlaced and variable frame rate ---------------------------------------------------

class ScanWarningTest(unittest.TestCase):
    def probe(self, **video):
        data = json.loads(json.dumps(SDR_8BIT))
        data["streams"][0].update(video)
        return PF.probe_source("C:/films/a.mp4", run=runner(data))

    def test_read_and_warned(self):
        facts = self.probe(field_order="tt")
        self.assertTrue(facts["interlaced"])
        self.assertIn("interlaced", PF.check_scan(facts).detail)
        self.assertEqual(PF.check_scan(facts).state, "warn")
        facts = self.probe(avg_frame_rate="23/1", r_frame_rate="30/1")
        self.assertTrue(facts["vfr"])
        self.assertIn("frame rate varies", PF.check_scan(facts).detail)
        facts = self.probe(field_order="progressive")
        self.assertEqual((facts["interlaced"], facts["vfr"], PF.check_scan(facts).state), (False, False, "ok"))

    def test_hdr_row_says_it_is_taken_care_of(self):
        hdr = {"color_transfer": "smpte2084"}
        self.assertEqual(PF.check_hdr(hdr).state, "warn")
        self.assertEqual(PF.check_hdr(hdr, retag=True).state, "ok")


# ---- Pause now, in words ---------------------------------------------------------------------------------

class PauseNowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ac-pausenow-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_each_stage(self):
        j = Journal.create(Options(source=os.path.join(self.tmp, "m.mkv"), project_dir=os.path.join(self.tmp, "p")))
        self.assertIn("depth map being made is lost", simple.pause_now_note(j, "depthcrafter"))
        self.assertIn("last saved chunk", simple.pause_now_note(j, "inpainting"))
        self.assertIn("scene in hand starts again", simple.pause_now_note(j, "splatting"))
        j2 = Journal.create(Options(source=os.path.join(self.tmp, "m.mkv"), project_dir=os.path.join(self.tmp, "q"),
                                    dc_segments=True))
        self.assertIn("Only the DepthCrafter window", simple.pause_now_note(j2, "depthcrafter"))
        self.assertIn("pause_now", simple.facts(j))


# ---- each scene its own bar on the strip ----------------------------------------------------------------

class StripShareTest(TS._Temp):
    run_file = TS.ScenesTest.run_file

    def test_each_scene_says_how_far_it_is(self):
        """s01-s04 merged but s03 failed in Splatting; s05-s06 depth + prepare; s07 in hand, nothing done yet."""
        got = {s["clip"]: s["done"] for s in simple.scenes(self.run_file())}
        self.assertEqual((got["s01"], got["s03"], got["s05"], got["s07"], got["s10"]), (1.0, 0.0, 0.4, 0.0, 0.0))


# ---- recent movies, a dropped file, Try a few scenes, the taskbar ------------------------------------------

class SetupExtrasTest(TS._Temp):
    make = TS.ModeTest.make             # ModeTest's controller, without running its tests again
    fill = TS.ModeTest.fill

    def test_recent_movies_newest_first_and_kept(self):
        ac = self.make()
        other = os.path.join(self.tmp, "Movies", "Other.mkv")
        Path(other).write_bytes(b"x")
        ac.setOption("source", self.movie)
        ac.setOption("source", other)
        ac.setOption("source", self.movie)
        rows = ac.property("recentMovies")
        self.assertEqual([r["path"] for r in rows], [p.replace("\\", "/") for p in (self.movie, other)])
        self.assertTrue(rows[0]["current"] and not rows[1]["current"])
        self.assertEqual(rows[1]["title"], "Other")
        again = self.make()                                   # kept across sessions, the mode too
        self.assertEqual(len(again.property("recentMovies")), 2)
        again.forgetRecent(other)
        self.assertEqual([r["path"] for r in self.make().property("recentMovies")], [self.movie.replace("\\", "/")])

    def test_a_dropped_file(self):
        ac = self.make()
        from PySide6.QtCore import QUrl
        self.assertTrue(ac.dropMovie(QUrl.fromLocalFile(self.movie).toString()))
        self.assertEqual(ac.property("options")["source"], self.movie.replace("\\", "/"))
        note = os.path.join(self.tmp, "notes.txt")
        Path(note).write_text("x")
        self.assertFalse(ac.dropMovie(note))
        self.assertEqual(self.messages[-1][1], "Not a movie")

    def test_a_test_run_has_its_own_folder(self):
        # "<movie> (test)" beside the project, no date (user, 2026-12-14); a used one gives "(test 2)"
        from studio.autoconvert.controller import trial_project
        project = os.path.join(self.tmp, "Film 3D")
        got = trial_project(project + "/", os.path.join(self.tmp, "Movies", "Film.mkv"))
        self.assertEqual(got, os.path.join(self.tmp, "Film (test)").replace("\\", "/"))
        os.makedirs(got)
        self.assertEqual(trial_project(project, "Film.mkv"), got, "an empty one is used")
        Path(got, "run.json").write_text("{}")
        self.assertEqual(trial_project(project, "Film.mkv"), os.path.join(self.tmp, "Film (test 2)").replace("\\", "/"))

    def test_try_a_few_scenes_is_for_one_start(self):
        ac = self.make()
        self.fill(ac)
        ac.tryScenes()
        self.assertTrue(ac.property("options")["trial"])
        ac.convert()
        self.assertFalse(ac.property("options")["trial"], "a plain Convert is a whole run")

    def test_the_taskbar_follows_the_run(self):
        ac = self.make()
        got = []
        ac.taskbarChanged.connect(lambda: got.append((ac.property("taskbarState"), ac.property("taskbarValue"))))
        j = Journal.create(Options(source=self.movie, project_dir=self.project))
        j.begin_step(0)
        j.set_clips(["a", "b"])
        j.finish_step(0)
        for c in ("a", "b"):
            j.mark_clip("depthcrafter", c, "done")
        ac._journal = j
        for state, want in (("running", "normal"), ("paused", "paused"), ("attention", "error"), ("finished", "")):
            ac._run = dict(ac._run, state=state)
            ac._sync_scenes()
            self.assertEqual(ac.property("taskbarState"), want, state)
        self.assertGreater(got[0][1], 0.0)


if __name__ == "__main__":
    unittest.main()
