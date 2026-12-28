"""ClipQueue while a job runs (audit 2026-09-28 #28). The list is held so the
job's clips keep their rows -- but frame counts for those same clips were
dropped too (Splatting's H / L bars divide by them: they never filled), and a
rescan asked for mid-job (a folder or chapter changed) was lost for good.
The scan itself is stood in for; no files are read."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from PySide6.QtCore import QCoreApplication, QEventLoop  # noqa: E402

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio import clip_queue as Q  # noqa: E402

from studio.tests._qt import app as _qt_app
app = _qt_app()   # a GUI app: the whole suite shares it (tests/_qt.py)


def pump(until, sec=5.0):
    end = time.time() + sec
    while not until() and time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 20)
        time.sleep(0.01)
    QCoreApplication.processEvents(QEventLoop.AllEvents, 20)
    return until()


class ClipRatioTests(unittest.TestCase):
    """Each clip's aspect-ratio class beside it in the list (user, 2026-10-11)."""

    def test_a_fixture_clip_and_an_unreadable_one(self):
        sys.path.insert(0, str(Path(__file__).with_name("checks")))
        import _fixtures
        clip = str(_fixtures.path("small") / "src" / "clipA.mp4")        # 640x360
        cache = {}
        self.assertEqual(Q.clip_ratio(clip, cache), "16:9")
        self.assertEqual(len(cache), 1)
        self.assertEqual(Q.clip_ratio(clip, cache), "16:9")             # cached
        self.assertEqual(Q.clip_ratio("no_such_clip.mp4", {}), "")


class HeldQueueTests(unittest.TestCase):
    def setUp(self):
        self.folder = ["a.mp4", "b.mp4"]
        self.counts = {"a.mp4": 10, "b.mp4": 20, "c.mp4": 30}
        self.frames_gate = None
        saved = (Q.merge_clips, Q.merge_fx, Q.frame_count)
        self.addCleanup(lambda: (setattr(Q, "merge_clips", saved[0]), setattr(Q, "merge_fx", saved[1]),
                                 setattr(Q, "frame_count", saved[2])))
        Q.merge_clips = lambda values: list(self.folder)
        Q.merge_fx = lambda values, paths: [[False] for _ in paths]

        def frame_count(path, cache):
            if self.frames_gate is not None:
                self.frames_gate()
            return self.counts[path]
        Q.frame_count = frame_count
        self.q = Q.ClipQueue("merging", lambda: {})

    def scanned(self):
        self.q.rescan()
        self.assertTrue(pump(lambda: self.q.property("clipFrames") == [self.counts[p] for p in self.folder]))

    def test_frame_counts_for_the_listed_clips_land_while_held(self):
        import threading
        release = threading.Event()
        self.frames_gate = lambda: release.wait(5)
        self.q.rescan()
        self.assertTrue(pump(lambda: self.q.property("clipPaths") == self.folder))
        self.q.hold(True)                   # the job starts before the counts are in
        release.set()
        self.assertTrue(pump(lambda: self.q.property("clipFrames") == [10, 20], 3),
                        f"frame counts dropped while held: {self.q.property('clipFrames')}")

    def test_a_rescan_asked_for_mid_job_happens_after_it(self):
        self.scanned()
        self.q.hold(True)
        self.folder = ["c.mp4"]             # a folder / chapter change during the run
        self.q.rescan()
        pump(lambda: False, 0.6)
        self.assertEqual(self.q.property("clipPaths"), ["a.mp4", "b.mp4"], "the held list changed mid-job")
        self.q.hold(False)
        self.assertTrue(pump(lambda: self.q.property("clipPaths") == ["c.mp4"], 3),
                        f"the change was lost: {self.q.property('clipPaths')}")

    def test_the_list_is_read_again_after_a_job(self):
        """A tester (2026-10-29): Splatting's and Merging's list didn't update after a job."""
        self.scanned()
        self.q.hold(True)
        self.folder = ["b.mp4"]             # the batch moved a.mp4 to finished/
        self.q.hold(False)
        self.assertTrue(pump(lambda: self.q.property("clipPaths") == ["b.mp4"], 3),
                        f"the finished clip is still listed: {self.q.property('clipPaths')}")

    def test_a_badge_refresh_mid_job_waits_for_the_job(self):
        self.scanned()
        self.q.hold(True)
        Q.merge_fx = lambda values, paths: [[True] for _ in paths]   # a sidecar saved mid-job
        self.q.refreshFx()
        self.assertEqual(self.q.property("clipFx"), [[False], [False]], "badges changed mid-job")
        self.q.hold(False)
        self.assertTrue(pump(lambda: self.q.property("clipFx") == [[True], [True]], 3), "the badges were not re-read")

    def test_shift_click_ticks_a_run_at_once(self):
        self.folder = ["a.mp4", "b.mp4", "c.mp4"]
        self.scanned()
        seen = []
        self.q.checkedChanged.connect(lambda: seen.append(1))
        self.q.setCheckedMany(["a.mp4", "b.mp4"], True)
        self.assertEqual(self.q.property("checked"), [True, True, False])
        self.assertEqual(len(seen), 1, "one change for the run, not one a row")
        self.q.setCheckedMany(["a.mp4", "b.mp4"], True)
        self.assertEqual(len(seen), 1, "nothing changed: no signal")
        self.q.setCheckedMany(["b.mp4", "c.mp4"], False)
        self.assertEqual(self.q.property("checked"), [True, False, False])


class NaturalOrderTests(unittest.TestCase):
    """A tester (2026-10-29): DepthCrafter listed clip_1100 next to clip_110, not after clip_1009."""

    def test_numbers_sort_as_numbers(self):
        from core.common.clip_names import natural_key
        names = ["clip_1100.mp4", "clip_110.mp4", "Clip_9.mp4", "clip_1009.mp4", "clip_10.mp4", "intro.mp4"]
        self.assertEqual(sorted(names, key=natural_key),
                         ["Clip_9.mp4", "clip_10.mp4", "clip_110.mp4", "clip_1009.mp4", "clip_1100.mp4", "intro.mp4"])

    def test_depthcrafter_lists_and_runs_in_that_order(self):
        from studio.stages.depthcrafter.runner import discover_sources
        with tempfile.TemporaryDirectory() as d:
            for n in ("clip_1100.mp4", "clip_110.mp4", "clip_1009.mp4"):
                Path(d, n).write_bytes(b"")
            want = ["clip_110.mp4", "clip_1009.mp4", "clip_1100.mp4"]
            specs, _single = discover_sources(d)
            self.assertEqual([os.path.basename(s["path"]) for s in specs], want)
            self.assertEqual([os.path.basename(p) for p in Q.dc_clips({"input_dir_or_file_var": d})], want)

    def test_every_stage_lists_and_runs_in_that_order(self):
        """User, 2026-10-29: every stage by number, not DepthCrafter only -- each list, and each
        batch in the same order (Splatting's setup, Inpainting V2's gather, Inpainting V1's and
        Merging's run_batch_process)."""
        import types
        nums = ("1100", "110", "1009")
        want = ["110", "1009", "1100"]
        num = lambda p: os.path.splitext(os.path.basename(p))[0].split("_")[1]
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for sub in ("src", "depth", "lowres", "inpainted", "mask"):
                (d / sub).mkdir()
            for n in nums:
                (d / "src" / f"clip_{n}.mp4").write_bytes(b"")
                (d / "depth" / f"clip_{n}_depth.mp4").write_bytes(b"")
                (d / "lowres" / f"clip_{n}_640_splatted2.mp4").write_bytes(b"")
                (d / "inpainted" / f"clip_{n}_640_inpainted_right_eye.mp4").write_bytes(b"")
                (d / "mask" / f"clip_{n}_640_splatted2.mp4").write_bytes(b"")
            pairs = Q.splat_pairs({"input_source_clips": str(d / "src"), "input_depth_maps": str(d / "depth")})
            self.assertEqual([num(v) for v, _p in pairs], want, "Splatting's list")
            self.assertEqual([num(p) for p in Q.inpaint_clips({"input_folder": str(d / "lowres")})], want,
                             "Inpainting's list")
            self.assertEqual([num(p) for p in Q.inpaint_v2_clips({"input_folder": str(d / "lowres")})], want,
                             "Inpainting V2's list")
            self.assertEqual([num(p) for p in Q.merge_clips({"inpainted_folder": str(d / "inpainted"),
                                                              "mask_folder": str(d / "mask")})], want,
                             "Merging's list")
            # the batches
            import queue
            import threading
            from core.splatting.batch_processing import BatchProcessor
            bp = BatchProcessor(queue.Queue(), threading.Event())
            setup = bp.setup_batch_processing(types.SimpleNamespace(
                input_source_clips=str(d / "src"), input_depth_maps=str(d / "depth"),
                output_splatted=str(d / "out"), move_to_finished=False))
            self.assertEqual([num(p) for p in setup.input_videos], want, "Splatting's batch")
            from studio.stages.inpainting_v2 import engine as V2E
            self.assertEqual([num(p) for p in V2E.WanInpaintRunner._gather_videos(None, str(d / "lowres"))], want,
                             "Inpainting V2's batch")
        # Inpainting V1's and Merging's batch lists are made inside run_batch_process: their sort, in the
        # generated engines (test_inpainting / test_merging SyncTest prove the engines are the generators')
        for mod, line in (("studio/stages/inpainting/engine.py",
                           "input_videos.sort(key=lambda p: natural_key(os.path.basename(p)))"),
                          ("studio/stages/merging/engine.py",
                           "inpainted_videos.sort(key=lambda p: natural_key(os.path.basename(p)))")):
            self.assertIn(line, (REPO / mod).read_text(encoding="utf-8"), mod)

class MultiMapFoldersTests(unittest.TestCase):
    """user 2026-09-29: the Depth Map Editor's edit_history (the maps Use in
    Splatting replaced, and its pending render) is never a map folder."""

    def test_edit_history_is_not_a_map(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "src").mkdir()
            (d / "src" / "clip.mp4").write_bytes(b"v")
            for sub in ("edit_history", "maps"):
                (d / "depth" / sub).mkdir(parents=True)
            (d / "depth" / "edit_history" / "clip_depth.mp4").write_bytes(b"a pending render")
            (d / "depth" / "maps" / "clip_depth.mp4").write_bytes(b"the map")
            pairs = Q.splat_pairs({"input_source_clips": str(d / "src"), "input_depth_maps": str(d / "depth"),
                                   "multi_map": True})
            self.assertEqual([Path(p).parent.name for _v, p in pairs], ["maps"])


class SplatFxTests(unittest.TestCase):
    """audit 2026-09-28 (PERF): the badges come from one listing of the
    sidecar folder; they still follow a sidecar that is saved again or gone."""

    def test_badges_follow_the_sidecars(self):
        import json
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            depths = [str(d / "a_depth.mp4"), str(d / "b_depth.mp4")]
            side = d / "a_depth.fssidecar"
            side.write_text(json.dumps({"keyframe_track": True}))
            cache = {}
            vals = {"input_depth_maps": str(d)}
            # fourteen flags a clip: the tenth a DVD map (2026-11-07, 6743699), the thirteenth a blended one (2026-12-21),
            # the last an H3 one (2026-12-22)
            self.assertEqual(Q.splat_fx(vals, depths, cache),
                             [[True, False, False, True, False, False, False, False, False, False] + [False] * 4, [False] * 14])
            side.write_text(json.dumps({"boost_amount": 0.5}))
            os.utime(side, (1, 2_000_000_000))
            self.assertEqual(Q.splat_fx(vals, depths, cache)[0],
                             [False, False, True, True, False, False, False, False, False, False] + [False] * 4)
            # Particles on (user, 2026-10-08): the seventh flag
            side.write_text(json.dumps({"rain_mode": "moving"}))
            os.utime(side, (1, 2_000_000_100))
            self.assertEqual(Q.splat_fx(vals, depths, cache)[0],
                             [False, False, False, True, False, False, True, False, False, False] + [False] * 4)
            side.write_text(json.dumps({"rain_mode": "off"}))
            os.utime(side, (1, 2_000_000_200))
            self.assertFalse(Q.splat_fx(vals, depths, cache)[0][6])
            side.unlink()
            self.assertEqual(Q.splat_fx(vals, depths, cache)[0], [False] * 14)

    def test_rain_badge_only_from_a_saved_sidecar(self):
        """user, 2026-10-10: Rain turned on in the page lit the badge on every clip (bug sweep
        A2 made it follow the page where the sidecar said nothing). Like the other effects, only a
        sidecar that saved Rain on shows it."""
        import json
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            depths = [str(d / "a_depth.mp4"), str(d / "b_depth.mp4")]
            side = d / "a_depth.fssidecar"
            side.write_text(json.dumps({"convergence_plane": 0.5}))     # from before Particles
            cache = {}
            moving = {"input_depth_maps": str(d), "rain_mode": "moving"}
            off = {"input_depth_maps": str(d), "rain_mode": "off"}
            self.assertEqual([row[6] for row in Q.splat_fx(moving, depths, cache)], [False, False],
                             "the page's Rain alone lights no badge")
            self.assertEqual([row[6] for row in Q.splat_fx(off, depths, cache)], [False, False])
            side.write_text(json.dumps({"rain_mode": "moving"}))
            os.utime(side, (1, 2_000_000_000))
            self.assertEqual([row[6] for row in Q.splat_fx(off, depths, cache)], [True, False],
                             "a sidecar that saved Rain on shows it, whatever the page says")


class ErasedBadgeTests(unittest.TestCase):
    """user, 2026-10-16: a clip Erase from Clip took an object out of gets an "Object removed" badge (the
    eighth flag) -- in Splatting's list (the clip itself) and Merging's (its original, by core name)."""

    def setUp(self):
        import json
        import tempfile
        from core.removal import erase as E
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.src = self.d / "src"
        hist = self.src / "edit_history"
        hist.mkdir(parents=True)
        self.erased, self.plain = self.src / "shotA.mp4", self.src / "shotB.mp4"
        for p in (self.erased, self.plain):
            p.write_bytes(b"clip")
        orig = hist / "shotA.original.mp4"
        orig.write_bytes(b"the original")
        json.dump({"live": E._file_id(str(self.erased)), "original": str(orig)},
                  open(E.record_path(str(self.erased)), "w", encoding="utf-8"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_splatting(self):
        depths = [str(self.d / "shotA_depth.mp4"), str(self.d / "shotB_depth.mp4")]
        rows = Q.splat_fx({"input_depth_maps": str(self.d)}, depths, {}, [str(self.erased), str(self.plain)])
        self.assertEqual([r[7] for r in rows], [True, False])

    def test_a_clip_changed_since_isnt_an_erase(self):
        import os
        os.utime(self.erased, (1, 2_000_000_000))       # replaced: the record no longer fits it
        rows = Q.splat_fx({"input_depth_maps": str(self.d)}, [str(self.d / "x_depth.mp4")], {}, [str(self.erased)])
        self.assertFalse(rows[0][7])

    def test_a_vda_map(self):
        # user, 2026-10-25: a badge on the clips whose depth map Video Depth Anything made (its tag)
        import subprocess
        from core.vda.output import TAG
        maps = [self.d / "shotA_depth.mp4", self.d / "shotB_depth.mp4"]
        for p, tag in zip(maps, (["-metadata", f"comment={TAG}"], [])):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=64x32:d=0.2",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", *tag, str(p)], check=True)
        cache = {}
        rows = Q.splat_fx({"input_depth_maps": str(self.d)}, [str(m) for m in maps], cache)
        self.assertEqual([r[8] for r in rows], [True, False])
        self.assertEqual(Q.splat_fx({"input_depth_maps": str(self.d)}, [str(maps[0])], cache)[0][8], True)  # cached
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=64x32:d=0.3",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(maps[0])], check=True)   # DepthCrafter's again
        self.assertFalse(Q.splat_fx({"input_depth_maps": str(self.d)}, [str(maps[0])], cache)[0][8])

    def test_a_blended_map(self):
        # user, 2026-12-21: a badge of its own; each map one badge only
        import subprocess
        from core.vda.output import BLEND_TAG, DVD_TAG, H3_TAG, TAG
        maps = [self.d / f"m{i}_depth.mp4" for i in range(5)]
        for p, tag in zip(maps, (BLEND_TAG, DVD_TAG, TAG, "", H3_TAG)):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=64x32:d=0.2",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-metadata", f"comment={tag}", str(p)], check=True)
        rows = Q.splat_fx({"input_depth_maps": str(self.d)}, [str(m) for m in maps], {})
        self.assertEqual([(r[8], r[9], r[12], r[13]) for r in rows],
                         [(False, False, True, False), (False, True, False, False), (True, False, False, False),
                          (False,) * 4, (False, False, False, True)])

    def test_merging(self):
        inp = self.d / "inpainted"
        inp.mkdir()
        paths = [str(inp / "shotA_1920_inpainted_right_eye.mp4"), str(inp / "shotB_1920_inpainted_right_eye.mp4")]
        rows = Q.merge_fx({"original_folder": str(self.src), "inpainted_folder": str(inp)}, paths)
        self.assertEqual([r[7] for r in rows], [True, False])
        self.assertEqual(len(rows[0]), 11)   # + Splatting's VDA and DVD (never Merging's), then V2's (2026-11-25)


class DepthEditedBadgeTests(unittest.TestCase):
    """user 2026-09-30: a clip whose depth map Splatting reads is an edit from
    the Depth Map Editor (Use in Splatting) gets a badge -- the last flag."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.live = self.d / "clip_depth.mp4"
        self.live.write_bytes(b"the edited map")
        (self.d / "other_depth.mp4").write_bytes(b"untouched")

    def tearDown(self):
        self.tmp.cleanup()

    def edited(self):
        depths = [str(self.live), str(self.d / "other_depth.mp4")]
        return [f[4] for f in Q.splat_fx({"input_depth_maps": str(self.d)}, depths, {})]

    def keep_original(self, folder, record=True):
        import json
        from core.depthedit.project import file_id
        folder.mkdir(parents=True, exist_ok=True)
        backup = folder / "clip_depth.mp4" if folder.name == "originals" else folder / "clip_depth.original.mp4"
        backup.write_bytes(b"the original map")
        if record:
            Path(str(backup) + ".edit.json").write_text(json.dumps({"live": file_id(str(self.live))}))

    def test_no_edit_no_badge(self):
        self.assertEqual(self.edited(), [False, False])

    def test_the_edit_in_use_has_the_badge(self):
        self.keep_original(self.d / "edit_history")
        self.assertEqual(self.edited(), [True, False])

    def test_a_map_regenerated_since_is_not_an_edit(self):
        self.keep_original(self.d / "edit_history")
        self.live.write_bytes(b"DepthCrafter made this one again, longer")
        self.assertEqual(self.edited(), [False, False])

    def test_an_original_kept_before_the_record_existed_counts(self):
        self.keep_original(self.d / "edit_history", record=False)
        self.assertEqual(self.edited(), [True, False])

    def test_the_old_edited_originals_layout_counts(self):
        self.keep_original(self.d / "edited" / "originals")
        self.assertEqual(self.edited(), [True, False])


class TextMaskBadgeTests(unittest.TestCase):
    """user 2026-10-03: a clip Detect Text saved a mask for (<clip>_submask.mp4
    beside it, which a render uses) gets a badge -- the sixth flag."""

    def test_the_mask_beside_the_clip(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            clips = [str(d / "src" / "a.mp4"), str(d / "src" / "b.mp4")]
            (d / "src").mkdir()
            depths = [str(d / "a_depth.mp4"), str(d / "b_depth.mp4")]
            vals = {"input_depth_maps": str(d)}
            self.assertEqual([f[5] for f in Q.splat_fx(vals, depths, {}, clips)], [False, False])
            (d / "src" / "A_submask.mp4").write_bytes(b"mask")       # Windows: any case
            self.assertEqual([f[5] for f in Q.splat_fx(vals, depths, {}, clips)], [True, False])
            self.assertEqual(Q.splat_fx(vals, depths, {})[0][5], False)  # no clips given: no text mask


class TicksTests(unittest.TestCase):
    """user 2026-09-30: tick clips for Process Selected / Move to Finished."""

    def queue(self, paths):
        q = Q.ClipQueue("splatting", lambda: {})
        q._on_done((list(paths), [p.replace(".mp4", "_depth.mp4") for p in paths]))
        return q

    def test_tick_all_none_and_order(self):
        q = self.queue(["C:/a/one.mp4", "C:/a/two.mp4", "C:/a/three.mp4"])
        self.assertEqual(q.property("checked"), [False, False, False])
        q.setChecked("C:/a/three.mp4", True)
        q.setChecked("C:/a/one.mp4", True)
        self.assertEqual(q.property("checkedCount"), 2)
        self.assertEqual(q.checked_paths(), ["C:/a/one.mp4", "C:/a/three.mp4"])      # the list's order
        q.checkAll()
        self.assertEqual(q.property("checked"), [True, True, True])
        q.checkNone()
        self.assertEqual(q.property("checkedCount"), 0)

    def test_a_clip_that_leaves_the_list_is_no_longer_ticked(self):
        q = self.queue(["C:/a/one.mp4", "C:/a/two.mp4"])
        q.checkAll()
        q._on_done((["C:/a/two.mp4"], ["C:/a/two_depth.mp4"]))
        self.assertEqual(q.checked_paths(), ["C:/a/two.mp4"])
        q._on_done((["C:/a/one.mp4", "C:/a/two.mp4"], ["", ""]))      # back again: not re-ticked
        self.assertEqual(q.checked_paths(), ["C:/a/two.mp4"])


class MoveToFinishedTests(unittest.TestCase):
    """Move Selected to Finished moves what a batch moves for each clip, and
    the moved clips leave the list (user, 2026-09-30)."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, *parts):
        p = self.d.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        return str(p)

    def test_splat_moves_the_clip_its_depth_and_sidecars(self):
        v = self.touch("src", "shot.mp4")
        dep = self.touch("depth", "shot_depth.mp4")
        sc = self.touch("depth", "shot_depth.fssidecar")
        self.touch("depth", "other_depth.fssidecar")
        moves = Q.splat_finished_moves({"input_depth_maps": str(self.d / "depth")}, [(v, dep)])
        self.assertEqual(moves, [(v, str(self.d / "src")), (dep, str(self.d / "depth")), (sc, str(self.d / "depth"))])

    def test_merge_moves_the_inpainted_its_splat_and_original(self):
        inp = self.touch("inp", "shot_1408_inpainted_right_eye.mp4")
        inp_sc = self.touch("inp", "shot_1408_inpainted_right_eye.fssidecar")
        grid = self.touch("mask", "shot_1408_splatted4.mp4")
        self.touch("mask", "shotB_1408_splatted4.mp4")                     # another clip: stays
        orig = self.touch("orig", "shot.mp4")
        orig_sc = self.touch("orig", "shot.fssidecar")
        vals = {"inpainted_folder": str(self.d / "inp"), "mask_folder": str(self.d / "mask"),
                "original_folder": str(self.d / "orig")}
        got = Q.merge_finished_moves(vals, [inp])
        self.assertEqual(got, [(inp, str(self.d / "inp")), (inp_sc, str(self.d / "inp")),
                               (grid, str(self.d / "mask")), (orig, str(self.d / "orig")),
                               (orig_sc, str(self.d / "orig"))])

    def test_moved_clips_leave_the_list(self):
        for n in ("one", "two"):
            self.touch("src", f"{n}.mp4")
            self.touch("depth", f"{n}_depth.mp4")
        vals = {"input_source_clips": str(self.d / "src"), "input_depth_maps": str(self.d / "depth")}
        q = Q.ClipQueue("splatting", lambda: vals)
        q.rescan()
        self.assertTrue(pump(lambda: len(q.property("clips")) == 2))
        q.setChecked(str(self.d / "src" / "one.mp4"), True)
        moved = []
        q.movedToFinished.connect(lambda n, left: moved.append((n, list(left))))
        q.moveCheckedToFinished()
        self.assertTrue(pump(lambda: moved and q.property("clips") == ["two.mp4"], 10))
        self.assertEqual(moved, [(1, [])])
        self.assertTrue((self.d / "src" / "finished" / "one.mp4").exists())
        self.assertTrue((self.d / "depth" / "finished" / "one_depth.mp4").exists())
        self.assertEqual(q.property("checkedCount"), 0)

    def test_never_while_a_job_holds_the_list(self):
        v = self.touch("src", "one.mp4")
        q = Q.ClipQueue("splatting", lambda: {})
        q._on_done(([v], [""]))
        q.checkAll()
        q.hold(True)
        q.moveCheckedToFinished()
        self.assertFalse(q.property("moving"))
        self.assertTrue(os.path.exists(v))


class OtherStagesTests(unittest.TestCase):
    """DepthCrafter's and Inpainting's lists, and the rows' "Play ..." files
    (user, 2026-10-10), over empty stand-in files in a temp folder."""

    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp())

    def touch(self, *parts):
        p = self.tmp.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"")
        return str(p)

    def test_inpainting_lists_the_lo_res_splats_and_finds_each_hi_res(self):
        a = self.touch("lo", "shot-0006_640_splatted2.mp4")
        b = self.touch("lo", "shot-0007_640_splatted4.mov")
        self.touch("lo", "notes.txt")
        hi = self.touch("hi", "shot-0006_1920_splatted2.mp4")
        self.touch("hi", "shot-0006_1920_splatted4.mp4")        # another layout: not its match
        self.assertEqual(Q.inpaint_clips({"input_folder": str(self.tmp / "lo")}), [a, b])
        self.assertEqual(Q.inpaint_hires_of(a, str(self.tmp / "hi")), hi)
        self.assertEqual(Q.inpaint_hires_of(b, str(self.tmp / "hi")), "")
        self.assertEqual(Q.inpaint_hires_of(a, str(self.tmp / "lo")), "")      # the same folder: none

    def test_inpainting_moves_the_splat_its_sidecar_and_its_hi_res(self):
        a = self.touch("lo", "shot-0006_640_splatted2.mp4")
        sc = self.touch("lo", "shot-0006_640_splatted2.spsidecar")
        hi = self.touch("hi", "shot-0006_1920_splatted2.mp4")
        moves = Q.inpaint_finished_moves({"hires_blend_folder": str(self.tmp / "hi")}, [a])
        self.assertEqual(moves, [(a, str(self.tmp / "lo")), (sc, str(self.tmp / "lo")), (hi, str(self.tmp / "hi"))])

    def test_depthcrafter_moves_each_source_beside_itself(self):
        a = self.touch("src", "a.mp4")
        self.assertEqual(Q.dc_finished_moves([a]), [(a, str(self.tmp / "src"))])

    def test_inpainting_v2_plays_the_inpainted_clip_once_there(self):
        """user, 2026-11-24: play a clip V2 finished while its batch goes on -- not one still being written (.part)."""
        splat = self.touch("lo", "finished", "clipA_1184_splatted2.mp4")
        out = self.tmp / "out"
        self.touch("out", "clipA_1184_inpainted_right_eye.v2.mp4.part")           # mid-run: no clip yet
        self.touch("out", "clipAB_1184_inpainted_right_eye.v2.mp4")               # another clip's
        v1 = self.touch("out", "clipA_1920_inpainted_right_eye.mp4")              # V1's of it: never V2's to play
        q = Q.ClipQueue("inpainting_v2", lambda: {"output_folder": str(out)})
        self.assertEqual([i["text"] for i in q.playables(splat)], ["Play Splat"])
        done = self.touch("out", "clipA_1184_inpainted_right_eye.v2.mp4")
        os.utime(v1, (time.time() + 100, time.time() + 100))                    # V1's the newer: still not it
        self.assertEqual(q.playables(splat), [{"text": "Play Splat", "path": splat},
                                              {"text": "Play Inpainted Clip", "path": done}])
        self.assertIn({"text": "Open Inpainted Clip in Explorer", "path": done}, q.explorables(splat))

    def test_inpainting_v2_rows_its_inpaint_was_made_before_are_green(self):
        """user, 2026-11-25: a clip V2 inpainted in an earlier session shows as done (green) -- a V1 inpaint of it
        doesn't count, nor another clip's."""
        a = self.touch("lo", "clipA_1184_splatted2.mp4")
        b = self.touch("lo", "clipB_1184_splatted2.mp4")
        c = self.touch("lo", "clipC_1184_splatted2.mp4")
        self.touch("out", "finished", "clipA_1408_inpainted_right_eye.v2.mp4")     # moved a level down since
        self.touch("out", "clipB_1920_inpainted_right_eye.mp4")                    # V1's
        self.touch("out", "clipCC_1184_inpainted_right_eye.v2.mp4")                # another clip's
        from studio.send_on import v2_made
        values = {"output_folder": str(self.tmp / "out")}
        self.assertEqual(v2_made([a, b, c], values), [True, False, False])
        self.assertEqual(v2_made([a], {}), [False], "no output folder: nothing made")
        src = (Path(__file__).resolve().parents[1] / "qml" / "Studio" / "JobQueue.qml").read_text(encoding="utf-8")
        self.assertIn("!!queue.made[index]", src, "a made row is drawn as finished")

    def test_a_rerun_takes_this_stages_chapter_when_the_stage_before_has_no_folders(self):
        """user, 2026-11-24: V2's Rerun in Splatting -- "Set Splatting's Input Source Clips and Input Depth Maps
        folders first" while Splatting had its first-run folders and V2 was on a chapter."""
        from PySide6.QtCore import QObject

        class Owner(QObject):
            _chapter_num = 6

        class Splat:
            def __init__(self, values, chapters=(6,)):
                self.values, self.picked, self._chapter_num = values, [], -1
                self._chapters, self._known = [], [{"num": n, "name": f"Ch {n}"} for n in chapters]

            def _values(self):
                return dict(self.values)

            def refreshChapters(self):
                self._chapters = list(self._known)

            def pickChapter(self, num):
                self.picked.append(num)
                self._chapter_num = num

        owner = Owner()
        q = Q.ClipQueue("inpainting_v2", lambda: {}, owner)
        gone = {"input_source_clips": str(self.tmp / "nope_src"), "input_depth_maps": str(self.tmp / "nope_dep")}
        sp = Splat(gone)
        q._follow_chapter("splatting", sp)
        self.assertEqual(sp.picked, [6], "no folders on disk: it takes V2's chapter")
        q._follow_chapter("splatting", sp)
        self.assertEqual(sp.picked, [6], "already on it: not picked again")
        (self.tmp / "src").mkdir(); (self.tmp / "dep").mkdir()
        there = Splat({"input_source_clips": str(self.tmp / "src"), "input_depth_maps": str(self.tmp / "dep")})
        q._follow_chapter("splatting", there)
        self.assertEqual(there.picked, [], "folders set by hand and there: left alone")
        other = Splat(gone, chapters=(3,))
        q._follow_chapter("splatting", other)
        self.assertEqual(other.picked, [], "a chapter Splatting doesn't have: left alone")
        owner._chapter_num = -1
        none = Splat(gone)
        q._follow_chapter("splatting", none)
        self.assertEqual(none.picked, [], "this stage on no chapter and no clip to go by: left alone")

        # V2 on folders set by hand (the user's case): the chapter whose Splatting output holds the clip
        class Shell:
            def stagePaths(self, stage, num, name):
                return {"output": str(self.root / f"SM Splats/Ch {num}")}
        shell = Shell()
        shell.root = self.tmp
        by_hand = Splat(gone, chapters=(6, 16))
        by_hand._shell = shell
        clip = str(self.tmp / "SM Splats" / "Ch 6" / "lowres" / "finished" / "x_1408_splatted2.mp4")
        q._follow_chapter("splatting", by_hand, [clip])
        self.assertEqual(by_hand.picked, [6], "Ch 6's splats: Splatting's Ch 6 (not Ch 16, whose name starts alike)")
        elsewhere = Splat(gone, chapters=(6,))
        elsewhere._shell = shell
        q._follow_chapter("splatting", elsewhere, [str(self.tmp / "Desktop" / "x_1408_splatted2.mp4")])
        self.assertEqual(elsewhere.picked, [], "splats outside every chapter: left alone")

    def test_merging_plays_the_original_and_the_splat(self):
        inp = self.touch("inp", "mA_320_inpainted_right_eye.mp4")
        orig = self.touch("orig", "mA.mp4")
        splat = self.touch("mask", "mA_1920_splatted2.mp4")
        got = Q.merge_related({"original_folder": str(self.tmp / "orig"), "mask_folder": str(self.tmp / "mask")}, inp)
        self.assertEqual(got, [("Play Original", orig), ("Play Splat", splat)])


class SendOnTests(unittest.TestCase):
    """Upcoming Jobs' "Send to <next stage>" (user, 2026-10-11): studio.send_on.plan."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def touch(self, *parts):
        p = self.tmp.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        return str(p)

    def test_depthcrafter_to_splatting(self):
        from studio import send_on
        src = self.touch("src", "finished", "clip1.mp4")              # moved on by the batch
        self.touch("depth", "clip10_depth.mp4")                        # not clip1's
        depth = self.touch("depth", "clip1_depth.mp4")
        p = send_on.plan("depthcrafter", str(self.tmp / "src" / "clip1.mp4"),
                         {"output_dir": str(self.tmp / "depth")}, {"output": "X:/ch/splats"})
        self.assertEqual(p["stage"], "splatting")
        self.assertEqual(p["fields"], {"input_source_clips": src, "input_depth_maps": depth,
                                       "output_splatted": "X:/ch/splats"})

    def test_splatting_to_inpainting(self):
        from studio import send_on
        low = self.touch("out", "lowres", "clip1_640_splatted2.mp4")
        hi = self.touch("out", "hires", "clip1_1920_splatted2.mp4")
        p = send_on.plan("splatting", "S:/src/clip1.mp4", {"output_splatted": str(self.tmp / "out")}, {})
        self.assertEqual(p["fields"], {"input_folder": low, "hires_blend_folder": os.path.dirname(hi)})
        self.assertNotIn("note", p)

    def test_an_m2s_splat_is_found_in_m2s(self):
        """An M2S warp's splats are in m2s/lowres and m2s/hires (2026-10-30)."""
        from studio import send_on
        low = self.touch("out", "m2s", "lowres", "clip1_640_splatted2.mp4")
        hi = self.touch("out", "m2s", "hires", "clip1_1920_splatted2.mp4")
        p = send_on.plan("splatting", "S:/src/clip1.mp4", {"output_splatted": str(self.tmp / "out")}, {})
        self.assertEqual(p["fields"], {"input_folder": low, "hires_blend_folder": os.path.dirname(hi)})

    def test_only_a_hires_splat_is_said(self):
        """bug sweep 2026-10-14c: the Hi-Res splat went in as the Lo-Res input without a word."""
        from studio import send_on
        hi = self.touch("out", "hires", "clip1_1920_splatted2.mp4")
        p = send_on.plan("splatting", "S:/src/clip1.mp4", {"output_splatted": str(self.tmp / "out")}, {})
        self.assertEqual(p["fields"]["input_folder"], hi)
        self.assertIn("Hi-Res splat", p.get("note", ""))

    def test_inpainting_to_merging_with_a_chapter(self):
        from studio import send_on
        self.touch("inp", "clip2_640_inpainted_right_eye.mp4")
        mine = self.touch("inp", "clip1_640_inpainted_right_eye.mp4")
        ch = {"inpainted": "I", "original": "O", "mask": "M", "output": "OUT"}
        p = send_on.plan("inpainting", str(self.tmp / "lowres" / "clip1_640_splatted2.mp4"),
                         {"output_folder": str(self.tmp / "inp")}, ch)
        self.assertEqual(p["fields"], {"inpainted_folder": mine, "original_folder": "O", "mask_folder": "M",
                                       "output_folder": "OUT"})

    def test_nothing_made_yet(self):
        from studio import send_on
        (self.tmp / "depth").mkdir()
        self.touch("src", "clip1.mp4")
        p = send_on.plan("depthcrafter", str(self.tmp / "src" / "clip1.mp4"), {"output_dir": str(self.tmp / "depth")})
        self.assertIn("error", p)
        self.assertIn("error", send_on.plan("merging", "x.mp4", {}))




class SplatShapeTests(unittest.TestCase):
    """user, 2026-10-14: Inpainting's list showed the splat's shape (its panels together), not
    the video's."""

    def test_a_splats_shape_is_one_panels(self):
        import cv2
        import numpy as np
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for name, (w, h) in (("shot_640_splatted2.mp4", (1280, 360)), ("shot_640_splatted4.mp4", (1280, 720)),
                             ("shot.mp4", (640, 360))):
            out = cv2.VideoWriter(os.path.join(d, name), cv2.VideoWriter_fourcc(*"mp4v"), 24, (w, h))
            for _ in range(2):
                out.write(np.zeros((h, w, 3), np.uint8))
            out.release()
        want = Q.clip_ratio(os.path.join(d, "shot.mp4"), {})
        self.assertEqual(want, "16:9")
        for name in ("shot_640_splatted2.mp4", "shot_640_splatted4.mp4"):
            self.assertEqual(Q.clip_ratio(os.path.join(d, name), {}), want, name)
        # ...and its size, one panel's, from the same cached read (V2's estimate per clip, 2026-12-11)
        cache = {}
        for name in ("shot.mp4", "shot_640_splatted2.mp4", "shot_640_splatted4.mp4"):
            self.assertEqual(Q.clip_size(os.path.join(d, name), cache), "640x360", name)
            Q.clip_ratio(os.path.join(d, name), cache)
        self.assertEqual(len(cache), 3)
        self.assertEqual(Q.clip_size("no_such_clip.mp4", {}), "")

class SweepCQueueTests(unittest.TestCase):
    """Bug sweep 2026-10-14c."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_play_offers_videos_and_folders_only(self):
        """A .npz depth map's Play went to whatever Windows opens that with."""
        clip = os.path.join(self.tmp, "shot.mp4")
        npz = os.path.join(self.tmp, "shot_depth.npz")
        for f in (clip, npz):
            open(f, "wb").close()
        q = Q.ClipQueue("splatting", lambda: {})
        q._paths, q._depths = [clip], [npz]
        self.assertEqual([i["text"] for i in q.playables(clip)], ["Play Source Clip"])

    def test_a_start_waits_for_a_move_still_running(self):
        """A Start while Move to Finished was still moving read the clips it was taking."""
        said = []

        class Toast:
            def emit(self, *a):
                said.append(a)
        q = Q.ClipQueue("merging", lambda: {})
        self.assertFalse(Q.move_pending(q, Toast()))
        q._moving = True
        self.assertTrue(Q.move_pending(q, Toast()))
        self.assertEqual(said[0][1], "Moving clips")


class OpenInExplorerTests(unittest.TestCase):
    """A row's "Open ... in Explorer" (user, 2026-10-18): one item per kind of file that goes with the
    clip at that stage -- any file, a .npz depth map too -- selected in Explorer; missing ones left out."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def touch(self, *parts):
        p = self.tmp.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"")
        return str(p)

    def items(self, q, path):
        return [(i["text"], i["path"]) for i in q.explorables(path)]

    def test_depthcrafter_the_source(self):
        clip = self.touch("src", "a.mp4")
        q = Q.ClipQueue("depthcrafter", lambda: {})
        self.assertEqual(self.items(q, clip), [("Open Source Clip in Explorer", clip)])

    def test_splatting_the_source_and_its_depth_map_even_a_npz(self):
        clip = self.touch("src", "shot.mp4")
        npz = self.touch("depth", "shot_depth.npz")
        q = Q.ClipQueue("splatting", lambda: {})
        q._paths, q._depths = [clip], [npz]
        self.assertEqual(self.items(q, clip), [("Open Source Clip in Explorer", clip), ("Open Depth Map in Explorer", npz)])
        self.assertEqual([i["text"] for i in q.playables(clip)], ["Play Source Clip"])     # Play stays videos only

    def test_inpainting_the_lo_res_and_hi_res_splats(self):
        lo = self.touch("lo", "shot-0006_640_splatted2.mp4")
        hi = self.touch("hi", "shot-0006_1920_splatted2.mp4")
        q = Q.ClipQueue("inpainting", lambda: {"hires_blend_folder": str(self.tmp / "hi")})
        self.assertEqual(self.items(q, lo), [("Open Lo-Res Splat in Explorer", lo), ("Open Hi-Res Splat in Explorer", hi)])

    def test_merging_the_inpainted_clip_its_original_and_its_splat(self):
        inp = self.touch("inp", "mA_320_inpainted_right_eye.mp4")
        orig = self.touch("orig", "mA.mp4")
        splat = self.touch("mask", "mA_1920_splatted2.mp4")
        q = Q.ClipQueue("merging", lambda: {"original_folder": str(self.tmp / "orig"), "mask_folder": str(self.tmp / "mask")})
        self.assertEqual(self.items(q, inp), [("Open Inpainted Clip in Explorer", inp), ("Open Original in Explorer", orig),
                                              ("Open Splat in Explorer", splat)])

    def test_a_file_not_there_is_left_out(self):
        clip = self.touch("src", "shot.mp4")
        q = Q.ClipQueue("splatting", lambda: {})
        q._paths, q._depths = [clip], [str(self.tmp / "depth" / "shot_depth.mp4")]
        self.assertEqual(self.items(q, clip), [("Open Source Clip in Explorer", clip)])

    def test_reveal_selects_the_file_in_explorer(self):
        from core.ui import folder_open as FO
        clip = self.touch("my clips", "a b.mp4")
        with mock.patch.object(FO.sys, "platform", "win32"), mock.patch.object(FO.subprocess, "Popen") as popen:
            ok, _ = FO.reveal_file(clip)
        self.assertTrue(ok)
        self.assertEqual(popen.call_args[0][0], f'explorer /select,"{os.path.normpath(clip)}"')

    def test_reveal_of_a_missing_file_or_a_folder_opens_the_folder(self):
        from core.ui import folder_open as FO
        with mock.patch.object(FO, "open_folder", return_value=(True, "x")) as of:
            FO.reveal_file(str(self.tmp / "gone.mp4"))
            FO.reveal_file(str(self.tmp))
        self.assertEqual([c[0][0] for c in of.call_args_list], [str(self.tmp / "gone.mp4"), str(self.tmp)])



class BringBackTests(unittest.TestCase):
    """Process Selected / Run Now on a Show Finished row (user, 2026-11-25: a clip just run, Resume moved it into
    finished/, ticked -- "Tick the clips to process in Upcoming Jobs first"): its files at that stage come back out
    of finished/ (clip_queue.bring_back_moves / bring_back), every stage that lists finished rows. Temp folders."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.tmp = Path(self._t.name)

    def tearDown(self):
        self._t.cleanup()

    def touch(self, *parts):
        f = self.tmp.joinpath(*parts)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
        return str(f)

    def moves(self, kind, values, rows):
        return sorted((os.path.relpath(s, self.tmp), os.path.relpath(h, self.tmp))
                      for s, h in Q.bring_back_moves(kind, values, rows))

    def test_inpainting_v1_splat_its_sidecar_and_hires_but_not_another_width(self):
        low = self.touch("low", "finished", "shot_1184_splatted2.mp4")
        self.touch("low", "finished", "shot_1184_splatted2.spsidecar")
        self.touch("low", "finished", "shot_960_splatted2.mp4")           # an old width: stays
        self.touch("hi", "finished", "shot_3840_splatted2.mp4")
        values = {"input_folder": str(self.tmp / "low"), "hires_blend_folder": str(self.tmp / "hi")}
        self.assertEqual(self.moves("inpainting", values, [(low, "")]), sorted([
            (os.path.join("low", "finished", "shot_1184_splatted2.mp4"), "low"),
            (os.path.join("low", "finished", "shot_1184_splatted2.spsidecar"), "low"),
            (os.path.join("hi", "finished", "shot_3840_splatted2.mp4"), "hi")]))

    def test_inpainting_v2_from_two_levels_down(self):
        low = self.touch("low", "finished", "finished", "a_1184_splatted2.mp4")
        self.assertEqual(self.moves("inpainting_v2", {"input_folder": str(self.tmp / "low")}, [(low, "")]),
                         [(os.path.join("low", "finished", "finished", "a_1184_splatted2.mp4"), "low")])

    def test_splatting_clip_mask_depth_and_sidecars(self):
        clip = self.touch("src", "finished", "shot.mp4")
        self.touch("src", "finished", "shot.fssidecar")
        self.touch("src", "finished", "shot_submask.mp4")
        depth = self.touch("dep", "finished", "shot_depth.mp4")
        self.touch("dep", "finished", "shot_depth.fssidecar")
        values = {"input_source_clips": str(self.tmp / "src"), "input_depth_maps": str(self.tmp / "dep")}
        got = self.moves("splatting", values, [(clip, depth)])
        self.assertEqual(got, sorted([
            (os.path.join("src", "finished", "shot.mp4"), "src"),
            (os.path.join("src", "finished", "shot.fssidecar"), "src"),
            (os.path.join("src", "finished", "shot_submask.mp4"), "src"),
            (os.path.join("dep", "finished", "shot_depth.mp4"), "dep"),
            (os.path.join("dep", "finished", "shot_depth.fssidecar"), "dep")]))

    def test_merging_inpaint_its_sidecar_mask_and_original(self):
        inp = self.touch("inp", "finished", "shot_1184_inpainted_right_eye.v2.mp4")
        self.touch("inp", "finished", "shot_1184_inpainted_right_eye.v2.json")
        self.touch("mask", "finished", "shot_3840_splatted2.mp4")
        self.touch("mask", "finished", "shot_02_3840_splatted2.mp4")       # a longer clip's: stays
        self.touch("orig", "finished", "shot.mp4")
        values = {"inpainted_folder": str(self.tmp / "inp"), "mask_folder": str(self.tmp / "mask"),
                  "original_folder": str(self.tmp / "orig")}
        got = self.moves("merging", values, [(inp, "")])
        self.assertIn((os.path.join("inp", "finished", "shot_1184_inpainted_right_eye.v2.mp4"), "inp"), got)
        self.assertIn((os.path.join("inp", "finished", "shot_1184_inpainted_right_eye.v2.json"), "inp"), got)
        self.assertIn((os.path.join("mask", "finished", "shot_3840_splatted2.mp4"), "mask"), got)
        self.assertIn((os.path.join("orig", "finished", "shot.mp4"), "orig"), got)
        self.assertNotIn((os.path.join("mask", "finished", "shot_02_3840_splatted2.mp4"), "mask"), got)

    def test_bring_back_moves_them_and_hands_the_new_paths_back(self):
        live = self.touch("low", "b_1184_splatted2.mp4")
        old = self.touch("low", "finished", "a_1184_splatted2.mp4")
        self.touch("low", "finished", "a_1184_splatted2.spsidecar")
        q = Q.ClipQueue("inpainting_v2", lambda: {"input_folder": str(self.tmp / "low")})
        q._paths, q._depths = [live, old], ["", ""]
        q._archived = {q._key(old)}
        with mock.patch.object(q, "rescan") as rescan:
            got = Q.bring_back(q, [live, old])
        self.assertEqual(got, [live, str(self.tmp / "low" / "a_1184_splatted2.mp4")])
        self.assertTrue((self.tmp / "low" / "a_1184_splatted2.spsidecar").is_file())
        self.assertFalse(os.path.exists(old))
        rescan.assert_called_once()

    def test_live_rows_only_nothing_moves(self):
        live = self.touch("low", "b_1184_splatted2.mp4")
        q = Q.ClipQueue("inpainting_v2", lambda: {"input_folder": str(self.tmp / "low")})
        q._paths, q._depths = [live], [""]
        with mock.patch.object(q, "rescan") as rescan:
            self.assertEqual(Q.bring_back(q, [live]), [live])
        rescan.assert_not_called()

    def test_every_stage_with_finished_rows_passes_its_picks_through_bring_back(self):
        for stage in ("splatting", "inpainting", "inpainting_v2", "merging"):
            src = (REPO / "studio" / "stages" / stage / "controller.py").read_text(encoding="utf-8")
            self.assertIn("checked_paths(finished_too=True)", src, stage)
            self.assertIn("bring_back", src, stage)


if __name__ == "__main__":
    unittest.main()
