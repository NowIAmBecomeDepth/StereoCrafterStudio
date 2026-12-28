"""redo_supersede.py -- a redone clip's new output overtakes its older ones (user, 2026-12-05: "all marker clip redos
should overtake the old clip for all stages that are redone").

file_organizer's REPLACE_ENV already swaps an older copy in finished/ of the SAME name. What it can't see: the same
output under another name -- another container (Splatting's DNxHR .mov beside October's .mp4: Merging took the .mp4,
so gobvisitjjj00107195's right eye was the old splat's real pixels with the new splat's fill -- his face doubled) or a
"name (2)" from a move that kept both. Readers pick one of them by glob order, not by age.

So a marker colour's run (studio/marker_run.py) snapshots each chapter's output tree before the batch and, after it,
sends to the Recycle Bin every older file that is the same output of the same clip as a file the batch wrote:

- same clip (core.resolve.markers.clip_stem), one the batch ran;
- same place: the folder below the output folder with its "finished" levels left out (hires/ and lowres/ stay apart,
  and so does any folder set aside on purpose, e.g. VDA's DepthCrafter/ or Edge Fill's originals);
- same name once " (N)", Inpainting V2's ".v2" and the container are left out -- a video's container only; any other
  kind of file must have the same extension too (a clip's .fssidecar is never taken for its _depth.mp4);
- older: there before the batch and untouched by it. "Written by the batch": a path that is new or changed AND modified
  since the batch began (a file moved in keeps its old time, so it is never taken for a new one);
- plus an old splat's Frame Break mask (<splat>_framebreak.mkv) when that splat was overtaken and the redo made none:
  Merging would put the old bars on the new splat.

Recycle Bin only, never deleted for good (memory recycle-bin-only); one that can't be recycled stays and is listed.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

#: containers one output may come in: the same output whichever of these it is
VIDEO_EXTS = frozenset((".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"))
#: a file the redo wrote is one modified no earlier than this before the batch began (FAT / exFAT keep 2 s)
CLOCK_SLACK_S = 2.0
#: folders below an output folder looked into
MAX_DEPTH = 6
#: a splat's companion that dies with it (core.common.video_io.FRAME_BREAK_SUFFIX)
_COMPANIONS = ("_framebreak",)

_COPY_N = re.compile(r" \(\d+\)$")

Snapshot = Dict[str, Tuple[int, float]]


def _clip_stem(name: str) -> str:
    from core.resolve.markers import clip_stem
    stem, ext = os.path.splitext(name)
    return clip_stem(_COPY_N.sub("", stem) + ext)


def output_root(folder: str) -> str:
    """`folder` without its trailing "finished" levels: a chapter's field may name the finished level its clips are
    at, while the redo writes a level up (or the reverse)."""
    path = os.path.normpath(str(folder or ""))
    while os.path.basename(path).lower() == "finished":
        path = os.path.dirname(path)
    return path


def _walk(root: str):
    root = os.path.normpath(root)
    if not os.path.isdir(root):
        return
    base = root.count(os.sep)
    for dirpath, dirs, files in os.walk(root):
        if dirpath.count(os.sep) - base >= MAX_DEPTH:
            dirs[:] = []
        for f in files:
            yield os.path.join(dirpath, f)


def snapshot(roots: Iterable[str]) -> Snapshot:
    """Every file under `roots` (each an output folder, its finished levels left out first): path -> (size, mtime)."""
    out: Snapshot = {}
    for root in {output_root(r) for r in roots if r}:
        for p in _walk(root):
            try:
                st = os.stat(p)
            except OSError:
                continue
            out[os.path.normcase(os.path.abspath(p))] = (st.st_size, st.st_mtime)
    return out


def role(root: str, path: str) -> Tuple[str, str, str]:
    """(place, name, kind) -- equal for two files that are the same output: the folder below `root` without
    "finished" levels, the name without " (N)" / ".v2" / the extension, and "video" or the extension."""
    rel = os.path.relpath(os.path.dirname(path), root)
    place = "/".join(p for p in rel.replace("\\", "/").split("/") if p not in (".", "") and p.lower() != "finished")
    stem, ext = os.path.splitext(os.path.basename(path))
    name = _COPY_N.sub("", stem.lower())
    if name.endswith(".v2"):
        name = name[:-3]
    name = _COPY_N.sub("", name)
    ext = ext.lower()
    return place.lower(), name, ("video" if ext in VIDEO_EXTS else ext)


def overtaken(roots: Iterable[str], before: Snapshot, stems: Iterable[str], since: float) -> List[str]:
    """The older files the batch's new outputs overtake (see the module doc), for the clips `stems`."""
    want: Set[str] = {str(s).lower() for s in stems if s}
    if not want:
        return []
    out: List[str] = []
    for root in sorted({output_root(r) for r in roots if r}):
        new_roles: Set[Tuple[str, str, str]] = set()
        old: List[Tuple[Tuple[str, str, str], str]] = []
        for p in _walk(root):
            if _clip_stem(os.path.basename(p)) not in want:
                continue
            key = os.path.normcase(os.path.abspath(p))
            try:
                st = os.stat(p)
            except OSError:
                continue
            was = before.get(key)
            changed = was is None or was != (st.st_size, st.st_mtime)
            r = role(root, p)
            if changed and st.st_mtime >= since - CLOCK_SLACK_S and st.st_size > 0:
                new_roles.add(r)
            elif was is not None and not changed:
                old.append((r, p))
        if not new_roles:
            continue
        gone = {r for r, _p in old if r in new_roles}
        for r, p in old:
            if r in new_roles:
                out.append(p)
                continue
            # a companion of an overtaken output the redo didn't make again: <output>_framebreak
            place, name, kind = r
            for suffix in _COMPANIONS:
                if kind == "video" and name.endswith(suffix) and \
                        (place, name[: -len(suffix)], "video") in gone:
                    out.append(p)
                    break
    return out


def recycle(paths: Iterable[str], send: Optional[Callable[[str], bool]] = None) -> Tuple[List[str], List[str]]:
    """Each of `paths` to the Recycle Bin, never deleted for good: (recycled, kept)."""
    if send is None:
        from core.common import recycle_bin

        def send(p):
            return bool(recycle_bin.send_to_recycle_bin(p, may_delete_for_good=False)) and not os.path.exists(p)
    done, kept = [], []
    for p in paths:
        try:
            ok = send(p)
        except Exception:
            logger.debug("Recycle Bin refused %s", p, exc_info=True)
            ok = False
        (done if ok else kept).append(p)
        if ok:
            logger.info("Redo: %s went to the Recycle Bin (a newer one of it was just made).", p)
        else:
            logger.warning("Redo: kept %s -- a newer one of it was just made, but it couldn't be recycled.", p)
    return done, kept
