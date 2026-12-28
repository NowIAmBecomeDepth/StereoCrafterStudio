"""Fill Reach (user, 2026-11-23; core/common/fill_reach.py): chosen holes' masks reach further on their background
side, inside keyed boxes that stay where they're set -- for the dark stripe V2 drew beside Aunt May's blurred head
(deliverus00130927), where Dilate X 20 warped the picture by the Goblin and Hole Shift's outline slid off her head.

    .venv\\Scripts\\python.exe -m unittest studio.tests.test_fill_reach -v
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data

import numpy as np  # noqa: E402
import torch  # noqa: E402

from core.common import fill_reach as FR  # noqa: E402


def _mask(h=100, w=1920, holes=((40, 50), (900, 910))):
    """[1, 3, H, W] 0..1: vertical hole bands at the given x ranges, the whole height."""
    m = torch.zeros(1, 3, h, w)
    for a, b in holes:
        m[..., a:b] = 1.0
    return m


def _one(box, keyed=False, frame=0, kind="static"):
    return FR.FillReach([FR.Keyframe(frame, kind, [box])], keyed)


class GrowTest(unittest.TestCase):
    def test_only_holes_in_a_box_grow_right_by_its_reach(self):
        m = _mask()
        reach = _one(FR.Box(1, 0.0, 0.0, 0.1, 1.0, px=12))               # the box over the first band only
        out = FR.apply(m, [0], reach)
        row = out[0, 0, 50]
        self.assertTrue(bool((row[40:62] == 1).all()), "grown 12 px to the right")
        self.assertEqual(float(row[62]), 0.0)
        self.assertEqual(float(row[39]), 0.0, "not to the left")
        self.assertTrue(torch.equal(out[0, :, :, 800:], m[0, :, :, 800:]), "the band outside the box untouched")
        self.assertTrue(torch.equal(out[0, 0], out[0, 2]), "every channel alike")

    def test_the_reach_scales_with_the_width(self):
        m = _mask(w=1184, holes=((40, 50),))
        out = FR.apply(m, [0], _one(FR.Box(1, 0.0, 0.0, 0.2, 1.0, px=12)))
        n = int((out[0, 0, 50] > 0.5).sum()) - 10
        self.assertEqual(n, FR.px_at(12, 1184))
        self.assertEqual(FR.px_at(12, 1184), 7)

    def test_only_the_rows_inside_the_box(self):
        m = _mask()
        out = FR.apply(m, [0], _one(FR.Box(1, 0.0, 0.5, 0.1, 0.5, px=12)))
        self.assertEqual(float(out[0, 0, 20, 55]), 0.0, "above the box: not grown")
        self.assertEqual(float(out[0, 0, 80, 55]), 1.0, "inside: grown")

    def test_a_striped_band_fills_and_grows(self):
        """A splat's band has thin lines of real picture through it; the spread closes them."""
        m = torch.zeros(1, 1, 10, 400)
        m[..., 100:130] = 1.0
        m[..., 104] = m[..., 110] = m[..., 117] = 0.0
        out = FR.apply(m, [0], _one(FR.Box(1, 0.2, 0.0, 0.2, 1.0, px=8)))
        self.assertTrue(bool((out[0, 0, 5, 105:130 + FR.px_at(8, 400)] == 1).all()))

    def test_a_left_eye_grows_left(self):
        m = _mask(holes=((900, 910),))
        out = FR.apply(m, [0], _one(FR.Box(1, 0.4, 0.0, 0.2, 1.0, px=12)), side="left")
        row = out[0, 0, 50]
        self.assertTrue(bool((row[888:910] == 1).all()))
        self.assertEqual(float(row[910]), 0.0)

    def test_numpy_channels_last_alike(self):
        m = _mask()
        reach = _one(FR.Box(1, 0.0, 0.0, 0.1, 1.0, px=12))
        t = FR.apply(m, [0], reach)[0].permute(1, 2, 0).numpy()
        n = FR.apply(m[0].permute(1, 2, 0).numpy()[None].copy(), [0], reach)[0]
        np.testing.assert_array_equal(n, t)

    def test_no_boxes_is_the_mask_itself(self):
        m = _mask()
        self.assertIs(FR.apply(m, [0], FR.FillReach()), m)
        self.assertIs(FR.apply(m, [0], None), m)

    def test_the_render_results_both_ways(self):
        """_process_gpu_splatting's dict of tensors (encoding) and its list of per-frame arrays (tests)."""
        reach = _one(FR.Box(1, 0.0, 0.0, 0.1, 1.0, px=12))
        d = {"right": torch.rand(1, 3, 100, 1920), "occlusion": _mask()}
        FR.apply_results(d, [0], reach)
        self.assertEqual(float(d["occlusion"][0, 0, 50, 55]), 1.0)
        lst = [{"occlusion": _mask()[0].permute(1, 2, 0).numpy().copy()}]
        FR.apply_results(lst, [0], reach)
        self.assertEqual(float(lst[0]["occlusion"][50, 55, 0]), 1.0)



def _two_heads(lib="np"):
    """One 400 px row band, 40 rows: background depth 0.2 (no shift); head A (x 100-139, depth 0.8) shifted left
    20 px, head B (x 300-339, depth 0.5) 10 px -- each leaves a hole on its right in the warped frame (A's at
    120-139, B's at 330-339). Returns the warped hole mask [1, 1, H, W] and the source depth / disparity."""
    h, w = 40, 400
    depth = np.full((h, w), 0.2, np.float32)
    depth[:, 100:140] = 0.8
    depth[:, 300:340] = 0.5
    disp = np.zeros((h, w), np.float32)
    disp[:, 100:140] = 20.0
    disp[:, 300:340] = 10.0
    landed = np.zeros((h, w), bool)
    xs = np.arange(w)
    for x in xs:
        t = int(round(x - disp[0, x]))
        if 0 <= t < w:
            landed[:, t] = True
    hole = (~landed).astype(np.float32)
    m, d, p = hole[None, None], depth[None, None], disp[None, None]
    if lib == "torch":
        return torch.from_numpy(m), torch.from_numpy(d), torch.from_numpy(p)
    return m, d, p


class RoundSpreadTest(unittest.TestCase):
    def test_a_ragged_edge_makes_no_steps(self):
        """One row of the hole's edge sticking out 6 px used to make a 1-row bar (a seam in the merge); the
        rounded spread eases it over the rows round it."""
        m = torch.zeros(1, 1, 60, 1920)
        m[..., 400:430] = 1.0
        m[..., 30, 430:436] = 1.0                            # the ragged row
        out = FR.apply(m, [0], _one(FR.Box(1, 0.0, 0.0, 0.5, 1.0, px=30)))[0, 0] > 0.5
        edge = torch.tensor([int(row.nonzero().max()) for row in out[10:50]])
        self.assertLessEqual(int((edge[1:] - edge[:-1]).abs().max()), 3, edge.tolist())

    def test_it_never_grows_left_of_a_rows_hole(self):
        """deliverus00131646 (user, 2026-11-24): "why does edge reach bleed into his face" -- where the face juts
        out (brow, nose) the hole in the rows below starts further right, and the rounded spread from the row above
        landed on the face."""
        for lib in ("np", "torch"):
            m = np.zeros((1, 1, 60, 1920), np.float32)
            m[..., :30, 400:420] = 1.0                   # the hole down the side of the head...
            m[..., 30:, 440:460] = 1.0                   # ...starting 40 px further right where the brow juts out
            mm = m if lib == "np" else torch.from_numpy(m)
            out = np.asarray(FR.apply(mm, [0], _one(FR.Box(1, 0.0, 0.0, 0.5, 1.0, px=60))))[0, 0] > 0.5
            self.assertFalse(out[30:, :440].any(), f"{lib}: reach on the face, left of the hole")
            self.assertTrue(out[31, 470], f"{lib}: it still reaches right")

    def test_numpy_and_torch_spread_alike(self):
        rng = np.random.default_rng(4)
        m = (rng.random((1, 1, 80, 600)) > 0.97).astype(np.float32)
        reach = _one(FR.Box(1, 0.1, 0.1, 0.7, 0.8, px=40))
        a = FR.apply(m, [0], reach)
        b = FR.apply(torch.from_numpy(m), [0], reach).numpy()
        np.testing.assert_array_equal(a, b)


class SmoothEdgeTest(unittest.TestCase):
    """user, 2026-12-09 (MJLovesPeter00134712): "the edges are heavily aliased and blocky, where the rest of the
    holes are smooth and stable" -- the reach's edge a smooth curve with a soft last pixel, steady over frames."""

    @staticmethod
    def _diagonal(n=1, shimmer=0):
        m = np.zeros((n, 1, 120, 600), np.float32)
        for t in range(n):
            for y in range(120):
                m[t, 0, y, 200:200 + y // 3 + (shimmer if (t + y // 7) % 2 else -shimmer)] = 1.0
        return m

    def test_a_slanted_edge_ends_soft_and_without_steps(self):
        m = self._diagonal()
        out = FR.apply(m, [0], _one(FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=40)))[0, 0]
        added = out[(m[0, 0] < 0.5) & (out > 0)]
        self.assertTrue(((added > 0.0) & (added < 1.0)).any(), "the reach's last pixel is in between")
        edge = np.array([int(np.nonzero(row > 0.5)[0].max()) for row in out[10:110]])
        self.assertLessEqual(int(np.abs(np.diff(edge)).max()), 1, edge.tolist())

    def test_a_shimmering_edge_steadies_over_the_frames(self):
        m = self._diagonal(n=6, shimmer=2)
        reach = _one(FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=40))
        out = FR.apply(m, list(range(6)), reach)[:, 0] > 0.5
        edge = np.array([[int(np.nonzero(row)[0].max()) for row in f[20:100]] for f in out])
        hole = np.array([[int(np.nonzero(row > 0.5)[0].max()) for row in f[0, 20:100]] for f in m])
        self.assertLess(np.abs(np.diff(edge[1:-1], axis=0)).mean(), np.abs(np.diff(hole[1:-1], axis=0)).mean() / 2)

    def test_the_render_carries_the_edge_across_its_batches(self):
        m = self._diagonal(n=6, shimmer=2)
        box = FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=40)
        whole = FR.apply(m, list(range(6)), _one(box))
        reach = _one(box).start_carry()
        parts = [FR.apply(m[i:i + 2].copy(), [i, i + 1], reach) for i in (0, 2, 4)]
        for i in (2, 4):                       # a batch's first frame blends with the last batch's last, as in one go
            np.testing.assert_array_equal(parts[i // 2][0], whole[i])
        torch_reach = _one(box).start_carry()
        tparts = [FR.apply(torch.from_numpy(m[i:i + 2].copy()), [i, i + 1], torch_reach).numpy() for i in (0, 2, 4)]
        np.testing.assert_array_equal(np.concatenate(tparts), np.concatenate(parts))

    def test_without_the_carry_nothing_is_kept_between_calls(self):
        """The preview jumps about: what it was shown before mustn't change this frame."""
        m = self._diagonal(n=2, shimmer=2)
        reach = _one(FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=40))
        a = FR.apply(m[1:].copy(), [1], reach)
        FR.apply(m[:1].copy(), [0], reach)
        np.testing.assert_array_equal(FR.apply(m[1:].copy(), [1], reach), a)

    def test_a_straight_edge_reaches_exactly_as_before(self):
        m = _mask()
        out = FR.apply(m, [0], _one(FR.Box(1, 0.0, 0.0, 0.1, 1.0, px=12)))[0, 0]
        self.assertTrue(bool(((out == 0) | (out == 1)).all()), "nothing in between on a straight edge")


class BlockTest(unittest.TestCase):
    def test_no_reach_enters_a_block_zone_and_its_holes_stay(self):
        m = _mask()
        reach = _one(FR.Box(1, 0.0, 0.0, 0.2, 1.0, px=12))
        reach.keyframes[0].boxes.append(FR.Box(2, 0.0, 0.5, 0.2, 0.5, kind="block"))
        out = FR.apply(m, [0], reach)
        self.assertEqual(float(out[0, 0, 20, 55]), 1.0, "above the block: reached")
        self.assertEqual(float(out[0, 0, 80, 55]), 0.0, "inside the block: not")
        self.assertEqual(float(out[0, 0, 80, 45]), 1.0, "the hole itself inside the block: kept")


class DepthPickTest(unittest.TestCase):
    def test_the_occluder_is_the_head_left_of_each_hole(self):
        m, d, p = _two_heads()
        occ = FR.occluder_depth(m[0, 0] > 0.5, d[0, 0], p[0, 0])
        self.assertAlmostEqual(float(occ[5, 125]), 0.8, places=5)
        self.assertAlmostEqual(float(occ[5, 335]), 0.5, places=5)
        mt, dt, pt = _two_heads("torch")
        occt = FR.occluder_depth(mt[0, 0] > 0.5, dt[0, 0], pt[0, 0], lib=torch)
        np.testing.assert_allclose(occt.numpy(), occ)

    def test_a_pick_grows_only_that_heads_hole_anywhere_in_the_frame(self):
        for lib in ("np", "torch"):
            m, d, p = _two_heads(lib)
            reach = _one(FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=48, kind="depth", depth=0.8, tol=0.05))
            out = FR.apply(m, [0], reach, depth=d, disp=p)
            o = np.asarray(out)[0, 0]
            self.assertEqual(o[20, 145], 1.0, f"{lib}: head A's hole reached further")
            self.assertEqual(o[20, 345], 0.0, f"{lib}: head B's (another depth) did not")

    def test_threads_through_the_band_dont_stop_the_pick(self):
        """deliverus00130927: thin lines of real picture through the band were each taken for the occluder of the
        hole to their right, so only the band's first segment was picked and the reach came out a few px wide."""
        _m, d, p = _two_heads()
        d, p = d.copy(), p.copy()
        p[..., 144] = 20.0                              # two background pixels stretched into head A's hole
        p[..., 151] = 20.0                              # (120-139): real threads at 124 and 131, as a splat has
        h, w = d.shape[-2:]
        landed = np.zeros((h, w), bool)
        for x in range(w):
            t = int(round(x - p[0, 0, 0, x]))
            if 0 <= t < w:
                landed[:, t] = True
        m = (~landed).astype(np.float32)[None, None]
        self.assertEqual(m[0, 0, 5, 124], 0.0)
        reach = _one(FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=48, kind="depth", depth=0.8, tol=0.05))
        o = FR.apply(m, [0], reach, depth=d, disp=p)[0, 0]
        self.assertEqual(o[20, 139 + FR.px_at(48, 400)], 1.0, "the full reach past the band's far edge")

    def test_a_box_with_a_depth_tolerance_keeps_the_things_behind_out(self):
        """user, 2026-11-24: "a depth tolerance dial for the box setting too so i can keep out the things behind"."""
        for lib in ("np", "torch"):
            m, d, p = _two_heads(lib)
            off = FR.apply(m, [0], _one(FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=48)), depth=d, disp=p)
            on = FR.apply(m, [0], _one(FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=48, front=0.1)), depth=d, disp=p)
            o, n = np.asarray(off)[0, 0], np.asarray(on)[0, 0]
            self.assertEqual(o[20, 345], 1.0, f"{lib}: off, the head behind reaches too")
            self.assertEqual(n[20, 145], 1.0, f"{lib}: the nearest head's hole reaches")
            self.assertEqual(n[20, 345], 0.0, f"{lib}: the head behind (0.5 against 0.8) is kept out")
        b = FR.Box(1, 0.1, 0.1, 0.5, 0.5, front=0.1)
        self.assertEqual(FR.Box(**b.to_dict()).front, 0.1)
        self.assertNotIn("front", FR.Box(1, 0.1, 0.1, 0.5, 0.5).to_dict(), "off: old sidecars unchanged")
        self.assertTrue(_one(b).needs_depth())
        self.assertFalse(_one(FR.Box(1, 0.1, 0.1, 0.5, 0.5)).needs_depth())

    def test_a_box_s_tolerance_counts_from_its_main_subject_not_the_nearest_speck(self):
        """school powers00031873 (user, 2026-11-24, "depth tolerance is too sensitive"): a small thing nearer than
        MJ took the reference and the lowest setting dropped her whole hole."""
        v = np.r_[np.full(2000, 0.62), np.linspace(0.55, 0.62, 400), np.full(60, 0.93), np.full(300, 0.2)]
        self.assertAlmostEqual(FR.main_depth(v), 0.62, places=2)
        bg = np.r_[np.full(5000, 0.15), np.full(800, 0.6), np.full(100, 0.9)]   # a big background hole
        self.assertAlmostEqual(FR.main_depth(bg), 0.6, places=2, msg="the background is never the subject")
        for lib in ("np", "torch"):
            m, d, p = _two_heads(lib)                   # head A's hole (0.8) twice the size of head B's (0.5)
            on = np.asarray(FR.apply(m, [0], _one(FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=48, front=0.005)),
                                     depth=d, disp=p))[0, 0]
            self.assertEqual(on[20, 145], 1.0, f"{lib}: the main subject reaches at the lowest setting")
            self.assertEqual(on[20, 345], 0.0, f"{lib}: the one behind it does not")
        # a small thing NEARER than the main subject (head C, 0.95, a 4 px hole) stays in; the subject still reaches
        _m, d, p = _two_heads()
        d, p = d.copy(), p.copy()
        d[..., 200:210], p[..., 200:210] = 0.95, 4.0
        landed = np.zeros(d.shape[-2:], bool)
        for x in range(d.shape[-1]):
            t = int(round(x - p[0, 0, 0, x]))
            if 0 <= t < d.shape[-1]:
                landed[:, t] = True
        m = (~landed).astype(np.float32)[None, None]
        on = FR.apply(m, [0], _one(FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=48, front=0.005)), depth=d, disp=p)[0, 0]
        self.assertEqual(on[20, 145], 1.0, "the main subject (head A) reaches")
        self.assertEqual(on[20, 212], 1.0, "the nearer, smaller thing stays in")
        self.assertEqual(on[20, 345], 0.0, "the head behind does not")

    def test_without_the_depth_a_pick_does_nothing(self):
        m, _d, _p = _two_heads()
        reach = _one(FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=48, kind="depth", depth=0.8))
        self.assertIs(FR.apply(m, [0], reach), m)
        self.assertTrue(reach.needs_depth())

    def test_a_pick_glides_its_depth_and_round_trips(self):
        reach = FR.FillReach([FR.Keyframe(0, "static", [FR.Box(1, 0, 0, 1, 1, kind="depth", depth=0.4, tol=0.05)]),
                              FR.Keyframe(10, "dynamic", [FR.Box(1, 0, 0, 1, 1, kind="depth", depth=0.8, tol=0.05)])],
                             keyed=True)
        self.assertAlmostEqual(reach.boxes_at(5)[0].depth, 0.6)
        again = FR.FillReach.from_dict(reach.to_dict())
        self.assertEqual(again.to_dict(), reach.to_dict())
        self.assertEqual(again.keyframes[0].boxes[0].kind, "depth")


class KeyframeTest(unittest.TestCase):
    def test_not_keyed_holds_for_the_whole_clip(self):
        reach = _one(FR.Box(1, 0.1, 0.2, 0.3, 0.4, px=10))
        for f in (0, 7, 5000):
            self.assertEqual(reach.boxes_at(f)[0].x, 0.1)

    def test_a_dynamic_keyframe_glides_place_and_reach(self):
        reach = FR.FillReach([FR.Keyframe(10, "static", [FR.Box(1, 0.1, 0.0, 0.2, 1.0, px=10)]),
                              FR.Keyframe(20, "dynamic", [FR.Box(1, 0.3, 0.0, 0.2, 1.0, px=30)])], keyed=True)
        self.assertAlmostEqual(reach.boxes_at(0)[0].x, 0.1, msg="before the first: the first's")
        b = reach.boxes_at(15)[0]
        self.assertAlmostEqual(b.x, 0.2)
        self.assertAlmostEqual(b.px, 20.0)
        self.assertAlmostEqual(reach.boxes_at(25)[0].x, 0.3, msg="after the last: held")

    def test_a_static_keyframe_jumps_on_its_frame(self):
        reach = FR.FillReach([FR.Keyframe(10, "static", [FR.Box(1, 0.1, 0.0, 0.2, 1.0)]),
                              FR.Keyframe(20, "static", [FR.Box(1, 0.3, 0.0, 0.2, 1.0)])], keyed=True)
        self.assertAlmostEqual(reach.boxes_at(19)[0].x, 0.1)
        self.assertAlmostEqual(reach.boxes_at(20)[0].x, 0.3)

    def test_the_render_follows_the_glide(self):
        """Frame by frame through apply: the grown strip moves with the box."""
        m = torch.zeros(3, 1, 10, 1920)
        m[0, ..., 100:110] = 1.0
        m[1, ..., 300:310] = 1.0
        m[2, ..., 500:510] = 1.0
        reach = FR.FillReach([FR.Keyframe(0, "static", [FR.Box(1, 0.04, 0.0, 0.03, 1.0, px=12)]),
                              FR.Keyframe(2, "dynamic", [FR.Box(1, 0.25, 0.0, 0.03, 1.0, px=12)])], keyed=True)
        out = FR.apply(m, [0, 1, 2], reach)
        for i, x in enumerate((110, 310, 510)):
            self.assertEqual(float(out[i, 0, 5, x + 5]), 1.0, f"frame {i}: its hole grew")

    def test_editing_makes_a_keyframe_from_what_is_in_force(self):
        reach = FR.FillReach([FR.Keyframe(0, "static", [FR.Box(1, 0.1, 0.0, 0.2, 1.0)]),
                              FR.Keyframe(20, "dynamic", [FR.Box(1, 0.3, 0.0, 0.2, 1.0)])], keyed=True)
        kf = reach.ensure_keyframe(10)
        self.assertEqual(kf.frame, 10)
        self.assertAlmostEqual(kf.boxes[0].x, 0.2)
        self.assertEqual(kf.kind, "dynamic")

    def test_keyframes_off_keeps_this_frames_boxes(self):
        reach = FR.FillReach([FR.Keyframe(0, "static", [FR.Box(1, 0.1, 0.0, 0.2, 1.0)]),
                              FR.Keyframe(20, "dynamic", [FR.Box(1, 0.3, 0.0, 0.2, 1.0)])], keyed=True)
        reach.set_keyed(False, 10)
        self.assertFalse(reach.keyed)
        self.assertEqual(len(reach.keyframes), 1)
        self.assertAlmostEqual(reach.boxes_at(999)[0].x, 0.2)

    def test_sidecar_round_trip_and_empty_removes_the_key(self):
        reach = FR.FillReach([FR.Keyframe(3, "dynamic", [FR.Box(4, 0.1, 0.2, 0.3, 0.4, px=9)])], keyed=True)
        again = FR.FillReach.from_dict(reach.to_dict())
        self.assertEqual(again.to_dict(), reach.to_dict())
        side = {"fill_reach": {"old": 1}, "other": 2}
        FR.inject_into_sidecar_dict(side, FR.FillReach())
        self.assertEqual(side, {"other": 2})
        self.assertEqual(FR.FillReach.from_dict("junk").keyframes, [])


class BatchTest(unittest.TestCase):
    def test_the_sidecar_key_reaches_the_render(self):
        src = (REPO / "core" / "splatting" / "batch_processing.py").read_text(encoding="utf-8")
        # ...with its subject masks' file named (Track Person, 2026-11-25)
        self.assertIn('"fill_reach": _fill_reach_with_subjects(sidecar_data.get("fill_reach"), sidecar_path)', src)
        self.assertIn('boost_kwargs["fill_reach"] = _reach', src)
        rp = (REPO / "core" / "splatting" / "render_processor.py").read_text(encoding="utf-8")
        self.assertIn("fill_reach: Optional[dict] = None", rp)
        self.assertIn("fill_reach=_reach,", rp)
        self.assertIn("disp_probe=_reach_probe,", rp)



class _Previewer:
    last_loaded_frame_index = 0


class _Sidecars:
    def save_sidecar_data(self, path, data):
        import json
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return True


class _Engine:
    """What editors.FillReach reads off the generated engine: the last preview's hole mask and splat, the
    frame on screen, the clip's sidecar path."""
    def __init__(self, path):
        self.path = path
        occ = np.zeros((90, 300), np.float32)
        occ[:, 100:110] = 1.0                       # a hole band (her head's)
        occ[:, 220:226] = 1.0                       # another (the Goblin's)
        self._dilreg_last_occ = occ
        self._dilreg_last_splat = np.full((90, 300, 3), 80, np.uint8)
        self.previewer = _Previewer()
        self.sidecar_manager = _Sidecars()
        self.saved_extra = None

    def _get_current_sidecar_paths_and_data(self):
        return self.path, "depth.mp4", {}

    def _save_current_sidecar_data(self, is_auto_save=False, extra_data=None):
        self.saved_extra = extra_data
        return True


class EditorTest(unittest.TestCase):
    def setUp(self):
        import json
        from studio.stages.splatting import editors
        self.tmp = tempfile.mkdtemp(prefix="fillreach_")
        self.path = os.path.join(self.tmp, "clip_depth.fssidecar")
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"depth_dilate_size_x": 10.0}, f)
        self.eng = _Engine(self.path)
        self.ed = editors.FillReach(self.eng)
        self.assertIsNone(self.ed.start())

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sidecar(self):
        import json
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def test_a_click_puts_a_box_there_and_saves(self):
        self.ed.click(105 / 300, 0.5)
        st = self.ed.state()
        self.assertTrue(st["selected"])
        x, y, w, h = st["box"]
        self.assertLessEqual(x * 300, 100)
        self.assertGreaterEqual((x + w) * 300, 110)
        self.assertLess((x + w) * 300, 220, "only her hole, not the Goblin's")
        data = self.sidecar()
        self.assertEqual(data["depth_dilate_size_x"], 10.0, "the rest of the sidecar as it was")
        self.assertEqual(len(data["fill_reach"]["keyframes"][0]["boxes"]), 1)

    def test_the_picture_shows_the_reach_in_green(self):
        self.ed.click(105 / 300, 0.5)
        self.ed.set_px(40)                           # 40 px at 1920 = 6 px at 300 wide
        img = np.asarray(self.ed.render())
        self.assertGreater(int(img[45, 112, 1]), int(img[45, 112, 0]), "grown strip: green")
        self.assertEqual(tuple(img[45, 150]), (80, 80, 80), "the wall further out untouched")
        self.assertLess(int(img[45, 223, 1]), int(img[45, 223, 0]), "the Goblin's hole: still red, not grown")

    def test_clicking_outside_lets_go_a_drag_moves_and_the_corner_resizes(self):
        self.ed.click(105 / 300, 0.5)
        x0, _y, w0, h0 = self.ed.state()["box"]
        self.ed.move(0.05, 0.0)
        self.assertAlmostEqual(self.ed.state()["box"][0], x0 + 0.05, places=4)
        self.ed.resize(0.1, -0.05)
        _x, _y, w1, h1 = self.ed.state()["box"]
        self.assertAlmostEqual(w1, w0 + 0.1, places=4)
        self.assertAlmostEqual(h1, h0 - 0.05, places=4)
        self.ed.click(0.9, 0.5)
        self.assertFalse(self.ed.state()["selected"], "outside with one selected: let go, no new box")
        self.assertEqual(self.ed.state()["boxes"], 1)

    def test_holes_join_up_across_a_real_splat_so_a_click_box_is_a_set_size(self):
        """deliverus00130927's holes are one component 1184 px wide: a box sized from 'the hole' would be the frame."""
        self.eng._dilreg_last_occ[45, :] = 1.0          # a hole row joining every hole up
        self.ed.click(105 / 300, 0.5)
        _x, _y, w, h = self.ed.state()["box"]
        self.assertAlmostEqual(w, self.ed.NEW_W, places=4)
        self.assertAlmostEqual(h, self.ed.NEW_H, places=4)

    def test_keyframes_glide_the_box_with_her_head(self):
        self.ed.click(105 / 300, 0.5)
        self.ed.set_keyed(True)                      # the box becomes a keyframe on frame 0
        self.eng.previewer.last_loaded_frame_index = 20
        self.ed.render()
        self.ed.move(0.1, 0.0)                       # moved on frame 20: a keyframe there
        self.ed.set_glide(True)
        reach = FR.FillReach.from_dict(self.sidecar()["fill_reach"])
        self.assertEqual([k.frame for k in reach.sorted_keys()], [0, 20])
        x0, x20 = reach.boxes_at(0)[0].x, reach.boxes_at(20)[0].x
        self.assertAlmostEqual(reach.boxes_at(10)[0].x, (x0 + x20) / 2, places=4)

    def test_a_fresh_window_reads_the_saved_boxes(self):
        from studio.stages.splatting import editors
        self.ed.click(105 / 300, 0.5)
        again = editors.FillReach(self.eng)
        again.start()
        self.assertEqual(again.state()["boxes"], 1)

    def test_delete_and_clear_leave_no_key_behind(self):
        self.ed.click(105 / 300, 0.5)
        self.ed.delete_box()
        self.assertNotIn("fill_reach", self.sidecar())
        self.ed.click(105 / 300, 0.5)
        self.ed.clear_all()
        self.assertNotIn("fill_reach", self.sidecar())



class EditorToolsTest(unittest.TestCase):
    """The window's tools: Pick by Depth (the hole's occluder, every hole at that depth) and Block."""
    tearDown = EditorTest.tearDown
    sidecar = EditorTest.sidecar

    def setUp(self):
        EditorTest.setUp(self)
        m, d, p = _two_heads()
        self.eng._dilreg_last_occ = m[0, 0]
        self.eng._dilreg_last_splat = np.full(m[0, 0].shape + (3,), 80, np.uint8)
        self.eng._fr_last_depth, self.eng._warp_last_disp = d[0, 0], p[0, 0]
        self.ed.occ = m[0, 0]

    def test_pick_by_depth_takes_the_whole_hole_of_that_head_only(self):
        self.ed.set_tool("depth")
        self.ed.click(130 / 400, 0.5)                  # on head A's hole
        st = self.ed.state()
        self.assertEqual(st["kind"], "depth")
        self.assertAlmostEqual(st["depth"], 0.8, places=4)
        self.ed.set_px(200)                            # 200 px at 1920 = ~42 at 400 wide
        img = np.asarray(self.ed.render())
        self.assertGreater(int(img[20, 150, 1]), int(img[20, 150, 0]), "head A's hole reached: green")
        self.assertEqual(tuple(img[20, 345]), (80, 80, 80), "head B's: untouched (it isn't a hole there either)")
        self.assertLess(int(img[20, 335, 1]), int(img[20, 335, 0]), "head B's hole stays red, not grown")
        saved = FR.FillReach.from_dict(self.sidecar()["fill_reach"])
        self.assertEqual(saved.keyframes[0].boxes[0].kind, "depth")

    def test_a_click_on_a_picked_hole_selects_the_pick_and_the_tolerance_sets(self):
        self.ed.set_tool("depth")
        self.ed.click(130 / 400, 0.5)
        self.ed.click(0.9, 0.9)                        # off: let go
        self.assertFalse(self.ed.state()["selected"])
        self.ed.click(125 / 400, 0.3)                  # on the picked hole again
        self.assertEqual(self.ed.state()["kind"], "depth")
        self.ed.set_tol(0.2)
        self.assertAlmostEqual(self.ed.state()["tol"], 0.2)

    def test_a_click_on_a_thread_through_a_striped_hole_still_picks_it(self):
        """school powers00031873 (user, 2026-11-24): MJ's hole is striped with splat threads; clicks landed on a
        thread -- no hole -- and Pick by Depth picked nothing."""
        occ = self.eng._dilreg_last_occ.copy()
        occ[:, 124:126] = 0.0                          # threads of real picture through head A's hole (120-139)
        occ[:, 131:133] = 0.0
        self.eng._dilreg_last_occ = occ
        self.ed.occ = occ
        self.ed.set_tool("depth")
        self.assertIsNone(self.ed.click(125 / 400, 0.5))   # right on a thread
        st = self.ed.state()
        self.assertEqual(st["kind"], "depth")
        self.assertAlmostEqual(st["depth"], 0.8, places=4)
        self.assertEqual(st["note"], "")

    def test_off_a_hole_a_pick_says_so(self):
        self.ed.set_tool("depth")
        msg = self.ed.click(0.9, 0.5)
        self.assertIn("click on a hole", msg)
        self.assertEqual(self.ed.state()["boxes"], 0)
        self.assertIn("click on a hole", self.ed.state()["note"], "the window shows it too")

    def test_a_box_s_depth_tolerance_from_the_dial(self):
        self.ed.click(0.5, 0.5)                        # a reach box (the default tool), selected
        self.assertEqual(self.ed.state()["front"], 0.0)
        self.assertIsNone(self.ed.set_tol(0.1))
        self.assertAlmostEqual(self.ed.state()["front"], 0.1)
        saved = FR.FillReach.from_dict(self.sidecar()["fill_reach"])
        self.assertAlmostEqual(saved.keyframes[0].boxes[0].front, 0.1)

    def test_a_block_zone_keeps_the_reach_out(self):
        self.ed.set_tool("depth")
        self.ed.click(130 / 400, 0.5)
        self.ed.set_px(200)
        self.ed.click(0.9, 0.9)
        self.ed.set_tool("block")
        self.ed.click(150 / 400, 0.5)                  # a block zone over where the reach went
        self.assertEqual(self.ed.state()["kind"], "block")
        img = np.asarray(self.ed.render())
        self.assertLessEqual(int(img[20, 150, 1]), 160, "no green inside the block zone")


class PreviewWiringTest(unittest.TestCase):
    def test_the_preview_knows_the_editor(self):
        from studio.stages.splatting.preview import SplattingPreview
        self.assertIn("fillreach", SplattingPreview.EDITOR_OPS)
        self.assertEqual(SplattingPreview.EDITOR_HOOKS["fillreach"], "_dilreg_refresh")
        self.assertNotIn("holeshift", SplattingPreview.EDITOR_OPS)        # Hole Shift removed (user, 2026-12-03)
        qml = (REPO / "studio" / "qml" / "Studio" / "SplattingPage.qml").read_text(encoding="utf-8")
        self.assertIn("FillReachWindow { id: fillReachWin", qml)
        self.assertIn('case "Fill Reach": fillReachWin.openFor()', qml)





def _cuda():
    try:
        return torch.cuda.is_available()
    except Exception:
        return False


@unittest.skipUnless(_cuda(), "needs CUDA")
class RenderTest(unittest.TestCase):
    """The real Splatting batch on the small fixture (low-res: [mask | splat]): a sidecar with a Fill Reach box makes
    the written mask's holes reach further right inside the box, and nothing else changes."""

    def render(self, reach, both=False):
        import json, queue, shutil, tempfile, threading
        from studio.legacy import install
        install()
        sys.path.insert(0, str(Path(__file__).resolve().parent / "checks"))
        import _fixtures
        import cv2
        from core.common.sidecar_manager import SidecarConfigManager
        from core.splatting import BatchProcessor, ProcessingSettings
        from studio.stages.splatting import settings as S
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        fx = _fixtures.copy("small", tmp / "fx")
        (fx / "src" / "clipB.mp4").unlink()
        (fx / "depth" / "clipB_depth.mp4").unlink()
        side = {"max_disparity": 60}
        if reach is not None:
            side["fill_reach"] = reach
        (fx / "depth" / "clipA_depth.fssidecar").write_text(json.dumps(side))
        values = S.normalise({**S.DEFAULTS, "input_source_clips": str(fx / "src"),
                              "input_depth_maps": str(fx / "depth"), "output_splatted": str(tmp / "out"),
                              "enable_full_res": both, "enable_low_res": True, "multi_map": False,
                              "move_to_finished": False, "auto_convergence_mode": "Off"})
        settings = ProcessingSettings.from_config(S.config_for_run(values), **S.processing_overrides(values))
        BatchProcessor(queue.Queue(), threading.Event(), SidecarConfigManager()).run_batch_process(
            settings=settings, from_index=0, to_index=None, video_list=None)
        outs = sorted(o for o in (tmp / "out").rglob("*splatted2*") if o.suffix in (".mp4", ".mov", ".mkv"))
        self.assertTrue(outs, "no splat written")

        def read(path):
            cap = cv2.VideoCapture(str(path))
            cap.set(cv2.CAP_PROP_POS_FRAMES, 10)
            ok, frame = cap.read()
            cap.release()
            self.assertTrue(ok, str(path))
            w = frame.shape[1] // 2
            return frame[:, :w, 0] > 128, frame[:, w:]
        if both:
            return {("lowres" if "lowres" in o.parts else "hires"): read(o)[0] for o in outs}
        return read(outs[0])

    def test_the_written_mask_reaches_further_only_in_the_box(self):
        plain_mask, plain_pic = self.render(None)
        box = {"version": 1, "keyed": False, "keyframes": [{"frame": 0, "kind": "static", "boxes": [
            {"id": 1, "x": 0.0, "y": 0.0, "w": 0.5, "h": 1.0, "px": 40}]}]}
        mask, pic = self.render(box)
        h, w = mask.shape
        self.assertTrue(plain_mask.any(), "the fixture's splat has holes")
        added = mask & ~plain_mask
        self.assertGreater(int(added[:, : w // 2 + FR.px_at(40, w)].sum()), 50, "holes in the box reached further")
        self.assertEqual(int(added[:, w // 2 + FR.px_at(40, w) + 2:].sum()), 0, "nothing past the box's reach")
        self.assertFalse(bool((plain_mask & ~mask).any()), "no hole got smaller")
        self.assertLess(float(np.abs(pic.astype(np.int16) - plain_pic.astype(np.int16)).mean()), 1.0,
                        "the splat picture itself unchanged (encoder noise only)")

    def test_merging_s_hi_res_mask_keeps_the_original_holes(self):
        """user, 2026-11-24: "i want merging to not use fill reach holes ... so it covers over the extra inpaint
        hole" -- with a low-res splat made too, only it (what the inpainter reads) takes the reach; the hi-res
        splat, Merging's mask, keeps the original holes."""
        box = {"version": 1, "keyed": False, "keyframes": [{"frame": 0, "kind": "static", "boxes": [
            {"id": 1, "x": 0.0, "y": 0.0, "w": 0.5, "h": 1.0, "px": 40}]}]}
        plain = self.render(None, both=True)
        grown = self.render(box, both=True)
        self.assertEqual(set(grown), {"hires", "lowres"}, str(list(grown)))
        self.assertGreater(int((grown["lowres"] & ~plain["lowres"]).sum()), 50, "the low-res splat reaches further")
        diff = int((grown["hires"] ^ plain["hires"]).sum())
        self.assertLess(diff, max(5, int(plain["hires"].sum()) // 500), f"the hi-res mask changed by {diff} px")

    def test_a_depth_pick_runs_in_the_render(self):
        """A pick over the whole frame taking every depth: the render hands it the warp's depth and disparity, so
        the holes reach further -- without them a pick does nothing."""
        plain_mask, _ = self.render(None)
        pick = {"version": 1, "keyed": False, "keyframes": [{"frame": 0, "kind": "static", "boxes": [
            {"id": 1, "x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0, "px": 40, "kind": "depth", "depth": 0.5, "tol": 0.5}]}]}
        mask, _ = self.render(pick)
        self.assertGreater(int((mask & ~plain_mask).sum()), 50)
        lost = int((plain_mask & ~mask).sum())
        # Splatting renders aren't bit-identical run to run (the encoder, the warp's ties): a stray pixel or two
        self.assertLess(lost, max(5, int(plain_mask.sum()) // 500), f"{lost} hole px lost of {int(plain_mask.sum())}")



# ---- Track Person (user, 2026-11-25: "track a person so only their hole is ever highlighted throughout the whole
# clip"): a subject box picks the holes its tracked mask's person makes, and nothing at the same depth besides


def _twins(lib="np"):
    """_two_heads with head B at head A's depth (0.8, shifted 20 px too): a depth pick can't tell them apart.
    Returns (hole mask [1, 1, H, W], depth, disp, head A's source mask [H, W])."""
    h, w = 40, 400
    depth = np.full((h, w), 0.2, np.float32)
    depth[:, 100:140] = 0.8
    depth[:, 300:340] = 0.8
    disp = np.zeros((h, w), np.float32)
    disp[:, 100:140] = 20.0
    disp[:, 300:340] = 20.0
    landed = np.zeros((h, w), bool)
    for x in range(w):
        t = int(round(x - disp[0, x]))
        if 0 <= t < w:
            landed[:, t] = True
    hole = (~landed).astype(np.float32)
    a = np.zeros((h, w), bool)
    a[:, 100:140] = True
    m, d, p = hole[None, None], depth[None, None], disp[None, None]
    if lib == "torch":
        return torch.from_numpy(m), torch.from_numpy(d), torch.from_numpy(p), a
    return m, d, p, a


class _Masks:
    """SubjectMasks' reading side, in memory: box 1 is head A on frame 0 only."""
    def __init__(self, a):
        self.a = a

    def mask(self, box_id, frame, h, w):
        return self.a if (box_id == 1 and frame == 0) else None


def _subject(px=48):
    return FR.Box(1, 0.0, 0.0, 1.0, 1.0, px=px, kind="subject", points=((0.3, 0.5, 1),), pframe=0)


class SubjectTest(unittest.TestCase):
    def test_only_the_tracked_heads_hole_grows_not_the_twin_at_its_depth(self):
        for lib in ("np", "torch"):
            m, d, p, a = _twins(lib)
            reach = _one(_subject())
            reach.subjects = _Masks(a)
            o = np.asarray(FR.apply(m, [0], reach, depth=d, disp=p))[0, 0]
            self.assertEqual(o[20, 145], 1.0, f"{lib}: head A's hole reached further")
            self.assertEqual(o[20, 345], 0.0, f"{lib}: head B's, at the same depth, did not")
            pick = _one(FR.Box(2, 0.0, 0.0, 1.0, 1.0, px=48, kind="depth", depth=0.8, tol=0.05))
            o2 = np.asarray(FR.apply(m, [0], pick, depth=d, disp=p))[0, 0]
            self.assertEqual(o2[20, 345], 1.0, f"{lib}: (a depth pick takes both -- why the subject is needed)")

    def test_numpy_and_torch_agree_on_whose_hole_it_is(self):
        m, d, p, a = _twins()
        hole = m[0, 0] > 0.5
        mine = FR.occluder_is(hole, a, d[0, 0], p[0, 0])
        mt, dt, pt, _a = _twins("torch")
        mine_t = FR.occluder_is(mt[0, 0] > 0.5, a, dt[0, 0], pt[0, 0], lib=torch)
        np.testing.assert_array_equal(mine_t.numpy(), mine)
        self.assertTrue(mine[20, 125] and not mine[20, 325])

    def test_something_nearer_in_front_of_the_person_isnt_theirs(self):
        """A nearer thing over part of the person: where it lands it wins, so the hole beside IT isn't picked."""
        m, d, p, a = _twins()
        d, p = d.copy(), p.copy()
        a = a.copy()
        a[:, 300:340] = True                        # the mask (wrongly, or the person behind) covers B too...
        d[..., 300:340] = 0.9                       # ...but B is nearer, and wins where it lands
        hole = m[0, 0] > 0.5
        mine = FR.occluder_is(hole, a, d[0, 0], p[0, 0])
        self.assertTrue(mine[20, 125])
        self.assertTrue(mine[20, 325], "B is in the mask and nearest there: picked")
        a2 = np.zeros_like(a)
        a2[:, 100:140] = True
        a2[:, 300:320] = True                       # behind B's left half only: B (unmasked) lands nearest
        mine2 = FR.occluder_is(hole, a2, d[0, 0], p[0, 0])
        self.assertFalse(mine2[20, 325], "the hole right of B: B's own, not the masked thing behind it")

    def test_a_frame_without_the_person_picks_nothing(self):
        m, d, p, a = _twins()
        reach = FR.FillReach([FR.Keyframe(0, "static", [_subject()])])
        reach.subjects = _Masks(a)
        o = np.asarray(FR.apply(m, [7], reach, depth=d, disp=p))[0, 0]
        np.testing.assert_array_equal(o, m[0, 0])

    def test_never_tracked_picks_nothing(self):
        m, d, p, _a = _twins()
        o = np.asarray(FR.apply(m, [0], _one(_subject()), depth=d, disp=p))[0, 0]
        np.testing.assert_array_equal(o, m[0, 0])

    def test_the_sidecar_keeps_the_clicks_and_never_the_masks_file(self):
        reach = FR.FillReach([FR.Keyframe(0, "static", [_subject(30)])])
        d = reach.to_dict()
        box = d["keyframes"][0]["boxes"][0]
        self.assertEqual((box["kind"], box["points"], box["pframe"]), ("subject", [[0.3, 0.5, 1]], 0))
        back = FR.FillReach.from_dict(d)
        self.assertEqual(back.keyframes[0].boxes[0].points, ((0.3, 0.5, 1),))
        self.assertTrue(back.needs_depth(), "the render hands it depth and disparity")
        back2 = FR.FillReach.from_dict({**d, FR.SUBJECTS_FILE_KEY: "x.subjects.npz"})
        self.assertIsNotNone(back2.subjects)
        self.assertNotIn(FR.SUBJECTS_FILE_KEY, back2.to_dict())

    def test_a_keyed_glide_keeps_the_clicks(self):
        a = _subject()
        b = FR.Box(**{**a.to_dict(), "px": 90}).clean()
        reach = FR.FillReach([FR.Keyframe(0, "static", [a]), FR.Keyframe(10, "dynamic", [b])], keyed=True)
        mid = reach.boxes_at(5)[0]
        self.assertEqual((mid.kind, mid.points), ("subject", a.points))

    def test_the_masks_file_sits_above_finished_and_reads_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            side = os.path.join(tmp, "dep", "finished", "clip_depth.fssidecar")
            path = FR.subjects_path(side)
            self.assertEqual(path, os.path.join(tmp, "dep", "fill_reach", "clip_depth.subjects.npz"))
            m0 = np.zeros((9, 16), bool)
            m0[2:5, 3:8] = True
            FR.save_subject(path, 4, {0: m0, 1: None, 2: m0}, [(0.3, 0.4, 1), (0.6, 0.5, 0)])
            FR.save_subject(path, 7, {5: m0}, [(0.1, 0.1, 1)])
            s = FR.SubjectMasks(path)
            self.assertEqual(s.boxes(), [4, 7])
            self.assertEqual(s.frames(4), [0, 2])
            np.testing.assert_array_equal(s.raw(4, 2), m0)
            self.assertIsNone(s.raw(4, 1))
            self.assertEqual(s.tracked_points(4), [[0.3, 0.4, 1], [0.6, 0.5, 0]])
            big = s.mask(4, 0, 90, 160)
            self.assertEqual(big.shape, (90, 160))
            self.assertTrue(big[35, 60])
            FR.drop_subject(path, 4)
            self.assertEqual(FR.SubjectMasks(path).boxes(), [7])
            FR.drop_subject(path, 7)
            self.assertFalse(os.path.exists(path), "the last one gone: the file too")

    def test_the_render_copy_names_the_file_only_when_theres_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            side = os.path.join(tmp, "clip_depth.fssidecar")
            d = FR.FillReach([FR.Keyframe(0, "static", [_subject()])]).to_dict()
            self.assertIs(FR.with_subjects_file(d, side), d, "never tracked: as it was")
            FR.save_subject(FR.subjects_path(side), 1, {0: np.ones((4, 4), bool)}, [(0.5, 0.5, 1)])
            got = FR.with_subjects_file(d, side)
            self.assertEqual(got[FR.SUBJECTS_FILE_KEY], FR.subjects_path(side))
            self.assertNotIn(FR.SUBJECTS_FILE_KEY, d, "the sidecar's own dict untouched")
            boxes_only = FR.FillReach([FR.Keyframe(0, "static", [FR.Box(2, 0, 0, 0.5, 0.5)])]).to_dict()
            self.assertIs(FR.with_subjects_file(boxes_only, side), boxes_only, "no subject boxes: as it was")


class SubjectEditorTest(unittest.TestCase):
    def setUp(self):
        import json
        from studio.stages.splatting import editors
        self.tmp = tempfile.mkdtemp(prefix="fillreach_subj_")
        self.path = os.path.join(self.tmp, "clip_depth.fssidecar")
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({}, f)
        self.eng = _Engine(self.path)
        self.ed = editors.FillReach(self.eng)
        self.assertIsNone(self.ed.start())
        self.ed.set_tool("subject")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_click_starts_a_person_more_clicks_add_to_it_and_track_args_follow(self):
        self.ed.click(0.35, 0.5)
        self.ed.click(0.6, 0.4, 0)
        st = self.ed.state()
        self.assertEqual(st["kind"], "subject")
        sub = st["subject"]
        self.assertEqual((sub["clicks"], sub["pframe"], sub["trackedEver"]), (2, 0, False))
        self.assertEqual(sub["track"]["points"], [[0.35, 0.5, 1], [0.6, 0.4, 0]])
        self.assertEqual(sub["track"]["sidecar"], self.path)
        import json
        with open(self.path, encoding="utf-8") as f:
            saved = json.load(f)["fill_reach"]["keyframes"][0]["boxes"][0]
        self.assertEqual((saved["kind"], len(saved["points"])), ("subject", 2))

    def test_clicks_on_another_frame_start_over_there(self):
        self.ed.click(0.35, 0.5)
        self.eng.previewer.last_loaded_frame_index = 12
        self.ed.render()
        self.ed.click(0.4, 0.5)
        sub = self.ed.state()["subject"]
        self.assertEqual((sub["clicks"], sub["pframe"]), (1, 12))

    def test_a_first_right_click_makes_nothing(self):
        self.assertIn("left-click", self.ed.click(0.35, 0.5, 0))
        self.assertEqual(self.ed.state()["boxes"], 0)

    def test_tracked_then_clicked_again_says_track_again_and_delete_drops_the_masks(self):
        self.ed.click(0.35, 0.5)
        sid = self.ed.state()["subject"]["id"]
        FR.save_subject(FR.subjects_path(self.path), sid, {0: np.ones((9, 30), bool)}, [(0.35, 0.5, 1)])
        self.ed.reload_subjects()
        sub = self.ed.state()["subject"]
        self.assertEqual((sub["trackedEver"], sub["tracked"], sub["stale"]), (True, 1, False))
        self.ed.click(0.5, 0.5)
        self.assertTrue(self.ed.state()["subject"]["stale"])
        self.ed.delete_box()
        self.assertFalse(os.path.exists(FR.subjects_path(self.path)))

    def test_the_picture_marks_the_clicks(self):
        self.ed.click(0.5, 0.5)
        img = np.asarray(self.ed.render())
        r, g, b = (int(v) for v in img[45, 150])
        self.assertGreater(g, r, "a green dot on the person")

    def test_box_clicks_dont_land_on_the_whole_frame_person(self):
        self.ed.click(0.5, 0.5)
        self.ed.set_tool("reach")
        self.ed.click(0.1, 0.1)                    # deselect
        self.ed.click(105 / 300, 0.5)
        self.assertEqual(self.ed.state()["kind"], "reach", "a new box, not the person selected")


class SubjectTrackerTest(unittest.TestCase):
    def test_refused_before_any_gpu_work_without_a_clip_or_a_click(self):
        from studio.stages.splatting import subject_track as T
        self.assertIn("source video", T.why_not({"source": "", "sidecar": "x", "points": [[0.5, 0.5, 1]]}))
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
        try:
            self.assertIn("Click the person", T.why_not({"source": src, "sidecar": "x", "points": [[0.5, 0.5, 0]]}))
            tr = T.SubjectTracker()
            got = []
            tr.finished.connect(lambda ok, msg, box: got.append((ok, msg, box)))
            tr.track({"source": "", "sidecar": "x", "box": 3, "points": []})
            self.assertEqual(got[0][0], False)
            self.assertEqual(got[0][2], 3)
            self.assertFalse(tr.is_busy())
        finally:
            os.remove(src)

    def test_the_claim_keeps_splattings_preview(self):
        import inspect
        from studio import gpu_jobs
        self.assertIn("keep", inspect.signature(gpu_jobs.GpuJobs.claim).parameters)
        from studio.stages.splatting import subject_track as T
        self.assertIn('keep=("splatting",)', inspect.getsource(T.SubjectTracker.track))


if __name__ == "__main__":
    unittest.main()
