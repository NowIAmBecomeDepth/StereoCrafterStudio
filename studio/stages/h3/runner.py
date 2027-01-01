"""runner.py -- H3's batch: each clip through h3_worker.py, its map written where Splatting reads it.

The model runs in H3's own Python (h3_env.py), one worker process for the batch: it loads once and takes
a clip per line (h3_worker.py --serve). For each clip it writes the 16-bit depth beside the output (.<clip>.h3-raw.mkv);
then VDA's encode pass (studio/stages/vda/runner.py) reads that frame by frame, normalises it and puts the 10-bit
<clip>_depth.mp4 in place, a map of another kind there moving into its own folder first.

Stop (now) ends the worker and everything it started, so the card is free at once. The worker also goes when a clip
fails (the next one gets a fresh one), when the PC runs out of RAM, and at the end of the batch. Nothing here imports Qt.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from typing import Any, Dict, List, Optional

from studio.stages.vda.runner import VIDEO_TYPES, Hooks, Stopped, VdaRunner, _clock, _Ticker  # noqa: F401

from . import eta as E
from . import h3_env as V
from . import joins as J
from . import settings as S

logger = logging.getLogger("h3depth")

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WORKER = str(V.WORKER)
OOM_HINT = "It ran out of graphics memory. Pick a lower Size or a shorter Window, then run it again."
RAM_HINT = "Close other programs, or pick a lower Size or a shorter Window, then run it again."
#: free RAM under this for this long: the worker is ended before Windows grinds to a halt
LOW_RAM, LOW_RAM_S = 0.7 * 2 ** 30, 20.0


def python_exe() -> str:
    return str(V.python())


def missing(two_x: bool = False) -> List[str]:
    """What H3 still needs on this PC ([]: ready)."""
    return V.missing(two_x)


class ClipFailed(Exception):
    def __init__(self, text: str, hint: str = ""):
        super().__init__(text)
        self.hint = hint


class Worker:
    """The H3 process. next() gives its events; what else it prints is kept for an error's log."""

    def __init__(self, opts: Dict[str, Any]):
        if opts.get("upscale"):             # upscale.py's: the 2x step alone
            self.cmd = [python_exe(), "-u", WORKER, "--serve", "--upscale"]
        else:
            self.cmd = [python_exe(), "-u", WORKER, "--serve", "--long-side", str(opts["long_side"]),
                        "--window", str(opts["window"]), "--context", str(S.CONTEXTS[opts["context"]]),
                        "--handover", str(opts["handover"]), "--packing", S.PACKING[opts["packing"]],
                        "--sensitivity", str(opts["sensitivity"])] + (["--two-x"] if opts["two_x"] else []) + (["--spark-attn"] if opts["spark_attn"] else [])
        self.proc: Optional[subprocess.Popen] = None
        self.tail: deque = deque(maxlen=40)
        self._events: "queue.Queue" = queue.Queue()
        self._low_since: Optional[float] = None

    def start(self) -> None:
        self.proc = subprocess.Popen(self.cmd, cwd=str(V.folder()), env=V.worker_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                     creationflags=NO_WINDOW)
        threading.Thread(target=self._read, args=(self.proc.stdout,), name="h3-worker-out", daemon=True).start()

    def _read(self, out) -> None:
        try:
            for line in out:
                line = line.rstrip()
                at = line.find("@H3 ")              # a progress bar of ComfyUI's can leave its line open before it
                if at >= 0:
                    try:
                        self._events.put(json.loads(line[at + 4:]))
                        continue
                    except ValueError:
                        pass
                if line:
                    self.tail.append(line)
                    logger.debug("%s", line)
        except (OSError, ValueError):
            pass
        self._events.put(None)

    def send(self, clip: str, out: str, limit: int, depth: str = "") -> None:
        try:
            self.proc.stdin.write(json.dumps({"clip": clip, "out": out, "limit": limit, "depth": depth}) + "\n")
            self.proc.stdin.flush()
        except OSError:
            pass                    # it has ended: next() says so

    def next(self, stop_now: threading.Event, idle=lambda: None) -> Dict[str, Any]:
        """Its next event; `idle` is called while there is none. Raises Stopped on Stop (now), ClipFailed when it ended or the RAM ran out."""
        while True:
            if stop_now.is_set():
                raise Stopped()
            try:
                ev = self._events.get(timeout=0.25)
            except queue.Empty:
                self._check_ram()
                idle()
                continue
            if ev is None:
                code = self.proc.wait()
                logger.error("H3 ended by itself (exit code %s). Its last lines:\n%s", code, "\n".join(self.tail))
                raise ClipFailed(f"H3 ended by itself (exit code {code}). See the console.")
            return ev

    def _check_ram(self) -> None:
        import psutil
        now = time.monotonic()
        if psutil.virtual_memory().available >= LOW_RAM:
            self._low_since = None
            return
        self._low_since = self._low_since or now
        if now - self._low_since >= LOW_RAM_S:
            raise ClipFailed("The PC ran out of memory (RAM), so H3 was ended.", RAM_HINT)

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def kill(self) -> None:
        """End it and everything it started (its python.exe is only a launcher for the real one)."""
        p, self.proc = self.proc, None
        if p is None:
            return
        if p.poll() is None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True,
                               creationflags=NO_WINDOW)
            else:
                p.kill()
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                logger.warning("H3's process %d did not end.", p.pid)
        try:
            p.stdin.close()
        except OSError:
            pass


class _H3Ticker(_Ticker):
    also = staticmethod(lambda done: None)

    def __call__(self, done: int) -> None:
        super().__call__(done)
        self.also(done)

    LABELS = {"depth": "H3 depth", "2x": "H3 2x", "read": "H3 reading", "joins": "H3 evening out", "check": "H3 range", "encode": "H3 encode"}


class _Raw16:
    """The worker's 16-bit depth as VDA's encode reads its raw frames: raw[a:b], in order, 0..1 float32, on the graphics card."""

    def __init__(self, path: str, width: int, height: int, even: Optional[J.Even] = None):
        self.even = even                # joins.py's correction, None: as the model drew it
        self.w, self.h, self.at = width, height, 0
        self.size = width * height * 2
        # passthrough: the .mkv's times are whole milliseconds, so ffmpeg must not re-time (drop / repeat) frames
        self.proc = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-fps_mode", "passthrough",
                                      "-f", "rawvideo", "-pix_fmt", "gray16le", "-"], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, creationflags=NO_WINDOW)

    def __getitem__(self, s: slice):
        if s.start != self.at:
            raise ValueError("the depth is read in order")
        want = (s.stop - s.start) * self.size
        data = self.proc.stdout.read(want)
        if len(data) != want:
            raise RuntimeError(f"H3's depth ended early, in frame {s.start + len(data) // self.size}")
        self.at = s.stop
        codes = J.upload(data, self.h, self.w, J.device())
        if self.even is not None:
            codes = self.even.apply(codes, s.start)
        return codes.float() / 65535.0

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.stdout.close()
        self.proc.wait()


class H3Hooks(Hooks):
    def eta(self, clip: float, batch: float) -> None:
        """Seconds the clip and the whole batch still need (-1: not known yet)."""

    def made(self, source: str, map_path: str) -> None:
        """A clip's map is in place."""


class H3Runner(VdaRunner):
    TAG_KIND = ("h3", "H3_TAG")
    LOADING = "Loading H3 (21 GB)..."
    worker: Optional[Worker] = None
    #: {path: (frames, width, height)}, what Upcoming Jobs has read (the controller's; the batch's time)
    facts: Dict[str, tuple] = {}
    eta: Optional[E.Eta] = None
    _eta_shown = None

    def tag(self) -> str:
        """H3's tag, and whether the map is a 1x or a 2x one (upscale.py)."""
        return super().tag() + (" 2x" if self.opts["two_x"] else " 1x")

    def _make_eta(self, videos, rates):
        return E.Eta(self.opts, [self.facts.get(s["path"], (0, 0, 0)) for s in videos], rates)

    def ticker(self, total: int, phase: str, name: str) -> _Ticker:
        tick = _H3Ticker(self.hooks, total, phase, name)
        if phase == "encode" and self.eta is not None:       # the shared encode ticks only this
            tick.also = lambda done: self._step_eta("encode", done, total)
        return tick

    def run_batch(self, specs: List[Dict[str, str]]) -> bool:
        videos = [s for s in specs if s.get("type") in VIDEO_TYPES]
        for s in specs:
            if s.get("type") not in VIDEO_TYPES:
                logger.warning("H3 takes videos only; skipping %s.", os.path.basename(s["path"]))
                self.outcome.skipped += 1
        total = len(videos)
        if not total:
            self.outcome.note = "No videos to process (image sequences are DepthCrafter's)."
            return True
        from studio import settings_store
        self.eta = self._make_eta(videos, settings_store.load(E.OWNER))
        self.hooks.eta(-1.0, -1.0)
        try:
            for i, spec in enumerate(videos):
                self._index = i
                if self.stop.is_set():
                    self.outcome.halted = True
                    break
                self.hooks.progress(i, total)
                if self.worker is None or not self.worker.alive:
                    try:
                        self._start_worker()
                    except Stopped:
                        break
                    except Exception as e:              # it can't load: no clip would run, and none is at fault
                        logger.exception("H3 could not load")
                        self.outcome.error = f"H3 could not load: {e}"
                        self.outcome.hint = getattr(e, "hint", "") or self.outcome.hint
                        return False
                self.hooks.status(f"Processing {i + 1} of {total}: {os.path.basename(spec['path'])}")
                ok = self.process_clip(None, spec)
                if ok is None:              # stopped mid-clip: the source stays where it is
                    break
                if ok:
                    self.outcome.done += 1
                    self.hooks.made(self.made[-1]["source"], self.made[-1]["map"])
                else:
                    self.outcome.failed += 1
                if self.move_originals:
                    self._move_original(spec["path"], "finished" if ok else "failed")
            self.hooks.progress(self.outcome.done + self.outcome.failed, total)
        finally:
            self._end_worker()
        return True

    def _tell_eta(self, force: bool = False) -> None:
        """The time left to the page: at each window, and in between only when its minutes change (nothing redraws
        continuously during a job)."""
        clip, batch = self.eta.left()
        shown = (round(clip / 60), round(batch / 60))
        if force or shown != self._eta_shown:
            self._eta_shown = shown
            self.hooks.eta(clip, batch)

    def _start_worker(self) -> None:
        self._end_worker()
        self.hooks.status(self.LOADING)
        logger.info("Loading H3...")
        t0 = time.monotonic()
        self.worker = Worker(self.opts)
        self.worker.start()
        while True:
            ev = self.worker.next(self.stop_now)
            if ev.get("event") == "warning":
                logger.warning("H3: %s", ev.get("text"))
            elif ev.get("event") == "loaded":
                logger.info("H3 loaded in %.0f s.", time.monotonic() - t0)
                return

    def _end_worker(self) -> None:
        worker, self.worker = self.worker, None
        if worker is not None:
            worker.kill()

    # ---- one clip ----------------------------------------------------------------------------

    def process_clip(self, _model, spec: Dict[str, str]) -> Optional[bool]:
        """True: the map is in place; False: the clip failed; None: stopped during it."""
        import torch
        from core.depthedit.depth_io import probe

        path, base, o = spec["path"], spec["basename"], self.opts
        name = os.path.basename(path)
        t0 = time.monotonic()
        raw_path = raw = None
        try:
            info = probe(path)
            n = info.num_frames
            if int(o["process_length"]) > 0:
                n = min(n, int(o["process_length"]))
            if n <= 0:
                raise ClipFailed("no frames")
            self.hooks.clip(name, f"{info.width}x{info.height}", str(n))
            self.eta.clip(self._index, info.num_frames, info.width, info.height)
            self._tell_eta(True)
            os.makedirs(o["output_dir"], exist_ok=True)
            raw_path = os.path.abspath(os.path.join(o["output_dir"], f".{base}.h3-raw.mkv"))
            res = self._depth(os.path.abspath(path), raw_path, name, n)
            got, w, h = int(res["frames"]), int(res["width"]), int(res["height"])
            logger.info("%s: %d frames, %dx%d, mapped at %dx%d in %d window(s), %.1f s; %s; card peak %.1f GB.", name, got,
                        info.width, info.height, w, h, res["windows"], res["seconds"], res.get("packing"),
                        res.get("torch_peak_gb") or 0)
            if got < info.num_frames and int(o["process_length"]) <= 0:
                logger.warning("%s: %d of %d frames could be read; the map has %d.", name, got, info.num_frames, got)
            self._learn(res)
            self.eta.finishing(len(res.get("joins") or []))
            self._tell_eta(True)
            even = self._even(raw_path, os.path.abspath(path), name, got, w, h, res.get("joins") or [])
            lows, highs = even.ranges()
            raw = _Raw16(raw_path, w, h, even)
            device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
            final, moved = self.encode(raw, lows, highs, got, (h, w), info, path, base, device)
            self.made.append({"source": path, "map": final, "set_aside": moved or ""})
            took = time.monotonic() - t0
            self.timings.append((got, took, info.width, info.height))
            logger.info("%s: depth map saved to %s in %.1f s (%.2f fps)%s.", name, final, took, got / max(took, 1e-6),
                        f"; the map it replaced is in {os.path.dirname(moved)}" if moved else "")
            return True
        except Stopped:
            self._end_worker()
            logger.info("Stopped during %s; its map was not written.", name)
            return None
        except Exception as e:
            self._end_worker()              # the next clip gets a fresh one
            if isinstance(e, ClipFailed):
                logger.error("H3 failed on %s: %s", name, e)
                self.outcome.hint = e.hint or self.outcome.hint
            else:
                logger.exception("H3 failed on %s", name)
            return False
        finally:
            if raw is not None:
                raw.close()
            if raw_path:
                # the worker's own part files too: ended mid-clip, it can't remove them
                for f in glob.glob(glob.escape(raw_path[:-4]) + "*"):
                    try:
                        os.remove(f)
                    except OSError:
                        logger.warning("Could not remove %s", f)
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    def _even(self, raw: str, clip: str, name: str, n: int, w: int, h: int, joins: List[int]) -> J.Even:
        """One reading of the finished depth: each frame's range, and the correction for the step where two windows meet. A
        clip it can't be worked out for keeps its depth as drawn."""
        def read(joins):
            step = "joins" if joins else "check"
            tick = self.ticker(n, step, name)

            def progress(frame):
                tick(frame)
                self._step_eta(step, frame, n)
            return J.even_out(raw, clip, n, w, h, joins, progress, self.stop_now.is_set)

        t0 = time.monotonic()
        try:
            even = read(joins)
        except J.Halted:
            raise Stopped()
        except Exception:
            if not joins:
                raise
            logger.warning("%s: the depth where H3's windows meet (frames %s) could not be evened out.", name, joins, exc_info=True)
            try:
                even = read([])
            except J.Halted:
                raise Stopped()
        if even.steps:
            logger.info("%s: evened out the depth where H3's windows meet, frame %s (%.1f s).", name,
                        ", ".join(str(j) for j in joins if j not in even.missed), time.monotonic() - t0)
        if even.missed:
            logger.info("%s: left as it is at frame %s: too much changes there to tell.", name, ", ".join(map(str, even.missed)))
        return even

    def _step_eta(self, step: str, done: int, total: int) -> None:
        self.eta.step(step, done, total)
        self._tell_eta()

    def _learn(self, res: Dict[str, Any]) -> None:
        from studio import settings_store
        try:
            two = float((res.get("timing") or {}).get("up2x_s") or 0)
            settings_store.save(E.OWNER, self.eta.learn(float(res["seconds"]) - two, two))
        except Exception:
            logger.debug("The clip's speed could not be kept", exc_info=True)

    def _depth(self, clip: str, out: str, name: str, n: int, depth: str = "") -> Dict[str, Any]:
        """The clip through the worker; its "done" event. `depth`: its 1x map, for the 2x step alone."""
        phase = "2x" if depth else "depth"
        tick = self.ticker(n, phase, name)
        at = shown = 0                                  # frames written; the bar, with the running window's share
        self.worker.send(clip, out, n, depth)          # n: the counted frames, Process Length included
        while True:
            ev = self.worker.next(self.stop_now, self._tell_eta)
            kind = ev.get("event")
            if kind == "progress":
                if ev.get("stage", "depth") != phase:
                    phase = ev["stage"]
                    tick = self.ticker(max(1, int(ev["total"])), phase, name)
                    tick.t0 -= float(ev.get("elapsed_s") or 0)      # its first word comes some frames in
                at = int(ev["done"])
                shown = max(shown, at) if phase == "depth" else at      # a window can write fewer than its share said
                tick(shown)
                if phase == "2x":
                    self.eta.pass2x(int(ev["done"]), int(ev["total"]))
                else:
                    self.eta.window(int(ev.get("window") or 0), int(ev["done"]), float(ev.get("elapsed_s") or 0))
                self._tell_eta(phase == "depth")
            elif kind == "part" and phase == "depth":       # the running window's layers (layers.py)
                end = E.written(int(ev["window"]), int(ev["windows"]), n, int(self.opts["window"]),
                                int(S.CONTEXTS[self.opts["context"]]), int(self.opts["handover"]), float(ev.get("packed") or 1))
                shown = max(shown, min(n - 1, at + int(max(0, end - at) * float(ev["share"]))))
                tick(shown)
                self._tell_eta()
            elif kind == "failed":
                logger.error("H3's last lines:\n%s", "\n".join(self.worker.tail))
                raise ClipFailed(ev.get("text") or "no reason given", OOM_HINT if ev.get("oom") else "")
            elif kind == "done":
                return ev
