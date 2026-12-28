"""fp8_matmul.py -- Inpainting V2's FP8 Math switch (user, 2026-10-31): the transformer's matrix
multiplies in FP8 under MMGP streaming.

MMGP streams the transformer as quanto int8 weights and multiplies in bf16. With this on, each of
those multiplies runs as FP8 instead: the int8 weight (already on the GPU) and the activations are
scaled into FP8 E4M3, one scale each, and torch._scaled_mm multiplies them (RTX 40 / 50 cards:
twice bf16's rate). Measured on a 16 GB RTX 5060 Ti, 81 frames at 1408x768, 2 tiles, 5 steps: a
step 32.5 -> 26.8 s, the clip about 1.15x faster; the result 39.9 dB from the normal run's (37.8 dB
inside the holes), no difference to see.

How: MMGP keeps each layer's own bound forward, so a class patch never reaches it -- but its
QLinearQuantoRouter calls torch.nn.functional.linear(x, self.qweight) at call time. So this wraps
F.linear once, process-wide, and acts only while V2 has it on, only on a quanto int8 weight with a
bf16 CUDA input (only V2 uses quanto in Studio's process); everything else goes straight through.
Off by default; set at each Start (controller._start_now). Not with Torch Compile (untested together).

Three paths, the first the card takes (2026-12-07):
  * Blackwell (RTX 50, compute 10.0+): MXFP8 (mx_linear_q) -- the int8 weight's values straight into FP8 with block
    scales of 1, quanto's row scale on the output's columns; the activations one power-of-two scale per 32 values,
    from torchao's fused Triton kernel; F.scaled_mm with BlockWise1x32 scales. On the 5060 Ti at the user's fastest
    settings (MMGP int8, Sage, LoRA + LCM, 5 steps, 2 tiles, LightVAE Pro; 81 frames 1184x640): a step 20.44 ->
    16.34 s, the chunk's denoise 1.18x, the fill 48.8 dB from the path below (42.1 dB in the holes), no difference
    to see (F:/StereoCrafter Work/v2_mxfp8).
  * row-scaled FP8 (fp8_linear_q) -- RTX 40 / Hopper; torch 2.13 refuses it on sm_120 ("Rowwise scaling is not
    currently supported on your device"), so on an RTX 50 it never ran: that card took the next path until MXFP8.
  * tensor-scaled FP8 with the int8 weight straight in (fp8_linear_t, 2026-12-07) -- where the row-scaled kernel
    is refused (likely RTX 40 too: torch builds it for datacenter cards): the int8 values into FP8 as above, the
    activations one scale for the tensor, quanto's row scale on the output's columns. No bf16 copy of the weight.
  * tensor-scaled FP8 (fp8_linear) -- a weight without int8 data: rebuilt in bf16, one scale each (before 12-07, the
    path every card that refused the row-scaled kernel took for every multiply).

No torch import until it's switched on.
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_enabled = False
_orig_linear = None
#: FP8 multiplies done since the process started (checks read it)
calls = 0


def supported() -> bool:
    """FP8 matmuls need compute capability 8.9 or newer (RTX 40 / 50)."""
    try:
        import torch
        if not torch.cuda.is_available() or not hasattr(torch, "_scaled_mm"):
            return False
        return torch.cuda.get_device_capability() >= (8, 9)
    except Exception:
        return False


def enabled() -> bool:
    return _enabled


def set_enabled(on: bool) -> bool:
    """Switch it for the next run; returns whether it's on (off where the card can't)."""
    global _enabled
    on = bool(on)
    if on and not supported():
        logger.info("FP8 Math needs an RTX 40 or 50 series card: running the normal way.")
        on = False
    if on:
        _install()
    if on != _enabled:
        logger.info("FP8 Math %s for Inpainting V2.", "on" if on else "off")
    _enabled = on
    return on


#: whether the MXFP8 kernel runs here (None: not tried yet; False after it refused once, or not a Blackwell card)
_mx_ok = None
_unit_scales = {}


def mx_supported() -> bool:
    """MXFP8 matmuls need a Blackwell card (compute capability 10.0+: RTX 50) and torch's F.scaled_mm."""
    try:
        import torch
        import torch.nn.functional as Fn
        if not torch.cuda.is_available() or not hasattr(Fn, "scaled_mm"):
            return False
        return torch.cuda.get_device_capability() >= (10, 0)
    except Exception:
        return False


def _unit_scale(n, k, device):
    """The blocked (cuBLAS 128x4) e8m0 scales of an [n, k] weight, all 2^0: one per shape, kept."""
    import torch
    key = (n, k, str(device))
    s = _unit_scales.get(key)
    if s is None:
        from torchao.prototype.mx_formats.kernels import triton_mx_block_rearrange
        s = triton_mx_block_rearrange(torch.full((n, k // 32), 127, dtype=torch.uint8, device=device))
        s = _unit_scales[key] = s.view(torch.float8_e8m0fnu).flatten()
    return s


def mx_linear_q(x, qw, bias=None):
    """x [..., K] bf16, qw a quanto int8 weight [N, K] -> [..., N] bf16 in MXFP8; None where it can't (a card
    before Blackwell, a shape it won't take, or the kernel refusing once -- the FP8 paths then)."""
    global _mx_ok
    if _mx_ok is False:
        return None
    if _mx_ok is None and not mx_supported():
        _mx_ok = False
        return None
    import torch
    data, scale = getattr(qw, "_data", None), getattr(qw, "_scale", None)
    if data is None or scale is None or data.dtype != torch.int8 or data.dim() != 2:
        return None
    n, k = data.shape
    if scale.numel() != n or k % 32 or n % 16 or x.shape[-1] != k:
        return None
    x2 = x.reshape(-1, k)
    if x2.shape[0] < 16:
        return None
    try:
        import torch.nn.functional as Fn
        from torch.nn.functional import ScalingType, SwizzleType
        from torchao.prototype.mx_formats.kernels import triton_mx_block_rearrange, triton_to_mxfp8_dim0
        xq, xs = triton_to_mxfp8_dim0(x2.contiguous())
        xs = triton_mx_block_rearrange(xs.view(torch.uint8)).view(torch.float8_e8m0fnu).flatten()
        # |int8| <= 127 sits inside E4M3's range: the values go straight in, a block scale of 1 (a power of two
        # couldn't add precision to them); quanto's per-row scale goes on the output's columns
        y = Fn.scaled_mm(xq, data.to(torch.float8_e4m3fn).t(), scale_a=xs, scale_recipe_a=ScalingType.BlockWise1x32,
                         scale_b=_unit_scale(n, k, data.device), scale_recipe_b=ScalingType.BlockWise1x32,
                         swizzle_a=SwizzleType.SWIZZLE_32_4_4, swizzle_b=SwizzleType.SWIZZLE_32_4_4,
                         output_dtype=torch.bfloat16)
    except Exception as e:      # an older torch / torchao, or the kernel refusing: the FP8 paths from now on
        _mx_ok = False
        logger.info("FP8 Math: MXFP8 isn't available here (%s); using FP8.", e)
        return None
    if _mx_ok is None:
        _mx_ok = True
        logger.info("FP8 Math: MXFP8 (Blackwell: block-scaled, int8 weights straight in).")
    y = y * scale.reshape(1, n).to(y.dtype)
    if bias is not None:
        y = y + bias.to(y.dtype)
    return y.reshape(*x.shape[:-1], n)


def _is_int8(w) -> bool:
    qtype = getattr(w, "qtype", None)
    return qtype is not None and getattr(qtype, "name", "") == "qint8" and hasattr(w, "dequantize")


def _to_fp8(t):
    import torch
    s = t.abs().amax().float().clamp_(min=1e-12).div_(448.0)        # E4M3's largest value
    return (t * (1.0 / s).to(t.dtype)).to(torch.float8_e4m3fn), s


def fp8_linear(x, w, bias=None):
    """x [..., K] bf16, w [N, K] bf16 -> [..., N] bf16; None for shapes the FP8 kernel won't take."""
    import torch
    k = x.shape[-1]
    x2 = x.reshape(-1, k)
    m, n = x2.shape[0], w.shape[0]
    if m < 16 or k % 16 or n % 16:
        return None
    # rows padded to a multiple of 16 (the kernel's need), cropped after: a V2 tile at 1184x640 / tile overlap 128
    # is 20,664 rows -- unpadded, every multiply there went bf16 and FP8 Math did nothing (2026-11-22, found by a
    # step profile: no FP8 kernels at all; with it, a step 22.3 -> 19.0 s, the fill 45 dB from bf16's)
    pad = (-m) % 16
    if pad:
        x2 = torch.cat([x2, x2.new_zeros(pad, k)])
    x8, sx = _to_fp8(x2)
    w8, sw = _to_fp8(w)
    y = torch._scaled_mm(x8, w8.t(), scale_a=sx, scale_b=sw, out_dtype=x.dtype)
    if pad:
        y = y[:m]
    if bias is not None:
        y = y + bias.to(x.dtype)
    return y.reshape(*x.shape[:-1], n)


#: whether the row-scaled kernel runs on this card / torch (None: not tried yet; False after it refused once)
_rowwise_ok = None


def fp8_linear_q(x, qw, bias=None):
    """x [..., K] bf16, qw a quanto int8 weight [N, K] -> [..., N] bf16; None where it can't (the caller falls
    back to fp8_linear). The faster path (2026-11-28): the int8 values go straight into FP8 (|v| <= 127 needs no
    scale) and quanto's own per-row scale rides into the kernel, so the weight is never rebuilt in bf16 nor
    scanned for its largest value -- that was 4-5 passes over every weight, each multiply, each step. The
    activations get one scale per row (as precise or more than one for the whole tensor), from one max pass."""
    global _rowwise_ok
    if _rowwise_ok is False:
        return None
    import torch
    data, scale = getattr(qw, "_data", None), getattr(qw, "_scale", None)
    if data is None or scale is None or data.dtype != torch.int8 or data.dim() != 2:
        return None
    n, k = data.shape
    if scale.numel() != n or k % 16 or n % 16 or x.shape[-1] != k:
        return None
    x2 = x.reshape(-1, k)
    m = x2.shape[0]
    if m < 16:
        return None
    try:
        sx = torch.linalg.vector_norm(x2, ord=float("inf"), dim=1, keepdim=True).float()
        sx = sx.clamp_(min=1e-12).div_(448.0)
        x8 = (x2 * (1.0 / sx).to(x2.dtype)).to(torch.float8_e4m3fn)
        pad = (-m) % 16
        if pad:  # the kernel's rows, a multiple of 16 -- padded in FP8 (a quarter of a bf16 copy), cropped after
            x8 = torch.cat([x8, x8.new_zeros(pad, k)])
            sx = torch.cat([sx, sx.new_ones(pad, 1)])
        w8 = data.to(torch.float8_e4m3fn)
        y = torch._scaled_mm(x8, w8.t(), scale_a=sx, scale_b=scale.reshape(1, n).float(), out_dtype=x.dtype)
    except Exception as e:  # an older torch / card without row-scaled FP8: the tensor-scaled path from now on
        _rowwise_ok = False
        logger.info("FP8 Math: row-scaled FP8 isn't available here (%s); using the tensor-scaled path.", e)
        return None
    if _rowwise_ok is None:
        _rowwise_ok = True
        logger.info("FP8 Math: row-scaled FP8 (int8 weights straight in, no bf16 copy).")
    if pad:
        y = y[:m]
    if bias is not None:
        y = y + bias.to(x.dtype)
    return y.reshape(*x.shape[:-1], n)


def fp8_linear_t(x, qw, bias=None):
    """x [..., K] bf16, qw a quanto int8 weight [N, K] -> [..., N] bf16; the tensor-scaled kernel (every FP8 card
    has it) with the int8 values straight in -- no bf16 copy of the weight, no max scan of it -- and quanto's row
    scale on the output's columns. One scale for the activations (one max pass). None where it can't."""
    import torch
    data, scale = getattr(qw, "_data", None), getattr(qw, "_scale", None)
    if data is None or scale is None or data.dtype != torch.int8 or data.dim() != 2:
        return None
    n, k = data.shape
    if scale.numel() != n or k % 16 or n % 16 or x.shape[-1] != k:
        return None
    x2 = x.reshape(-1, k)
    m = x2.shape[0]
    if m < 16:
        return None
    x8, sx = _to_fp8(x2)
    pad = (-m) % 16
    if pad:  # the kernel's rows, a multiple of 16 -- padded in FP8, cropped after
        x8 = torch.cat([x8, x8.new_zeros(pad, k)])
    one = torch.ones((), dtype=torch.float32, device=x.device)
    y = torch._scaled_mm(x8, data.to(torch.float8_e4m3fn).t(), scale_a=sx, scale_b=one, out_dtype=x.dtype)
    if pad:
        y = y[:m]
    y = y * scale.reshape(1, n).to(y.dtype)
    if bias is not None:
        y = y + bias.to(y.dtype)
    return y.reshape(*x.shape[:-1], n)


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
            if (_enabled and _is_int8(weight) and input.is_cuda and input.dtype == torch.bfloat16
                    and weight.dim() == 2):
                y = mx_linear_q(input, weight, bias)
                if y is None:
                    y = fp8_linear_q(input, weight, bias)
                if y is None:
                    y = fp8_linear_t(input, weight, bias)
                if y is None:
                    y = fp8_linear(input, weight.dequantize().to(torch.bfloat16), bias)
                if y is not None:
                    calls += 1
                    if calls in (1, 500):   # a run's log shows it really runs (2026-11-22)
                        logger.info("FP8 Math: %d multiplies in FP8 so far (last %s x %s).", calls,
                                    tuple(input.shape), tuple(weight.shape))
                    return y
            return orig(input, weight, bias)
        linear.__wrapped__ = orig
        torch.nn.functional.linear = linear


def uninstall() -> None:
    """F.linear back as it was (tests)."""
    global _orig_linear, _enabled, _rowwise_ok, _mx_ok
    _rowwise_ok = None
    _mx_ok = None
    with _lock:
        if _orig_linear is None:
            return
        import torch
        torch.nn.functional.linear = _orig_linear
        _orig_linear = None
        _enabled = False
