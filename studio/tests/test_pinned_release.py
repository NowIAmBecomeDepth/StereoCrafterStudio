"""Releasing Inpainting V2 gives back the pinned RAM PyTorch keeps cached (2026-11-23: Edge Fill with
Inpainting V2 failed with CUDA out of memory -- Studio had released its V2 engine, but empty_cache() leaves
MMGP's ~13 GB of page-locked RAM cached in the process, and Edge Fill's V2 child couldn't pin its weights).

    python -m unittest studio.tests.test_pinned_release
"""

from __future__ import annotations

import gc
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data

MB = 2 ** 20


class PinnedReleaseTests(unittest.TestCase):
    def test_cached_pinned_memory_goes_back(self):
        import psutil
        import torch
        if not torch.cuda.is_available():
            self.skipTest("needs CUDA")
        from core.common import gpu_utils
        proc = psutil.Process()
        torch.cuda.init()
        before = proc.memory_info().private
        t = torch.empty(512 * MB, dtype=torch.uint8, pin_memory=True)
        del t
        gc.collect()
        torch.cuda.empty_cache()
        cached = proc.memory_info().private
        self.assertGreater(cached - before, 400 * MB, "the freed pinned block wasn't cached (nothing to test)")
        gpu_utils.release_pinned_memory()
        self.assertGreater(cached - proc.memory_info().private, 400 * MB, "the cached pinned RAM stayed")


class ControllerReleaseTests(unittest.TestCase):
    def controller_release(self, holds: bool, busy: bool = False):
        from studio.stages.inpainting_v2.controller import InpaintingV2Controller as C
        runner = SimpleNamespace(holds_gpu=lambda: holds, release_gpu=mock.Mock())
        fake = SimpleNamespace(_runner=runner, is_busy=lambda: busy)
        with mock.patch("core.common.gpu_utils.release_pinned_memory") as pinned:
            C.releaseGpu(fake)
        runner.release_gpu.assert_called_once()
        return pinned.call_count

    def test_release_gives_back_the_pinned_ram(self):
        self.assertEqual(self.controller_release(holds=True), 1)

    def test_nothing_loaded_nothing_to_give_back(self):
        self.assertEqual(self.controller_release(holds=False), 0)

    def test_not_while_it_runs(self):
        self.assertEqual(self.controller_release(holds=True, busy=True), 0)


class AfterBatchTests(unittest.TestCase):
    """user, 2026-11-24: "v2 should have released it, theres no job running" -- after a batch Studio still held
    36 GB (the engine stays loaded for the next Start, as v1 did)."""

    def fake(self, busy_for: int = 0, holds: bool = True, phase: str = "idle"):
        from studio.stages.inpainting_v2.controller import InpaintingV2Controller as C, Phase
        state = {"busy": busy_for}

        def is_busy():
            state["busy"] -= 1
            return state["busy"] >= 0
        runner = SimpleNamespace(is_busy=is_busy, holds_gpu=lambda: holds)
        fake = SimpleNamespace(_runner=runner, _phase=phase, releaseGpu=mock.Mock(),
                               RELEASE_TRIES=C.RELEASE_TRIES, RELEASE_POLL_MS=C.RELEASE_POLL_MS)
        fake._release_after_batch = lambda tries=0: C._release_after_batch(fake, tries)
        return fake

    def run_timers(self, fake):
        """QTimer.singleShot run at once."""
        with mock.patch("studio.stages.inpainting_v2.controller.QTimer.singleShot", side_effect=lambda ms, fn: fn()):
            fake._release_after_batch()

    def test_the_batch_ends_the_engine_goes(self):
        f = self.fake()
        self.run_timers(f)
        f.releaseGpu.assert_called_once()

    def test_it_waits_for_the_batch_thread_to_end(self):
        f = self.fake(busy_for=5)
        self.run_timers(f)
        f.releaseGpu.assert_called_once()

    def test_a_new_start_meanwhile_keeps_it(self):
        f = self.fake(phase="running")
        self.run_timers(f)
        f.releaseGpu.assert_not_called()

    def test_nothing_loaded_nothing_to_do(self):
        f = self.fake(holds=False)
        self.run_timers(f)
        f.releaseGpu.assert_not_called()

    def test_running_false_releases(self):
        from studio.stages.inpainting_v2.controller import InpaintingV2Controller as C, Phase
        fake = SimpleNamespace(_phase=Phase.RUNNING, _release_after_batch=mock.Mock())
        fake._go = lambda ph: setattr(fake, "_phase", ph)
        C._runner_running(fake, False)
        fake._release_after_batch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
