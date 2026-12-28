"""light_vae.py -- LightVAE: a faster Wan 2.1 VAE decoder for Inpainting V2 and Edge Fill's MiniMax (user, 2026-12-04).

lightx2v's LightVAE (huggingface lightx2v/LightVAE, Apache-2.0 weights) replaces the Wan 2.1 VAE's decoder; the
encoder stays the original. Measured 2026-12-04 (81 frames 1184x640, RTX 5060 Ti at 150 W):

    original  27.8 s  12.2 GB
    Pro       11.4 s   5.5 GB   44.7 dB from the original's picture -- nothing to see
    Lite       4.9 s   5.1 GB   39.3 dB -- visibly softer: texture and grain smear, blotches at hole edges

Its authors' code (github ModelTC/LightVAE) states no licence, so this is Studio's own reading of the checkpoint
format, written from the format itself:

* The decoder is Wan 2.1's (dim 96, z 16): conv2 (1x1x1), conv1, middle (block, attention, block), 15 up layers
  (blocks + three resamples), head. Lite drops residual blocks: a dropped block keeps only its shortcut.
* Every temporal convolution (kernel 3 in time: causal, over frames t-2, t-1, t) is stored factored. For a layer
  with ``co`` outputs and rank ``r``, ``down`` (a 2D conv on the current frame) gives ``co + 2r`` channels: ``a``
  (co), ``p`` (r), ``q`` (r); ``up`` (1x1, r -> co) mixes the history, so the output at t is
  ``a_t + up(p_{t-1} + q_{t-2})`` -- after the fold below. Rank 0: the current frame only.
* The checkpoint holds ``a`` unfolded (``a + up(p + q)`` of the current frame): ``fold`` takes ``up(p + q)`` off
  ``down``'s first ``co`` rows once, on the CPU in FP32.
* The two time-upsamplers (``time_conv``, kernel (3,1,1)) double the frame count: the clip's first latent frame
  passes through as one frame, every later one becomes two (channels 0..c-1 then c..2c-1).

The decoder takes RAW Wan latents (what diffusers' AutoencoderKLWan.decode takes) and returns (B, 3, F, H, W) in
-1..1, F = 4 (T - 1) + 1, as that decode does. It runs ``chunk`` latent frames at a time, carrying each temporal
layer's last two frames, so its memory doesn't grow with the clip.

Weights: <models>/LightVAE/lightvae-pro-wan21-decoder.safetensors and lightvae-lite-wan21-decoder_v2.safetensors
(studio/model_catalog.py, LIGHTVAE). Without them callers keep the original decoder.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

FOLDER = "LightVAE"
FILES = {"pro": "lightvae-pro-wan21-decoder.safetensors", "lite": "lightvae-lite-wan21-decoder_v2.safetensors"}
VARIANTS = tuple(FILES)

_lock = threading.Lock()
_cache: Dict[tuple, "LightDecoder"] = {}


def path_for(variant: str, root: Optional[Path] = None) -> Path:
    """Where the variant's file goes in the models folder."""
    if root is None:
        from core import weights_paths
        root = weights_paths.root()
    return Path(root) / FOLDER / FILES[variant]


def find(variant: str) -> Optional[Path]:
    """The variant's file if it's in any models folder, else None."""
    from core import weights_paths
    for root in weights_paths.roots():
        p = path_for(variant, root)
        if p.is_file():
            return p
    return None


def variant_for(lite: bool) -> str:
    return "lite" if lite else "pro"


# ---- the network ----------------------------------------------------------------------------

def _torch():
    import torch
    import torch.nn.functional as F
    return torch, F


class _TemporalConv:
    """One factored temporal convolution (see the module notes); state: the last two history frames."""

    def __init__(self, down, up, bias, co, rank, padding):
        self.down, self.up, self.co, self.rank, self.padding = down, up, co, rank, padding
        self.bias = bias              # (co + 2r,): the bias on the a rows only

    def __call__(self, x, state: list, slot: int):
        torch, F = _torch()
        y = F.conv2d(x, self.down, self.bias, padding=self.padding)       # (T, co + 2r, H, W)
        if not self.rank:
            return y
        z = y[:, self.co:]
        prev = state[slot]
        if prev is None:
            prev = z.new_zeros((2,) + tuple(z.shape[1:]))
        hist = torch.cat((prev, z), 0)                                    # frames t-2 .. T-1
        t = z.shape[0]
        state[slot] = hist[-2:].clone()       # not a view: it would keep all of hist
        r = self.rank
        mix = hist[1:t + 1, :r] + hist[:t, r:]                            # p_{t-1} + q_{t-2}
        return y[:, :self.co] + F.conv2d(mix, self.up)


class LightDecoder:
    """A LightVAE Wan 2.1 decoder on one device. decode(raw latents) -> (B, 3, F, H, W) in -1..1."""

    spatial_scale = 8
    temporal_scale = 4

    def __init__(self, path, device="cuda", dtype=None, chunk: int = 1, channels_last: bool = True):
        torch, F = _torch()
        from safetensors import safe_open
        self.path, self.device = Path(path), torch.device(device)
        self.dtype = dtype or torch.bfloat16
        self.chunk = max(1, int(chunk))
        self.channels_last = bool(channels_last)
        with safe_open(str(path), framework="pt", device="cpu") as f:
            meta = json.loads(f.metadata()["checkpoint_metadata"])
            sd = {k: f.get_tensor(k).float() for k in f.keys()}
        if meta.get("family") != "wan21":
            raise ValueError(f"{self.path.name}: not a Wan 2.1 LightVAE decoder ({meta.get('family')})")
        if meta.get("runtime_format") not in (None, ""):
            raise ValueError(f"{self.path.name}: unknown runtime format {meta.get('runtime_format')}")
        self.name = meta.get("name", "")
        records = {r["path"]: r for r in meta["packed_records"]}
        self._sd, self._records = sd, records

        def w(key):
            return sd[key].to(self.device, self.dtype)

        def tconv(path):
            r = records[path]
            co, rank = r["shape"][0], r["rank"]
            down = sd[f"decoder.{path}.down.weight"].clone()
            if rank:
                up = sd[f"decoder.{path}.up.weight"][:, :, 0, 0]
                fac = down[co:]
                down[:co] -= torch.einsum("or,rihw->oihw", up, fac[:rank] + fac[rank:])   # the fold
            bias = None
            if r["bias"]:
                bias = F.pad(sd[f"decoder.{path}.bias"], (0, 2 * rank))
            up4 = sd[f"decoder.{path}.up.weight"].to(self.device, self.dtype) if rank else None
            return _TemporalConv(down.to(self.device, self.dtype),
                                 up4, None if bias is None else bias.to(self.device, self.dtype),
                                 co, rank, r["padding"])

        def gamma(key):
            return sd[key].reshape(1, -1, 1, 1).to(self.device, self.dtype)

        self.conv2 = (w("conv2.weight")[:, :, 0, 0, 0, None, None], w("conv2.bias"))
        self.conv1 = tconv("conv1")
        self.slots = 0
        kept = set(meta["kept"])
        blocks = ["middle.0", "middle.2"] + [f"upsamples.{i}" for i in (0, 1, 2, 4, 5, 6, 8, 9, 10, 12, 13, 14)]
        self.layers: List[tuple] = []          # the middle and up layers in order

        def block(name):
            sc = None
            if f"decoder.{name}.shortcut.weight" in sd:
                sc = (w(f"decoder.{name}.shortcut.weight")[:, :, 0], w(f"decoder.{name}.shortcut.bias"))
            if blocks.index(name) not in kept:
                return ("skip", sc)
            return ("block", sc, gamma(f"decoder.{name}.residual.0.gamma"), tconv(f"{name}.residual.2"),
                    gamma(f"decoder.{name}.residual.3.gamma"), tconv(f"{name}.residual.6"))

        self.layers.append(block("middle.0"))
        self.layers.append(("attn", gamma("decoder.middle.1.norm.gamma"),
                            w("decoder.middle.1.to_qkv.weight"), w("decoder.middle.1.to_qkv.bias"),
                            w("decoder.middle.1.proj.weight"), w("decoder.middle.1.proj.bias")))
        self.layers.append(block("middle.2"))
        for i in range(15):
            name = f"upsamples.{i}"
            if i in (3, 7, 11):
                up = _Upsample2x(w(f"decoder.{name}.resample.1.weight"), w(f"decoder.{name}.resample.1.bias"))
                tc = tconv(f"{name}.time_conv") if i in (3, 7) else None
                self.layers.append(("resample", up, tc))
            else:
                self.layers.append(block(name))
        self.layers.append(("head", gamma("decoder.head.0.gamma"), tconv("head.2")))
        last_up = max(i for i, L in enumerate(self.layers) if L[0] == "resample")
        self._body, self._tail = self.layers[:last_up], self.layers[last_up:]
        del self._sd

    # -- pieces --
    @staticmethod
    def _norm(x, g, silu=True):
        """Wan's RMS norm (x / |x| over channels * sqrt(C) * gamma), then SiLU; the length in FP32, the picture
        not copied to FP32 (that copy was most of the decode's memory)."""
        torch, F = _torch()
        r = torch.linalg.vector_norm(x, dim=1, keepdim=True, dtype=torch.float32).clamp_min_(1e-12)
        y = x * (x.shape[1] ** 0.5 / r).to(x.dtype)
        y.mul_(g)
        return F.silu(y, inplace=True) if silu else y

    def _attn(self, x, L):
        torch, F = _torch()
        _k, g, wq, bq, wp, bp = L
        t, c, h, w = x.shape
        y = self._norm(x, g, silu=False)
        qkv = F.conv2d(y, wq, bq).reshape(t, 3 * c, h * w).transpose(1, 2)     # (t, hw, 3c)
        q, k, v = qkv.chunk(3, dim=-1)
        y = F.scaled_dot_product_attention(q[:, None], k[:, None], v[:, None])[:, 0]
        y = y.transpose(1, 2).reshape(t, c, h, w)
        return x + F.conv2d(y, wp, bp)

    def _apply(self, x, layers, state, s, first: bool):
        """x through layers in order; s: [next history slot] (advanced)."""
        torch, F = _torch()

        def nxt():
            s[0] += 1
            return s[0] - 1

        for L in layers:
            kind = L[0]
            if kind == "skip":
                if L[1] is not None:
                    x = F.conv2d(x, *L[1])
            elif kind == "block":
                _k, sc, g0, c0, g1, c1 = L
                short = x if sc is None else F.conv2d(x, *sc)
                y = c0(self._norm(x, g0), state, nxt())
                y = c1(self._norm(y, g1), state, nxt())
                x = short + y
                del y, short
            elif kind == "attn":
                x = self._attn(x, L)
            elif kind == "resample":
                _k, up, tc = L
                if tc is not None:
                    slot = nxt()
                    rest = x[1:] if first else x
                    if rest.shape[0]:
                        y = tc(rest, state, slot)                       # (t, 2c, h, w)
                        t, c2 = y.shape[:2]
                        y = y.reshape(t, 2, c2 // 2, *y.shape[2:]).flatten(0, 1)   # frame pairs, in order
                        if self.channels_last:
                            y = y.contiguous(memory_format=torch.channels_last)
                        x = torch.cat((x[:1], y), 0) if first else y
                        del y
                x = up(x)
            else:                                                       # the head
                _k, g, hc = L
                x = hc(self._norm(x, g), state, nxt())
        return x

    def _run(self, x, state, first: bool, out, at: int) -> int:
        """x: (T, 16, h, w) raw latents of this chunk; its frames go into out (3, F, H, W) from frame at.
        Every layer keeps its own history, so frames may go through in any split as long as each layer sees them
        in order: the full-size tail (the last upsample on) runs one frame at a time -- a quarter of the memory."""
        torch, F = _torch()
        s = [0]
        x = F.conv2d(x, *self.conv2)
        x = self.conv1(x, state, 0)
        s[0] = 1
        x = self._apply(x, self._body, state, s, first)
        base = s[0]
        for k in range(x.shape[0]):
            s[0] = base
            f = self._apply(x[k:k + 1], self._tail, state, s, False)
            out[:, at] = f[0].clamp_(-1, 1)
            at += 1
            del f
        return at

    def decode(self, z):
        """Raw Wan latents (B, 16, T, h, w) -> (B, 3, 4(T-1)+1, 8h, 8w) in -1..1, in self.dtype."""
        torch, F = _torch()
        if z.ndim != 5 or z.shape[1] != 16:
            raise ValueError(f"LightVAE: expected (B, 16, T, h, w) latents, got {tuple(z.shape)}")
        b, _c, t, h, w = z.shape
        out = torch.empty((b, 3, 4 * (t - 1) + 1, h * 8, w * 8), device=self.device, dtype=self.dtype)
        with torch.inference_mode():
            for bi in range(b):
                zb = z[bi].to(self.device, self.dtype).transpose(0, 1)          # (T, 16, h, w)
                if self.channels_last:     # NHWC: cuDNN's faster bf16 convolutions
                    zb = zb.contiguous(memory_format=torch.channels_last)
                state = [None] * 64
                at = 0
                for i in range(0, t, self.chunk):
                    at = self._run(zb[i:i + self.chunk], state, i == 0, out[bi], at)
                assert at == out.shape[2], (at, out.shape)
                del state
        return out


class _Upsample2x:
    """Nearest 2x then a 3x3 conv (padding 1), as one stride-2 transposed 4x4 conv on the small grid: output row
    2i+a sees input rows i-1, i (a=0: tap 0 | taps 1+2) or i, i+1 (a=1: taps 0+1 | tap 2), so the transposed kernel's
    rows are [tap 2, taps 1+2, taps 0+1, tap 0] -- the same picture for a quarter of the work."""

    _ROWS = ((2,), (1, 2), (0, 1), (0,))

    def __init__(self, weight, bias):
        k = weight.float()
        kk = k.new_zeros(k.shape[0], k.shape[1], 4, 4)
        for ky, ys in enumerate(self._ROWS):
            for kx, xs in enumerate(self._ROWS):
                for ty in ys:
                    for tx in xs:
                        kk[:, :, ky, kx] += k[:, :, ty, tx]
        self.weight = kk.transpose(0, 1).contiguous().to(weight.dtype)     # (in, out, 4, 4)
        self.bias = bias

    def __call__(self, x):
        torch, F = _torch()
        return F.conv_transpose2d(x, self.weight, self.bias, stride=2, padding=1)


# ---- the shared instance --------------------------------------------------------------------

def get(variant: str, device="cuda", path=None) -> Optional[LightDecoder]:
    """The process's decoder for the variant (loaded once), or None when its file isn't in the models folder."""
    p = Path(path) if path else find(variant)
    if p is None or not p.is_file():
        return None
    key = (str(p), str(device))
    with _lock:
        d = _cache.get(key)
        if d is None:
            for k in list(_cache):        # one at a time: a switch frees the other
                del _cache[k]
            logger.info("LightVAE %s: loading %s", variant.capitalize(), p.name)
            d = LightDecoder(p, device=device)
            _cache[key] = d
        return d


def release() -> None:
    with _lock:
        _cache.clear()
