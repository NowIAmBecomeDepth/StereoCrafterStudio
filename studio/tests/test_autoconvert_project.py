"""Auto Convert's project folder (studio/autoconvert/project.py): create() makes a flat project that
core.ui.chapters' own functions read as one unit with its Whole entry and every stage role resolved
(no project file unless name matching needs one, and then one that settles it); a second create()
changes nothing; paths() is chapters' stage_paths; clip_outputs() finds each stage's file for a clip by
the stages' own naming, before and after the "finished" moves; Scene Cut's clips found in scene order.
Temp folders only; Studio's settings and the job record redirected; the movie is never touched.

    python -m unittest studio.tests.test_autoconvert_project
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio import settings_store  # noqa: E402
from core.ui import chapters, job_handoff  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="autoconvert-project-")
# studio.tests' own redirect, put back at the end (a full run's later modules): see test_autoconvert_adapters
_BEFORE = (Path(os.environ["STEREOCRAFTER_TEST_CONFIG_DIR"]), os.environ["STEREOCRAFTER_TEST_RECORD_PATH"])
settings_store.CONFIG_DIR = Path(_TMP) / "config"
job_handoff._RECORD_PATH = os.path.join(_TMP, "last_jobs.json")

from studio.autoconvert import project as P  # noqa: E402


def fwd(p) -> str:
    return str(p).replace("\\", "/").rstrip("/")


def touch(path: str, data: bytes = b"x") -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return fwd(path)


def move_down(path: str, levels: int = 1) -> str:
    """`path` into <its folder>/finished (`levels` deep), as a stage's move does."""
    folder = os.path.dirname(path)
    for _ in range(levels):
        folder = os.path.join(folder, "finished")
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, os.path.basename(path))
    os.replace(path, dest)
    return fwd(dest)


def listing(root: str):
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for n in dirnames + filenames:
            p = os.path.join(dirpath, n)
            out[fwd(p)] = os.path.getmtime(p)
    return out


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ac-proj-", dir=_TMP)
        self.addCleanup(shutil.rmtree, self.root, True)
        self.movie = touch(os.path.join(self.root, "media", "My Film.mkv"), b"movie")
        self.project = fwd(os.path.join(self.root, "My Film 3D"))


class CreateTest(_Tmp):
    def test_flat_unit_every_role_resolves(self):
        stat_before = os.stat(self.movie)
        info = P.create(self.movie, self.project)
        dirs = info["dirs"]
        self.assertEqual(set(dirs), set(chapters.ROLES))
        for role, folder in dirs.items():
            self.assertTrue(os.path.isdir(folder), role)
            self.assertEqual(fwd(folder), fwd(os.path.join(self.project, chapters.DEFAULT_NAMES[role])))
        # chapters' own reading of it
        self.assertEqual(chapters.find_units(self.project), [""])
        self.assertTrue(chapters.is_flat(self.project))
        self.assertEqual(chapters.list_entries(self.project), [(chapters.WHOLE, chapters.WHOLE_NAME)])
        found = chapters.find_stage_dirs(self.project)
        self.assertEqual({r: fwd(p) for r, p in found.items()}, {r: fwd(p) for r, p in dirs.items()})
        self.assertFalse(os.path.exists(os.path.join(self.project, chapters.PROJECT_FILE)))
        self.assertFalse(info["project_file"])
        self.assertTrue(info["flat"])
        self.assertEqual(info["name"], "My Film")
        # every stage's roles through stage_paths on the WHOLE entry
        W = chapters.WHOLE
        sp = lambda st: {k: fwd(v) for k, v in chapters.stage_paths(st, self.project, W).items()}  # noqa: E731
        self.assertEqual(sp("scenecut"), {"output": dirs["source"]})
        self.assertEqual(sp("depthcrafter"), {"input": dirs["source"], "output": dirs["depth"]})
        self.assertEqual(sp("splatting"), {"source": dirs["source"], "depth": dirs["depth"], "output": dirs["splats"]})
        self.assertEqual(sp("inpainting"), {"lowres": dirs["splats"] + "/lowres", "hires": dirs["splats"] + "/hires",
                                            "output": dirs["inpainted"]})
        self.assertEqual(sp("merging"), {"inpainted": dirs["inpainted"], "original": dirs["source"],
                                         "mask": dirs["splats"] + "/hires", "output": dirs["merged"]})
        # Scene Cut's whole-movie pick goes to the same Source folder
        self.assertEqual(fwd(chapters.stage_paths("scenecut", self.project, -1)["output"]), dirs["source"])
        # the movie untouched
        st = os.stat(self.movie)
        self.assertEqual((st.st_size, st.st_mtime), (stat_before.st_size, stat_before.st_mtime))

    def test_idempotent(self):
        first = P.create(self.movie, self.project)
        before = listing(self.project)
        second = P.create(self.movie, self.project)
        self.assertEqual(first, second)
        self.assertEqual(listing(self.project), before)

    def test_project_file_only_when_names_are_ambiguous(self):
        os.makedirs(os.path.join(self.project, "Depth"))       # shorter than DepthMaps: it would win
        info = P.create(self.movie, self.project)
        self.assertTrue(info["project_file"])
        found = chapters.find_stage_dirs(self.project)
        self.assertEqual(fwd(found["depth"]), fwd(os.path.join(self.project, "DepthMaps")))
        self.assertEqual({r: fwd(p) for r, p in found.items()}, {r: fwd(p) for r, p in info["dirs"].items()})
        before = listing(self.project)
        self.assertEqual(P.create(self.movie, self.project), info)
        self.assertEqual(listing(self.project), before)
        self.assertTrue(chapters.is_flat(self.project))

    def test_paths_are_stage_paths(self):
        P.create(self.movie, self.project)
        got = P.paths(self.project)
        for stage in P.PATH_STAGES:
            want = {k: fwd(v) for k, v in chapters.stage_paths(stage, self.project, chapters.WHOLE).items()}
            self.assertEqual(got[stage], want, stage)
        # resolved: an input followed down to the finished level holding the clips
        dirs = got["dirs"]
        clip = touch(os.path.join(dirs["source"], "My Film-Scene-0001.mp4"))
        move_down(clip)
        self.assertEqual(P.paths(self.project, resolve=True)["splatting"]["source"], dirs["source"] + "/finished")
        self.assertEqual(P.paths(self.project, resolve=True)["depthcrafter"]["input"], dirs["source"] + "/finished")


class ClipOutputsTest(_Tmp):
    def setUp(self):
        super().setUp()
        self.dirs = P.create(self.movie, self.project)["dirs"]
        self.clip = "My Film-Scene-0001"

    def make_all(self, clip: str):
        d, c = self.dirs, clip
        return {
            "source": touch(f"{d['source']}/{c}.mp4"),
            "depth": touch(f"{d['depth']}/{c}_depth.mp4"),
            "hires": touch(f"{d['splats']}/hires/{c}_1920_splatted2.mp4"),
            "lowres": touch(f"{d['splats']}/lowres/{c}_1920_splatted2.mp4"),
            "inpainted": touch(f"{d['inpainted']}/{c}_1920_inpainted_right_eye.mp4"),
            "merged": touch(f"{d['merged']}/{c}_1920_merged_full_sbs.mp4"),
        }

    def test_before_the_moves(self):
        made = self.make_all(self.clip)
        self.make_all("My Film-Scene-00010")          # a longer clip's files must never be taken
        out = P.clip_outputs(self.project, self.clip)
        for key, path in made.items():
            self.assertEqual(out[key], path, key)
        self.assertEqual(out["sidecar"], f"{self.dirs['depth']}/{self.clip}_depth.fssidecar")
        self.assertEqual(out["source_failed"], "")

    def test_after_the_moves(self):
        made = self.make_all(self.clip)
        moved = {
            "source": move_down(made["source"], 2),        # DepthCrafter, then Splatting
            "depth": move_down(made["depth"]),             # Splatting
            "hires": move_down(made["hires"], 2),          # Inpainting, then Merging
            "lowres": move_down(made["lowres"]),           # Inpainting
            "inpainted": move_down(made["inpainted"]),     # Merging
            "merged": made["merged"],
        }
        out = P.clip_outputs(self.project, self.clip)
        for key, path in moved.items():
            self.assertEqual(out[key], path, key)
        self.assertEqual(out["sidecar"], f"{self.dirs['depth']}/finished/{self.clip}_depth.fssidecar")

    def test_index_is_made_froms_rule(self):
        """ClipIndex (one listing for many clips) finds what send_on.made_from finds, clip by clip."""
        from studio.send_on import made_from
        made = self.make_all(self.clip)
        self.make_all("My Film-Scene-00010")
        self.make_all("My Film-Scene-0002")
        move_down(made["depth"])
        touch(f"{self.dirs['depth']}/{self.clip}_depth.mp4")        # a newer map above the moved one
        ix = P.ClipIndex(self.project)
        for clip in (self.clip, "My Film-Scene-00010", "My Film-Scene-0002", "My Film-Scene-0099"):
            for folder, must in ((self.dirs["depth"], "_depth"), (self.dirs["splats"] + "/hires", "_splatted"),
                                 (self.dirs["inpainted"], "_inpainted"), (self.dirs["merged"], "_merged")):
                self.assertEqual(fwd(ix.made_from(folder, clip, must)), fwd(made_from(folder, clip, must)),
                                 (clip, folder))
            self.assertEqual(P.clip_outputs(self.project, clip, ix), P.clip_outputs(self.project, clip))

    def test_nothing_yet_and_failed(self):
        out = P.clip_outputs(self.project, self.clip)
        self.assertTrue(all(v == "" for v in out.values()), out)
        bad = touch(f"{self.dirs['source']}/failed/{self.clip}.mp4")
        out = P.clip_outputs(self.project, self.clip)
        self.assertEqual((out["source"], out["source_failed"]), ("", bad))

    def test_is_complete(self):
        made = self.make_all(self.clip)
        self.assertTrue(P.is_complete(made["merged"]))
        touch(made["merged"] + ".part")
        self.assertFalse(P.is_complete(made["merged"]))
        empty = touch(f"{self.dirs['merged']}/empty.mp4", b"")
        self.assertFalse(P.is_complete(empty))
        self.assertFalse(P.is_complete(""))
        self.assertFalse(P.is_complete(f"{self.dirs['merged']}/nothing.mp4"))


class SceneClipsTest(_Tmp):
    def test_scene_order_across_levels(self):
        src = P.create(self.movie, self.project)["dirs"]["source"]
        touch(f"{src}/My Film-Scene-0010.mp4")
        move_down(touch(f"{src}/My Film-Scene-0002.mp4"))
        move_down(touch(f"{src}/My Film-Scene-0001.mp4"), 2)
        touch(f"{src}/failed/My Film-Scene-0003.mp4")
        touch(f"{src}/Other-Scene-0004.mp4")               # another movie's
        touch(f"{src}/My Film-Scene-0005_submask.mp4")     # not a clip
        touch(f"{src}/My Film-Scene-0006.mp4.part")        # not finished
        got = P.scene_clips(self.project, self.movie)
        self.assertEqual([(s, n) for s, n, _p in got],
                         [("My Film-Scene-0001", 1), ("My Film-Scene-0002", 2), ("My Film-Scene-0003", 3),
                          ("My Film-Scene-0010", 10)])
        self.assertEqual(P.missing_scenes([n for _s, n, _p in got]), [4, 5, 6, 7, 8, 9])
        self.assertEqual(P.missing_scenes([1, 2, 3], expected=5), [4, 5])
        self.assertEqual(P.missing_scenes([]), [])


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)
    settings_store.CONFIG_DIR, job_handoff._RECORD_PATH = _BEFORE


if __name__ == "__main__":
    unittest.main()
