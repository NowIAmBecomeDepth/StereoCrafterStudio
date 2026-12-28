"""Inpainting V2's VAE decode in tiles when the card is short (user, 2026-11-28; studio/stages/inpainting_v2/vae_decode.py).

The 8 / 12 GB test: a whole decode of a 1184x640 chunk reserves ~12.3 GB -- an 8 GB card ran out there, a 12 GB one too.
A stand-in VAE (CPU) records whether tiling was on for each decode; the free memory is handed in."""
import unittest
from pathlib import Path

import torch

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio.stages.inpainting_v2 import vae_decode as VD

REPO = Path(__file__).resolve().parents[2]


class FakeVae:
    spatial_compression_ratio = 8

    def __init__(self, oom_whole=False, oom_tiled=False):
        self.use_tiling = False
        self.calls = []
        self.oom_whole, self.oom_tiled = oom_whole, oom_tiled

    def enable_tiling(self):
        self.use_tiling = True

    def disable_tiling(self):
        self.use_tiling = False

    def decode(self, z, return_dict=False):
        self.calls.append(self.use_tiling)
        if (self.oom_tiled if self.use_tiling else self.oom_whole):
            raise torch.OutOfMemoryError("stand-in")
        return (torch.zeros(1, 3, 1, z.shape[-2] * 8, z.shape[-1] * 8),)


def latents(h=640, w=1184):
    return torch.zeros(1, 16, 2, h // 8, w // 8)


class VaeDecodeTest(unittest.TestCase):
    def test_need_scales_with_the_frame(self):
        self.assertAlmostEqual(VD.whole_needs_gb(640, 1184), 12.3 * VD.MARGIN, places=3)
        self.assertAlmostEqual(VD.whole_needs_gb(1280, 2368), 4 * 12.3 * VD.MARGIN, places=3)

    def test_8_and_12_gb_tile_16_doesnt(self):
        self.assertTrue(VD.should_tile(640, 1184, 6.8))    # an 8 GB card
        self.assertTrue(VD.should_tile(640, 1184, 10.1))   # a 12 GB card at the decode (whole failed there)
        self.assertFalse(VD.should_tile(640, 1184, 14.0))  # the 16 GB card: whole, as before

    def test_room_decodes_whole(self):
        v = FakeVae()
        out = VD.decode(v, latents(), free=14.0)
        self.assertEqual(v.calls, [False])
        self.assertEqual(tuple(out.shape[-2:]), (640, 1184))
        self.assertFalse(v.use_tiling)

    def test_short_decodes_in_tiles_and_turns_tiling_off_after(self):
        v = FakeVae()
        VD.decode(v, latents(), free=6.8)
        self.assertEqual(v.calls, [True])
        self.assertFalse(v.use_tiling, "tiling left on -- V2's encode would tile too")

    def test_whole_out_of_memory_retries_in_tiles(self):
        v = FakeVae(oom_whole=True)
        VD.decode(v, latents(), free=14.0)
        self.assertEqual(v.calls, [False, True])
        self.assertFalse(v.use_tiling)

    def test_tiled_out_of_memory_is_raised_and_tiling_off(self):
        v = FakeVae(oom_tiled=True)
        with self.assertRaises(torch.OutOfMemoryError):
            VD.decode(v, latents(), free=4.0)
        self.assertEqual(v.calls, [True])
        self.assertFalse(v.use_tiling)

    def test_engine_decodes_through_it(self):
        src = (REPO / "studio/stages/inpainting_v2/engine.py").read_text(encoding="utf-8")
        self.assertIn("video_chunk_tensor = _decode_fits(vae, chunk_latents)", src)
        self.assertNotIn("vae.decode(chunk_latents", src)


if __name__ == "__main__":
    unittest.main()
