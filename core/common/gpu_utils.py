"""GPU and hardware utilities for StereoCrafter."""

import logging
import subprocess
import gc


class _LazyTorch:
    """torch, imported on first use: encoding_utils imports this module for its option lists at Studio's start,
    and torch is ~3.5 s of it (user, 2026-12-04: "make ... startup faster")."""

    def __getattr__(self, name):
        import torch as _torch
        globals()["torch"] = _torch
        return getattr(_torch, name)


torch = _LazyTorch()

logger = logging.getLogger(__name__)

CUDA_AVAILABLE = False
_CUDA_CHECK_CACHE = None

def check_cuda_availability() -> bool:
    """
    Checks if CUDA is available via PyTorch and if nvidia-smi can run.
    Sets and returns the global CUDA_AVAILABLE flag.
    """
    global CUDA_AVAILABLE, _CUDA_CHECK_CACHE
    if _CUDA_CHECK_CACHE is not None:
        return _CUDA_CHECK_CACHE

    if torch.cuda.is_available():
        logger.info("PyTorch reports CUDA is available.")
        try:
            # Further check with nvidia-smi for robustness
            # no window of its own: Studio is windowless, and one popped up and took the focus (2026-10-24)
            subprocess.run(["nvidia-smi"], capture_output=True, check=True, timeout=2, encoding="utf-8",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            logger.debug("CUDA detected (nvidia-smi also ran successfully). NVENC can be used.")
            CUDA_AVAILABLE = True
        except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            logger.warning(
                "nvidia-smi not found or failed. CUDA is reported by PyTorch but NVENC availability cannot be fully confirmed. Proceeding with PyTorch's report."
            )
            CUDA_AVAILABLE = True  # Rely on PyTorch if nvidia-smi not found
        except Exception as e:
            logger.error(f"Unexpected error during nvidia-smi check: {e}. Relying on PyTorch's report for CUDA.")
            CUDA_AVAILABLE = True  # Rely on PyTorch as a fallback
    else:
        logger.info("PyTorch reports CUDA is NOT available. NVENC will not be used.")
        CUDA_AVAILABLE = False

    _CUDA_CHECK_CACHE = CUDA_AVAILABLE
    return CUDA_AVAILABLE

def release_cuda_memory():
    """Releases GPU memory and performs garbage collection."""
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            logger.debug("CUDA cache cleared.")
        gc.collect()
        logger.debug("Python garbage collector invoked.")
    except Exception as e:
        logger.error(f"Error releasing VRAM or during garbage collection: {e}", exc_info=True)


def release_pinned_memory():
    """Gives back the page-locked RAM PyTorch keeps cached after its tensors are freed. empty_cache() doesn't:
    Inpainting V2's MMGP pins ~13 GB, and after its engine was released Studio still held it, so Edge Fill's
    own V2 (a child process) couldn't pin its weights and failed with CUDA out of memory (2026-11-23).
    Only unused cached blocks go; call it after an engine is dropped, not mid-job."""
    try:
        gc.collect()
        host_empty = getattr(torch._C, "_host_emptyCache", None)
        if host_empty is not None and torch.cuda.is_available():
            host_empty()
    except Exception as e:
        logger.debug(f"Could not release cached pinned memory: {e}")
