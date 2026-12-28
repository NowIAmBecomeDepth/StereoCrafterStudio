"""Auto Convert's aspect-ratio detection (studio/autoconvert/shapes.py, user 2026-11-16): bar sizes counted,
each classed as the stages class a clip, the main one (most keyframes) first, a near-whole box counted as
the frame, anamorphic pixels taken into account, Auto Crop off = the frame alone with no pass; and the
Options fields the sizes per shape live in (plan.Options.shape_sizes, junk repaired). ffmpeg never runs:
autocrop's readers are stood in for.

    python -m unittest studio.tests.test_autoconvert_shapes
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from core.scenecut import autocrop  # noqa: E402
from studio.autoconvert import shapes  # noqa: E402
from studio.autoconvert.plan import Options  # noqa: E402

# a 1920x1080 frame: a 2.39:1 picture (1920x804) and an IMAX-style 1.90:1 one (1920x1012 -> class 1.85:1)
SCOPE = (0, 138, 1920, 942)
IMAX = (0, 34, 1920, 1046)
WHOLE = (0, 2, 1920, 1078)


class ClassifyTest(unittest.TestCase):
    def test_main_first_by_keyframes(self):
        got = shapes.classify([(IMAX, 40), (SCOPE, 300)], 1920, 1080)
        self.assertEqual(got, [("2.39:1", 300), ("1.85:1", 40)])

    def test_near_whole_box_is_the_frame(self):
        self.assertEqual(shapes.classify([(WHOLE, 9)], 1920, 1080), [("16:9", 9)])

    def test_same_class_added_up(self):
        nearly = (0, 140, 1920, 940)
        self.assertEqual(shapes.classify([(SCOPE, 5), (nearly, 7)], 1920, 1080), [("2.39:1", 12)])

    def test_anamorphic_pixels(self):
        # a 720x480 DVD frame shown 16:9 (sample aspect 32:27): the full frame is 16:9, not 3:2
        self.assertEqual(shapes.classify([((0, 0, 720, 480), 4)], 720, 480, sar=32 / 27), [("16:9", 4)])


class DetectTest(unittest.TestCase):
    def test_from_the_keyframes(self):
        samples = [(t, SCOPE) for t in range(300)] + [(t, IMAX) for t in range(40)] + [(1.0, (0, 0, 900, 700))]
        with mock.patch.object(autocrop, "frame_size", return_value=(1920, 1080)), \
                mock.patch.object(shapes.RP, "video_ratio", return_value=1920 / 1080), \
                mock.patch.object(autocrop, "keyframe_boxes", return_value=samples) as kb:
            got = shapes.detect("movie.mkv")
        kb.assert_called_once()
        self.assertEqual(got["shapes"], ["2.39:1", "1.85:1"])          # the lopsided one-off isn't a shape
        self.assertEqual(got["frame"], "16:9")

    def test_auto_crop_off_reads_no_keyframes(self):
        with mock.patch.object(autocrop, "frame_size", return_value=(1920, 1080)), \
                mock.patch.object(shapes.RP, "video_ratio", return_value=1920 / 1080), \
                mock.patch.object(autocrop, "keyframe_boxes") as kb:
            got = shapes.detect("movie.mkv", auto_crop=False)
        kb.assert_not_called()
        self.assertEqual(got["shapes"], ["16:9"])

    def test_no_bars_found_is_the_frame(self):
        with mock.patch.object(autocrop, "frame_size", return_value=(1920, 1080)), \
                mock.patch.object(shapes.RP, "video_ratio", return_value=1920 / 1080), \
                mock.patch.object(autocrop, "keyframe_boxes", return_value=[]):
            self.assertEqual(shapes.detect("movie.mkv")["shapes"], ["16:9"])

    def test_unreadable_movie(self):
        with mock.patch.object(autocrop, "frame_size", return_value=(0, 0)):
            with self.assertRaises(ValueError):
                shapes.detect("movie.mkv")

    def test_stopped(self):
        import threading
        stop = threading.Event()
        stop.set()
        with mock.patch.object(autocrop, "frame_size", return_value=(1920, 1080)), \
                mock.patch.object(shapes.RP, "video_ratio", return_value=None), \
                mock.patch.object(autocrop, "keyframe_boxes", return_value=[]):
            self.assertIsNone(shapes.detect("movie.mkv", abort=stop))


class SampledTest(unittest.TestCase):
    """The fast scan (user, 2026-11-16: "make that scan as fast as possible"): one frame at each of SAMPLES
    points, in batches side by side, NVDEC when free and the CPU for any batch it can't read; the same
    cropdetect and bar-size count as the full pass. FFmpeg is a stand-in: its stderr is made here."""

    def fake_run(self, box_at, fail_gpu=False):
        """FFmpeg's stand-in: each input's frame gets the box box_at(time) as cropdetect would log it."""
        import subprocess
        import threading
        calls, lock = [], threading.Lock()

        def run(cmd, **kw):
            gpu = "cuda" in cmd
            with lock:
                calls.append((gpu, cmd.count("-i")))
            if gpu and fail_gpu:
                return subprocess.CompletedProcess(cmd, 1, "", "No NVDEC device")
            times = [float(cmd[i + 1]) for i, a in enumerate(cmd) if a == "-ss"]
            lines = []
            for t in times:
                x1, y1, x2, y2 = box_at(t)
                lines.append(f"[Parsed_cropdetect_0 @ 0] x1:{x1} x2:{x2 - 1} y1:{y1} y2:{y2 - 1} w:{x2 - x1} "
                             f"h:{y2 - y1} x:{x1} y:{y1} pts:0 t:0.000000 limit:0.0941 crop={x2 - x1}:{y2 - y1}:{x1}:{y1}")
            return subprocess.CompletedProcess(cmd, 0, "", "\n".join(lines))
        return run, calls

    def test_points_spread_over_the_film_and_batched(self):
        times = shapes.sample_times(7200.0)
        self.assertEqual(len(times), shapes.SAMPLES)
        self.assertAlmostEqual(times[0], 144.0)
        self.assertAlmostEqual(times[-1], 7056.0)
        run, calls = self.fake_run(lambda t: SCOPE)
        boxes = shapes.sampled_boxes("m.mkv", 1920, 1080, 7200.0, gpu=True, run=run)
        self.assertEqual(len(boxes), shapes.SAMPLES)
        self.assertTrue(all(g for g, _n in calls))                      # all on the GPU
        self.assertEqual(sum(n for _g, n in calls), shapes.SAMPLES)
        self.assertLessEqual(max(n for _g, n in calls), shapes.BATCH)

    def test_the_cpu_reads_what_the_gpu_cant(self):
        run, calls = self.fake_run(lambda t: SCOPE, fail_gpu=True)
        boxes = shapes.sampled_boxes("m.mkv", 1920, 1080, 600.0, gpu=True, run=run, n=16)
        self.assertEqual(len(boxes), 16)
        self.assertEqual(sorted(set(g for g, _n in calls)), [False, True])   # each batch: GPU, then the CPU

    def test_two_shapes_found_black_frames_left_out(self):
        # an IMAX stretch from 40 % to 60 % of a 2.39:1 film, black frames here and there
        def box(t):
            if int(t) % 7 == 0:
                return (0, 500, 1920, 520)                               # (nearly) black: no picture
            return IMAX if 2880 <= t <= 4320 else SCOPE
        run, _calls = self.fake_run(box)
        with mock.patch.object(autocrop, "frame_size", return_value=(1920, 1080)), \
                mock.patch.object(shapes.RP, "video_ratio", return_value=None), \
                mock.patch.object(shapes, "_duration", return_value=7200.0), \
                mock.patch.object(shapes, "sampled_boxes", wraps=lambda *a, **k: shapes_sampled(*a, run=run, **k)), \
                mock.patch.object(autocrop, "keyframe_boxes") as full:
            got = shapes.detect("movie.mkv", gpu=True)
        full.assert_not_called()                                         # the whole file is never read
        self.assertEqual(got["shapes"], ["2.39:1", "1.85:1"])

    def test_constant_switching_like_interstellar(self):
        """A 2 h 49 film switching between 2.39:1 and IMAX (1.78:1 at home) every few minutes, IMAX about a
        third of the time: both found, the main one first, however often it switches."""
        imax_full = (0, 0, 1920, 1080)
        def box(t):
            minute = int(t // 60)
            return imax_full if minute % 9 in (3, 4, 5) else SCOPE      # 3 of every 9 minutes in IMAX
        run, _calls = self.fake_run(box)
        with mock.patch.object(autocrop, "frame_size", return_value=(1920, 1080)), \
                mock.patch.object(shapes.RP, "video_ratio", return_value=None), \
                mock.patch.object(shapes, "_duration", return_value=169 * 60.0), \
                mock.patch.object(shapes, "sampled_boxes", wraps=lambda *a, **k: shapes_sampled(*a, run=run, **k)):
            got = shapes.detect("interstellar.mkv", gpu=True)
        self.assertEqual(got["shapes"], ["2.39:1", "16:9"])
        self.assertGreaterEqual(got["counts"]["16:9"], 30)              # about a third of the 120 points

    def test_a_shape_on_one_or_two_points_isnt_counted(self):
        run, _calls = self.fake_run(lambda t: IMAX if t < 200 else SCOPE)   # one point in IMAX
        boxes = shapes.sampled_boxes("m.mkv", 1920, 1080, 7200.0, run=run)
        counted = autocrop.bar_size_counts(boxes, shapes.MIN_SHOWN, 1920, 1080)
        self.assertEqual([c for _b, c in counted], [shapes.SAMPLES - 1])

    def test_the_gpu_only_past_1080p(self):
        """Measured: a 1080p movie is quicker on the CPU (6.2 s vs 10.1 s), a 4K one on the GPU (9.2 vs 30.9)."""
        used = []
        for size, asked in (((3840, 2160), True), ((1920, 1080), True), ((3840, 2160), False)):
            with mock.patch.object(autocrop, "frame_size", return_value=size), \
                    mock.patch.object(shapes.RP, "video_ratio", return_value=None), \
                    mock.patch.object(shapes, "_duration", return_value=600.0), \
                    mock.patch.object(shapes, "sampled_boxes", return_value=[]) as sb:
                shapes.detect("m.mkv", gpu=asked)
            used.append(sb.call_args.kwargs["gpu"])
        self.assertEqual(used, [True, False, False])            # 4K + free: GPU; 1080p: CPU; busy: CPU

    def test_stopped_asks_nothing_more(self):
        import threading
        stop = threading.Event(); stop.set()
        run, calls = self.fake_run(lambda t: SCOPE)
        self.assertEqual(shapes.sampled_boxes("m.mkv", 1920, 1080, 7200.0, run=run, abort=stop), [])
        self.assertEqual(calls, [])

    def test_the_command(self):
        cmd = shapes.batch_command("m.mkv", [10.0, 20.0], gpu=True)
        self.assertEqual(cmd.count("-noaccurate_seek"), 2)               # the keyframe at each point, no decode on
        self.assertEqual(cmd.count("cuda"), 4)
        self.assertIn("cropdetect=limit=0.0941:round=2:reset=1:skip=0", " ".join(cmd))
        self.assertNotIn("cuda", shapes.batch_command("m.mkv", [10.0], gpu=False))


shapes_sampled = shapes.sampled_boxes


class OptionsTest(unittest.TestCase):
    def test_round_trip_and_junk(self):
        o = Options(movie_shapes=["2.39:1", "1.85:1"], dc_shape_sizes={"1.85:1": "1024x576"})
        self.assertEqual(Options.from_dict(o.to_dict()), o)
        bad = Options.from_dict({"movie_shapes": "2.39:1", "dc_shape_sizes": {"1.85:1": 1024},
                                 "inpaint_shape_sizes": ["x"], "dc_resolution": 5})
        self.assertEqual((bad.movie_shapes, bad.dc_shape_sizes, bad.inpaint_shape_sizes, bad.dc_resolution),
                         ([], {}, {}, ""))

    def test_shape_sizes(self):
        self.assertIsNone(Options().shape_sizes("dc", 64))
        self.assertIsNone(Options(movie_shapes=["16:9"], dc_shape_sizes={"16:9": "640x384"}).shape_sizes("dc", 64))
        o = Options(movie_shapes=["2.39:1", "1.85:1", "4:3"],
                    dc_shape_sizes={"1.85:1": "1024x576", "4:3": "nope"}, inpaint_shape_sizes={"4:3": "720"})
        self.assertEqual(o.shape_sizes("dc", 64), ("2.39:1", {"1.85:1": (1024, 576)}))
        self.assertEqual(o.shape_sizes("inpaint", 16), ("2.39:1", {"4:3": (1280, 720)}))


if __name__ == "__main__":
    unittest.main()
