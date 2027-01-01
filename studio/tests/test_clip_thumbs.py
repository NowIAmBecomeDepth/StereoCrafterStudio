"""clip_thumbs (audit 2026-09-28, minor): a clip the batch moved to finished/
turned blank the next time its row was made -- the thumbnail was looked up at
the old path only. A synthetic clip in a temp folder; never the user's."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PySide6.QtGui import QGuiApplication  # noqa: E402

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio.clip_thumbs import ClipThumbProvider  # noqa: E402

_app = QGuiApplication.instance() or QGuiApplication(sys.argv)


class FinishedClipTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.clip = self.dir / "clip.mp4"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=size=160x90:rate=24:duration=1", "-pix_fmt", "yuv420p", str(self.clip)],
                       check=True)

    def thumb(self, provider):
        return provider.requestImage(str(self.clip), None, None)

    def move_to_finished(self):
        (self.dir / "finished").mkdir()
        shutil.move(str(self.clip), str(self.dir / "finished" / "clip.mp4"))

    def test_a_clip_moved_to_finished_keeps_its_thumbnail(self):
        self.move_to_finished()
        self.assertGreater(self.thumb(ClipThumbProvider()).height(), 1, "blank for a clip in finished/")

    def test_a_row_remade_after_the_move_keeps_the_picture_it_had(self):
        provider = ClipThumbProvider()
        before = self.thumb(provider)
        self.assertGreater(before.height(), 1)
        os.remove(self.clip)                       # gone altogether (not in finished/ either)
        self.assertEqual(self.thumb(provider).size(), before.size(), "the thumbnail it had went blank")


class KeptStillTests(FinishedClipTests):
    """user, 2026-12-31: "my clip lists seem really slow to load" -- stills through ffmpeg, kept on disk, the next rows
    read ahead; a clip's header read once for every list."""

    def setUp(self):
        super().setUp()
        import studio.settings_store as ss
        from studio import clip_facts, clip_thumbs
        clip_thumbs._gpu_fails = 0
        self.T, self.F, was, busy = clip_thumbs, clip_facts, ss.CONFIG_DIR, clip_thumbs.busy
        ss.CONFIG_DIR = self.dir / "config"

        def back():
            ss.CONFIG_DIR, clip_thumbs.busy = was, busy
        self.addCleanup(back)

    def count(self, module, name):
        """`module.name`, its calls counted, for this test."""
        real, calls = getattr(module, name), []

        def counted(*a, **k):
            calls.append(a)
            return real(*a, **k)
        setattr(module, name, counted)
        self.addCleanup(setattr, module, name, real)
        return calls

    def test_a_kept_still_is_not_made_again_even_from_finished(self):
        ff, cv = self.count(self.T, "_grab_ffmpeg"), self.count(self.T, "_grab_cv2")
        self.assertEqual(self.thumb(ClipThumbProvider()).height(), 72)
        self.assertEqual((len(ff), len(cv)), (1, 0))
        self.move_to_finished()
        self.assertEqual(self.thumb(ClipThumbProvider()).height(), 72)      # a new start of Studio
        self.assertEqual((len(ff), len(cv)), (1, 0))

    def test_a_clip_written_again_gets_a_new_still(self):
        ff = self.count(self.T, "_grab_ffmpeg")
        self.thumb(ClipThumbProvider())
        os.utime(self.clip, (1, 1))
        self.thumb(ClipThumbProvider())
        self.assertEqual(len(ff), 2)

    def test_opencv_when_ffmpeg_gives_nothing(self):
        self.T._grab_ffmpeg, real = (lambda *a: None), self.T._grab_ffmpeg
        self.addCleanup(setattr, self.T, "_grab_ffmpeg", real)
        self.assertEqual(self.thumb(ClipThumbProvider()).height(), 72)

    def test_the_next_rows_are_read_ahead_but_not_during_a_job(self):
        clips = [str(self.clip)]
        for i in range(4):
            clips.append(shutil.copy(self.clip, self.dir / f"clip{i}.mp4"))
        self.T.note_order(clips)
        for running, want in ((True, 1), (False, 5)):
            self.T.busy = lambda: running
            p = ClipThumbProvider()
            self.thumb(p)
            for f in list(p._ahead.values()):
                f.result(30)
            self.assertEqual(len(p._cache), want)

    def test_no_graphics_card_during_a_job(self):
        seen, real = [], subprocess.run
        self.T.subprocess.run = lambda cmd, **k: (seen.append(cmd), real(cmd, **k))[1]
        self.addCleanup(setattr, self.T.subprocess, "run", real)
        self.T._GPU_CODECS, codecs = {"fmp4", "mp4v", "h264", "avc1"}, self.T._GPU_CODECS
        self.addCleanup(setattr, self.T, "_GPU_CODECS", codecs)
        for running in (True, False):
            self.T.busy = lambda: running
            self.T._grab_ffmpeg(str(self.clip), 72, "whole")
        self.assertEqual(["cuda" in c for c in seen][:2], [False, True])

    def test_without_a_graphics_card_ffmpeg_reads_it_on_the_processor(self):
        real, seen = subprocess.run, []

        def run(cmd, **k):
            seen.append("cuda" in cmd)
            return subprocess.CompletedProcess(cmd, 1, b"", b"") if seen[-1] else real(cmd, **k)
        self.T.subprocess.run = run
        self.addCleanup(setattr, self.T.subprocess, "run", real)
        self.T._GPU_CODECS, codecs = {"fmp4", "mp4v", "h264", "avc1"}, self.T._GPU_CODECS
        self.addCleanup(setattr, self.T, "_GPU_CODECS", codecs)
        for _ in range(4):
            self.assertIsNotNone(self.T._grab_ffmpeg(str(self.clip), 72, "whole"))
        self.assertEqual(seen, [True, False] * 3 + [False])

    def test_a_header_is_read_once_for_every_list_and_kept(self):
        opened = self.count(self.F, "_open")
        self.assertEqual(self.F.read(str(self.clip))[:3], (24, 160, 90))
        self.F.read(str(self.clip))
        self.F.save()
        self.F._known.clear()
        self.F._loaded_from = None                  # a new start
        self.move_to_finished()
        self.assertEqual(self.F.read(str(self.dir / "finished" / "clip.mp4"))[:3], (24, 160, 90))
        self.assertEqual(len(opened), 1)


#: a panel's colour (BGR) by its place in the grid; the holes panel (bottom right) green, the rest not
_PANEL = {(0, 0): (255, 0, 0), (1, 0): (0, 0, 255), (0, 1): (255, 255, 255), (1, 1): (0, 200, 0)}


class SplatHolesPanelTests(unittest.TestCase):
    """user, 2026-12-10: "make the splat thumbnails always show the real frames with splat holes section": a
    splat's still is its warped frame with the holes -- the bottom-right panel in every layout."""
    PW, PH = 160, 96

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def clip(self, name, across, down):
        import cv2
        import numpy as np
        frame = np.zeros((self.PH * down, self.PW * across, 3), np.uint8)
        for (cx, cy), bgr in _PANEL.items():
            if cx < across and cy < down:
                frame[cy * self.PH:(cy + 1) * self.PH, cx * self.PW:(cx + 1) * self.PW] = bgr
        if down == 1:                                # a side-by-side: [mask | warp] -- the warp green
            frame[:, :self.PW] = (255, 255, 255)
            frame[:, self.PW:] = _PANEL[(1, 1)]
        path = self.dir / name
        w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24, (frame.shape[1], frame.shape[0]))
        for _ in range(6):
            w.write(frame)
        w.release()
        return path

    def check_green_panel(self, image):
        self.assertAlmostEqual(image.width() / image.height(), self.PW / self.PH, delta=0.05)
        for x, y in ((2, 2), (image.width() - 3, image.height() - 3), (image.width() // 2, image.height() // 2)):
            c = image.pixelColor(x, y)
            self.assertTrue(c.green() > 150 and c.red() < 60 and c.blue() < 60, (x, y, c.getRgb()))

    def test_every_layout_shows_its_holes_panel(self):
        for name, across, down in (("a_640_splatted2.mp4", 2, 1), ("b_640_splatted2F.mp4", 2, 1),
                                   ("c_640_splatted4.mp4", 2, 2), ("d_640_splatted4F.mp4", 2, 2),
                                   ("e_640_splatted2D.mp4", 2, 2), ("f_640_splatted2DF.mp4", 2, 2)):
            with self.subTest(name=name):
                path = self.clip(name, across, down)
                p = ClipThumbProvider()
                self.check_green_panel(p.requestImage(str(path), None, None))
                self.check_green_panel(p.requestImage("h180/right/" + str(path), None, None))

    def test_a_clip_that_isn_t_a_splat_stays_whole(self):
        path = self.clip("plain.mp4", 2, 2)
        image = ClipThumbProvider().requestImage(str(path), None, None)
        self.assertAlmostEqual(image.width() / image.height(), self.PW / self.PH, delta=0.05)   # 2x2 = same shape
        c = image.pixelColor(2, 2)
        self.assertTrue(c.blue() > 150 and c.green() < 60, c.getRgb())     # its top-left (blue) panel is there

if __name__ == "__main__":
    unittest.main()
