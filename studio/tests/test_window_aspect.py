"""Auto Convert's setup page keeps the window 16:9 and resizes it only by the corners (user, 2026-11-16):
studio/platform_win.py's aspect_rect (WM_SIZING) and WindowFrame.hit_test with a shape kept. No window: a
stand-in with a width and a height."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio import platform_win as W  # noqa: E402

A = 16 / 9


class AspectRectTest(unittest.TestCase):
    def test_each_corner_moves_its_own_and_keeps_the_shape(self):
        rect = (100, 100, 1700, 1000)                    # dragged to 1600 x 900... wide: height follows
        for edge, fixed in ((W._WMSZ_BOTTOMRIGHT, ("left", "top")), (W._WMSZ_TOPLEFT, ("right", "bottom")),
                            (W._WMSZ_TOPRIGHT, ("left", "bottom")), (W._WMSZ_BOTTOMLEFT, ("right", "top"))):
            l, t, r, b = W.aspect_rect(edge, (100, 100, 1700, 1200), A)
            self.assertAlmostEqual((r - l) / (b - t), A, places=2)
            self.assertEqual(r - l, 1600)                 # the width leads
            got = {"left": l, "top": t, "right": r, "bottom": b}
            want = {"left": 100, "top": 100, "right": 1700, "bottom": 1200}
            for side in fixed:
                self.assertEqual(got[side], want[side], (edge, side))
        self.assertEqual(W.aspect_rect(W._WMSZ_BOTTOMRIGHT, rect, A), (100, 100, 1700, 1000))

    def test_never_under_the_minimum(self):
        l, t, r, b = W.aspect_rect(W._WMSZ_BOTTOMRIGHT, (0, 0, 400, 300), A, min_w=1150, min_h=800)
        self.assertEqual(b - t, 800)                      # the minimum height wins...
        self.assertEqual(r - l, round(800 * A))           # ...and the width follows the shape
        l, t, r, b = W.aspect_rect(W._WMSZ_BOTTOMRIGHT, (0, 0, 400, 300), A, min_w=1600, min_h=100)
        self.assertEqual((r - l, b - t), (1600, 900))


class _Win:
    def __init__(self, w, h):
        self._w, self._h = w, h

    def width(self):
        return self._w

    def height(self):
        return self._h


class HitTestTest(unittest.TestCase):
    def frame(self, aspect):
        f = W.WindowFrame()
        f._window = _Win(1600, 900)
        f.setAspect(aspect)
        return f

    def test_edges_resize_any_size_without_a_shape(self):
        f = self.frame(0)
        self.assertEqual(f.hit_test(2, 450, False), W._HTLEFT)
        self.assertEqual(f.hit_test(800, 898, False), W._HTBOTTOM)
        self.assertEqual(f.hit_test(2, 2, False), W._HTTOPLEFT)

    def test_with_a_shape_only_the_corners(self):
        f = self.frame(A)
        self.assertEqual(f.hit_test(2, 450, False), W._HTCLIENT)         # the left edge: no resize
        self.assertEqual(f.hit_test(800, 898, False), W._HTCLIENT)       # the bottom edge: no resize
        self.assertEqual(f.hit_test(800, 2, False), W._HTCLIENT)
        self.assertEqual(f.hit_test(2, 2, False), W._HTTOPLEFT)
        self.assertEqual(f.hit_test(14, 2, False), W._HTTOPLEFT)         # the grip reaches along the edge
        self.assertEqual(f.hit_test(1598, 886, False), W._HTBOTTOMRIGHT)
        self.assertEqual(f.hit_test(2, 885, False), W._HTBOTTOMLEFT)
        self.assertEqual(f.hit_test(1590, 2, False), W._HTTOPRIGHT)
        self.assertEqual(f.hit_test(10, 10, False), W._HTCLIENT)         # inside, not on an edge
        f.setAspect(0)
        self.assertEqual(f.hit_test(2, 450, False), W._HTLEFT)           # Studio mode: any size again


if __name__ == "__main__":
    unittest.main()
