# SPDX-License-Identifier: GPL-3.0-only -- runs inside ComfyUI with Rowan's nodes, both GPL-3.0 (LICENSE-GPL-3.0.txt)
"""h3_worker.py -- one clip through H3Depth, in H3's own Python, with ComfyUI's code but no ComfyUI server.

    <H3>/.venv/Scripts/python.exe h3_worker.py --clip C --out DEPTH.mkv [--limit N] [--compare BASE] ...
    ... h3_worker.py --serve [options]    Studio's H3 tab: the model loads once, then a clip per JSON line on stdin
                                          ({"clip", "out", "limit"}); "done" or "failed" ends each, EOF ends it all
    ... h3_worker.py --serve --upscale    the 2x step alone, H3's model not loaded: each line's "depth" is the clip's
                                          16-bit 1x map (deleted once used), "limit" its frames
    ... h3_worker.py --selfcheck          imports everything, loads no model

<H3> is the H3DEPTH_DIR environment variable: the folder h3_env.py sets up (Rowan's nodes in custom_nodes/h3_depth_tools,
models/, ComfyUI/). The pack is used unchanged. Importing ComfyUI's main.py (not running it) does its
set-up -- the DynamicVRAM patcher that streams a model bigger than the card -- and starts no server.

Writes the 16-bit FFV1 depth (near bright, 0..1 on 0..65535) at the clip's OWN frame rate: the pack's default
resamples to 24 fps, which would break the map's frame-for-frame match with the clip. Lines on stdout that start
with "@H3 " are JSON events for whoever started this; the rest is log.
"""

import argparse
import json
import os
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [p for p in sys.path if os.path.abspath(p or os.getcwd()) != _HERE]     # none of our files shadow theirs

H3 = os.path.abspath(os.environ["H3DEPTH_DIR"])
COMFY = os.path.join(H3, "ComfyUI")
MODELS = os.path.join(H3, "models")
UNET = "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
VAE = "minimax_h3_video_vae_fp16.safetensors"
LORA = "minimax_h3_depth_d10_step40000.safetensors"
HEAD = "h3_depth_head_c_d10.safetensors"
HEAD_2X = "h3_depth_head_2x_d10.safetensors"
_OUT = sys.stdout
_SAYING = threading.Lock()       # layers.py speaks from a thread


def say(event, **kw):
    with _SAYING:
        _OUT.write("@H3 " + json.dumps({"event": event, **kw}) + "\n")
        _OUT.flush()


def parse():
    p = argparse.ArgumentParser()
    p.add_argument("--selfcheck", action="store_true")
    p.add_argument("--serve", action="store_true")
    p.add_argument("--upscale", action="store_true")
    p.add_argument("--clip")
    p.add_argument("--out")
    p.add_argument("--compare", default="", help="also write BASE.mp4: RGB | depth")
    p.add_argument("--long-side", type=int, default=1280)
    p.add_argument("--window", type=int, default=124)
    p.add_argument("--context", type=int, default=12)
    p.add_argument("--handover", type=int, default=5)
    p.add_argument("--packing", choices=("auto", "4", "2", "1"), default="auto")
    p.add_argument("--sensitivity", type=float, default=1.0)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--two-x", action="store_true")
    p.add_argument("--spark-attn", action="store_true", help="ComfyUI's Spark-Attn in the main model")
    p.add_argument("--plain", action="store_true", help="the pack exactly as it is, without speed.py")
    p.add_argument("--limit", type=int, default=0, help="only the first N frames")
    return p.parse_args()


def missing_models(two_x):
    need = [("diffusion_models", UNET), ("vae", VAE), ("loras", LORA), ("depth_heads", HEAD)]
    if two_x:
        need.append(("depth_heads", HEAD_2X))
    return [os.path.join(MODELS, d, f) for d, f in need if not os.path.isfile(os.path.join(MODELS, d, f))]


def start_comfy():
    """ComfyUI's own set-up, as `python main.py` does it up to its __main__ part; then the pack."""
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")      # as main.py forces on Windows
    os.environ["HF_HUB_OFFLINE"] = "1"                      # nothing here may fetch anything
    work = os.path.join(H3, "work")
    os.makedirs(work, exist_ok=True)
    sys.argv = ["main.py", "--models-directory", MODELS, "--output-directory", work, "--disable-all-custom-nodes"]
    sys.path.insert(0, COMFY)
    import comfy.options
    comfy.options.enable_args_parsing()     # first: whoever imports comfy.cli_args next (cuda_malloc) fixes the options
    import cuda_malloc  # noqa: F401 -- before torch: sets the allocator
    import main  # noqa: F401
    import comfy.memory_management as cmm
    import folder_paths
    if os.path.normcase(folder_paths.models_dir) != os.path.normcase(MODELS):
        raise RuntimeError(f"ComfyUI looks for models in {folder_paths.models_dir}, not {MODELS}")
    sys.path.append(os.path.join(H3, "custom_nodes"))
    import h3_depth_tools  # noqa: F401
    from h3_depth_tools import export3d, long_video, nodes_video, video_io
    return bool(getattr(cmm, "aimdo_enabled", False)), nodes_video, long_video, video_io, export3d


def source(video_io, clip, limit):
    """The pack's description of the clip (its Load Video node's), every frame at the clip's own rate."""
    info = video_io.probe(clip)
    n = limit if limit > 0 else info["frames"]              # Studio always sends its count; the pack's is a guess
    return n, {"path": clip, "width": info["width"], "height": info["height"], "fps": str(info["fps"]),
               "source_fps": str(info["fps"]), "resample": False, "start": 0.0,
               "duration": None,                            # every_frame() ends the reading, by count
               "frames_est": n, "audio": False}


#: a map this many frames off the clip's count is kept (a damaged end); further off it is an error
SHORT_TAIL = 3


class every_frame:
    """While on, the pack's readers give each stored frame once, and no more than `n` of them (0: all).

    ffmpeg's default for raw frames is a constant rate: it repeats and drops frames to fill gaps in the clip's times, which
    a clip cut without re-encoding (any .mkv, trailers) often has. The map then had frames the clip hasn't, or was thrown
    away at the end: "the depth has 195 frames, the clip 197" (a 2.0 user, 2026-12-29)."""

    def __init__(self, video_io, n=0):
        self.video_io, self.n = video_io, int(n)

    def __enter__(self):
        real, n = self.video_io.subprocess, self.n
        self.real = real

        class Subprocess:
            def __getattr__(self, name):
                return getattr(real, name)

            @staticmethod
            def Popen(cmd, *args, **kw):
                if cmd[-1] == "-" and "rawvideo" in cmd:        # a reader; the writers end in their file's name
                    cmd = [*cmd[:-1], "-fps_mode", "passthrough", *(["-frames:v", str(n)] if n > 0 else []), "-"]
                return real.Popen(cmd, *args, **kw)

        self.video_io.subprocess = Subprocess()
        return self

    def __exit__(self, *exc):
        self.video_io.subprocess = self.real


def speed_up(long_video, model):
    """speed.py's faster decoder. Loaded by path: this folder is kept off sys.path (see the top)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("h3_speed", os.path.join(_HERE, "speed.py"))
    speed = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(speed)
    speed.install(long_video, model)


def by_path(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location("h3_" + name, os.path.join(_HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def spark_attn(model):
    """ComfyUI's Spark-Attn (its Model Sparse Attention node) on the main model: 40 % of the key blocks in full, the guide
    video's too. 20 % is faster but pulls deep openings nearer (user, 2026-12-22: 40, and no number in the name)."""
    from comfy_extras.nodes_sparse_attention import BlockSparseAttention
    return BlockSparseAttention.execute(model, {"selection": "spark-attn", "keep_percent": 40.0}, 0.0, 1.0,
                                        sink_conditioning="text_and_audio", verbose=True).result[0]


def load(a):
    """ComfyUI set up and the model loaded: (the pack's modules, its pipe)."""
    gone = ([] if os.path.isfile(os.path.join(MODELS, "depth_heads", HEAD_2X)) else [HEAD_2X]) if a.upscale \
        else missing_models(a.two_x)
    if gone:
        raise SystemExit("H3Depth is missing: " + ", ".join(gone))
    t0 = time.perf_counter()
    dynamic, nodes_video, long_video, video_io, export3d = start_comfy()
    import torch
    say("ready", dynamic_vram=dynamic, torch=torch.__version__, gpu=torch.cuda.get_device_name(),
        seconds=round(time.perf_counter() - t0, 1))
    if a.upscale:
        net = nodes_video._load_2x(os.path.join(MODELS, "depth_heads", HEAD_2X))
        say("loaded", seconds=round(time.perf_counter() - t0, 1))
        return (long_video, video_io, export3d), net
    if not dynamic:
        say("warning", text="ComfyUI's DynamicVRAM is off: the model may not fit")
    with torch.inference_mode():                            # as ComfyUI runs every node
        pipe = nodes_video.H3DepthModelLoader().load(UNET, LORA, VAE, HEAD, nodes_video.CACHED_CAPTION,
                                                     HEAD_2X if a.two_x else "off")[0]
        if a.spark_attn:
            pipe["model"] = spark_attn(pipe["model"])
    if not a.plain:
        speed_up(long_video, pipe["model"])
        # the pack's own faster depth head (its loader turns it on only together with an INT8 decoder that is further off).
        # 2026-12-27, 209 frames at 1280x960: decode 254 -> 223 s, the depth at most 0.04 of 255 different
        pipe["head"].fast = True
        try:                                                # how far each window is; H3 runs without it just as well
            pipe["layers"] = by_path("layers").Layers(long_video, pipe, say)
        except Exception as e:
            say("warning", text=f"no progress within a window ({type(e).__name__}: {e})")
    say("loaded", seconds=round(time.perf_counter() - t0, 1))
    return (long_video, video_io, export3d), pipe


def one_clip(mods, pipe, a, clip, out, limit=0, compare=""):
    import torch
    long_video, video_io, export3d = mods
    n, src = source(video_io, clip, limit)

    def progress(i, total, info=None):
        info = info or {}
        say("progress", done=int(i), total=int(total), window=info.get("window"), stage=info.get("stage", "depth"),
            last_window_s=info.get("last_window_s"), elapsed_s=info.get("elapsed_s"))

    layers = (pipe or {}).get("layers")
    if layers is not None:
        layers.begin()
        progress.phase = layers.phase                       # run_depth says there what it is doing

    # the pack doesn't say where its windows meet: its reader does (joins.py)
    readers, packed = [], long_video.PackedReader

    def reader(*args, **kw):
        readers.append(packed(*args, **kw))
        return readers[-1]

    root, ext = os.path.splitext(out)
    part = root + ".part" + (ext or ".mkv")
    try:
        long_video.PackedReader = reader
        with torch.inference_mode(), every_frame(video_io, limit):
            res = long_video.run_depth(pipe, src, a.long_side, a.window, a.context, a.seed, part, progress=progress,
                                       blend=a.handover, per_latent=0 if a.packing == "auto" else int(a.packing),
                                       sensitivity=a.sensitivity)
            if abs(res["frames"] - n) > SHORT_TAIL:
                raise RuntimeError(f"the depth has {res['frames']} frames, the clip {n}")
            os.replace(part, out)
            res["path"] = out
            files = export3d.save_depth(res, "compare", compare, False, False, debug=True) if compare else []
    finally:
        long_video.PackedReader = packed
        if layers is not None:
            layers.end()
        if os.path.exists(part):
            os.remove(part)
    say("done", path=out, compare=files, frames=res["frames"], width=res["width"], height=res["height"],
        joins=by_path("joins").starts(readers[0].keep, res["windows"], a.window, a.context),
        windows=res["windows"], seconds=res["seconds"], timing=res["timing"], packing=res["packing"],
        torch_peak_gb=round(torch.cuda.max_memory_allocated() / 2 ** 30, 2))


def upscale_clip(mods, net, clip, depth, out, n):
    """The pack's own 2x pass on a map made earlier: `depth` (W x H, n frames) and the clip's picture -> `out` (2x)."""
    from fractions import Fraction
    import torch
    long_video, video_io, _ = mods
    info = video_io.probe(depth)
    w, h = info["width"], info["height"]
    _, src = source(video_io, clip, n)
    part = os.path.splitext(out)[0] + ".part.mkv"
    t0 = time.perf_counter()

    def progress(i, total, inf=None):
        say("progress", done=int(i), total=int(total), window=None, stage="2x", elapsed_s=(inf or {}).get("elapsed_s"))

    try:
        with torch.inference_mode(), every_frame(video_io, n):
            long_video.upscale_pass(net, depth, part, src, Fraction(src["fps"]), w, h, n, progress, t0)
        os.replace(part, out)
    finally:
        if os.path.exists(part):
            os.remove(part)
    say("done", path=out, frames=n, width=2 * w, height=2 * h, windows=0, joins=[],
        seconds=round(time.perf_counter() - t0, 2),
        torch_peak_gb=round(torch.cuda.max_memory_allocated() / 2 ** 30, 2))


def run(a):
    mods, pipe = load(a)
    one_clip(mods, pipe, a, a.clip, a.out, a.limit, a.compare)


def serve(a):
    # the jobs' pipe is taken off fd 0 first: nothing started from here (the pack's ffprobe) may read from it
    jobs = os.fdopen(os.dup(0), "r", encoding="utf-8")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    mods, pipe = load(a)
    import gc
    import traceback
    import comfy.model_management as mm
    for line in jobs:
        if not line.strip():
            continue
        job = json.loads(line)
        try:
            if a.upscale:
                upscale_clip(mods, pipe, job["clip"], job["depth"], job["out"], int(job["limit"]))
            else:
                one_clip(mods, pipe, a, job["clip"], job["out"], int(job.get("limit") or 0))
        except Exception as e:
            traceback.print_exc()
            say("failed", text=f"{type(e).__name__}: {e}", oom="out of memory" in str(e).lower() or "OutOfMemory" in type(e).__name__)
        gc.collect()
        mm.soft_empty_cache()


def selfcheck():
    dynamic, *_ = start_comfy()
    import comfy.ldm.modules.attention as attn
    import folder_paths
    import torch
    unseen = [f for d, f in (("diffusion_models", UNET), ("vae", VAE), ("loras", LORA), ("depth_heads", HEAD))
              if folder_paths.get_full_path(d, f) is None]
    say("selfcheck", torch=torch.__version__, cuda=torch.cuda.is_available(), dynamic_vram=dynamic,
        int8_attention=attn.get_attention_function("comfy_kitchen_int8", None) is not None,
        missing=missing_models(False), unseen=unseen)


if __name__ == "__main__":
    args = parse()
    if args.selfcheck:
        selfcheck()
    elif args.serve:
        serve(args)
    elif not (args.clip and args.out):
        raise SystemExit("--clip and --out are needed")
    else:
        run(args)
