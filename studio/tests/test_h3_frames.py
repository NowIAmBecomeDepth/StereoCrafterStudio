"""H3's worker maps every stored frame of a clip once, also of one cut without re-encoding, whose times have gaps.
python -m unittest studio.tests.test_h3_frames   (needs H3 set up: it reads clips with Rowan's own video_io.py)"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import torch  # noqa: F401  -- before Decord

import studio.tests  # noqa: F401  -- the data redirect first: tests never touch the user's data

REPO = Path(__file__).resolve().parents[2]
PACK_IO = REPO / "weights" / "H3Depth" / "custom_nodes" / "h3_depth_tools" / "video_io.py"
W, H = 320, 64


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    before = list(sys.path)
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path[:] = before
    return mod


def numbered(folder: str) -> str:
    """A 10-bit clip cut from the middle of a longer one by stream copy, each frame's number in ten black / white blocks,
    its sound longer than its picture (so its length says too many frames)."""
    whole, cut = os.path.join(folder, "whole.mkv"), os.path.join(folder, "cut.mkv")
    frames = np.full((150, H, W), 60, np.uint8)
    for i in range(len(frames)):
        for b in range(10):
            frames[i, 8:56, b * 32 + 4:b * 32 + 28] = 235 if (i >> b) & 1 else 16
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", "24000/1001",
                    "-i", "-", "-f", "lavfi", "-t", "8", "-i", "anullsrc=r=48000", "-pix_fmt", "yuv420p10le", "-c:v", "libx265",
                    "-crf", "12", "-x265-params", "log-level=error:keyint=48:bframes=4:open-gop=1", "-c:a", "aac", whole],
                   input=frames.tobytes(), check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "2.0", "-i", whole, "-t", "2.7", "-c", "copy", cut], check=True)
    return cut


def numbers(frames):
    return [sum(1 << b for b in range(10) if f[20:44, b * 32 + 10:b * 32 + 22].mean() > 125) for f in frames]


@unittest.skipUnless(PACK_IO.is_file(), "H3 is not set up here")
class FramesTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"H3DEPTH_DIR": str(REPO / "weights" / "H3Depth")})
        env.start()
        self.addCleanup(env.stop)
        self.worker = load("h3_worker_test", REPO / "studio" / "stages" / "h3" / "h3_worker.py")
        self.io = load("h3_pack_io_test", PACK_IO)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)      # Decord holds its clip
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.clip = numbered(self.dir)

    def run_worker(self, limit):
        """one_clip() with a model that only reads the clip as the pack does: the frame numbers it was given."""
        seen = []

        class PackedReader:
            keep = [True]

            def __init__(self, reader, *a):
                self.reader = reader

        long_video = types.SimpleNamespace(PackedReader=PackedReader)

        def run_depth(_pipe, src, *a, **kw):
            r = long_video.PackedReader(self.io.FrameReader(src["path"], W, H, start=src["start"], duration=src["duration"]))
            seen.extend(numbers(f[..., 0] for f in r.reader))
            r.reader.close()
            open(a[4], "wb").close()
            return {"frames": len(seen), "width": W, "height": H, "windows": 1, "seconds": 0, "timing": {}, "packing": {}}
        long_video.run_depth = run_depth
        args = types.SimpleNamespace(long_side=W, window=1, context=0, seed=0, handover=0, packing="auto", sensitivity=1.0)
        said = {}
        with mock.patch.object(self.worker, "say", lambda event, **kw: said.update(kw, event=event)), \
                mock.patch.object(self.worker, "by_path", lambda name: types.SimpleNamespace(starts=lambda *a: [])), \
                mock.patch("torch.cuda.max_memory_allocated", lambda *a: 0):
            self.worker.one_clip((long_video, self.io, None), None, args, self.clip, os.path.join(self.dir, "out.mkv"), limit)
        self.assertEqual(said["event"], "done")
        self.assertIs(self.io.subprocess, subprocess)       # the pack's module is as it was
        return seen

    def test_the_map_has_the_clips_frames_in_order(self):
        from decord import VideoReader, cpu
        from core.depthedit.depth_io import probe
        read = VideoReader(self.clip, ctx=cpu(0))
        want = numbers(read.get_batch(range(len(read))).asnumpy()[..., 0])      # as Splatting reads it
        n = probe(self.clip).num_frames                                         # as Studio counts it for the worker
        self.assertEqual(n, len(want))
        self.assertGreater(abs(self.io.probe(self.clip)["frames"] - n), 0, "the clip doesn't fool the pack's own count")
        self.assertEqual(self.run_worker(n), want)
        self.assertEqual(self.run_worker(20), want[:20])                        # Process Length


if __name__ == "__main__":
    unittest.main()
