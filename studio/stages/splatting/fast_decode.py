"""fast_decode.py -- the preview's frames without an ffmpeg per frame.

v1 decodes each preview frame with a fresh ffmpeg process: the 10-bit depth
through ``-ss <t> -frames:v 1`` (video_previewer._read_depth_frame_ffmpeg),
and -- with "ffmpeg" (strict decode) ticked -- the source through
``select='eq(n,idx)'`` (FFmpegRGBSingleFrameReader), which decodes the clip
from its first frame every time. At 1080p the depth alone is ~0.14 s a frame.

Here one ffmpeg stays open per stream and runs forward:

* the same frame, bit for bit, as v1 asks for it: the depth stream starts
  with v1's own ``-ss`` seek and filter, the source stream with v1's own
  filter chain behind ``select='gte(n,idx)'`` -- so frame k after the start
  is the frame v1's per-frame decode of idx+k returns (constant frame rate,
  which is what the pipeline writes; the preview tests check it);
* a read-ahead thread keeps up to AHEAD frames decoded, so stepping and
  playback find the next frame waiting;
* a jump backward, or far forward, restarts the process at the new frame.

``FrameCache`` is the decoded-frame cache the preview keeps per clip:
changing a slider re-renders the same frame without decoding it again.

``render_reader`` (user, 2026-12-12: "make the preview read and show 10 bit like the
render", "for merging too"): a colour clip above 8 bits -- in Merging every colour clip --
is read by the renders' own reader (video_io.FFmpegRGBPipeReader, as open_rgb_reader /
read_video_frames high_bit_source open it): 16 bits as float16 on the 0..255 scale, the
render's level and its YUV conversion, where Decord gave 8-bit RGB ~1.5 levels darker.
"""

from __future__ import annotations

import logging
import queue
import subprocess
import threading
from collections import OrderedDict
from typing import Callable, List, Optional

import numpy as np

from core.common.frame_pipe import popen_frames
from core.common.video_io import FFmpegRGBPipeReader, _pix_fmt_bits, get_video_stream_info

logger = logging.getLogger("splatting.v2.preview")

#: Frames decoded ahead of the one asked for.
AHEAD = 8
#: A jump forward by up to this many frames reads through instead of restarting.
READ_THROUGH = 48

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class FFmpegStream:
    """One ffmpeg decoding forward from a start frame, with read-ahead.

    ``build_cmd(start)`` returns the command whose FIRST output frame is
    frame ``start``; every frame is ``frame_bytes`` of raw video.
    """

    def __init__(self, build_cmd: Callable[[int], List[str]], frame_bytes: int, total: int = -1):
        self._build_cmd = build_cmd
        self.timed_out = False        # the last read() ran out of time (rather than failing)
        self.seek_fps = 0.0           # rgb_stream: seek with -ss at this rate (0: decode from frame 0)
        self._frame_bytes = int(frame_bytes)
        self._total = int(total)
        self._cv = threading.Condition()
        self._proc: Optional[subprocess.Popen] = None
        self._gen = 0                 # bumped on every restart / close
        self._next = 0                # the frame the process produces next
        self._ahead: "OrderedDict[int, bytes]" = OrderedDict()
        self._failed = False          # the current process ended early
        self._thread: Optional[threading.Thread] = None
        self._closed = False

    # ---- public ------------------------------------------------------------

    def read(self, idx: int, timeout: float = 30.0) -> Optional[bytes]:
        idx = int(idx)
        with self._cv:
            self.timed_out = False
            if self._closed:
                return None
            if self._total > 0 and idx >= self._total:
                return None          # past the end: not an ffmpeg run over the whole clip to learn it
            if idx in self._ahead:
                return self._take(idx)
            behind = self._proc is None or idx < self._next or idx > self._next + READ_THROUGH
            if behind or self._failed:
                self._restart(idx)
            self._want = idx
            self._cv.notify_all()
            gen = self._gen
            ok = self._cv.wait_for(lambda: idx in self._ahead or self._failed or self._gen != gen, timeout)
            if idx in self._ahead:
                return self._take(idx)
            if not ok:
                self.timed_out = True
                logger.warning("Preview decode timed out at frame %d", idx)
            return None

    def close(self) -> None:
        with self._cv:
            self._closed = True
            self._stop_proc()
            self._ahead.clear()
            self._cv.notify_all()

    # ---- inside -------------------------------------------------------------

    def _take(self, idx: int) -> bytes:
        data = self._ahead.pop(idx)
        for k in [k for k in self._ahead if k < idx]:
            del self._ahead[k]
        self._want = idx + 1
        self._cv.notify_all()        # room for the read-ahead
        return data

    def _stop_proc(self) -> None:
        self._gen += 1
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                if proc.stdout:
                    proc.stdout.close()
            except Exception:
                pass

    def _restart(self, start: int) -> None:
        self._stop_proc()
        self._ahead.clear()
        self._failed = False
        self._next = start
        self._want = start
        # a 1 MB pipe: twice the 4 KB default's throughput
        self._proc = popen_frames(self._build_cmd(start), stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._pump, name="preview-decode", daemon=True)
            self._thread.start()

    def _pump(self) -> None:
        while True:
            with self._cv:
                # Wait until there is a live process and room ahead of the reader.
                self._cv.wait_for(lambda: self._closed or (
                    self._proc is not None and not self._failed
                    and self._next <= getattr(self, "_want", self._next) + AHEAD))
                if self._closed:
                    return
                proc, gen, frame = self._proc, self._gen, self._next
            data = self._read_exact(proc, self._frame_bytes)
            with self._cv:
                if gen != self._gen:
                    continue                      # restarted meanwhile: drop it
                if data is None:
                    self._failed = True
                else:
                    self._ahead[frame] = data
                    self._next = frame + 1
                self._cv.notify_all()

    @staticmethod
    def _read_exact(proc, n: int) -> Optional[bytes]:
        try:
            buf = bytearray()
            while len(buf) < n:
                chunk = proc.stdout.read(n - len(buf))
                if not chunk:
                    return None
                buf += chunk
            return bytes(buf)
        except Exception:
            return None


# ---- the two streams the preview uses ---------------------------------------


def depth_stream(path: str, width: int, height: int, fps: float, vf: str, total: int = -1) -> FFmpegStream:
    """v1 _read_depth_frame_ffmpeg's decode, kept open: its seek, its filter."""
    def cmd(start: int) -> List[str]:
        t = (float(start) / fps) if fps and fps > 0 else 0.0
        return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{t:.6f}", "-i", path,
                "-an", "-sn", "-dn", "-vf", vf, "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1"]
    return FFmpegStream(cmd, int(width) * int(height) * 2, total)


def rgb_stream(path: str, width: int, height: int, in_range: str, in_matrix: str, strict: bool = True,
               total: int = -1) -> FFmpegStream:
    """FFmpegRGBSingleFrameReader's decode, kept open: its scale/format chain
    behind a select that starts the output at the frame asked for."""
    def cmd(start: int) -> List[str]:
        if strict:
            chain = (f"scale={width}:{height}:flags=bicubic:in_range={in_range}:out_range={in_range}:"
                     f"in_color_matrix={in_matrix}:out_color_matrix={in_matrix},format=rgb24")
        else:
            chain = f"scale={width}:{height}:flags=bicubic,format=rgb24"
        fps = float(stream.seek_fps or 0.0)
        if start > 0 and fps > 0:
            # a seek, half a frame early, so the first frame out is `start` (as depth_stream);
            # `select` alone decoded the clip from frame 0 on every far jump, and a long clip
            # outran the 30 s wait twice over (bug sweep 2026-10-09, A6)
            seek, vf = ["-ss", f"{max(0.0, (start - 0.5) / fps):.6f}"], chain
        else:
            seek, vf = [], f"select='gte(n\\,{int(start)})',{chain}"
        return ["ffmpeg", "-v", "error", "-nostdin", *seek, "-i", path, "-an", "-sn", "-dn", "-vf", vf,
                "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    stream = FFmpegStream(cmd, int(width) * int(height) * 3, total)
    return stream


def render_reader(path: str, reader, every_clip: bool = False):
    """The preview's colour reader for `path`, read as the render reads it: a clip above 8 bits
    (with ``every_clip``, every clip -- Merging's render reads all its colour through FFmpeg)
    becomes a PreviewPipeReader over the Decord `reader`; anything else, or a clip ffprobe
    can't read, comes back as it was."""
    try:
        info = get_video_stream_info(path) or {}
        bits = _pix_fmt_bits(str(info.get("pix_fmt") or ""))
        if bits <= 8 and not every_clip:
            return reader
        w, h = int(info.get("width") or 0), int(info.get("height") or 0)
        if w <= 0 or h <= 0:
            return reader
        cr = str(info.get("color_range") or "").lower()
        cs = str(info.get("color_space") or "").lower()
        in_range = "pc" if ("full" in cr or cr == "pc") else "tv"           # open_rgb_reader's
        in_matrix = ("bt2020" if "2020" in cs else
                     ("bt601" if ("601" in cs or "170m" in cs or "470bg" in cs) else "bt709"))
        return PreviewPipeReader(reader, path, w, h, float(reader.get_avg_fps() or 0.0), len(reader),
                                 in_range=in_range, in_matrix=in_matrix, bit16=bits > 8, yuv_src=info)
    except Exception:
        logger.debug("Preview: the render's reader not opened for %s", path, exc_info=True)
        return reader


class _AheadPipe:
    """A decode pipe read ahead by whole frames on a thread of its own (as FFmpegStream does): the
    next frames' bytes are waiting while this one converts. At 4K 10-bit the pipe and the
    conversion take ~24 ms each a frame; in turn they took 48 (2026-12-12)."""

    def __init__(self, pipe, frame_bytes: int, ahead: int = AHEAD):
        self._pipe, self._n = pipe, int(frame_bytes)
        self._q: "queue.Queue[bytearray]" = queue.Queue(maxsize=max(1, ahead))
        self._closed = self._eof = False
        threading.Thread(target=self._pump, name="preview-pipe-ahead", daemon=True).start()

    def _pump(self) -> None:
        while not self._closed:
            buf = bytearray(self._n)
            mv, got = memoryview(buf), 0
            try:
                while got < self._n:
                    k = self._pipe.readinto(mv[got:])
                    if not k:
                        break
                    got += k
            except Exception:
                got = 0
            del mv
            if got < self._n:
                del buf[got:]                    # the short read the reader sees as EOF
            while not self._closed:
                try:
                    self._q.put(buf, timeout=0.2)
                    break
                except queue.Full:
                    continue
            if got < self._n:
                return

    def _get(self) -> bytearray:
        if self._eof:
            return bytearray()
        while True:
            try:
                data = self._q.get(timeout=0.5)
                break
            except queue.Empty:
                if self._closed:
                    return bytearray()
        if len(data) < self._n:
            self._eof = True
        return data

    def read(self, n: int = -1) -> bytes:
        return bytes(self._get())

    def readinto(self, buf) -> int:
        data = self._get()
        buf[:len(data)] = data
        return len(data)

    def close(self) -> None:
        self._closed = True
        try:
            self._pipe.close()
        except Exception:
            pass


class PreviewPipeReader(FFmpegRGBPipeReader):
    """The render's reader (same decode, same conversion, same frames), for the preview's
    random access: a seek half a frame early for any depth (the 8-bit render seek lands on
    n + 1 when the time rounds up), the next frames read ahead (_AheadPipe), a far jump
    forward restarts rather than decoding through, and past the end -- or a read that
    fails -- the Decord reader answers."""

    def __init__(self, decord_reader, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._decord = decord_reader
        # no NVDEC: its start-up came with every seek (a 4K jump 1.7 s -> 2.7 s), and the CPU
        # decode kept up with it a frame (4K 10-bit HEVC: 30 ms vs 33). Same frames either way.
        self._nvdec = False

    def _build_cmd(self, start_frame: int = 0):
        args = super()._build_cmd(start_frame)
        if start_frame and self.fps and "-ss" in args:
            args[args.index("-ss") + 1] = f"{max(0.0, (start_frame - 0.5) / self.fps):.6f}"
        return args

    def _ensure_process(self, start_frame: int):
        fresh = self._proc is None
        super()._ensure_process(start_frame)
        if fresh and self._proc is not None and self._proc.stdout is not None:
            self._proc.stdout = _AheadPipe(self._proc.stdout, self._frame_size)

    def get_batch(self, indices):
        indices = [int(i) for i in indices]
        if indices and 0 < len(self) <= max(indices):
            return self._decord.get_batch(indices)          # past the end: decord says what is there
        if indices and self._proc is not None and min(indices) > self._next_frame + READ_THROUGH:
            self._restart(start_frame=min(indices))
        try:
            return super().get_batch(indices)
        except Exception:
            logger.warning("Preview: FFmpeg read failed at %s; Decord's 8-bit frame shown", indices,
                           exc_info=True)
            return self._decord.get_batch(indices)


class _Batch:
    """What decord's get_batch returns, as far as the preview uses it."""

    def __init__(self, arr: np.ndarray):
        self._arr = arr

    def asnumpy(self) -> np.ndarray:
        return self._arr


class StreamRGBReader:
    """Drop-in for FFmpegRGBSingleFrameReader over an FFmpegStream."""

    def __init__(self, original, stream_factory):
        self._orig = original
        self.width, self.height = int(original.width), int(original.height)
        try:
            self._fps = float(original.get_avg_fps() or 0.0)
        except Exception:
            self._fps = 0.0
        self._strict = stream_factory(True)
        self._strict.seek_fps = self._fps
        self._fallback_factory = stream_factory
        self._stream = self._strict

    def __len__(self):
        return len(self._orig)

    def get_avg_fps(self):
        return self._orig.get_avg_fps()

    def get_batch(self, indices):
        frames = np.empty((len(indices), self.height, self.width, 3), dtype=np.uint8)
        n = len(self)
        for j, idx in enumerate(indices):
            if 0 < n <= int(idx):
                return self._orig.get_batch(indices)      # past the end: decord says what is there
            data = self._stream.read(int(idx))
            if data is None and self._stream is self._strict and not self._strict.timed_out:
                # v1 falls back to plain scale when the strict params fail -- fail, not run
                # slow: a timeout made the plain chain (and its colour) stick for the clip
                self._stream = self._fallback_factory(False)
                self._stream.seek_fps = self._fps
                data = self._stream.read(int(idx))
            if data is None:
                return self._orig.get_batch(indices)      # v1's own path, for this read
            frames[j] = np.frombuffer(data, dtype=np.uint8).reshape(self.height, self.width, 3)
        return _Batch(frames)

    def close(self):
        for s in {id(self._strict): self._strict, id(self._stream): self._stream}.values():
            s.close()

    def __getattr__(self, name):
        return getattr(self._orig, name)


class FrameCache:
    """Decoded frames by (source key, frame), newest kept (LRU by bytes)."""

    def __init__(self, max_bytes: int = 768 * 1024 * 1024):
        self._max = int(max_bytes)
        self._items: "OrderedDict[tuple, np.ndarray]" = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    def get(self, key) -> Optional[np.ndarray]:
        with self._lock:
            arr = self._items.get(key)
            if arr is not None:
                self._items.move_to_end(key)
            return arr

    def put(self, key, arr: np.ndarray) -> None:
        with self._lock:
            old = self._items.pop(key, None)
            if old is not None:
                self._bytes -= old.nbytes
            self._items[key] = arr
            self._bytes += arr.nbytes
            while self._bytes > self._max and len(self._items) > 1:
                _k, dropped = self._items.popitem(last=False)
                self._bytes -= dropped.nbytes

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._bytes = 0


class CachedReader:
    """A decord (or stream) reader whose single-frame reads are cached."""

    def __init__(self, reader, key: str, cache: FrameCache):
        self._reader = reader
        self._key = key
        self._cache = cache

    def __len__(self):
        return len(self._reader)

    def __getitem__(self, i):
        return self._reader[i]

    def get_avg_fps(self):
        return self._reader.get_avg_fps()

    def get_batch(self, indices):
        indices = list(indices)
        if len(indices) == 1:
            k = (self._key, int(indices[0]))
            arr = self._cache.get(k)
            if arr is None:
                arr = self._reader.get_batch(indices).asnumpy()
                self._cache.put(k, arr)
            return _Batch(arr)
        return self._reader.get_batch(indices)

    def close(self):
        close = getattr(self._reader, "close", None)
        if close is not None:
            close()

    def __getattr__(self, name):
        return getattr(self._reader, name)
