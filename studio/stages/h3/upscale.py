"""upscale.py -- 2x Upscale on its own (user, 2026-12-23): a finished H3 map made at 1x goes through H3's 2x step with
the clip's picture, and the 2x map takes its place. H3's 21 GB model isn't loaded.

* which maps can go: can_upscale() -- H3's own .mp4 maps not made with 2x. Since 2026-12-23 an H3 map's tag says which it
  is ("... 1x" / "... 2x"); an older one goes by its size (nothing over 1280 wide is taken for a 1x map).
* H3Queue: Upcoming Jobs for the H3 tab. A clip whose H3 map is there is green, with a 2x icon while the map can still go
  up. Resume moves a finished clip out of the input folder, so those this session finished stay listed (as Show Finished
  rows) while their map is 1x; Show Finished lists every one.
* UpscaleRunner: the job. No torch here until it runs.
"""

from __future__ import annotations

import logging
import os
import subprocess
import time
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Slot

from core.vda import output as OUT
from studio.clip_queue import ClipQueue

from . import eta as E
from . import runner as R

logger = logging.getLogger("h3depth")

ONE, TWO = OUT.H3_TAG + " 1x", OUT.H3_TAG + " 2x"
#: an H3 map from before the tag said: longer than this, it is taken for a 2x one
OLD_1X = 1280


def scale_of(path: str) -> int:
    """1 or 2: how the H3 map at `path` was made; 0: not an H3 map (.mp4)."""
    if os.path.splitext(path)[1].lower() != ".mp4" or OUT.kind_of(path) != "h3":
        return 0
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - OUT.TAIL))
            tail = f.read()
        if TWO.encode() in tail:
            return 2
        if ONE.encode() in tail:
            return 1
        from core.depthedit.depth_io import probe
        info = probe(path, count=False)
        return 1 if max(info.width, info.height) <= OLD_1X else 2
    except Exception:
        logger.debug("Could not tell %s's scale", path, exc_info=True)
        return 0


def maps_in(values: Dict[str, Any]) -> Dict[str, str]:
    """{clip's name, lower case: its newest map} in the output folder and its finished levels, listed once."""
    from studio.chapter_paths import finished_chain
    folder, suffix = str(values.get("output_dir") or ""), str(values.get("output_suffix") or "_depth").lower()
    out: Dict[str, tuple] = {}
    for level in finished_chain(folder) if folder else []:
        try:
            with os.scandir(level) as it:
                for e in it:
                    stem, ext = os.path.splitext(e.name.lower())
                    if ext == ".mp4" and stem.endswith(suffix) and e.is_file():
                        key, at = stem[:-len(suffix)], e.stat().st_mtime
                        if key not in out or at > out[key][0]:
                            out[key] = (at, e.path)
        except OSError:
            continue
    return {k: p for k, (_at, p) in out.items()}


def _stem(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0].lower()


class H3Queue(ClipQueue):
    def __init__(self, values_fn, parent=None):
        super().__init__("depthcrafter", values_fn, parent)
        self._scales: Dict[tuple, int] = {}      # {(map, its time, size): 1 / 2 / 0}
        self._up: Dict[str, str] = {}            # {clip's key: its 1x map}
        self._session: set = set()               # names of the clips finished this session...
        self._last: set = set()                  # ...and by its last job: listed even once their map is 2x

    def _can_show_finished(self) -> bool:
        return True

    def _upscales(self) -> List[bool]:
        """Per row: its H3 map is there at 1x (the 2x icon, the menu's Upscale Map to 2x)."""
        return [self._key(p) in self._up for p in self._paths]

    def _scale(self, path: str) -> int:
        try:
            st = os.stat(path)
        except OSError:
            return 0
        key = (path, st.st_mtime, st.st_size)
        if key not in self._scales:
            self._scales[key] = scale_of(path)
        return self._scales[key]

    def _scan_one(self, values: dict):
        paths, depths, archived, _made = super()._scan_one(values)
        maps = maps_in(values)
        kinds = {p: self._scale(maps[_stem(p)]) if _stem(p) in maps else 0 for p in paths}
        folder = str(values.get("input_dir_or_file_var") or "")
        if os.path.isdir(folder):
            from studio.chapter_paths import finished_chain
            from studio.clip_queue import dc_clips
            live = {self._key(p) for p in paths}
            for level in finished_chain(folder)[1:]:
                for p in dc_clips({"input_dir_or_file_var": level}):
                    name = _stem(p)
                    kind = self._scale(maps[name]) if name in maps else 0
                    if self._key(p) not in live and (self._show_finished or name in self._last and kind
                                                     or name in self._session and kind == 1):
                        live.add(self._key(p))
                        paths = paths + [p]
                        archived.append(p)
                        kinds[p] = kind
        for p in paths:
            if kinds.get(p) == 1:
                self._up[self._key(p)] = maps[_stem(p)]
            else:
                self._up.pop(self._key(p), None)
        return paths, depths, archived, [bool(kinds.get(p)) for p in paths]

    def note(self, source: str, map_path: str) -> None:
        """A job has just written this clip's map: its row says so at once, the list held or not."""
        self._session.add(_stem(source))
        self._last.add(_stem(source))
        key = self._key(source)
        if self._scale(map_path) == 1:
            self._up[key] = map_path
        else:
            self._up.pop(key, None)
        self.changed.emit()

    def new_job(self) -> None:
        self._last = set()

    @Slot(str, result=str)
    def upscaleMap(self, path: str) -> str:
        """The 1x map a row's Upscale would replace ("": none)."""
        return self._up.get(self._key(path), "")


# ---- the job ---------------------------------------------------------------------------------------


def missing() -> List[str]:
    """What the 2x step needs on this PC and hasn't got."""
    return R.missing(True)


class _UpEta(E.Eta):
    """The same clock with no depth in it: specs' sizes are the maps' own."""

    def cost(self, frames: int, w: int, h: int) -> float:
        return self._after(frames, w * h / E.BASE_PX)

    def clip(self, index: int, frames: int, w: int, h: int) -> None:
        self.index, self.n, self.w, self.h = index, frames, w, h
        self.clips[index] = (frames, w, h)
        self.scale = w * h / E.BASE_PX
        self.phase, self.at, self.part, self.steps = "2x", self.clock(), 0.0, {}


class UpscaleRunner(R.H3Runner):
    """specs: {"path", "basename", "type", "map"}. The clips stay where they are."""

    LOADING = "Loading H3's 2x step..."

    def _make_eta(self, videos, rates):
        return _UpEta(dict(self.opts, two_x=True), [(0, 0, 0)] * len(videos), rates)

    def process_clip(self, _model, spec: Dict[str, str]) -> Optional[bool]:
        import torch
        from core.depthedit.depth_io import count_frames, probe

        path, old = spec["path"], spec["map"]
        name, t0 = os.path.basename(path), time.monotonic()
        stem = os.path.splitext(os.path.basename(old))[0]
        folder = os.path.dirname(os.path.abspath(old))
        one_x, raw_path = (os.path.join(folder, f".{stem}.h3-{k}.mkv") for k in ("1x", "raw"))
        raw = None
        try:
            clip, m = probe(path, count=False), probe(old)
            n, w, h = m.num_frames, m.width, m.height
            if n <= 0:
                raise R.ClipFailed("its map has no frames")
            if abs((clip.width / clip.height) / (w / h) - 1) > 0.08:
                raise R.ClipFailed(f"its map ({w}x{h}) has another shape than the clip ({clip.width}x{clip.height})")
            have = count_frames(path, n)
            if have < n:
                raise R.ClipFailed(f"the clip has {have} frames, its map {n}")
            self.hooks.clip(name, f"{clip.width}x{clip.height}", str(n))
            self.eta.clip(self._index, n, w, h)
            self._tell_eta(True)
            logger.info("%s: %d frames, its map %dx%d -> %dx%d.", name, n, w, h, 2 * w, 2 * h)
            self._write_1x(m, one_x, name)
            res = self._depth(os.path.abspath(path), raw_path, name, n, depth=one_x)
            if (int(res["frames"]), int(res["width"]), int(res["height"])) != (n, 2 * w, 2 * h):
                raise R.ClipFailed(f"the 2x step gave {res['frames']} frames at {res['width']}x{res['height']}")
            self.hooks.status(f"Writing the depth map: {name}")
            self._learn({"seconds": res["seconds"], "timing": {"up2x_s": res["seconds"]}})
            self.eta.finishing(0)
            self._tell_eta(True)
            raw = R._Raw16(raw_path, 2 * w, 2 * h)
            device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
            # onto the old map's own name, its depth range as it is (0..1 on the codes, nothing normalised again)
            final, _moved = self._encode_onto(raw, n, (2 * h, 2 * w), m, path, folder, stem, device)
            self.made.append({"source": path, "map": final, "set_aside": ""})
            took = time.monotonic() - t0
            logger.info("%s: 2x depth map saved over %s in %.1f s (%.2f fps).", name, final, took, n / max(took, 1e-6))
            return True
        except R.Stopped:
            self._end_worker()
            logger.info("Stopped during %s; its map is as it was.", name)
            return None
        except Exception as e:
            self._end_worker()
            if isinstance(e, R.ClipFailed):
                logger.error("2x Upscale failed on %s: %s", name, e)
                self.outcome.hint = e.hint or self.outcome.hint or f"{name}: {e}. Its map is as it was."
            else:
                logger.exception("2x Upscale failed on %s", name)
            return False
        finally:
            if raw is not None:
                raw.close()
            for f in (one_x, raw_path, raw_path[:-4] + ".part.mkv"):
                try:
                    os.remove(f)
                except FileNotFoundError:
                    pass
                except OSError:
                    logger.warning("Could not remove %s", f)
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    def _encode_onto(self, raw, n, size, info, path, folder, stem, device):
        from core.vda import formats as F
        keep = self.opts
        fmt = keep["output_format"]
        self.opts = dict(keep, output_dir=folder, output_suffix=stem[-1:], normalise_mode="Whole clip", two_x=True,
                         output_format=F.LOSSLESS if F.is_png(fmt) else fmt)     # it takes a video's place
        try:
            return self.encode(raw, [0.0] * n, [1.0] * n, n, size, info, path, stem[:-1], device)
        finally:
            self.opts = keep

    def _write_1x(self, info, out: str, name: str) -> None:
        """The map as the 16-bit video the pack's 2x step reads (0..1 on 0..65535)."""
        import numpy as np
        from core.depthedit.depth_io import iter_codes, to_unit
        tick = self.ticker(info.num_frames, "read", name)
        proc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray16le", "-s",
                                 f"{info.width}x{info.height}", "-r", info.fps, "-i", "-", "-c:v", "ffv1", "-pix_fmt",
                                 "gray16le", out], stdin=subprocess.PIPE, creationflags=R.NO_WINDOW)
        got = 0
        try:
            for codes in iter_codes(info, self.stop_now):
                proc.stdin.write((np.clip(to_unit(codes, info), 0, 1) * 65535.0 + 0.5).astype("<u2").tobytes())
                got += 1
                tick(got)
            proc.stdin.close()
            code = proc.wait()
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        if self.stop_now.is_set():
            raise R.Stopped()
        if code or got != info.num_frames:
            raise R.ClipFailed(f"its map could not be read ({got} of {info.num_frames} frames)")
