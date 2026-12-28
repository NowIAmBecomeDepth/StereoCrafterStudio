"""joins.py: the step where two of H3's windows meet is found and spread; a clip without one is left alone.
python -m unittest studio.tests.test_h3_joins"""
import os, subprocess, tempfile, unittest
import numpy as np
import studio.tests  # noqa: F401  -- the data redirect first: tests never touch the user's data
from studio.stages.h3 import joins as J

W, H, N, JOIN = 320, 192, 90, 45


def made(step: float):
    """A panning textured picture and its depth; from JOIN on, near is `step` nearer and far `step` / 2 farther."""
    rng = np.random.default_rng(3)
    import cv2
    big = cv2.GaussianBlur(rng.integers(0, 255, (H, W + N, 1), np.uint8), (0, 0), 1.6)
    big = cv2.normalize(big, None, 0, 255, cv2.NORM_MINMAX).reshape(H, W + N)
    lvl = np.repeat(np.linspace(0.1, 0.9, 6), 32)[:, None] * np.ones((1, W + N))
    pic = np.stack([big[:, f:f + W] for f in range(N)])
    dep = np.stack([lvl[:, f:f + W] for f in range(N)])
    dep[JOIN:] += (np.interp(dep[JOIN:], [0.1, 0.9], [-step / 2, step]))
    return pic, (dep * 65535 + 0.5).astype("<u2")


class Joins(unittest.TestCase):
    def run_on(self, step, joins, last=N):
        with tempfile.TemporaryDirectory() as d:
            pic, dep = (x[:last] for x in made(step))
            p, r = os.path.join(d, "p.mkv"), os.path.join(d, "r.mkv")
            for path, a, pf in ((p, pic, "gray"), (r, dep, "gray16le")):
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", pf, "-s", f"{W}x{H}", "-r",
                                "24000/1001", "-i", "-", "-c:v", "ffv1", path], input=a.tobytes(), check=True)
            e = J.even_out(r, p, last, W, H, joins)
        out = e.apply(J.upload(dep.tobytes(), H, W, J.device()), 0).cpu().numpy().astype(np.uint16)
        lo, hi = e.ranges()                                          # worked out from the uncorrected frames' own
        self.assertTrue(np.allclose(lo, out.reshape(len(out), -1).min(1) / 65535, atol=1e-6)
                        and np.allclose(hi, out.reshape(len(out), -1).max(1) / 65535, atol=1e-6))
        return dep, out, e

    def test_step_is_spread(self):
        dep, out, e = self.run_on(0.03, [JOIN])
        self.assertEqual(e.missed, [])
        jump = lambda v: np.abs(np.diff(v.astype(float).reshape(N, -1)[:, ::7], axis=0)).max() / 65535
        self.assertGreater(jump(dep), 0.029)
        self.assertLess(jump(out), 0.004)
        self.assertLess(np.abs(out[0].astype(int) - dep[0]).max(), 70)       # the ends stay as drawn
        self.assertLess(np.abs(out[-1].astype(int) - dep[-1]).max(), 70)

    def test_nothing_to_do(self):
        dep, out, e = self.run_on(0.03, [])
        self.assertTrue((dep == out).all() and not e.steps)
        dep, out, e = self.run_on(0.0, [JOIN])
        self.assertLess(np.abs(out.astype(int) - dep).max(), 70)

    def test_big_change_is_the_shot(self):
        dep, out, e = self.run_on(0.2, [JOIN])
        near = dep[0] > 0.89 * 65535                                 # 0.2 nearer: something came close, not a join
        self.assertTrue((dep[:, near] == out[:, near]).all())

    def test_join_near_the_end(self):
        dep, out, e = self.run_on(0.03, [JOIN], last=JOIN + 5)
        self.assertLess(np.abs(np.diff(out.astype(float).reshape(len(out), -1)[:, ::7], axis=0)).max() / 65535, 0.006)

    def test_many_joins(self):
        """A whole episode's joins: ffmpeg 8.0.2+ takes no select= of more than 100 (a tester's, 2026-12-24)."""
        w, h, n = 96, 64, 130 * 16
        with tempfile.TemporaryDirectory() as d:
            p, r = os.path.join(d, "p.mkv"), os.path.join(d, "r.mkv")
            for path, pf in ((p, "gray"), (r, "gray16le")):
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r=24", "-frames:v", str(n),
                                "-pix_fmt", pf, "-c:v", "ffv1", path], check=True)
            joins = list(range(20, n - 20, 16))
            self.assertGreater(len(joins), 120)
            seen = []
            real, J.measure = J.measure, lambda depth, grey, j, a, b: seen.append((j, float(grey(j).mean()), float(depth(j).mean())))
            try:
                e = J.even_out(r, p, n, w, h, joins)
            finally:
                J.measure = real
            self.assertEqual([s[0] for s in seen], joins)
            self.assertEqual(len(e.codes), n)
            for j, g, dep in seen[::9]:                 # the picture handed over is that very frame's
                raw = subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-vf", f"trim=start_frame={j}:end_frame={j + 1}", "-frames:v",
                                      "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True).stdout
                self.assertAlmostEqual(g, np.frombuffer(raw, np.uint8).mean(), delta=0.05)

    def test_says_why(self):
        with tempfile.TemporaryDirectory() as d:
            r, bad = os.path.join(d, "r.mkv"), os.path.join(d, "bad.mov")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=96x64:r=24", "-frames:v", "90", "-pix_fmt",
                            "gray16le", "-c:v", "ffv1", r], check=True)
            open(bad, "wb").write(b"not a film")
            with self.assertRaisesRegex(RuntimeError, r"frame 0 of the clip could not be read \(ffmpeg: .*Invalid data"):
                J.even_out(r, bad, 90, 96, 64, [45])

    def test_starts(self):
        self.assertEqual(J.starts([True] * 240, 3, 124, 12), [124, 209])
        self.assertEqual(J.starts([True] * 100, 1, 124, 12), [])
        self.assertEqual(J.starts([True, False] * 120, 2, 124, 12), [62])


if __name__ == "__main__":
    unittest.main()
