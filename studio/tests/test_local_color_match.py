"""Merging's Local Colour Match (core/common/local_color_match.py). Since 2026-11-27 (user: "Put it in Studio") it
corrects each fill by the inpainter's OWN error on the real picture beside it -- the inpaint minus the true picture on
the real pixels past the hole's background edge -- and never compares the fill with anything: a fill made for a wall
the inpainter lifted comes down with it (school powers00031873, MJ's band), what passes through the hole can't steer
it (objects warped on pans), another subject beside the hole can't muddy it (May's robe beside Peter); the subject's
side has no say; holes leaving the frame are Edge Fill's; a left eye (side -1) reads the other way.

    python -m unittest studio.tests.test_local_color_match
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import torch  # noqa: E402

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from core.common.local_color_match import local_color_match  # noqa: E402

H, W = 120, 1920                       # full width: the match scales its reach with the width
FG, WALL, BAND = slice(0, 200), slice(240, W), slice(200, 240)


def _scene(mirror=False, lift=0.05, fill=None, wall=0.6):
    """Foreground (0.1) | a 40-px hole band | wall (0.6). The inpainter lifted the wall it kept by `lift` and painted
    the fill to match its own wall (school powers00031873 beside MJ: +4..+5 levels), and got the foreground 0.1 off
    (the subject's own error, which must not count)."""
    ref = torch.full((1, 3, H, W), wall)
    ref[..., FG] = 0.1
    mask = torch.zeros((1, 1, H, W))
    mask[..., BAND] = 1.0
    ref[..., BAND] = 0.0                       # holes: black in the warp
    inp = ref + lift
    inp[..., BAND] = wall + lift if fill is None else fill
    inp[..., FG] = 0.0                         # the subject 0.1 too dark in the inpaint
    if mirror:
        ref, mask, inp = (t.flip(-1) for t in (ref, mask, inp))
    return inp, ref, mask


class LocalColorMatchTest(unittest.TestCase):
    def test_a_fill_made_for_a_lifted_wall_comes_down_with_it(self):
        inp, ref, mask = _scene()                                      # the wall and its fill 13 levels up
        out = local_color_match(inp, ref, mask, side=1)
        self.assertLess(float((out[..., 30:90, BAND] - 0.6).abs().max()), 0.004)   # the subject's -0.1 pulled nothing

    def test_a_left_eye_reads_the_other_side(self):
        inp, ref, mask = _scene(mirror=True)
        out = local_color_match(inp, ref, mask, side=-1)
        band = out[..., 30:90, W - 240:W - 200]
        self.assertLess(float((band - 0.6).abs().max()), 0.004)
        wrong = local_color_match(inp, ref, mask, side=1)              # the subject's side instead
        self.assertGreater(float((wrong[..., 30:90, W - 240:W - 200] - 0.6).abs().max()), 0.03)

    def test_what_is_in_the_hole_does_not_steer_it(self):
        """The earlier match moved a fill toward the wall beside it, so whatever slid through the hole on a pan
        changed the correction (objects warped, user 2026-11-27). The inpainter's error on the real picture is all
        that counts: with none, a fill unlike the wall -- a book, a shelf board -- stays exactly as painted."""
        for fill in (0.2, 0.45, 0.9):
            inp, ref, mask = _scene(lift=0.0, fill=fill)
            out = local_color_match(inp, ref, mask, side=1)
            self.assertLess(float((out - inp).abs().max()), 1e-5, fill)

    def test_another_subject_beside_the_hole_does_not_muddy_it(self):
        """maypetegrieve00075459 f530: May's dark robe on the background side of the hole by Peter's face. The old
        match dragged the wall/shelf fill toward it; the inpainter rendered the robe right, so nothing moves."""
        inp, ref, mask = _scene(lift=0.0, fill=0.45, wall=0.15)
        out = local_color_match(inp, ref, mask, side=1)
        self.assertLess(float((out[..., BAND] - 0.45).abs().max()), 1e-5)

    def test_each_hole_takes_the_error_beside_it(self):
        """school powers00031873: the inpainter lifted the wall beside MJ ~5 levels, beside Toby ~0.5. A whole-frame
        shift can't fit both; each fill comes down by its own wall's error."""
        hh = 600
        ref = torch.full((1, 3, hh, W), 0.5)
        mask = torch.zeros((1, 1, hh, W))
        mask[..., 0:200, 400:440] = 1.0                 # Toby's hole: wall not lifted
        mask[..., 400:600, 1400:1440] = 1.0             # MJ's hole: wall lifted +0.02
        ref = ref * (1 - mask)
        inp = ref.clone()
        inp[..., 0:200, 400:440] = 0.5
        inp[..., 300:600, 1300:1600] += 0.02
        inp[..., 400:600, 1400:1440] = 0.52
        out = local_color_match(inp, ref, mask, side=1)
        self.assertLess(float((out[..., 40:160, 400:440] - 0.5).abs().max()), 1e-4)
        self.assertLess(float((out[..., 440:560, 1400:1440] - 0.5).abs().max()), 0.003)

    def test_nothing_moves_far_from_a_hole_or_without_one(self):
        inp, ref, mask = _scene()
        out = local_color_match(inp, ref, mask, side=1)
        self.assertTrue(torch.equal(out[..., W - 60:], inp[..., W - 60:]))
        self.assertTrue(torch.equal(local_color_match(inp, ref, torch.zeros_like(mask)), inp))

    def test_it_never_moves_a_pixel_more_than_the_cap(self):
        for lift in (-0.3, -0.1, 0.02, 0.06, 0.1, 0.3):
            inp, ref, mask = _scene(lift=lift)
            out = local_color_match(inp, ref, mask, side=1)
            self.assertLessEqual(float((out - inp).abs().max()), 0.06 + 1e-5, lift)

    def test_the_splats_real_pixel_lines_in_a_band_do_not_move_its_edge(self):
        """The splat leaves thin lines of real pixels inside a hole band (12-19 %). Read as the band's edge, the
        'wall' would come from inside the hole; closed first, the band's real edge is used."""
        inp, ref, mask = _scene()
        for x in (210, 222, 231):                        # 1-px real-pixel lines in the band
            mask[..., x] = 0.0
            ref[..., x] = 0.62
            inp[..., x] = 0.62 + 0.05
        out = local_color_match(inp, ref, mask, side=1)
        self.assertLess(float((out[..., 30:90, 201:209] - 0.6).abs().max()), 0.004)

    def test_a_hole_off_the_frame_edge_is_left_to_edge_fill(self):
        """2026-11-27 (user): matching smeared the left edge. A hole strip running off either frame edge is Edge
        Fill's: nothing in it or beside it moves, whichever side the eye reads."""
        for cols in (slice(W - 25, W), slice(0, 25)):
            ref = torch.full((1, 3, H, W), 0.4)
            mask = torch.zeros((1, 1, H, W))
            mask[..., cols] = 1.0
            ref[..., cols] = 0.0
            inp = ref + 0.05
            inp[..., cols] = 0.45
            for side in (1, -1):
                out = local_color_match(inp, ref, mask, side=side)
                self.assertTrue(torch.equal(out, inp), (cols, side))

    def test_an_inside_hole_still_matches_beside_an_edge_strip(self):
        inp, ref, mask = _scene()
        mask[..., :25] = 1.0
        ref[..., :25] = 0.0
        inp[..., :25] = 0.43
        out = local_color_match(inp, ref, mask, side=1)
        self.assertLess(float((out[..., 30:90, BAND] - 0.6).abs().max()), 0.004)
        self.assertTrue(torch.equal(out[..., :25], inp[..., :25]))

    def test_merging_turns_it_on_by_its_setting(self):
        # since 2026-11-25 (user): Inpainting V2's clips only; off by default since 2026-11-27 -- OnlyV2ClipsTest runs it
        from studio.stages.merging import settings as MS
        self.assertFalse(MS.DEFAULTS["local_color_match"])
        src = (Path(__file__).resolve().parents[1] / "stages" / "merging" / "engine.py").read_text(encoding="utf-8")
        self.assertEqual(src.count('if settings.get("local_color_match", True) and _v2_clip:'), 2)   # one eye, dual-eye


class OnlyV2ClipsTest(unittest.TestCase):
    """The real Merging batch on the 'merge' fixture (user, 2026-11-25: "local color match as a checkbox in
    merging, only available when a v2 inpaint is detected"): it runs on an Inpainting V2 clip (".v2" in its
    name) while its box is ticked -- off by default since 2026-11-27 -- and never on a V1 clip."""

    def setUp(self):
        import shutil
        import tempfile
        import core.ui.job_handoff as jh
        from studio.stages.merging import engine as E
        from studio.stages.merging import settings as S
        from studio.tests.test_merging import _Hooks
        sys.path.insert(0, str(Path(__file__).resolve().parent / "checks"))
        import _fixtures
        import core.common.local_color_match as LCM
        self.E, self.S, self.LCM, self._lcm = E, S, LCM, LCM.local_color_match
        self.tmp = Path(tempfile.mkdtemp(prefix="lcm_v2_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self._rec = jh._RECORD_PATH
        jh._RECORD_PATH = str(self.tmp / "last_jobs.json")
        self.addCleanup(setattr, jh, "_RECORD_PATH", self._rec)
        self.fix = _fixtures.copy("merge", self.tmp / "fix")
        self.calls = []
        LCM.local_color_match = lambda *a, **k: (self.calls.append(1), self._lcm(*a, **k))[1]
        self.addCleanup(setattr, LCM, "local_color_match", self._lcm)

    def merge(self, clip_name, **page):
        from studio.tests.test_merging import _Hooks
        S, fix = self.S, self.fix
        values = S.normalise({
            "inpainted_folder": str(fix / "inpainted"), "original_folder": str(fix / "orig"),
            "mask_folder": str(fix / "mask"), "output_folder": str(self.tmp / "out"),
            "output_format": "Full SBS (Left-Right)", "encoding_encoder": "Force CPU", "codec": "H.264",
            "use_gpu": False, "resume": False, "split_lr": False, "dnxhr_fullres_split": False,
            "grain_enable": False, "enable_color_transfer": True, **page})
        hooks = _Hooks()
        eng = self.E.MergingEngine(S.at_session_start(dict(values)), hooks)
        v1 = fix / "inpainted" / "mA_320_inpainted_right_eye.mp4"
        clip = v1.with_name(clip_name)
        if clip != v1:
            v1.rename(clip)
        eng.run_batch_process(dict(S.current_settings(values)), single_video_path=str(clip))
        while hooks.pump():
            pass
        return bool(self.calls)

    def test_off_by_default(self):
        # user, 2026-11-27: off -- it left shadows beside subjects the plain merge doesn't
        self.assertIs(self.S.DEFAULTS["local_color_match"], False)
        self.assertIs(self.S.normalise({})["local_color_match"], False)

    def test_untouched_a_v2_clip_goes_without(self):
        self.assertFalse(self.merge("mA_320_inpainted_right_eye.v2.mp4"))

    def test_a_v2_clip_gets_it_while_ticked(self):
        self.assertTrue(self.merge("mA_320_inpainted_right_eye.v2.mp4", local_color_match=True))

    def test_unticked_a_v2_clip_goes_without(self):
        self.assertFalse(self.merge("mA_320_inpainted_right_eye.v2.mp4", local_color_match=False))

    def test_a_v1_clip_never_gets_it(self):
        self.assertFalse(self.merge("mA_320_inpainted_right_eye.mp4", local_color_match=True))


class ShownForV2Test(unittest.TestCase):
    def test_the_box_shows_only_with_a_v2_clip_in_the_list(self):
        from studio.clip_queue import ClipQueue
        q = ClipQueue("merging", lambda: {})
        q._fx = [[False] * 11, [False] * 11]
        self.assertFalse(q.property("anyV2"))
        q._fx[1][10] = True
        self.assertTrue(q.property("anyV2"))
        page = (Path(__file__).resolve().parents[1] / "qml" / "Studio" / "MergingPage.qml").read_text(encoding="utf-8")
        self.assertIn("page.pv.jobClips.anyV2", page)


if __name__ == "__main__":
    unittest.main()
