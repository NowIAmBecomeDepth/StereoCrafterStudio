"""The 10-bit preview view (user, 2026-12-12: "make the preview read and show 10 bit like the render";
studio/hibit_display.py).

* ``pack`` turns the engine's float picture into DXGI R10G10B10A2 words at the window's size;
* a real 10-bit swap chain (on a Win32 window that is never shown -- nothing on the user's screens)
  takes the words and its back buffer reads back the same 10-bit codes;
* the Splatting engine, while the view wants its frames, offers its picture before the 8-bit cast --
  at 10 bits for a 10-bit clip -- and tags the image with its id; not wanted, it offers nothing.

    python -m unittest studio.tests.test_hibit_display
"""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import unittest
from ctypes import wintypes
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "studio" / "tests" / "checks"))
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data


def _unpack(words):
    w = words.astype(np.uint32)
    return np.stack([w & 1023, (w >> 10) & 1023, (w >> 20) & 1023], axis=0), w >> 30


def _has_cuda() -> bool:
    try:
        import torch
        return bool(torch.cuda.is_available())
    except Exception:
        return False


class PackTest(unittest.TestCase):
    def test_codes_and_alpha(self):
        import torch
        from studio import hibit_display as HB
        pic = torch.rand(3, 16, 32)
        rgb, alpha = _unpack(HB.pack(pic, (0, 0, 1, 1), (32, 16)))
        np.testing.assert_array_equal(rgb, np.floor(pic.numpy() * 1023 + 0.5).astype(np.uint32))
        self.assertTrue((alpha == 3).all(), "not opaque")

    def test_crop_and_size(self):
        import torch
        from studio import hibit_display as HB
        pic = torch.zeros(3, 40, 80)
        pic[:, :, 40:] = 1.0                                         # the right half white
        words = HB.pack(pic, (0.5, 0.0, 1.0, 1.0), (20, 10))         # the right half, at a quarter size
        self.assertEqual(words.shape, (10, 20))
        rgb, _ = _unpack(words)
        self.assertTrue((rgb == 1023).all())

    def test_a_10_bit_step_survives(self):
        import torch
        from studio import hibit_display as HB
        pic = torch.tensor([[[k / 1023.0 for k in range(300, 332)]]]).expand(3, 4, 32).contiguous()
        rgb, _ = _unpack(HB.pack(pic.to(torch.float16), (0, 0, 1, 1), (32, 4)))
        self.assertEqual(sorted(set(np.diff(rgb[1, 0].astype(int)))), [1], "10-bit codes lost")


class HeldFrameTest(unittest.TestCase):
    def test_a_job_starting_moves_the_held_frame_off_the_gpu(self):
        import torch
        from studio import hibit_display as HB
        if not torch.cuda.is_available():
            self.skipTest("no CUDA")
        n = HB.offer("test-stage", torch.rand(3, 8, 8, device="cuda"), 1.5)
        self.addCleanup(HB._drop_frame, "test-stage")
        self.assertTrue(HB._frame("test-stage", n).is_cuda)
        HB._frames_to_cpu()
        held = HB._frame("test-stage", n)
        self.assertFalse(held.is_cuda)
        self.assertEqual(held.dtype, torch.float16)
        self.assertLessEqual(float(held.max()), 1.0, "brightness lifted past white")


@unittest.skipUnless(sys.platform == "win32", "Direct3D 11")
class SwapChainTest(unittest.TestCase):
    """A 10-bit swap chain on a window that is never shown: the words in its back buffer read back."""

    def setUp(self):
        u32 = ctypes.windll.user32
        u32.CreateWindowExW.restype = wintypes.HWND
        u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                        wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        # WS_POPUP, no WS_VISIBLE: never on screen
        self.hwnd = u32.CreateWindowExW(0, "STATIC", "hibit-test", 0x80000000, 0, 0, 48, 24, None, None, None, None)
        self.assertTrue(self.hwnd)
        self.addCleanup(u32.DestroyWindow, self.hwnd)

    def test_back_buffer_holds_the_codes(self):
        import torch
        from studio import hibit_display as HB
        from studio.sr_display import _TEX_DESC, _com, _release
        surf = HB._Surface(int(self.hwnd))
        self.addCleanup(surf.close)
        self.assertEqual((surf.w, surf.h), (48, 24))
        pic = (torch.arange(48 * 24 * 3, dtype=torch.float32).reshape(3, 24, 48) % 1024) / 1023.0
        words = HB.pack(pic, (0, 0, 1, 1), (surf.w, surf.h))
        surf.upload(words)
        # the back buffer copied to a staging texture and read
        desc = _TEX_DESC(surf.w, surf.h, 1, 1, HB._R10G10B10A2, 1, 0, 3, 0, 0x20000, 0)     # STAGING, CPU read
        staging = ctypes.c_void_p()
        self.assertEqual(_com(surf.dev, 5, ctypes.c_long, ctypes.POINTER(_TEX_DESC), ctypes.c_void_p,
                              ctypes.POINTER(ctypes.c_void_p))(surf.dev, ctypes.byref(desc), None,
                                                               ctypes.byref(staging)), 0)
        bb = surf.back_buffer()
        _com(surf.ctx, 47, None, ctypes.c_void_p, ctypes.c_void_p)(surf.ctx, staging, bb)       # CopyResource
        _release(bb)

        class _Mapped(ctypes.Structure):
            _fields_ = [("data", ctypes.c_void_p), ("row", ctypes.c_uint), ("depth", ctypes.c_uint)]
        m = _Mapped()
        self.assertEqual(_com(surf.ctx, 14, ctypes.c_long, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
                              ctypes.c_uint, ctypes.POINTER(_Mapped))(surf.ctx, staging, 0, 1, 0, ctypes.byref(m)), 0)
        try:
            rows = [np.ctypeslib.as_array((ctypes.c_uint32 * surf.w).from_address(m.data + y * m.row)).copy()
                    for y in range(surf.h)]
        finally:
            _com(surf.ctx, 15, None, ctypes.c_void_p, ctypes.c_uint)(surf.ctx, staging, 0)       # Unmap
            _release(staging)
        np.testing.assert_array_equal(np.stack(rows), words)
        self.assertFalse(surf.present() & 0x80000000, "Present failed")


@unittest.skipUnless(_has_cuda(), "needs CUDA (the preview renders on the GPU; the full run hides it)")
class SplattingOffersTest(unittest.TestCase):
    """The Splatting engine on the 10-bit ramp fixture, Original (Left Eye): the view wanting its frames gets
    the picture at 10 bits, the image tagged with its id; not wanting, nothing."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import torch  # noqa: F401  -- before decord
        from studio.legacy import install
        install()
        import studio.settings_store as ss
        import core.ui.job_handoff as jh
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        tmp = Path(cls._tmp.name)
        ss.CONFIG_DIR = tmp / "config"
        jh._RECORD_PATH = str(tmp / "last_jobs.json")
        import _fixtures
        fx = _fixtures.copy("ramp10", tmp / "fx")      # a copy: the preview may save sidecars beside it
        (fx / "src" / "ramp8.mp4").unlink()             # the 10-bit clip alone
        from studio.stages.splatting import settings as S
        from studio.stages.splatting.preview_engine import SplattingPreviewEngine

        class H:
            def __getattr__(self, n):
                return lambda *a, **k: None
        cls.eng = eng = SplattingPreviewEngine(list(S.DEFAULTS), H())
        vals = dict(S.DEFAULTS)
        vals.update({"input_source_clips": str(fx / "src"), "input_depth_maps": str(fx / "depth"),
                     "output_splatted": str(fx / "out"), "multi_map": False, "preview_size": "100%",
                     "preview_source": "Original (Left Eye)", "auto_save_sidecar": False})
        eng.store.values.update(vals)
        cls.pv = eng.previewer
        cls.pv.hibit_stage = "splatting"
        cls.pv.load_video_list(eng._find_preview_sources_callback)

    @classmethod
    def tearDownClass(cls):
        from studio import hibit_display as HB
        HB._wanting.clear()
        HB._frames.clear()
        cls._tmp.cleanup()

    def _render(self, frame):
        self.pv.frame_scrubber_var.set(frame)
        self.pv.last_loaded_frame_index = frame
        self.pv.update_preview()
        return self.pv.pil_image_for_preview

    def test_wanted_the_picture_comes_at_10_bits(self):
        for source in ("Original (Left Eye)", "Splat Result"):      # its early exit; the main path
            with self.subTest(source=source):
                self._check_10_bits(source)

    def _check_10_bits(self, source):
        from studio import hibit_display as HB
        self.eng.store.values["preview_source"] = source
        self.pv.invalidate_frame_buffer()
        HB._wanting.add("splatting")
        try:
            img = self._render(2)
        finally:
            HB._wanting.discard("splatting")
        self.assertEqual(self.pv.current_params.get("preview_source"), source)
        fid = img.info.get("hibit")
        self.assertTrue(fid, "no 10-bit picture offered")
        pic = HB._frame("splatting", fid)
        self.assertIsNotNone(pic)
        row = pic[1, 32, 8:-8].float().cpu().numpy() * 255.0          # green, on the 8-bit scale
        steps = np.unique(np.round(np.abs(np.diff(row)), 2))
        self.assertLessEqual(steps.max(), 0.35, f"steps {steps}: an 8-bit picture")
        eight = np.asarray(img)[32, 8:-8, 1].astype(np.float64)
        self.assertLess(np.abs(row - eight).max(), 1.01, "not the picture the page shows")

    def test_not_wanted_nothing_offered(self):
        from studio import hibit_display as HB
        HB._wanting.discard("splatting")
        img = self._render(3)
        self.assertNotIn("hibit", img.info)


if __name__ == "__main__":
    unittest.main()
