"""Splatting's Rain: Wide drops (user, 2026-12-11 -- ch.28 Super Hero Stalker 00116158 / 00116261 /
00116554: "none of my options can account for large blurred ones along with thin streaks so the big
ones get broken up"). A blurred drop near the lens is a soft streak wider than every scenario's
top-hat: Soft cut its middle away and only grain specks along it passed. With Wide drops on, a
second pass at quarter size takes it whole, the thin streaks staying as they were. Synthetic frames,
no footage."""
import unittest

import cv2
import numpy as np

import studio.tests  # noqa: F401  -- the data redirect first: tests never touch the user's data
from core.splatting.rain import RainExtractor, RainSettings

H, W = 540, 960                      # scale 0.5: the wide drop is 40 px at 1920


def _frames(n=9, t=4):
    """A dark grainy scene; frame t has a wide blurred streak (x 300) and thin streaks (x 600-900)."""
    rng = np.random.default_rng(7)
    out = []
    for k in range(n):
        f = np.full((H, W), 25.0, np.float32) + rng.normal(0, 2.0, (H, W)).astype(np.float32)
        if k == t:
            wide = np.zeros((H, W), np.float32)
            cv2.line(wide, (300, 120), (300, 380), 1.0, 14)
            f += 14 * cv2.GaussianBlur(wide, (0, 0), 4)
            for x in range(620, 900, 40):
                cv2.line(f, (x, 100), (x, 160), 60.0, 1, cv2.LINE_AA)
        out.append(np.repeat(np.clip(f, 0, 255).astype(np.uint8)[..., None], 3, -1))
    return np.stack(out)


def _rain(wide):
    ex = RainExtractor(RainSettings.from_values(mode="static", preset="soft", wide=wide), W, device="cpu")
    rain, length = ex.extract_lengths(_frames(), [4])[0]
    return rain.mean(-1), length


class WideDrops(unittest.TestCase):

    def test_taken_whole(self):
        core = (slice(150, 350), slice(296, 305))           # the wide drop's middle
        off, _ = _rain(False)
        on, length = _rain(True)
        self.assertLess((off[core] > 0).mean(), 0.5, "off: the wide drop comes out in pieces")
        self.assertGreater((on[core] > 0).mean(), 0.95, "on: the whole drop")
        self.assertTrue((length[core] > 0).all(), "...every pixel of it in a piece (its layer)")

    def test_thin_streaks_and_empty_ground_stay(self):
        off, _ = _rain(False)
        on, _ = _rain(True)
        thin = (slice(90, 170), slice(600, 920))
        self.assertGreater(on[thin].sum(), 0.95 * off[thin].sum(), "the thin streaks as they were")
        empty = np.ones((H, W), bool)                       # all but the drops
        empty[60:450, 250:350] = False
        empty[60:200, 580:940] = False
        self.assertLessEqual((on[empty] > 0).sum(), (off[empty] > 0).sum() + 50, "no more grain taken")

    def test_defaults(self):
        self.assertFalse(RainSettings.from_values().wide)
        self.assertTrue(RainSettings.from_values(wide=True).wide)
        self.assertFalse(RainSettings.from_values(wide="False").wide)


class Plumbing(unittest.TestCase):

    def test_setting_reaches_the_render(self):
        from studio.legacy import install
        install()
        from studio.stages.splatting import settings as S
        from studio.stages.splatting.preview import CLIP_DIALS
        from core.splatting.batch_processing import ProcessingSettings
        from core.common.sidecar_manager import SidecarConfigManager
        self.assertIs(S.DEFAULTS["rain_wide"], False)
        self.assertIs(ProcessingSettings.rain_wide, False)
        self.assertIn("rain_wide", SidecarConfigManager.KEEP_GUI_WHEN_MISSING)
        self.assertIn("rain_wide", CLIP_DIALS)


if __name__ == "__main__":
    unittest.main()
