"""trialcut.py -- Auto Convert's test scenes, cut without Scene Cut going through the movie (user, 2026-11-17:
"when i do 3 test scenes, i don't want scene cut to cut the entire movie first. i just want 3 random scenes
picked and cut for the test").

    picks     one random moment in each of N equal stretches of the movie (5..95 %, or the run's start / end time),
              so the test scenes are spread through it; kept in the test project's TRIAL_RECORD, so a resume cuts
              the same ones
    find      Scene Cut's own AutoShot over WINDOW_S each side of the moment (user, 2026-12-18: the test scenes had
              cuts in them -- FFmpeg's scdet, used before, missed every dissolve, and a scope film's black bars held
              its hard cuts under the threshold); scdet only when AutoShot can't run. The scene holding the moment
              if it has MIN_FRAMES (48) or more, else the nearest scene that long (user, 2026-11-17), else the
              longest there; a long scene held to MAX_SCENE_S around the moment
    crop      Scene Cut's Auto Crop as its page has it: on, cropdetect on three frames of the scene (autocrop's own
              shot_boxes / choose), so a letterboxed test scene loses its bars as Scene Cut's clips would
    cut       frame-exact, as Scene Cut writes its clips: 10-bit HEVC (NVENC when there is one), the movie's colour
              tags, no sound; named <movie>-Scene-0001.mp4 ... into the test project's Source Clips folder, so every
              stage after takes them as Scene Cut's

No Qt. Runs on the scenecut adapter's own thread; `stop` (a threading.Event) ends it between steps and kills FFmpeg.
AutoShot is loaded once for the run's windows and let go (its VRAM too) before the clips are cut.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import subprocess
import threading
from typing import Any, Callable, List, Optional, Sequence, Tuple

from core.common.atomic_json import read_json, write_json_atomic
from core.common.partial_output import discard, part_path, publish, ffmpeg_output_args

logger = logging.getLogger("studio.autoconvert.trialcut")

#: what was picked, beside the test project's run file
TRIAL_RECORD = ".autoconvert_trial.json"
#: seconds looked through each side of a picked moment for its scene's cuts
WINDOW_S = 60.0
#: a test scene is at most this long (a long one is cut around the moment); scenes of MIN_FRAMES or more are
#: picked first (user, 2026-11-17)
MAX_SCENE_S = 12.0
MIN_FRAMES = 48
#: scdet's threshold (0..100): a lower one finds softer cuts (only when AutoShot can't run)
SCDET_THRESHOLD = 10.0
#: AutoShot's cut threshold: Scene Cut's default (core.scenecut.detection.DETECTORS["AutoShot"])
AUTOSHOT_THRESHOLD = 0.24
#: AutoShot's frame size (Scene Cut's reader: core.scenecut.frames)
AUTOSHOT_SIZE = (48, 27)
#: frames each side a cut may move to its sharpest frame (Scene Cut's snap radius)
SNAP_RADIUS = 2
#: the moments are picked from this part of the movie: no titles at the start, no credits at the end
SPAN = (0.05, 0.95)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_TIME = re.compile(r"lavfi\.scd\.time:\s*([0-9.]+)")


def pick_points(duration: float, n: int, rng: random.Random, start: Optional[float] = None,
                end: Optional[float] = None) -> List[float]:
    """N moments, one at random in each of N equal stretches of [start, end] (default: SPAN of the movie)."""
    lo = SPAN[0] * duration if start is None else max(0.0, start)
    hi = SPAN[1] * duration if end is None else min(duration, end)
    if hi <= lo:
        lo, hi = 0.0, duration
    band = (hi - lo) / max(1, n)
    return [round(lo + band * (k + rng.uniform(0.15, 0.85)), 3) for k in range(n)]


def scene_span(point: float, cuts: Sequence[float], duration: float, fps: float = 24.0,
               window: Optional[Tuple[float, float]] = None) -> Tuple[float, float]:
    """The test scene for `point` from the cuts found around it: (start, end) in seconds, at most MAX_SCENE_S.
    Scenes of MIN_FRAMES or more come first (user, 2026-11-17: "prioritize scenes that are 48 frames or more"):
    the one holding the moment when it is long enough, else the nearest long one in the window -- a whole scene
    (between two cuts) before one the window's edge cuts off; none that long: the longest there is."""
    lo, hi = window if window is not None else (max(0.0, point - WINDOW_S), min(duration, point + WINDOW_S))
    lo, hi = max(0.0, lo), min(duration, hi)
    inside = sorted(c for c in cuts if lo < c < hi)
    edges = [lo] + inside + [hi]
    spans = [(a, b, a != lo and b != hi) for a, b in zip(edges, edges[1:]) if b > a]
    if not spans:
        return round(max(0.0, point - MAX_SCENE_S / 2), 3), round(min(duration, point + MAX_SCENE_S / 2), 3)

    def far(sp):                                   # how far the moment is from a span (0: inside it)
        return 0.0 if sp[0] <= point < sp[1] else min(abs(point - sp[0]), abs(point - sp[1]))
    long_enough = [sp for sp in spans if (sp[1] - sp[0]) * fps >= MIN_FRAMES]
    if long_enough:
        start, end, _whole = min(long_enough, key=lambda sp: (far(sp) > 0, not sp[2], far(sp)))
    else:
        start, end, _whole = max(spans, key=lambda sp: sp[1] - sp[0])
    if end - start > MAX_SCENE_S:                  # a long scene: MAX_SCENE_S of it
        # the part nearest the moment: around it, or the end of a scene before it / the start of one after
        at = point if start <= point < end else (end - MAX_SCENE_S / 2 if point >= end else start + MAX_SCENE_S / 2)
        start = max(start, min(at - MAX_SCENE_S / 2, end - MAX_SCENE_S))
        end = start + MAX_SCENE_S
    return round(start, 3), round(end, 3)


class Stopped(Exception):
    pass


class _Runner:
    """FFmpeg calls that a stop kills."""

    def __init__(self, stop: threading.Event):
        self.stop = stop
        self.proc: Optional[subprocess.Popen] = None

    def __call__(self, cmd: List[str]) -> Tuple[int, str]:
        if self.stop.is_set():
            raise Stopped()
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                     errors="replace", creationflags=_NO_WINDOW)
        err_holder: List[str] = []
        reader = threading.Thread(target=lambda: err_holder.append(self.proc.stderr.read() or ""), daemon=True)
        reader.start()
        while self.proc.poll() is None:
            if self.stop.wait(0.2):
                self.proc.kill()
                self.proc.wait()
                raise Stopped()
        reader.join(5)
        return self.proc.returncode, "".join(err_holder)


def find_cuts(movie: str, start: float, length: float, run: Callable[[List[str]], Tuple[int, str]]) -> List[float]:
    """The cuts (seconds in the movie) FFmpeg's scdet finds in [start, start + length)."""
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-loglevel", "info", "-ss", f"{max(0.0, start):.3f}",
           "-t", f"{length:.3f}", "-i", movie, "-an", "-sn", "-dn",
           "-vf", f"scale=320:-2,scdet=threshold={SCDET_THRESHOLD}", "-f", "null", "-"]
    code, err = run(cmd)
    if code != 0:
        logger.warning("Auto Convert: scene detection near %.1f s failed: %s", start, err.strip()[-300:])
        return []
    return sorted(max(0.0, start) + float(m) for m in _TIME.findall(err))


def window_command(movie: str, first: int, frames: int, fps: float) -> List[str]:
    """[first, first + frames) of the movie as AutoShot's raw 48x27 RGB frames -- picked as cut_command picks a
    clip's (a seek before, then trim by frame), so frame k here is frame first + k there."""
    start_s = first / fps
    seek = max(0.0, start_s - 3.0)
    k = int(round((start_s - seek) * fps))
    return ["ffmpeg", "-v", "error", "-ss", f"{seek:.6f}", "-i", movie, "-an", "-sn", "-dn",
            "-vf", f"trim=start_frame={k}:end_frame={k + frames},setpts=N/FRAME_RATE/TB,"
                   f"scale={AUTOSHOT_SIZE[0]}:{AUTOSHOT_SIZE[1]}",
            "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]


def window_frames(movie: str, first: int, frames: int, fps: float, stop: threading.Event):
    """(n, 27, 48, 3) uint8 chunks of up to 50 frames, as Scene Cut's reader gives AutoShot; a stop kills FFmpeg."""
    import numpy as np
    w, h = AUTOSHOT_SIZE
    size = w * h * 3
    proc = subprocess.Popen(window_command(movie, first, frames, fps), stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    try:
        while not stop.is_set():
            raw = proc.stdout.read(50 * size)
            n = len(raw) // size
            if n == 0:
                break
            yield np.frombuffer(raw[:n * size], dtype=np.uint8).reshape((n, h, w, 3))
            if len(raw) < 50 * size:
                break
    finally:
        if proc.stdout:
            proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def snap_cuts(peaks: Sequence[int], chunks: Sequence[Any], radius: int = SNAP_RADIUS) -> List[int]:
    """Each cut moved to the frame (within `radius`) that differs most from the one before it, as Scene Cut's
    "snap cuts" does (engine._snap_cuts_to_exact_pixel_diff) -- AutoShot's peak can sit on the old shot's last
    frame (user, 2026-12-18: a test scene opened on one frame of the shot before). On AutoShot's own frames."""
    import numpy as np
    if not chunks:
        return [int(p) for p in peaks]
    f = np.concatenate(list(chunks)).astype(np.float32)
    n = len(f)
    out = []
    for p in peaks:
        p = int(p)
        best, best_diff = p, -1.0
        for c in range(max(1, p - radius), min(n - 1, p + radius) + 1):
            d = float(np.mean(np.abs(f[c] - f[c - 1])))
            if d > best_diff:
                best, best_diff = c, d
        out.append(best)
    return sorted(set(out))


class AutoShot:
    """Scene Cut's AutoShot for the test run's windows: loaded at the first, let go by close()."""

    def __init__(self):
        self.model = None
        self.device = None
        self.failed = False

    def cuts(self, movie: str, start: float, length: float, fps: float,
             stop: threading.Event) -> Optional[List[float]]:
        """The cuts (seconds in the movie, each a shot's first frame) in [start, start + length); None when
        AutoShot can't run (then scdet), and for every window after that."""
        if self.failed:
            return None
        first = int(round(max(0.0, start) * fps))
        frames = max(1, int(round(length * fps)))
        try:
            from core.scenecut import detection as D
            if self.model is None:
                self.model, self.device = D._autoshot_load_model(D.DETECTORS["AutoShot"].weights_path, "auto")
            seen: List[Any] = []

            def kept():
                for chunk in window_frames(movie, first, frames, fps, stop):
                    seen.append(chunk)
                    yield chunk
            preds, _n = D._autoshot_predict_from_stream(kept(), self.model, self.device, abort_flag=stop)
            peaks = snap_cuts(D._find_peak_cuts(preds, AUTOSHOT_THRESHOLD), seen)
        except InterruptedError:
            raise Stopped()
        except Exception:
            if stop.is_set():
                raise Stopped()
            logger.warning("Auto Convert: AutoShot couldn't look for the test scenes' cuts; FFmpeg's scene "
                           "detector instead.", exc_info=True)
            self.failed = True
            self.close()
            return None
        if stop.is_set():
            raise Stopped()
        return [round((first + int(f)) / fps, 6) for f in peaks if int(f) > 0]

    def close(self) -> None:
        if self.model is None:
            return
        on_cuda = str(self.device).startswith("cuda")
        self.model = None
        if on_cuda:
            try:
                import gc
                import torch
                gc.collect()
                torch.cuda.empty_cache()
            except Exception:
                pass


def crop_box(movie: str, start: float, end: float, frame_w: int, frame_h: int) -> Optional[Tuple[int, int, int, int]]:
    """The scene's crop (w, h, x, y) as Scene Cut's Auto Crop would make it, None for the whole frame."""
    from core.scenecut import autocrop
    try:
        seen = autocrop.shot_boxes(movie, start, end, frame_w, frame_h)
        if not seen:
            return None
        union = (min(b[0] for b in seen), min(b[1] for b in seen), max(b[2] for b in seen), max(b[3] for b in seen))
        return autocrop.choose(seen, [union], frame_w, frame_h)
    except Exception:
        logger.warning("Auto Convert: no crop read for the test scene at %.1f s", start, exc_info=True)
        return None


def _nvenc() -> bool:
    try:
        from core.common.encoding_utils import nvenc_available
        return bool(nvenc_available())
    except Exception:
        return False


def cut_command(movie: str, start_frame: int, frames: int, fps: float, crop, tags: dict, out: str,
                nvenc: bool) -> List[str]:
    """One test scene, frame-exact: [start_frame, start_frame + frames) of the movie, 10-bit HEVC, no sound."""
    start_s = start_frame / fps
    seek = max(0.0, start_s - 3.0)                 # a keyframe before, then decoded up to the exact frame
    chain = [f"trim=start_frame={int(round((start_s - seek) * fps))}:end_frame={int(round((start_s - seek) * fps)) + frames}",
             "setpts=N/FRAME_RATE/TB"]
    if crop:
        chain.append("crop=%d:%d:%d:%d" % tuple(crop))
    chain.append("format=p010le")
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{seek:.6f}", "-i", movie,
           "-an", "-sn", "-dn", "-vf", ",".join(chain), "-frames:v", str(frames)]
    if nvenc:
        cmd += ["-c:v", "hevc_nvenc", "-preset", "p5", "-tune", "hq", "-profile:v", "main10", "-rc", "constqp",
                "-qp", "16", "-b:v", "0", "-pix_fmt", "p010le"]
    else:
        cmd += ["-c:v", "libx265", "-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p10le",
                "-x265-params", "log-level=error"]
    for key, flag in (("color_range", "-color_range"), ("color_space", "-colorspace"),
                      ("color_transfer", "-color_trc"), ("color_primaries", "-color_primaries")):
        if tags.get(key):
            cmd += [flag, tags[key]]
    cmd += ["-fps_mode", "cfr", "-tag:v", "hvc1", "-movflags", "+faststart", *ffmpeg_output_args(out)]
    return cmd


def probe(movie: str) -> dict:
    """{duration, fps, width, height, and the colour tags} of the movie (one ffprobe)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate,avg_frame_rate,color_range,color_space,color_transfer,"
                        "color_primaries:format=duration", "-of", "json", movie],
                       capture_output=True, text=True, timeout=60, creationflags=_NO_WINDOW)
    data = json.loads(r.stdout or "{}")
    s = (data.get("streams") or [{}])[0]

    def rate(text):
        try:
            a, _, b = str(text or "").partition("/")
            return float(a) / float(b or 1)
        except (ValueError, ZeroDivisionError):
            return 0.0
    out = {"width": int(s.get("width") or 0), "height": int(s.get("height") or 0),
           "fps": rate(s.get("r_frame_rate")) or rate(s.get("avg_frame_rate")),
           "duration": float((data.get("format") or {}).get("duration") or 0.0)}
    for key in ("color_range", "color_space", "color_transfer", "color_primaries"):
        if s.get(key) and s.get(key) != "unknown":
            out[key] = s[key]
    return out


def make(movie: str, out_dir: str, record_dir: str, n: int, stop: threading.Event, *, auto_crop: bool = True,
         start: Optional[float] = None, end: Optional[float] = None, seed: Optional[int] = None,
         status: Callable[[str], None] = lambda s: None) -> List[str]:
    """The N test scenes, cut into `out_dir` as <movie>-Scene-0001.mp4 ...; the clips' paths. A scene already cut
    (a resume) is kept. Raises Stopped on a stop, RuntimeError when the movie can't be read or no scene came out."""
    facts = probe(movie)
    duration, fps = facts["duration"], facts["fps"]
    if duration <= 0 or fps <= 0:
        raise RuntimeError("The movie's length or frame rate couldn't be read.")
    record_path = os.path.join(record_dir, TRIAL_RECORD)
    try:
        rec = read_json(record_path)
    except (OSError, ValueError):
        rec = {}
    if not (isinstance(rec, dict) and rec.get("movie") == movie and len(rec.get("picks") or []) == n):
        rng = random.Random(seed)
        rec = {"movie": movie, "picks": pick_points(duration, n, rng, start, end), "scenes": []}
        os.makedirs(record_dir, exist_ok=True)
        write_json_atomic(record_path, rec, indent=1)
    run = _Runner(stop)
    nvenc = _nvenc()
    stem = os.path.splitext(os.path.basename(movie))[0]
    os.makedirs(out_dir, exist_ok=True)
    made, scenes, spans = [], [], {}
    todo = []
    for k, point in enumerate(rec["picks"], start=1):
        out = os.path.join(out_dir, f"{stem}-Scene-{k:04d}.mp4").replace("\\", "/")
        if os.path.isfile(out) and os.path.getsize(out) > 0:
            made.append(out)
            continue
        todo.append((k, point, out))
    # every window's cuts first, so AutoShot is loaded once and let go before the clips are cut
    shots = AutoShot()
    try:
        for k, point, _out in todo:
            status(f"Finding test scene {k} of {n}...")
            lo = max(0.0, point - WINDOW_S)
            hi = min(duration, point + WINDOW_S)
            cuts = shots.cuts(movie, lo, hi - lo, fps, stop)
            if cuts is None:
                cuts = find_cuts(movie, lo, 2 * WINDOW_S, run)
            spans[k] = scene_span(point, cuts, duration, fps, (lo, hi))
    finally:
        shots.close()
    for k, point, out in todo:
        s, e = spans[k]
        first = int(round(s * fps))
        frames = max(1, int(round(e * fps)) - first)
        crop = crop_box(movie, s, e, facts["width"], facts["height"]) if auto_crop else None
        status(f"Cutting test scene {k} of {n}...")
        part = part_path(out)
        code, err = run(cut_command(movie, first, frames, fps, crop, facts, part, nvenc))
        if code != 0 and nvenc:                    # NVENC refused (busy, an odd size): the CPU instead
            logger.warning("Auto Convert: NVENC couldn't cut test scene %d (%s); the CPU instead.", k, err.strip()[-200:])
            code, err = run(cut_command(movie, first, frames, fps, crop, facts, part, False))
        if code != 0 or not publish(part, out):
            discard(part)
            logger.error("Auto Convert: test scene %d (%.2f-%.2f s) couldn't be cut: %s", k, s, e, err.strip()[-400:])
            continue
        logger.info("Auto Convert: test scene %d: %.2f-%.2f s (%d frames)%s.", k, s, e, frames,
                    f", cropped to {crop[0]}x{crop[1]}" if crop else "")
        scenes.append({"scene": k, "start": s, "end": e, "frames": frames, "crop": list(crop) if crop else None})
        made.append(out)
    if scenes:
        rec["scenes"] = (rec.get("scenes") or []) + scenes
        write_json_atomic(record_path, rec, indent=1)
    if not made:
        raise RuntimeError("No test scene could be cut from the movie (see the log).")
    return made
