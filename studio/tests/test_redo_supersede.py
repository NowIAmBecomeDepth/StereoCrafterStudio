"""redo_supersede (user, 2026-12-05: "all marker clip redos should overtake the old clip for all stages that are
redone"): after a marker colour's batch, a clip's older outputs -- another container, a "name (2)", V1 beside V2 --
go to the Recycle Bin; anything else stays. Temp folders and a fake Recycle Bin only."""

import os
import shutil
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import studio.tests  # noqa: E402,F401  -- the settings and the job record go to a temp folder, before the project loads
from core.common import redo_supersede as RS

OLD = time.time() - 40 * 86400          # an October file


def put(path, data=b"x" * 64, mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


class OvertakenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="redo_supersede_")
        self.root = os.path.join(self.tmp, "SM Splats", "Chapter 25")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def p(self, *parts):
        return os.path.join(self.root, *parts)

    def run_batch(self, write, stems=("gob00107195",), roots=None):
        roots = roots or [self.root]
        before = RS.snapshot(roots)
        since = time.time()
        write()
        return sorted(os.path.relpath(x, self.root).replace("\\", "/")
                      for x in RS.overtaken(roots, before, stems, since))

    def test_another_container_and_a_copy_n_are_overtaken(self):
        """The JJJ case: October's hires .mp4 beside the redo's DNxHR .mov, and a lowres "(2)" from a move."""
        put(self.p("hires", "finished", "gob00107195_1920_splatted2.mp4"), mtime=OLD)
        put(self.p("lowres", "finished", "gob00107195_1408_splatted2 (2).mp4"), mtime=OLD + 3600)
        put(self.p("lowres", "finished", "gob00107195_1408_splatted2.mp4"), mtime=OLD)
        got = self.run_batch(lambda: (put(self.p("hires", "finished", "gob00107195_1920_splatted2.mov")),
                                      put(self.p("lowres", "finished", "gob00107195_1408_splatted2.mp4"))))
        self.assertEqual(got, ["hires/finished/gob00107195_1920_splatted2.mp4",
                               "lowres/finished/gob00107195_1408_splatted2 (2).mp4"])

    def test_finished_levels_are_one_place_but_hires_and_lowres_are_two(self):
        put(self.p("hires", "gob00107195_1920_splatted2.mp4"), mtime=OLD)          # a level up from the new one
        put(self.p("lowres", "gob00107195_1408_splatted2.mp4"), mtime=OLD)         # not redone: stays
        got = self.run_batch(lambda: put(self.p("hires", "finished", "finished", "gob00107195_1920_splatted2.mov")))
        self.assertEqual(got, ["hires/gob00107195_1920_splatted2.mp4"])

    def test_other_clips_sidecars_and_set_aside_folders_stay(self):
        put(self.p("gob00107195_depth.mp4"), mtime=OLD)
        put(self.p("gob00107195_depth.fssidecar"), mtime=OLD)                     # the clip's settings
        put(self.p("DepthCrafter", "gob00107195_depth.mp4"), mtime=OLD)           # VDA's set-aside DC map
        put(self.p("edit_history", "gob00107195_depth.original.mp4"), mtime=OLD)
        put(self.p("gob00107391_depth.mov"), mtime=OLD)                           # another clip
        put(self.p("gob00107195x_depth.mov"), mtime=OLD)                          # a longer name
        got = self.run_batch(lambda: put(self.p("finished", "gob00107195_depth.mkv")))
        self.assertEqual(got, ["gob00107195_depth.mp4"])

    def test_v1_and_v2_inpaints_are_one_output(self):
        put(self.p("gob00107195_1920_inpainted_right_eye.mp4"), mtime=OLD)
        got = self.run_batch(lambda: put(self.p("gob00107195_1920_inpainted_right_eye.v2.mp4")))
        self.assertEqual(got, ["gob00107195_1920_inpainted_right_eye.mp4"])

    def test_a_file_moved_in_is_not_a_new_one(self):
        """Moves keep the modified time: a stage moving an old file into the tree overtakes nothing."""
        outside = put(os.path.join(self.tmp, "elsewhere", "gob00107195_1920_splatted2.mkv"), mtime=OLD + 60)
        put(self.p("gob00107195_1920_splatted2.mp4"), mtime=OLD)
        got = self.run_batch(lambda: shutil.move(outside, self.p("finished")))
        self.assertEqual(got, [])

    def test_an_empty_new_file_overtakes_nothing(self):
        put(self.p("gob00107195_1920_merged_full_sbs_R.mp4"), mtime=OLD)
        got = self.run_batch(lambda: put(self.p("gob00107195_1920_merged_full_sbs_R.mov"), data=b""))
        self.assertEqual(got, [])

    def test_left_and_right_merges_are_two_outputs(self):
        put(self.p("gob00107195_1920_merged_full_sbs_L.mov"), mtime=OLD)
        put(self.p("gob00107195_1920_merged_full_sbs_R.mp4"), mtime=OLD)
        got = self.run_batch(lambda: put(self.p("gob00107195_1920_merged_full_sbs_R.mov")))
        self.assertEqual(got, ["gob00107195_1920_merged_full_sbs_R.mp4"])

    def test_an_overtaken_splat_takes_its_old_frame_break_mask(self):
        put(self.p("gob00107195_1920_splatted2.mp4"), mtime=OLD)
        put(self.p("gob00107195_1920_splatted2_framebreak.mkv"), mtime=OLD)
        put(self.p("gob00107391_1920_splatted2_framebreak.mkv"), mtime=OLD)       # another clip's: stays
        got = self.run_batch(lambda: put(self.p("gob00107195_1920_splatted2.mov")))
        self.assertEqual(got, ["gob00107195_1920_splatted2.mp4", "gob00107195_1920_splatted2_framebreak.mkv"])

    def test_a_clip_not_in_the_batch_is_left_alone(self):
        put(self.p("gob00107195_1920_splatted2.mp4"), mtime=OLD)
        got = self.run_batch(lambda: put(self.p("gob00107195_1920_splatted2.mov")), stems=("gob00107391",))
        self.assertEqual(got, [])

    def test_a_field_at_a_finished_level_reads_the_whole_tree(self):
        put(self.p("hires", "gob00107195_1920_splatted2.mp4"), mtime=OLD)
        roots = [self.p("finished")]
        before = RS.snapshot(roots)
        since = time.time()
        put(self.p("hires", "finished", "gob00107195_1920_splatted2.mov"))
        got = RS.overtaken(roots, before, ["gob00107195"], since)
        self.assertEqual([os.path.basename(x) for x in got], ["gob00107195_1920_splatted2.mp4"])

    def test_recycle_keeps_what_the_bin_refuses(self):
        a = put(self.p("a.mp4"))
        b = put(self.p("b.mp4"))
        done, kept = RS.recycle([a, b], send=lambda p: p == a)
        self.assertEqual((done, kept), ([a], [b]))


if __name__ == "__main__":
    unittest.main()
