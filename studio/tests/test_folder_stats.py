"""The path boxes' folder info (user, 2026-12-03: "do clip count, progress, size on disk/free space on drive";
studio/folder_stats.py): clips counted and sized, finished/ apart, Splatting's hires/ + lowres/ looked into,
an output's clips matched to its input's by name less the stages' suffixes. Temp folders only."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from PySide6.QtCore import QCoreApplication, QEventLoop  # noqa: E402
from studio import folder_stats as F  # noqa: E402


def _write(path: Path, size: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * size)


class ClipBaseTest(unittest.TestCase):
    def test_the_stages_suffixes_come_off(self):
        for name, base in (("Shot 12.mp4", "shot 12"), ("Shot 12_depth.mp4", "shot 12"),
                           ("Shot 12_splatted2.mp4", "shot 12"), ("Shot 12_splatted2DF.mkv", "shot 12"),
                           ("Shot 12_splatted4.mp4", "shot 12"), ("Shot 12_inpainted_sbs.mp4", "shot 12"),
                           ("Shot 12_merged_full_sbs.mp4", "shot 12"), ("SPIDERBITE ORIGIN00014313.mp4",
                                                                       "spiderbite origin00014313")):
            self.assertEqual(F.clip_base(name), base, name)

    def test_a_word_that_only_starts_like_a_suffix_stays(self):
        self.assertEqual(F.clip_base("depth_of_field_test.mp4"), "depth_of_field_test")
        self.assertEqual(F.clip_base("clip_depthy.mp4"), "clip_depthy")


class ScanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_clips_size_and_finished(self):
        src = self.tmp / "src"
        _write(src / "a.mp4", 1000); _write(src / "b.mkv", 3000); _write(src / "notes.txt", 50)
        _write(src / "finished" / "c.mp4", 10)
        s = F.scan(str(src))
        self.assertEqual((s["count"], s["bytes"], s["finished"]), (2, 4000, 1))
        self.assertEqual(s["bases"], {"a", "b"})
        self.assertEqual(s["finishedBases"], {"c"})
        self.assertGreaterEqual(s["free"], 0)

    def test_hires_and_lowres_looked_into_when_nothing_is_on_top(self):
        out = self.tmp / "out"
        _write(out / "hires" / "a_splatted2.mp4", 100); _write(out / "lowres" / "a_splatted2.mp4", 50)
        _write(out / "lowres" / "b_splatted2.mp4", 50); _write(out / "finished" / "z.mp4", 5)
        s = F.scan(str(out))
        self.assertEqual((s["count"], s["bytes"]), (3, 200))
        self.assertEqual(s["bases"], {"a", "b"})

    def test_no_folder(self):
        self.assertIsNone(F.scan(str(self.tmp / "missing")))
        self.assertIsNone(F.scan(""))


class FolderStatsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def pump(self, fs, until, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end and not until():
            QCoreApplication.processEvents(QEventLoop.AllEvents, 20)
            time.sleep(0.01)

    def test_done_of_the_input_finished_counted_too(self):
        tmp = Path(tempfile.mkdtemp())
        src, out = tmp / "src", tmp / "out"
        for n in ("a", "b", "c"):
            _write(src / f"{n}.mp4", 10)
        _write(src / "finished" / "d.mp4", 10)                 # Resume moved it: still one of the input's
        _write(out / "a_depth.mp4", 7); _write(out / "d_depth.mp4", 7); _write(out / "x_depth.mp4", 7)
        fs = F.FolderStats()
        self.assertEqual(fs.info(str(out), str(src)), {}, "nothing before the scan lands")
        self.pump(fs, lambda: "of" in fs.info(str(out), str(src)))
        i = fs.info(str(out), str(src))
        self.assertEqual((i["done"], i["of"], i["count"]), (2, 4, 3))
        self.assertEqual(fs.info(str(src), "")["finished"], 1)
        self.assertTrue(i["size"] and i["free"])

    def test_poke_rescans_only_when_stale(self):
        calls = []

        def counting(path):
            calls.append(path)
            return F.scan(path)
        tmp = Path(tempfile.mkdtemp()); _write(tmp / "a.mp4", 1)
        fs = F.FolderStats(scan_fn=counting)
        fs.info(str(tmp), "")
        self.pump(fs, lambda: fs.info(str(tmp), "").get("count") == 1)
        fs.poke(str(tmp)); self.pump(fs, lambda: False, 0.2)
        self.assertEqual(len(calls), 1, "a fresh scan is not redone")
        old = F.STALE_S
        try:
            F.STALE_S = 0.0
            _write(tmp / "b.mp4", 1)
            fs.poke(str(tmp))
            self.pump(fs, lambda: fs.info(str(tmp), "").get("count") == 2)
        finally:
            F.STALE_S = old
        self.assertEqual(fs.info(str(tmp), "")["count"], 2)


if __name__ == "__main__":
    unittest.main()
