"""disk.py -- how much disk space an Auto Convert run needs, worked out before it starts.

An unattended run lasts days; a full drive on day three would stop it with half a film converted.
So the checklist (preflight.py) asks this module how much the run will put on the project's drive
and compares that with what is free.

Every file a stage writes is a video, so its size is estimated as

    frames x pixels in its frame x bits per pixel (RATES) / 8

with one rate per kind of file. The rates below are ESTIMATES, chosen deliberately high from the
stages' default encoder settings; they have not been measured on a real run yet. Calibrating them
needs a real conversion on the GPU (not done here) -- until then a caller can pass its own numbers
through estimate(rates=...).

How much is on disk at once (the "peak") depends on whether the run keeps what each stage made
(keep_intermediates) and on its order (per_stage: every clip through one stage, then the next;
groups: a few clips through every stage, then the next few). See estimate() for the reasoning.

No Qt, no torch, no GPU, no file access here: plain arithmetic.
"""

from __future__ import annotations

import logging
import math
from typing import Dict, Mapping, Optional

logger = logging.getLogger("studio.autoconvert.disk")

#: Bits per pixel per frame, for each kind of file a run writes. ESTIMATES, high on purpose: to be
#: calibrated against a real run (that needs the GPU); estimate(rates=...) overrides any of them.
RATES: Dict[str, float] = {
    # Scene Cut's clips: hevc_nvenc at CQ 16 (scenecut settings "ffmpeg_cq": 16), a high quality.
    # A 1080p film at CQ 16 runs ~10-20 Mb/s, ~0.2-0.4 bpp; 0.5 allows for heavy grain.
    "source_clips": 0.50,
    # DepthCrafter's maps: main10_mp4 at CRF 0 (lossless 10-bit, depthcrafter settings). They are made at
    # DepthCrafter's own size (640 x 384 by default), but counted here on the SOURCE's pixels: 0.6 bpp of a
    # 1080p frame is ~5 bpp of a 640 x 384 one, well above what a lossless smooth depth map takes.
    "depth_maps": 0.60,
    # Splatting's hi-res splats: H.265 at CRF 23, Medium (splatting "output_crf_full": 23). Half the frame is
    # a plain mask. x265 at CRF 23 on film is ~0.05-0.15 bpp; NVENC ("Auto" picks it) writes more: 0.30.
    "splats_hires": 0.30,
    # The low-res splats Inpainting reads: same encoder and CRF ("output_crf_low": 23).
    "splats_lowres": 0.30,
    # Inpainting's output: H.265 at CRF 23 (inpainting "output_crf": 23). Counted as a side-by-side frame
    # (two source widths) though a 2-panel splat's output is one eye: high on purpose.
    "inpainted": 0.30,
    # Merging's clips: Full SBS, H.265 at CRF 23 (merging "output_crf": 23), two source widths.
    "merged": 0.30,
    # The one final video: Merge All re-encodes at CRF 18 ("mergeall_crf": 18). Five CRF steps lower is
    # roughly 1.8x the bitrate of CRF 23 (it doubles every ~6): 0.30 x 1.8 = 0.55. The soundtrack is
    # copied and small beside the picture.
    "final": 0.55,
    # DepthCrafter's latent checkpoint for the clip it is on: 4 channels at 1/8 the size each way, fp32 at
    # most = 2 bits per pixel of DepthCrafter's size; x2 because a save writes a .tmp beside the old one.
    # Removed once the clip's map is saved, so only one clip's worth exists at a time.
    "checkpoints": 4.00,
}

#: The items estimate() returns, in the order the stages make them.
ITEMS = ("source_clips", "depth_maps", "splats_hires", "splats_lowres", "inpainted", "merged", "final",
         "checkpoints")

#: The low-res splat's height when the caller doesn't say: Splatting's Low Res Height ("pre_res_height").
DEFAULT_INPAINT_HEIGHT = 1080
#: The low-res splat's shape. Splatting's default is 1920 x 1080 whatever the film; Auto Size makes a
#: scope film's wider. 2.4:1 covers both -- and keeps the estimate from shrinking as the source grows.
LOWRES_ASPECT = 2.4
#: DepthCrafter's working size is at most about this many pixels (its Target Width x Height, 640 x 384 by
#: default, 1024 x 576 for its larger presets): the checkpoint is counted on the smaller of this and the source.
DC_MAX_PIXELS = 1024 * 576
#: Without a clip count, a clip -- and a group -- is taken as this share of the film.
UNKNOWN_SHARE = 0.05

#: Which stage writes each item (0 Scene Cut ... 5 final join), and the last stage that reads it: an item
#: can go only once that stage has finished the WHOLE film. Merging reads the source clips (its left eye),
#: the hi-res splats (their mask) and the inpainted clips, so those live until Merging is done -- longer
#: than "until the next stage".
_SCENECUT, _DEPTH, _SPLAT, _INPAINT, _MERGE, _FINAL = range(6)
_LIFETIME = {
    "source_clips": (_SCENECUT, _MERGE),
    "depth_maps": (_DEPTH, _SPLAT),
    "splats_hires": (_SPLAT, _MERGE),
    "splats_lowres": (_SPLAT, _INPAINT),
    "inpainted": (_INPAINT, _MERGE),
}
#: Made per clip and removed only by the user (not intermediates): the merged clips and the final video.
_KEPT = ("merged", "final")


def _bytes(frames: float, pixels: float, bpp: float) -> int:
    return int(math.ceil(max(0.0, frames) * max(0.0, pixels) * max(0.0, bpp) / 8.0))


def _share(clips: int, per: int) -> float:
    """The share of the film that `per` clips make (0..1); UNKNOWN_SHARE when the clips aren't known."""
    if clips and clips > 0:
        return min(1.0, max(1, per) / float(clips))
    return UNKNOWN_SHARE


def estimate(width: int, height: int, frames: int, *, order: str = "per_stage", group_size: int = 20,
             clips: int = 0, keep_intermediates: bool = True, inpaint_height: Optional[int] = None,
             rates: Optional[Mapping[str, float]] = None, panels: int = 2) -> Dict[str, int]:
    """Bytes each kind of file takes for the whole film, plus "peak" (the most on disk at once) and
    "total_written" (everything written over the run).

    width x height: the source; frames: its length. panels: the hi-res splat's panel count (2 for
    Splatting's default dual output, 4 without it: studio.clip_queue.splat_panels). inpaint_height: the
    low-res splat's height (None: Splatting's default, 1080). clips: how many clips Scene Cut made (0 when
    not known yet). rates: bits per pixel to use instead of RATES' (any subset).
    """
    rate = dict(RATES)
    if rates:
        rate.update({k: float(v) for k, v in rates.items() if k in RATES})
    w, h, n = max(0, int(width)), max(0, int(height)), max(0, int(frames))
    src = float(w) * h
    lh = float(inpaint_height) if inpaint_height and inpaint_height > 0 else float(DEFAULT_INPAINT_HEIGHT)
    lowres = lh * lh * LOWRES_ASPECT
    # one clip in flight (DepthCrafter's checkpoint): the average clip, or more when the clips are few
    clip_frames = n * max(_share(clips, 1), UNKNOWN_SHARE)
    out: Dict[str, int] = {
        "source_clips": _bytes(n, src, rate["source_clips"]),
        "depth_maps": _bytes(n, src, rate["depth_maps"]),
        "splats_hires": _bytes(n, src * max(1, int(panels)), rate["splats_hires"]),
        "splats_lowres": _bytes(n, lowres * max(1, int(panels)), rate["splats_lowres"]),
        "inpainted": _bytes(n, src * 2, rate["inpainted"]),
        "merged": _bytes(n, src * 2, rate["merged"]),
        "final": _bytes(n, src * 2, rate["final"]),
        "checkpoints": _bytes(clip_frames, min(src, float(DC_MAX_PIXELS)), rate["checkpoints"]),
    }
    out["total_written"] = sum(out[k] for k in ITEMS)
    everything = out["total_written"]
    kept = sum(out[k] for k in _KEPT) + out["checkpoints"]

    if keep_intermediates:
        # Nothing is removed: at the end, every file the run wrote is there (the checkpoint too, counted once
        # -- it is gone by then, but it was there while the last clip's depth was made).
        peak = everything
    else:
        # per_stage: a stage works through the whole film before the next starts, and an item can be
        # removed only once its LAST reader has finished the whole film (_LIFETIME). The most is on disk
        # just as a stage finishes, before what it read is removed: every item made by then and still
        # wanted by that stage or a later one. The merged clips and the final video are counted throughout
        # (the final join reads every merged clip, so both are on disk together at the end), and one clip's
        # checkpoint: high, simple, and it can only grow with the film.
        per_stage = 0
        for stage in range(_SCENECUT, _FINAL + 1):
            live = sum(out[k] for k, (made, last) in _LIFETIME.items() if made <= stage <= last)
            per_stage = max(per_stage, live)
        per_stage += kept
        if order == "groups":
            # groups: the intermediates exist for one group at a time (its share of the film), since a group
            # goes through every stage and its files are removed before the next group starts; the merged
            # clips build up and the final video comes at the end. Never above per_stage: when one group is
            # the whole film, it is the per_stage run.
            share = _share(clips, group_size)
            group = share * sum(out[k] for k in _LIFETIME)
            peak = min(per_stage, int(math.ceil(group)) + kept)
        else:
            peak = per_stage
    out["peak"] = int(peak)
    logger.debug("Disk estimate %dx%d x %d frames (%s, keep=%s): %s", w, h, n, order, keep_intermediates, out)
    return out


def human(n_bytes: float) -> str:
    """Bytes as the checklist says them, in decimal units (as the Models window and Hugging Face do):
    "412 GB", "1.8 TB", "650 MB"."""
    n = max(0.0, float(n_bytes))
    if n >= 999.5e9:                       # not "1000 GB"
        return f"{n / 1e12:.1f} TB"
    if n >= 10e9:
        return f"{n / 1e9:.0f} GB"
    if n >= 1e9:
        return f"{n / 1e9:.1f} GB"
    if n == 0:
        return "0 GB"
    return f"{max(1.0, n / 1e6):.0f} MB"
