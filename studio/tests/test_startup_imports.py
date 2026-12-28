"""Startup without torch (user, 2026-12-04: "how else can we make ui navigation and startup faster"): Studio's own
code imports in under a second -- torch, moviepy and decord load when first used (the preview's thread, a job, the
preload after the window shows) -- and torch still comes before decord wherever decord is imported from (decord
first segfaults). Each case runs in a fresh interpreter: sys.modules is the thing under test."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data

REPO = Path(__file__).resolve().parents[2]


def _run(code: str) -> str:
    env_code = ("import os, sys; os.environ['QT_QPA_PLATFORM'] = 'offscreen'; os.environ['CUDA_VISIBLE_DEVICES'] = '-1'; "
                f"sys.path.insert(0, {str(REPO)!r}); os.chdir({str(REPO)!r}); "
                "from studio.legacy import install; install(); " + code)
    out = subprocess.run([sys.executable, "-c", env_code], capture_output=True, text=True, timeout=300)
    if out.returncode != 0:
        raise AssertionError(f"exit {out.returncode}\n{out.stdout}\n{out.stderr[-3000:]}")
    return out.stdout.strip().splitlines()[-1]


class StartupImportsTest(unittest.TestCase):
    def test_studio_imports_without_torch_moviepy_or_decord(self):
        line = _run("from studio import app; "
                    "print(sorted(m for m in ('torch', 'moviepy', 'decord') if m in sys.modules))")
        self.assertEqual(line, "[]")

    def test_the_settings_lists_need_no_torch(self):
        line = _run("from studio.stages.splatting import controller as C; c = C._choices(); "
                    "print(c['mask_mode'], c['splat_backend'], 'torch' in sys.modules)")
        self.assertEqual(line, "['SC', 'M2S', 'Hybrid', 'Dual'] ['SC', 'M2S', 'M2S+Fix'] False")

    def test_the_backends_still_offer_the_same_modes(self):
        line = _run("from core.splatting import m2s_backends as B, m2s_modes as M; "
                    "print(B.MASK_MODES == M.MASK_MODES and B.SPLAT_BACKENDS == M.SPLAT_BACKENDS, M.backend_present())")
        self.assertEqual(line, "True True")

    def test_decord_alone_brings_torch_first(self):
        line = _run("import decord; names = list(sys.modules); "
                    "print(names.index('torch') < names.index('decord'))")
        self.assertEqual(line, "True")

    def test_the_packages_names_load_on_first_use(self):
        line = _run("import core.splatting as S, core.common as Cm; a = 'torch' in sys.modules; "
                    "ok = S.BorderScanner.__name__ == 'BorderScanner' and callable(Cm.read_video_frames); "
                    "print(a, ok, 'torch' in sys.modules)")
        self.assertEqual(line, "False True True")


if __name__ == "__main__":
    unittest.main()
