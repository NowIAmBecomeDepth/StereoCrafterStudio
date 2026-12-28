"""GpuJobs.claim when a stage's holds_gpu() or release_gpu() raises (bug sweep
2026-10-09, A2): it was a log line only -- read as "holds nothing", or left out
of the restore, and the job started with the memory still held.

    python -m unittest studio.tests.test_gpu_claim
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from PySide6.QtCore import QCoreApplication  # noqa: E402

_app = QCoreApplication.instance() or QCoreApplication(sys.argv)


class Stage:
    def __init__(self, holds=True, holds_raises=False, release_raises=False):
        self._holds, self._hr, self._rr = holds, holds_raises, release_raises
        self.released = self.restored = 0

    def is_busy(self):
        return False

    def holds_gpu(self):
        if self._hr:
            raise RuntimeError("engine mid-teardown")
        return self._holds

    def release_gpu(self):
        self.released += 1
        if self._rr:
            raise RuntimeError("CUDA error: an illegal memory access")

    def restore_gpu(self):
        self.restored += 1


class ClaimTests(unittest.TestCase):
    def jobs(self, *stages):
        from studio.gpu_jobs import GpuJobs
        j = GpuJobs()
        self.warned = []
        j.warned.connect(lambda t, m: self.warned.append(m))
        j.register("claimant", "Claimant", Stage(holds=False))
        for i, s in enumerate(stages):
            j.register(f"s{i}", f"Stage {i}", s)
        return j

    def test_a_raising_holds_gpu_is_still_released(self):
        s = Stage(holds_raises=True)
        self.assertTrue(self.jobs(s).claim("claimant"))
        self.assertEqual(s.released, 1)

    def test_a_failed_release_warns_and_is_restored_later(self):
        s = Stage(release_raises=True)
        j = self.jobs(s)
        self.assertTrue(j.claim("claimant"))
        self.assertEqual(len(self.warned), 1)
        self.assertIn("Stage 0", self.warned[0])
        self.assertIn("illegal memory access", self.warned[0])
        self.assertIn(s, j._restore)

    def test_a_clean_release_says_nothing(self):
        self.assertTrue(self.jobs(Stage()).claim("claimant"))
        self.assertEqual(self.warned, [])


class Owner:
    """A job that isn't a stage (Auto Convert's steps): busy while its thread runs."""
    busy = False

    def is_busy(self):
        return self.busy


class GuestClaimTests(unittest.TestCase):
    """Auto Convert's own steps claim the GPU (user, 2026-11-19: choosing each scene's 3D settings and the final
    join ran unclaimed, so a stage job started by hand competed with them)."""

    def setUp(self):
        from studio.gpu_jobs import GpuJobs
        self.j = GpuJobs()
        self.refused = []
        self.j.refused.connect(lambda t, m: self.refused.append(m))
        self.preview = Stage()                      # a stage holding the GPU (its preview)
        self.j.register("splatting", "Splatting", self.preview)
        # a claim's start time is kept module-wide (outcome's "Took ..."): none of ours left for another test
        from studio import gpu_jobs
        self.addCleanup(lambda: [gpu_jobs._claimed_at.pop(k, None)
                                 for k in ("splatting", "autoconvert_prepare", "autoconvert_final")])

    def test_the_previews_let_go_and_a_stage_is_refused_while_it_runs(self):
        owner = Owner()
        self.assertTrue(self.j.claim("autoconvert_prepare", owner, name="Auto Convert (3D settings)"))
        self.assertEqual(self.preview.released, 1)
        owner.busy = True
        self.assertEqual(self.j.running()[1], "Auto Convert (3D settings)")
        self.assertFalse(self.j.claim("splatting"), "a stage started by hand ran beside it")
        self.assertIn("Auto Convert (3D settings)", self.refused[-1])
        self.j._check_finished(); self.j._check_finished()
        self.assertEqual(self.preview.restored, 0, "the previews came back mid-step")
        owner.busy = False
        self.j._check_finished()
        self.assertEqual(self.preview.restored, 1, "the previews never came back")
        self.assertIsNone(self.j.running())
        self.assertTrue(self.j.claim("splatting"))

    def test_the_same_owner_again_is_one_entry(self):
        owner = Owner()
        for _ in range(3):
            self.assertTrue(self.j.claim("autoconvert_final", owner, name="Auto Convert (join)"))
        self.assertEqual(len(self.j._guests), 1)

    def test_a_stage_claiming_is_no_guest(self):
        self.assertTrue(self.j.claim("splatting", self.preview, name="Splatting"))
        self.assertEqual(self.j._guests, [])


if __name__ == "__main__":
    unittest.main()
