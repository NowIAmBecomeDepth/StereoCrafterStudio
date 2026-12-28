"""reverse.py -- Inpainting V2's Inpaint Direction: Reverse (user, 2026-11-28).

V2 carries each chunk's fill into the next, so what it invents early sticks for the rest of the clip.
On peterdonttellharry00162197 the monument behind Toby only comes into view late; inpainted forward,
the early chunks invented a top that didn't match once it showed. Run from the last frame to the
first, the chunks start where the most is visible and carry that back.

run_inpaint keeps its own frame order (its "logical" frames, 0 = the clip's last frame when reversed);
only the edges change:

* ``read_frames`` -- a chunk's frames read forward from the file (one seek, as before) and flipped, not
  read frame by frame backwards;
* ``ReverseSpool`` -- the output: what run_inpaint emits goes to a raw file beside it (exact, nothing
  encoded twice), and close() hands it to the real writer last frame first, so the output plays forward.
  Stop or an error removes the spool and leaves any previous output as it was.

Per clip (user, 2026-11-28: "so i could have 2 reversed and the rest normal"): the clips marked in the clip
list's right-click menu (settings "reverse_clips", by clip name, so a mark outlives Move to Finished and a
re-splat) go in reverse whatever Direction says; Direction: Reverse sends every clip.

No Qt, no Tk.
"""

from __future__ import annotations

import os
import re

import numpy as np

#: The page's choices; the first is the default.
DIRECTIONS = ("Forward", "Reverse")

#: Frames handed to the real writer at a time when the spool is turned back (~70 MB at 1184x640).
BLOCK = 32


def is_reverse(value) -> bool:
    return str(value or "").strip().lower() == "reverse"


def clip_key(path) -> str:
    """A splat's clip name, as the per-clip marks keep it: peterdonttellharry00162197_1184_splatted2.mp4 ->
    peterdonttellharry00162197 (any size, any splat kind); lower case."""
    stem = os.path.splitext(os.path.basename(str(path or "")))[0]
    stem = re.sub(r"(_\d+)?_(splatted\w*|splatting_results)$", "", stem, flags=re.IGNORECASE)
    return stem.lower()


def marked(values) -> list:
    return [str(k).lower() for k in ((values or {}).get("reverse_clips") or []) if str(k).strip()]


def clip_reversed(path, values) -> bool:
    """Whether this clip goes in reverse: marked itself, or Direction: Reverse for every clip."""
    return is_reverse((values or {}).get("inpaint_direction")) or clip_key(path) in marked(values)


def with_marks(values, paths, on) -> list:
    """The marks with these clips marked (on) or not, sorted; the others' kept."""
    keys = set(marked(values))
    for p in paths or []:
        (keys.add if on else keys.discard)(clip_key(p))
    keys.discard("")
    return sorted(keys)


def read_frames(video_reader, frame_indices, total_frames, reverse):
    """The chunk's frames as a [T, H, W, 3] uint8 torch tensor, in run_inpaint's order. Reversed, frame
    i is the file's frame total_frames - 1 - i: the file's frames are read in their own order (each once)
    and put in the chunk's."""
    import torch
    if not reverse:
        return torch.from_numpy(video_reader.get_batch(list(frame_indices)).asnumpy())
    wanted = [total_frames - 1 - int(i) for i in frame_indices]
    unique = sorted(set(wanted))
    batch = video_reader.get_batch(unique).asnumpy()
    where = {f: k for k, f in enumerate(unique)}
    return torch.from_numpy(np.ascontiguousarray(batch[[where[f] for f in wanted]]))


def spool_path(output_path) -> str:
    return str(output_path) + ".reverse.raw"


class ReverseSpool:
    """A StreamingVideoWriter's append/close/abort over a raw spool: frames arrive last-to-first, and
    close() writes them to ``writer_cls(output_path, fps, width, height)`` first-to-last."""

    def __init__(self, writer_cls, output_path, fps, width, height):
        self.writer_cls, self.output_path, self.fps = writer_cls, output_path, fps
        self.width, self.height = int(width), int(height)
        self.path = spool_path(output_path)
        self.count = 0
        self.shape = None
        self._file = open(self.path, "wb")

    def append(self, frames):
        frames = np.ascontiguousarray(frames, dtype=np.uint8)
        if frames.ndim != 4 or frames.shape[0] == 0:
            return
        if self.shape is None:
            self.shape = frames.shape[1:]
        elif frames.shape[1:] != self.shape:
            raise ValueError(f"Reverse: a block of {frames.shape[1:]} frames after {self.shape} ones")
        self._file.write(frames.tobytes())
        self.count += frames.shape[0]

    def close(self):
        self._file.close()
        writer = self.writer_cls(self.output_path, self.fps, self.width, self.height)
        try:
            if self.count:
                spool = np.memmap(self.path, dtype=np.uint8, mode="r", shape=(self.count, *self.shape))
                for end in range(self.count, 0, -BLOCK):
                    writer.append(np.ascontiguousarray(spool[max(0, end - BLOCK):end][::-1]))
                del spool
        except BaseException:
            writer.abort()
            self._remove()
            raise
        try:
            return writer.close()
        finally:
            self._remove()

    def abort(self):
        try:
            self._file.close()
        finally:
            self._remove()

    def _remove(self):
        try:
            os.remove(self.path)
        except OSError:
            pass
