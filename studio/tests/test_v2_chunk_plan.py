"""Inpainting V2's chunk plan (engine.plan_next_chunk): no tiny last chunk.

User, 2026-11-22: "jarring black infill at the very end" of normansout00091084 -- 54 frames ran as
[0:53] then [45:54], one new frame made in a 9-frame chunk, and it popped. The last chunk is now padded
(frames past the end read as the last frame and dropped) and a chunk never leaves a short tail.

The function is read out of the generated engine.py with ast, so this needs no torch.
"""
from __future__ import annotations

import ast
import unittest
from pathlib import Path
import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data

ENGINE = Path(__file__).resolve().parents[1] / "stages" / "inpainting_v2" / "engine.py"


def _load_plan():
    src = ENGINE.read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "plan_next_chunk")
    ns: dict = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(ENGINE), "exec"), ns)
    return ns["plan_next_chunk"]


plan_next_chunk = _load_plan()


def walk(total, chunk=81, overlap=10, vsft=4):
    """The engine loop's walk: (start, length, new frames) per chunk, as run_inpaint takes them."""
    out, done = [], 0
    while done < total:
        start, length = plan_next_chunk(done, total, chunk, overlap, vsft)
        new = min(start + length, total) - done
        assert new > 0, (total, done, start, length)
        assert start <= done, "a chunk may not skip frames"
        assert done - start <= chunk, "context outside the rolling history"
        out.append((start, length, new))
        done += new
        assert len(out) < 1000
    return out


class ChunkPlanTest(unittest.TestCase):
    def test_a_clip_that_fits_one_chunk_runs_as_one(self):
        """54 frames: one chunk of 57 (3 repeats), not [0:53] + a 1-frame tail. Fails on the old plan."""
        self.assertEqual(walk(54), [(0, 57, 54)])
        self.assertEqual(walk(50), [(0, 53, 50)])

    def test_no_short_last_chunk(self):
        """85 frames (Peter's New Job): the old plan made [0:81] + [72:85] with 4 new frames."""
        plan = walk(85)
        self.assertGreaterEqual(plan[-1][2], 20, plan)

    def test_every_length_valid_and_within_the_chunk(self):
        for chunk, overlap in ((81, 10), (81, 0), (81, 1), (49, 8), (33, 16), (80, 10), (9, 4)):
            limit = ((chunk - 1) // 4) * 4 + 1
            for total in range(1, 700):
                plan = walk(total, chunk, overlap)
                self.assertEqual(sum(p[2] for p in plan), total)
                for start, length, new in plan:
                    self.assertEqual(length % 4, 1, (chunk, overlap, total, plan))
                    self.assertLessEqual(length, limit, (chunk, overlap, total, plan))
                    self.assertLessEqual(start + length - total, 3, "pads at most one latent frame")
                if len(plan) > 1 and chunk >= 33:  # a 9-frame chunk has no room to split
                    self.assertGreaterEqual(plan[-1][2], min(limit, max(16, chunk // 4)) - overlap - 3,
                                            (chunk, overlap, total, plan))

    def test_long_clips_still_step_by_the_overlap(self):
        """The middle chunks are unchanged: full length, overlap 10."""
        plan = walk(508)
        self.assertEqual(plan[0][:2], (0, 81))
        self.assertEqual(plan[1][:2], (71, 81))


if __name__ == "__main__":
    unittest.main()
