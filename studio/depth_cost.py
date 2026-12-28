"""depth_cost.py -- the Depth Map stage's VRAM and time estimate (user, 2026-12-21: "lets also add a vram estimator
to dc, dvd, and vda"), shown in the Progress foot while no job runs.

Two parts:

* ``price()``: a ROUGH model per engine, from what was measured on the 16 GB RTX 5060 Ti (.claude/HANDOFF.md):
    DepthCrafter  768x448, "model" offload: window 120 takes 9.3 GB live, the decode 6.6 GB; the TensorRT UNet
                  engine holds 2.8 GB. Time: JobStats' own learned head / tail / step seconds (depthcrafter_eta).
    DVD           896x480, 81-frame window: 9.7 GB of the card, 12.1 with TensorRT; LightVAE Pro ~2.4 GB less;
                  29.5 s a window (encode 9.0, transformer 5.0, decode 15.5), 15.5 s with TensorRT.
    VDA           Large at 518 on 1920x800 ~12 GB, Base 6.0 GB at 1.6 fps; Small and the other speeds are guesses.
* ``DepthCost``: watches those three stages' jobs and keeps each finished one's real peak and speed
  (config/depth_runs.json), so the estimate for the same settings is what they really took, and for other sizes the
  model scaled by how far off it was. Until then the estimate says "rough".

The peak is PyTorch's own high-water mark plus what the card gained outside PyTorch (TensorRT's engines), read every
2 s while the job runs: no extra GPU work, and nothing is redrawn. No torch import here: it is read only if the job
has already loaded it.
"""

from __future__ import annotations

import logging
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

logger = logging.getLogger("studio.depth_cost")

GB = 2 ** 30
OWNER = "depth_runs"
ENGINES = ("depthcrafter", "vda", "dvd")
#: a clip whose size isn't read yet (or no clip at all) is priced as this one
TYPICAL = (1920, 1080, 260)


def _num(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _size(text: Any) -> Optional[Tuple[int, int]]:
    m = re.search(r"(\d+)\D+(\d+)", str(text or ""))
    return (int(m.group(1)), int(m.group(2))) if m else None


def _length(frames: int, opts: Dict[str, Any]) -> int:
    limit = int(_num(opts.get("process_length"), -1))
    return min(frames, limit) if limit > 0 else frames


def _part(name: str, gb: float, shade: float, tip: str) -> Dict[str, Any]:
    return {"name": name, "gb": gb, "shade": shade, "tip": tip}


# ---- one clip, per engine: (parts, seconds, the learned-run key, its flags, rough) -------------------------------

def _depthcrafter(opts, w, h, frames, rates, _card):
    from studio.autoconvert.timing import DC_DEFAULT_RATES
    from studio.job_stats import DcEta, dc_windows
    tw, th = int(_num(opts.get("target_width"), 768)), int(_num(opts.get("target_height"), 448))
    window, overlap = int(_num(opts.get("window_size"), 60)), int(_num(opts.get("overlap"), 45))
    steps = max(1, int(_num(opts.get("inference_steps"), 5)))
    px = tw * th / (768 * 448)
    run = min(window, frames) if frames > 0 else window
    offload = str(opts.get("cpu_offload") or "none")
    trt = bool(opts.get("use_tensorrt_var"))
    model = {"model": 3.0, "sequential": 0.6}.get(offload, 4.6)
    if trt:
        model = max(model, 2.8)
    work = 6.3 * run / 120 * px
    held = model if offload not in ("model", "sequential") else (2.8 if trt else 0.0)
    decode = max(0.0, held + 6.6 * px - model - work)       # only what it needs past the denoise's own peak
    parts = [
        _part("Model", model, 1.0, "DepthCrafter's weights on the graphics card. CPU Offload decides how much stays there: "
              "\"model\" brings one part in at a time, \"sequential\" streams it in layer by layer, \"none\" keeps all of it."),
        _part("Working", work, 0.68, "What a window needs while it is denoised. It grows with Window Size and with the "
              "target size; lower either one to bring it down."),
        _part("Decoder", decode, 0.42, "The decode after the windows needs about %.1f GB at this size. Only the part above "
              "the windows' own peak is counted here." % (6.6 * px))]
    known = DcEta(rates)
    base = DcEta(DC_DEFAULT_RATES)
    known.key = base.key = f"{tw}x{th}"
    rate = {k: known.known(k) or base.known(k) for k in ("head", "tail", "step")}
    segments = bool(opts.get("process_as_segments_var"))
    wins = dc_windows(frames, window, overlap)
    seconds = (frames if not segments else sum(wins)) * (rate["head"] + rate["tail"]) + sum(wins) * steps * rate["step"]
    learned = bool(((rates or {}).get("step") or {}).get(known.key))
    flags = f"{offload}|{'trt' if trt else ''}"
    return parts, seconds, f"{tw}x{th}|{window}|{flags}", flags, not learned, len(wins)


#: a kept run's mark. Runs without it were kept while an engine build's memory still counted (user, 2026-12-23: a
#: 768x576 build left DepthCrafter's estimate at 1.8 times what it takes, "won't fit")
KEPT = 2
#: what Windows and the other programs usually hold of the card
OTHERS = 1.3


def _dvd_tile(rh: int, rw: int, window: int, trt: bool, card: float) -> Tuple[float, float]:
    """(one VAE tile's share of the frame, all tiles' work against one whole frame's): 1, 1 when the frame fits. The
    job's own rule (core.dvd.model.choose_tile_area) on a card with nothing else running."""
    from core.dvd import model as M
    lh, lw = rh // 8, rw // 8
    free = card - OTHERS - (0.7 if card * GB < M.SMALL_CARD else 3.3)       # a small card parks the transformer in RAM
    room = free * GB - M.VAE_RESERVE - window * rh * rw * M.WINDOW_PER_PIXEL
    area = max(int(room // M.VAE_PER_LATENT[trt]), 4 * M.TILE_OVERLAP ** 2)
    rows, cols, th, tw = M.tile_grid(lh, lw, area)
    return th * tw / (lh * lw), rows * cols * th * tw / (lh * lw)


def _dvd(opts, w, h, frames, _rates, card):
    from core.dvd import model as M
    rh, rw = M.infer_size(h, w, int(_num(opts.get("input_size"), 480)), int(_num(opts.get("width"), 0)),
                          bool(opts.get("early_downsample")))
    window = M.snap_window(int(_num(opts.get("window"), 81)))
    overlap = max(0, min(window - 1, int(_num(opts.get("overlap"), 9))))
    trt, light = bool(opts.get("use_tensorrt")), bool(opts.get("use_lightvae"))
    px = rw * rh / (896 * 480)
    part = min(window, max(1, frames)) / 81
    model = 3.3 + (1.2 if trt else 0)
    work = 2.7 * px * part
    share, tiled = _dvd_tile(rh, rw, window, trt, card)
    # the VAE runs after the transformer, not beside it: only what it needs past that peak is added. The window's frames
    # (0.5 GB of the 6.4) stay on the card whole, whatever the tiles
    vae = (0.5 * part + (5.9 + (1.2 if trt else 0) - (2.4 if light else 0)) * share) * px
    decode = max(0.3, vae - work)
    parts = [
        _part("Model", model, 1.0, "DVD's weights (Wan 2.1 1.3B)" + (" and TensorRT's engines." if trt else ".")),
        _part("Working", work, 0.68, "What a window needs in the transformer. It grows with the size and the Window."),
        _part("Decoder", decode, 0.42, "The VAE that reads the frames in and writes the depth out: DVD's peak. LightVAE Pro "
              "brings it down. Frames too big for the card go through in tiles, which is counted here.")]
    encode, decode_s = (4.5 if trt else 9.0), (6.0 if light or trt else 15.5)
    count = len(M.windows(frames, window, overlap))
    seconds = count * ((encode + decode_s) * tiled + 5.0) * px * part + 0.045 * frames
    flags = f"{'trt' if trt else ''}|{'light' if light else ''}"
    return parts, seconds, f"{rw}x{rh}|{window}|{flags}", flags, False, count


def _vda(opts, w, h, frames, _rates, _card):
    from core.vda import model as M
    rh, rw = M.infer_size(h, w, int(_num(opts.get("input_size"), 518)))
    size = str(opts.get("model_size") or "Large")
    fp16, offline = bool(opts.get("use_fp16", True)), str(opts.get("run_mode")) == "Offline"
    px = rw * rh / (1246 * 518)
    weights = {"Small": 0.2, "Base": 0.5, "Large": 1.5}.get(size, 1.5)
    work = {"Small": 2.8, "Base": 5.5, "Large": 10.5}.get(size, 10.5) * px * (1.0 if fp16 else 1.6)
    parts = [
        _part("Model", weights, 1.0, "Video Depth Anything's weights: Small, Base or Large."),
        _part("Working", work, 0.68, "The frames and the model's working values for them. It grows with Input Size; Half "
              "Precision (FP16) keeps it down.")]
    fps = {"Small": 3.2, "Base": 1.6, "Large": 0.8}.get(size, 0.8) / max(0.05, px) * (1.0 if fp16 else 0.7)
    flags = f"{size}|{'fp16' if fp16 else ''}|{'offline' if offline else ''}"
    return parts, frames / fps, f"{rw}x{rh}|{flags}", flags, True, 0


_PRICERS = {"depthcrafter": _depthcrafter, "vda": _vda, "dvd": _dvd}
#: once a batch: the models loading
_LOAD_S = {"depthcrafter": 20.0, "vda": 10.0, "dvd": 15.0}


def _learned(runs: Dict[str, Any], key: str, flags: str) -> Tuple[float, float, bool]:
    """(what to multiply the model's GB by, its seconds by, whether this exact setup has run). A setup not run yet
    takes the newest run's with the same switches."""
    exact = runs.get(key)
    if not isinstance(exact, dict):
        near = [r for r in runs.values() if isinstance(r, dict) and r.get("flags") == flags]
        entry = near[-1] if near else None
    else:
        entry = exact
    if entry is None:
        return 1.0, 1.0, False
    def ratio(name):
        v = _num(entry.get(name), 0)
        return min(4.0, max(0.25, v)) if v > 0 else 1.0
    return ratio("gb_ratio"), ratio("s_ratio"), exact is not None and _num(entry.get("gb_ratio"), 0) > 0


def clip(engine: str, opts: Dict[str, Any], w: int, h: int, frames: int, runs=None, rates=None,
         card: float = 16.0) -> Dict[str, Any]:
    """One clip's estimate: its parts and total in GB, its seconds, the learned-run key. `card`: the card's GB."""
    frames = max(1, _length(int(frames), opts))
    parts, seconds, key, flags, rough, chunks = _PRICERS[engine](opts, int(w), int(h), frames, rates, card)
    gb_x, s_x, exact = _learned(runs or {}, key, flags)
    raw = sum(p["gb"] for p in parts)
    for p in parts:
        p["gb"] = round(p["gb"] * gb_x, 2)
    return {"parts": [p for p in parts if p["gb"] >= 0.05], "total": round(raw * gb_x, 2), "seconds": seconds * s_x,
            "key": key, "flags": flags, "rough": rough and not exact, "frames": frames, "chunks": chunks,
            "raw_gb": raw, "raw_seconds": seconds}


def price(engine: str, opts: Dict[str, Any], sizes: List[Any], frames: List[Any], skip: List[Any], picked: int = -1,
          runs=None, rates=None, card: float = 16.0) -> Dict[str, Any]:
    """The list's estimate, as the foot shows it: the clicked clip's GB and time (`picked`, a row; -1: the largest
    clip's GB, its worst case) and the whole list's time. Rows not read yet are counted as unknown."""
    seconds, clips, unknown, total_frames, biggest, most = 0.0, 0, 0, 0, -1, 0.0
    seen: Dict[Tuple[int, int, int], Dict[str, Any]] = {}

    def one(i):
        size, n = _size(sizes[i] if i < len(sizes) else ""), int(_num(frames[i] if i < len(frames) else 0, 0))
        if size is None or n <= 0:
            return None
        k = (size[0], size[1], n)
        if k not in seen:
            seen[k] = clip(engine, opts, *k, runs=runs, rates=rates, card=card)
        return seen[k]

    for i in range(len(frames)):
        if i < len(skip) and skip[i]:
            continue
        clips += 1
        got = one(i)
        if got is None:
            unknown += 1
            continue
        total_frames += got["frames"]
        seconds += got["seconds"]
        if got["total"] > most:
            most, biggest = got["total"], i
    if clips > unknown:
        seconds += _LOAD_S[engine]
    shown = one(picked) if 0 <= picked < len(frames) else None
    is_picked = shown is not None
    if shown is None:
        shown = one(biggest) if biggest >= 0 else clip(engine, opts, *TYPICAL, runs=runs, rates=rates, card=card)
    return {"parts": shown["parts"], "total": shown["total"], "seconds": shown["seconds"], "nf": shown["frames"],
            "chunks": shown["chunks"], "rough": shown["rough"], "picked": is_picked, "listSeconds": seconds,
            "listClips": clips, "listUnknown": unknown, "listFrameTotal": total_frames}


# ---- the jobs' real figures --------------------------------------------------------------------------------------

class _Watch:
    """One job's: its settings, and what was seen while it ran."""

    def __init__(self, engine, ctl, opts, card_used):
        self.engine, self.ctl, self.opts = engine, ctl, opts
        self.runner = None
        self.base = card_used
        self.peak = self.outside = 0.0
        self.frames = 0
        self.keys = set()
        self.builds = _builds()
        self.reset = False


def _builds() -> int:
    mod = sys.modules.get("core.common.trt_progress")
    return int(mod.builds()) if mod is not None else 0


def _torch():
    """torch, if the job has loaded it and is on the card; never imports it."""
    torch = sys.modules.get("torch")
    try:
        return torch if torch is not None and torch.cuda.is_available() and torch.cuda.is_initialized() else None
    except Exception:
        return None


class DepthCost(QObject):
    changed = Signal()
    INTERVAL_MS = 2000

    def __init__(self, controllers: Dict[str, Any], vram=None, job_stats=None, parent=None):
        super().__init__(parent)
        self._ctls, self._vram, self._stats = dict(controllers), vram, job_stats
        self._runs: Optional[Dict[str, Any]] = None
        self._rev = 0
        self._watch: Optional[_Watch] = None
        self._timer = QTimer(self)
        self._timer.setInterval(self.INTERVAL_MS)
        self._timer.timeout.connect(self._sample)
        for engine, ctl in self._ctls.items():
            ctl.stateChanged.connect(lambda e=engine: self._state(e))

    revision = Property(int, lambda self: self._rev, notify=changed)

    def _load(self) -> Dict[str, Any]:
        if self._runs is None:
            from studio import settings_store
            try:
                got = dict(settings_store.load(OWNER) or {})
            except Exception:
                logger.debug("No kept depth runs", exc_info=True)
                got = {}
            self._runs = {e: {k: r for k, r in dict(got.get(e) or {}).items()
                              if isinstance(r, dict) and r.get("kept") == KEPT} for e in ENGINES}
        return self._runs

    def _card(self) -> float:
        total = _num(getattr(self._vram, "total", 0), 0)
        return total if total > 0 else 16.0

    @staticmethod
    def _dc_rates() -> Dict[str, Any]:
        from studio import settings_store
        try:
            kept = settings_store.load("depthcrafter_eta") or {}
        except Exception:
            kept = {}
        return {k: dict(kept.get(f"{k}_seconds_per_frame") or {}) for k in ("head", "tail", "step")}

    @Slot(str, "QVariantMap", "QVariantList", "QVariantList", "QVariantList", int, result="QVariantMap")
    def price(self, engine, opts, sizes, frames, skip, picked):
        try:
            return price(engine, opts, sizes, frames, skip, picked, runs=self._load().get(engine),
                         rates=self._dc_rates() if engine == "depthcrafter" else None, card=self._card())
        except Exception:
            logger.exception("The estimate for %s failed", engine)
            return {}

    # -- a job, watched --

    def _state(self, engine: str) -> None:
        ctl, watch = self._ctls[engine], self._watch
        if ctl.busy and watch is None:
            if engine == "depthcrafter" and getattr(ctl, "_task", "") != "batch":
                return                  # a re-merge, a flat render: not a depth job
            self._watch = _Watch(engine, ctl, dict(ctl._values()), self._card_used())
            self._timer.start()
            self._sample()
        elif watch is not None and watch.engine == engine:
            if ctl.busy:
                self._sample()
            else:
                self._timer.stop()
                self._watch = None
                try:
                    self._keep(watch)
                except Exception:
                    logger.exception("The job's VRAM and speed could not be kept")

    def _card_used(self) -> float:
        v = self._vram
        free = float(v.freeNow()) if v is not None else -1.0
        return float(v.total) - free if free >= 0 else -1.0

    def _sample(self) -> None:
        w = self._watch
        if w is None:
            return
        w.runner = getattr(w.ctl, "_runner", None) or w.runner
        if w.engine == "depthcrafter" and self._stats is not None:
            plan = getattr(self._stats, "_dc", None)
            if plan is not None and plan.key:
                w.keys.add(plan.key)
                w.frames = max(w.frames, int(plan.frames))
        torch = _torch()
        if torch is None:
            return
        try:
            if not w.reset:                 # the last job's high-water mark isn't this one's
                torch.cuda.reset_peak_memory_stats()
                w.reset = True
            w.peak = max(w.peak, torch.cuda.max_memory_allocated() / GB)
            used = self._card_used()
            if used >= 0 and w.base >= 0:
                w.outside = max(w.outside, used - w.base - torch.cuda.memory_reserved() / GB)
        except Exception:
            logger.debug("VRAM not read", exc_info=True)

    def _keep(self, w: _Watch) -> None:
        """A finished job's peak and speed, half into what was kept for its setup. A stopped job keeps nothing, nor
        does one that built a TensorRT engine: a build takes far more of the card, and longer, than the engine does."""
        if _builds() != w.builds:
            return
        for stop in ("_stop", "_stop_now"):
            ev = getattr(w.ctl, stop, None)
            if ev is not None and ev.is_set():
                return
        timed = [t for t in (getattr(w.runner, "timings", None) or []) if t[2] > 0 and t[3] > 0]
        if w.engine == "depthcrafter":
            if len(w.keys) != 1 or w.frames <= 0:
                return
            tw, th = _size(next(iter(w.keys)))
            opts = dict(w.opts, target_width=tw, target_height=th)
            model = clip(w.engine, opts, tw, th, w.frames, card=self._card())
        else:
            if not timed:
                return
            frames, _s, cw, ch = max(timed, key=lambda t: (t[2] * t[3], t[0]))
            opts = w.opts
            model = clip(w.engine, opts, cw, ch, frames, card=self._card())
        got: Dict[str, Any] = {"flags": model["flags"], "kept": KEPT}
        if w.peak > 0.2:
            got["gb_ratio"] = (w.peak + max(0.0, w.outside)) / max(0.1, model["raw_gb"])
        if timed:
            guess = sum(clip(w.engine, opts, t[2], t[3], t[0], card=self._card())["raw_seconds"] for t in timed)
            got["s_ratio"] = sum(t[1] for t in timed) / max(0.1, guess)
        if len(got) < 3:
            return
        table = self._load()[w.engine]
        old = table.pop(model["key"], None) or {}       # put back last: the newest run is the one others take after
        for k in ("gb_ratio", "s_ratio"):
            if k in got:
                was = _num(old.get(k), 0)
                got[k] = round(got[k] if was <= 0 else 0.5 * was + 0.5 * got[k], 4)
            elif k in old:
                got[k] = old[k]
        table[model["key"]] = got
        from studio import settings_store
        settings_store.save(OWNER, self._runs)
        self._rev += 1
        self.changed.emit()

    def shutdown(self) -> None:
        self._timer.stop()
