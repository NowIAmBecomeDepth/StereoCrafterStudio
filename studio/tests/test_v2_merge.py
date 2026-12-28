"""Merging's own settings for Inpainting V2's clips (user, 2026-11-23: "set it for v2 inpaints only").

V2 marks each clip it inpaints ({"inpainter": "v2"} in <clip>.fssidecar beside its output); Merging gives a marked
clip Local Color Match and the medium shadow (core/common/v2_merge.py) -- the global colour transfer had left V2's
fill 4-5 levels darker than the real wall beside it. Other clips merge as the page says.

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_v2_merge -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data

import numpy as np  # noqa: E402

from core.common import v2_merge as VM  # noqa: E402


class HelperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v2merge_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_is_v2_and_its_defaults(self):
        self.assertTrue(VM.is_v2({"inpainter": "v2"}))
        self.assertFalse(VM.is_v2({}))
        self.assertFalse(VM.is_v2(None))
        self.assertEqual(VM.with_v2_defaults({"inpainter": "v2"})["shadow_shift"], 3)
        self.assertEqual(VM.with_v2_defaults({"inpainter": "v2", "shadow_shift": 7})["shadow_shift"], 7)  # its own wins
        self.assertNotIn("shadow_shift", VM.with_v2_defaults({"grain_amount": 0.01}))                      # not V2: as is

    def test_core_name(self):
        self.assertEqual(VM.core_name("A:/x/bendeath00061581_1184_splatted2.mp4"), "bendeath00061581")
        self.assertEqual(VM.core_name("Peter's New Job00089906_1184_splatted2D.mkv"), "Peter's New Job00089906")
        self.assertIsNone(VM.core_name("clip.mp4"))

    def test_mark_keeps_what_the_sidecar_had(self):
        p = os.path.join(self.tmp, "clipA.fssidecar")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"grain_amount": 0.0066}, f)
        self.assertEqual(VM.mark(self.tmp, "clipA_1184_splatted2.mp4"), p)
        with open(p, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"grain_amount": 0.0066, "inpainter": "v2"})

    def test_mark_a_new_sidecar(self):
        p = VM.mark(self.tmp, "clipB_1184_splatted2.mp4")
        with open(p, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"inpainter": "v2"})


class V2MarksItsClipsTest(unittest.TestCase):
    """Through the real run_inpaint loop, with the resume test's fakes."""

    def setUp(self):
        from studio.tests.test_inpainting_v2_layout import E, _MemoryWriter, _fake_denoise
        self.E, self.Writer = E, _MemoryWriter
        self.tmp = tempfile.mkdtemp(prefix="v2mark_")
        self._saved = (E.spatial_tiled_process, E.StreamingVideoWriter)
        E.spatial_tiled_process = _fake_denoise
        E.StreamingVideoWriter = _MemoryWriter

    def tearDown(self):
        self.E.spatial_tiled_process, self.E.StreamingVideoWriter = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_finished_clip_is_marked(self):
        """Fails without the patch (nothing writes the sidecar)."""
        from studio.tests.test_inpainting_v2_layout import EYE_H, EYE_W, _FakeEngine, _write
        t = 9
        mask = np.zeros((t, EYE_H, EYE_W, 3), np.uint8)
        mask[:, :, 20:30] = 255
        warp = np.full((t, EYE_H, EYE_W, 3), 120, np.uint8)
        path = os.path.join(self.tmp, f"clipC_{EYE_W}_splatted2.mp4")
        _write(path, np.concatenate([mask, warp], 2))
        out = os.path.join(self.tmp, "out")
        self.Writer.written = {}
        self.E.run_inpaint(_FakeEngine(), path, out, prompt="", free_text_encoder=False, frames_chunk=9,
                           frames_overlap=4, tile_overlap=0, tile_num=1, inference_steps=1, seed=1)
        with open(os.path.join(out, "clipC.fssidecar"), encoding="utf-8") as f:
            self.assertEqual(json.load(f).get("inpainter"), "v2")


class MergingTest(unittest.TestCase):
    """The real Merging batch on the 'merge' fixture: a marked clip gets Local Color Match + the medium shadow."""

    def setUp(self):
        import core.ui.job_handoff as jh
        from studio.stages.merging import engine as E
        from studio.stages.merging import settings as S
        from studio.tests.test_merging import _Hooks
        sys.path.insert(0, str(REPO / "studio" / "tests" / "checks"))
        import _fixtures
        self.E, self.S = E, S
        self.tmp = Path(tempfile.mkdtemp(prefix="v2mergebatch_"))
        self._rec = jh._RECORD_PATH
        jh._RECORD_PATH = str(self.tmp / "last_jobs.json")
        self.fix = _fixtures.copy("merge", self.tmp / "fix")
        self.hooks = _Hooks()
        self.eng = E.MergingEngine(S.at_session_start(S.normalise({})), self.hooks)
        import core.common.local_color_match as LCM
        self.LCM, self._lcm = LCM, LCM.local_color_match
        self.lcm_calls, self.shadows = [], []

        def lcm(*a, **k):
            self.lcm_calls.append(1)
            return self._lcm(*a, **k)
        LCM.local_color_match = lcm
        self._pbm = E.process_blend_mask

        def pbm(mask, settings, use_gpu):
            self.shadows.append((settings.get("shadow_shift"), settings.get("shadow_opacity_decay")))
            return self._pbm(mask, settings, use_gpu)
        E.process_blend_mask = pbm

    def tearDown(self):
        import core.ui.job_handoff as jh
        jh._RECORD_PATH = self._rec
        self.LCM.local_color_match = self._lcm
        self.E.process_blend_mask = self._pbm
        shutil.rmtree(self.tmp, ignore_errors=True)

    def merge(self):
        S, fix = self.S, self.fix
        values = S.normalise({
            "inpainted_folder": str(fix / "inpainted"), "original_folder": str(fix / "orig"),
            "mask_folder": str(fix / "mask"), "output_folder": str(self.tmp / "out"),
            "output_format": "Full SBS (Left-Right)", "encoding_encoder": "Force CPU", "codec": "H.264",
            "use_gpu": False, "resume": False, "split_lr": False, "dnxhr_fullres_split": False,
            "grain_enable": False, "enable_color_transfer": True, "local_color_match": True,
            "shadow_shift": 5, "shadow_opacity_decay": 0.08})
        # the clip's sidecar is looked for in the folders the engine's own fields hold, as in Studio
        self.eng = self.E.MergingEngine(S.at_session_start(dict(values)), self.hooks)
        settings = S.current_settings(values)
        clip = str(fix / "inpainted" / "mA_320_inpainted_right_eye.mp4")
        self.eng.run_batch_process(dict(settings), single_video_path=clip)
        while self.hooks.pump():
            pass

    def test_an_unmarked_clip_merges_as_the_page_says(self):
        self.merge()
        self.assertEqual(self.lcm_calls, [])
        self.assertTrue(self.shadows and all(s == (5, 0.08) for s in self.shadows), self.shadows[:3])

    def test_a_v2_clip_gets_local_color_match_and_the_medium_shadow(self):
        """Fails without the patch (the page's settings for every clip)."""
        with open(self.fix / "inpainted" / "mA.fssidecar", "w", encoding="utf-8") as f:
            json.dump({"inpainter": "v2"}, f)
        self.merge()
        self.assertTrue(self.lcm_calls, "Local Color Match didn't run")
        self.assertTrue(self.shadows and all(s == (3, 0.15) for s in self.shadows), self.shadows[:3])


if __name__ == "__main__":
    unittest.main()
