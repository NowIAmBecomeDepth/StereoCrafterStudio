"""The clips a queued stage takes (user, 2026-12-28: "make queue after take only the previous job's clips");
the whole queue runs in checks/check_stage_queue.py."""
import re
import types
import unittest
from collections import Counter
from pathlib import Path

import studio.tests  # noqa: F401  (settings into a temp folder)
from studio import marker_run, stage_queue as Q

STAGES = Path(Q.__file__).parent / "stages"


class FakeList:
    def __init__(self, paths, archived=()):
        self._paths, self._archived = list(paths), set(archived)

    def _key(self, p):
        return p


class NoteTest(unittest.TestCase):
    def test_every_stage_notes_its_clips(self):
        for s in ("depthcrafter", "vda", "dvd", "h3", "blend", "splatting", "inpainting", "inpainting_v2"):
            text = (STAGES / s / "controller.py").read_text(encoding="utf-8")
            self.assertEqual(Counter(re.findall(r"^ +(note_clips)\(self", text, re.M))["note_clips"], 1, s)

    def test_a_new_job_replaces_the_last_ones(self):
        ctl = types.SimpleNamespace()
        Q.note_clips(ctl, ["a.mp4", "b.mp4"]); Q.note_clips(ctl, ["c.mp4"])
        self.assertEqual(ctl._run_clips, ["c.mp4"])

    def test_a_colours_chapters_add_up(self):
        ctl = types.SimpleNamespace(_run_clips=["old.mp4"])
        marker_run._chains[id(ctl)] = types.SimpleNamespace()
        try:
            Q.note_clips(ctl, ["a.mp4"]); Q.note_clips(ctl, ["b.mp4"])
        finally:
            del marker_run._chains[id(ctl)]
        self.assertEqual(ctl._run_clips, ["a.mp4", "b.mp4"])

    def test_show_finished_rows_are_not_waiting(self):
        self.assertEqual(Q.waiting_clips(FakeList(["a", "b"], ["b"])), ["a"])


class TakeTest(unittest.TestCase):
    def carry(self, key, paths, had=None):
        q = Q.StageQueue.__new__(Q.StageQueue)
        q._carry = had
        ctl = types.SimpleNamespace(_run_clips=paths, _chapter_num=4)
        return Q.StageQueue._carry_on(q, Q.Step(key, key, ctl))

    def test_splats_go_by_their_clip(self):
        had = {"clips": ["X:/src/shot1.mp4"]}
        got = self.carry("inpainting", ["Y:/lowres/shot1_640_splatted2.mp4", "Y:/lowres/shot2_640_splatted2.mp4"], had)
        self.assertEqual(got["clips"], ["X:/src/shot1.mp4", "shot2.mp4"])
        self.assertEqual(got["num"], 4)

    def test_unknown_clips_start_the_page_as_before(self):
        self.assertIsNone(self.carry("splatting", None))
        self.assertIsNone(self.carry("splatting", []))

    def test_a_colour_takes_only_those_rows(self):
        q = Q.StageQueue.__new__(Q.StageQueue)
        q._carry = {"clips": ["X:/src/Shot1.mp4"]}
        for key, rows in (("splatting", ["Z/shot1.mp4", "Z/shot10.mp4"]),
                          ("inpainting", ["Z/shot1_640_splatted2.mp4", "Z/shot10_640_splatted2.mp4"]),
                          ("merging", ["Z/shot1_640_inpainted_right_eye.mp4", "Z/shot10_640_inpainted_right_eye.mp4"])):
            ctl = types.SimpleNamespace(_marker_queue=FakeList(rows))
            self.assertEqual(Q.StageQueue._marker_rows(q, Q.Step(key, key, ctl)), rows[:1], key)


if __name__ == "__main__":
    unittest.main()
