"""fill_reach.py -- Fill Reach: chosen holes' masks reach further on their background side (user, 2026-11-23).

A hole beside a soft, out-of-focus edge (Aunt May's head, deliverus00130927) opens just inside that edge's blur:
the real wall beside the hole still carries the blur's dark falloff, and the inpainter matches its fill to it -- a
dark stripe down the side of the head. Dilate X 20 moved the hole clear of the blur but warped the picture by the
Goblin; Hole Shift moves a fixed outline that her moving head slides out of.

Here the splat's hole MASK grows instead, only where chosen, so the inpainter repaints that strip of blurred wall
too. The picture and the depth are untouched.

ONLY THE SPLAT THE INPAINTER READS GROWS (user, 2026-11-24: "i want merging to not use fill reach holes"; the
decision is in core/splatting/batch_processing, not here -- apply() grows whatever mask it is given): with a
low-res splat made too, the hi-res one, Merging's mask, keeps the original holes, so the merge takes the inpaint
only there and whatever the inpainter draws in the grown band (a hallucinated strand pushed outward) is covered
by the real picture. A hi-res splat made alone is the one inpainted, so it takes the reach.

What grows is chosen with boxes: every hole pixel inside a box spreads `px` pixels toward the hole's background
side (a right eye's holes: right; a dual-eye left eye's: left), and the spread stays inside the box widened by
that reach. Nothing outside a box changes. Boxes are in the frame's own 0..1 coordinates and `px` is in pixels
at 1920 wide, scaled with the width (the low-res splat grows by the same share of its width).

Boxes stay where they're set: with keyframes off, one set holds for the whole clip. With keyframes on, each
keyframe holds its boxes; a "dynamic" keyframe glides every box it shares with the keyframe before it (same id)
-- place and reach -- across the frames between, a "static" one jumps there on its frame, as Splatting's own
keyframes do (core/common/keyframes). The preview and the render read the same values_at().

The spread is ROUNDED (user, 2026-11-23) -- pushed straight sideways, a hole edge ragged from row to row left
flat-topped steps in the mask, and the merge showed a short horizontal seam along each -- and SMOOTH (user,
2026-12-09, MJLovesPeter00134712: "the edges are heavily aliased and blocky, where the rest of the holes are smooth
and stable"): each row's distance from its hole is blurred down the rows (a third of `px` either way) so the reach
ends in one smooth curve, its last pixel in between like the warp's own hole edges, and blended with the frames
either side so the edge doesn't shimmer -- in the render across its batches too (FillReach.start_carry).

Three kinds of box:
  "reach" -- the holes inside it reach `px` further, the spread kept inside the box widened by the reach;
  "depth" -- picks holes by what made them (user, 2026-11-23: "can the entire hole be automatically selected"): a
     right eye's hole opens just right of the foreground that covered it, so each hole pixel's occluder is the
     nearest real pixel to its left, and its depth is read off the warp (core depth + the disparity it was moved
     by). Every hole whose occluder is within `tol` of `depth` reaches `px` further -- every part of one head's
     hole, frame by frame, and nothing at other depths. The box only limits where it looks (the whole frame by
     default). A splat's holes all join up across the frame, so tracing "the hole" by its outline can't do this;
  "block" -- no reach may enter it (user: "an anti spread zone"); the original holes inside it stay;
  "subject" -- one person or thing, tracked through the clip by SAM 3 (user, 2026-11-25: "track a person so only
     their hole is ever highlighted throughout the whole clip"): every hole whose occluder -- the nearest real pixel
     on its foreground side, as for "depth" -- is that subject reaches `px` further, on every frame they're in, and
     nothing else does. The test is the subject's mask, sent through the same warp: a warped pixel is the subject's
     where the nearest thing landing there is a masked source pixel, so a nearer thing passing in front isn't. Its
     clicks (`points`, on frame `pframe`, in the source frame's 0..1) are kept so it can be tracked again; the
     tracked masks live beside the sidecar (subjects_path), not in it.

A "reach" box can keep the things behind out too (user, 2026-11-24: "a depth tolerance dial for the box setting
too so i can keep out the things behind"): with `front` > 0, only its holes whose occluder is no more than `front`
behind the box's MAIN subject -- the depth that makes most of its hole -- reach, and anything nearer; read frame by
frame, so it follows a head that comes and goes. 0 = off, every hole in the box (as before). Counted first from the
frontmost occluder, a small thing nearer than the head (school powers00031873: something dark at MJ's elbow) took
the reference, and the lowest setting dropped her whole hole -- "too sensitive".

Sidecar key "fill_reach"; absent when there are no boxes, so untouched clips gain nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

SIDECAR_KEY = "fill_reach"
#: px are given at this width and scaled with the frame's
AT_WIDTH = 1920
MAX_PX = 120.0
DEFAULT_PX = 12.0
KINDS = ("static", "dynamic")
#: what a box does (see the module's notes)
BOX_KINDS = ("reach", "depth", "block", "subject")
DEFAULT_TOL = 0.06
#: a reach box's "front" tolerance counts from its main subject: the peak of its holes' occluder depths, binned
#: this fine (and smoothed over the bins either side)
MAIN_BIN = 0.02
def main_depth(values) -> float:
    """The occluder depth that makes most of a box's hole: the peak of a histogram of `values` (numpy, 0..1),
    refined to the median of the values within a bin of it. Only the nearer two thirds of the values' range are
    candidates (user, 2026-11-24: "it will always need to be foreground/midground, we dont need it to detect
    background things")."""
    v = np.asarray(values, np.float32).ravel()
    if v.size:
        lo, hi = float(v.min()), float(v.max())
        v = v[v >= lo + (hi - lo) / 3.0]
    n = int(round(1.0 / MAIN_BIN))
    hist = np.histogram(v, bins=n, range=(0.0, 1.0))[0].astype(np.float32)
    hist = np.convolve(hist, np.array([1.0, 2.0, 1.0], np.float32), mode="same")
    peak = (int(np.argmax(hist)) + 0.5) * MAIN_BIN
    near = v[np.abs(v - peak) <= MAIN_BIN]
    return float(np.median(near)) if near.size else peak
#: the rounded spread's height either way, as a share of its reach: now the blur down the rows (_smooth_k)
ROUND = 0.35
#: ...at most this many rows either way (the binomial stays exact in float32, and a big reach can't smear a hole's
#: band over its neighbours')
SMOOTH_MAX = 8
#: the grown edge across the frames (user, 2026-12-09: "smooth and stable"): each frame's reach field blended with
#: its neighbours', 1-2-1 -- a head moving steadily keeps its place (the blend of before and after is now)
TIME_WEIGHTS = (1.0, 2.0, 1.0)
#: ...moving its edge this far at most (px at 1920): the blend evens out a few px of shimmer, but a hole that jumps
#: further in a frame (a fast move, a keyframe's jump) keeps its own reach, not half of it
TIME_MAX_PX = 6.0
#: a depth pick reads the occluder this far INTO it (px at 1920), its nearest depth there: right at a soft,
#: out-of-focus edge the depth map is blurred too -- deliverus00130927's head edge read anything from 0 to 1
#: (median 0.57), so a pick took a slice of her hole and bits of the Goblin's (user's clip, 2026-11-24)
INSIDE_PX = 12


def _clamp01(v: float) -> float:
    return float(min(1.0, max(0.0, v)))


@dataclass
class Box:
    """A box in 0..1 of the frame (x, y its top-left corner), its reach in px at 1920 wide, and what it does:
    "reach" (the holes in it), "depth" (holes whose occluder is within tol of depth, looked for inside it), "block"
    (no reach enters it)."""
    id: int
    x: float
    y: float
    w: float
    h: float
    px: float = DEFAULT_PX
    kind: str = "reach"
    depth: float = 0.5
    tol: float = DEFAULT_TOL
    front: float = 0.0
    #: a "subject" box's clicks: (x, y, label) in the source frame's 0..1, label 1 = the subject, 0 = not it
    points: tuple = ()
    #: ...and the frame they were made on
    pframe: int = 0

    def clean(self) -> "Box":
        w = min(1.0, max(0.002, float(self.w)))
        h = min(1.0, max(0.002, float(self.h)))
        kind = self.kind if self.kind in BOX_KINDS else "reach"
        pts = tuple((_clamp01(float(p[0])), _clamp01(float(p[1])), 1 if int(p[2]) else 0)
                    for p in (self.points or ()) if len(p) >= 3) if kind == "subject" else ()
        return Box(int(self.id), min(1.0 - w, _clamp01(self.x)), min(1.0 - h, _clamp01(self.y)), w, h,
                   float(min(MAX_PX, max(0.0, float(self.px)))), kind, _clamp01(self.depth),
                   float(min(0.5, max(0.002, float(self.tol)))),
                   float(min(0.5, max(0.0, float(self.front)))) if kind == "reach" else 0.0,
                   pts, max(0, int(self.pframe or 0)) if kind == "subject" else 0)

    def to_dict(self) -> Dict[str, Any]:
        d = {"id": self.id, "x": round(self.x, 5), "y": round(self.y, 5), "w": round(self.w, 5),
             "h": round(self.h, 5), "px": round(self.px, 2)}
        if self.kind != "reach":
            d["kind"] = self.kind
        if self.kind == "depth":
            d["depth"], d["tol"] = round(self.depth, 5), round(self.tol, 5)
        if self.kind == "reach" and self.front > 0:
            d["front"] = round(self.front, 5)
        if self.kind == "subject":
            d["points"] = [[round(float(x), 5), round(float(y), 5), int(l)] for x, y, l in self.points]
            d["pframe"] = int(self.pframe)
        return d

    def contains(self, nx: float, ny: float) -> bool:
        return self.x <= nx <= self.x + self.w and self.y <= ny <= self.y + self.h


@dataclass
class Keyframe:
    frame: int
    kind: str = "static"
    boxes: List[Box] = field(default_factory=list)


@dataclass
class FillReach:
    keyframes: List[Keyframe] = field(default_factory=list)
    keyed: bool = False
    #: the subject boxes' tracked masks (SubjectMasks), attached by whoever knows the sidecar -- never saved in it
    subjects: Any = field(default=None, compare=False, repr=False)
    #: the render's last frame of reach, per eye, for the next batch's first frame to blend with (start_carry);
    #: None -- the preview, which jumps about -- blends only inside what it is handed
    carry: Any = field(default=None, compare=False, repr=False)

    def start_carry(self) -> "FillReach":
        """Have apply() hand each batch's last frame of reach on to the next batch (the render, batch after batch of
        one clip): the edge then moves on smoothly across a batch's end, not just inside it."""
        self.carry = {}
        return self

    # ---- reading -------------------------------------------------------------------------------

    def is_empty(self) -> bool:
        return not any(kf.boxes for kf in self.keyframes)

    def needs_depth(self) -> bool:
        """A depth pick somewhere: the caller has to hand apply() the depth and the disparity."""
        return any(b.kind in ("depth", "subject") or (b.kind == "reach" and b.front > 0)
                   for kf in self.keyframes for b in kf.boxes)

    def attach_subjects(self, path: Optional[str]) -> "FillReach":
        """The subject boxes' masks from `path` (subjects_path of the sidecar), read when first asked for."""
        self.subjects = SubjectMasks(path) if path else None
        return self

    def sorted_keys(self) -> List[Keyframe]:
        return sorted(self.keyframes, key=lambda k: k.frame)

    def keyframe_on(self, frame: int) -> Optional[Keyframe]:
        """The keyframe exactly on `frame` (keyed), else None; not keyed: the one set."""
        if not self.keyed:
            return self.sorted_keys()[0] if self.keyframes else None
        return next((k for k in self.keyframes if k.frame == int(frame)), None)

    def boxes_at(self, frame: int) -> List[Box]:
        """The boxes in force on `frame`: held from the keyframe at or before it, glided toward the next when
        that one is dynamic; before the first keyframe, the first's."""
        keys = self.sorted_keys()
        if not keys:
            return []
        if not self.keyed:
            return [b for b in keys[0].boxes]
        frame = int(frame)
        prev = None
        for k in keys:
            if k.frame <= frame:
                prev = k
        if prev is None:
            return [b for b in keys[0].boxes]
        nxt = next((k for k in keys if k.frame > frame), None)
        if nxt is None or nxt.kind != "dynamic" or nxt.frame == prev.frame:
            return [b for b in prev.boxes]
        t = (frame - prev.frame) / float(nxt.frame - prev.frame)
        ahead = {b.id: b for b in nxt.boxes}
        out = []
        for b in prev.boxes:
            o = ahead.get(b.id)
            if o is None:
                out.append(b)                      # not in the next keyframe: holds until it, then goes
                continue
            out.append(Box(b.id, b.x + (o.x - b.x) * t, b.y + (o.y - b.y) * t, b.w + (o.w - b.w) * t,
                           b.h + (o.h - b.h) * t, b.px + (o.px - b.px) * t, b.kind,
                           b.depth + (o.depth - b.depth) * t, b.tol + (o.tol - b.tol) * t,
                           b.front + (o.front - b.front) * t, b.points, b.pframe))
        return out

    def active(self) -> bool:
        return not self.is_empty()

    # ---- editing (the window) ------------------------------------------------------------------

    def next_id(self) -> int:
        ids = [b.id for k in self.keyframes for b in k.boxes]
        return (max(ids) + 1) if ids else 1

    def ensure_keyframe(self, frame: int) -> Keyframe:
        """The keyframe to edit on `frame`: keyed, the one on that frame -- made from what is in force there
        (dynamic when the keyframe after it is, so the glide carries on); not keyed, the one set."""
        if not self.keyed:
            if not self.keyframes:
                self.keyframes.append(Keyframe(0, "static", []))
            return self.sorted_keys()[0]
        kf = self.keyframe_on(frame)
        if kf is None:
            kf = Keyframe(int(frame), "dynamic" if self.keyframes else "static",
                          [Box(**b.to_dict()).clean() for b in self.boxes_at(frame)])
            self.keyframes.append(kf)
        return kf

    def set_keyed(self, on: bool, frame: int) -> None:
        """Keyframes on: the one set becomes a keyframe on `frame`. Off: what is in force on `frame` becomes the
        whole clip's."""
        if bool(on) == self.keyed:
            return
        if on:
            boxes = self.boxes_at(frame)
            self.keyed = True
            self.keyframes = [Keyframe(int(frame), "static", boxes)] if boxes else []
        else:
            boxes = self.boxes_at(frame)
            self.keyed = False
            self.keyframes = [Keyframe(0, "static", boxes)] if boxes else []

    def delete_keyframe(self, frame: int) -> bool:
        kf = self.keyframe_on(frame) if self.keyed else None
        if kf is None:
            return False
        self.keyframes.remove(kf)
        return True

    # ---- the sidecar -----------------------------------------------------------------------------

    def to_dict(self) -> Optional[Dict[str, Any]]:
        if self.is_empty():
            return None
        return {"version": 1, "keyed": self.keyed,
                "keyframes": [{"frame": k.frame, "kind": k.kind, "boxes": [b.to_dict() for b in k.boxes]}
                              for k in self.sorted_keys()]}

    @classmethod
    def from_dict(cls, data: Any) -> "FillReach":
        out = cls()
        if not isinstance(data, dict):
            return out
        out.keyed = bool(data.get("keyed", False))
        if data.get(SUBJECTS_FILE_KEY):            # the render's copy carries the masks' file (with_subjects_file)
            out.attach_subjects(str(data[SUBJECTS_FILE_KEY]))
        for k in data.get("keyframes") or []:
            try:
                boxes = []
                for b in k.get("boxes") or []:
                    boxes.append(Box(int(b["id"]), float(b["x"]), float(b["y"]), float(b["w"]), float(b["h"]),
                                     float(b.get("px", DEFAULT_PX)), str(b.get("kind", "reach")),
                                     float(b.get("depth", 0.5)), float(b.get("tol", DEFAULT_TOL)),
                                     float(b.get("front", 0.0)),
                                     tuple(tuple(p) for p in (b.get("points") or []) if isinstance(p, (list, tuple))),
                                     int(b.get("pframe", 0) or 0)).clean())
                kind = str(k.get("kind", "static"))
                out.keyframes.append(Keyframe(int(k.get("frame", 0)), kind if kind in KINDS else "static", boxes))
            except (KeyError, TypeError, ValueError):
                continue
        return out


# ---- a subject's tracked masks ---------------------------------------------------------------------

#: where the render's copy of the sidecar key names the masks' file (never written to the sidecar itself)
SUBJECTS_FILE_KEY = "subjects_file"
#: the folder beside the sidecars that holds them, at the live level (Resume's finished/ levels don't move it)
SUBJECTS_DIR = "fill_reach"
#: the masks are kept at most this wide (the source's shape); grown this much (px at 1920) when read, so a mask
#: edge drawn just inside a soft silhouette still covers it
SUBJECT_STORE_W = 960
SUBJECT_GROW_PX = 3


def subjects_path(sidecar_path: str) -> str:
    """The masks' file for the clip whose sidecar is `sidecar_path`: <its folder above any finished/>/fill_reach/
    <sidecar stem>.subjects.npz -- the same wherever Resume has moved the sidecar."""
    import os
    d = os.path.normpath(os.path.dirname(sidecar_path))
    while os.path.basename(d).lower() == "finished" and os.path.dirname(d) != d:
        d = os.path.dirname(d)
    stem = os.path.splitext(os.path.basename(sidecar_path))[0]
    return os.path.join(d, SUBJECTS_DIR, stem + ".subjects.npz")


def with_subjects_file(data: Any, sidecar_path: Optional[str]) -> Any:
    """The sidecar's "fill_reach" value with its masks' file named in it, for the render (a copy; `data` as it
    was when there are no subject boxes or no file)."""
    import os
    if not isinstance(data, dict) or not sidecar_path:
        return data
    if not any(isinstance(b, dict) and b.get("kind") == "subject"
               for k in data.get("keyframes") or [] if isinstance(k, dict) for b in k.get("boxes") or []):
        return data
    path = subjects_path(sidecar_path)
    if not os.path.isfile(path):
        return data
    return {**data, SUBJECTS_FILE_KEY: path}


class SubjectMasks:
    """The subject boxes' masks: per box, per frame, a bit-packed mask at one stored size, read from the file the
    first time one is asked for. A frame the subject isn't in has none."""

    def __init__(self, path: Optional[str] = None):
        self.path = path
        self._loaded = path is None
        self.shape = (0, 0)
        self._boxes: Dict[int, Dict[int, np.ndarray]] = {}
        self._points: Dict[int, list] = {}
        self._cache: Dict[Any, np.ndarray] = {}

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        import json
        import os
        if not self.path or not os.path.isfile(self.path):
            return
        try:
            with np.load(self.path, allow_pickle=False) as z:
                self.shape = tuple(int(v) for v in z["shape"])
                for key in z.files:
                    if key.startswith("f") and key[1:].isdigit():
                        bid = int(key[1:])
                        frames = z[key]
                        packed = z[f"m{bid}"]
                        self._boxes[bid] = {int(f): packed[i] for i, f in enumerate(frames)}
                        if f"p{bid}" in z.files:
                            self._points[bid] = json.loads(str(z[f"p{bid}"]))
        except Exception:
            import logging
            logging.getLogger(__name__).warning("Fill Reach: the subject masks in %s can't be read", self.path,
                                                exc_info=True)
            self._boxes, self._points = {}, {}

    def boxes(self) -> List[int]:
        self._load()
        return sorted(self._boxes)

    def frames(self, box_id: int) -> List[int]:
        self._load()
        return sorted(self._boxes.get(int(box_id), {}))

    def tracked_points(self, box_id: int) -> Optional[list]:
        """The clicks the box's masks were tracked from (to tell when it needs tracking again), None if never."""
        self._load()
        return self._points.get(int(box_id))

    def raw(self, box_id: int, frame: int) -> Optional[np.ndarray]:
        """The stored mask (bool, the stored size), None where the subject isn't."""
        self._load()
        packed = self._boxes.get(int(box_id), {}).get(int(frame))
        if packed is None:
            return None
        h, w = self.shape
        return np.unpackbits(packed, count=h * w).reshape(h, w).astype(bool)

    def mask(self, box_id: int, frame: int, h: int, w: int) -> Optional[np.ndarray]:
        """The subject's mask on `frame` at (h, w) -- the source frame the warp reads -- grown SUBJECT_GROW_PX (at
        1920); None where it isn't in the frame."""
        key = (int(box_id), int(frame), int(h), int(w))
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        m = self.raw(box_id, frame)
        if m is None:
            return None
        import cv2
        if m.shape != (h, w):
            m = cv2.resize(m.astype(np.uint8), (int(w), int(h)), interpolation=cv2.INTER_NEAREST) > 0
        g = int(round(SUBJECT_GROW_PX * w / AT_WIDTH))
        if g > 0:
            m = cv2.dilate(m.astype(np.uint8), np.ones((2 * g + 1, 2 * g + 1), np.uint8)) > 0
        if len(self._cache) > 16:
            self._cache.clear()
        self._cache[key] = m
        return m


def _write_npz(path: str, data: Dict[str, Any]) -> None:
    import os
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path[: -len(".npz")] + ".tmp.npz"
    np.savez_compressed(tmp, **data)
    os.replace(tmp, path)


def _kept(old: "SubjectMasks", shape, but: int) -> Dict[str, Any]:
    """The other boxes' entries of `old`, as save_subject writes them (only those at `shape`)."""
    import json
    out: Dict[str, Any] = {}
    for bid in old.boxes():
        if bid == int(but) or tuple(old.shape) != tuple(shape):
            continue
        frames = old.frames(bid)
        n = int(shape[0]) * int(shape[1])
        out[f"f{bid}"] = np.array(frames, np.int32)
        out[f"m{bid}"] = (np.stack([old._boxes[bid][f] for f in frames]) if frames
                          else np.zeros((0, (n + 7) // 8), np.uint8))
        if old.tracked_points(bid) is not None:
            out[f"p{bid}"] = np.array(json.dumps(old.tracked_points(bid)))
    return out


def save_subject(path: str, box_id: int, masks: Dict[int, np.ndarray], points, shape=None) -> None:
    """One subject box's tracked masks (frame -> bool [h, w], all one size; `shape` when none has the subject) into
    the clip's file, the other boxes' kept (at another stored size they're dropped: they'd need tracking again).
    Written whole to a temp file, then moved into place."""
    import json
    old = SubjectMasks(path)
    old._load()
    got = [m for m in masks.values() if m is not None]
    shape = tuple(got[0].shape) if got else tuple(shape or old.shape or (1, 1))
    out: Dict[str, Any] = {"shape": np.array(shape, np.int32), **_kept(old, shape, box_id)}
    frames = sorted(f for f, m in masks.items() if m is not None and m.any())
    n = int(shape[0]) * int(shape[1])
    out[f"f{int(box_id)}"] = np.array(frames, np.int32)
    out[f"m{int(box_id)}"] = (np.stack([np.packbits(masks[f].astype(bool), axis=None) for f in frames])
                              if frames else np.zeros((0, (n + 7) // 8), np.uint8))
    out[f"p{int(box_id)}"] = np.array(json.dumps([[float(x), float(y), int(l)] for x, y, l in points]))
    _write_npz(path, out)


def drop_subject(path: str, box_id: int) -> None:
    """A deleted subject box's masks out of the clip's file (the file goes when none are left)."""
    import os
    old = SubjectMasks(path)
    if int(box_id) not in old.boxes():
        return
    rest = _kept(old, old.shape, box_id)
    if not rest:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    _write_npz(path, {"shape": np.array(old.shape, np.int32), **rest})


def inject_into_sidecar_dict(sidecar: Dict[str, Any], reach: Optional[FillReach]) -> None:
    """The key set from `reach`, or removed when there is nothing to keep."""
    d = reach.to_dict() if reach is not None else None
    if d is None:
        sidecar.pop(SIDECAR_KEY, None)
    else:
        sidecar[SIDECAR_KEY] = d


def px_at(px: float, width: int) -> int:
    """A box's reach in pixels at `width`."""
    return int(round(float(px) * float(width) / AT_WIDTH))


# ---- the grow ------------------------------------------------------------------------------------


def _smooth_k(r: int) -> int:
    """Half the height of the binomial blur that smooths a box's reach down the rows: ROUND of its reach (the old
    half-ellipse's height), at least 1 row and at most SMOOTH_MAX."""
    return max(1, min(SMOOTH_MAX, int(round(r * ROUND))))


def _binomial(k: int) -> np.ndarray:
    """The 2k+1 binomial weights (a Gaussian's integer cousin), summing to 1."""
    w = np.array([1.0], np.float64)
    for _ in range(2 * k):
        w = np.convolve(w, [1.0, 1.0])
    return (w / w.sum()).astype(np.float32)


def _reach_dist(seed, r: int, side: str, lib):
    """(H, W) float32: how far each pixel is from the nearest seed pixel IN ITS OWN ROW on the foreground side
    (a right eye's: to its left), 0 on the seed itself, capped at 2r + 1 (nothing that near)."""
    h, w = int(seed.shape[-2]), int(seed.shape[-1])
    cap = float(2 * r + 1)
    if lib is np:
        s = seed if side == "right" else seed[:, ::-1]
        idx = np.where(s, np.arange(w, dtype=np.float32)[None], np.float32(-1e9))
        last = np.maximum.accumulate(idx, axis=1)
        d = np.minimum(np.arange(w, dtype=np.float32)[None] - last, cap).astype(np.float32)
        return d if side == "right" else d[:, ::-1].copy()
    import torch
    s = seed if side == "right" else seed.flip(-1)
    xs = torch.arange(w, dtype=torch.float32, device=seed.device)[None].expand(h, w)
    idx = torch.where(s, xs, torch.full_like(xs, -1e9))
    last = torch.cummax(idx, dim=1).values
    d = torch.clamp(xs - last, max=cap)
    return d if side == "right" else d.flip(-1)


def _blur_rows(a, k: int, lib):
    """`a` (H, W) float32 blurred down the rows by the 2k+1 binomial, the edge rows repeated past the frame."""
    wts = _binomial(k).astype(np.float64)              # summed in float64: exact, so numpy and torch agree
    if lib is np:
        import cv2
        return cv2.filter2D(a.astype(np.float64), -1, wts.reshape(-1, 1),
                            borderType=cv2.BORDER_REPLICATE).astype(np.float32)
    import torch
    import torch.nn.functional as F
    kt = torch.from_numpy(wts).to(a.device).view(1, 1, -1, 1)
    x = F.pad(a.double()[None, None], (0, 0, k, k), mode="replicate")
    return F.conv2d(x, kt)[0, 0].float()


def _reach_field(seed, r: int, side: str, lib):
    """A box's reach as a smooth field over (H, W): (field, allowed). `field` > 0.5 is inside the reach and its
    value past 0..1 says how far inside (1 + r - distance on each row -- r px past the hole exactly as before on a
    straight edge), blurred down the rows so a hole edge ragged from row to row reaches out as one smooth curve
    (user, 2026-12-09, MJLovesPeter00134712: "the edges are heavily aliased and blocky, where the rest of the holes
    are smooth and stable" -- grown pixel by pixel, every row's bump came out as a step). `allowed`: only where the
    pixel's own row has hole within 2r on its foreground side -- the rows' blur never carries the reach left of
    where a row's hole starts (deliverus00131646: "it to only extend right and stay exactly in place on the left")."""
    d = _reach_dist(seed, r, side, lib)
    allowed = d <= float(2 * r)
    return _blur_rows(float(r + 1) - d, _smooth_k(r), lib), allowed


def occluder_depth(hole, depth, disp, side: str = "right", lib=np, inside_px: Optional[int] = None):
    """Each pixel's occluder depth: the nearest depth within `inside_px` (INSIDE_PX at 1920, scaled) of the
    nearest real pixel on the foreground side of its row in the warped picture (a right eye's hole: its left) --
    read a little way into the object, past its blurred edge -- -1 where there is none. `hole` [H, W] bool in the
    warped frame; `depth` and `disp` [H, W] in the SOURCE frame (core depth 0..1, the disparity in px the warp moved
    each pixel by -- forward_warp's disp_probe). The warped depth is scattered with the nearest winning."""
    h, w = int(hole.shape[-2]), int(hole.shape[-1])
    k = max(0, int(round((INSIDE_PX if inside_px is None else inside_px) * w / AT_WIDTH)))
    if lib is np:
        xs = np.arange(w)[None, :].repeat(h, 0)
        xt = np.rint(xs - disp if side == "right" else xs + disp).astype(np.int64)
        ok = (xt >= 0) & (xt < w)
        warped = np.full((h, w), -1.0, np.float32)
        rows = np.arange(h)[:, None].repeat(w, 1)
        np.maximum.at(warped, (rows[ok], xt[ok]), depth[ok].astype(np.float32))
        known = (~hole) & (warped >= 0)
        if side == "right":
            idx = np.maximum.accumulate(np.where(known, xs, -1), axis=1)
        else:
            idx = np.flip(np.minimum.accumulate(np.flip(np.where(known, xs, w), 1), axis=1), 1)
        have = (idx >= 0) & (idx < w)
        inner = warped.copy()                       # the nearest depth up to k px further into the object
        for d in range(1, k + 1):
            if side == "right":
                inner[:, d:] = np.maximum(inner[:, d:], warped[:, :-d])
            else:
                inner[:, :-d] = np.maximum(inner[:, :-d], warped[:, d:])
        out = np.take_along_axis(inner, np.clip(idx, 0, w - 1), 1)
        return np.where(have, out, -1.0)
    import torch
    xs = torch.arange(w, device=hole.device)[None, :].expand(h, w)
    xt = torch.round(xs - disp if side == "right" else xs + disp).long()
    ok = (xt >= 0) & (xt < w)
    warped = torch.full((h, w), -1.0, device=hole.device)
    warped.scatter_reduce_(1, torch.where(ok, xt, torch.zeros_like(xt)),
                           torch.where(ok, depth.float(), torch.full_like(depth.float(), -1.0)), reduce="amax")
    known = (~hole) & (warped >= 0)
    if side == "right":
        idx = torch.cummax(torch.where(known, xs, torch.full_like(xs, -1)), 1).values
    else:
        idx = torch.flip(torch.cummin(torch.flip(torch.where(known, xs, torch.full_like(xs, w)), [1]), 1).values, [1])
    have = (idx >= 0) & (idx < w)
    inner = warped.clone()                          # the nearest depth up to k px further into the object
    for d in range(1, k + 1):
        if side == "right":
            inner[:, d:] = torch.maximum(inner[:, d:], warped[:, :-d])
        else:
            inner[:, :-d] = torch.maximum(inner[:, :-d], warped[:, d:])
    out = torch.gather(inner, 1, idx.clamp(0, w - 1))
    return torch.where(have, out, torch.full_like(out, -1.0))


def occluder_is(hole, mask, depth, disp, side: str = "right", lib=np, inside_px: Optional[int] = None):
    """Each pixel: is its occluder -- found as occluder_depth finds it, the nearest real pixel on the foreground side
    of its row, looked up to `inside_px` into the object -- inside `mask`? `mask` [H, W] bool in the SOURCE frame
    (a tracked subject), `hole` in the warped frame, `depth` / `disp` in the source frame as for occluder_depth. A
    warped pixel is the subject's where the nearest thing landing on it is a masked pixel: something nearer that
    passes in front of the subject wins there, and its holes aren't the subject's. False where there's no
    occluder."""
    h, w = int(hole.shape[-2]), int(hole.shape[-1])
    k = max(0, int(round((INSIDE_PX if inside_px is None else inside_px) * w / AT_WIDTH)))
    if lib is np:
        xs = np.arange(w)[None, :].repeat(h, 0)
        xt = np.rint(xs - disp if side == "right" else xs + disp).astype(np.int64)
        ok = (xt >= 0) & (xt < w)
        rows = np.arange(h)[:, None].repeat(w, 1)
        dep = depth.astype(np.float32)
        warped = np.full((h, w), -1.0, np.float32)
        np.maximum.at(warped, (rows[ok], xt[ok]), dep[ok])
        mine = ok & mask
        warped_m = np.full((h, w), -1.0, np.float32)
        np.maximum.at(warped_m, (rows[mine], xt[mine]), dep[mine])
        subject = (warped_m >= 0) & (warped_m >= warped - 1e-6)
        known = (~hole) & (warped >= 0)
        if side == "right":
            idx = np.maximum.accumulate(np.where(known, xs, -1), axis=1)
        else:
            idx = np.flip(np.minimum.accumulate(np.flip(np.where(known, xs, w), 1), axis=1), 1)
        have = (idx >= 0) & (idx < w)
        inner = subject.copy()                      # the subject up to k px further into the object
        for d in range(1, k + 1):
            if side == "right":
                inner[:, d:] |= subject[:, :-d]
            else:
                inner[:, :-d] |= subject[:, d:]
        return np.take_along_axis(inner, np.clip(idx, 0, w - 1), 1) & have
    import torch
    dev = hole.device
    m = mask if isinstance(mask, torch.Tensor) else torch.from_numpy(np.ascontiguousarray(mask))
    m = m.to(dev).bool()
    xs = torch.arange(w, device=dev)[None, :].expand(h, w)
    xt = torch.round(xs - disp if side == "right" else xs + disp).long()
    ok = (xt >= 0) & (xt < w)
    tgt = torch.where(ok, xt, torch.zeros_like(xt))
    dep = depth.float()
    neg = torch.full_like(dep, -1.0)
    warped = torch.full((h, w), -1.0, device=dev)
    warped.scatter_reduce_(1, tgt, torch.where(ok, dep, neg), reduce="amax")
    warped_m = torch.full((h, w), -1.0, device=dev)
    warped_m.scatter_reduce_(1, tgt, torch.where(ok & m, dep, neg), reduce="amax")
    subject = (warped_m >= 0) & (warped_m >= warped - 1e-6)
    known = (~hole) & (warped >= 0)
    if side == "right":
        idx = torch.cummax(torch.where(known, xs, torch.full_like(xs, -1)), 1).values
    else:
        idx = torch.flip(torch.cummin(torch.flip(torch.where(known, xs, torch.full_like(xs, w)), [1]), 1).values, [1])
    have = (idx >= 0) & (idx < w)
    inner = subject.clone()
    for d in range(1, k + 1):
        if side == "right":
            inner[:, d:] |= subject[:, :-d]
        else:
            inner[:, :-d] |= subject[:, d:]
    return torch.gather(inner, 1, idx.clamp(0, w - 1)) & have


def _close_rows(hole, w: int, lib):
    """The hole with the thin threads of real picture through its bands filled (a closing along the rows, 9 px at
    1184 as Close Holes does): a thread is no occluder -- picks seeded only the band's first segment before
    (deliverus00130927: the reach came out a few px wide, not the 54 asked)."""
    k = max(3, int(round(9 * w / 1184)) | 1)
    if lib is np:
        import cv2
        return cv2.morphologyEx(hole.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((1, k), np.uint8)) > 0
    import torch
    import torch.nn.functional as F
    x = hole.to(torch.float32)[None, None]
    r = k // 2
    x = F.max_pool2d(F.pad(x, (r, r, 0, 0)), (1, k), stride=1)
    x = -F.max_pool2d(F.pad(-x, (r, r, 0, 0), value=-1.0), (1, k), stride=1)
    return x[0, 0] > 0.5


def _plane_field(hole_plane, boxes: Sequence[Box], side: str, lib, depth=None, disp=None, frame: int = 0,
                 subjects=None):
    """One [H, W] plane (0..1, holes high) and its boxes: the reach field (_reach_field) of every box that picks
    something, the most of them, as (field, allowed) -- None when no box reaches anything. `frame` and `subjects`
    (SubjectMasks) for subject boxes. The block zones come off in _finish, after the frames are blended."""
    h, w = int(hole_plane.shape[-2]), int(hole_plane.shape[-1])
    hole = hole_plane > 0.5
    best = None
    allowed = None
    occ = None
    closed = None
    for b in boxes:
        if b.kind == "block":
            continue
        r = px_at(b.px, w)
        if r <= 0:
            continue
        x0, x1 = max(0, int(np.floor(b.x * w))), min(w, int(np.ceil((b.x + b.w) * w)))
        y0, y1 = max(0, int(np.floor(b.y * h))), min(h, int(np.ceil((b.y + b.h) * h)))
        if x1 <= x0 or y1 <= y0:
            continue
        seed = np.zeros((h, w), bool) if lib is np else lib.zeros((h, w), dtype=lib.bool, device=hole.device)
        seed[y0:y1, x0:x1] = hole[y0:y1, x0:x1]
        if b.kind == "subject":
            if depth is None or disp is None or subjects is None:
                continue                                   # no depth, or never tracked: nothing to pick
            m = subjects.mask(b.id, frame, h, w)
            if m is None:
                continue                                   # not in this frame
            if closed is None:
                closed = _close_rows(hole, w, lib)
            mine = occluder_is(closed, m, depth, disp, side, lib)
            seed = closed.clone() if lib is not np else closed.copy()
            seed[:y0] = False
            seed[y1:] = False
            seed[:, :x0] = False
            seed[:, x1:] = False
            seed = seed & mine
        elif b.kind == "depth":
            if depth is None or disp is None:
                continue                                   # no depth handed in: the pick can't be made here
            if occ is None:
                closed = _close_rows(hole, w, lib)
                occ = occluder_depth(closed, depth, disp, side, lib)
            seed = closed.clone() if lib is not np else closed.copy()
            seed[:y0] = False
            seed[y1:] = False
            seed[:, :x0] = False
            seed[:, x1:] = False
            seed = seed & (abs(occ - b.depth) <= b.tol) & (occ >= 0)
        elif b.front > 0:                                  # a reach box keeping the things behind out
            if depth is None or disp is None:
                continue
            if occ is None:
                closed = _close_rows(hole, w, lib)
                occ = occluder_depth(closed, depth, disp, side, lib)
            box_occ = occ[y0:y1, x0:x1][seed[y0:y1, x0:x1] & (occ[y0:y1, x0:x1] >= 0)]
            if int(box_occ.shape[0]) == 0:
                continue
            ref = main_depth(box_occ if lib is np else box_occ.float().cpu().numpy())
            seed = seed & (occ >= ref - b.front)
        if not bool(seed.any()):
            continue
        fld, ok = _reach_field(seed, r, side, lib)
        if b.kind == "reach":                              # kept inside the box widened by its reach
            keep = np.zeros((h, w), bool) if lib is np else lib.zeros((h, w), dtype=lib.bool, device=hole.device)
            gx0, gx1 = (x0, min(w, x1 + r)) if side == "right" else (max(0, x0 - r), x1)
            keep[y0:y1, gx0:gx1] = True
            ok = ok & keep
        floor = float(-r)                                  # what a pixel with no hole near it reads
        fld = np.where(ok, fld, np.float32(floor)) if lib is np else lib.where(ok, fld, lib.full_like(fld, floor))
        if best is None:
            best, allowed = fld, ok
        else:
            best = np.maximum(best, fld) if lib is np else lib.maximum(best, fld)
            allowed = allowed | ok
    if best is None:
        return None
    return best, allowed


def _finish(hole_plane, fld, allowed, boxes: Sequence[Box], lib):
    """The plane with the reach field written on: inside it 1, its last pixel in between (the edge as smooth as the
    warp's own), the original holes and their soft edges kept, nothing in a block zone or outside `allowed`."""
    h, w = int(hole_plane.shape[-2]), int(hole_plane.shape[-1])
    hole = hole_plane > 0.5
    add = allowed & ~hole
    for b in boxes:
        if b.kind != "block":
            continue
        x0, x1 = max(0, int(np.floor(b.x * w))), min(w, int(np.ceil((b.x + b.w) * w)))
        y0, y1 = max(0, int(np.floor(b.y * h))), min(h, int(np.ceil((b.y + b.h) * h)))
        add[y0:y1, x0:x1] = False
    if lib is np:
        cov = np.where(add, np.clip(fld, 0.0, 1.0), 0.0).astype(hole_plane.dtype)
        if not bool((cov > hole_plane).any()):
            return hole_plane
        return np.maximum(hole_plane, cov)
    cov = lib.where(add, fld.clamp(0.0, 1.0), lib.zeros_like(fld)).to(hole_plane.dtype)
    if not bool((cov > hole_plane).any()):
        return hole_plane
    return lib.maximum(hole_plane, cov)


def _blend_time(fields, frames, prev=None):
    """Each frame's field blended with the frames either side (TIME_WEIGHTS) where they are the frames just before
    and after it and the same size, the edge moved TIME_MAX_PX at most; `prev` (frame, field) is the frame before
    this batch, from the carry."""
    out = []
    for i, f in enumerate(fields):
        if f is None:
            out.append(None)
            continue
        fld, ok = f
        acc = fld * TIME_WEIGHTS[1]
        wsum = TIME_WEIGHTS[1]
        nb = []
        if i > 0:
            nb.append((frames[i - 1], fields[i - 1], frames[i] - 1, TIME_WEIGHTS[0]))
        elif prev is not None:
            nb.append((prev[0], (prev[1], None), frames[i] - 1, TIME_WEIGHTS[0]))
        if i + 1 < len(fields):
            nb.append((frames[i + 1], fields[i + 1], frames[i] + 1, TIME_WEIGHTS[2]))
        for fr, other, want, wt in nb:
            if other is None or fr != want or other[0].shape != fld.shape:
                continue
            if type(other[0]) is not type(fld) or getattr(other[0], "device", None) != getattr(fld, "device", None):
                continue
            acc = acc + other[0] * wt
            wsum += wt
        if wsum == TIME_WEIGHTS[1]:
            out.append((fld, ok))
            continue
        lim = max(1.0, TIME_MAX_PX * int(fld.shape[-1]) / AT_WIDTH)
        step = acc * (1.0 / wsum) - fld
        step = np.clip(step, -lim, lim) if isinstance(step, np.ndarray) else step.clamp(-lim, lim)
        out.append((fld + step, ok))
    return out


def _plane(a, i):
    """Frame i of a [B, 1|C, H, W] (or [H, W]) depth / disparity, as [H, W]; None stays None."""
    if a is None:
        return None
    return a[i, 0] if a.ndim == 4 else a


def apply(mask, frame_indices: Sequence[int], reach: Optional[FillReach], side: str = "right",
          depth=None, disp=None):
    """The splat's hole mask with the clip's Fill Reach: `mask` [B, C, H, W] (torch or numpy, 0..1, holes high,
    channels alike) or [B, H, W, C] numpy (the CPU results' layout, channels last). `depth` / `disp` [B, 1, H, W]
    (source frame: core depth, the warp's disparity in px), needed only by depth picks. Returned in the same form;
    unchanged when no box is in force."""
    if reach is None or reach.is_empty():
        return mask
    is_np = isinstance(mask, np.ndarray)
    lib = np
    if not is_np:
        import torch
        lib = torch
    channels_last = is_np and mask.ndim == 4 and mask.shape[-1] in (1, 3) and mask.shape[1] not in (1, 3)
    frames = [int(f) for f in frame_indices]
    planes, boxes_of, fields = [], [], []
    for i, f in enumerate(frames):
        boxes = reach.boxes_at(f)
        plane = mask[i, :, :, 0] if channels_last else mask[i, 0]
        planes.append(plane)
        boxes_of.append(boxes)
        fields.append(_plane_field(plane, boxes, side, lib, _plane(depth, i), _plane(disp, i), f, reach.subjects)
                      if boxes else None)
    carry = reach.carry if isinstance(reach.carry, dict) else None
    prev = carry.get(side) if carry is not None else None
    blended = _blend_time(fields, frames, prev)
    if carry is not None and frames:                       # the raw field, so the next batch blends like this one
        last = fields[-1]
        carry[side] = (frames[-1], last[0]) if last is not None else None
    out = mask
    for i in range(len(frames)):
        if blended[i] is None:
            continue
        plane = planes[i]
        grown = _finish(plane, blended[i][0], blended[i][1], boxes_of[i], lib)
        if grown is plane:
            continue
        if out is mask:
            out = mask.copy() if is_np else mask.clone()
        if channels_last:
            out[i] = grown[..., None]
        elif is_np:
            out[i] = grown[None]
        else:
            out[i] = grown.unsqueeze(0).expand_as(out[i])
    return out


def apply_results(results, frame_indices: Sequence[int], reach: Optional[FillReach], depth=None, disp=None,
                  disp_left=None):
    """_process_gpu_splatting's output either way it comes -- a dict of [B, C, H, W] tensors, or a list of
    per-frame dicts of [H, W, C] arrays -- with Fill Reach on its hole masks: "occlusion" (the right eye's,
    grows right) and a dual-eye "left_mask" (grows left)."""
    if reach is None or reach.is_empty():
        return results
    eyes = (("occlusion", "right", disp), ("left_mask", "left", disp_left))
    if isinstance(results, dict):
        for key, side, dsp in eyes:
            if results.get(key) is not None:
                results[key] = apply(results[key], frame_indices, reach, side, depth, dsp)
        return results
    for j, res in enumerate(results):
        f = [frame_indices[j]]
        for key, side, dsp in eyes:
            m = res.get(key)
            if m is None:
                continue
            m3 = m if m.ndim == 3 else m[..., None]
            dj = None if depth is None else depth[j:j + 1]
            pj = None if dsp is None else dsp[j:j + 1]
            if dj is not None and not isinstance(dj, np.ndarray):
                dj, pj = dj.detach().cpu().numpy(), pj.detach().cpu().numpy()
            res[key] = apply(m3[None], f, reach, side, dj, pj)[0]
    return results
