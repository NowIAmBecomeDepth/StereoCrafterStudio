"""Auto Convert's run file (studio/autoconvert/journal.py): create / load, the re-plan once Scene Cut has
made the clips, todo() after part of a stage, a failed clip skipped downstream, finish_step refusing while
clips are pending, a crash mid-step resumed from disk to the end in both orders, a broken or newer run file
moved aside, no temp files left, and the summary's counts. Every run lives in a temp folder."""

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
from studio.autoconvert import journal as J  # noqa: E402
from studio.autoconvert.plan import CLIP_STAGES, Options  # noqa: E402

FIVE = ["s05", "s01", "s04", "s02", "s03"]


class JournalTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="autoconvert-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.project = os.path.join(self.tmp, "Movie")

    def options(self, **kw):
        kw.setdefault("source", os.path.join(self.tmp, "movie.mkv"))
        kw.setdefault("project_dir", self.project)
        return Options(**kw)

    def new(self, clips=None, **kw):
        j = J.Journal.create(self.options(**kw))
        if clips is not None:
            j.begin_step(0)
            self.assertTrue(j.finish_step(0))
            j.set_clips(clips)
        return j

    def on_disk(self):
        with open(os.path.join(self.project, J.RUN_FILE), encoding="utf-8") as f:
            return json.load(f)


class CreateLoadTest(JournalTestBase):
    def test_create_writes_a_ready_run_with_only_scenecut(self):
        j = self.new()
        self.assertEqual(j.path, os.path.join(self.project, J.RUN_FILE))
        self.assertTrue(J.Journal.exists(self.project))
        self.assertEqual(j.state, "ready")
        self.assertEqual([s["stage"] for s in j.steps()], ["scenecut"])
        data = self.on_disk()
        self.assertEqual(data["format"], J.FORMAT)
        self.assertEqual(data["state"], "ready")
        self.assertIsNone(data["clips"])

    def test_create_refuses_bad_options_and_an_existing_run(self):
        with self.assertRaises(ValueError):
            J.Journal.create(self.options(auto_min=90.0))
        self.assertFalse(J.Journal.exists(self.project))
        self.new()
        with self.assertRaises(ValueError):
            J.Journal.create(self.options())
        J.Journal.create(self.options(order="groups"), replace=True)
        self.assertEqual(J.Journal.load(self.project).options.order, "groups")

    def test_load_round_trip(self):
        j = self.new(FIVE, order="groups", group_size=2, on_fail="stop")
        j.begin_step(1)
        j.mark_clip("depthcrafter", "s05", "done")
        j.mark_clip("depthcrafter", "s01", "failed", "out of memory")
        back = J.Journal.load(self.project)
        self.assertEqual(back.options, j.options)
        self.assertEqual(back.clips, FIVE)
        self.assertEqual(back.steps(), j.steps())
        self.assertEqual(back.clip_status("depthcrafter", "s01")["error"], "out of memory")
        self.assertEqual(back.state, "running")
        self.assertTrue(back.should_stop_after_failure())
        self.assertEqual(back.summary()["stages"], j.summary()["stages"])

    def test_no_run_file(self):
        self.assertIsNone(J.Journal.load(self.project))
        self.assertFalse(J.Journal.exists(self.project))

    def test_a_broken_run_file_is_moved_aside(self):
        os.makedirs(self.project)
        path = os.path.join(self.project, J.RUN_FILE)
        for content in ('{"format": 1, "state": "runn', json.dumps([1, 2]), json.dumps({"format": 1})):
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            with self.assertLogs("studio.autoconvert.journal", "WARNING"):
                self.assertIsNone(J.Journal.load(self.project))
            self.assertFalse(os.path.exists(path))
            with open(path + ".bad", encoding="utf-8") as f:
                self.assertEqual(f.read(), content)

    def test_a_newer_format_is_moved_aside(self):
        self.new(FIVE)
        data = self.on_disk()
        data["format"] = J.FORMAT + 1
        with open(os.path.join(self.project, J.RUN_FILE), "w", encoding="utf-8") as f:
            json.dump(data, f)
        with self.assertLogs("studio.autoconvert.journal", "WARNING") as logs:
            self.assertIsNone(J.Journal.load(self.project))
        self.assertIn("newer", "\n".join(logs.output))
        self.assertTrue(os.path.isfile(os.path.join(self.project, J.RUN_FILE + ".bad")))
        self.assertFalse(J.Journal.exists(self.project))

    def test_junk_options_in_the_file_are_repaired(self):
        self.new(FIVE)
        data = self.on_disk()
        data["options"]["order"] = "sideways"
        data["options"]["future_knob"] = 3
        with open(os.path.join(self.project, J.RUN_FILE), "w", encoding="utf-8") as f:
            json.dump(data, f)
        with self.assertLogs("studio.autoconvert.plan", "WARNING"):
            back = J.Journal.load(self.project)
        self.assertEqual(back.options.order, "per_stage")
        self.assertEqual(back.clips, FIVE)

    def test_no_temp_files_left_behind(self):
        j = self.new(FIVE)
        for clip in FIVE:
            j.mark_clip("depthcrafter", clip, "done")
        j.request_pause()
        j.paused()
        self.assertEqual(sorted(os.listdir(self.project)), [J.RUN_FILE])

    def test_the_log_keeps_the_last_200(self):
        j = self.new(FIVE)
        for _ in range(150):
            j.mark_clip("depthcrafter", "s01", "failed", "again")
            j.mark_clip("depthcrafter", "s01", "skipped")
        log = J.Journal.load(self.project).log()
        self.assertEqual(len(log), J.LOG_LIMIT)
        self.assertEqual(log[-1]["text"], "s01 skipped in depthcrafter.")
        self.assertIn("time", log[-1])


class PlanningTest(JournalTestBase):
    def test_set_clips_plans_the_rest_and_keeps_scenecut(self):
        j = self.new(FIVE, order="groups", group_size=2)
        steps = j.steps()
        self.assertEqual(len(steps), 1 + 3 * 5 + 1)
        self.assertEqual(steps[0]["status"], "done")
        self.assertTrue(all(s["status"] == "pending" for s in steps[1:]))
        self.assertEqual(steps[1], {"index": 1, "stage": "depthcrafter", "clips": ["s05", "s01"], "group": 1,
                                    "status": "pending"})
        self.assertEqual(steps[-1]["stage"], "final")
        self.assertEqual(self.on_disk()["steps"], steps)

    def test_set_clips_again(self):
        j = self.new(FIVE)
        before = self.on_disk()["updated"], j.steps()
        j.set_clips(list(FIVE))
        self.assertEqual((self.on_disk()["updated"], j.steps()), before, "the same list is a no-op")
        j.set_clips(["a", "b"])            # nothing started yet: a re-plan is fine
        self.assertEqual(j.clips, ["a", "b"])
        j.begin_step(1)
        with self.assertRaises(ValueError):
            j.set_clips(FIVE)
        j.set_clips(["a", "b"])            # still a no-op
        with self.assertRaises(ValueError):
            j.set_clips(["x", "x"])

    def test_a_clip_marked_counts_as_started(self):
        j = self.new(FIVE)
        j.mark_clip("depthcrafter", "s05", "done")
        with self.assertRaises(ValueError):
            j.set_clips(["a"])

    def test_unknown_clip_or_stage_or_status(self):
        j = self.new(FIVE)
        with self.assertRaises(ValueError):
            j.mark_clip("depthcrafter", "nope", "done")
        with self.assertRaises(ValueError):
            j.mark_clip("final", "s05", "done")
        with self.assertRaises(ValueError):
            j.mark_clip("depthcrafter", "s05", "great")


class StepsTest(JournalTestBase):
    def test_todo_after_partial_progress(self):
        j = self.new(FIVE)
        step = j.next_step()
        self.assertEqual((step["index"], step["stage"]), (1, "depthcrafter"))
        j.begin_step(1)
        j.mark_clip("depthcrafter", "s05", "done")
        j.mark_clip("depthcrafter", "s04", "done")
        self.assertEqual(j.todo(step), ["s01", "s02", "s03"])
        self.assertEqual(j.todo(1), ["s01", "s02", "s03"])
        self.assertEqual(j.todo(0), [], "scenecut has no clips of its own")
        self.assertEqual(j.next_step()["status"], "running")

    def test_finish_step_refuses_while_clips_pending(self):
        j = self.new(FIVE)
        j.begin_step(1)
        for clip in FIVE[:4]:
            j.mark_clip("depthcrafter", clip, "done")
        self.assertFalse(j.finish_step(1))
        self.assertEqual(j.steps()[1]["status"], "running")
        j.mark_clip("depthcrafter", "s03", "failed", "bad frame")
        self.assertTrue(j.finish_step(1))
        self.assertEqual(j.steps()[1]["status"], "done")
        self.assertEqual(j.next_step()["stage"], "prepare")
        with self.assertRaises(ValueError):
            j.begin_step(1)

    def test_a_failed_clip_is_skipped_downstream(self):
        j = self.new(FIVE)
        j.begin_step(1)
        for clip in FIVE:
            j.mark_clip("depthcrafter", clip, "failed" if clip == "s01" else "done", "no depth" if clip == "s01" else "")
        self.assertTrue(j.finish_step(1))
        self.assertEqual(j.todo(2), ["s05", "s04", "s02", "s03"])
        entry = j.clip_status("prepare", "s01")
        self.assertEqual(entry["status"], "skipped")
        self.assertIn("depthcrafter", entry["error"])
        j.begin_step(2)
        for clip in j.todo(2):
            j.mark_clip("prepare", clip, "done")
        self.assertTrue(j.finish_step(2))
        # Never met by todo(): finish_step still records the skip and lets the step end.
        j.begin_step(3)
        for clip in ["s05", "s04", "s02", "s03"]:
            j.mark_clip("splatting", clip, "done")
        self.assertTrue(j.finish_step(3))
        self.assertEqual(j.clip_status("splatting", "s01")["status"], "skipped")

    def test_skip_policy(self):
        self.assertFalse(self.new().should_stop_after_failure())


class StateTest(JournalTestBase):
    def test_pause_resume_stop(self):
        j = self.new(FIVE)
        j.resume()
        self.assertEqual(j.state, "running")
        j.request_pause()
        self.assertEqual(self.on_disk()["state"], "pausing")
        j.paused()
        self.assertEqual(J.Journal.load(self.project).state, "paused")
        j.resume()
        self.assertEqual(j.state, "running")
        j.stop()
        self.assertEqual(j.state, "stopped")
        with self.assertRaises(ValueError):
            j.request_pause()
        j.finished()
        self.assertEqual(self.on_disk()["state"], "finished")
        with self.assertRaises(ValueError):
            j.resume()


class CrashResumeTest(JournalTestBase):
    def run_to_the_end(self, order):
        j = self.new(None, order=order, group_size=2)
        worked = []
        crashed = False
        while True:
            step = j.next_step()
            if step is None:
                break
            j.begin_step(step["index"])
            if step["stage"] == "scenecut":
                self.assertTrue(j.finish_step(step["index"]))
                j.set_clips(FIVE)
                continue
            for clip in j.todo(step):
                worked.append((step["stage"], clip))
                failed = step["stage"] == "splatting" and clip == "s04"
                j.mark_clip(step["stage"], clip, "failed" if failed else "done", "boom" if failed else "")
                if not crashed and step["stage"] == "prepare":
                    # Power cut after the first clip of prepare: the next Studio reads the run file.
                    crashed = True
                    del j
                    j = J.Journal.load(self.project)
                    self.assertEqual(j.state, "running")
                    j.request_pause()
                    j.paused()
                    j.resume()
                    again = j.next_step()
                    self.assertEqual((again["stage"], again["status"]), ("prepare", "running"))
                    self.assertEqual(len(j.todo(again)), len(again["clips"]) - 1)
                    break
            else:
                self.assertTrue(j.finish_step(step["index"]))
        self.assertTrue(crashed)
        j.finished()
        s = J.Journal.load(self.project).summary()
        self.assertEqual(s["state"], "finished")
        self.assertEqual(s["steps_done"], s["steps_total"])
        self.assertEqual(s["clips_total"], 5)
        self.assertEqual(s["clips_finished"], 4)
        self.assertEqual(s["stages"]["prepare"], {"done": 5, "failed": 0, "skipped": 0, "pending": 0})
        self.assertEqual(s["stages"]["splatting"], {"done": 4, "failed": 1, "skipped": 0, "pending": 0})
        self.assertEqual(s["stages"]["merging"], {"done": 4, "failed": 0, "skipped": 1, "pending": 0})
        self.assertEqual(s["failed"], [{"clip": "s04", "stage": "splatting", "error": "boom"}])
        self.assertEqual(len(worked), len(set(worked)), "no clip worked twice in a stage")
        self.assertEqual(len(worked), 5 + 5 + 5 + 4 + 4, "s04 failed splatting: never inpainted or merged")
        return j

    def test_per_stage(self):
        self.run_to_the_end("per_stage")

    def test_groups(self):
        self.run_to_the_end("groups")


class SummaryTest(JournalTestBase):
    def test_counts_mid_run(self):
        j = self.new(FIVE, order="groups", group_size=2)
        s = j.summary()
        self.assertEqual((s["state"], s["stage"], s["group"], s["group_count"]), ("running", "depthcrafter", 1, 3))
        self.assertEqual(s["clips_total"], 5)
        self.assertEqual(s["clips_finished"], 0)
        for stage in CLIP_STAGES:
            self.assertEqual(s["stages"][stage], {"done": 0, "failed": 0, "skipped": 0, "pending": 5})
        j.begin_step(1)
        j.mark_clip("depthcrafter", "s05", "done")
        j.mark_clip("depthcrafter", "s01", "failed", "too dark")
        s = j.summary()
        self.assertEqual(s["stages"]["depthcrafter"], {"done": 1, "failed": 1, "skipped": 0, "pending": 3})
        self.assertEqual(s["stages"]["merging"], {"done": 0, "failed": 0, "skipped": 1, "pending": 4})
        self.assertEqual(s["failed"], [{"clip": "s01", "stage": "depthcrafter", "error": "too dark"}])
        self.assertEqual((s["steps_done"], s["steps_total"]), (1, 17))

    def test_before_scene_cut(self):
        s = self.new().summary()
        self.assertEqual((s["stage"], s["group_count"], s["clips_total"], s["clips_finished"]), ("scenecut", 0, 0, 0))
        self.assertEqual(s["stages"]["merging"]["pending"], 0)

    def test_per_stage_has_no_groups(self):
        s = self.new(FIVE).summary()
        self.assertEqual((s["group"], s["group_count"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
