"""What is around the Meta Quest preview's screen (studio/quest_render.py), drawn on a real Direct3D 11 device with no
headset: the backgrounds are dark and have no seam, the film shows through a clear hole, Black is clear all round, and
the controls' pane is see-through. Skipped where there is no Direct3D 11.
"""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio import quest_render as R  # noqa: E402

FOV = tuple(math.radians(a) for a in (-45, 45, 45, -45))
FILM = ((0, 0, -2.5), (1, 0, 0), (0, 1, 0), 1.44, 0.81)
PANE = ((0, -0.5, -1.0), (1, 0, 0), (0, 1, 0), 0.9, 0.4)
W = 256


class SkyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.dev, cls.ctx = R.offscreen()
        except (OSError, AttributeError) as e:
            raise unittest.SkipTest(f"no Direct3D 11: {e}")
        cls.art = R.SkyRenderer(cls.dev, cls.ctx, R.RGBA8_SRGB)
        cls.addClassCleanup(cls.art.close)

    def view(self, yaw=0.0, pitch=0.0, W=W, **k):
        t = R.target_texture(self.dev, W, W)
        cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
        self.art.draw(t, W, W, FOV, (0, 0, 0), ((cy, 0, -sy), (sy * sp, cp, cy * sp), (sy * cp, -sp, cy * cp)), **k)
        out = R.read_back(self.dev, self.ctx, t, W, W).astype(int)
        R._release(t)
        self.art.forget_targets()
        return out

    def test_backgrounds_are_dark_all_round_and_whole(self):
        q = math.pi / 2
        for name in R.SKIES:
            self.art.set_sky(name)
            views = [self.view(yaw=i * q) for i in range(4)] + [self.view(pitch=q), self.view(pitch=-q)]
            with self.subTest(name):
                self.assertTrue(all((v[..., 3] == 255).all() for v in views))
                self.assertLess(np.mean([v[..., :3].mean() for v in views]), 40)          # dark (of 255)
                self.assertLess(views[0][..., :3].mean(), 40)                              # ... and behind the film
                self.assertGreater(max(v[..., :3].max() for v in views), 70)              # with light in it
                for i in range(4):                       # each view's edge is the next one's
                    # (yaw turns left: the left edge of one is the right edge of the next)
                    a, b = views[i][:, 0, :3], views[(i + 1) % 4][:, -1, :3]
                    self.assertLess(np.abs(a - b).mean(), 4, f"seam at view {i}")

    def test_the_film_shows_through(self):
        self.art.set_sky("violet-tide")
        v = self.view(film=FILM)
        self.assertEqual(v[W // 2, W // 2, 3], 0)
        self.assertEqual(v[4, 4, 3], 255)

    def test_the_aiming_dot(self):
        self.art.set_sky(None)
        W = 1024                                       # (about a headset's pixels: the dot is small)
        v = self.view(W=W, film=FILM, dots=[(0.5, 0.2, 1, 0), (-0.5, -0.2, 1, 1)])
        px = lambda x, y: v[int(round(W / 2 * (1 - y / 2.5))), int(round(W / 2 * (1 + x / 2.5)))]
        self.assertGreater(px(0.5, 0.2)[:3].min(), 120)                       # white, where the hand points
        self.assertGreater(int(px(-0.5, -0.2)[2]), int(px(-0.5, -0.2)[0]) + 60)     # blue as it is pressed
        self.assertEqual(px(0, 0)[3], 0)
        self.assertEqual(px(0.5, -0.2)[3], 0)
        self.assertEqual(self.view(W=W, film=FILM)[W // 2 - 150:W // 2 + 150, W // 2 - 250:W // 2 + 250, 3].max(), 0)

    def test_black_is_clear_and_the_pane_see_through(self):
        self.art.set_sky(None)
        self.assertEqual(self.view()[..., 3].max(), 0)
        v = self.view(film=FILM, pane=PANE)
        y = int(W * 0.75)
        self.assertTrue(100 < v[y, W // 2, 3] < 235, v[y, W // 2])      # its middle: tinted, not solid
        self.assertEqual(v[4, 4, 3], 0)

    def test_the_controls_picture_keeps_its_alpha(self):
        img = np.zeros((32, 32, 4), np.uint8)
        img[:, :16] = (200, 100, 50, 255)
        img[:, 16:] = (50, 25, 12, 64)                   # the same colour, a quarter there (premultiplied)
        t = R.target_texture(self.dev, 32, 32)
        self.art.picture(t, 32, 32, img)
        out = R.read_back(self.dev, self.ctx, t, 32, 32).astype(int)
        R._release(t)
        self.art.forget_targets()
        self.assertLessEqual(np.abs(out[16, 8] - (200, 100, 50, 255)).max(), 1)
        self.assertAlmostEqual(out[16, 24, 3], 64, delta=1)
        lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
        self.assertAlmostEqual(lin(out[16, 24, 0] / 255), lin(199 / 255) * 64 / 255, delta=0.01)


if __name__ == "__main__":
    unittest.main()
