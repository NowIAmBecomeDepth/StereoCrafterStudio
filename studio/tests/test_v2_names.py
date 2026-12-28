"""Inpainting V2's file names (user, 2026-11-25: "right now it uses inpaintingresults, lets have it just use .v2 in
the name and nothing else different from v1's naming"; "studio needs to recognize that and have indicators like in
merging to inform when its a v2 clip"). V2 writes V1's <clip>_<width>_inpainted_<kind>[F] with ".v2" before the
extension; every reader of inpainted names takes it, and Merging's row wears a V2 badge.

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_v2_names -v
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import studio.tests  # noqa: E402,F401  -- the data redirect first

from core.common import clip_names as N  # noqa: E402


class NamesTest(unittest.TestCase):
    def test_v1s_name_with_v2_before_the_extension(self):
        n = N.v2_inpainted_name
        self.assertEqual(n("first side effects00028638_1408_splatted2", "right_eye", ".mp4"),
                         "first side effects00028638_1408_inpainted_right_eye.v2.mp4")
        self.assertEqual(n("a_1408_splatted2F", "right_eye", ".mov"), "a_1408_inpainted_right_eyeF.v2.mov",
                         "a dual's F kept, as V1 keeps it")
        self.assertEqual(n("a_1408_splatted4F", "sbs", ".mp4"), "a_1408_inpainted_sbs.v2.mp4",
                         "a quad's F dropped, as V1 drops it")
        self.assertEqual(n("a_1408_splatted2D", "dual_sbs", ".mkv"), "a_1408_inpainted_dual_sbs.v2.mkv")

    def test_told_apart_from_v1s(self):
        self.assertTrue(N.is_v2_inpaint("x/a_1408_inpainted_right_eye.v2.mp4"))
        self.assertTrue(N.is_v2_inpaint("a_1408_inpainted_right_eyeF.v2.mov"))
        self.assertFalse(N.is_v2_inpaint("a_1408_inpainted_right_eye.mp4"))
        self.assertFalse(N.is_v2_inpaint("a_1408_splatted2.v2.mp4"), "only an inpainted clip")
        self.assertEqual(N.without_v2("a_1408_inpainted_right_eyeF.v2"), "a_1408_inpainted_right_eyeF")

    def test_its_still_the_clips_own_file(self):
        self.assertTrue(N.is_own_file("clip", "clip_1408_inpainted_right_eye.v2.mp4"))
        self.assertFalse(N.is_own_file("clip", "clip10_1408_inpainted_right_eye.v2.mp4"))


class ReadersTest(unittest.TestCase):
    """What looks for inpainted clips finds V2's under its new name, with its core name."""

    V2 = "first side effects00028638_1408_inpainted_right_eye.v2.mp4"

    def test_the_queue_and_send_on(self):
        from studio.clip_queue import merge_core_name
        self.assertEqual(merge_core_name(self.V2), "first side effects00028638")
        self.assertEqual(merge_core_name("a_1408_inpainted_dual_sbsF.v2.mkv"), "a")
        self.assertEqual(merge_core_name("a_1408_inpainted_right_eye.mp4"), "a", "V1's as before")

    def test_merge_preflight(self):
        from core.common import merge_preflight as P
        self.assertTrue(P._RIGHT_EYE.search(self.V2))
        self.assertTrue(P._DUAL_EYE_SBS.search("a_1408_inpainted_dual_sbs.v2.mp4"))

    def test_merging_engines_find_it_and_its_core_name(self):
        for mod in ("studio.stages.merging.engine", "studio.stages.merging.preview_engine"):
            src = open(Path(__file__).resolve().parents[2].joinpath(*mod.split(".")).with_suffix(".py"),
                       encoding="utf-8").read()
            regs = set(re.findall(r'inpaint_suffix_reg = r"([^"]+)"', src))
            self.assertTrue(regs, mod)
            for reg in regs:
                m = re.search(reg, self.V2)
                self.assertTrue(m, f"{mod}: {reg}")
                self.assertEqual(self.V2[: -len(m.group(0))], "first side effects00028638_1408", mod)
            self.assertNotIn('splitext(base_name)[0].endswith("F")', src, f"{mod}: V2's F tag sits before .v2")

    def test_grain_match_finds_its_core(self):
        src = open(Path(__file__).resolve().parents[1] / "stages" / "merging" / "grain.py", encoding="utf-8").read()
        regs = re.findall(r'r"(_inpainted_[^"]+)"', src)
        self.assertTrue(regs and all(re.search(r, self.V2) or "sbs" in r for r in regs), regs)


class BadgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_merging_rows_say_which_are_v2s(self):
        from studio.clip_queue import merge_fx
        inp = self.tmp / "inp"
        inp.mkdir()
        v1 = inp / "a_1408_inpainted_right_eye.mp4"
        v2 = inp / "b_1408_inpainted_right_eye.v2.mp4"
        for p in (v1, v2):
            p.write_bytes(b"")
        rows = merge_fx({"inpainted_folder": str(inp)}, [str(v1), str(v2)])
        self.assertEqual([len(r) for r in rows], [11, 11])
        self.assertEqual([r[10] for r in rows], [False, True], "the eleventh flag: Inpainting V2's")

    def test_the_badge_and_its_legend(self):
        root = Path(__file__).resolve().parents[1] / "qml" / "Studio"
        q = (root / "JobQueue.qml").read_text(encoding="utf-8")
        self.assertIn('{ kind: "v2", flag: 10, name: "fxV2"', q)
        self.assertIn('fxOrder.some(f => f.kind !== "sidecar" && !!fx[f.flag])', q, "it gets the badge line under the name")
        m = (root / "MergingPage.qml").read_text(encoding="utf-8")
        self.assertEqual(m.count('legendKinds: ["sidecar", "erased", "v2"]'), 2)


class PreferV2Test(unittest.TestCase):
    """user, 2026-11-25: "Prefer V2" -- a clip inpainted by V1 and by V2 is listed and merged once, from V2's."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.v2 = self.tmp / "shot_1408_inpainted_right_eye.v2.mp4"
        self.v1 = self.tmp / "shot_1920_inpainted_right_eye.mp4"        # made after V2's: newer
        self.other = self.tmp / "take_1920_inpainted_right_eye.mp4"
        for i, p in enumerate((self.v2, self.v1, self.other)):
            p.write_bytes(b"")
            os.utime(p, (1000 + i, 1000 + i))

    def test_v2s_wins_though_v1s_is_newer(self):
        from core.common.finished_chain import newest_per_core
        from core.common.merge_preflight import core_name_of
        got = newest_per_core([str(self.v1), str(self.v2), str(self.other)], core_name_of)
        self.assertEqual(got, [str(self.v2), str(self.other)])

    def test_two_v1s_still_the_newest(self):
        from core.common.finished_chain import newest_per_core
        from core.common.merge_preflight import core_name_of
        old = self.tmp / "take_1184_inpainted_right_eye.mp4"
        old.write_bytes(b"")
        os.utime(old, (10, 10))
        self.assertEqual(newest_per_core([str(old), str(self.other)], core_name_of), [str(self.other)])

    def test_upcoming_jobs_lists_v2s(self):
        from studio.clip_queue import merge_clips
        self.assertEqual(sorted(os.path.basename(p) for p in merge_clips({"inpainted_folder": str(self.tmp)})),
                         sorted([self.v2.name, self.other.name]))

    def test_the_batch_and_the_preview_pick_so_too(self):
        root = Path(__file__).resolve().parents[1] / "stages" / "merging"
        self.assertIn("newest_per_core(inpainted_videos, core_name_of)", (root / "engine.py").read_text(encoding="utf-8"))
        self.assertIn("newest_per_core(valid_inpainted_videos, core_name_of)",
                      (root / "preview_engine.py").read_text(encoding="utf-8"))


class V2WritesItTest(unittest.TestCase):
    def test_the_engine_names_its_outputs_so(self):
        src = (Path(__file__).resolve().parents[1] / "stages" / "inpainting_v2" / "engine.py").read_text(encoding="utf-8")
        self.assertIn('v2_inpainted_name(base_name, "right_eye"', src)
        self.assertNotIn('f"{video_name}_right_eye', src)


if __name__ == "__main__":
    unittest.main()
