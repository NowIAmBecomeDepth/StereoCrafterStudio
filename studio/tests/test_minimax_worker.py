"""MiniMax-Remover's worker (core/removal/minimax_worker.py): its Wan VAE encodes and decodes in tiles
unless a job says otherwise (user, 2026-11-26: "make it do tiles"; a 640x1040 chunk of 121 and then 81
frames spilled out of the 16 GB card at its one-piece decode); PyTorch's cache is given back before
the VAE runs, and the worker is capped below the card ("i dont want vram spill"). A stand-in pipe: no
model, no GPU."""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from core.removal import minimax_worker as worker


class _Vae:
    def __init__(self):
        self.tiled = False
        self.log = []

    def enable_tiling(self):
        self.tiled = True

    def encode(self, x):
        self.log.append("encode")
        return x

    def decode(self, x, return_dict=False):
        self.log.append("decode")
        return x


class _Pipe:
    def __init__(self):
        self.vae = _Vae()


class VaeTilesTest(unittest.TestCase):
    def run_job(self, job):
        pipe, out = _Pipe(), io.StringIO()
        with redirect_stdout(out):
            worker.vae_tiles(pipe, job)
        return pipe, out.getvalue().split()

    def test_tiles_by_default(self):
        pipe, said = self.run_job({})
        self.assertTrue(pipe.vae.tiled)
        self.assertEqual(said, ["VAE", "tiles"])

    def test_a_job_can_turn_them_off(self):
        pipe, said = self.run_job({"vae_tiling": False})
        self.assertFalse(pipe.vae.tiled)
        self.assertEqual(said, ["VAE", "whole"])


    def test_the_cache_is_given_back_before_every_encode_and_decode(self):
        pipe = _Pipe()
        with redirect_stdout(io.StringIO()):
            worker.vae_tiles(pipe, {}, free=lambda: pipe.vae.log.append("free"))
        self.assertEqual(pipe.vae.encode(1), 1)
        self.assertEqual(pipe.vae.decode(2, return_dict=False), 2)
        self.assertEqual(pipe.vae.log, ["free", "encode", "free", "decode"])


class VramCapTest(unittest.TestCase):
    def cap(self, job):
        got, out = [], io.StringIO()
        with redirect_stdout(out):
            worker.cap_vram(job, got.append)
        return got, out.getvalue().split()

    def test_capped_below_the_card_by_default(self):
        self.assertEqual(self.cap({}), ([0.88], ["VRAM", "cap", "0.88"]))

    def test_a_job_can_set_or_drop_the_cap(self):
        self.assertEqual(self.cap({"vram_cap": 0.8})[0], [0.8])
        self.assertEqual(self.cap({"vram_cap": 0}), ([], ["VRAM", "cap", "none"]))


if __name__ == "__main__":
    unittest.main()
