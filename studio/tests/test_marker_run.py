"""marker_run (2026-12-05): a marker colour's Start runs one batch per chapter, in order, each with that chapter's
folders in the stage's fields; Stop ends the chain after the running batch; a batch that doesn't start ends it;
the fields are put back afterwards. A fake stage: no GPU, no files."""

import os
import sys
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from PySide6.QtCore import Property, QCoreApplication, QEventLoop, QObject, QTimer, Signal
from PySide6.QtQml import QQmlPropertyMap

import studio.tests  # noqa: E402,F401  -- the settings and the job record go to a temp folder, before the project loads
from studio import marker_run
from studio.marker_sets import MARK_BASE
from core.common.file_organizer import REPLACE_ENV

APP = QCoreApplication.instance() or QCoreApplication(sys.argv)


class FakeQueue:
    def __init__(self, groups):
        # groups: [(key, name, [paths], {field: folder})]
        self._groups = groups
        self._paths = [p for g in groups for p in g[2]]
        self._archived = set()
        self.rescans = 0

    def _key(self, p):
        return os.path.normcase(p)

    def by_chapter(self, paths):
        out = []
        for key, name, ps, _v in self._groups:
            mine = [p for p in paths if p in ps]
            if mine:
                out.append((key, name, mine))
        return out

    def chapter_values(self, key):
        return next((dict(v) for k, _n, _p, v in self._groups if k == key), None)

    def rescan(self):
        self.rescans += 1


class FakeStage(QObject):
    stateChanged = Signal()
    toast = Signal(str, str, str)
    _CHAPTER_FIELDS = (("source", "input"), ("output", "output"))

    def __init__(self, groups, refuse=()):
        super().__init__()
        self._map = QQmlPropertyMap(self)
        self._map.insert("input", "manual/in")
        self._map.insert("output", "manual/out")
        self._chapter_num = MARK_BASE - 3
        self._marker_queue = FakeQueue(groups)
        self._busy = False
        self.runs = []
        self.toasts = []
        self.refuse = set(refuse)
        self.toast.connect(lambda k, t, m: self.toasts.append((k, t, m)))

    busy = Property(bool, lambda self: self._busy, notify=stateChanged)

    def _set(self, k, v):
        self._map.insert(k, v)

    def run_one(self, paths):
        fields = (self._map.value("input"), self._map.value("output"))
        if fields[0] in self.refuse:
            return
        self.runs.append((list(paths), fields))
        self._busy = True
        QTimer.singleShot(60, self._finish)

    def _finish(self):
        self._busy = False


def pump(fn, sec=5.0):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10)
        if fn():
            return True
        time.sleep(0.005)
    return False


GROUPS = [(10, "Chapter 6 - Six", ["c6/a.mp4", "c6/b.mp4"], {"input": "c6/in", "output": "c6/out"}),
          (11, "Chapter 7 - Seven", ["c7/c.mp4"], {"input": "c7/in", "output": "c7/out"}),
          (12, "Chapter 9 - Nine", ["c9/d.mp4"], {"input": "c9/in", "output": "c9/out"})]


class ChainQueue(FakeQueue):
    """...with the chain counts Upcoming Jobs reads (ClipQueue.set_chain)."""
    def __init__(self, groups):
        super().__init__(groups)
        self._chain = (False, 0, 0)
        self.chains = []

    def set_chain(self, active, base, total):
        self._chain = (bool(active), int(base), int(total))
        self.chains.append(self._chain)


class ToastingStage(FakeStage):
    """A stage that says "finished" after every batch, as the real ones do (verdict's toast)."""
    def _finish(self):
        self._busy = False
        self.toast.emit("success", "Splatting finished", "done")


class MarkerRunTest(unittest.TestCase):
    def setUp(self):
        self._poll = marker_run.POLL_MS
        marker_run.POLL_MS = 20

    def tearDown(self):
        marker_run.POLL_MS = self._poll

    def test_one_batch_per_chapter_in_order_then_fields_back(self):
        st = FakeStage(GROUPS)
        self.assertTrue(marker_run.intercept(st, None, st.run_one))
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual(st.runs, [(["c6/a.mp4", "c6/b.mp4"], ("c6/in", "c6/out")),
                                   (["c7/c.mp4"], ("c7/in", "c7/out")),
                                   (["c9/d.mp4"], ("c9/in", "c9/out"))])
        self.assertEqual((st._map.value("input"), st._map.value("output")), ("manual/in", "manual/out"))
        self.assertEqual(st.toasts[-1][0], "success")
        self.assertIn("4 clips in 3 chapters", st.toasts[-1][2])
        self.assertGreaterEqual(st._marker_queue.rescans, 1)

    def test_chain_counts_and_one_finish(self):
        """user, 2026-12-05: "the batch progress only shows the clips in the single chapter ... i also get a toast
        notification saying job is completed after each chapter finishes": Upcoming Jobs is told the whole run's
        counts, and the chapters' "finished" toasts are held back for the run's one summary."""
        from studio import outcome
        st = ToastingStage(GROUPS)
        st._marker_queue = ChainQueue(GROUPS)
        self.assertTrue(marker_run.intercept(st, None, st.run_one))
        self.assertTrue(outcome.HUSH)                           # no desktop "finished" per chapter
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual(st._marker_queue.chains[:3], [(True, 0, 4), (True, 2, 4), (True, 3, 4)])
        self.assertEqual(st._marker_queue._chain, (False, 3, 4))   # the last count stays up
        self.assertEqual([t for t in st.toasts if t[1] == "Splatting finished"], [])
        self.assertEqual([t[1] for t in st.toasts if t[0] == "success"], ["Yellow markers: done"])
        self.assertFalse(outcome.HUSH)
        self.assertNotIsInstance(st.__dict__.get("toast"), marker_run._Hush)   # the stage's own signal back
        st.toast.emit("success", "after", "x")
        self.assertEqual(st.toasts[-1][1], "after")

    def test_selected_runs_only_the_picked_chapters(self):
        st = FakeStage(GROUPS)
        marker_run.intercept(st, ["c9/d.mp4", "c6/b.mp4"], st.run_one)
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual([r[0] for r in st.runs], [["c6/b.mp4"], ["c9/d.mp4"]])

    def test_stop_ends_after_the_running_batch(self):
        st = FakeStage(GROUPS)
        marker_run.intercept(st, None, st.run_one)
        marker_run.cancel(st)                    # Stop while chapter 6 runs
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual(len(st.runs), 1)
        self.assertEqual(st.toasts[-1][0], "info")
        self.assertIn("2 chapters after it not run", st.toasts[-1][2])
        self.assertEqual(st._map.value("input"), "manual/in")

    def test_a_batch_that_does_not_start_ends_the_chain(self):
        st = FakeStage(GROUPS, refuse={"c7/in"})
        marker_run.intercept(st, None, st.run_one)
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual(len(st.runs), 1)
        self.assertEqual(st.toasts[-1][0], "warning")
        self.assertIn("Chapter 7", st.toasts[-1][2])
        self.assertEqual(st._map.value("output"), "manual/out")

    def test_by_name_is_one_batch_in_the_stage_s_own_folders(self):
        st = FakeStage([(-1, "", ["mine/a.mp4", "mine/b.mp4"], {})])
        marker_run.intercept(st, None, st.run_one)
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual(st.runs, [(["mine/a.mp4", "mine/b.mp4"], ("manual/in", "manual/out"))])
        self.assertEqual(st.toasts[-1][2], "2 clips.")

    def test_not_on_a_colour_starts_as_before(self):
        st = FakeStage(GROUPS)
        st._chapter_num = 4
        self.assertFalse(marker_run.intercept(st, None, st.run_one))
        self.assertEqual(st.runs, [])

    # ---- Upcoming Jobs' Process This Clip Now / Test Render on a colour (user, 2026-12-07: "it cant find my blue
    # markers clips even though theyre listed" -- they ran in the stage's own folders, a stale work folder)
    def _clip_stage(self):
        st = FakeStage(GROUPS)
        st.tests = []

        def startClip(path):                     # as each stage's: routed on a colour, else run as before
            if marker_run.route_clip(st, path, lambda p: startClip(p[0])):
                return
            st.run_one([path])

        def testClip(path):
            if marker_run.route_clip(st, path, lambda p: testClip(p[0]), test=True):
                return
            st.tests.append(os.environ.get(REPLACE_ENV))
            st.run_one([path])
        st.startClip, st.testClip = startClip, testClip
        return st

    def test_this_clip_now_runs_in_its_chapter_s_folders(self):
        st = self._clip_stage()
        st.startClip("c7/c.mp4")
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual(st.runs, [(["c7/c.mp4"], ("c7/in", "c7/out"))])
        self.assertEqual((st._map.value("input"), st._map.value("output")), ("manual/in", "manual/out"))

    def test_test_render_on_a_colour_asks_nothing_and_replaces_nothing(self):
        st = self._clip_stage()
        asked = []
        st._shell = type("S", (), {"markers": type("M", (), {"ask_redo": lambda self, *a: asked.append(a)})()})()
        os.environ.pop(REPLACE_ENV, None)
        st.testClip("c9/d.mp4")
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual(st.runs, [(["c9/d.mp4"], ("c9/in", "c9/out"))])
        self.assertEqual(asked, [])                         # no "Redo ...? old files to the Recycle Bin"
        self.assertEqual(st.tests, [None])                  # file_organizer's replace never on for a test

    def test_this_clip_now_off_a_colour_is_as_before(self):
        st = self._clip_stage()
        st._chapter_num = 4
        st.startClip("c7/c.mp4")
        self.assertEqual(st.runs, [(["c7/c.mp4"], ("manual/in", "manual/out"))])

    def _redo(self, stop=False):
        """A chapter whose output folder holds October's .mp4 of a clip; the batch writes the clip's .mov."""
        import shutil
        import tempfile
        from core.common import recycle_bin
        tmp = tempfile.mkdtemp(prefix="marker_redo_")
        self.addCleanup(shutil.rmtree, tmp, True)
        out = os.path.join(tmp, "out")
        os.makedirs(os.path.join(out, "finished"))
        old = os.path.join(out, "finished", "a_1920_splatted2.mp4")
        with open(old, "wb") as f:
            f.write(b"old" * 10)
        os.utime(old, (time.time() - 86400, time.time() - 86400))
        binned = []
        real = recycle_bin.send_to_recycle_bin

        def fake_bin(path, may_delete_for_good=True):
            binned.append(path)
            os.remove(path)
            return True
        recycle_bin.send_to_recycle_bin = fake_bin
        self.addCleanup(setattr, recycle_bin, "send_to_recycle_bin", real)

        st = FakeStage([(10, "Chapter 6 - Six", [os.path.join(tmp, "in", "a.mp4")],
                         {"input": os.path.join(tmp, "in"), "output": os.path.join(out, "finished")})])
        plain = st.run_one

        def run_one(paths):
            plain(paths)
            with open(os.path.join(out, "finished", "a_1920_splatted2.mov"), "wb") as f:
                f.write(b"new" * 10)
            if stop:
                marker_run.cancel(st)
        marker_run.intercept(st, None, run_one)
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        return st, old, binned

    def test_a_redo_overtakes_the_clip_s_older_output(self):
        """user, 2026-12-05: "all marker clip redos should overtake the old clip for all stages that are redone"."""
        st, old, binned = self._redo()
        self.assertEqual(binned, [old])
        self.assertIn("1 older file of them went to the Recycle Bin", st.toasts[-1][2])

    def test_a_stopped_batch_overtakes_nothing(self):
        st, old, binned = self._redo(stop=True)
        self.assertEqual(binned, [])
        self.assertTrue(os.path.exists(old))

    def test_a_second_start_while_chaining_does_nothing(self):
        st = FakeStage(GROUPS)
        marker_run.intercept(st, None, st.run_one)
        self.assertTrue(marker_run.intercept(st, None, st.run_one))
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual(len(st.runs), 3)


class _FakeV2Runner:
    def __init__(self):
        self.loaded = False
        self.loads = 0
        self.releases = 0

    def is_busy(self):
        return False

    def holds_gpu(self):
        return self.loaded


class V2LikeStage(FakeStage):
    """V2's own release after a batch (the real InpaintingV2Controller._release_after_batch) on a fake runner that
    counts its model loads: a chapter's batch loads only when the models aren't held."""
    def __init__(self, groups):
        super().__init__(groups)
        from studio.stages.inpainting_v2.controller import Phase
        self._phase = Phase.IDLE
        self._runner = _FakeV2Runner()

    def run_one(self, paths):
        r = self._runner
        if not r.loaded:
            r.loaded = True
            r.loads += 1
        super().run_one(paths)

    def _finish(self):
        super()._finish()
        self._release_after_batch()

    def _release_after_batch(self, tries=0):
        from studio.stages.inpainting_v2.controller import InpaintingV2Controller
        InpaintingV2Controller._release_after_batch(self, tries)

    def releaseGpu(self):
        self._runner.loaded = False
        self._runner.releases += 1


class V2ChainKeepsModelsTest(unittest.TestCase):
    """user, 2026-12-10: "when it jumps to the next chapter it restarts v2 and has to load in the models all over
    again instead of just continuing": V2 keeps its engine between a colour's chapters, released once at the end."""
    def setUp(self):
        self._poll = marker_run.POLL_MS
        marker_run.POLL_MS = 20

    def tearDown(self):
        marker_run.POLL_MS = self._poll

    def test_models_load_once_for_all_chapters_then_go(self):
        st = V2LikeStage(GROUPS)
        self.assertTrue(marker_run.intercept(st, None, st.run_one))
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual(len(st.runs), 3)
        self.assertEqual(st._runner.loads, 1)
        self.assertEqual(st._runner.releases, 1)
        self.assertFalse(st._runner.loaded)

    def test_a_stopped_chain_still_releases(self):
        st = V2LikeStage(GROUPS)
        marker_run.intercept(st, None, st.run_one)
        marker_run.cancel(st)
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual(st._runner.releases, 1)
        self.assertFalse(st._runner.loaded)

    def test_a_plain_batch_still_releases(self):
        st = V2LikeStage(GROUPS)
        st.run_one(["c6/a.mp4"])
        self.assertTrue(pump(lambda: not st._busy))
        self.assertEqual(st._runner.releases, 1)

class CountingStage(FakeStage):
    """Notes, at each chapter's start, the Batch Progress its first clip shows and the clips its ETA gets after it."""
    def __init__(self, groups):
        super().__init__(groups)
        self._marker_queue = ChainQueue(groups)
        self.seen = []

    def run_one(self, paths):
        self.seen.append((marker_run.count_text(self, 1, len(paths)), marker_run.later_paths(self)))
        super().run_one(paths)


class WholeRunCountTest(unittest.TestCase):
    """user, 2026-12-10: "if a clip list of 10 clips has 3 clips in 1 chapter, it will only say batch 1/3, and give
    an overall eta estimate for those 3 clips": a colour's run counts and times all its chapters' clips."""
    def setUp(self):
        self._poll = marker_run.POLL_MS
        marker_run.POLL_MS = 20

    def tearDown(self):
        marker_run.POLL_MS = self._poll

    def test_count_and_eta_clips_are_the_whole_run_s(self):
        st = CountingStage(GROUPS)
        marker_run.intercept(st, None, st.run_one)
        self.assertTrue(pump(lambda: not marker_run.running(st)))
        self.assertEqual(st.seen, [("1 / 4", ["c7/c.mp4", "c9/d.mp4"]),
                                   ("3 / 4", ["c9/d.mp4"]),
                                   ("4 / 4", [])])

    def test_off_a_colour_the_count_is_the_batch_s(self):
        st = CountingStage(GROUPS)
        self.assertEqual(marker_run.count_text(st, 2, 3), "2 / 3")
        self.assertEqual(marker_run.count_text(st, 1, 1), "")
        self.assertEqual(marker_run.later_paths(st), [])

if __name__ == "__main__":
    unittest.main()
