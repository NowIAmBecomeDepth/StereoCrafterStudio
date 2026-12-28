"""Auto Convert's time estimate before a run (studio/autoconvert/timing.py; user, 2026-12-14: "a time estimate ...
that adjusts depending on the settings"): the inpaint models ported from V1Estimate / V2Estimate.qml give their numbers
(V2: the user's 31-min batch; V1: ~3.8 s a frame at 1408x768 with TensorRT against the 3.96 logged), and the whole
run's estimate moves with the settings. No Qt, no GPU, no files.

    python -m unittest studio.tests.test_autoconvert_timing
"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
# no engines: what this PC has built never moves a test (timing.engine_dir)
import tempfile  # noqa: E402
os.environ["STEREOCRAFTER_TRT_ENGINES"] = tempfile.mkdtemp(prefix="ac-no-engines-")

import studio.tests  # noqa: E402,F401  -- the settings and the job record go to a temp folder, before the project loads
from studio.autoconvert import timing as T  # noqa: E402
from studio.autoconvert.plan import Options  # noqa: E402

#: a 2-hour 1080p film at 24 fps
FILM = {"frames": 172800, "duration": 7200.0, "width": 1920, "height": 1080}
V1 = {"num_inference_steps": "15", "tile_num": "2", "frames_chunk": "25", "frame_overlap": "10",
      "offload_type": "model", "use_tensorrt": True, "use_sageattention": True}
V2 = {"frames_chunk": "93", "frames_overlap": "10", "tile_overlap": "96"}
VALUES = {"depthcrafter": {"window_size": 120, "overlap": 100, "inference_steps": 5}, "inpainting": V1,
          "inpainting_v2": V2}


def run(**kw):
    return T.estimate(Options(source="m.mkv", project_dir="p", **kw), FILM, VALUES, card_gb=16.0)


class InpaintModelsTest(unittest.TestCase):
    def test_v2_chunk_plan(self):
        self.assertEqual(T.v2_chunks(177, 93, 10), [93, 53, 53])        # the engine's plan_next_chunk

    def test_v2_replays_the_users_batch(self):
        # 2026-12-14: 5 clips at 1408x768, chunk 93 / overlap 10, 2 x 2 tiles at 96 px, 3 steps, MMGP + FP8: 31 min 26 s
        s = dict(V2, inference_steps="3", tile_num="2", offload_mode="MMGP streaming (int8)")
        sec = sum(T.v2_seconds(1408, 768, n, s) for n in (66, 177, 44, 34, 30)) + T.V2_BATCH_S
        self.assertAlmostEqual(sec / 60, 31.43, delta=1.0)

    def test_v1_near_the_logged_rate(self):
        n = 250
        per = (T.v1_seconds(1408, 768, n, V1) - 30) / n
        self.assertAlmostEqual(per, 3.96, delta=0.4)


class EstimateTest(unittest.TestCase):
    def test_needs_the_movie(self):
        self.assertIsNone(T.estimate(Options(), {}, VALUES))

    def test_follows_the_settings(self):
        base = run()["seconds"]
        # V2 at the same Quality: dearer at Quick (480 high against V1's 500s); at Balanced its 512 against V1's
        # 600s about evens it out (2026-12-14)
        self.assertGreater(run(inpaint_engine="v2", quality="quick")["seconds"], run(quality="quick")["seconds"])
        self.assertGreater(run(inpaint_engine="v2", v2_steps=6)["seconds"], run(inpaint_engine="v2")["seconds"])
        self.assertGreater(run(quality="best")["seconds"], run(quality="quick")["seconds"])
        self.assertLess(run(trial=True, trial_scenes=3)["seconds"], base / 100)
        half = run(end_time="01:00:00")["seconds"]
        self.assertAlmostEqual(half / base, 0.5, delta=0.05)
        # offload: a card that can't hold "None" streams with MMGP; a big one runs it faster
        small = T.estimate(Options(inpaint_engine="v2", v2_offload="None"), FILM, VALUES, card_gb=16.0)["seconds"]
        big = T.estimate(Options(inpaint_engine="v2", v2_offload="None"), FILM, VALUES, card_gb=32.0)["seconds"]
        self.assertLess(big, small)

    def test_learned_dc_rates_are_used(self):
        fast = {"head": {"768x448": 0.01}, "tail": {"768x448": 0.01}, "step": {"768x448": 0.005}}
        slow = {"head": {"768x448": 0.1}, "tail": {"768x448": 0.3}, "step": {"768x448": 0.06}}
        f = T.estimate(Options(), FILM, VALUES, dc_rates=fast)["stages"]["depthcrafter"]
        s = T.estimate(Options(), FILM, VALUES, dc_rates=slow)["stages"]["depthcrafter"]
        self.assertGreater(s, 5 * f)

    def test_a_test_run_before_and_after_its_scenes_are_cut(self):
        """User, 2026-12-18: the 3 test scenes were guessed at 96 frames each (288) and came out 81 + 288 + 288; the
        estimate said 23 min, the run took 53.5. Before the cut TRIAL_SCENE_S each; after, each scene's own."""
        before = run(trial=True, trial_scenes=3)
        self.assertEqual(before["frames"], 3 * int(round(T.TRIAL_SCENE_S * 24)))
        self.assertEqual(before["stages"]["scenecut"], 3 * T.TRIAL_FIND_S)
        self.assertEqual(before["stages"]["prepare"], 3 * T.PREPARE_S)
        after = T.estimate(Options(source="m.mkv", project_dir="p", trial=True, trial_scenes=3), FILM, VALUES,
                           card_gb=16.0, scene_frames=[81, 288, 288])
        self.assertEqual((after["scenes"], after["frames"]), (3, 657))
        # every stage priced scene by scene: DepthCrafter's windows and V1's chunks by each length
        (dw, dh), (iw, ih) = T._sizes(Options(trial=True), 1920, 1080)
        rates = {k: T._rate(T.DC_DEFAULT_RATES[k], f"{dw}x{dh}") for k in ("head", "tail", "step")}
        dc = sum(rates["head"] * n + 5 * rates["step"] * sum(T._windows(n, 120, 100)) + rates["tail"] * n + 2.0
                 for n in (81, 288, 288))
        self.assertAlmostEqual(after["stages"]["depthcrafter"], dc, places=6)
        v1 = sum(T.v1_seconds(iw, ih, n, V1) for n in (81, 288, 288))
        self.assertGreater(after["stages"]["inpainting"], v1)        # + the hi-res blend
        self.assertGreater(after["seconds"], before["seconds"])
        # a full run ignores scene_frames (only a test run's are known)
        self.assertEqual(T.estimate(Options(), FILM, VALUES, scene_frames=[81])["seconds"], run()["seconds"])

    def test_engines_not_built_yet_are_waited_for(self):
        """User, 2026-12-18: a size new to DepthCrafter's TensorRT built its VAE encoder (35 s), UNet (182 s) and
        decoder (39 s) inside the run, which the estimate never counted."""
        import tempfile
        folder = tempfile.mkdtemp(prefix="ac-engines-")
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        on = {"use_tensorrt_var": True}
        self.assertEqual(T.engine_builds((768, 320), on, folder), 35.0 + 39.0 + 182.0)
        self.assertEqual(T.engine_builds((768, 320), {}, folder), 0.0, "TensorRT off: nothing built")
        open(os.path.join(folder, "dc_vaeenc_768x320_n2-4_c3_RTX5060Ti_trt11.4.0.106.engine"), "w").close()
        open(os.path.join(folder, "dc_unet_768x448_f2-120_c8_RTX5060Ti_trt11.4.0.106.engine"), "w").close()
        self.assertEqual(T.engine_builds((768, 320), on, folder), 39.0 + 182.0, "only the ones missing at this size")
        vals = dict(VALUES, depthcrafter=dict(VALUES["depthcrafter"], **on))
        opts = Options(source="m.mkv", project_dir="p", trial=True, trial_scenes=3)
        built = T.estimate(opts, FILM, VALUES, engines=folder)["stages"]["depthcrafter"]
        waits = T.estimate(opts, FILM, vals, engines=folder)["stages"]["depthcrafter"]
        dw, dh = T._sizes(opts, 1920, 1080)[0]
        self.assertAlmostEqual(waits - built, T.engine_builds((dw, dh), on, folder))
        self.assertGreater(waits - built, 0)

    def test_inpainting_v1_engines_too(self):
        """Inpainting V1's TensorRT (user, 2026-12-19): named as its pipeline names them -- the four sizes on this PC
        -- and an inpaint size without them waits for their builds."""
        self.assertEqual(T.v1_engines(944, 512, 2), ["svd_vaeenc_536x320", "svd_unet_536x320", "svd_vaedec_944x512"])
        self.assertEqual(T.v1_engines(1408, 768, 2)[1:], ["svd_unet_768x448", "svd_vaedec_1408x768"])
        self.assertEqual(T.v1_engines(1568, 656, 2)[1], "svd_unet_848x392")
        import shutil
        import tempfile
        folder = tempfile.mkdtemp(prefix="ac-v1-engines-")
        self.addCleanup(shutil.rmtree, folder, True)
        opts = Options(source="m.mkv", project_dir="p", trial=True, trial_scenes=3)
        waits = T.estimate(opts, FILM, VALUES, engines=folder)["stages"]["inpainting"]
        iw, ih = T._sizes(opts, 1920, 1080)[1]
        for n in T.v1_engines(iw, ih, 2):
            open(os.path.join(folder, n + "_x.engine"), "w").close()
        built = T.estimate(opts, FILM, VALUES, engines=folder)["stages"]["inpainting"]
        self.assertAlmostEqual(waits - built, 35.0 + 300.0 + 40.0)
        off = dict(VALUES, inpainting=dict(V1, use_tensorrt=False))
        self.assertLess(T.estimate(opts, FILM, off, engines=tempfile.gettempdir())["stages"]["inpainting"]
                        - T.estimate(opts, FILM, off, engines=folder)["stages"]["inpainting"], 1e-9)

    def test_text(self):
        self.assertEqual(T.text(30), "About a minute")
        self.assertEqual(T.text(25 * 60), "About 25 min")
        self.assertEqual(T.text(7 * 3600 + 40 * 60), "About 7 h 40 min")
        self.assertEqual(T.text(2 * 86400 + 5 * 3600 + 120), "About 2 days 5 h")


class V2QualityHeightsTest(unittest.TestCase):
    """V2's own Inpaint Quality heights (user, 2026-12-14): Best 640, Balanced 512, Quick 480, every shape; V1's kept."""

    def test_heights(self):
        for shape in ("16:9", "1.85:1", "2.39:1"):
            got = {q: Options(quality=q, inpaint_engine="v2", movie_shapes=[shape]).resolved().inpaint_resolution
                   for q in ("quick", "balanced", "best")}
            self.assertEqual([g.split("x")[1] for g in got.values()], ["480", "512", "640"], shape)
        self.assertEqual(Options(quality="best", movie_shapes=["16:9"]).resolved().inpaint_resolution, "1280x720")
        # the estimate prices V2 at its own size: Best's 640 high is cheaper than V1 Best's 720 would be
        a = T.estimate(Options(quality="best", inpaint_engine="v2"), FILM, VALUES, card_gb=16.0)["seconds"]
        b = T.estimate(Options(quality="quick", inpaint_engine="v2"), FILM, VALUES, card_gb=16.0)["seconds"]
        self.assertGreater(a, b)


if __name__ == "__main__":
    unittest.main()
