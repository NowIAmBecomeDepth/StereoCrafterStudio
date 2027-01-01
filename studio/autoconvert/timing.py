"""timing.py -- how long a conversion will take, before it starts (user, 2026-12-14: "add a time estimate to the
main page before the conversion starts that adjusts depending on the settings").

Every stage is priced from what was measured on this PC or logged in earlier runs -- ROUGH, an "about", not a promise:

    Scene Cut      ~4 ms a frame (ffmpeg's scene detection) + 0.5 s a scene; a test run TRIAL_FIND_S a scene (AutoShot
                   over its two minutes, the crop, the cut: 41 and 49 s for 3, 2026-12-18)
    DepthCrafter   JobStats' learned rates (config/depthcrafter_eta.json: head, step and tail seconds a frame, kept per
                   size by every DepthCrafter run; a size not timed yet from the nearest, by pixels): head x frames +
                   steps x rate x every window's frames (its Window / Overlap) + tail x frames; built-in rates (the
                   user's 768x448 ones, 2026-12-14) when none were ever kept; + the TensorRT engines this size
                   hasn't got yet (build_seconds: by size, from this PC's own builds once it has any)
    Prepare        ~4.5 s a scene (the convergence estimate: 14 s for 3, 2026-12-18); none with Fixed convergence
    Splatting      0.17 s a frame at 1080p, by pixels (12 s for 72 frames, 2026-10-27) + 2 s a scene
    Inpainting V1  V1Estimate.qml's model (TensorRT / Compile / Sage, offload, steps, tiles, chunk; 3.8 s a frame at
                   1408x768 against the 3.96 logged) at the run's inpaint size, + the hi-res blend (Inpainting's learned
                   tail rate, config/inpainting_eta.json, ~0.3 s a frame at 1080p) unless Quality is Quick
    Inpainting V2  V2Estimate.qml's model (the engine's chunk plan, refitted 2026-12-14 to a 31-min batch) with the
                   settings v2_auto picks for this card, + 165 s a batch (models, prompt, warm-up)
                   Both x this PC's own speed (studio/inpaint_speed.py, 2026-12-31): learned from its jobs, else by card
    Merging        0.25 s a frame at 1080p, by pixels (22 s for 72 frames, 2026-10-27) + 2 s a scene
    Final join     the movie encoded once more: NVENC ~12 ms a frame at 1080p SBS, the CPU ~80 ms, DNxHR ~20 ms

The scenes aren't known before Scene Cut: the movie is taken as scenes of SCENE_SECONDS (a film's average shot), which
matters for each stage's per-scene costs and the inpainting chunks. A test run's scenes are TRIAL_SCENE_S each until
they are cut (they run up to 12 s: 2026-12-18's were 81, 288, 288 and 139, 65, 200 frames, where 4 s guessed 96), then
`scene_frames` gives each one's own. No Qt, no torch: a page can work it out on every change.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional, Tuple

from studio.autoconvert import dc_auto
from studio.autoconvert.plan import (DC_WIDTH, Options, inpaint_band, inpaint_size, parse_resolution)

#: a film's average shot, for the scene count before Scene Cut has run
SCENE_SECONDS = 4.0
#: a test scene before it is cut (trialcut holds one to 12 s; six cut 2026-12-18 averaged 177 frames at 24 fps)
TRIAL_SCENE_S = 7.5
#: finding and cutting one test scene (trialcut: AutoShot over 2 minutes, the crop, the cut)
TRIAL_FIND_S = 15.0
#: Prepare's convergence estimate, a scene
PREPARE_S = 4.5
#: building a TensorRT engine a size hasn't got: kind (the file's prefix) -> seconds. DepthCrafter's logged 2026-12-18
#: at 768x320; Inpainting V1's from its engine files' times (encoder -> UNet 200-380 s, the UNet the most of it; the
#: decoder a few seconds past its first chunk; the encoder as DepthCrafter's) -- rough. By size where more than one is
#: known (user, 2026-12-22: a 768x576 UNet was still building long after the flat 182 s): 768x576 logged,
#: the UNet's 768x448 and 960x512 from the engine files' times. `build_seconds` goes between them.
ENGINE_BUILD_S = {"dc_vaeenc": {"768x320": 35.0, "768x576": 130.0}, "dc_vaedec": {"768x320": 39.0},
                  "dc_unet": {"768x320": 182.0, "768x448": 205.0, "768x576": 1039.0, "960x512": 1130.0},
                  "svd_vaeenc": 35.0, "svd_unet": 300.0, "svd_vaedec": 40.0,
                  # DVD's VAE, three engines a half (core.dvd.vae_trt): 624x656 logged 2026-12-24 (385 s the set), the
                  # others from the engine files' times. A rebuild with a warm timing cache is ~21 s an engine: left out.
                  "dvd_vae1_enc_first": {"624x656": 57.0},
                  "dvd_vae1_enc_second": {"384x720": 80.0, "496x720": 95.0, "624x656": 101.0, "896x496": 109.0},
                  "dvd_vae1_enc_steady": {"384x720": 77.0, "496x720": 92.0, "624x656": 98.0, "896x496": 103.0},
                  "dvd_vae1_dec_first": {"384x720": 28.0, "496x720": 30.0, "624x656": 33.0},
                  "dvd_vae1_dec_second": {"384x720": 47.0, "496x720": 55.0, "624x656": 56.0},
                  "dvd_vae1_dec_steady": {"384x720": 34.0, "496x720": 37.0, "624x656": 39.0}}
#: this PC's own builds, {"dc_unet_768x576": seconds} (config/trt_builds.json; kept by studio/engine_build.py)
BUILDS_OWNER = "trt_builds"
#: DepthCrafter's rates when this PC has kept none (the user's 768x448, 2026-12-14)
DC_DEFAULT_RATES = {"head": {"768x448": 0.0567}, "tail": {"768x448": 0.1195}, "step": {"768x448": 0.0294}}
HD = 1920 * 1080


def _pixels(key: str) -> int:
    try:
        w, h = (int(v) for v in str(key).lower().split("x"))
        return w * h
    except (TypeError, ValueError):
        return 0


def _rate(table: Mapping[str, Any], key: str) -> float:
    """A learned rate at `key` ("WxH"), else the nearest size's by pixels, scaled; 0 when none."""
    try:
        if float(table.get(key, 0)) > 0:
            return float(table[key])
    except (TypeError, ValueError):
        pass
    px = _pixels(key)
    near = [(abs(_pixels(k) - px), k) for k, v in (table or {}).items()
            if _pixels(k) > 0 and isinstance(v, (int, float)) and v > 0]
    if px <= 0 or not near:
        return 0.0
    k = min(near)[1]
    return float(table[k]) * px / _pixels(k)


def _num(v: Any, default: float) -> float:
    try:
        f = float(str(v).strip())
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _windows(frames: int, window: int, overlap: int) -> List[int]:
    from studio.job_stats import dc_windows
    return dc_windows(frames, window, overlap)


def engine_dir() -> str:
    """Where the TensorRT engines are kept (pipelines.trt_unet.ENGINE_DIR, without importing torch)."""
    import os
    return os.environ.get("STEREOCRAFTER_TRT_ENGINES") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "trt_engines")


def engine(kind: str, w: int, h: int) -> str:
    """An engine's name as far as its size: "dc_unet_768x320" (its file: that + "_<frames>_<channels>_<GPU>...")."""
    return f"{kind}_{int(w)}x{int(h)}"


def missing_engines(names: List[str], folder: Optional[str] = None) -> List[str]:
    """The engines of `names` (engine()'s) with no file yet."""
    import glob
    import os
    folder = folder or engine_dir()
    return [n for n in names if not glob.glob(os.path.join(glob.escape(folder), f"{n}_*.engine"))]


def _split_engine(name: str) -> Tuple[str, str]:
    """("dc_unet", "768x320") of an engine's name or its file's; ("", "") for one not timed here."""
    for kind in ENGINE_BUILD_S:
        if str(name).startswith(kind + "_"):
            size = str(name)[len(kind) + 1:].split("_", 1)[0]
            return (kind, size) if _pixels(size) > 0 else ("", "")
    return "", ""


def _kept_builds() -> Dict[str, float]:
    try:
        from studio import settings_store
        return {k: float(v) for k, v in settings_store.load(BUILDS_OWNER).items()
                if isinstance(v, (int, float)) and 1.0 <= v < 36000.0}
    except Exception:
        return {}


def learn_build(name: str, seconds: float) -> None:
    """An engine of this name took `seconds` to build here: the next one's estimate goes by it."""
    kind, size = _split_engine(name)
    if not kind or seconds < 1.0:
        return
    from studio import settings_store
    settings_store.save(BUILDS_OWNER, {**_kept_builds(), engine(kind, *map(int, size.split("x"))): round(float(seconds), 1)})


def build_seconds(name: str) -> float:
    """What building engine `name` takes: this PC's own time for the size, else between the nearest smaller and larger
    sizes known (its own builds first, then ENGINE_BUILD_S), else the nearest one's by pixels; 0 for an engine not timed."""
    kind, size = _split_engine(name)
    if not kind:
        return 0.0
    base = ENGINE_BUILD_S[kind]
    known = dict(base) if isinstance(base, dict) else {}
    known.update({k[len(kind) + 1:]: v for k, v in _kept_builds().items() if _split_engine(k)[0] == kind})
    if size in known:
        return known[size]
    if not known:
        return float(base)
    at = {_pixels(k): v for k, v in known.items()}      # a kept size over a built-in one of the same area
    px = _pixels(size)
    below, above = [p for p in at if p <= px], [p for p in at if p >= px]
    if below and above:
        a, b = max(below), min(above)
        if a == b:
            return at[a]
        return at[a] * (at[b] / at[a]) ** (math.log(px / a) / math.log(b / a))
    p = max(below) if below else min(above)
    return at[p] * px / p


def build_late(names: List[str]) -> bool:
    """One of `names` is building now and has had longer than build_seconds says."""
    import time
    try:
        from core.common import trt_progress
        now = trt_progress.state()
    except Exception:
        return False
    return any(str(now.get("name", "")).startswith(n + "_") and time.time() - float(now.get("started") or time.time())
               > build_seconds(n) for n in names) if now else False


def builds_left(names: List[str], folder: Optional[str] = None) -> Tuple[List[str], float]:
    """(the engines of `names` still missing, the seconds their builds have to go): the one building now
    (core.common.trt_progress) less what it has had."""
    import time
    left = missing_engines(names, folder)
    try:
        from core.common import trt_progress
        building = trt_progress.state()
    except Exception:
        building = {}
    sec = 0.0
    for n in left:
        full = build_seconds(n)
        if building and str(building.get("name", "")).startswith(n + "_"):
            full = max(0.0, full - (time.time() - float(building.get("started") or time.time())))
        sec += full
    return left, sec


def dc_engines(dc_size: Tuple[int, int], values: Mapping[str, Any]) -> List[str]:
    """The engines DepthCrafter uses at this size: the VAE's and the UNet's with TensorRT on."""
    if not values.get("use_tensorrt_var"):
        return []
    return [engine(k, *dc_size) for k in ("dc_vaeenc", "dc_vaedec", "dc_unet")]


def v1_tiles(w: int, h: int, tiles: int) -> Tuple[Tuple[int, int], Tuple[int, int]]:
    """((tile w, h), (padded frame w, h)) as Inpainting V1's spatial_tiled_process cuts a w x h frame."""
    tiles = max(1, int(tiles))

    def axis(x: int) -> Tuple[int, int]:
        stride = max(8, (x - 128 + tiles - 1) // tiles)
        stride = (stride + 7) // 8 * 8
        return stride + 128, stride * (tiles - 1) + stride + 128
    (tw, pw), (th, ph) = axis(int(w)), axis(int(h))
    return (tw, th), (pw, ph)


def v1_engines(w: int, h: int, tiles: int) -> List[str]:
    """Inpainting V1's engines for a w x h frame: the VAE encoder and UNet at the tile, the decoder at the frame."""
    (tw, th), (pw, ph) = v1_tiles(w, h, tiles)
    return [engine("svd_vaeenc", tw, th), engine("svd_unet", tw, th), engine("svd_vaedec", pw, ph)]


def engine_builds(dc_size: Tuple[int, int], values: Mapping[str, Any], folder: Optional[str] = None) -> float:
    """Seconds of TensorRT builds DepthCrafter will wait for at this size: each engine it uses with no file yet."""
    return sum(build_seconds(n) for n in missing_engines(dc_engines(dc_size, values), folder))


# ---- the inpaint models (ported from V1Estimate.qml / V2Estimate.qml) ----------------------------------------------

def v1_seconds(w: int, h: int, n: int, s: Mapping[str, Any]) -> float:
    """Inpainting V1 on one clip of n frames at w x h (V1Estimate.secondsFor)."""
    steps = max(1, int(_num(s.get("num_inference_steps"), 15)))
    tiles = max(1, int(_num(s.get("tile_num"), 2)))
    chunk = max(1, int(_num(s.get("frames_chunk"), 25)))
    ov = max(0, min(chunk - 1, int(_num(s.get("frame_overlap"), 10))))
    trt = bool(s.get("use_tensorrt"))
    compiled = bool(s.get("use_compile")) and not trt
    sage = s.get("use_sageattention") is None or bool(s.get("use_sageattention"))
    speed = {"model": 1.0, "none": 0.94, "sequential": 2.5}.get(str(s.get("offload_type") or "model"), 1.0)

    def side(x: int) -> int:
        stride = max(8, math.ceil(math.ceil((x - 128) / tiles) / 8) * 8)
        return min(x, stride + 128)
    area = side(w) * side(h) / (768 * 448)
    chunks = 1 if n <= chunk else math.ceil((n - ov) / (chunk - ov))
    step = (0.83 if trt else 1.46 if compiled else 1.68 if sage else 1.84) * speed
    dec = 1.9 if trt else 4.3
    return 30 + chunks * tiles * tiles * (steps * step + dec) * area * (chunk / 25)


def _round4(n: int) -> int:
    return (n - 1) // 4 * 4 + 1


def v2_chunks(n: int, chunk: int, ov: int) -> List[int]:
    """The engine's chunk plan (engine.plan_next_chunk, as V2Estimate.chunkLengths)."""
    vsft = 4

    def round_up(x: int) -> int:
        return (max(x, 1) - 1 + vsft - 1) // vsft * vsft + 1

    def plan_next(done: int, total: int) -> Tuple[int, int]:
        limit = _round4(chunk)
        min_tail = min(limit, max(4 * vsft, chunk // 4))
        want = max(0, done - ov) if done > 0 else 0
        remaining = total - want
        if remaining <= limit:
            start = max(0, min(want, total - min_tail))
            return start, round_up(total - start)
        if remaining - limit < min_tail and remaining + ov <= 2 * limit:
            half = round_up(math.ceil((remaining + ov) / 2))
            if ov + vsft < half <= limit:
                return want, half
        if done == 0:
            return 0, _round4(min(chunk, total))
        want = done - ov
        remaining = total - want
        if remaining > chunk:
            return want, _round4(chunk)
        max_len = min(chunk, total)
        length = _round4(min(total - done + ov, max_len))
        start = min(max(0, total - length), done)
        length = _round4(total - start)
        smallest = _round4(vsft + 1)
        if length < smallest:
            cand = max(0, total - min(smallest, _round4(max_len)))
            if cand <= done:
                start, length = cand, _round4(total - start)
        return start, length

    out: List[int] = []
    done = 0
    while done < n and len(out) < 1000:
        start, length = plan_next(done, n)
        made = min(start + length, n) - done
        if made <= 0:
            break
        out.append(length)
        done += made
    return out


V2_SPEED = {"None": 0.6, "Transformer only": 0.8, "Group offload": 1.4, "Group offload (disk)": 2.0,
            "FP8 resident": 0.55, "MMGP streaming (int8)": 1.0}
V2_BATCH_S = 165.0


def v2_seconds(w: int, h: int, n: int, s: Mapping[str, Any], eight_bit: bool = True) -> float:
    """Inpainting V2 on one clip of n frames at w x h (V2Estimate.secondsFor), without the batch's load."""
    chunk = max(5, int(_num(s.get("frames_chunk"), 81)))
    ov = max(0, min(chunk - 1, int(_num(s.get("frames_overlap"), 10))))
    steps = max(1, int(_num(s.get("inference_steps"), 4)))
    tiles = max(1, int(_num(s.get("tile_num"), 2)))
    tov = int(_num(s.get("tile_overlap"), 64)) if tiles > 1 else 0
    mode = str(s.get("offload_mode") or "MMGP streaming (int8)")
    mmgp = mode.lower().startswith("mmgp")

    def side(x: int) -> int:
        return math.ceil((x + (tiles - 1) * tov) / tiles / 16) * 16
    ar = side(w) * side(h) / (752 * 432)
    full = w * h / (1408 * 768)
    sec = 5.0
    for f in v2_chunks(max(1, n), chunk, ov):
        t = (f - 1) // 4 + 1
        step = (0.5 + 1.09 * t * ar) * (1.0 if (mmgp and eight_bit) else 22.3 / 19.0) * V2_SPEED.get(mode, 1.0)
        sec += tiles * tiles * (steps * step + 0.155 * f * ar) + 0.25 * f * full
    return sec


# ---- the whole run ------------------------------------------------------------------------------------------------

def _sizes(o: Options, src_w: int, src_h: int, card_gb: Optional[float] = None) -> Tuple[Tuple[int, int], Tuple[int, int]]:
    """(DepthCrafter's size, Inpainting's size) for the main shape: the run's, else Quality's pick at the movie's own
    shape, else the 16:9 defaults."""
    from studio.resolution_presets import nearest_height
    ratio = src_w / src_h if src_w > 0 and src_h > 0 else 16 / 9
    r = o.resolved(card_gb)
    try:
        dc = parse_resolution(r.dc_resolution, step=64)
    except ValueError:
        dc = None
    try:
        ip = parse_resolution(r.inpaint_resolution)
    except ValueError:
        ip = None
    if dc is None and dc_auto.small(card_gb):
        dc = dc_auto.size_for(ratio)
    if dc is None:
        dc = (DC_WIDTH, nearest_height(DC_WIDTH, ratio, 64))
    if ip is None:
        band = inpaint_band(o.quality, ratio, o.v2) or (600, 699)
        ip = inpaint_size(ratio, band)
    return dc, ip


def estimate(options: Any, probe: Optional[Mapping[str, Any]], values: Optional[Mapping[str, Mapping[str, Any]]] = None,
             card_gb: Optional[float] = None, dc_rates: Optional[Mapping[str, Any]] = None,
             inpaint_rates: Optional[Mapping[str, Any]] = None, fp8_installed: bool = False,
             eight_bit: bool = True, scene_frames: Optional[List[int]] = None,
             engines: Optional[str] = None, inpaint_scale: float = 1.0,
             card_scale: float = 1.0) -> Optional[Dict[str, Any]]:
    """{seconds, stages: {stage: seconds}, scenes, frames} for a run with these options on this movie; None until the
    movie has been read. `values`: the stage pages' settings by stage ("depthcrafter", "inpainting", "inpainting_v2").
    `scene_frames`: a test run's scenes as cut (each one's frames), in place of TRIAL_SCENE_S each. `engines`: the
    TensorRT engines' folder (engine_dir()). `inpaint_scale`: this PC's Inpainting time against the one the models were
    fitted on (inpaint_speed.scale); `card_scale`: its card's, for DepthCrafter until it has rates of its own."""
    o = options if isinstance(options, Options) else Options.from_dict(options)
    p = dict(probe or {})
    frames_all = int(_num(p.get("frames"), 0))
    if frames_all <= 0:
        return None
    duration = _num(p.get("duration"), 0.0)
    fps = frames_all / duration if duration > 0 else 24.0
    w, h = int(_num(p.get("width"), 1920)), int(_num(p.get("height"), 1080))
    values = values or {}
    # only part of the movie (Start / End)
    a, b = o.time_range()
    if duration > 0 and (a is not None or b is not None):
        lo, hi = max(0.0, a or 0.0), min(duration, b if b is not None else duration)
        frames_all = max(1, int(frames_all * max(0.0, hi - lo) / duration))
    cut_frames = frames_all                      # Scene Cut and the join take the credits too; nothing else does
    if not o.trial:
        frames_all = max(1, int(frames_all * o.converted_share(duration)))
    scene_len = max(1, int(round(SCENE_SECONDS * fps)))
    cut = [int(n) for n in (scene_frames or []) if int(n) > 0] if o.trial else []
    if cut:
        lengths = cut
    elif o.trial:
        lengths = [max(48, int(round(TRIAL_SCENE_S * fps)))] * max(1, int(o.trial_scenes))
    else:
        n_sc = max(1, int(round(frames_all / scene_len)))
        lengths = [max(1, frames_all // n_sc)] * n_sc
    scenes = len(lengths)
    frames = sum(lengths) if o.trial else frames_all
    # each length priced once (a whole movie: hundreds of scenes of one length)
    counts = Counter(lengths)

    def each(fn) -> float:
        return sum(fn(n) * k for n, k in counts.items())
    (dw, dh), (iw, ih) = _sizes(o, w, h, card_gb)
    px = w * h / HD
    st: Dict[str, float] = {}

    st["scenecut"] = TRIAL_FIND_S * scenes if o.trial else 0.004 * cut_frames + 0.5 * scenes

    # DepthCrafter: this PC's learned rates at its size
    dcv = dict(values.get("depthcrafter") or {})
    dcv.update(dc_auto.settings_for(card_gb, [(dw, dh)], dcv, bool(o.dc_segments))[0])    # as the run sets them
    rates = {k: dict((dc_rates or {}).get(k) or {}) for k in ("head", "tail", "step")}
    if not any(rates.values()):
        rates = {k: {size: r * card_scale for size, r in v.items()} for k, v in DC_DEFAULT_RATES.items()}
    key = f"{dw}x{dh}"
    head, tail, step = (_rate(rates[k], key) or _rate(DC_DEFAULT_RATES[k], key) for k in ("head", "tail", "step"))
    window = int(_num(dcv.get("window_size"), 60))
    overlap = int(_num(dcv.get("overlap"), 45))
    dc_steps = max(1, int(_num(dcv.get("inference_steps"), 5)))
    st["depthcrafter"] = each(lambda n: head * n + dc_steps * step * sum(_windows(n, window, overlap)) + tail * n
                              + 2.0) + engine_builds((dw, dh), dcv, engines)

    st["prepare"] = 0.0 if o.convergence_mode == "Fixed" else PREPARE_S * scenes
    st["splatting"] = 0.17 * px * frames + 2.0 * scenes

    if o.v2:
        from studio.autoconvert import v2_auto
        v2v = dict(values.get("inpainting_v2") or {})
        v2v.update(v2_auto.settings_for(o, card_gb, fp8_installed)[0])
        batches = 1 if o.order == "per_stage" or o.trial else math.ceil(scenes / max(1, o.group_size))
        st["inpainting"] = each(lambda n: v2_seconds(iw, ih, n, v2v, eight_bit)) * inpaint_scale + V2_BATCH_S * batches
    else:
        v1v = dict(values.get("inpainting") or {})
        sec = each(lambda n: v1_seconds(iw, ih, n, v1v)) * inpaint_scale
        if v1v.get("use_tensorrt"):         # its engines this inpaint size hasn't got
            names = v1_engines(iw, ih, int(_num(v1v.get("tile_num"), 2)))
            sec += sum(build_seconds(n) for n in missing_engines(names, engines))
        if o.quality != "quick":            # the hi-res blend (Quick skips it)
            blend = _rate(dict((inpaint_rates or {}).get("tail") or {}), f"{w}x{h}") or 0.3 * px
            sec += blend * frames
        st["inpainting"] = sec

    st["merging"] = 0.25 * px * frames + 2.0 * scenes
    if o.trial:
        st["final"] = 0.0                   # a test run joins nothing
    else:
        per = 0.02 if o.dnxhr else 0.08 if o.final_encoder == "Force CPU" else 0.012
        st["final"] = per * px * 2 * cut_frames  # SBS: twice the frame
    total = sum(st.values())
    return {"seconds": total, "stages": st, "scenes": scenes, "frames": frames}


def text(seconds: float) -> str:
    """'About 2 days 5 h', 'About 7 h 40 min', 'About 25 min'."""
    seconds = max(0.0, float(seconds))
    if seconds < 60:
        return "About a minute"
    m = int(round(seconds / 60))
    d, rest = divmod(m, 24 * 60)
    hh, mm = divmod(rest, 60)
    if d:
        return f"About {d} day{'s' if d > 1 else ''}" + (f" {hh} h" if hh else "")
    if hh:
        return f"About {hh} h" + (f" {mm} min" if mm and hh < 10 else "")
    return f"About {mm} min"
