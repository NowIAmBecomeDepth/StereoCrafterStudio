"""Every TensorRT engine build has a bar, in the console and on the page (user, 2026-11-20: "a loading bar for all
tensor rt engine creations in the console and the main page"): core.common.trt_progress hears each builder --
DepthCrafter's / Inpainting's / SAM 3's (trt_unet.build_engine), DVD's VAE, ROSE (from its worker's output) --
draws a '\\r' bar the console shows as a bar, and tells studio.engine_build, the pages' property.

    python -m unittest studio.tests.test_trt_progress
"""
from __future__ import annotations

import io
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data


class TrackerTests(unittest.TestCase):
    def setUp(self):
        from core.common import trt_progress as P
        self.P = P
        P.end()
        self.heard = []
        P.LISTENERS.append(self.heard.append)
        self.addCleanup(P.LISTENERS.remove, self.heard.append)
        self.addCleanup(P.end)

    def test_a_build_is_heard_a_whole_percent_at_a_time_and_ends_empty(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.P.begin("UNet", "svd_unet.engine")
            for i in range(1001):                     # TensorRT's steps: a thousand of them
                self.P.update(phase="Building engine", fraction=i / 1000)
            self.P.end()
        self.assertEqual(self.heard[0]["label"], "UNet")
        self.assertEqual(self.heard[0]["fraction"], -1.0)
        self.assertEqual(self.heard[-1], {})
        moves = [h for h in self.heard[1:-1]]
        self.assertLessEqual(len(moves), 102, "a listener call per step, not per percent")
        self.assertEqual(self.P.state(), {})
        # the console: a bar Studio's console draws as one, its line ended when the build is over
        from studio.log_model import parse_bar
        lines = [s for s in out.getvalue().replace("\r", "\n").split("\n") if s.strip()]
        bar = parse_bar(lines[-1])
        self.assertIsNotNone(bar, lines[-1])
        self.assertIn("TensorRT UNet engine", bar[0])
        self.assertAlmostEqual(bar[1], 0.99, places=2)
        self.assertTrue(out.getvalue().endswith("\n"))

    def test_no_console_bar_while_the_fraction_is_unknown(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.P.begin("DVD's VAE decoder")
            self.P.update(phase="Exporting the model")
            self.P.end()
        self.assertEqual(out.getvalue(), "")
        self.assertEqual([h.get("phase") for h in self.heard[:-1]], ["Exporting the model"])

    def test_build_engine_has_a_bar_when_its_caller_started_none(self):
        """The Depth Map Editor's SAM 3 calls trt_unet.build_engine straight: the build still shows, by its label."""
        from pipelines import trt_unet as T
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        seen = []

        def serialize(onnx, profile=None, workspace=0):
            seen.append(self.P.state())
            return b"engine"
        with mock.patch.object(T, "ENGINE_DIR", tmp), mock.patch.object(T, "_serialize", serialize), \
                mock.patch.object(T, "_workspace_bytes", return_value=1 << 30), \
                mock.patch("torch.cuda.empty_cache"):
            T.build_engine("sam3_det.engine", lambda p: p.write_bytes(b"onnx"), label="SAM 3 det")
        self.assertEqual(seen[0].get("label"), "SAM 3 det")
        self.assertEqual(self.heard[-1], {})
        self.assertEqual(self.P.state(), {})


class EngineBuildPropertyTests(unittest.TestCase):
    def test_the_page_property_follows_a_build_on_another_thread(self):
        from core.common import trt_progress as P
        from studio.engine_build import EngineBuild
        from studio.tests._qt import app
        qt = app()
        eb = EngineBuild()
        self.addCleanup(eb.shutdown)
        changes = []
        eb.changed.connect(lambda: changes.append(dict(eb.property("state"))))

        def build():
            with redirect_stdout(io.StringIO()):
                P.begin("ROSE", "b480w")
                P.update(phase="Building engine", fraction=0.4)
        t = threading.Thread(target=build)
        t.start()
        t.join()
        end = time.monotonic() + 5
        while (not eb.property("active") or eb.property("state").get("fraction") != 0.4) and time.monotonic() < end:
            qt.processEvents()
            time.sleep(0.01)
        self.assertEqual(eb.property("state")["label"], "ROSE")
        self.assertEqual(eb.property("state")["fraction"], 0.4)
        with redirect_stdout(io.StringIO()):
            P.end()
        qt.processEvents()
        self.assertFalse(eb.property("active"))
        self.assertEqual(eb.property("state"), {})


class SetTests(unittest.TestCase):
    def test_a_sets_time_left_counts_the_ones_to_come(self):
        """User, 2026-12-24: "add the eta to dvd's tensor builds"."""
        from core.common import trt_progress as P
        from studio.autoconvert import timing
        from studio.engine_build import EngineBuild
        from studio.tests._qt import app
        app()
        eb = EngineBuild()
        self.addCleanup(eb.shutdown)
        self.addCleanup(P.engine_set)
        self.addCleanup(P.end)
        names = [f"dvd_vae1_{p}_{s}_624x656_X_trt1.engine" for p in ("enc", "dec") for s in ("first", "second", "steady")]
        with mock.patch.object(timing, "_kept_builds", lambda: {}), mock.patch.object(timing, "learn_build"), \
                redirect_stdout(io.StringIO()):
            P.engine_set(names)
            P.begin("DVD's VAE encoder", names[1])
            P._STATE["started"] -= 41.0
            eb._on_state(P.state())
            s = eb.property("state")
            self.assertEqual((s["index"], s["count"]), (2, 6))
            self.assertAlmostEqual(s["left"], 101 - 41 + 98 + 33 + 56 + 39, delta=1.0)
            P.begin("UNet", "dc_unet_768x448_x.engine")
            eb._on_state(P.state())
            s = eb.property("state")
            self.assertEqual((s["index"], s["count"], s["left"]), (0, 0, -1.0))


class RoseBuildTests(unittest.TestCase):
    """ROSE builds in its own Python: its worker says "TRT building", "TRTP <fraction> <phase>", "TRT built"."""

    def test_roses_build_reaches_the_bar_and_the_page_status(self):
        from core.common import trt_progress as P
        from core.removal import erase as E
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        worker = tmp / "trt_worker.py"
        worker.write_text("print('TRT building b480w', flush=True)\n"
                          "for f in ('0.000', '0.250', '0.500', '1.000'):\n"
                          "    print('TRTP', f, 'Building engine', flush=True)\n"
                          "print('TRT built b480w', flush=True)\n"
                          "print('TRT on', flush=True)\n"
                          "print('CHUNK 1 1', flush=True)\n"
                          "print('STEP 1 1', flush=True)\n")
        heard, said = [], []
        P.LISTENERS.append(heard.append)
        self.addCleanup(P.LISTENERS.remove, heard.append)
        out = io.StringIO()
        with mock.patch.object(E.rose_env, "python", return_value=Path(sys.executable)), \
                mock.patch.object(E.rose_env, "WORKER", worker), redirect_stdout(out):
            E._run_worker(str(tmp / "job"), 1, 1, lambda f, m: said.append(m), threading.Event(), 0.0, 1.0)
        self.assertEqual(heard[0]["label"], "ROSE")
        self.assertIn(0.5, [h.get("fraction") for h in heard])
        self.assertEqual(heard[-1], {})
        self.assertEqual(P.state(), {})
        self.assertTrue(any("50%" in m for m in said), said)
        self.assertIn("TensorRT ROSE engine", out.getvalue())


if __name__ == "__main__":
    unittest.main()
