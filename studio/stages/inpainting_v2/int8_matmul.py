"""int8_matmul.py -- Inpainting V2's Int8 Math switch (user, 2026-11-23): the transformer's matrix multiplies on
the int8 tensor cores of RTX 20 and 30 series cards, which have no FP8 (FP8 Math is their RTX 40/50 sibling).

MMGP streams the transformer as quanto int8 weights -- int8 values with one bf16 scale per output row -- and
multiplies in bf16 after expanding them. With this on, each of those multiplies stays in int8 instead: the
weight's own int8 values as they are (no second rounding), the activations rounded to int8 with one scale per
token (row), and torch._int_mm multiplies them into int32 on the int8 cores (twice bf16's rate on RTX 20/30),
then both scales bring it back to bf16. Rows go through in slices so the int32 result stays small.

Same hook as fp8_matmul: MMGP keeps each layer's bound forward but its quanto router calls
torch.nn.functional.linear(x, self.qweight) at call time, so F.linear is wrapped once, process-wide, acting only
while V2 has it on, only on a quanto int8 weight with a bf16 CUDA input. MMGP streaming only; not with Torch
Compile. Off by default; set at each Start (controller._start_now). The page offers it on RTX 20/30 cards and
FP8 Math on RTX 40/50 (math_kind(), from nvidia-smi: no CUDA context in Studio for it).

No torch import until it's switched on.
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_enabled = False
_orig_linear = None
#: int8 multiplies done since the process started (checks read it)
calls = 0
#: rows a slice: the int32 result of a 13,824-wide layer is ~226 MB at 4,096 rows
ROWS = 4096
#: the input channels done in bf16, not int8: the largest by magnitude, this share of them (1 %)
OUTLIER_SHARE = 0.01


def math_kind(caps=None) -> str:
    """Which 8-bit multiply this PC's card takes: "fp8" (RTX 40/50: compute capability 8.9 and up), "int8"
    (RTX 20/30: 7.5 up to 8.9), or "" (older, or no NVIDIA card). The first card's, as V2 runs on it."""
    if caps is None:
        from studio.model_catalog import gpu_caps
        caps = gpu_caps()
    for c in caps:
        try:
            major, minor = (int(p) for p in str(c).split(".")[:2])
        except ValueError:
            continue
        cc = (major, minor)
        return "fp8" if cc >= (8, 9) else ("int8" if cc >= (7, 5) else "")
    return ""


def supported() -> bool:
    """int8 tensor-core multiplies (torch._int_mm) need compute capability 7.5 or newer (RTX 20 on)."""
    try:
        import torch
        if not torch.cuda.is_available() or not hasattr(torch, "_int_mm"):
            return False
        return torch.cuda.get_device_capability() >= (7, 5)
    except Exception:
        return False


def enabled() -> bool:
    return _enabled


def set_enabled(on: bool) -> bool:
    """Switch it for the next run; returns whether it's on (off where the card can't)."""
    global _enabled
    on = bool(on)
    if on and not supported():
        logger.info("Int8 Math needs an RTX 20 series card or newer: running the normal way.")
        on = False
    if on:
        _install()
    if on != _enabled:
        logger.info("Int8 Math %s for Inpainting V2.", "on" if on else "off")
    _enabled = on
    return on


def _int8_parts(w):
    """(int8 [N, K], scale [N]) of a quanto int8 weight with one scale per output row; None otherwise."""
    qtype = getattr(w, "qtype", None)
    if qtype is None or getattr(qtype, "name", "") != "qint8":
        return None
    data, scale = getattr(w, "_data", None), getattr(w, "_scale", None)
    if data is None or scale is None or data.dim() != 2 or scale.numel() != data.shape[0]:
        return None
    return data, scale.reshape(-1)


def int8_linear(x, wq, w_scale, bias=None):
    """x [..., K] bf16, wq [N, K] int8, w_scale [N] -> [..., N] bf16; None for shapes the int8 kernel won't take.

    Each row of x gets its own scale (its largest magnitude / 127): one token's large values don't squeeze the
    others onto a coarse grid. The few input channels that run much larger than the rest everywhere -- a
    transformer's outlier channels -- would squeeze every row: the largest OUTLIER_SHARE of them are left out of
    the int8 multiply and done in bf16 against the same weight columns (as LLM.int8 does). Measured on the RTX
    5060 Ti at V2's shapes (2026-11-23) with 1 % of channels 20x larger: 5.2 % off a float32 multiply without,
    0.49 % with (FP8 Math 3.8 %, bf16 0.17 %), 1.38x bf16's speed. Scales and rescaling run in bf16: in float32
    they cost more than the int8 multiply saved."""
    import torch
    k = x.shape[-1]
    x2 = x.reshape(-1, k)
    m, n = x2.shape[0], wq.shape[0]
    if m < 1 or k % 8 or n % 8:
        return None
    wt = wq.t()                                        # [K, N], column-major: the layout _int_mm takes
    sw = w_scale.to(x.dtype).view(1, n)
    n_out = max(0, int(k * OUTLIER_SHARE))
    idx = torch.topk(x2.abs().amax(dim=0), n_out).indices if n_out else None
    out = torch.empty(m, n, dtype=x.dtype, device=x.device)
    for a in range(0, m, ROWS):
        xs = x2[a:a + ROWS]
        r = xs.shape[0]
        if idx is not None:                            # outlier channels: out of the int8 part
            xs = xs.clone()
            xs[:, idx] = 0
        pad = 17 - r if r < 17 else (-r) % 8           # the kernel wants more than 16 rows, a multiple of 8
        if pad:
            xs = torch.cat([xs, xs.new_zeros(pad, k)])
        sx = (xs.abs().amax(dim=1, keepdim=True) / 127).clamp_(min=1e-12)
        xq = (xs / sx).round_().clamp_(-127, 127).to(torch.int8)
        y = torch._int_mm(xq, wt)                      # int32 [rows, N]
        out[a:a + r] = (y[:r].to(x.dtype) * sx[:r]) * sw
    if idx is not None:                                # ...in bf16, against the same weight columns
        w_cols = wq[:, idx].to(x.dtype) * sw.t()       # [N, n_out]
        out += x2[:, idx] @ w_cols.t()
    if bias is not None:
        out = out + bias.to(x.dtype)
    return out.reshape(*x.shape[:-1], n)


def _install() -> None:
    global _orig_linear
    with _lock:
        if _orig_linear is not None:
            return
        import torch
        import torch.nn.functional as F
        orig = _orig_linear = F.linear

        def linear(input, weight, bias=None):
            global calls
            if _enabled and input.is_cuda and input.dtype == torch.bfloat16:
                parts = _int8_parts(weight)
                if parts is not None:
                    y = int8_linear(input, parts[0], parts[1], bias)
                    if y is not None:
                        calls += 1
                        if calls in (1, 500):   # a run's log shows it really runs
                            logger.info("Int8 Math: %d multiplies in int8 so far (last %s x %s).", calls,
                                        tuple(input.shape), tuple(weight.shape))
                        return y
            return orig(input, weight, bias)
        linear.__wrapped__ = orig
        torch.nn.functional.linear = linear


def uninstall() -> None:
    """F.linear back as it was (tests)."""
    global _orig_linear, _enabled
    with _lock:
        if _orig_linear is None:
            return
        import torch
        torch.nn.functional.linear = _orig_linear
        _orig_linear = None
        _enabled = False
