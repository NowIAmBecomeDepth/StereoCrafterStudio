"""LightVAE (user, 2026-12-04): Studio's own decoder for lightx2v's checkpoints (core/common/light_vae.py), and its
use by Inpainting V2 (stages/inpainting_v2/vae_decode.py) and Edge Fill's MiniMax-Remover (minimax_env / worker).

On the CPU, no real weights needed; one test runs the real Pro / Lite files when they're in the models folder."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402

from core.common import light_vae as LV  # noqa: E402


def causal_conv3d(frames, w0, w1, w2, bias, padding):
    """The plain temporal convolution the factored one stands for: frames t-2, t-1, t, zeros before the clip."""
    x = torch.cat((torch.zeros_like(frames[:2]), frames), 0)
    return torch.stack([F.conv2d(x[t], w0, None, padding=padding) + F.conv2d(x[t + 1], w1, None, padding=padding)
                        + F.conv2d(x[t + 2], w2, bias, padding=padding) for t in range(frames.shape[0])])


class TemporalConvTest(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(0)

    def _conv(self, ci=5, co=6, rank=3, k=3):
        a = torch.randn(co, ci, k, k)                 # as the checkpoint stores it: unfolded
        p, q = torch.randn(rank, ci, k, k), torch.randn(rank, ci, k, k)
        up = torch.randn(co, rank)
        bias = torch.randn(co)
        down = torch.cat((a, p, q))
        folded = down.clone()
        folded[:co] -= torch.einsum("or,rihw->oihw", up, p + q)
        tc = LV._TemporalConv(folded, up[:, :, None, None], F.pad(bias, (0, 2 * rank)), co, rank, k // 2)
        # the convolution it means: W2 (frame t) = a - up(p + q), W1 = up p, W0 = up q
        w2 = folded[:co]
        w1 = torch.einsum("or,rihw->oihw", up, p)
        w0 = torch.einsum("or,rihw->oihw", up, q)
        return tc, (w0, w1, w2, bias, k // 2)

    def test_matches_the_causal_conv_in_any_split(self):
        tc, (w0, w1, w2, bias, pad) = self._conv()
        x = torch.randn(7, 5, 9, 11)
        want = causal_conv3d(x, w0, w1, w2, bias, pad)
        for split in ([7], [1] * 7, [2, 3, 2], [1, 4, 2], [3, 1, 3]):
            state, out, i = [None], [], 0
            for n in split:
                out.append(tc(x[i:i + n], state, 0))
                i += n
            got = torch.cat(out)
            self.assertLess(float((got - want).abs().max()), 1e-4, split)

    def test_rank_zero_is_the_current_frame_only(self):
        w = torch.randn(4, 3, 3, 3)
        b = torch.randn(4)
        tc = LV._TemporalConv(w, None, b, 4, 0, 1)
        x = torch.randn(3, 3, 6, 6)
        state = [None]
        self.assertTrue(torch.allclose(tc(x, state, 0), F.conv2d(x, w, b, padding=1), atol=1e-5))
        self.assertIsNone(state[0])


class UpsampleTest(unittest.TestCase):
    def test_same_as_nearest_then_conv(self):
        torch.manual_seed(1)
        w, b = torch.randn(4, 6, 3, 3), torch.randn(4)
        x = torch.randn(2, 6, 7, 10)
        want = F.conv2d(F.interpolate(x, scale_factor=2.0, mode="nearest"), w, b, padding=1)
        got = LV._Upsample2x(w, b)(x)
        self.assertEqual(tuple(got.shape), tuple(want.shape))
        self.assertLess(float((got - want).abs().max()), 1e-4)


class RealWeightsTest(unittest.TestCase):
    """The real files, when they're here: any chunking gives the same frames; 4(T-1)+1 frames in -1..1."""

    def test_pro_and_lite(self):
        for variant in LV.VARIANTS:
            from core import weights_paths      # the tests point the models folder at a temp one: the real
            path = LV.path_for(variant, weights_paths.DEFAULT)      # files are only read, from the repo's
            if not path.is_file():
                self.skipTest("LightVAE isn't in the models folder")
            torch.manual_seed(2)
            z = torch.randn(1, 16, 3, 6, 8) * 2
            outs = [LV.LightDecoder(path, device="cpu", dtype=torch.float32, chunk=c, channels_last=False).decode(z)
                    for c in (1, 3)]
            self.assertEqual(tuple(outs[0].shape), (1, 3, 9, 48, 64), variant)
            self.assertLess(float((outs[0] - outs[1]).abs().max()), 1e-3, variant)
            self.assertLessEqual(float(outs[0].abs().max()), 1.0)


class FindTest(unittest.TestCase):
    def test_find_looks_in_every_models_folder(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            with mock.patch("core.weights_paths.roots", lambda: [Path(a), Path(b)]):
                self.assertIsNone(LV.find("pro"))
                p = LV.path_for("lite", Path(b))
                p.parent.mkdir(parents=True)
                p.write_bytes(b"x")
                self.assertEqual(LV.find("lite"), p)
                self.assertIsNone(LV.find("pro"))
                self.assertIsNone(LV.get("pro"))          # no file: no decoder, callers keep Wan's

    def test_variant_for(self):
        self.assertEqual(LV.variant_for(False), "pro")
        self.assertEqual(LV.variant_for(True), "lite")


class V2DecodeTest(unittest.TestCase):
    """vae_decode.decode: LightVAE when set_light chose one and it's there; Wan's own decoder otherwise."""

    def setUp(self):
        from studio.stages.inpainting_v2 import vae_decode
        self.vd = vae_decode
        self.addCleanup(vae_decode.set_light, None)
        self.wan_calls = []
        test = self

        class Vae:
            spatial_compression_ratio = 8

            def decode(self, z, return_dict=True):
                test.wan_calls.append(tuple(z.shape))
                return (torch.zeros(1, 3, 1, 8, 8),)

            def enable_tiling(self):
                pass

            def disable_tiling(self):
                pass
        self.vae = Vae()
        self.z = torch.zeros(1, 16, 1, 1, 1, dtype=torch.bfloat16)

    def test_light_decoder_used(self):
        fake = types.SimpleNamespace(decode=lambda z: torch.ones(1, 3, 1, 8, 8))
        self.vd.set_light("pro")
        with mock.patch.object(LV, "get", lambda variant, device=None: fake if variant == "pro" else None):
            out = self.vd.decode(self.vae, self.z, free=100.0)
        self.assertEqual(float(out.mean()), 1.0)
        self.assertEqual(out.dtype, torch.bfloat16)      # as the latents, as Wan's decode gives it
        self.assertEqual(self.wan_calls, [])

    def test_lite_asks_for_lite(self):
        asked = []
        self.vd.set_light("lite")
        with mock.patch.object(LV, "get", lambda variant, device=None: asked.append(variant)):
            self.vd.decode(self.vae, self.z, free=100.0)
        self.assertEqual(asked, ["lite"])
        self.assertEqual(len(self.wan_calls), 1)          # not there: Wan's

    def test_off_and_out_of_memory_go_to_wan(self):
        def oom(z):
            raise torch.OutOfMemoryError("no room")
        self.vd.set_light(None)
        with mock.patch.object(LV, "get", lambda *a, **k: self.fail("asked for LightVAE while off")):
            self.vd.decode(self.vae, self.z, free=100.0)
        self.vd.set_light("pro")
        with mock.patch.object(LV, "get", lambda *a, **k: types.SimpleNamespace(decode=oom)), \
                mock.patch.object(torch.cuda, "empty_cache", lambda: None):
            self.vd.decode(self.vae, self.z, free=100.0)
        self.assertEqual(len(self.wan_calls), 2)

    def test_setting_and_start(self):
        from studio.stages.inpainting_v2 import settings as S
        self.assertNotIn("light_vae_lite", S.DEFAULTS)   # Lite's box gone from V2 (user, 2026-12-15)
        src = (REPO / "studio" / "stages" / "inpainting_v2" / "controller.py").read_text(encoding="utf-8")
        self.assertIn('vae_decode.set_light("pro")', src)


class MiniMaxTest(unittest.TestCase):
    def test_job_entry(self):
        from core.removal import minimax_env
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("core.weights_paths.roots", lambda: [Path(d)]):
                self.assertIsNone(minimax_env.light_vae_job(False))
                for v in LV.VARIANTS:
                    p = LV.path_for(v, Path(d))
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(b"x")
                pro, lite = minimax_env.light_vae_job(False), minimax_env.light_vae_job(True)
        self.assertEqual(pro["variant"], "pro")
        self.assertTrue(pro["path"].endswith(LV.FILES["pro"]))
        self.assertEqual(lite["variant"], "lite")
        self.assertTrue(lite["path"].endswith(LV.FILES["lite"]))
        self.assertTrue(Path(pro["module"]).samefile(REPO / "core" / "common" / "light_vae.py"))

    def _worker(self):
        spec = importlib.util.spec_from_file_location("mm_worker_t", REPO / "core" / "removal" / "minimax_worker.py")
        w = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(w)
        return w

    def test_worker_swaps_the_decode(self):
        w = self._worker()
        said = []
        w.say = lambda *a: said.append(" ".join(map(str, a)))
        wan = []
        pipe = types.SimpleNamespace(vae=types.SimpleNamespace(
            decode=lambda z, return_dict=True: wan.append(1) or (torch.zeros(1),)))
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "fake_light.py"      # stands in for light_vae.py: the worker loads it by path
            fake.write_text(
                "import torch\n"
                "class LightDecoder:\n"
                "    def __init__(self, path, device=None):\n"
                "        self.path = path\n"
                "    def decode(self, z):\n"
                "        if float(z.flatten()[0]) < 0:\n"
                "            raise torch.OutOfMemoryError('full')\n"
                "        return torch.full((1, 3, 1, 8, 8), 0.5)\n", encoding="utf-8")
            w.light_decoder(pipe, {"light_vae": {"module": str(fake), "path": "x.safetensors", "variant": "lite"}})
        self.assertEqual(said, ["VAE light lite"])
        out = pipe.vae.decode(torch.zeros(1, 16, 1, 1, 1, dtype=torch.float16), return_dict=False)[0]
        self.assertEqual(out.dtype, torch.float16)
        self.assertEqual(float(out.mean()), 0.5)
        self.assertEqual(wan, [])
        with mock.patch.object(torch.cuda, "empty_cache", lambda: None):
            pipe.vae.decode(-torch.ones(1, 16, 1, 1, 1), return_dict=False)        # out of memory: Wan's
        self.assertEqual(wan, [1])

    def test_worker_without_entry_keeps_wan(self):
        w = self._worker()
        dec = object()
        pipe = types.SimpleNamespace(vae=types.SimpleNamespace(decode=dec))
        w.light_decoder(pipe, {})
        self.assertIs(pipe.vae.decode, dec)

    def test_edge_fill_settings(self):
        from studio.stages.edgefill import settings as S
        self.assertIs(S.DEFAULTS["mmr_light_lite"], False)
        self.assertIn("mmr_light_lite", S.CLIP_KEYS)
        base = dict(S.DEFAULTS)
        self.assertFalse(S.fill_options(base)["light_lite"])
        on = S.fill_options({**base, "inpainter": "MiniMax-Remover", "mmr_light_lite": True})
        self.assertTrue(on["light_lite"])
        self.assertIn("LightVAE Lite", S.describe(on))
        self.assertFalse(S.fill_options({**base, "inpainter": "ROSE", "mmr_light_lite": True})["light_lite"])

    def test_edge_fill_passes_it_on(self):
        from core.removal import edge_fill
        import inspect
        self.assertIn("light_lite", inspect.signature(edge_fill.fill).parameters)
        src = inspect.getsource(edge_fill.fill)
        self.assertIn('job["light_vae"] = light', src)
        ctl = (REPO / "studio" / "stages" / "edgefill" / "controller.py").read_text(encoding="utf-8")
        self.assertIn('light_lite=o.get("light_lite", False)', ctl)


class CatalogTest(unittest.TestCase):
    def test_models_row(self):
        from studio import model_catalog as C
        m = C.MODELS_BY_KEY["lightvae"]
        self.assertEqual(m.parts[0].folder, LV.FOLDER)
        self.assertEqual({f for f, _n in m.parts[0].files}, set(LV.FILES.values()))


if __name__ == "__main__":
    unittest.main()
