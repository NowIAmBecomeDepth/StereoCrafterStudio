"""The Splatting and Merging previews read colour as the renders do (user, 2026-12-12: "make the
preview read and show 10 bit like the render", "for merging too").

The renders read a 10-bit clip through FFmpeg at 16 bits (video_io.open_rgb_reader /
read_video_frames high_bit_source, 2026-10-27); the previews still took Decord's 8-bit RGB,
about 1.5 levels darker. A 10-bit grey ramp rising 1 code every 8 px must reach the preview
in 1-code steps (0.25 on the 0..255 scale) at the render's level; Merging's render reads an
8-bit clip through FFmpeg too, so its preview does; Splatting's 8-bit read is unchanged.

    python -m unittest studio.tests.test_preview_10bit
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "studio" / "tests" / "checks"))
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data

class PreviewReadsLikeTheRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import torch  # noqa: F401  -- before decord (load-bearing on Windows)
        from studio.legacy import install
        install()
        import _fixtures
        src = _fixtures.path("ramp10") / "src"          # read only: nothing here writes beside a clip
        cls.ten, cls.eight = str(src / "ramp10.mp4"), str(src / "ramp8.mp4")

    def _read(self, engine, path, frame, key="source_video"):
        """The preview's reader for `path`, as the engine's loader makes it: a Decord reader through
        PreviewerCore._fast_reader (Merging's previewer has colour_by_ffmpeg set, as preview.py does)."""
        from decord import VideoReader, cpu
        from studio.stages.splatting import fast_decode
        if engine == "merging":
            from studio.stages.merging import preview_engine as PE
        else:
            from studio.stages.splatting import preview_engine as PE
        fake = SimpleNamespace(frame_cache=fast_decode.FrameCache(), _fast_streams=[],
                               colour_by_ffmpeg=engine == "merging")
        reader = PE.PreviewerCore._fast_reader(fake, key, path, VideoReader(path, ctx=cpu(0)))
        try:
            return reader.get_batch([frame]).asnumpy()[0]
        finally:
            reader.close()

    @staticmethod
    def _render(path, frame):
        from core.common.video_io import open_rgb_reader
        r = open_rgb_reader(path)
        try:
            return r.get_batch(list(range(frame + 1))).asnumpy()[frame].astype(np.float64)  # from 0: no seek
        finally:
            r.close()

    def _steps(self, f):
        row = f[32, 8:-8, 1].astype(np.float64)                 # green: luma's largest share
        return np.unique(np.round(np.abs(np.diff(row)), 2))

    def test_a_10_bit_clip_keeps_its_10_bits_and_the_renders_level(self):
        for engine in ("splatting", "merging"):
            with self.subTest(engine=engine):
                f = self._read(engine, self.ten, 3)
                self.assertLessEqual(self._steps(f).max(), 0.35, f"steps {self._steps(f)}: an 8-bit read")
                d = f.astype(np.float64) - self._render(self.ten, 3)
                self.assertLess(abs(d.mean()), 0.05, f"level {d.mean():+.3f} off the render's")
                self.assertLess(np.abs(d).max(), 0.05, "not the render's frame 3")

    def test_merging_reads_an_8_bit_clip_as_its_render_does(self):
        f = self._read("merging", self.eight, 2)
        np.testing.assert_array_equal(f.astype(np.float64), self._render(self.eight, 2))

    def test_splatting_reads_an_8_bit_clip_as_before(self):
        from decord import VideoReader, cpu
        f = self._read("splatting", self.eight, 2)
        self.assertEqual(f.dtype, np.uint8)
        np.testing.assert_array_equal(f, VideoReader(self.eight, ctx=cpu(0)).get_batch([2]).asnumpy()[0])

    def test_a_depth_map_is_left_alone(self):
        from decord import VideoReader, cpu
        from studio.stages.splatting import fast_decode, preview_engine as PE
        fake = SimpleNamespace(frame_cache=fast_decode.FrameCache(), _fast_streams=[], colour_by_ffmpeg=True)
        reader = PE.PreviewerCore._fast_reader(fake, "depth_map", self.ten, VideoReader(self.ten, ctx=cpu(0)))
        self.assertEqual(reader.get_batch([0]).asnumpy().dtype, np.uint8)


if __name__ == "__main__":
    unittest.main()
