"""One denoise step profiled, on request (StereoCrafter Studio, 2026-11-22).

Where does a V2 step's time go? NVFP4 made the multiplies ~6x faster yet a step only ~1.6x, and a headless V2
run fills RAM next to an open Studio -- so this runs inside the user's own run. Drop the flag file beside
studio_last_run.log (v2_profile.flag); the next V2 run profiles its second step (warm), writes
v2_profile_report.txt beside it -- the wall time, GPU kernel time by kind (attention, matrix multiplies, copies
to the GPU = MMGP streaming, elementwise, other) and the top kernels -- and deletes the flag. No flag: nothing
happens, not even a torch.profiler import.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
FLAG = ROOT / "v2_profile.flag"
REPORT = ROOT / "v2_profile_report.txt"
#: which step of the first chunk to profile (0-based): the second, after the first's warm-up
STEP = 1

_KINDS = (
    ("attention", ("sage", "attn", "flash", "sdpa", "softmax", "fmha")),
    ("matrix multiplies", ("gemm", "scaled_mm", "cutlass", "sm90", "sm100", "sm120", "xmma", "mma", "cublas")),
    ("copies to/from the GPU", ("memcpy", "htod", "dtoh", "copy_")),
    ("quantize / dequantize", ("quant", "nvfp4", "fp8", "float8", "e4m3", "triton")),
    ("elementwise / norms", ("elementwise", "vectorized", "layer_norm", "rms", "add", "mul", "gelu", "silu", "reduce")),
)


def wanted(i: int) -> bool:
    return i == STEP and FLAG.exists()


def begin(i: int):
    """A started profiler for step `i` when one was asked for, else None."""
    if not wanted(i):
        return None
    try:
        import torch
        from torch.profiler import ProfilerActivity, profile
        torch.cuda.synchronize()
        p = profile(activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA], record_shapes=False)
        p.__enter__()
        return (p, time.perf_counter())
    except Exception:
        logger.warning("Step profile could not start.", exc_info=True)
        return None


def _kind(name: str) -> str:
    n = name.lower()
    for kind, keys in _KINDS:
        if any(k in n for k in keys):
            return kind
    return "other"


def end(handle) -> None:
    """Stop, write the report, drop the flag."""
    if handle is None:
        return
    p, t0 = handle
    try:
        import torch
        torch.cuda.synchronize()
        wall = time.perf_counter() - t0
        p.__exit__(None, None, None)
        rows = []
        for e in p.key_averages():
            cuda_us = getattr(e, "self_device_time_total", None)
            if cuda_us is None:
                cuda_us = getattr(e, "self_cuda_time_total", 0)
            if cuda_us and cuda_us > 0:
                rows.append((e.key, cuda_us / 1e6, e.count))
        rows.sort(key=lambda r: -r[1])
        by_kind = {}
        for name, s, _n in rows:
            by_kind[_kind(name)] = by_kind.get(_kind(name), 0.0) + s
        gpu = sum(by_kind.values())
        lines = [f"V2 step profile, {time.strftime('%Y-%m-%d %H:%M:%S')}",
                 f"wall time of the step: {wall:.2f} s; GPU kernel time: {gpu:.2f} s "
                 f"({100 * gpu / max(wall, 1e-9):.0f} % -- the rest is the GPU waiting: CPU, Python, MMGP's own work)",
                 "", "GPU time by kind:"]
        for kind, s in sorted(by_kind.items(), key=lambda kv: -kv[1]):
            lines.append(f"  {kind:26s} {s:7.2f} s  {100 * s / max(wall, 1e-9):5.1f} % of the step")
        lines += ["", "top kernels (GPU s, calls):"]
        lines += [f"  {s:7.3f}  {n:6d}  {name[:110]}" for name, s, n in rows[:30]]
        REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
        logger.info("Step profile written to %s (wall %.1f s, GPU %.1f s).", REPORT, wall, gpu)
    except Exception:
        logger.warning("Step profile could not be written.", exc_info=True)
    finally:
        try:
            os.remove(FLAG)
        except OSError:
            pass
