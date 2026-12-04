"""Merging's outputs carry the original clip's timecode (user, 2026-11-27): Split L/R's left eye is the original
copied (its timecode kept) but the right eye was cut from a freshly encoded SBS with none, so DaVinci's stereo
pairing failed on maypetegrieve00075459 (L 00:52:24:03, R 00:00:00:00). The SBS now gets the original's
timecode, which the eyes cut from it keep.

    python -m unittest studio.tests.test_merge_timecode
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from core.common import video_io as V  # noqa: E402

TC = "00:52:24:03"


def _tc(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags=timecode:stream_tags=timecode",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
    return next((t.strip() for t in out.replace(",", "\n").splitlines() if t.strip()), None)


def _feed(proc, w, h, n=3):
    proc.stdin.write(bytes(w * h * 6) * n)
    proc.stdin.close()
    proc.wait()


class MergeTimecodeTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.src = self.d / "src.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=24000/1001:d=0.5",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-timecode", TC, str(self.src)], check=True)

    def test_the_original_timecode_is_read(self):
        self.assertEqual(V.source_timecode(str(self.src)), TC)

    def test_a_clip_without_one_gives_none(self):
        bare = self.d / "bare.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=24:d=0.2",
                        "-c:v", "libx264", str(bare)], check=True)
        self.assertIsNone(V.source_timecode(str(bare)))
        self.assertIsNone(V.source_timecode(str(self.d / "missing.mp4")))

    def test_the_dnxhr_sbs_carries_it_and_a_split_eye_keeps_it(self):
        out = self.d / "sbs.partial.mov"
        _feed(V.start_ffmpeg_pipe_process_dnxhr(512, 144, str(out), 24000 / 1001, timecode=TC), 512, 144)
        part = next(self.d.glob("sbs*.mov*"))
        sbs = self.d / "sbs.mov"
        part.replace(sbs)
        self.assertEqual(_tc(sbs), TC)
        right = self.d / "r.mov"         # Split L/R's right eye: a crop re-encode of the SBS
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(sbs), "-vf", "crop=256:144:256:0", "-c:v", "dnxhd",
                        "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p", str(right)], check=True)
        self.assertEqual(_tc(right), TC)

    def test_the_hevc_sbs_carries_it(self):
        from core.common import encoding_utils as E
        out = self.d / "sbs.partial.mp4"
        with mock.patch.object(E, "nvenc_available", lambda *a, **k: False):
            _feed(V.start_ffmpeg_pipe_process(320, 180, str(out), 24000 / 1001, timecode=TC,
                                              encoding_options={"encoder": "CPU", "codec": "H.264"}), 320, 180)
        part = next(self.d.glob("sbs*.mp4*"))
        self.assertEqual(_tc(part), TC)

    def test_no_timecode_asked_writes_none(self):
        out = self.d / "plain.mov"
        _feed(V.start_ffmpeg_pipe_process_dnxhr(512, 144, str(out), 24.0), 512, 144)
        self.assertIsNone(_tc(next(self.d.glob("plain*.mov*"))))

    def test_merging_passes_the_originals_timecode_to_both_encoders(self):
        src = (Path(__file__).resolve().parents[1] / "stages" / "merging" / "engine.py").read_text(encoding="utf-8")
        self.assertTrue("_src_tc = source_timecode(original_video_path)" in src)
        self.assertEqual(src.count("timecode=_src_tc,"), 2)


if __name__ == "__main__":
    unittest.main()
