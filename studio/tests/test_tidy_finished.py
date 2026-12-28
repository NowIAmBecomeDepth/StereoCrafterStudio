"""Tidy Finished Folders (studio/tidy_finished.py; user, 2026-12-10): a chapter folder's
finished/finished/... levels collapse into its one finished/. Temp folders only; the
Recycle Bin is stood in."""

from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

import studio.tests  # noqa: E402,F401  -- the settings and the job record go to a temp folder, before the project loads
from core.common import recycle_bin as RB
from studio import tidy_finished as TF


class TidyFinishedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tidy_finished_"))
        self.ch = self.tmp / "Chapter 28 - Test"
        self.f1 = self.ch / "finished"
        self.f2 = self.f1 / "finished"
        self.f3 = self.f2 / "finished"
        self.f4 = self.f3 / "finished"
        self.f4.mkdir(parents=True)
        self.recycled = []
        self._saved = RB.send_to_recycle_bin

        def recycle(path, may_delete_for_good=True):      # the Recycle Bin, stood in for
            self.assertFalse(may_delete_for_good, "a tidy may only ever recycle")
            rel = Path(path).relative_to(self.ch)
            self.recycled.append((str(rel.parent).replace("\\", "/"), Path(path).name,
                                  Path(path).read_bytes()))
            os.remove(path)
            return True
        RB.send_to_recycle_bin = recycle

    def tearDown(self):
        RB.send_to_recycle_bin = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, folder: Path, name: str, data: bytes, age: float = 0.0) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        p = folder / name
        p.write_bytes(data)
        t = time.time() - age
        os.utime(p, (t, t))
        return p

    def tidy(self):
        acts = TF.plan(str(self.ch))
        return TF.apply(str(self.ch), acts)

    def test_the_nested_levels_collapse_into_one_finished(self):
        self.put(self.ch, "new.mp4", b"not run yet")
        self.put(self.f1, "one.mp4", b"1")
        self.put(self.f2, "two.mp4", b"2")
        self.put(self.f2, "two.fssidecar", b"s2")
        self.put(self.f3, "three.mp4", b"3")
        self.put(self.f4, "four.mp4", b"4")
        self.put(self.f4, "four.fssidecar", b"s4")
        self.put(self.f4, "four.shift.json", b"{}")
        res = self.tidy()
        self.assertEqual(sorted(os.listdir(self.f1)), ["four.fssidecar", "four.mp4", "four.shift.json",
                                                       "one.mp4", "three.mp4", "two.fssidecar", "two.mp4"])
        self.assertEqual((self.f1 / "four.fssidecar").read_bytes(), b"s4")
        self.assertEqual((self.ch / "new.mp4").read_bytes(), b"not run yet", "a clip not run yet moved")
        self.assertFalse(self.f2.exists(), "the emptied finished/finished stayed")
        self.assertEqual((res["moved"], res["recycled"], res["kept"]), (6, 0, []))
        self.assertEqual(self.recycled, [])

    def test_the_plan_alone_changes_nothing(self):
        self.put(self.f3, "three.mp4", b"3")
        acts = TF.plan(str(self.ch))
        self.assertEqual([(a.kind, os.path.basename(a.src)) for a in acts], [("move", "three.mp4")])
        self.assertTrue((self.f3 / "three.mp4").exists())

    def test_nothing_deeper_than_one_finished_is_nothing_to_do(self):
        shutil.rmtree(self.f2)
        self.put(self.f1, "one.mp4", b"1")
        self.assertEqual(TF.plan(str(self.ch)), [])
        self.assertEqual(TF.plan(str(self.tmp / "missing")), [])

    def test_an_identical_copy_goes_to_the_recycle_bin(self):
        a = self.put(self.f1, "a.mp4", b"same", age=100)
        b = self.put(self.f3, "a.mp4", b"same")
        os.utime(b, (os.path.getatime(a), os.path.getmtime(a)))
        res = self.tidy()
        self.assertEqual((self.f1 / "a.mp4").read_bytes(), b"same")
        self.assertEqual(len(self.recycled), 1)
        self.assertEqual(self.recycled[0][1:], ("a.mp4", b"same"))
        self.assertEqual(res["kept"], [])

    def test_a_different_namesake_the_newer_keeps_the_name_and_the_older_is_recycled(self):
        self.put(self.f1, "a.mp4", b"old render", age=1000)
        self.put(self.f4, "a.mp4", b"new render")
        self.tidy()
        self.assertEqual((self.f1 / "a.mp4").read_bytes(), b"new render")
        self.assertEqual(self.recycled, [("finished", "a.mp4", b"old render")])

    def test_a_sidecar_stays_with_its_clip(self):
        # the deeper clip is the newer; the shallower copy's sidecar was touched later -- it is still
        # the old clip's sidecar, and the new clip keeps its own
        self.put(self.f1, "a.mp4", b"old clip", age=1000)
        self.put(self.f1, "a.fssidecar", b"old sidecar", age=0)
        self.put(self.f3, "a.mp4", b"new clip", age=500)
        self.put(self.f3, "a.fssidecar", b"new sidecar", age=500)
        self.tidy()
        self.assertEqual((self.f1 / "a.mp4").read_bytes(), b"new clip")
        self.assertEqual((self.f1 / "a.fssidecar").read_bytes(), b"new sidecar")
        self.assertEqual(sorted(r[2] for r in self.recycled), [b"old clip", b"old sidecar"])

    def test_a_copy_that_cannot_be_recycled_is_never_overwritten(self):
        RB.send_to_recycle_bin = lambda path, may_delete_for_good=True: False
        self.put(self.f1, "a.mp4", b"old", age=1000)
        self.put(self.f3, "a.mp4", b"new")
        res = self.tidy()
        self.assertEqual((self.f1 / "a.mp4").read_bytes(), b"old")
        self.assertEqual((self.f3 / "a.mp4").read_bytes(), b"new")
        self.assertEqual(len(res["kept"]), 2)          # the old one (no bin) and the new one (blocked)
        self.assertTrue(self.f3.exists(), "a folder still holding a file was removed")

    def test_other_folders_merge_file_by_file(self):
        self.put(self.f1 / "edit_history", "a.json", b"first")
        self.put(self.f3 / "edit_history", "b.json", b"second")
        self.put(self.f4 / "DepthCrafter", "c.mp4", b"third")
        self.tidy()
        self.assertEqual(sorted(os.listdir(self.f1 / "edit_history")), ["a.json", "b.json"])
        self.assertEqual((self.f1 / "DepthCrafter" / "c.mp4").read_bytes(), b"third")
        self.assertFalse(self.f2.exists())

    def test_pair_keys(self):
        self.assertEqual(TF.pair_key("x_depth.mp4"), TF.pair_key("x_depth.fssidecar"))
        self.assertEqual(TF.pair_key("Clip.MP4"), TF.pair_key("clip_framebreak.mkv"))
        self.assertEqual(TF.pair_key("clip.mp4"), TF.pair_key("clip.shift.json"))
        self.assertNotEqual(TF.pair_key("clip.mp4"), TF.pair_key("clip2.mp4"))


class _Holder:
    """A preview: it lets go of its files when asked (release_for_job) and is told when to come back."""
    def __init__(self, log):
        self.log = log

    def release_for_job(self, then):
        self.log.append("let go")
        then()

    def restore_after_job(self):
        self.log.append("back")


class _Jobs:
    def __init__(self):
        self.busy = None

    def running(self):
        return self.busy


class ShellTidyTest(unittest.TestCase):
    """Settings > Projects' row: Shell.tidyFinishedScan / tidyFinished on a temp project."""

    @classmethod
    def setUpClass(cls):
        from studio.tests._qt import app
        cls.app = app()

    def setUp(self):
        import studio.tests  # noqa: F401  -- the data redirect
        import studio.settings_store as ss
        from core.ui import job_handoff as jh
        self.tmp = Path(tempfile.mkdtemp(prefix="tidy_shell_"))
        for mod, attr, val in ((ss, "CONFIG_DIR", self.tmp / "config"),
                               (jh, "_RECORD_PATH", str(self.tmp / "last_jobs.json"))):
            self.addCleanup(setattr, mod, attr, getattr(mod, attr))
            setattr(mod, attr, val)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self._saved = RB.send_to_recycle_bin
        self.addCleanup(setattr, RB, "send_to_recycle_bin", self._saved)
        RB.send_to_recycle_bin = lambda path, may_delete_for_good=True: (os.remove(path), True)[1]
        movie = self.tmp / "Movie"
        self.src = movie / "Movie Source Clips" / "Chapter 3 - Name"
        self.dep = movie / "Movie DepthMaps" / "Chapter 3 - Name"
        (movie / "Movie Splats").mkdir(parents=True)
        self.hi = movie / "Movie Splats" / "Chapter 3 - Name" / "hires"
        self.lo = movie / "Movie Splats" / "Chapter 3 - Name" / "lowres"
        for d, name in ((self.src, "c.mp4"), (self.dep, "c_depth.mp4"),
                        (self.hi, "c_3840_splatted2.mp4"), (self.lo, "c_1280_splatted2.mp4")):
            deep = d / "finished" / "finished" / "finished"
            deep.mkdir(parents=True)
            (deep / name).write_bytes(b"x")
            (deep / (os.path.splitext(name)[0] + ".fssidecar")).write_bytes(b"s")
        from studio.shell import StudioShell
        self.shell = StudioShell()
        self.shell.projectFolder = str(movie).replace("\\", "/")
        self.log = []
        self.shell.file_holders = [_Holder(self.log)]
        self.shell.jobs = self.jobs = _Jobs()
        self.done = []
        self.shell.tidyFinishedDone.connect(lambda r: self.done.append(dict(r)))
        self.shell.projectRefreshed.connect(lambda: self.log.append("refreshed"))
        self.num = next(c["num"] for c in self.shell.listChapters() if "Chapter 3" in c["name"])

    def test_the_dry_run_lists_both_folders_and_moves_nothing(self):
        s = self.shell.tidyFinishedScan(self.num)
        self.assertEqual([(f["role"], f["moves"], f["levels"]) for f in s["folders"]],
                         [("Source", 2, 3), ("Depth Maps", 2, 3), ("Hi-Res Splats", 2, 3), ("Lo-Res Splats", 2, 3)])
        self.assertEqual((s["moves"], s["recycles"], s["refused"]), (8, 0, ""))
        self.assertTrue((self.src / "finished" / "finished" / "finished" / "c.mp4").exists())

    def test_the_previews_let_go_first_then_both_folders_are_tidied(self):
        self.shell.tidyFinished(self.num)
        self.assertEqual(self.log, ["let go", "back", "refreshed"])
        self.assertEqual(sorted(os.listdir(self.src / "finished")), ["c.fssidecar", "c.mp4"])
        self.assertEqual(sorted(os.listdir(self.dep / "finished")), ["c_depth.fssidecar", "c_depth.mp4"])
        self.assertEqual(sorted(os.listdir(self.hi / "finished")), ["c_3840_splatted2.fssidecar", "c_3840_splatted2.mp4"])
        self.assertEqual(sorted(os.listdir(self.lo / "finished")), ["c_1280_splatted2.fssidecar", "c_1280_splatted2.mp4"])
        self.assertFalse((self.lo / "finished" / "finished").exists())
        self.assertEqual((self.done[0]["moved"], self.done[0]["kept"]), (8, []))
        self.assertIn("Chapter 3", self.done[0]["chapter"])

    def test_refused_while_a_stage_runs(self):
        self.jobs.busy = ("splatting", "Splatting", None)
        self.assertIn("Splatting is running", self.shell.tidyFinishedScan(self.num)["refused"])
        self.shell.tidyFinished(self.num)
        self.assertEqual(self.log, [], "a preview was asked to let go during a job")
        self.assertTrue((self.src / "finished" / "finished" / "finished" / "c.mp4").exists())
        self.assertIn("Splatting is running", self.done[0]["refused"])


if __name__ == "__main__":
    unittest.main()
