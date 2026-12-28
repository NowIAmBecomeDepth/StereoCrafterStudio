"""Auto Convert's checklist (studio/autoconvert/preflight.py): before a run that lasts days, every tool, model,
folder and byte it needs is looked for, one row each, so the run never stops on something missing at the
start. Every outside dependency is stood in for -- PATH and the driver, ffprobe, the models folder, free
space, a running stage -- and the folders are temp ones: nothing here reads this PC or the user's data."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

# The models folder points at a temp one BEFORE anything reads it (core.weights_paths reads it on import).
_WEIGHTS = tempfile.mkdtemp(prefix="autoconvert-weights-")
os.environ["STEREOCRAFTER_WEIGHTS"] = _WEIGHTS

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio.autoconvert import preflight as P  # noqa: E402

FACTS = {"width": 1920, "height": 1080, "fps": 24000 / 1001, "frames": 172627, "duration": 7200.0,
         "bit_depth": 8, "color_transfer": "bt709", "has_audio": True}

DEFAULT_IDS = ["tools", "source", "hdr", "scan", "models:autoshot", "models:depthcrafter", "models:svd",
               "models:stereocrafter", "models:auto3d", "models:convergence", "project", "disk", "settings",
               "machine"]


def runner(payload, returncode=0, calls=None):
    """An ffprobe stand-in returning `payload` as its JSON."""
    def run(cmd, **kw):
        if calls is not None:
            calls.append((cmd, kw))
        return SimpleNamespace(returncode=returncode, stdout=json.dumps(payload) if not isinstance(payload, str)
                               else payload, stderr="")
    return run


SDR_8BIT = {
    "streams": [
        {"codec_type": "video", "width": 1920, "height": 1080, "avg_frame_rate": "24000/1001",
         "r_frame_rate": "24000/1001", "nb_frames": "172627", "duration": "7200.033000", "pix_fmt": "yuv420p",
         "bits_per_raw_sample": "8", "color_transfer": "bt709"},
        {"codec_type": "audio", "duration": "7200.000000"},
    ],
    "format": {"duration": "7200.040000"},
}
PQ_10BIT_MKV = {
    "streams": [
        {"codec_type": "video", "width": 3840, "height": 2160, "avg_frame_rate": "24/1", "r_frame_rate": "24/1",
         "pix_fmt": "yuv420p10le", "bits_per_raw_sample": "N/A", "color_transfer": "smpte2084",
         "tags": {"DURATION": "01:00:00.500000000"}},
    ],
    "format": {"duration": "3600.500000"},
}


class _Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="autoconvert-preflight-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.movie = self.tmp / "movies" / "Film.mkv"
        self.movie.parent.mkdir()
        self.movie.write_bytes(b"not really a film")
        self.project = self.tmp / "Film 3D"
        self.project.mkdir()

    def good(self, **over):
        kw = dict(problems_fn=lambda: [], probe_fn=lambda p: dict(FACTS), missing_fn=lambda k: None,
                  exists_fn=lambda p: True, packages_fn=lambda k: True, writer=lambda f: "",
                  free_fn=lambda p: 10 ** 15, busy_fn=lambda: "")
        kw.update(over)
        return kw

    def rows(self, options=None, **over):
        return P.run(str(self.movie), str(self.project), options, **self.good(**over))

    def row(self, row_id, options=None, **over):
        found = [c for c in self.rows(options, **over) if c.id == row_id]
        self.assertEqual(len(found), 1, f"one {row_id} row")
        return found[0]


class RunTest(_Temp):
    def test_a_ready_machine_is_all_ok_in_order(self):
        rows = self.rows()
        self.assertEqual([c.id for c in rows], DEFAULT_IDS)
        self.assertEqual({c.state for c in rows}, {"ok"}, [(c.id, c.detail) for c in rows if c.state != "ok"])
        self.assertTrue(P.ready(rows))
        self.assertEqual(P.worst(rows), "ok")
        for c in rows:
            self.assertTrue(c.title and c.detail, c.id)
            self.assertNotIn("v2", (c.title + c.detail).lower())

    def test_the_packages_row_sits_after_the_models_when_needed(self):
        ids = [c.id for c in self.rows({"packages": ["tensorrt"]})]
        self.assertEqual(ids.index("packages"), ids.index("models:convergence") + 1)
        self.assertEqual(ids.index("project"), ids.index("packages") + 1)

    def test_a_check_that_raises_is_a_fail_row(self):
        def boom():
            raise RuntimeError("boom")
        with self.assertLogs("studio.autoconvert.preflight", "ERROR"):
            rows = self.rows(problems_fn=boom)
        self.assertEqual([c.id for c in rows], DEFAULT_IDS, "the other rows still come")
        tools = rows[0]
        self.assertEqual((tools.state, tools.detail), ("fail", "Couldn't check this: boom"))
        self.assertFalse(P.ready(rows))

    def test_one_model_raising_fails_only_its_row(self):
        def missing(key):
            if key == "svd":
                raise OSError("disk gone")
            return None
        with self.assertLogs("studio.autoconvert.preflight", "ERROR"):
            rows = self.rows(missing_fn=missing)
        states = {c.id: c.state for c in rows}
        self.assertEqual(states["models:svd"], "fail")
        self.assertEqual(states["models:depthcrafter"], "ok")

    def test_a_probe_that_raises_fails_the_source_and_never_the_run(self):
        def probe(_p):
            raise ValueError("odd file")
        with self.assertLogs("studio.autoconvert.preflight", "ERROR"):
            rows = self.rows(probe_fn=probe)
        states = {c.id: c.state for c in rows}
        self.assertEqual((states["source"], states["hdr"], states["disk"]), ("fail", "warn", "fail"))

    def test_the_movie_is_probed_once(self):
        calls = []
        self.rows(probe_fn=lambda p: calls.append(p) or dict(FACTS))
        self.assertEqual(calls, [str(self.movie)])


class ReadyWorstTest(unittest.TestCase):
    def test_ready_and_worst(self):
        ok, warn, fail = (P.Check("a", "A", s, "x") for s in ("ok", "warn", "fail"))
        self.assertTrue(P.ready([]))
        self.assertEqual(P.worst([]), "ok")
        self.assertTrue(P.ready([ok, warn]))
        self.assertEqual(P.worst([ok, warn]), "warn")
        self.assertFalse(P.ready([ok, fail, warn]))
        self.assertEqual(P.worst([warn, fail, ok]), "fail")


class ToolsTest(_Temp):
    def test_missing_ffmpeg_fails(self):
        c = self.row("tools", problems_fn=lambda: [("FFmpeg not found", "Install FFmpeg.")])
        self.assertEqual((c.state, c.detail), ("fail", "Install FFmpeg."))

    def test_env_check_is_what_it_asks(self):
        c = P.check_tools(lambda: P.env_check.problems(driver=lambda: None, which=lambda t: None))
        self.assertEqual(c.state, "fail")
        self.assertIn("NVIDIA", c.detail)
        self.assertIn("ffmpeg and ffprobe", c.detail)


class SourceTest(_Temp):
    def test_ok_says_what_the_movie_is(self):
        c = self.row("source")
        self.assertEqual(c.state, "ok")
        for bit in ("1920 x 1080", "23.976 fps", "172,627 frames", "2 h 00 min", "8-bit"):
            self.assertIn(bit, c.detail)

    def test_no_movie_chosen_or_gone(self):
        self.assertEqual(P.check_source("").state, "fail")
        gone = P.check_source(str(self.tmp / "gone.mp4"), probe_fn=lambda p: dict(FACTS))
        self.assertEqual(gone.state, "fail")
        self.assertIn("isn't there", gone.detail)

    def test_unreadable_fails(self):
        c = self.row("source", probe_fn=lambda p: None)
        self.assertEqual(c.state, "fail")
        self.assertIn("can't read", c.detail)


class ProbeTest(unittest.TestCase):
    def test_an_8bit_sdr_mp4(self):
        calls = []
        facts = P.probe_source("C:/films/a.mp4", run=runner(SDR_8BIT, calls=calls))
        self.assertEqual(facts, {"width": 1920, "height": 1080, "fps": 24000 / 1001, "frames": 172627,
                                 "duration": 7200.033, "bit_depth": 8, "color_transfer": "bt709",
                                 "has_audio": True, "title": "", "show": "", "interlaced": False, "vfr": False})
        self.assertEqual(len(calls), 1, "one ffprobe call")
        cmd, kw = calls[0]
        self.assertEqual(cmd[0], "ffprobe")
        self.assertIn("json", cmd)
        self.assertEqual(cmd[-1], "C:/films/a.mp4")
        self.assertIn("timeout", kw)
        self.assertEqual(kw.get("creationflags"), getattr(__import__("subprocess"), "CREATE_NO_WINDOW", 0))

    def test_a_10bit_pq_mkv_without_a_frame_count(self):
        facts = P.probe_source("C:/films/b.mkv", run=runner(PQ_10BIT_MKV))
        self.assertEqual((facts["width"], facts["height"], facts["bit_depth"]), (3840, 2160, 10))
        self.assertEqual(facts["color_transfer"], "smpte2084")
        self.assertAlmostEqual(facts["duration"], 3600.5)
        self.assertEqual(facts["frames"], 86412, "duration x fps when the container has no count")
        self.assertFalse(facts["has_audio"])

    def test_p010_and_bit_depth_tags(self):
        p010 = {"streams": [{"codec_type": "video", "width": 8, "height": 8, "avg_frame_rate": "0/0",
                             "r_frame_rate": "25/1", "nb_frames": "10", "pix_fmt": "p010le"}]}
        facts = P.probe_source("x", run=runner(p010))
        self.assertEqual((facts["bit_depth"], facts["fps"], facts["frames"], facts["duration"]), (10, 25.0, 10, 0.4))

    def test_the_files_own_title(self):
        """The container's title tag, whichever case it is written in (user, 2026-11-16)."""
        for tags in ({"title": "Tears of Steel"}, {"TITLE": "  Tears of\nSteel "}):
            data = dict(SDR_8BIT, format=dict(SDR_8BIT.get("format") or {}, tags=tags))
            self.assertEqual(P.probe_source("x", run=runner(data))["title"], "Tears of Steel")
        calls = []
        P.probe_source("x", run=runner(SDR_8BIT, calls=calls))
        self.assertIn("format_tags=title", " ".join(calls[0][0]))

    def test_what_isnt_a_video(self):
        self.assertIsNone(P.probe_source("x", run=runner(SDR_8BIT, returncode=1)))
        self.assertIsNone(P.probe_source("x", run=runner({"streams": [{"codec_type": "audio"}]})))
        self.assertIsNone(P.probe_source("x", run=runner("not json")))

        def no_ffprobe(cmd, **kw):
            raise FileNotFoundError(2, "The system cannot find the file specified")
        self.assertIsNone(P.probe_source("x", run=no_ffprobe))


class HdrTest(_Temp):
    def test_pq_and_hlg_warn(self):
        for transfer in ("smpte2084", "arib-std-b67"):
            c = self.row("hdr", probe_fn=lambda p, t=transfer: dict(FACTS, color_transfer=t))
            self.assertEqual(c.state, "warn")
            self.assertIn("retagged to Rec.709", c.detail)
            self.assertTrue(P.ready(self.rows(probe_fn=lambda p, t=transfer: dict(FACTS, color_transfer=t))),
                            "a warning never stops the run")

    def test_sdr_is_ok(self):
        self.assertEqual(self.row("hdr").state, "ok")
        self.assertEqual(P.check_hdr(dict(FACTS, color_transfer="")).state, "ok")


class ModelsTest(_Temp):
    def test_a_missing_download_offers_it_with_its_size(self):
        c = self.row("models:depthcrafter", missing_fn=lambda k: 3049436759 if k == "depthcrafter" else None)
        self.assertEqual((c.state, c.fix), ("fail", "download:depthcrafter"))
        self.assertIn("3.0 GB", c.detail)

    def test_inpainting_needs_svd_and_stereocrafter(self):
        rows = self.rows(missing_fn=lambda k: 1_500_000_000 if k in ("svd", "stereocrafter") else None)
        bad = {c.id: c.fix for c in rows if c.state == "fail"}
        self.assertEqual(bad, {"models:svd": "download:svd", "models:stereocrafter": "download:stereocrafter"})

    def test_autoshot_has_no_download(self):
        c = self.row("models:autoshot", missing_fn=lambda k: 0 if k == "autoshot" else None)
        self.assertEqual((c.state, c.fix), ("fail", "open_models"))

    def test_the_scene_cut_model_follows_the_detector(self):
        ids = [c.id for c in self.rows({"scenecut_detector": "OmniShotCut"})]
        self.assertIn("models:omnishotcut", ids)
        self.assertNotIn("models:autoshot", ids)
        self.assertIn("models:transnetv2", [c.id for c in self.rows({"scenecut_detector": "TransNetV2"})])

    def test_auto3d_missing_fails_not_warns(self):
        c = self.row("models:auto3d", missing_fn=lambda k: 605159845 if k == "auto3d" else None)
        self.assertEqual((c.state, c.fix), ("fail", "download:auto3d"))
        self.assertIn("rough", c.detail)

    def test_fixed_strength_needs_no_auto3d(self):
        ids = [c.id for c in self.rows({"strength_mode": "fixed"})]
        self.assertNotIn("models:auto3d", ids)

    def test_convergence_weights(self):
        c = self.row("models:convergence", exists_fn=lambda p: False)
        self.assertEqual(c.state, "fail")
        self.assertIn("iw3_sod_v1_20260122.pth", c.detail)
        self.assertNotIn("models:convergence", [c.id for c in self.rows({"convergence_mode": "Fixed"})])
        self.assertTrue(P.CONVERGENCE_WEIGHTS.name.endswith(".pth"))

    def test_the_catalog_check_against_a_temp_models_folder(self):
        from core import weights_paths
        if os.path.normcase(str(weights_paths.root())) != os.path.normcase(_WEIGHTS) or len(weights_paths.roots()) != 1:
            self.skipTest("the models folder was set before this module could point it at a temp folder")
        from studio import model_catalog as mc
        left = P.catalog_missing("depthcrafter")
        self.assertEqual(left, mc.MODELS_BY_KEY["depthcrafter"].parts[0].size)
        folder = Path(_WEIGHTS) / "DepthCrafter"
        folder.mkdir(parents=True, exist_ok=True)
        for name, _size in mc.DEPTHCRAFTER.files:
            (folder / name).write_bytes(b"x")
        self.assertIsNone(P.catalog_missing("depthcrafter"))
        self.assertIsNone(P.catalog_missing("autoshot"), "it comes with Studio")
        self.assertIsNotNone(P.catalog_missing("auto3d"))
        (Path(_WEIGHTS) / "AutoStrength").mkdir(exist_ok=True)
        (Path(_WEIGHTS) / "AutoStrength" / P.AUTO3D_FILES[0]).write_bytes(b"x")
        self.assertIsNone(P.catalog_missing("auto3d"), "Auto 3D's image half alone is enough")


class PackagesTest(_Temp):
    def test_no_package_no_row(self):
        self.assertNotIn("packages", [c.id for c in self.rows()])

    def test_a_needed_package(self):
        self.assertEqual(self.row("packages", {"packages": ["tensorrt"]}).state, "ok")
        c = self.row("packages", {"packages": ["tensorrt"]}, packages_fn=lambda k: False)
        self.assertEqual((c.state, c.fix), ("fail", "open_models"))
        self.assertIn("NVIDIA TensorRT", c.detail)


class ProjectTest(_Temp):
    def check(self, path, writer=lambda f: ""):
        return P.check_project(str(path), str(self.movie), writer)

    def test_empty_folder_is_ok_and_the_real_probe_leaves_nothing(self):
        self.assertEqual(P.write_probe(self.project), "")
        self.assertEqual(list(self.project.iterdir()), [])
        c = P.check_project(str(self.project), str(self.movie))
        self.assertEqual(c.state, "ok")
        self.assertEqual(list(self.project.iterdir()), [], "the check made and removed only its temp file")

    def test_a_folder_to_be_made(self):
        new = self.project / "deeper" / "still"
        c = self.check(new)
        self.assertEqual(c.state, "ok")
        self.assertIn("will be made", c.detail)
        self.assertFalse(new.exists(), "a check never makes the folder")

    def test_not_writable(self):
        c = self.check(self.project, writer=lambda f: "Access is denied")
        self.assertEqual((c.state, c.fix), ("fail", "choose_folder"))
        self.assertIn("Access is denied", c.detail)

    def test_a_paused_conversion_is_ok(self):
        (self.project / P.RUN_FILE).write_text("{}", encoding="utf-8")
        (self.project / "Chapter 1").mkdir()
        c = self.check(self.project)
        self.assertEqual((c.state, c.detail), ("ok", "A paused conversion is here and can be resumed."))

    def test_other_files_warn(self):
        (self.project / "notes.txt").write_text("hi", encoding="utf-8")
        c = self.check(self.project)
        self.assertEqual((c.state, c.fix), ("warn", "choose_folder"))

    def test_unusable_paths_fail(self):
        for bad in ("", "relative\\folder", str(self.movie)):
            with self.subTest(path=bad):
                c = P.check_project(bad, str(self.movie), lambda f: "")
                self.assertEqual((c.state, c.fix), ("fail", "choose_folder"))

    def test_inside_the_movies_stage_folder_fails(self):
        inside = self.movie.parent / "output_depthmaps" / "Film 3D"
        c = self.check(inside)
        self.assertEqual(c.state, "fail")
        self.assertIn("output_depthmaps", c.detail)
        self.assertEqual(self.check(self.movie.parent / "output_depthmaps_old").state, "ok")


class DiskTest(_Temp):
    NEED = 100 * 10 ** 9

    def disk(self, free, facts=FACTS):
        return P.check_disk(str(self.project), facts, None, free_fn=lambda p: free,
                            estimate_fn=lambda *a, **k: {"peak": self.NEED})

    def test_ok_warn_fail(self):
        drive = self.project.drive
        ok = self.disk(SimpleNamespace(free=10 ** 12))
        self.assertEqual(ok.state, "ok")
        self.assertEqual(ok.detail, f"Needs about 100 GB, 1.0 TB free on {drive}.")
        self.assertEqual(self.disk(int(self.NEED * 1.10)).state, "warn")
        self.assertEqual(self.disk(int(self.NEED * 1.2)).state, "ok")
        low = self.disk(50 * 10 ** 9)
        self.assertEqual((low.state, low.fix), ("fail", "choose_folder"))
        self.assertIn("50 GB free", low.detail)

    def test_options_reach_the_estimate(self):
        seen = {}

        def est(w, h, n, **kw):
            seen.update(kw, w=w, h=h, n=n)
            return {"peak": 1}
        opts = {"order": "groups", "group_size": 7, "keep_intermediates": False, "clips": 300,
                "inpaint_resolution": "720p"}
        P.check_disk(str(self.project), FACTS, opts, free_fn=lambda p: 10 ** 12, estimate_fn=est)
        self.assertEqual(seen, {"order": "groups", "group_size": 7, "keep_intermediates": False, "clips": 300,
                                "inpaint_height": 720, "w": 1920, "h": 1080, "n": 172627})

    def test_the_real_estimate_and_an_unread_movie(self):
        c = P.check_disk(str(self.project), FACTS, None, free_fn=lambda p: 10 ** 15)
        self.assertEqual(c.state, "ok")
        self.assertEqual(self.disk(10 ** 15, facts=None).state, "fail")

    def test_through_run(self):
        self.assertEqual(self.row("disk", free_fn=lambda p: 1).state, "fail")


class SettingsMachineTest(_Temp):
    def test_no_validators_is_one_ok_row(self):
        self.assertEqual(self.row("settings").state, "ok")

    def test_validators_each_get_a_row(self):
        def broken():
            raise KeyError("window_size")
        with self.assertLogs("studio.autoconvert.preflight", "ERROR"):
            rows = self.rows(settings_checks=[("DepthCrafter", lambda: ""),
                                              ("Inpainting", lambda: "Frame Overlap must be 0 or more."),
                                              ("Merging", broken)])
        got = [(c.id, c.title, c.state) for c in rows if c.id.startswith("settings")]
        self.assertEqual(got, [("settings:1", "DepthCrafter", "ok"), ("settings:2", "Inpainting", "fail"),
                               ("settings:3", "Merging", "fail")])
        self.assertIn("Couldn't check this", [c for c in rows if c.id == "settings:3"][0].detail)

    def test_a_running_stage_fails(self):
        c = self.row("machine", busy_fn=lambda: "Splatting")
        self.assertEqual((c.state, c.detail), ("fail", "Splatting is running; wait for it to finish or stop it."))


if __name__ == "__main__":
    unittest.main()
