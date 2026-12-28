"""v2_worker.py -- Inpainting V2 for Edge Fill, run as a child of Studio (v2_env.py).

The same job file and stdout lines as minimax_worker.py / rose_worker.py:

    python v2_worker.py <job.json>

    job = {"inpainter": "v2", "repo": "<StereoCrafter>", "size": [h, w], "steps": 4, "sampler": "lcm",
           "distill": 1.0, "fp8": true, "offload": "mmgp", "sage": true, "seed": 42, "offload_dir": "...",
           "chunks": [{"frames": "c0_frames.npy", "masks": "c0_masks.npy", "out": "c0_clean.npy"}, ...]}

frames: (F, h, w, 3) uint8; masks: (F, h, w) uint8, nonzero = paint; F is 4n+1, h and w multiples of 16.
out: (F, h, w, 3) uint8, the whole window as V2 gives it back (Edge Fill takes the strip and the band it fades
over). stdout lines: "SAGE on|off", "CHUNK k K", "STEP s S", "DONE k ...", "ERROR text".

Each window is one V2 chunk, one tile (Edge Fill's windows overlap and are cross-faded there). The hole is
greyed (0.5) as Inpainting V2 does before the model sees it.
"""

import json
import os
import sys
import time
import traceback

import numpy as np


def say(*parts):
    print(*parts, flush=True)


def paint(engine, E, frames, masks, prompt_embeds, scheduler, torch, close_holes=False, context=None):
    """One window through V2: (F, h, w, 3) uint8 + (F, h, w) bool -> (F, h, w, 3) uint8. `close_holes`: the mask
    closed and grown as Inpainting V2's Close Holes; `context`: (c, h, w, 3) uint8, the window before's fill of
    this window's first c frames -- they go in as known picture (Steady Context)."""
    cond = torch.from_numpy(frames).permute(3, 0, 1, 2).unsqueeze(0).float().div_(255.0)   # [1, 3, F, h, w]
    mask = torch.from_numpy(masks.astype(np.float32))[None, None].expand(1, 3, *masks.shape).contiguous()
    if close_holes:
        from core.common.mask_close import close_and_grow
        mask = close_and_grow(mask)
    cond = cond * (1.0 - mask) + 0.5 * mask
    if context is not None and len(context):
        c = min(len(context), cond.shape[2])
        cond[:, :, :c] = torch.from_numpy(np.ascontiguousarray(context[-c:])).permute(3, 0, 1, 2).unsqueeze(0).float().div_(255.0)
        mask[:, :, :c] = 0.0
    latents = E.spatial_tiled_process(
        cond, mask, 1, 0, prompt_embeds, engine.transformer, engine.vae, scheduler, engine.videoprocessor,
        engine.vae_scale_factor_spatial, engine.vae_scale_factor_temporal, engine.transformer_patch_size)
    vae = engine.vae
    with torch.no_grad():
        mean = torch.tensor(vae.config.latents_mean, device=latents.device, dtype=torch.float32).view(1, vae.config.z_dim, 1, 1, 1)
        std = torch.tensor(vae.config.latents_std, device=latents.device, dtype=torch.float32).view(1, vae.config.z_dim, 1, 1, 1)
        latents = (latents.float() * std + mean).to(vae.dtype)
        video = vae.decode(latents, return_dict=False)[0]
        video = (video / 2 + 0.5).clamp(0, 1).float().cpu()                                 # [1, 3, F, h, w]
    return (video[0].permute(1, 2, 3, 0).numpy() * 255.0).round().astype(np.uint8)


def main(job_path):
    with open(job_path, encoding="utf-8") as f:
        job = json.load(f)
    sys.path.insert(0, job["repo"])
    import torch                                  # before decord (the engine's VideoReader): load-bearing
    from studio.legacy import install
    install()
    from studio.stages.inpainting_v2 import engine as E, fp8_matmul

    if job.get("fp8"):
        fp8_matmul.set_enabled(True)
    steps = int(job.get("steps", 4))
    count = {"s": 0}

    def hook(n, total):
        count["s"] = n
        say("STEP", n, total)
    E.STEP_HOOK = hook

    engine = E.load_models(E.PRE_TRAINED_PATH, E.TRANSFORMER_PATH, offload_mode=job.get("offload", "mmgp"),
                           use_sageattention=bool(job.get("sage", True)), distill_strength=float(job.get("distill", 0)),
                           disk_offload_dir=job.get("offload_dir") or None)
    say("SAGE", "on" if job.get("sage", True) else "off")
    prompt_embeds = engine.get_prompt_embeds(E.PROMPT)
    engine.release_text_encoder()

    seed = int(job.get("seed", 42))
    chunks = job["chunks"]
    for k, c in enumerate(chunks, 1):
        say("CHUNK", k, len(chunks))
        t0 = time.time()
        torch.manual_seed(seed)
        torch.cuda.manual_seed_all(seed)
        scheduler = E.FlowMatchScheduler()
        scheduler.set_timesteps(num_inference_steps=steps, denoising_strength=1.0)
        scheduler.sampler = "lcm" if str(job.get("sampler", "euler")).lower() == "lcm" else "euler"
        frames = np.load(c["frames"])
        masks = np.load(c["masks"]) > 0
        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
        context = None
        if job.get("steady_context") and c.get("prev_out") and int(c.get("context", 0)) > 0:
            try:                                  # the window before's fill (painted here, or copied whole)
                prev = np.load(c["prev_out"], mmap_mode="r")
                context = np.array(prev[len(prev) - int(c["context"]):])
            except (OSError, ValueError):
                context = None
        out = paint(engine, E, frames, masks, prompt_embeds, scheduler, torch,
                    close_holes=bool(job.get("close_holes")), context=context)
        np.save(c["out"], out)
        peak = torch.cuda.max_memory_allocated() / 2 ** 30 if torch.cuda.is_available() else 0.0
        say("DONE", k, f"{time.time() - t0:.0f}s peak {peak:.1f}GB")
    engine.release()


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as e:                        # the runner shows the first line; the trace goes to stderr
        traceback.print_exc()
        say("ERROR", f"Inpainting V2 failed: {type(e).__name__}: {e}".replace("\n", " "))
        sys.exit(1)
