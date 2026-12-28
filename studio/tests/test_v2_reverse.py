"""Inpainting V2's Inpaint Direction: Reverse (user, 2026-11-28; stages/inpainting_v2/reverse.py).

Reverse runs the chunks from a clip's last frame to its first, so a fill starts where the most is visible
(peterdonttellharry00162197: the monument behind Toby, seen only late), and the output still plays forward.
Through the real run_inpaint loop over the resume test's fakes, plus the reader, the spool, the setting and
the runner's hand-off. Tiny lossless clips in a temp folder.

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_v2_reverse -v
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
from studio.tests.test_inpainting_v2_layout import E, _MemoryWriter, _FakeEngine, _eye, _fake_denoise, _write  # noqa: E402
from studio.tests import test_inpainting_v2 as _V2T  # noqa: E402  -- a module: its TestCases aren't run twice
from studio.stages.inpainting_v2 import reverse as RV  # noqa: E402
from studio.stages.inpainting_v2 import settings as S  # noqa: E402

import numpy as np  # noqa: E402

SETTINGS = dict(frames_chunk=17, frames_overlap=4, tile_overlap=0, tile_num=1, inference_steps=3, seed=7)


class _Batch:
    def __init__(self, a):
        self.a = a

    def asnumpy(self):
        return self.a


class _Reader:
    """get_batch(indices): frame i is a 1x1 picture of value i; every call's indices kept."""

    def __init__(self, n):
        self.n, self.calls = n, []

    def get_batch(self, idx):
        self.calls.append(list(idx))
        return _Batch(np.array(idx, np.uint8).reshape(-1, 1, 1, 1).repeat(3, axis=3))


class ReadFramesTest(unittest.TestCase):
    def test_forward_is_the_files_order(self):
        r = _Reader(30)
        out = RV.read_frames(r, [4, 5, 6], 30, False)
        self.assertEqual(out[:, 0, 0, 0].tolist(), [4, 5, 6])

    def test_reverse_counts_from_the_end_and_reads_forward(self):
        r = _Reader(30)
        out = RV.read_frames(r, [0, 1, 2, 3], 30, True)
        self.assertEqual(out[:, 0, 0, 0].tolist(), [29, 28, 27, 26])
        self.assertEqual(r.calls, [[26, 27, 28, 29]], "one read, in the file's order")

    def test_a_padded_last_chunk_repeats_the_files_first_frame(self):
        r = _Reader(30)
        out = RV.read_frames(r, [28, 29, 29, 29], 30, True)   # run_inpaint clamps past-the-end to 29
        self.assertEqual(out[:, 0, 0, 0].tolist(), [1, 0, 0, 0])
        self.assertEqual(r.calls, [[0, 1]], "each file frame read once")


class _ListWriter:
    made: list = []

    def __init__(self, path, fps, w, h):
        self.path, self.frames, self.closed, self.aborted = path, [], False, False
        _ListWriter.made.append(self)

    def append(self, a):
        self.frames.extend(int(f[0, 0, 0]) for f in a)

    def close(self):
        self.closed = True
        return self.path

    def abort(self):
        self.aborted = True


class SpoolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v2spool_")
        self.path = os.path.join(self.tmp, "clip_right_eye.v2.mp4")
        _ListWriter.made = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def frames(self, a, b):
        return np.arange(a, b, dtype=np.uint8).reshape(-1, 1, 1, 1).repeat(4, 1).repeat(4, 2).repeat(3, 3)

    def test_close_writes_them_back_the_right_way_round(self):
        s = RV.ReverseSpool(_ListWriter, self.path, 24, 4, 4)
        for a in range(0, 70, 9):                       # more than one BLOCK, odd block sizes
            s.append(self.frames(a, min(a + 9, 70)))
        self.assertEqual(s.close(), self.path)
        w = _ListWriter.made[0]
        self.assertEqual(w.frames, list(range(69, -1, -1)))
        self.assertTrue(w.closed)
        self.assertEqual(os.listdir(self.tmp), [], "the spool is gone")

    def test_abort_leaves_nothing_and_never_opens_the_output(self):
        s = RV.ReverseSpool(_ListWriter, self.path, 24, 4, 4)
        s.append(self.frames(0, 5))
        s.abort()
        self.assertEqual(_ListWriter.made, [])
        self.assertEqual(os.listdir(self.tmp), [])


class DirectionSettingTest(unittest.TestCase):
    def test_default_forward_and_only_the_two_values(self):
        self.assertEqual(S.DEFAULTS["inpaint_direction"], "Forward")
        self.assertEqual(S.coerce("inpaint_direction", "reverse"), "Reverse")
        self.assertEqual(S.coerce("inpaint_direction", "sideways"), "Forward")
        self.assertEqual(S.normalise({})["inpaint_direction"], "Forward")
        self.assertEqual(tuple(S.CHOICES["inpaint_direction"]), RV.DIRECTIONS)


class PerClipTest(unittest.TestCase):
    """user, 2026-11-28: "so i could have 2 reversed and the rest normal"."""

    def test_the_clip_name_any_size_or_splat_kind(self):
        self.assertEqual(RV.clip_key("A:/x/PeterDontTellHarry00162197_1184_splatted2.mp4"), "peterdonttellharry00162197")
        self.assertEqual(RV.clip_key("first side effects00029902_1920_splatted2D.mkv"), "first side effects00029902")
        self.assertEqual(RV.clip_key("shot_splatting_results.mp4"), "shot")

    def test_marked_clips_only_unless_direction_is_reverse(self):
        v = {"inpaint_direction": "Forward", "reverse_clips": ["alpha00001"]}
        self.assertTrue(RV.clip_reversed("alpha00001_1184_splatted2.mp4", v))
        self.assertTrue(RV.clip_reversed("finished/alpha00001_960_splatted2.mp4", v), "re-splatted, moved: still marked")
        self.assertFalse(RV.clip_reversed("bravo00002_1184_splatted2.mp4", v))
        self.assertTrue(RV.clip_reversed("bravo00002_1184_splatted2.mp4", dict(v, inpaint_direction="Reverse")))

    def test_marks_on_and_off(self):
        v = {"reverse_clips": ["alpha00001"]}
        self.assertEqual(RV.with_marks(v, ["b/bravo00002_1184_splatted2.mp4"], True), ["alpha00001", "bravo00002"])
        self.assertEqual(RV.with_marks(v, ["alpha00001_1184_splatted2.mp4"], False), [])

    def test_the_setting_keeps_names_once_lower_case(self):
        self.assertEqual(S.DEFAULTS["reverse_clips"], [])
        self.assertEqual(S.coerce("reverse_clips", ["B", "a", "b", " "]), ["a", "b"])
        self.assertEqual(S.normalise({})["reverse_clips"], [])

    def test_the_rows_rev_badge(self):
        from studio.clip_queue import inpaint_v2_fx
        fx = inpaint_v2_fx({"reverse_clips": ["bravo00002"]}, ["alpha00001_1184_splatted2.mp4", "bravo00002_1184_splatted2.mp4"])
        self.assertEqual([len(r) for r in fx], [12, 12])
        self.assertEqual([r[11] for r in fx], [False, True])
        self.assertFalse(any(any(r[:11]) for r in fx), "no other badge")


class ReverseRunTest(unittest.TestCase):
    """The real run_inpaint loop: a clip that brightens 3 levels a frame."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v2reverse_")
        self.firsts = []

        def recording(cond, mask, *a, **k):
            self.firsts.append(float(cond[0, :, 0].mean()))   # each chunk's first frame
            return _fake_denoise(cond, mask, *a, **k)

        self._saved = (E.spatial_tiled_process, E.StreamingVideoWriter)
        E.spatial_tiled_process = recording
        E.StreamingVideoWriter = _MemoryWriter

    def tearDown(self):
        E.spatial_tiled_process, E.StreamingVideoWriter = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_clip(self, frames=30, **kw):
        mask, warp = _eye(frames, 40, 20)
        path = os.path.join(self.tmp, f"r{frames}_64_splatted2.mp4")
        if not os.path.exists(path):
            _write(path, np.concatenate([mask, warp], 2))
        _MemoryWriter.written = {}
        self.firsts = []
        out_dir = os.path.join(self.tmp, "out")
        E.run_inpaint(_FakeEngine(), path, out_dir, prompt="", free_text_encoder=False, **SETTINGS, **kw)
        out = np.stack(next(iter(_MemoryWriter.written.values()))).astype(float)
        return out, out_dir

    def test_reverse_starts_at_the_end_and_still_plays_forward(self):
        """Fails without the patch (run_inpaint has no reverse)."""
        fwd, _ = self.run_clip()
        rev, out_dir = self.run_clip(reverse=True)
        self.assertEqual(len(rev), 30)
        self.assertGreater(self.firsts[0], 0.4, "the first chunk began at the clip's bright last frame")
        levels = rev[:, :, 40:].mean(axis=(1, 2, 3))           # right of the hole strip: the splat's own picture
        self.assertGreater(levels[-1] - levels[0], 60, "brightening, so frame 0 first")
        self.assertLess(np.abs(levels - fwd[:, :, 40:].mean(axis=(1, 2, 3))).max(), 6, "the same frames as forward")
        self.assertFalse([f for f in os.listdir(out_dir) if f.endswith(".reverse.raw")], "spool left behind")

    def test_a_padded_clip_keeps_every_frame(self):
        rev, _ = self.run_clip(frames=31, reverse=True)
        self.assertEqual(len(rev), 31)

    def test_reverse_chunks_never_resume_forward_ones(self):
        from studio.stages.inpainting_v2.resume import ChunkCheckpoints
        seen = []
        orig = ChunkCheckpoints.__init__

        def spy(self, save_dir, name, sig):
            seen.append(dict(sig))
            orig(self, save_dir, name, sig)
        ChunkCheckpoints.__init__ = spy
        try:
            self.run_clip()
            self.run_clip(reverse=True)
        finally:
            ChunkCheckpoints.__init__ = orig
        self.assertNotIn("reverse", seen[0]["model"], "forward checkpoints keep matching as before")
        self.assertEqual(seen[-1]["model"].get("reverse"), "True")


class RunnerDirectionTest(unittest.TestCase):
    """The page's Direction reaches run_inpaint (v1's validation, generated)."""
    setUpClass = _V2T.RunnerTest.__dict__["setUpClass"]
    setUp, tearDown, _finish = _V2T.RunnerTest.setUp, _V2T.RunnerTest.tearDown, _V2T.RunnerTest._finish

    def test_reverse_reaches_the_run(self):
        self.values["inpaint_direction"] = "Reverse"
        self.runner.start_processing()
        self._finish()
        self.assertTrue(self.calls)
        self.assertTrue(all(kw.get("reverse") is True for _, kw in self.calls), [kw.get("reverse") for _, kw in self.calls])

    def test_only_the_marked_clip_goes_in_reverse(self):
        """Fails without the per-clip patch: every clip went Forward."""
        self.values["reverse_clips"] = ["b"]
        self.runner.start_processing()
        self._finish()
        self.assertEqual([(name, kw.get("reverse")) for name, kw in self.calls],
                         [("a_splatted2.mp4", False), ("b_splatted2.mp4", True)])

    def test_forward_by_default(self):
        self.runner.start_processing()
        self._finish()
        self.assertTrue(self.calls)
        self.assertTrue(all(kw.get("reverse") is False for _, kw in self.calls))


if __name__ == "__main__":
    unittest.main()
