"""Auto Convert's stage adapters (studio/autoconvert/adapters.py) over fake stage controllers that have the
real ones' surface -- the same method, property and signal names -- and make their files on disk with the
real naming and the real "finished" moves: each stage put on the project's Whole entry and given the run's
options through its own value-changed path; each start mapping clip ids to the stage's own listed paths;
results for done / failed / absent / a .part beside; busy reported until first read (and not after a
refused start); soft and hard stops; DepthCrafter's prompts answered; Merging's missing originals never
waited on; Prepare in every convergence mode and both strength modes, its record, a changed depth map
redone, a stop between clips; build() and settings_checks(); and the real Sequencer + Journal driving all
seven to "finished" in both orders, with a pause and a resume from a reloaded run file.

No model, no GPU, no real stage: CUDA hidden, temp folders only, Studio's settings and the job record
redirected, the user's last_jobs.json untouched.

Why there is no "'torch' not in sys.modules" check: core/__init__.py imports core.common eagerly (it brings
torch in before decord, an order that matters), so any core.* import -- core.ui.chapters, which every
project path goes through -- imports torch. What is checked instead: CUDA was never initialised and the
convergence model's code (core.splatting.convergence, dependency.convergence_estimator) was never imported.

    python -m unittest studio.tests.test_autoconvert_adapters
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio import settings_store  # noqa: E402
from core.ui import chapters, job_handoff  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="autoconvert-adapters-")
# studio.tests' own redirect: put back at the end, so a later module of a full run doesn't point at this module's
# removed folder (not "what was there before": in a full run that can be another module's folder, removed too)
_BEFORE = (Path(os.environ["STEREOCRAFTER_TEST_CONFIG_DIR"]), os.environ["STEREOCRAFTER_TEST_RECORD_PATH"])
settings_store.CONFIG_DIR = Path(_TMP) / "config"
job_handoff._RECORD_PATH = os.path.join(_TMP, "last_jobs.json")
_REAL_RECORD = REPO / "last_jobs.json"
_REAL_BEFORE = _REAL_RECORD.read_bytes() if _REAL_RECORD.is_file() else None

from PySide6.QtCore import QObject, Signal  # noqa: E402

from studio.tests._qt import app as _qt_app  # noqa: E402
from studio import chapter_paths, merge_all  # noqa: E402
from studio.autoconvert import adapters as A  # noqa: E402
from studio.autoconvert import project as P  # noqa: E402
from studio.autoconvert.journal import Journal  # noqa: E402
from studio.autoconvert.plan import STAGES, Options  # noqa: E402
from studio.autoconvert.sequencer import ACTIVE, Sequencer  # noqa: E402
from studio.clip_queue import inpaint_hires_of, merge_core_name  # noqa: E402
from studio.send_on import splat_base  # noqa: E402

_app = _qt_app()

FIVE = [f"Movie-Scene-{n:04d}" for n in range(1, 6)]


def fwd(p) -> str:
    return str(p).replace("\\", "/").rstrip("/")


def write(path: str, data: bytes = b"video") -> str:
    """A finished output, as the stages write one: <name>.part, then published whole."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)
    return fwd(path)


def to_finished(path: str, folder: str = "") -> str:
    folder = os.path.join(folder or os.path.dirname(path), "finished")
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, os.path.basename(path))
    os.replace(path, dest)
    return fwd(dest)


# ---- fakes with the real surface --------------------------------------------------------------------------

class FakeMap:
    """QQmlPropertyMap's surface: keys(), value(), insert()."""

    def __init__(self, values: Dict[str, Any]):
        self._d = dict(values)

    def keys(self):
        return list(self._d)

    def value(self, key):
        return self._d.get(key)

    def insert(self, key, value):
        self._d[key] = value


class FakeShell:
    """Shell's project surface as a movie's: projectFolder, addProject, listChapters, stagePaths (chapters'
    stage_paths, then chapter_paths.resolve -- what Shell.stagePaths does for a movie), stage chapters."""

    def __init__(self):
        self.projectFolder = ""
        self.added: List[str] = []
        self.saved: Dict[str, dict] = {}

    def addProject(self, path):
        self.added.append(fwd(path))
        return {"path": fwd(path), "show": False, "added": True}

    def listChapters(self):
        if not self.projectFolder or not os.path.isdir(self.projectFolder):
            return []
        return [{"num": n, "name": name} for n, name in chapters.list_entries(self.projectFolder)]

    def stagePaths(self, stage, num, name):
        return chapter_paths.resolve(stage, chapters.stage_paths(stage, self.projectFolder, num, name))

    def stageChapter(self, stage):
        return dict(self.saved.get(stage) or {})

    def setStageChapter(self, stage, chapter):
        self.saved[stage] = dict(chapter or {})


class FakeStage(QObject):
    """What every stage controller has: settings in _map, _values(), _on_value_changed (the page's path),
    refreshChapters / pickChapter over the shell, a toast signal and a busy flag. The job runs on busy reads:
    `ticks` reads after a start it does its work (files on disk) and goes idle."""

    toast = Signal(str, str, str)
    STAGE = ""
    FIELDS = ()                          # (stage_paths role, settings key)
    DEFAULTS: Dict[str, Any] = {}

    def __init__(self, shell: FakeShell, ticks: int = 2):
        super().__init__()
        self._shell = shell
        self._map = FakeMap(self.DEFAULTS)
        self.changed: List[tuple] = []
        self.calls: List[tuple] = []
        self._chapters: list = []
        self._chapter_num = -1
        self._restoring = False
        self.ticks = ticks
        self._left = 0
        self._job = None
        self.soft = False
        self.refuse_with = ""            # a start refused with this error toast

    # the page's write path
    def _on_value_changed(self, key, value):
        self.changed.append((key, value))

    def _values(self):
        return {k: self._map.value(k) for k in self._map.keys()}

    def refreshChapters(self):
        self._chapters = self._shell.listChapters()

    def pickChapter(self, num):
        name = next((c["name"] for c in self._chapters if c["num"] == num), "")
        paths = self._shell.stagePaths(self.STAGE, num, name)
        for role, key in self.FIELDS:
            if paths.get(role):
                self._map.insert(key, paths[role].replace("\\", "/"))
        self._chapter_num = num
        self._shell.setStageChapter(self.STAGE, {"num": num, "name": name})
        if not self._restoring:
            self.toast.emit("info", "Chapter selected", name)

    # the job
    def _begin(self, job):
        if self.refuse_with:
            self.toast.emit("error", "Cannot start", self.refuse_with)
            return
        self._job = job
        self._left = self.ticks
        if self.ticks <= 0:
            self._end()

    def _end(self):
        job, self._job = self._job, None
        if job is not None:
            job()
        self.soft = False

    @property
    def busy(self):
        if self._job is None:
            return False
        if self._left > 0:
            self._left -= 1
            return True
        self._end()
        return False


class FakeSceneCut(FakeStage):
    message = Signal(str, str, str)
    STAGE = "scenecut"
    DEFAULTS = {"video_path": "", "output_dir": "", "split_video": False, "split_by_chapter": True,
                "detector_type": "AutoShot"}

    def __init__(self, shell, scenes: int = 5, **kw):
        super().__init__(shell, **kw)
        self.scenes = scenes
        self.gap = 0

    def pickChapter(self, num):
        if num == A.SCENECUT_WHOLE_MOVIE:
            paths = self._shell.stagePaths("scenecut", -1, "Whole Movie (all chapters)")
            self._map.insert("output_dir", paths["output"])
            self._map.insert("split_by_chapter", True)       # Whole Movie splits by chapter (the real pick)
            self._chapter_num = num
            return
        super().pickChapter(num)

    def videoChosen(self, path):
        self._map.insert("video_path", path)

    def start(self):
        self.calls.append(("start",))
        self._begin(self._split)

    def _split(self):
        assert self._map.value("split_video") and not self._map.value("split_by_chapter")
        stem = Path(self._map.value("video_path")).stem
        out = self._map.value("output_dir")
        n = 1 if self.soft else self.scenes
        for i in range(1, n + 1):
            if i != self.gap:
                write(os.path.join(out, f"{stem}-Scene-{i:04d}.mp4"))
        if not self.soft:
            self.message.emit("info", "Success", f"Done! Found {self.scenes} scenes.\nTook 1 s.")

    def is_busy(self):
        return self.busy

    def abort(self):
        self.calls.append(("abort",))
        self._job = None

    def abortAfterScenes(self):
        self.calls.append(("abortAfterScenes",))
        self.soft = True


class FakeDepthCrafter(FakeStage):
    promptRequested = Signal(str, str, bool)
    STAGE = "depthcrafter"
    FIELDS = (("input", "input_dir_or_file_var"), ("output", "output_dir"))
    DEFAULTS = {"input_dir_or_file_var": "", "output_dir": "", "window_size": 60, "overlap": 45,
                "process_as_segments_var": False, "merge_output_format_var": "mp4", "move_to_finished": True,
                "auto_resolution_var": True, "target_width": 640, "target_height": 384}

    def __init__(self, shell, **kw):
        super().__init__(shell, **kw)
        self.prompts: List[tuple] = []           # (title, allow_cancel) asked on the next job
        self.answers: List[int] = []
        self.fail = set()
        self.shape_sizes: List[Any] = []         # each start's shape_sizes (None: not passed)

    def start(self, only=None, test=False, shape_sizes=None):
        self.calls.append(("start", list(only or [])))
        self.shape_sizes.append(shape_sizes)
        assert only, "Auto Convert must never start the whole folder"
        self._begin(lambda: self._run(list(only)))

    def _run(self, only):
        for title, cancel in self.prompts:
            self.promptRequested.emit(title, "?", cancel)
        self.prompts = []
        inp, out = self._map.value("input_dir_or_file_var"), self._map.value("output_dir")
        for p in (only[:1] if self.soft else only):
            stem = os.path.splitext(os.path.basename(p))[0]
            if stem in self.fail:
                os.makedirs(os.path.join(inp, "failed"), exist_ok=True)
                os.replace(p, os.path.join(inp, "failed", os.path.basename(p)))
                continue
            write(os.path.join(out, f"{stem}_depth.mp4"))
            to_finished(p, inp)

    def answerPrompt(self, code):
        self.answers.append(code)

    def cancel(self):
        self.calls.append(("cancel",))
        self._job = None

    def cancelAtSafePoint(self):
        self.calls.append(("cancelAtSafePoint",))
        self.soft = True


class FakeSplatting(FakeStage):
    STAGE = "splatting"
    FIELDS = (("source", "input_source_clips"), ("depth", "input_depth_maps"), ("output", "output_splatted"))
    DEFAULTS = {"input_source_clips": "", "input_depth_maps": "", "output_splatted": "", "multi_map": True,
                "enable_full_res": False, "enable_low_res": False, "auto_strength": False,
                "auto_strength_min": "10.0", "auto_strength_mid": "40.0", "auto_strength_max": "80.0",
                "max_disp": "30.0", "zero_disparity_anchor": "0.5", "pre_res_width": "1920", "pre_res_height": "1080",
                "low_res_auto_size": True, "depth_gamma": "1.25", "process_length": "-1", "splat_backend": "SC",
                "depth_dilate_size_x": "3.5", "depth_blur_size_x": "5", "boost_amount": 0.0,
                "frame_break_bars": 0.0, "border_width": "0.0", "border_bias": "0.0", "rain_mode": "off",
                "auto_border_L": "0.0", "auto_border_R": "0.0", "move_to_finished": True, "dnxhr_fullres_split": True,
                "color_tags_mode": "Auto"}

    def __init__(self, shell, **kw):
        super().__init__(shell, **kw)
        self.sidecars_read: Dict[str, dict] = {}
        self._stop_after = False
        self.shape_sizes: List[Any] = []

    @property
    def stopAfterClip(self):
        return self._stop_after

    def startOnly(self, paths, shape_sizes=None, auto_gamma=None):
        self.auto_gamma = auto_gamma
        self.calls.append(("startOnly", list(paths)))
        self.shape_sizes.append(shape_sizes)
        self._stop_after = False
        self._begin(lambda: self._run(list(paths)))

    def _run(self, paths):
        from studio.clip_queue import splat_pairs
        pairs = dict(splat_pairs(self._values()))
        out = self._map.value("output_splatted")
        for v in (paths[:1] if self._stop_after else paths):
            stem = os.path.splitext(os.path.basename(v))[0]
            depth = pairs[v]
            sidecar = os.path.join(os.path.dirname(depth), f"{stem}_depth.fssidecar")
            if os.path.isfile(sidecar):
                with open(sidecar, encoding="utf-8") as f:
                    self.sidecars_read[stem] = json.load(f)
                to_finished(sidecar)
            write(os.path.join(out, "hires", f"{stem}_1920_splatted2.mp4"))
            write(os.path.join(out, "lowres", f"{stem}_1920_splatted2.mp4"))
            to_finished(v)
            to_finished(depth)

    def toggleStopAfterClip(self):
        self.calls.append(("toggleStopAfterClip",))
        if self._job is not None:
            self._stop_after = not self._stop_after

    def stop(self):
        self.calls.append(("stop",))
        self._job = None


class FakeInpainting(FakeStage):
    STAGE = "inpainting"
    FIELDS = (("lowres", "input_folder"), ("hires", "hires_blend_folder"), ("output", "output_folder"))
    DEFAULTS = {"input_folder": "", "hires_blend_folder": "", "output_folder": "", "num_inference_steps": "10",
                "tile_num": "2", "frames_chunk": "25", "frame_overlap": "5", "original_input_blend_strength": "0.1",
                "output_crf": "23", "process_length": "-1", "single_clip_id": "", "guidance_scale": "1.0",
                "move_to_finished": True, "dnxhr_fullres_split": True, "color_tags": "Auto", "skip_hires_blend": False}

    def _start(self, only, test=False):
        self.calls.append(("_start", list(only or [])))
        assert only, "Auto Convert must never start the whole folder"
        self._begin(lambda: self._run(list(only)))

    def _run(self, only):
        inp, hires, out = (self._map.value(k) for k in ("input_folder", "hires_blend_folder", "output_folder"))
        for p in (only[:1] if self.soft else only):
            base = splat_base(p)
            write(os.path.join(out, f"{base}_1920_inpainted_right_eye.mp4"))
            hi = inpaint_hires_of(p, hires)
            to_finished(p, inp)
            if hi:
                to_finished(hi, hires)

    def stop(self):
        self.calls.append(("stop",))
        self._job = None

    def stopAtChunk(self):
        self.calls.append(("stopAtChunk",))
        self.soft = True


class FakeMerging(FakeStage):
    message = Signal(str, str, str)
    missingOriginals = Signal(str, str)
    STAGE = "merging"
    FIELDS = (("inpainted", "inpainted_folder"), ("original", "original_folder"), ("mask", "mask_folder"),
              ("output", "output_folder"))
    DEFAULTS = {"inpainted_folder": "", "original_folder": "", "mask_folder": "", "output_folder": "",
                "output_format": "Full SBS (Left-Right)", "resume": False, "mergeall_container": "MKV",
                "dnxhr_fullres_split": True, "color_tags": "Auto", "pad_to_16_9": True}

    def __init__(self, shell, **kw):
        super().__init__(shell, **kw)
        self._asked_missing: List[str] = []
        self.cancelled = 0
        self._stop_after = False

    @property
    def stopAfterClip(self):
        return self._stop_after

    def is_busy(self):
        return self.busy

    def start(self, only=None, test=False):
        self.calls.append(("start", list(only or [])))
        assert only, "Auto Convert must never start the whole folder"
        from core.common.sidecar_manager import find_video_by_core_name
        orig = self._map.value("original_folder")
        missing = [merge_core_name(p) for p in only if not find_video_by_core_name(orig, merge_core_name(p))]
        if missing:
            self._asked_missing = missing
            self.missingOriginals.emit("No original for some clips", f"No original for {', '.join(missing)}.")
            return
        self._stop_after = False
        self._begin(lambda: self._run(list(only)))

    def _run(self, only):
        out = self._map.value("output_folder")
        for p in (only[:1] if self._stop_after else only):
            write(os.path.join(out, f"{merge_core_name(p)}_1920_merged_full_sbs.mp4"))

    def cancelWithoutOriginals(self):
        self.cancelled += 1
        self._asked_missing = []

    def toggleStopAfterClip(self):
        self.calls.append(("toggleStopAfterClip",))
        if self._job is not None:
            self._stop_after = not self._stop_after

    def stop(self):
        self.calls.append(("stop",))
        self._job = None


def fake_build(log: List[dict]):
    """Merge All's build stand-in: writes the movie file where Build.run would publish it."""
    def run(info, opts, override, stop, on_build):
        log.append({"override": override, "scenes": [s["stem"] for s in info["scenes"]],
                    "black": [s["stem"] for s in info["scenes"] if not s["kind"]], "audio": opts.get("audio_file")})
        outs = merge_all.output_paths(info, opts)
        for o in outs:
            write(o, b"movie")
        return {"outputs": outs, "frames": 1, "black": 0, "way": "pipe", "short": []}
    return run


def fake_estimate(avg=0.3, peak=0.7, calls=None, gate=None):
    def est(rgb, depth, process_length, gamma, fallback, stop_event):
        if calls is not None:
            calls.append((os.path.basename(rgb), process_length, gamma, fallback))
        if gate is not None:
            gate.wait(5)
        return avg, peak, None, None
    return est


# ---- the common setup -------------------------------------------------------------------------------------

class DepthCrafterSegmentsTest(unittest.TestCase):
    """Auto Convert's "DepthCrafter: Process as Segments" box (user, 2026-11-16)."""

    def setUp(self):
        _Base.setUp(self)

    options, fakes = (lambda self, **kw: _Base.options(self, **kw)), (lambda self, **kw: _Base.fakes(self, **kw))

    def test_the_run_sets_it_either_way(self):
        fk = self.fakes()
        dc = fk["depthcrafter"]
        A.DepthCrafterAdapter(dc, self.shell, self.project, self.options(dc_segments=True)).prepare_stage()
        self.assertIs(dc._map.value("process_as_segments_var"), True)
        A.DepthCrafterAdapter(dc, self.shell, self.project, self.options()).prepare_stage()
        self.assertIs(dc._map.value("process_as_segments_var"), False)      # the page's last setting can't decide

    def test_checklist_judges_overlap_as_the_run_will_have_it(self):
        fk = self.fakes()                                                    # Window 60, Overlap 45
        rows = dict(A.settings_checks(fk, self.options(), self.shell))
        self.assertEqual(rows["DepthCrafter settings"](), "")               # fine for an unbroken run
        rows = dict(A.settings_checks(fk, self.options(dc_segments=True), self.shell))
        said = rows["DepthCrafter settings"]()
        self.assertIn("half the Window", said)
        self.assertIn("untick Process as Segments", said)
        fk["depthcrafter"]._map.insert("overlap", 30)
        self.assertEqual(rows["DepthCrafter settings"](), "")               # half of 60: allowed


class DepthCrafterCutAtTheEndTest(unittest.TestCase):
    """Seen on the GPU (2026-11-16): Pause Now between a map being saved and its clip being finished."""

    def setUp(self):
        _Base.setUp(self)

    options, fakes = (lambda self, **kw: _Base.options(self, **kw)), (lambda self, **kw: _Base.fakes(self, **kw))

    def test_map_written_but_source_not_moved_is_not_done(self):
        fk = self.fakes()
        ad = A.DepthCrafterAdapter(fk["depthcrafter"], self.shell, self.project, self.options())
        a, b = FIVE[:2]
        write(f"{self.dirs['depth']}/{a}_depth.mp4")
        write(f"{self.dirs['source']}/{a}.mp4")                  # still in the input folder: cut short
        write(f"{self.dirs['depth']}/{b}_depth.mp4")
        write(f"{self.dirs['source']}/finished/{b}.mp4")         # finished as DepthCrafter does
        got = ad.results([a, b])
        self.assertNotIn(a, got)
        self.assertEqual(got[b], ("done", ""))

    def test_done_where_depthcrafter_moves_nothing(self):
        fk = self.fakes()
        fk["depthcrafter"]._map.insert("move_to_finished", False)
        ad = A.DepthCrafterAdapter(fk["depthcrafter"], self.shell, self.project, self.options())
        a = FIVE[0]
        write(f"{self.dirs['depth']}/{a}_depth.mp4")
        write(f"{self.dirs['source']}/{a}.mp4")
        self.assertEqual(ad.results([a]), {a: ("done", "")})


class _Base(unittest.TestCase):
    def setUp(self):
        os.makedirs(_TMP, exist_ok=True)        # test_autoconvert_automation's run after this module's teardown
        self.root = tempfile.mkdtemp(prefix="ac-ad-", dir=_TMP)
        self.addCleanup(shutil.rmtree, self.root, True)
        self.movie = write(os.path.join(self.root, "media", "Movie.mkv"), b"movie")
        self.project = fwd(os.path.join(self.root, "Movie 3D"))
        self.shell = FakeShell()
        self.dirs = P.create(self.movie, self.project)["dirs"]

    def options(self, **kw) -> Options:
        kw.setdefault("source", self.movie)
        kw.setdefault("project_dir", self.project)
        return Options(**kw)

    def fakes(self, **kw) -> Dict[str, FakeStage]:
        return {"scenecut": FakeSceneCut(self.shell, **kw), "depthcrafter": FakeDepthCrafter(self.shell, **kw),
                "splatting": FakeSplatting(self.shell, **kw), "inpainting": FakeInpainting(self.shell, **kw),
                "merging": FakeMerging(self.shell, **kw)}

    def clips_in_source(self, clips=FIVE):
        return [write(os.path.join(self.dirs["source"], f"{c}.mp4")) for c in clips]

    def run_stage(self, adapter, clips, limit=200):
        """start, then is_busy() until idle (sleeping a little for the stages on threads)."""
        adapter.start(list(clips))
        for _ in range(limit):
            if not adapter.is_busy():
                return adapter.results(list(clips))
            time.sleep(0.002)
        self.fail(f"{adapter.name} still busy")

    def through(self, fk, stages, clips, opts=None, **adapter_kw):
        """Run `clips` through `stages`, in order, with real adapters over `fk`."""
        opts = opts or self.options()
        ads = A.build(fk, self.shell, self.project, opts, estimate=adapter_kw.get("estimate", fake_estimate()),
                      build_fn=adapter_kw.get("build_fn"))
        for st in stages:
            res = self.run_stage(ads[st], clips)
            self.assertEqual(res, {c: ("done", "") for c in clips}, st)
        return ads


# ---- putting a stage on the project -----------------------------------------------------------------------

class PrepareStageTest(_Base):
    def test_project_opened_and_whole_entry_picked_quietly(self):
        fk = self.fakes()
        toasts = []
        fk["depthcrafter"].toast.connect(lambda *a: toasts.append(a))
        ad = A.DepthCrafterAdapter(fk["depthcrafter"], self.shell, self.project, self.options())
        ad.prepare_stage()
        self.assertEqual(fwd(self.shell.projectFolder), self.project)
        self.assertIn(self.project, self.shell.added)
        dc = fk["depthcrafter"]
        self.assertEqual(dc._chapter_num, chapters.WHOLE)
        self.assertEqual(fwd(dc._map.value("input_dir_or_file_var")), self.dirs["source"])
        self.assertEqual(fwd(dc._map.value("output_dir")), self.dirs["depth"])
        self.assertEqual(toasts, [])                                  # quiet: no "Chapter selected"

    def test_scenecut_flat_into_source(self):
        fk = self.fakes()
        ad = A.SceneCutAdapter(fk["scenecut"], self.shell, self.project, self.options())
        ad.prepare_stage()
        sc = fk["scenecut"]
        self.assertEqual(fwd(sc._map.value("output_dir")), self.dirs["source"])
        self.assertEqual(sc._map.value("video_path"), self.movie)
        self.assertIs(sc._map.value("split_video"), True)
        self.assertIs(sc._map.value("split_by_chapter"), False)
        self.assertIn(("split_by_chapter", False), sc.changed)       # through the page's own path

    def test_splatting_options_auto_and_fixed(self):
        fk = self.fakes()
        sp = fk["splatting"]
        A.SplattingAdapter(sp, self.shell, self.project, self.options(auto_min=12, auto_mid=33, auto_max=70,
                                                                     inpaint_resolution="1280x720")).prepare_stage()
        v = sp._values()
        self.assertEqual((v["enable_full_res"], v["enable_low_res"], v["multi_map"], v["auto_strength"]),
                         (True, True, False, True))
        self.assertEqual((v["auto_strength_min"], v["auto_strength_mid"], v["auto_strength_max"]), ("12.0", "33.0", "70.0"))
        self.assertEqual((v["pre_res_width"], v["pre_res_height"], v["low_res_auto_size"]), ("1280", "720", False))
        self.assertEqual(fwd(v["input_source_clips"]), self.dirs["source"])
        self.assertEqual(fwd(v["output_splatted"]), self.dirs["splats"])
        keys = [k for k, _v in sp.changed]
        self.assertIn("auto_strength", keys)
        A.SplattingAdapter(sp, self.shell, self.project, self.options(strength_mode="fixed", disparity=25,
                                                                     convergence_mode="Fixed", convergence=0.6)).prepare_stage()
        v = sp._values()
        self.assertEqual((v["auto_strength"], v["max_disp"], v["zero_disparity_anchor"]), (False, "25.0", "0.6"))

    def test_resolution_parsing(self):
        self.assertIsNone(A.parse_resolution(""))
        self.assertEqual(A.parse_resolution("1920 x 1080"), (1920, 1080))
        self.assertEqual(A.parse_resolution("1080p"), (1920, 1080))
        self.assertEqual(A.parse_resolution("720"), (1280, 720))
        with self.assertRaises(ValueError):
            A.parse_resolution("big")

    def test_merging_output_format(self):
        """Merging always makes Full SBS clips (user, 2026-11-16): the 3D output is the final join's."""
        fk = self.fakes()
        mg = fk["merging"]
        mg._map.insert("output_format", "Anaglyph (Red/Cyan)")
        A.MergingAdapter(mg, self.shell, self.project, self.options(final_layout="Half TB")).prepare_stage()
        self.assertEqual(mg._values()["output_format"], "Full SBS (Left-Right)")


# ---- starts, results, busy, stops ---------------------------------------------------------------------------

class StartMappingTest(_Base):
    def test_each_stage_gets_its_own_listed_paths(self):
        fk = self.fakes()
        src = self.clips_in_source()
        self.write_decoys()
        ads = A.build(fk, self.shell, self.project, self.options(), estimate=fake_estimate())
        pick = [FIVE[3], FIVE[1]]
        last = lambda st: (fk[st].calls[-1][0], [fwd(p) for p in fk[st].calls[-1][1]])  # noqa: E731
        self.run_stage(ads["depthcrafter"], pick)
        self.assertEqual(last("depthcrafter"), ("start", [src[1], src[3]]))    # the stage's own order
        self.run_stage(ads["prepare"], pick)
        self.run_stage(ads["splatting"], pick)
        self.assertEqual(last("splatting"),
                         ("startOnly", [f"{self.dirs['source']}/finished/{c}.mp4" for c in (FIVE[1], FIVE[3])]))
        self.run_stage(ads["inpainting"], pick)
        self.assertEqual(last("inpainting"),
                         ("_start", [f"{self.dirs['splats']}/lowres/{c}_1920_splatted2.mp4" for c in (FIVE[1], FIVE[3])]))
        res = self.run_stage(ads["merging"], pick)
        self.assertEqual(last("merging"),
                         ("start", [f"{self.dirs['inpainted']}/{c}_1920_inpainted_right_eye.mp4" for c in (FIVE[1], FIVE[3])]))
        self.assertEqual(res, {c: ("done", "") for c in pick})
        # the decoys (a longer clip's name) were never taken
        self.assertFalse(os.path.exists(f"{self.dirs['depth']}/{FIVE[1]}0_depth.mp4"))

    def write_decoys(self):
        write(os.path.join(self.dirs["source"], f"{FIVE[1]}0.mp4"))      # "...-00020": not clip 0002

    def test_none_listed_refuses_with_a_reason(self):
        fk = self.fakes()
        ad = A.DepthCrafterAdapter(fk["depthcrafter"], self.shell, self.project, self.options())
        ad.start(["Movie-Scene-0099"])
        self.assertEqual(fk["depthcrafter"].calls, [])
        self.assertFalse(ad.is_busy())                          # refused: not reported as running
        self.assertIn("Movie-Scene-0099", ad.problem())

    def test_already_done_is_not_started(self):
        fk = self.fakes()
        write(f"{self.dirs['source']}/finished/{FIVE[0]}.mp4")   # finished as DepthCrafter leaves it
        write(f"{self.dirs['depth']}/{FIVE[0]}_depth.mp4")
        ad = A.DepthCrafterAdapter(fk["depthcrafter"], self.shell, self.project, self.options())
        ad.start([FIVE[0]])
        self.assertEqual(fk["depthcrafter"].calls, [])
        self.assertTrue(ad.is_busy())                           # once, then harvested as done
        self.assertFalse(ad.is_busy())
        self.assertEqual(ad.results([FIVE[0]]), {FIVE[0]: ("done", "")})


class ResultsTest(_Base):
    def test_done_failed_absent_part(self):
        fk = self.fakes()
        ad = A.DepthCrafterAdapter(fk["depthcrafter"], self.shell, self.project, self.options())
        a, b, c, d = FIVE[:4]
        write(f"{self.dirs['depth']}/{a}_depth.mp4")
        write(f"{self.dirs['source']}/failed/{b}.mp4")
        write(f"{self.dirs['depth']}/{d}_depth.mp4")
        write(f"{self.dirs['depth']}/{d}_depth.mp4.part")       # being written again
        got = ad.results([a, b, c, d])
        self.assertEqual(got[a], ("done", ""))
        self.assertEqual(got[b][0], "failed")
        self.assertIn("depth map", got[b][1])
        self.assertNotIn(c, got)
        self.assertNotIn(d, got)
        # each other stage by its own output
        sp = A.SplattingAdapter(fk["splatting"], self.shell, self.project, self.options())
        write(f"{self.dirs['splats']}/hires/finished/{a}_1920_splatted2.mp4")
        self.assertEqual(sp.results([a]), {})                   # the low-res one is missing
        write(f"{self.dirs['splats']}/lowres/finished/{a}_1920_splatted2.mp4")
        self.assertEqual(sp.results([a]), {a: ("done", "")})
        ip = A.InpaintingAdapter(fk["inpainting"], self.shell, self.project, self.options())
        write(f"{self.dirs['inpainted']}/finished/{a}_1920_inpainted_right_eye.mp4")
        self.assertEqual(ip.results([a, b]), {a: ("done", "")})
        mg = A.MergingAdapter(fk["merging"], self.shell, self.project, self.options())
        write(f"{self.dirs['merged']}/{a}_1920_merged_full_sbs.mp4", b"")    # empty: not done
        self.assertEqual(mg.results([a]), {})


class BusyAndStopTest(_Base):
    def test_busy_until_first_read(self):
        fk = self.fakes(ticks=0)                     # finishes inside start(): busy never seen otherwise
        self.clips_in_source(FIVE[:2])
        ad = A.DepthCrafterAdapter(fk["depthcrafter"], self.shell, self.project, self.options())
        ad.start(FIVE[:2])
        self.assertFalse(fk["depthcrafter"].busy)
        self.assertTrue(ad.is_busy())
        self.assertFalse(ad.is_busy())
        self.assertEqual(ad.results(FIVE[:2]), {c: ("done", "") for c in FIVE[:2]})

    def test_refused_start_not_seen_as_running(self):
        fk = self.fakes()
        self.clips_in_source(FIVE[:1])
        fk["splatting"].refuse_with = "No depth maps."
        write(f"{self.dirs['depth']}/{FIVE[0]}_depth.mp4")
        ad = A.SplattingAdapter(fk["splatting"], self.shell, self.project, self.options())
        ad.start(FIVE[:1])
        self.assertFalse(ad.is_busy())
        self.assertEqual(ad.problem(), "Cannot start: No depth maps.")

    def test_soft_and_hard_stops(self):
        fk = self.fakes()
        o = self.options()
        sc = A.SceneCutAdapter(fk["scenecut"], self.shell, self.project, o)
        sc.stop_soft(); sc.stop_now()                                         # noqa: E702
        self.assertEqual(fk["scenecut"].calls, [("abortAfterScenes",), ("abort",)])
        dc = A.DepthCrafterAdapter(fk["depthcrafter"], self.shell, self.project, o)
        dc.stop_soft(); dc.stop_now()                                         # noqa: E702
        self.assertEqual(fk["depthcrafter"].calls, [("cancelAtSafePoint",), ("cancel",)])
        ip = A.InpaintingAdapter(fk["inpainting"], self.shell, self.project, o)
        ip.stop_soft(); ip.stop_now()                                         # noqa: E702
        self.assertEqual(fk["inpainting"].calls, [("stopAtChunk",), ("stop",)])
        # Splatting / Merging: Stop After Clip while running; Stop when it can't take it
        sp = A.SplattingAdapter(fk["splatting"], self.shell, self.project, o)
        sp.stop_soft()
        self.assertEqual(fk["splatting"].calls, [("toggleStopAfterClip",), ("stop",)])
        fk["splatting"].calls.clear()
        fk["splatting"]._job = lambda: None
        sp.stop_soft()
        sp.stop_soft()                                                        # never toggled back off
        self.assertEqual(fk["splatting"].calls, [("toggleStopAfterClip",)])
        self.assertTrue(fk["splatting"].stopAfterClip)
        sp.stop_now()
        self.assertEqual(fk["splatting"].calls[-1], ("stop",))
        mg = A.MergingAdapter(fk["merging"], self.shell, self.project, o)
        fk["merging"]._job = lambda: None
        mg.stop_soft()
        mg.stop_now()
        self.assertEqual(fk["merging"].calls, [("toggleStopAfterClip",), ("stop",)])


class DepthCrafterPromptsTest(_Base):
    def test_resume_prompts_answered(self):
        fk = self.fakes()
        dc = fk["depthcrafter"]
        self.clips_in_source(FIVE[:1])
        ad = A.DepthCrafterAdapter(dc, self.shell, self.project, self.options())
        dc.promptRequested.emit("Resume From Latent Checkpoint?", "?", True)    # not our run: left alone
        self.assertEqual(dc.answers, [])
        dc.prompts = [("Resume From Latent Checkpoint?", True), ("Resume or Overwrite Finalized Segments?", True),
                      ("Resume Incomplete Segments?", True), ("Overwrite?", False), ("Delete the Segments?", False),
                      ("Something new?", True), ("Something else?", False)]
        res = self.run_stage(ad, FIVE[:1])
        self.assertEqual(dc.answers, [1, 1, 1, 1, 1, -1, 0])
        self.assertEqual([t for t, _c in ad.answered][:3], ["Resume From Latent Checkpoint?",
                                                            "Resume or Overwrite Finalized Segments?",
                                                            "Resume Incomplete Segments?"])
        self.assertEqual(res, {FIVE[0]: ("done", "")})
        dc.promptRequested.emit("Overwrite?", "?", False)                       # after the run: left alone
        self.assertEqual(len(dc.answers), 7)


class MergingMissingOriginalsTest(_Base):
    def test_no_original_fails_without_waiting(self):
        fk = self.fakes()
        a, b = FIVE[:2]
        # b's original is gone; both have their splats and inpainted clips
        write(f"{self.dirs['source']}/{a}.mp4")
        for c in (a, b):
            write(f"{self.dirs['splats']}/hires/{c}_1920_splatted2.mp4")
            write(f"{self.dirs['inpainted']}/{c}_1920_inpainted_right_eye.mp4")
        ad = A.MergingAdapter(fk["merging"], self.shell, self.project, self.options())
        ad.start([a, b])
        self.assertEqual(fk["merging"].cancelled, 1)
        self.assertTrue(ad.is_busy())                    # the first read only
        self.assertFalse(ad.is_busy())
        res = ad.results([a, b])
        self.assertEqual(res[b][0], "failed")
        self.assertIn("original", res[b][1])
        self.assertNotIn(a, res)                         # never run: the sequencer's retry takes it
        res2 = self.run_stage(ad, [a])
        self.assertEqual(res2, {a: ("done", "")})


# ---- Prepare ------------------------------------------------------------------------------------------------

class PrepareTest(_Base):
    def setUp(self):
        super().setUp()
        self.fk = self.fakes()
        for c in FIVE[:3]:
            write(f"{self.dirs['source']}/finished/{c}.mp4")
            write(f"{self.dirs['depth']}/{c}_depth.mp4")

    def sidecar(self, clip):
        with open(f"{self.dirs['depth']}/{clip}_depth.fssidecar", encoding="utf-8") as f:
            return json.load(f)

    def test_convergence_modes(self):
        for mode, want in (("Average", 0.3), ("Peak", 0.7), ("Hybrid", 0.5), ("Fixed", 0.42)):
            calls = []
            ad = A.PrepareAdapter(self.fk["splatting"], self.shell, self.project,
                                  self.options(convergence_mode=mode, convergence=0.42),
                                  estimate=fake_estimate(0.3, 0.7, calls))
            res = self.run_stage(ad, FIVE[:2])
            self.assertEqual(res, {c: ("done", "") for c in FIVE[:2]}, mode)
            for c in FIVE[:2]:
                self.assertAlmostEqual(self.sidecar(c)["convergence_plane"], want, msg=mode)
            if mode == "Fixed":
                self.assertEqual(calls, [])
            else:
                # the preview's own arguments: the page's process length, gamma, and anchor as the fallback
                self.assertEqual(calls[0], (f"{FIVE[0]}.mp4", -1, 1.25, 0.5))

    def test_strength_modes(self):
        sp = self.fk["splatting"]
        ad = A.PrepareAdapter(sp, self.shell, self.project, self.options(strength_mode="fixed", disparity=27, gamma=1.3),
                              estimate=fake_estimate())
        self.run_stage(ad, FIVE[:1])
        sc = self.sidecar(FIVE[0])
        self.assertEqual(sc["max_disparity"], 27.0)
        # the page's other settings went in, so the batch renders with them (not the sidecar defaults); the
        # gamma is the run's own with no Auto gamma (2026-11-19), not the page's 1.25
        # Dilate X / Left are Auto Convert's own 4 / -1 (user, 2026-12-20), not the page's 3.5 / 0
        self.assertEqual((sc["gamma"], sc["depth_dilate_size_x"], sc["depth_dilate_left"], sc["depth_blur_size_x"]),
                         (1.3, 4.0, -1.0, 5.0))
        ad = A.PrepareAdapter(sp, self.shell, self.project, self.options(strength_mode="auto"), estimate=fake_estimate())
        self.run_stage(ad, FIVE[1:2])
        self.assertEqual(self.sidecar(FIVE[1])["max_disparity"], 30.0)     # the page's: Auto 3D sets its own

    def test_record_resume_and_changed_map(self):
        calls = []
        o = self.options()
        ad = A.PrepareAdapter(self.fk["splatting"], self.shell, self.project, o, estimate=fake_estimate(calls=calls))
        self.run_stage(ad, FIVE[:3])
        self.assertEqual(len(calls), 3)
        with open(f"{self.dirs['depth']}/{A.PREPARED_RECORD}", encoding="utf-8") as f:
            rec = json.load(f)["clips"]
        self.assertEqual(sorted(rec), FIVE[:3])
        # a fresh adapter (a resume in a new session): nothing to redo
        ad2 = A.PrepareAdapter(self.fk["splatting"], self.shell, self.project, o, estimate=fake_estimate(calls=calls))
        self.assertEqual(ad2.results(FIVE[:3]), {c: ("done", "") for c in FIVE[:3]})
        self.run_stage(ad2, FIVE[:3])
        self.assertEqual(len(calls), 3)
        # a depth map made again: that clip is redone
        write(f"{self.dirs['depth']}/{FIVE[1]}_depth.mp4", b"a new and longer map")
        self.assertEqual(ad2.results(FIVE[:3]), {FIVE[0]: ("done", ""), FIVE[2]: ("done", "")})
        self.run_stage(ad2, FIVE[:3])
        self.assertEqual([c[0] for c in calls[3:]], [f"{FIVE[1]}.mp4"])
        # other options: done again for all
        ad3 = A.PrepareAdapter(self.fk["splatting"], self.shell, self.project, self.options(convergence_mode="Peak"),
                               estimate=fake_estimate(calls=calls))
        self.assertEqual(ad3.results(FIVE[:3]), {})
        # moved to finished by Splatting, sidecar and all: still done
        for c in FIVE[:3]:
            to_finished(f"{self.dirs['depth']}/{c}_depth.mp4")
            to_finished(f"{self.dirs['depth']}/{c}_depth.fssidecar")
        self.assertEqual(ad2.results(FIVE[:3]), {c: ("done", "") for c in FIVE[:3]})

    def test_stop_between_clips(self):
        gate = threading.Event()
        calls = []
        ad = A.PrepareAdapter(self.fk["splatting"], self.shell, self.project, self.options(),
                              estimate=fake_estimate(calls=calls, gate=gate))
        ad.start(FIVE[:3])
        self.assertTrue(ad.is_busy())
        for _ in range(500):
            if calls:
                break
            time.sleep(0.002)
        ad.stop_soft()                       # the clip in hand finishes, no more start
        gate.set()
        for _ in range(500):
            if not ad.is_busy():
                break
            time.sleep(0.002)
        self.assertFalse(ad.is_busy())
        self.assertEqual(ad.results(FIVE[:3]), {FIVE[0]: ("done", "")})
        self.assertEqual(len(calls), 1)

    def test_no_depth_map_fails(self):
        ad = A.PrepareAdapter(self.fk["splatting"], self.shell, self.project, self.options(), estimate=fake_estimate())
        res = self.run_stage(ad, [FIVE[4]])
        self.assertEqual(res[FIVE[4]][0], "failed")


# ---- the scene list, the final join ------------------------------------------------------------------------

class SceneCutClipsTest(_Base):
    def test_clips_only_once_done_and_whole(self):
        fk = self.fakes()
        ad = A.SceneCutAdapter(fk["scenecut"], self.shell, self.project, self.options())
        self.assertEqual(ad.clips(), [])
        ad.start([])
        while ad.is_busy():
            pass
        self.assertEqual(ad.clips(), FIVE)
        os.remove(f"{self.dirs['source']}/{FIVE[2]}.mp4")
        self.assertEqual(ad.clips(), [])
        self.assertIn("3", ad.problem())

    def test_a_stopped_split_has_no_clips(self):
        fk = self.fakes()
        ad = A.SceneCutAdapter(fk["scenecut"], self.shell, self.project, self.options())
        ad.start([])
        ad.stop_soft()
        while ad.is_busy():
            pass
        self.assertTrue(os.path.isfile(f"{self.dirs['source']}/{FIVE[0]}.mp4"))
        self.assertEqual(ad.clips(), [])


class _Jobs:
    """GpuJobs as the adapters reach it (ctl.jobs): what was claimed, a refusal when asked."""

    def __init__(self, refuse=False):
        self.refuse, self.claims, self.waited = refuse, [], 0

    def running(self):
        return None

    def claim(self, job_id, owner=None, name=""):
        self.claims.append((job_id, name, owner))
        return not self.refuse

    def wait_for_releases(self):
        self.waited += 1


class StepClaimTest(_Base):
    """Choosing each scene's 3D settings and the final join claim the GPU (user, 2026-11-19), owned by the step's
    thread; refused, the step doesn't start and says why."""

    def setUp(self):
        super().setUp()
        for c in FIVE[:2]:
            write(f"{self.dirs['source']}/finished/{c}.mp4")
            write(f"{self.dirs['depth']}/{c}_depth.mp4")

    def test_prepare_claims_and_waits(self):
        fk = self.fakes()
        jobs = fk["splatting"].jobs = _Jobs()
        ad = A.PrepareAdapter(fk["splatting"], self.shell, self.project, self.options(), estimate=fake_estimate())
        self.assertEqual(self.run_stage(ad, FIVE[:2]), {c: ("done", "") for c in FIVE[:2]})
        self.assertEqual([c[0] for c in jobs.claims], ["autoconvert_prepare"])
        self.assertIn("3D settings", jobs.claims[0][1])
        self.assertFalse(jobs.claims[0][2].is_busy(), "the owner still busy after the step's thread ended")
        self.assertEqual(jobs.waited, 1)

    def test_prepare_refused(self):
        fk = self.fakes()
        jobs = fk["splatting"].jobs = _Jobs(refuse=True)
        calls = []
        ad = A.PrepareAdapter(fk["splatting"], self.shell, self.project, self.options(),
                              estimate=fake_estimate(calls=calls))
        self.run_stage(ad, FIVE[:2])
        self.assertIn("another stage is running", ad.problem())
        self.assertEqual((calls, jobs.waited), ([], 0))

    def test_final_claims(self):
        for c in FIVE[:2]:
            write(f"{self.dirs['merged']}/{c}_1920_merged_full_sbs.mp4")
        fk = self.fakes()
        jobs = fk["merging"].jobs = _Jobs()
        ad = A.FinalAdapter(fk["merging"], self.shell, self.project, self.options(on_fail="skip"),
                            build_fn=fake_build([]))
        self.run_stage(ad, [])
        self.assertEqual([c[0] for c in jobs.claims], ["autoconvert_final"])
        self.assertEqual(jobs.waited, 1)
        jobs.refuse, log = True, []
        ad = A.FinalAdapter(fk["merging"], self.shell, self.project, self.options(on_fail="skip"),
                            build_fn=fake_build(log))
        self.run_stage(ad, [])
        self.assertIn("another stage is running", ad.problem())
        self.assertEqual(log, [])


class FinalTest(_Base):
    def setUp(self):
        super().setUp()
        for c in FIVE[:3]:
            write(f"{self.dirs['source']}/finished/finished/{c}.mp4")
        for c in FIVE[:2]:
            write(f"{self.dirs['merged']}/{c}_1920_merged_full_sbs.mp4")

    def test_missing_clip_black_with_skip_refused_with_stop(self):
        fk = self.fakes()
        log = []
        ad = A.FinalAdapter(fk["merging"], self.shell, self.project, self.options(on_fail="stop"),
                            build_fn=fake_build(log))
        self.run_stage(ad, [])
        self.assertIn("1 clip(s) have no merged video", ad.problem())
        self.assertEqual(log, [])
        ad = A.FinalAdapter(fk["merging"], self.shell, self.project, self.options(on_fail="skip"),
                            build_fn=fake_build(log))
        self.run_stage(ad, [])
        self.assertEqual(ad.problem(), "")
        self.assertEqual(log[-1]["scenes"], FIVE[:3])
        self.assertEqual(log[-1]["black"], [FIVE[2]])
        self.assertTrue(log[-1]["override"])
        self.assertEqual(log[-1]["audio"], self.movie)
        self.assertTrue(os.path.isfile(f"{self.project}/Movie - 3D Full SBS.mp4"))   # the run's MP4

    def test_movie_in_the_project_whatever_merge_alls_folder(self):
        """Merge All's own output folder set: the Auto Convert movie still goes to the project folder, and
        Merging's setting is left as the user had it."""
        fk = self.fakes()
        write(f"{self.dirs['merged']}/{FIVE[2]}_1920_merged_full_sbs.mp4")
        elsewhere = fwd(os.path.join(self.root, "My Merge All Folder"))
        fk["merging"]._map.insert("mergeall_output_folder", elsewhere)
        seen = []

        def build(info, opts, override, stop, on_build):
            seen.append(opts.get("output_folder"))
            return fake_build([])(info, opts, override, stop, on_build)

        ad = A.FinalAdapter(fk["merging"], self.shell, self.project, self.options(), build_fn=build)
        self.run_stage(ad, [])
        self.assertEqual(ad.problem(), "")
        self.assertEqual(seen, [self.project])
        self.assertTrue(os.path.isfile(f"{self.project}/Movie - 3D Full SBS.mp4"))
        self.assertFalse(os.path.exists(elsewhere))
        self.assertEqual(fk["merging"]._map.value("mergeall_output_folder"), elsewhere)

    def test_failed_scenes_in_2d_and_the_movies_extras(self):
        """The join asks Merge All for a failed scene's own 2D picture (not black: the page says "kept in 2D")
        and for the movie's subtitles, chapter marks and tags (2026-11-17)."""
        fk = self.fakes()
        seen = []

        def build(info, opts, override, stop, on_build):
            seen.append(dict(opts))
            return fake_build([])(info, opts, override, stop, on_build)

        ad = A.FinalAdapter(fk["merging"], self.shell, self.project, self.options(), build_fn=build)
        self.run_stage(ad, [])
        self.assertEqual(ad.problem(), "")
        self.assertEqual((seen[0].get("missing"), seen[0].get("carry"), seen[0].get("audio_file")),
                         ("2d", True, self.movie))

    def test_failed_build_is_a_problem(self):
        fk = self.fakes()
        write(f"{self.dirs['merged']}/{FIVE[2]}_1920_merged_full_sbs.mp4")
        ad = A.FinalAdapter(fk["merging"], self.shell, self.project, self.options(),
                            build_fn=lambda *a: {"error": "disk full"})
        self.run_stage(ad, [])
        self.assertIn("disk full", ad.problem())


class EncodingTest(_Base):
    """Advanced settings' Encoding reaches the stages and the final join (user, 2026-11-16); the pages' own
    last settings never decide it."""

    def test_depth_maps_as_the_run_says(self):
        fk = self.fakes()
        dc = fk["depthcrafter"]
        dc._map.insert("merge_output_format_var", "png_sequence")  # the page left on another format
        A.DepthCrafterAdapter(dc, self.shell, self.project, self.options()).prepare_stage()
        self.assertEqual(dc._map.value("merge_output_format_var"), "main10_mp4")
        # 8-bit maps are gone (user, 2026-12-19): an old run file's "mp4" runs 10-bit
        A.DepthCrafterAdapter(dc, self.shell, self.project, self.options(depth_format="mp4")).prepare_stage()
        self.assertEqual(dc._map.value("merge_output_format_var"), "main10_mp4")

    def test_checklist_judges_the_runs_depth_format(self):
        fk = self.fakes()
        fk["depthcrafter"]._map.insert("merge_output_format_var", "png_sequence")
        rows = dict(A.settings_checks(fk, self.options(), self.shell))
        self.assertEqual(rows["DepthCrafter settings"](), "")      # the run writes MP4 whatever the page says

    def test_dnxhr_switch_either_way(self):
        fk = self.fakes()                                          # every page left with DNxHR on
        for cls, key in ((A.SplattingAdapter, "splatting"), (A.InpaintingAdapter, "inpainting"),
                         (A.MergingAdapter, "merging")):
            cls(fk[key], self.shell, self.project, self.options()).prepare_stage()
            self.assertIs(fk[key]._map.value("dnxhr_fullres_split"), False, key)
            cls(fk[key], self.shell, self.project, self.options(dnxhr=True)).prepare_stage()
            self.assertIs(fk[key]._map.value("dnxhr_fullres_split"), True, key)

    def test_black_bars_back_either_way(self):
        """The run's Put the black bars back (user, 2026-12-19): Merging pads each clip to 16:9 per eye and the
        join places every scene at its own size -- or neither, whatever Merging's page had."""
        fk = self.fakes()                                          # Merging's page left with Pad to 16:9 on
        A.MergingAdapter(fk["merging"], self.shell, self.project, self.options()).prepare_stage()
        self.assertIs(fk["merging"]._map.value("pad_to_16_9"), False)
        A.MergingAdapter(fk["merging"], self.shell, self.project, self.options(pad_16_9=True)).prepare_stage()
        self.assertIs(fk["merging"]._map.value("pad_to_16_9"), True)
        for c in FIVE[:2]:
            write(f"{self.dirs['source']}/finished/finished/{c}.mp4")
            write(f"{self.dirs['merged']}/{c}_1920_merged_full_sbs.mp4")
        for pad in (True, False):
            seen = []

            def build(info, opts, override, stop, on_build):
                seen.append(dict(opts))
                return fake_build([])(info, opts, override, stop, on_build)
            ad = A.FinalAdapter(self.fakes()["merging"], self.shell, self.project, self.options(pad_16_9=pad),
                                build_fn=build)
            self.run_stage(ad, [])
            self.assertIs(seen[0].get("pad_16_9"), pad)

    def test_the_runs_gamma_when_auto_gamma_is_off(self):
        # (user, 2026-11-19) one gamma for every scene; Auto gamma on leaves the page's (its curve per clip)
        fk = self.fakes()
        A.SplattingAdapter(fk["splatting"], self.shell, self.project, self.options(auto_gamma=True, gamma=1.6)).prepare_stage()
        self.assertEqual(fk["splatting"]._map.value("depth_gamma"), "1.25")
        A.SplattingAdapter(fk["splatting"], self.shell, self.project, self.options(auto_gamma=False, gamma=1.6)).prepare_stage()
        self.assertEqual(fk["splatting"]._map.value("depth_gamma"), "1.60")
        fk["splatting"]._map.insert("depth_gamma", "1.25")
        A.SplattingAdapter(fk["splatting"], self.shell, self.project,
                           self.options(strength_mode="fixed", gamma=0.8)).prepare_stage()      # no Auto 3D: no curve
        self.assertEqual(fk["splatting"]._map.value("depth_gamma"), "0.80")

    def test_hires_blend_by_quality(self):
        # (user, 2026-11-19) on for Balanced and Best, off for Quick; Quality "" leaves the page's own
        fk = self.fakes()
        for quality, skip in (("quick", True), ("balanced", False), ("best", False)):
            A.InpaintingAdapter(fk["inpainting"], self.shell, self.project, self.options(quality=quality)).prepare_stage()
            self.assertIs(fk["inpainting"]._map.value("skip_hires_blend"), skip, quality)
        fk["inpainting"]._map.insert("skip_hires_blend", True)
        A.InpaintingAdapter(fk["inpainting"], self.shell, self.project, self.options(quality="")).prepare_stage()
        self.assertIs(fk["inpainting"]._map.value("skip_hires_blend"), True)

    def _final(self, **kw):
        for c in FIVE[:2]:
            write(f"{self.dirs['source']}/finished/finished/{c}.mp4")
            write(f"{self.dirs['merged']}/{c}_1920_merged_full_sbs.mp4")
        fk = self.fakes()
        seen = []

        def build(info, opts, override, stop, on_build):
            seen.append(dict(opts))
            return fake_build([])(info, opts, override, stop, on_build)

        ad = A.FinalAdapter(fk["merging"], self.shell, self.project, self.options(**kw), build_fn=build)
        self.run_stage(ad, [])
        self.assertEqual(ad.problem(), "")
        return seen[0], fk

    def test_final_mp4_by_default_mkv_when_picked(self):
        opts, fk = self._final()
        self.assertEqual((opts["codec"], opts["container"], opts["crf"]), ("H.265", "MP4", "18"))
        self.assertTrue(os.path.isfile(f"{self.project}/Movie - 3D Full SBS.mp4"))
        self.assertEqual(fk["merging"]._map.value("mergeall_container"), "MKV")   # Merge All's own untouched
        opts, _fk = self._final(final_container="MKV", final_codec="H.264", final_crf=21)
        self.assertEqual((opts["codec"], opts["container"], opts["crf"]), ("H.264", "MKV", "21"))
        self.assertTrue(os.path.isfile(f"{self.project}/Movie - 3D Full SBS.mkv"))

    def test_final_dnxhr_is_a_mov(self):
        opts, _fk = self._final(dnxhr=True)
        self.assertEqual((opts["codec"], opts["container"]), ("DNxHR", "MOV"))
        self.assertTrue(os.path.isfile(f"{self.project}/Movie - 3D Full SBS.mov"))


# ---- build, settings checks -------------------------------------------------------------------------------

class BuildAndChecksTest(_Base):
    def test_build_all_seven(self):
        ads = A.build(self.fakes(), self.shell, self.project, self.options())
        self.assertEqual(tuple(ads), STAGES)
        self.assertEqual(tuple(a.stage for a in ads.values()), STAGES)
        self.assertIsInstance(ads["prepare"], A.PrepareAdapter)
        self.assertIsInstance(ads["final"], A.FinalAdapter)
        other = fwd(os.path.join(self.root, "Other 3D"))
        A.retarget(ads, other, self.options(project_dir=other, strength_mode="fixed"))
        self.assertEqual({a.project for a in ads.values()}, {other})
        self.assertEqual({a.options.strength_mode for a in ads.values()}, {"fixed"})

    def test_settings_checks(self):
        fk = self.fakes()
        rows = A.settings_checks(fk, self.options())
        self.assertTrue(all(isinstance(t, str) and callable(fn) for t, fn in rows))
        self.assertEqual({t: fn() for t, fn in rows}, {t: "" for t, _fn in rows})
        fk["depthcrafter"]._map.insert("overlap", 60)
        fk["splatting"]._map.insert("splat_backend", "M2S")
        fk["inpainting"]._map.insert("frame_overlap", "20")
        fk["merging"]._map.insert("output_format", "Anaglyph (Red/Cyan)")
        got = {t: fn() for t, fn in A.settings_checks(fk, self.options(output_format=""))}   # Merging's own
        self.assertIn("Overlap", got["DepthCrafter settings"])
        self.assertIn("M2S", got["Splatting settings"])
        self.assertIn("Frame Overlap", got["Inpainting settings"])
        self.assertEqual(got["Merging settings"], "")          # Merging's own format no longer matters: Full SBS
        bad = dict(A.settings_checks(fk, Options(source=self.movie, project_dir=self.project, final_layout="Sideways")))
        self.assertIn("isn't a 3D output", bad["Merging settings"]())
        fk["splatting"]._map.insert("splat_backend", "SC")
        self.assertIn("isn't a size", A.settings_checks(fk, self.options(inpaint_resolution="huge"))[1][1]())

        class Q:
            _moving = True
        fk["inpainting"].queue = Q()
        self.assertIn("Inpainting", dict(A.settings_checks(fk, self.options()))["Clips being moved"]())
        fk["merging"]._job = lambda: None
        fk["merging"]._left = 5
        self.assertIn("Merging", dict(A.settings_checks(fk, self.options()))["Stages running"]())

    def test_project_check(self):
        rows = dict(A.settings_checks(self.fakes(), self.options()))
        self.assertEqual(rows["Project folder layout"](), "")
        os.makedirs(f"{self.dirs['source']}/Chapter 1 - Start")
        write(f"{self.dirs['source']}/Chapter 1 - Start/x.mp4")
        self.assertIn("chapter", rows["Project folder layout"]())


# ---- sizes: DepthCrafter's, and one per aspect ratio in the movie (user, 2026-11-16) -------------------------

class ShapeSizesTest(_Base):
    def test_dc_resolution_applied_with_auto_size_off(self):
        fk = self.fakes()
        dc = fk["depthcrafter"]
        A.DepthCrafterAdapter(dc, self.shell, self.project, self.options()).prepare_stage()
        self.assertEqual((dc._map.value("auto_resolution_var"), dc._map.value("target_width"),
                          dc._map.value("target_height")), (True, 640, 384))          # "": the page as it is
        A.DepthCrafterAdapter(dc, self.shell, self.project, self.options(dc_resolution="768x320")).prepare_stage()
        self.assertEqual((dc._map.value("auto_resolution_var"), dc._map.value("target_width"),
                          dc._map.value("target_height")), (False, 768, 320))
        self.assertIn(("target_width", 768), dc.changed)                              # the page's own path

    def test_a_small_card_sets_window_overlap_and_size(self):
        """user, 2026-12-28; and the page's own come back when the run lets go"""
        def at(card, **kw):
            dc = self.fakes()["depthcrafter"]
            before = {k: dc._map.value(k) for k in ("window_size", "overlap")}
            ad = A.DepthCrafterAdapter(dc, self.shell, self.project, self.options(movie_shapes=["16:9"], quality="best", **kw),
                                       card_fn=lambda: card)
            ad.prepare_stage()
            return before, tuple(int(dc._map.value(k)) for k in ("target_width", "target_height", "window_size", "overlap"))
        before, big = at(16.0)
        self.assertEqual(big, (768, 448, int(before["window_size"]), int(before["overlap"])))
        self.assertEqual(at(12.0)[1], (768, 448, 40, 33))
        self.assertEqual(at(8.0)[1], (704, 384, 28, 23))

    def test_one_shape_passes_no_sizes(self):
        fk = self.fakes()
        self.clips_in_source()
        ads = A.build(fk, self.shell, self.project, self.options(movie_shapes=["2.39:1"],
                                                                 dc_shape_sizes={"1.85:1": "1024x576"}),
                      estimate=fake_estimate())
        self.run_stage(ads["depthcrafter"], FIVE[:2])
        self.run_stage(ads["prepare"], FIVE[:2])
        self.run_stage(ads["splatting"], FIVE[:2])
        self.assertEqual(fk["depthcrafter"].shape_sizes, [None])
        self.assertEqual(fk["splatting"].shape_sizes, [None])

    def test_each_other_shape_gets_its_size(self):
        fk = self.fakes()
        self.clips_in_source()
        opts = self.options(movie_shapes=["2.39:1", "1.85:1", "4:3"], quality="",
                            dc_shape_sizes={"1.85:1": "1024x576", "16:9": "1024x576"},
                            inpaint_shape_sizes={"4:3": "960x720"})
        ads = A.build(fk, self.shell, self.project, opts, estimate=fake_estimate())
        self.run_stage(ads["depthcrafter"], FIVE[:2])
        self.run_stage(ads["prepare"], FIVE[:2])
        self.run_stage(ads["splatting"], FIVE[:2])
        # the main shape runs at the page's / the run's main size; a shape left out at its Auto Size pick;
        # a size for a shape the movie hasn't (16:9) never reaches the stage
        self.assertEqual(fk["depthcrafter"].shape_sizes, [("2.39:1", {"1.85:1": (1024, 576)})])
        self.assertEqual(fk["splatting"].shape_sizes, [("2.39:1", {"4:3": (960, 720)})])

    def test_checks_name_a_bad_size_and_its_shape(self):
        fk = self.fakes()
        rows = dict(A.settings_checks(fk, self.options(movie_shapes=["2.39:1", "1.85:1"],
                                                       dc_shape_sizes={"1.85:1": "huge"},
                                                       inpaint_shape_sizes={"16:9": "huge"})))
        self.assertIn("1.85:1", rows["DepthCrafter settings"]())
        self.assertIn("isn't a size", rows["DepthCrafter settings"]())
        self.assertEqual(rows["Splatting settings"](), "")       # 16:9 isn't one of the movie's shapes
        rows = dict(A.settings_checks(fk, self.options(dc_resolution="wide")))
        self.assertIn("DepthCrafter resolution", rows["DepthCrafter settings"]())

    def test_quality_fills_every_size_left_open(self):
        fk = self.fakes()
        self.clips_in_source()
        opts = self.options(movie_shapes=["2.39:1", "1.85:1"], quality="balanced",
                            dc_shape_sizes={"1.85:1": "1024x576"})
        ads = A.build(fk, self.shell, self.project, opts, estimate=fake_estimate())
        self.assertEqual(ads["depthcrafter"].options.dc_resolution, "768x320")      # 2.39:1 at 768 wide, /64
        self.assertEqual(ads["splatting"].options.inpaint_resolution, "1264x528")   # Balanced at 2.39:1: 528 high
        self.run_stage(ads["depthcrafter"], FIVE[:1])
        self.run_stage(ads["prepare"], FIVE[:1])
        self.run_stage(ads["splatting"], FIVE[:1])
        # the size set by hand wins; Quality fills the rest
        self.assertEqual(fk["depthcrafter"].shape_sizes, [("2.39:1", {"1.85:1": (1024, 576)})])
        self.assertEqual(fk["splatting"].shape_sizes, [("2.39:1", {"1.85:1": (1184, 640)})])
        self.assertEqual(fk["splatting"].auto_gamma, (1.40, 1.70, 1.95))          # Auto 3D's gamma, this start
        self.assertEqual(fk["depthcrafter"]._map.value("target_width"), 768)
        # Quality off: the stages' own sizes
        self.assertEqual(Options(movie_shapes=["2.39:1"], quality="").resolved().dc_resolution, "")

    def test_dc_height_alone_in_steps_of_64(self):
        self.assertEqual(A.parse_resolution("320", step=64), (576, 320))
        self.assertEqual(A.parse_resolution("720"), (1280, 720))


# ---- the whole run: the real sequencer and run file ----------------------------------------------------------

class IntegrationTest(_Base):
    def adapters(self, fk, opts, log):
        return A.build(fk, self.shell, self.project, opts, estimate=fake_estimate(), build_fn=fake_build(log))

    def sequencer(self, ads) -> Sequencer:
        seq = Sequencer(ads, keep_awake=lambda on: None)
        self.addCleanup(seq.deleteLater)
        return seq

    def drive(self, seq, until=None, limit=5000):
        for _ in range(limit):
            if seq.state not in ACTIVE or (until is not None and until()):
                return
            seq.tick()
            time.sleep(0.0005)
        self.fail(f"still {seq.state} at {seq.stage}")

    def check_finished(self, j, log, fk):
        self.assertEqual(j.state, "finished")
        self.assertEqual(j.clips, FIVE)
        s = j.summary()
        self.assertEqual(s["clips_finished"], 5)
        self.assertEqual(s["failed"], [])
        for c in FIVE:
            out = P.clip_outputs(self.project, c)
            for key in ("depth", "hires", "lowres", "inpainted", "merged"):
                self.assertTrue(P.is_complete(out[key]), f"{c} {key}")
            # Splatting read the sidecar Prepare wrote, with its convergence (Hybrid of 0.3 / 0.7)
            self.assertAlmostEqual(fk["splatting"].sidecars_read[c]["convergence_plane"], 0.5)
        self.assertEqual(log[-1]["scenes"], FIVE)
        self.assertEqual(log[-1]["black"], [])
        self.assertTrue(os.path.isfile(f"{self.project}/Movie - 3D Full SBS.mp4"))

    def test_per_stage_with_pause_and_resume(self):
        fk = self.fakes()
        fk["depthcrafter"].prompts = [("Resume From Latent Checkpoint?", True)]
        log = []
        opts = self.options()
        j = Journal.create(opts)
        seq = self.sequencer(self.adapters(fk, opts, log))
        seq.begin(j)
        self.drive(seq, until=lambda: seq.stage == "Inpainting" and seq.state == "running")
        seq.pause()
        self.drive(seq)
        self.assertEqual(seq.state, "paused")
        self.assertEqual(j.state, "paused")
        self.assertEqual(fk["inpainting"].calls[-1][0], "stopAtChunk")
        done_inp = j.summary()["stages"]["inpainting"]["done"]
        self.assertEqual(done_inp, 1)                         # the clip in hand, no more
        self.assertEqual(fk["depthcrafter"].answers, [1])
        # a new session: the run file read again, new adapters, a new sequencer
        j2 = Journal.load(self.project)
        seq2 = self.sequencer(self.adapters(fk, Journal.load(self.project).options, log))
        seq2.begin(j2)
        self.drive(seq2)
        self.assertEqual(seq2.state, "finished", seq2.reason)
        self.check_finished(j2, log, fk)
        inp = [c for c in fk["inpainting"].calls if c[0] == "_start"]
        self.assertEqual(len(inp[-1][1]), 4)                  # the resume started only what was left

    def test_groups_of_two_with_pause_and_resume(self):
        fk = self.fakes()
        log = []
        opts = self.options(order="groups", group_size=2)
        j = Journal.create(opts)
        seq = self.sequencer(self.adapters(fk, opts, log))
        seq.begin(j)
        # pause during the second group's Splatting
        self.drive(seq, until=lambda: seq.stage == "Splatting" and seq.state == "running"
                   and len([c for c in fk["splatting"].calls if c[0] == "startOnly"]) == 2)
        seq.pause()
        self.drive(seq)
        self.assertEqual(seq.state, "paused")
        j2 = Journal.load(self.project)
        self.assertEqual(j2.state, "paused")
        self.assertEqual(j2.summary()["stages"]["merging"]["done"], 2)
        seq2 = self.sequencer(self.adapters(fk, j2.options, log))
        seq2.begin(j2)
        self.drive(seq2)
        self.assertEqual(seq2.state, "finished", seq2.reason)
        self.check_finished(j2, log, fk)
        groups = [c[1] for c in fk["depthcrafter"].calls if c[0] == "start"]
        self.assertEqual([[os.path.splitext(os.path.basename(p))[0] for p in g] for g in groups],
                         [FIVE[0:2], FIVE[2:4], FIVE[4:]])


class DoAgainFilesTest(IntegrationTest):
    """again.move with the real adapters: a scene's files put back so the step can run it (user, 2026-12-27)."""

    test_per_stage_with_pause_and_resume = test_groups_of_two_with_pause_and_resume = None

    def to_the_question(self, fk, log, break_it, **kw):
        opts = self.options(**kw)
        j = Journal.create(opts)
        seq = self.sequencer(self.adapters(fk, opts, log))
        seq.OFFER_S = 0.0                          # nobody answers
        undo = break_it(fk)
        seq.begin(j)
        self.drive(seq)
        self.assertTrue(seq.asking, seq.reason)
        self.assertEqual(log, [])
        undo()
        return j, seq

    def again(self, j, seq):
        from studio.autoconvert import again
        stages = {f["clip"]: again.move(self.project, f["clip"], f["stage"], f["error"]) for f in j.failed_clips()}
        seq.runAgain(stages)
        self.drive(seq)
        return stages

    def test_depth_map_failed(self):
        fk, log = self.fakes(), []

        def broken(fk):
            fk["depthcrafter"].fail = {FIVE[1], FIVE[3]}
            return lambda: fk["depthcrafter"].fail.clear()
        for order in ("per_stage", "groups"):
            with self.subTest(order):
                j, seq = self.to_the_question(fk, log, broken, order=order, group_size=2)
                self.assertEqual(self.again(j, seq), {FIVE[1]: "depthcrafter", FIVE[3]: "depthcrafter"})
                self.check_finished(j, log, fk)
                shutil.rmtree(self.project)
                fk, log = self.fakes(), []

    def test_no_splats_or_no_inpaint(self):
        for stage, run in (("splatting", "startOnly"), ("inpainting", "_start")):
            with self.subTest(stage):
                fk, log = self.fakes(), []
                real = fk[stage]._run

                def broken(fk, stage=stage, real=real):
                    fk[stage]._run = lambda paths: real([p for p in paths if FIVE[2] not in p])
                    return lambda: setattr(fk[stage], "_run", real)
                j, seq = self.to_the_question(fk, log, broken)
                self.assertEqual(self.again(j, seq), {FIVE[2]: stage})
                self.check_finished(j, log, fk)
                shutil.rmtree(self.project)

    def test_turned_down_by_the_check(self):
        real = A.check_scene
        self.addCleanup(setattr, A, "check_scene", real)
        fk, log = self.fakes(), []

        def broken(fk):
            A.check_scene = lambda m, s, d: A.FLAT_WHY if FIVE[1] in m else ""
            return lambda: setattr(A, "check_scene", lambda m, s, d: "")
        j, seq = self.to_the_question(fk, log, broken)
        old = P.clip_outputs(self.project, FIVE[1])["merged"]
        self.assertEqual(self.again(j, seq), {FIVE[1]: "depthcrafter"})
        self.check_finished(j, log, fk)
        aside = os.path.join(os.path.dirname(old), "replaced", os.path.basename(old))
        self.assertTrue(os.path.isfile(aside))                       # kept, out of every scan
        self.assertNotIn("replaced", "".join(sum((s["files"] for s in merge_all.scan_folder(
            self.dirs["merged"])["scenes"]), [])))

    def test_wrong_length_goes_back_to_the_step_that_made_it(self):
        from studio.autoconvert import again
        fk, log = self.fakes(), []
        real, probe = A.check_scene, merge_all.probe
        self.addCleanup(setattr, A, "check_scene", real)
        self.addCleanup(setattr, merge_all, "probe", probe)
        for bad, want in (("_splatted", "splatting"), ("_inpainted", "inpainting"), ("_merged", "merging")):
            with self.subTest(want):
                fk, log = self.fakes(), []
                merge_all.probe = lambda p, count=True, bad=bad: {"frames": 50 if bad in p else 100}

                def broken(fk):
                    A.check_scene = lambda m, s, d: "Its 3D video has 50 frames" if FIVE[1] in m else ""
                    return lambda: setattr(A, "check_scene", lambda m, s, d: "")
                j, seq = self.to_the_question(fk, log, broken)
                self.assertEqual(self.again(j, seq), {FIVE[1]: want})
                self.check_finished(j, log, fk)
                shutil.rmtree(self.project)

    def test_move_cut_short_can_be_done_again(self):
        from studio import send_back
        from studio.autoconvert import again
        fk, log = self.fakes(), []
        real, mv = A.check_scene, send_back._move
        self.addCleanup(setattr, A, "check_scene", real)
        self.addCleanup(setattr, send_back, "_move", mv)

        def broken(fk):
            A.check_scene = lambda m, s, d: A.FLAT_WHY if FIVE[1] in m else ""
            return lambda: setattr(A, "check_scene", lambda m, s, d: "")
        j, seq = self.to_the_question(fk, log, broken)
        send_back._move = lambda s, d: "in use" if "_inpainted" in s else mv(s, d)
        with self.assertRaises(OSError):
            again.move(self.project, FIVE[1], "merging", A.FLAT_WHY)
        send_back._move = mv
        self.assertEqual(self.again(j, seq), {FIVE[1]: "depthcrafter"})
        self.check_finished(j, log, fk)

    def test_kept_in_2d_even_when_failures_wait_for_you(self):
        fk, log = self.fakes(), []
        fk["depthcrafter"].fail = {FIVE[1]}
        opts = self.options(on_fail="stop")
        j = Journal.create(opts)
        seq = self.sequencer(self.adapters(fk, opts, log))
        seq.begin(j)
        self.drive(seq)
        self.assertFalse(seq.asking)
        seq.resume()
        self.drive(seq)
        self.assertTrue(seq.asking, seq.reason)
        seq.keepIn2D()
        self.drive(seq)
        self.assertEqual(seq.state, "finished", seq.reason)
        self.assertEqual(log[-1]["black"], [FIVE[1]])


_SEEN_BEFORE: dict = {}


def setUpModule():
    # in a full run other modules have already loaded CUDA or the estimator: only what THIS module's tests did counts
    torch = sys.modules.get("torch")
    _SEEN_BEFORE["cuda"] = bool(torch is not None and torch.cuda.is_initialized())
    _SEEN_BEFORE["modules"] = {n for n in ("core.splatting.convergence", "dependency.convergence_estimator")
                               if n in sys.modules}


# ---- Inpainting V2 as the run's Inpaint engine (user, 2026-12-14) -------------------------------------------

class FakeInpaintingV2(FakeStage):
    """Inpainting V2's surface as the adapter drives it: _only + _begin() (Process Selected's path), Stop After
    Clip, stop, its sibling V1 (whose Encoding Options it uses); writes <clip>_..._inpainted_sbs.v2.mp4."""

    STAGE = "inpainting_v2"
    FIELDS = (("lowres", "input_folder"), ("output", "output_folder"))
    DEFAULTS = {"input_folder": "", "output_folder": "", "offload_mode": "Group offload", "inference_steps": "3",
                "tile_num": "1", "use_distill_lora": False, "use_lcm_sampler": False, "move_to_finished": True}

    def __init__(self, shell, sibling=None, **kw):
        super().__init__(shell, **kw)
        self._sibling = sibling
        self._only = None
        self._test = None
        self._stop_after = False

    def _begin(self, job=None):
        if job is not None:                    # FakeStage's own job runner
            return super()._begin(job)
        only = sorted(self._only or ())
        self.calls.append(("_begin", only))
        assert only, "Auto Convert must never start the whole folder"
        super()._begin(lambda: self._run(only))

    def _run(self, only):
        from core.common.clip_names import v2_inpainted_name
        inp, out = (self._map.value(k) for k in ("input_folder", "output_folder"))
        for p in only:
            stem = os.path.splitext(os.path.basename(p))[0]
            write(os.path.join(out, v2_inpainted_name(stem, "sbs", ".mp4")))
            to_finished(p, inp)

    @property
    def stopAfterClip(self):
        return self._stop_after

    def toggleStopAfterClip(self):
        self.calls.append(("toggleStopAfterClip",))
        if self._job is not None:
            self._stop_after = not self._stop_after

    def stop(self):
        self.calls.append(("stop",))
        self._job = None


class InpaintingV2EngineTest(_Base):
    def fakes(self, **kw):
        fk = super().fakes(**kw)
        fk["inpainting_v2"] = FakeInpaintingV2(self.shell, sibling=fk["inpainting"], **kw)
        return fk

    def v2(self, **kw):
        return self.options(inpaint_engine="v2", **kw)

    def lowres(self, clips):
        return [write(f"{self.dirs['splats']}/lowres/{c}_1920_splatted2.mp4") for c in clips]

    def test_v2_runs_the_inpaint_step(self):
        fk = self.fakes()
        self.lowres(FIVE[:2])
        ads = A.build(fk, self.shell, self.project, self.v2(), estimate=fake_estimate())
        ad = ads["inpainting"]
        ad.current._card_fn, ad.current._fp8_fn = (lambda: 16.0), (lambda: False)
        self.assertEqual(ad.name, "Inpainting V2")
        res = self.run_stage(ad, FIVE[:2])
        self.assertEqual(res, {c: ("done", "") for c in FIVE[:2]})
        self.assertEqual(fk["inpainting"].calls, [])                      # V1 never started
        self.assertEqual(fk["inpainting_v2"].calls[0][0], "_begin")
        self.assertEqual(fk["inpainting_v2"]._test, False)
        v = fk["inpainting_v2"]._values()
        # MMGP by default, 4 steps, Tiles 2 on a 16 GB card, the Fewer-Steps LoRA + LCM on
        self.assertEqual((v["offload_mode"], v["inference_steps"], v["tile_num"], v["use_distill_lora"],
                          v["use_lcm_sampler"]), ("MMGP streaming (int8)", "4", "2", True, True))
        # V2 encodes with V1's Encoding Options: the run's DNxHR switch went onto V1's page
        self.assertEqual(fk["inpainting"]._map.value("dnxhr_fullres_split"), False)
        # the merged step finds V2's .v2 outputs as the clips' inpainted videos
        self.assertTrue(all(P.clip_outputs(self.project, c)["inpainted"].endswith(".v2.mp4") for c in FIVE[:2]))

    def test_v1_by_default_and_back_after_a_retarget(self):
        fk = self.fakes()
        ads = A.build(fk, self.shell, self.project, self.options(), estimate=fake_estimate())
        self.assertEqual(ads["inpainting"].name, "Inpainting")
        A.retarget(ads, self.project, self.v2())
        self.assertEqual(ads["inpainting"].name, "Inpainting V2")
        A.retarget(ads, self.project, self.options())
        self.assertEqual(ads["inpainting"].name, "Inpainting")

    def test_steps_offload_and_small_card(self):
        fk = self.fakes()
        ad = A.InpaintingV2Adapter(fk["inpainting_v2"], self.shell, self.project, self.v2(v2_steps=6, v2_offload="None"),
                                   card_fn=lambda: 8.0, fp8_fn=lambda: False)
        ad.apply_options()
        v = fk["inpainting_v2"]._values()
        # 6 steps; None needs 28 GB, so an 8 GB card streams with MMGP, and Tiles 3 there
        self.assertEqual((v["inference_steps"], v["offload_mode"], v["tile_num"]), ("6", "MMGP streaming (int8)", "3"))
        ad = A.InpaintingV2Adapter(fk["inpainting_v2"], self.shell, self.project, self.v2(v2_offload="None"),
                                   card_fn=lambda: 31.5, fp8_fn=lambda: False)
        ad.apply_options()
        self.assertEqual(fk["inpainting_v2"]._values()["offload_mode"], "None")      # a big card keeps its pick
        ad = A.InpaintingV2Adapter(fk["inpainting_v2"], self.shell, self.project, self.v2(v2_offload="FP8 resident"),
                                   card_fn=lambda: 23.99, fp8_fn=lambda: False)
        ad.apply_options()
        self.assertEqual(fk["inpainting_v2"]._values()["offload_mode"], "MMGP streaming (int8)")   # no FP8 download

    def test_auto_mode_dilation_v1_and_v2(self):
        fk = self.fakes()
        sp = fk["splatting"]
        for c in FIVE[:2]:
            write(f"{self.dirs['source']}/finished/{c}.mp4")
            write(f"{self.dirs['depth']}/{c}_depth.mp4")
        side = lambda c: json.loads(Path(f"{self.dirs['depth']}/{c}_depth.fssidecar").read_text(encoding="utf-8"))  # noqa: E731
        self.run_stage(A.PrepareAdapter(sp, self.shell, self.project, self.options(), estimate=fake_estimate()), FIVE[:1])
        pair = lambda c: (side(c)["depth_dilate_size_x"], side(c)["depth_dilate_left"])  # noqa: E731
        self.assertEqual(pair(FIVE[0]), (4.0, -1.0))                     # V1: Auto Convert's, not the page's 3.5 / 0
        self.run_stage(A.PrepareAdapter(sp, self.shell, self.project, self.v2(), estimate=fake_estimate()), FIVE[:2])
        self.assertEqual((pair(FIVE[0]), pair(FIVE[1])), ((4.0, -1.0), (4.0, -1.0)))   # V2 the same
        for opts in (self.options(), self.v2()):
            sp._map.insert("depth_dilate_size_x", "6"); sp._map.insert("depth_dilate_left", "4")
            A.SplattingAdapter(sp, self.shell, self.project, opts).apply_options()
            # the page too, for clips without a sidecar: whatever it held
            self.assertEqual((float(sp._map.value("depth_dilate_size_x")), float(sp._map.value("depth_dilate_left"))),
                             (4.0, -1.0))

    def test_settings_checks_name_v2(self):
        fk = self.fakes()
        rows = dict(A.settings_checks(fk, self.v2()))
        self.assertIn("Inpainting V2 settings", rows)
        self.assertNotIn("Inpainting settings", rows)

    def test_time_left_counts_v2(self):
        from studio.autoconvert import simple
        self.assertEqual(simple.weights(self.options())["inpainting"], simple.WEIGHTS["inpainting"])
        w4, w6 = (simple.weights(self.v2(v2_steps=s))["inpainting"] for s in (4, 6))
        self.assertGreater(w4, simple.WEIGHTS["inpainting"])
        self.assertGreater(w6, w4)

    def test_options_round_trip(self):
        o = Options.from_dict({"inpaint_engine": "v2", "v2_steps": 6, "v2_offload": "Transformer only"})
        self.assertEqual((o.inpaint_engine, o.v2_steps, o.v2_offload), ("v2", 6, "Transformer only"))
        o = Options.from_dict({"inpaint_engine": "v9", "v2_steps": 5, "v2_offload": "Disk"})
        self.assertEqual((o.inpaint_engine, o.v2_steps, o.v2_offload), ("v1", 4, "auto"))


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)
    settings_store.CONFIG_DIR, job_handoff._RECORD_PATH = _BEFORE
    after = _REAL_RECORD.read_bytes() if _REAL_RECORD.is_file() else None
    assert after == _REAL_BEFORE, "the user's last_jobs.json changed"
    torch = sys.modules.get("torch")
    if torch is not None and not _SEEN_BEFORE.get("cuda"):
        assert not torch.cuda.is_initialized(), "CUDA was initialised"
    for name in ("core.splatting.convergence", "dependency.convergence_estimator"):
        if name not in _SEEN_BEFORE.get("modules", ()):
            assert name not in sys.modules, f"{name} was imported"


if __name__ == "__main__":
    unittest.main()
