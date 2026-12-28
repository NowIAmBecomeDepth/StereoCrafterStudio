"""minimax_worker.py -- MiniMax-Remover for Edge Fill, run as a child of Studio (minimax_env.py).

Studio starts it with its own Python, so the ~6 GB it takes of the card goes when it ends. It imports
nothing from Studio. The same job file and stdout lines as rose_worker.py:

    python minimax_worker.py <job.json>

    job = {"inpainter": "minimax", "model_dir": ".../MiniMax-Remover", "size": [h, w], "steps": 6,
           "seed": 42, "dilate": 6,
           "chunks": [{"frames": "c0_frames.npy", "masks": "c0_masks.npy", "out": "c0_clean.npy"}, ...]}

frames: (F, h, w, 3) uint8; masks: (F, h, w) uint8, nonzero = paint; F is 4n+1, h and w multiples of
16. out: (F, h, w, 3) uint8 -- the whole frame as MiniMax-Remover gives it back (Edge Fill takes the
strip and the band it fades over). stdout lines: "SAGE on|off", "VAE tiles|whole", "CHUNK k K",
"STEP s S", "DONE k ...", "ERROR text", "VRAM cap x|none". "vae_tiling": false in the job decodes each
chunk in one piece; "vram_cap" (default 0.88, 0 = none) is the share of the card it may use.
"light_vae": {"module": ".../core/common/light_vae.py", "path": ".../LightVAE/<file>", "variant": "pro"|"lite"}
decodes with LightVAE instead of the Wan VAE's own decoder (prints "VAE light pro|lite"); its module is loaded
from that file, so the worker still imports nothing of Studio's packages.

Its transformer's attention runs through SageAttention where Studio has it (user, 2026-11-03: "lets try sage
attention"; prototypes/minimax_remover/speed.py, a 49-frame 384x784 window: the transformer 24.0 s -> 11.7 s,
the window 39.8 s -> 27.5 s, the strip 0.2 levels from SDPA's on average, its error against the real picture
9.66 -> 9.65). Its VAE keeps PyTorch's own attention.
"""

import json
import sys
import time
import traceback

import numpy as np


def say(*parts):
    print(*parts, flush=True)


def use_sage(module):
    """The transformer module's attention (its AttnProcessor2_0 calls F.scaled_dot_product_attention) through
    SageAttention; anything it can't take, and everything after a failure, through PyTorch's own. Prints
    "SAGE on|off"."""
    import torch.nn.functional as Fn
    try:
        from sageattention import sageattn
    except Exception as e:                       # not installed, or a broken build (a DLL, Triton)
        if not isinstance(e, ImportError):
            print(f"SageAttention didn't load ({e}); PyTorch's own attention.", file=sys.stderr, flush=True)
        say("SAGE", "off")
        return
    plain = Fn.scaled_dot_product_attention
    state = {"ok": True}

    class Functional:
        """torch.nn.functional for that module only, its attention Sage's"""
        def __getattr__(self, name):
            return getattr(Fn, name)

        @staticmethod
        def scaled_dot_product_attention(q, k, v, attn_mask=None, dropout_p=0.0, is_causal=False, **kw):
            if state["ok"] and attn_mask is None and not is_causal and q.shape[-1] in (64, 96, 128):
                import torch
                try:
                    return sageattn(q.half(), k.half(), v.half(), tensor_layout="HND", is_causal=False).to(q.dtype)
                except torch.OutOfMemoryError:
                    torch.cuda.empty_cache()     # this call only: PyTorch's own, Sage kept for the next
                except Exception as e:
                    state["ok"] = False
                    print(f"SageAttention failed ({e}); PyTorch's own attention from here on.",
                          file=sys.stderr, flush=True)
            return plain(q, k, v, attn_mask=attn_mask, dropout_p=dropout_p, is_causal=is_causal, **kw)

    module.F = Functional()
    say("SAGE", "on")


def vae_tiles(pipe, job, free=None):
    """The Wan VAE encodes and decodes in diffusers' 256 px tiles (stride 192) unless the job says
    "vae_tiling": false (user, 2026-11-26: "make it do tiles"; a 640x1040 chunk of 121, then 81 frames
    spilled out of the 16 GB card at its one-piece decode). Prints "VAE tiles|whole". With `free`
    (torch.cuda.empty_cache), what the transformer's steps left in PyTorch's cache is given back before
    every encode and decode: tiled, the decode still spilled while that cache held the card full."""
    if job.get("vae_tiling", True):
        pipe.vae.enable_tiling()
        say("VAE", "tiles")
    else:
        say("VAE", "whole")
    if free is not None:
        for name in ("encode", "decode"):
            inner = getattr(pipe.vae, name)

            def freed(*a, _inner=inner, **k):
                free()
                return _inner(*a, **k)
            setattr(pipe.vae, name, freed)


def light_decoder(pipe, job):
    """LightVAE (user, 2026-12-04; core/common/light_vae.py) for the Wan VAE's decode, when the job names one:
    a 81-frame 800x448 chunk's decode 20.2 s -> 8.0 s with Pro (44.2 dB from Wan's), 2.0 s with Lite (softer).
    The pipeline hands decode raw latents, as LightVAE takes them. Out of memory: Wan's own decode, this call.
    Prints "VAE light pro|lite"."""
    spec = job.get("light_vae")
    if not spec:
        return
    import importlib.util
    import torch
    loader = importlib.util.spec_from_file_location("light_vae", spec["module"])
    light_vae = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(light_vae)
    dec = light_vae.LightDecoder(spec["path"], device="cuda:0")
    wan_decode = pipe.vae.decode

    def decode(z, return_dict=True, **k):
        try:
            out = dec.decode(z).to(z.dtype)
        except torch.OutOfMemoryError:
            torch.cuda.empty_cache()
            print("LightVAE ran out of graphics memory: Wan's own decode for this chunk.", file=sys.stderr,
                  flush=True)
            return wan_decode(z, return_dict=return_dict, **k)
        if return_dict:
            from diffusers.models.autoencoders.vae import DecoderOutput
            return DecoderOutput(sample=out)
        return (out,)
    pipe.vae.decode = decode
    say("VAE", "light", spec.get("variant", "pro"))


def cap_vram(job, set_fraction):
    """At most "vram_cap" of the card (default 0.88; 0 = no cap) for this worker (user, 2026-11-26: "i dont
    want vram spill"). Windows lets CUDA run on into shared system memory, which crawls; at the cap PyTorch
    gives back its cache and retries, and failing that stops with out-of-memory instead of spilling.
    PyTorch's expandable_segments isn't supported on Windows. Prints "VRAM cap x|none"."""
    cap = float(job.get("vram_cap", 0.88))
    if 0 < cap < 1:
        set_fraction(cap)
        say("VRAM", "cap", cap)
    else:
        say("VRAM", "cap", "none")


def main(job_path):
    with open(job_path, encoding="utf-8") as f:
        job = json.load(f)
    sys.path.insert(0, job["model_dir"])        # the authors' two code files, beside the weights
    import torch
    from diffusers.models import AutoencoderKLWan
    from diffusers.schedulers import UniPCMultistepScheduler
    import transformer_minimax_remover
    from pipeline_minimax_remover import Minimax_Remover_Pipeline
    from transformer_minimax_remover import Transformer3DModel
    if job.get("sage", True):
        use_sage(transformer_minimax_remover)
    cap_vram(job, lambda f: torch.cuda.set_per_process_memory_fraction(f, 0))

    d = job["model_dir"]
    pipe = Minimax_Remover_Pipeline(
        transformer=Transformer3DModel.from_pretrained(f"{d}/transformer", torch_dtype=torch.float16),
        vae=AutoencoderKLWan.from_pretrained(f"{d}/vae", torch_dtype=torch.float16),
        scheduler=UniPCMultistepScheduler.from_pretrained(f"{d}/scheduler")).to("cuda:0")
    pipe.set_progress_bar_config(disable=True)
    light_decoder(pipe, job)                     # before vae_tiles: its cache-freeing wraps this decode too
    vae_tiles(pipe, job, free=torch.cuda.empty_cache)
    steps = int(job.get("steps", 6))
    count = {"s": 0}
    step = pipe.scheduler.step

    def counted(*a, **k):                        # each denoising step, as ROSE's worker says it
        out = step(*a, **k)
        count["s"] += 1
        say("STEP", count["s"], steps)
        return out
    pipe.scheduler.step = counted

    chunks = job["chunks"]
    for k, c in enumerate(chunks, 1):
        say("CHUNK", k, len(chunks))
        t0 = time.time()
        frames = np.load(c["frames"])
        masks = np.load(c["masks"]) > 0
        n, h, w = masks.shape
        count["s"] = 0
        torch.cuda.reset_peak_memory_stats()
        with torch.no_grad():
            video = pipe(images=torch.from_numpy(frames).float() / 127.5 - 1.0,
                         masks=torch.from_numpy(masks.astype(np.float32))[..., None],
                         num_frames=n, height=h, width=w, num_inference_steps=steps,
                         generator=torch.Generator(device="cuda:0").manual_seed(int(job.get("seed", 42))),
                         iterations=int(job.get("dilate", 6))).frames[0]
        np.save(c["out"], (np.clip(video, 0.0, 1.0) * 255.0).round().astype(np.uint8))
        say("DONE", k, f"{time.time() - t0:.0f}s peak {torch.cuda.max_memory_allocated() / 2 ** 30:.1f}GB")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as e:                       # the runner shows the first line; the trace goes to stderr
        traceback.print_exc()
        say("ERROR", f"MiniMax-Remover failed: {type(e).__name__}: {e}".replace("\n", " "))
        sys.exit(1)
