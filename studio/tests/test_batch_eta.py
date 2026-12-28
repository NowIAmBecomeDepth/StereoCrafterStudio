"""The whole job's ETA on Splatting and Merging (studio/batch_eta.py; user, 2026-12-12: "an overall eta to
splat and merge ... only an eta for more than 1 clip in a job"): the job's own seconds per frame x the
frames still to do, nothing until a clip has finished, nothing at all for a one-clip job."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio.batch_eta import BatchEta, clip_key, fit_pace  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def eta_for(clips, total=-1):
    clock = Clock()
    e = BatchEta(clock)
    e.begin(clips, total)
    return e, clock


class KeyTests(unittest.TestCase):
    def test_a_path_a_file_name_and_a_bare_name_are_one_clip(self):
        self.assertEqual(clip_key("C:/x/Clip_12.MP4"), clip_key("clip_12.mp4"))
        self.assertEqual(clip_key("A:\\x\\clip_12.mp4"), clip_key("clip_12"))
        self.assertNotEqual(clip_key("clip_12"), clip_key("clip_120"))
        self.assertEqual(clip_key("scene.v2"), "scene.v2", "only a video extension comes off")


class EstimateTests(unittest.TestCase):
    def test_one_clip_has_no_eta(self):
        e, clock = eta_for([("a.mp4", 40)])
        e.clip("a")
        clock.t += 10
        e.progress(None, 0.5)
        self.assertFalse(e.multi)
        self.assertEqual(e.eta(), -1.0)

    def test_nothing_until_the_first_clip_has_finished(self):
        e, clock = eta_for([("a.mp4", 40), ("b.mp4", 40)])
        self.assertEqual(e.eta(), -1.0)
        e.clip("a")
        clock.t += 5
        e.progress(None, 0.5)
        self.assertEqual(e.eta(), -1.0, "a clip's own overhead isn't in the pace until one has finished")

    def test_pace_times_the_frames_left_across_the_clips_to_come(self):
        e, clock = eta_for([("a.mp4", 20), ("b.mp4", 80), ("c.mp4", 40)])
        e.clip("a")
        clock.t += 10                      # 20 frames in 10 s: 0.5 s a frame
        e.clip("b")                        # a is done
        self.assertAlmostEqual(e.eta(), 0.5 * (80 + 40))
        clock.t += 20                      # b: a half of its 80 frames in 20 s -- still 0.5 s a frame
        e.progress(None, 0.5)
        self.assertAlmostEqual(e.eta(), 0.5 * (40 + 40))

    def test_it_settles_on_the_job_s_own_pace(self):
        e, clock = eta_for([("c%d" % i, 50) for i in range(10)])
        for i in range(10):                # every clip 1 s of overhead + 0.2 s a frame: 11 s a clip
            e.clip("c%d" % i)
            if i == 4:
                self.assertAlmostEqual(e.eta(), 11.0 * 6, places=6)    # 4 done in 44 s; 6 clips to go
            clock.t += 11
        e.finish()
        self.assertEqual(e.eta(), 0.0)

    def test_the_running_clip_s_frames_from_the_stage(self):
        e, clock = eta_for([("a", 0), ("b", 0), ("c", 0)])        # Upcoming Jobs hadn't counted them
        e.clip("a")
        e.set_frames(None, 30)
        clock.t += 30
        e.clip("b")
        e.set_frames(None, 30)
        self.assertAlmostEqual(e.eta(), 1.0 * (30 + 30), msg="an uncounted clip is taken at the mean")

    def test_the_stage_s_count_rules_when_the_plan_disagrees(self):
        # Upcoming Jobs lists 5 clips, but the batch runs 3 (say two were already finished)
        e, clock = eta_for([("a", 10), ("b", 10), ("c", 10), ("d", 10), ("e", 10)], total=0)
        self.assertFalse(e.multi, "no count from the stage yet: nothing shown")
        e.set_total(3)
        e.clip("a")
        clock.t += 10
        e.clip("b")
        self.assertAlmostEqual(e.eta(), 1.0 * 20, msg="two clips to go (b, c) at the mean frames, not four")

    def test_the_stage_s_count_alone_makes_it_one_clip(self):
        e, _clock = eta_for([("a", 10), ("b", 10)], total=0)
        e.set_total(1)
        self.assertFalse(e.multi)

    def test_skipped_clips_are_not_to_come(self):
        e, clock = eta_for([("a", 10), ("b", 10), ("c", 10), ("d", 10)])
        e.clip("a")
        clock.t += 10
        e.finish()
        e.set_done(3)                      # b and c skipped by the stage
        e.clip("d")
        self.assertAlmostEqual(e.eta(), 10.0)

    def test_clips_side_by_side(self):
        # High VRAM Mode: two jobs at once, each 10 frames in 10 s -> 2 frames a second
        e, clock = eta_for([("a", 10), ("b", 10), ("c", 10), ("d", 10)])
        e.start("a.mp4")
        e.start("b.mp4")
        clock.t += 10
        e.finish("a")
        e.finish("b")
        e.start("c.mp4")
        e.start("d.mp4")
        self.assertAlmostEqual(e.eta(), 10.0, msg="20 frames left at the 2 a second the two jobs make")
        clock.t += 5
        e.progress("c.mp4", 0.5)
        e.progress("d.mp4", 0.5)
        self.assertAlmostEqual(e.eta(), 5.0)

    def test_a_new_begin_forgets_the_last_job(self):
        e, clock = eta_for([("a", 10), ("b", 10)])
        e.clip("a")
        clock.t += 10
        e.clip("b")
        self.assertGreater(e.eta(), 0)
        e.begin([("x", 10), ("y", 10)])
        self.assertEqual(e.eta(), -1.0)


class ByClipTests(unittest.TestCase):
    """Merging's (user, 2026-12-28: "it originally said an hour and took 30 mins")."""

    def run_job(self, frames, seconds, prior=None):
        clock = Clock()
        e = BatchEta(clock, by_clip=True)
        e.begin([("c%d" % i, f) for i, f in enumerate(frames)])
        e.set_prior(prior)
        said = []
        for i, d in enumerate(seconds):
            e.clip("c%d" % i)
            said.append(e.eta())
            clock.t += d
            e.finish()
        return e, said

    def test_set_up_is_charged_by_the_clip(self):
        frames = [10, 100, 20, 400, 30, 300]                      # 8 s a clip + 0.2 s a frame
        secs = [8 + 0.2 * f for f in frames]
        e, said = self.run_job(frames, secs)
        self.assertEqual(said[0], -1.0, "nothing known yet")
        for i in range(2, len(frames)):
            self.assertAlmostEqual(said[i], sum(secs[i:]), places=6)
        a, b = e.learned()
        self.assertAlmostEqual(a, 8.0)
        self.assertAlmostEqual(b, 0.2)

    def test_an_earlier_job_s_pace_from_the_first_clip_on(self):
        frames = [100] * 20
        slow_start = [56] * 3 + [28] * 17                         # the opening clips at half speed
        _e, said = self.run_job(frames, slow_start, prior=(8.0, 0.2))
        self.assertAlmostEqual(said[0], 28 * 20)
        self.assertLess(said[1], 28 * 19 * 1.25, "one slow clip doesn't double it")
        _e, alone = self.run_job(frames, slow_start)
        self.assertAlmostEqual(alone[1], 56 * 19)

    def test_a_wrong_earlier_pace_gives_way(self):
        _e, said = self.run_job([100] * 30, [28] * 30, prior=(24.0, 0.6))
        self.assertLess(said[15], 28 * 15 * 1.6)
        self.assertLess(said[15] / (28 * 15), said[1] / (28 * 29))

    def test_few_or_instant_clips_teach_nothing(self):
        e, _ = self.run_job([100, 100], [28, 28])
        self.assertIsNone(e.learned())
        e, _ = self.run_job([100] * 5, [28, 28, 0.1, 0.1, 0.1])
        self.assertIsNone(e.learned())

    def test_a_running_clip_counts_as_far_as_it_is(self):
        clock = Clock()
        e = BatchEta(clock, by_clip=True)
        e.begin([("a", 100), ("b", 1000)])
        e.clip("a")
        clock.t += 50
        e.clip("b")
        clock.t += 300                                            # b runs slower: 1 s a frame by now
        e.progress(None, 0.3)
        self.assertGreater(e.eta(), 0.5 * 700 * 1.2)
        self.assertLessEqual(e.eta(), 700)

    def side_by_side(self, jobs, at_once, prior=None):
        """20 clips of 100 frames, 40 s each, `at_once` running together though `jobs` were asked for."""
        clock = Clock()
        e = BatchEta(clock, by_clip=True)
        e.begin([("c%d" % i, 100) for i in range(20)])
        e.set_jobs(jobs)
        e.set_prior(prior)
        said = []
        for i in range(0, 20, at_once):
            for k in range(i, i + at_once):
                e.start("c%d" % k)
            said.append(e.eta())
            clock.t += 40
            for k in range(i, i + at_once):
                e.finish("c%d" % k)
        return e, said

    def test_clips_side_by_side_share_the_jobs(self):
        e, said = self.side_by_side(4, 4, prior=(10.0, 0.3))
        for i, s in enumerate(said):
            self.assertAlmostEqual(s, 40 * (5 - i), places=5)
        self.assertAlmostEqual(sum(x * y for x, y in zip(e.learned(), (1, 100))), 40.0)

    def test_fewer_at_once_than_asked_for(self):
        _e, said = self.side_by_side(4, 2)
        self.assertEqual(said[0], -1.0)
        self.assertAlmostEqual(said[5], 40 * 5)

    def test_never_less_than_the_longest_running_clip(self):
        e = BatchEta(Clock(), by_clip=True)
        e.begin([("a", 1000), ("b", 10)])
        e.set_jobs(4)
        e.set_prior((0.0, 1.0))
        e.start("a")
        e.start("b")
        self.assertAlmostEqual(e.eta(), 1000)

    def test_the_fit_is_never_negative(self):
        for rows in ([(10, 5, 1), (100, 90, 1)], [(10, 50, 1), (100, 20, 1)], [(10, 5, 1)]):
            a, b = fit_pace(rows)
            self.assertGreaterEqual(a, 0)
            self.assertGreaterEqual(b, 0)
        self.assertIsNone(fit_pace([]))


if __name__ == "__main__":
    unittest.main()
