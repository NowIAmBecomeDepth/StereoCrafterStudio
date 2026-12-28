"""The Convergence popup's 3D picture (studio/autoconvert/relief.py) and the controller's side of it
(user, 2026-11-17: "the convergence slider animation"). No model runs here: the depth is made up."""
from __future__ import annotations

import os
import sys
import threading
import unittest
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio.autoconvert import relief  # noqa: E402
from studio.tests.test_autoconvert_controller import Base, wait_for  # noqa: E402


def scene(h=270, w=480):
    """A frame and its depth: a far wall (0.1) and a near dome in the middle rising to 0.95."""
    rng = np.random.default_rng(3)
    rgb = rng.integers(40, 200, (h, w, 3), dtype=np.uint8)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.hypot((xs - w / 2) / (h * 0.32), (ys - h / 2) / (h * 0.32))
    depth = np.where(r < 1, 0.1 + 0.85 * np.sqrt(np.clip(1 - r * r, 0, 1)), 0.1).astype(np.float32)
    return rgb, depth


class RenderTest(unittest.TestCase):
    def test_pictures_and_plane(self):
        rgb, depth = scene()
        r = relief.render(rgb, depth)
        n = len(relief.DEPTH_LEVELS)
        self.assertEqual((len(r.depths), len(r.levels), len(r.quads)), (n, n, n))
        self.assertTrue(all(d.shape == (relief.OH, relief.OW, 4) for d in r.depths))
        self.assertTrue(all(lv.shape == (relief.OH, relief.OW) for lv in r.levels))
        self.assertGreater((r.depths[-1][..., 3] > 128).mean(), 0.1)     # the frame covers much of the picture
        self.assertTrue(all(len(q) == relief.STEPS * 8 for q in r.quads))
        # the plane moves as the convergence does (0: at the far wall; 1: at the nearest)
        self.assertNotEqual(r.quads[-1][:8], r.quads[-1][-8:])
        self.assertTrue(all(0.0 <= v <= 1.0 for q in r.quads for v in q))   # never out of the picture

    def test_plane_travels_through_the_depth(self):
        """Connected (user, 2026-11-17): the plane slides through the relief AS DEEP as the Depth setting -- at
        depth 50 it travels far further from convergence 0 to 1 than at depth 5, through the same fit."""
        rgb, depth = scene()
        r = relief.render(rgb, depth)

        def travel(q):
            return float(np.hypot(q[-8] - q[0], q[-7] - q[1]))
        shallow, deep = travel(r.quads[relief.DEPTH_LEVELS.index(5)]), travel(r.quads[-1])
        self.assertGreater(deep, shallow * 5, (shallow, deep))
        self.assertAlmostEqual(r.average, float(depth.mean()), places=2)
        self.assertGreater(r.peak, r.average)

    def test_near_dome_is_never_seen_through(self):
        """Every point's square is written far to near in one pass: the far wall never shows through the dome
        as a grid (written a corner at a time, a far point's later corner overwrote a near one's)."""
        rgb, depth = scene()
        r = relief.render(rgb, depth)
        i = relief.DEPTH_LEVELS.index(30)
        lv = r.levels[i].astype(np.float32) / 255
        near = (lv > 0.5) & (r.depths[i][..., 3] > 250)
        ys, xs = np.nonzero(near)
        cy, cx = int(np.median(ys)), int(np.median(xs))
        core = (slice(cy - 25, cy + 25), slice(cx - 25, cx + 25))    # well inside the dome's picture
        self.assertLess((lv[core] < 0.3).mean(), 0.01, "the far wall shows through the near dome")

    def test_depth_pictures_deepen(self):
        """The Depth popup's pictures (user, 2026-11-17): one per DEPTH_LEVELS, up to Auto Convert's cap. Deeper,
        the near dome comes further out at you: seen from the left, its picture moves right of the flat one's."""
        from studio.autoconvert.plan import MAX_DISPARITY
        self.assertEqual(max(relief.DEPTH_LEVELS), MAX_DISPARITY)
        rgb, depth = scene()
        r = relief.render(rgb, depth)
        self.assertEqual(len(r.depths), len(relief.DEPTH_LEVELS))
        self.assertTrue(all(d.shape == (relief.OH, relief.OW, 4) for d in r.depths))
        rgb[:] = 0
        rgb[depth > 0.5] = 255                                       # the dome white, the wall black
        r = relief.render(rgb, depth)

        def dome_x(pic):
            m = (pic[..., 0] > 128) & (pic[..., 3] > 128)
            return float(np.nonzero(m)[1].mean())
        xs = [dome_x(p) for p in r.depths]
        self.assertTrue(all(b > a for a, b in zip(xs, xs[1:])), xs)
        self.assertGreater(xs[-1] - xs[0], 10, xs)

    def test_normalise(self):
        d = np.linspace(0, 10, 1000, dtype=np.float32).reshape(10, 100)
        n = relief.normalise(d)
        self.assertAlmostEqual(float(n.min()), 0.0, places=3)
        self.assertAlmostEqual(float(n.max()), 1.0, places=3)
        self.assertTrue((relief.normalise(np.ones((4, 4))) == 0.5).all())    # flat: the middle, not a crash

    def test_build_says_why(self):
        rgb, depth = scene()
        self.assertEqual(relief.build("x", 0, read_fn=lambda p, f: None)[1], "The frame couldn't be read.")

        class ModelsMissing(Exception):
            pass

        def missing(_rgb):
            raise ModelsMissing("no Small")

        got, why = relief.build("x", 0, depth_fn=missing, read_fn=lambda p, f: rgb)
        self.assertIsNone(got)
        self.assertIn("Models", why)
        got, why = relief.build("x", 0, depth_fn=lambda _rgb: depth, read_fn=lambda p, f: rgb)
        self.assertEqual(why, "")
        self.assertEqual(got.depths[0].shape[2], 4)

    def test_black_bars_never_reach_the_picture(self):
        """User, 2026-11-17: a letterboxed frame's bars came out as warped black blobs. They come off before the
        depth and the drawing -- letterbox, pillarbox, with subtitles in the bar -- and nothing else does."""
        rgb, _depth = scene(540, 960)
        box = rgb.copy()
        box[:66] = 0
        box[-66:] = 6                                    # a bar is near-black, not always 0
        box[-40:-30, 400:560] = 235                      # a burned-in subtitle in the lower bar
        self.assertEqual(relief.bar_edges(box)[:2], (66, 66))
        seen = []
        got, why = relief.build("x", 0, depth_fn=lambda f: seen.append(f.shape) or np.ones(f.shape[:2], np.float32),
                                read_fn=lambda p, f: box)
        self.assertEqual(why, "")
        self.assertEqual(seen, [(540 - 2 * 68, 960, 3)], "the depth model gets the picture alone")
        self.assertLess((relief.crop_bars(box).max(axis=2) < 28).mean(), 0.01, "no bar rows left")
        pill = rgb.copy()
        pill[:, :120] = 0
        pill[:, -120:] = 0
        self.assertEqual(relief.bar_edges(pill)[2:], (120, 120))
        self.assertEqual(relief.crop_bars(pill).shape[:2], (540, 960 - 2 * 122))
        # not bars: a dark sky at the top alone, a frame dark all over, a frame with none
        sky = rgb.copy()
        sky[:120] = 8
        self.assertEqual(relief.bar_edges(sky), (0, 0, 0, 0))
        night = np.full((540, 960, 3), 5, np.uint8)
        self.assertIs(relief.crop_bars(night), night)
        self.assertIs(relief.crop_bars(rgb), rgb)

    def test_publish_keeps_the_latest(self):
        rgb, depth = scene(90, 160)
        r = relief.render(rgb, depth)
        ids = [relief.publish(r) for _ in range(4)]
        self.assertEqual(sorted(relief._published), sorted(ids[-3:]))   # Depth's, Gamma's and the next


    def test_gamma_reshapes_the_frame(self):
        # (user, 2026-11-19) the picture as Splatting's gamma shares the depth out: above 1 the back gets more
        rgb, depth = scene(90, 160)
        flat, deep_back = relief.render(rgb, depth, (30,)), relief.render(rgb, depth, (30,), gamma=2.0)
        self.assertEqual((flat.gamma, deep_back.gamma), (1.0, 2.0))
        self.assertGreater(deep_back.average, flat.average)               # the far wall comes forward of 0.1
        self.assertFalse(np.array_equal(flat.levels[0], deep_back.levels[0]))
        g = relief.render(rgb, depth, (30,), gammas=relief.GAMMA_LEVELS, fit_top=max(relief.DEPTH_LEVELS))
        self.assertEqual(len(g.depths), len(relief.GAMMA_LEVELS))
        self.assertIsNotNone(g.source)                                    # drawn again at another gamma from it


    @unittest.skipUnless(relief.gpu_device() is not None, "needs CUDA (the full run hides it: see studio/tests)")
    def test_the_gpu_draws_the_same_pictures(self):
        # (user, 2026-11-19: drawn on the GPU, the Gamma slider stuttered less) -- pixel for pixel the CPU's
        rgb, depth = scene()
        dev = relief.gpu_device()
        for g in (1.0, 0.6, 2.4):
            a = relief.render(rgb, depth, (5, 30, 50), gamma=g)
            b = relief.render(rgb, depth, (5, 30, 50), gamma=g, device=dev)
            for x, y in zip(a.depths + a.levels, b.depths + b.levels):
                self.assertTrue(np.array_equal(x, y), f"gamma {g}")
            self.assertEqual(a.quads, b.quads)


class ControllerTest(Base):
    def test_gamma_moves_the_same_picture(self):
        rgb, depth = scene(90, 160)
        ac = self.make(relief_fn=lambda p, f: (relief.render(rgb, depth), ""))
        self.fill(ac)
        ac.setOption("auto_gamma", False)
        ac.setOption("gamma", 1.6)
        ac.wantRelief()
        # the Depth / Convergence pictures at the run's gamma, once it's settled
        self.assertTrue(wait_for(lambda: ac.property("reliefInfo").get("gamma") == 1.6, timeout=20),
                        ac.property("reliefInfo").get("gamma"))
        ac.wantGammaRelief(28.0)                                          # the Gamma slider's: at Depth 30
        self.assertTrue(wait_for(lambda: ac.property("gammaReliefInfo")["state"] == "ready", timeout=20))
        g = ac.property("gammaReliefInfo")
        self.assertEqual((g["depths"], g["level"]), (list(relief.GAMMA_LEVELS), 30.0))
        self.assertTrue(g["key"] in relief._published)
        # while the slider is held nothing is drawn again; let go, the Depth pictures follow -- and the Gamma
        # slider's are kept (they're at fixed gammas: thrown away mid-drag, the view jumped, 2026-11-19)
        ac.holdRegamma(True)
        ac.setOption("gamma", 2.2)
        self.assertFalse(wait_for(lambda: ac.property("reliefInfo").get("gamma") == 2.2, timeout=3))
        ac.holdRegamma(False)
        self.assertTrue(wait_for(lambda: ac.property("reliefInfo").get("gamma") == 2.2, timeout=20))
        self.assertEqual(ac.property("gammaReliefInfo").get("key"), g["key"])
        ac.wantGammaRelief(30.0)                                          # asked again: nothing to draw
        self.assertEqual(ac.property("gammaReliefInfo")["state"], "ready")

    def made_relief(self):
        calls = []
        gate = threading.Event()
        rgb, depth = scene(90, 160)

        def fn(path, frame):
            calls.append((path, frame))
            gate.wait(5)
            return relief.render(rgb, depth), ""
        return fn, calls, gate

    def test_made_once_a_frame(self):
        fn, calls, gate = self.made_relief()
        ac = self.make(relief_fn=fn)
        self.fill(ac)
        ac.wantRelief()
        self.assertEqual(ac.property("reliefInfo")["state"], "working")
        ac.wantRelief()                                     # asked again while it works: not twice
        gate.set()
        self.assertTrue(wait_for(lambda: ac.property("reliefInfo")["state"] == "ready"))
        info = ac.property("reliefInfo")
        self.assertTrue(info["key"] in relief._published)
        self.assertEqual([len(q) for q in info["quads"]], [relief.STEPS * 8] * len(relief.DEPTH_LEVELS))
        self.assertEqual(info["depths"], list(relief.DEPTH_LEVELS))     # the Depth popup's pictures
        ac.wantRelief()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0], (self.source, -1))

    def test_not_while_the_gpu_is_busy(self):
        fn, calls, gate = self.made_relief()
        gate.set()
        ac = self.make(relief_fn=fn, busy="depthcrafter")
        self.fill(ac)
        ac.wantRelief()
        self.assertEqual(ac.property("reliefInfo")["state"], "busy")
        self.assertIn("GPU", ac.property("reliefInfo")["note"])
        self.assertEqual(calls, [])

    def test_a_failure_is_said(self):
        ac = self.make(relief_fn=lambda p, f: (None, "Needs Video Depth Anything Small: get it in Settings > Studio > Models."))
        self.fill(ac)
        ac.wantRelief()
        self.assertTrue(wait_for(lambda: ac.property("reliefInfo")["state"] == "failed"))
        self.assertIn("Models", ac.property("reliefInfo")["note"])

    def test_none_without_a_maker(self):
        ac = self.make()
        self.fill(ac)
        ac.wantRelief()
        self.assertEqual(ac.property("reliefInfo")["state"], "")


if __name__ == "__main__":
    unittest.main()
