"""The setup page's frames in 3D and their colours (studio/autoconvert/parallax.py; user, 2026-12-14): each slideshow
frame's depth PNG made once (near = white, the frame's own size), kept under the settings folder by the movie's
stamp, not made again; a frame's main colour. A fake depth model and fake frames: no GPU, no video, temp folders.

    python -m unittest studio.tests.test_autoconvert_parallax
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

import numpy as np  # noqa: E402

import studio.tests  # noqa: E402,F401  -- the data redirect first
from studio import settings_store  # noqa: E402
from studio.autoconvert import parallax as PX  # noqa: E402


class ParallaxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.was = settings_store.CONFIG_DIR
        settings_store.CONFIG_DIR = Path(self.tmp) / "config"
        self.movie = os.path.join(self.tmp, "movie.mp4")
        with open(self.movie, "wb") as f:
            f.write(b"x")
        self.calls = []

    def tearDown(self):
        settings_store.CONFIG_DIR = self.was
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def read(self, path, f, h):
        rgb = np.zeros((h, h * 2, 3), np.uint8)
        rgb[:, :h] = (200, 40, 40)                  # a red left half
        return rgb

    def depth(self, rgbs):
        self.calls.append(len(rgbs))
        out = []
        for rgb in rgbs:
            d = np.tile(np.linspace(0, 1, rgb.shape[1], dtype=np.float32), (rgb.shape[0], 1))
            out.append(d)                         # nearer to the right
        return out

    def test_made_once_near_is_white(self):
        got = PX.build(self.movie, [10, 20], depth_fn=self.depth, read_fn=self.read)
        self.assertEqual(sorted(got), [10, 20])
        import cv2
        im = cv2.imread(got[10], cv2.IMREAD_GRAYSCALE)
        self.assertEqual(im.shape, (PX.HEIGHT, PX.HEIGHT * 2))
        self.assertLess(im[:, 20].mean(), 40)
        self.assertGreater(im[:, -20].mean(), 215)
        self.assertTrue(Path(got[10]).is_relative_to(Path(self.tmp)))   # under the (redirected) settings folder
        PX.build(self.movie, [10, 20, 30], depth_fn=self.depth, read_fn=self.read)
        self.assertEqual(self.calls, [2, 1])          # only the new frame the second time
        self.assertEqual(sorted(PX.known(self.movie, [10, 20, 30, 40])), [10, 20, 30])

    def test_main_colour(self):
        c = PX.colours(self.movie, [5], read_fn=self.read)[5]
        r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
        self.assertGreater(r, 2 * max(g, b))          # the red half wins over the black
        self.assertGreaterEqual(max(r, g, b), 150)    # a glow, never dark


if __name__ == "__main__":
    unittest.main()
