"""tidy_finished.py -- Settings > Projects "Tidy Finished Folders" (user, 2026-12-10).

Each stage moves the clips it has used one "finished" level down, and a re-run
from a finished folder moves them one level deeper again (studio.chapter_paths:
Chapter 28's source clips ended up in finished/finished/finished/finished/
finished). Tidying a chapter folder brings everything below its first
finished/ back up into that one folder:

    <chapter>/finished/finished/.../x.mp4   ->  <chapter>/finished/x.mp4

Clips lying in the chapter folder itself (not run yet) are left alone; so is
anything already in <chapter>/finished. Every file of a deeper level moves --
the clip, its .fssidecar, its .shift.json / Frame Break / Detect Text masks --
and the other folders in it (edit_history/ and the like) are merged in the
same way, file by file.

Nothing is ever overwritten. Two files of one name:
  * the same file (core.common.file_organizer._looks_identical): the extra
    copy goes to the Recycle Bin;
  * different files: the newer keeps the name and the older goes to the
    Recycle Bin. A clip and its companions (same stem: x.mp4, x.fssidecar,
    x.shift.json, ...) are one pair: the copy of the pair at the level holding
    its newest clip wins as a whole, so a sidecar stays with its clip.
Only the Recycle Bin, never deleted for good (may_delete_for_good False: a
file too big for its bin is kept, and listed). Whatever can't be recycled or
moved (in use, no bin) stays where it is and is listed. The finished folders
left empty are removed (only empty ones).

plan() is the dry run, apply() does it. No Qt here: the Shell calls it.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from studio.chapter_paths import FINISHED, MEDIA_EXTS, finished_chain

logger = logging.getLogger("studio.tidy_finished")

#: A clip's companions, named <clip stem><suffix>: they pair with the clip.
_COMPANIONS = (".fssidecar", ".shift.json", ".auto3d.json", "_framebreak.mkv", "_submask.mp4")


@dataclass
class Action:
    kind: str           # "move" | "recycle"
    src: str
    dst: str = ""       # a move's destination file
    why: str = ""       # a recycle's reason: "identical" | "older"


def pair_key(name: str) -> str:
    """What pairs a clip with its companions: x.mp4, x.fssidecar, x_framebreak.mkv -> "x"."""
    low = name.lower()
    for suf in _COMPANIONS:
        if low.endswith(suf) and len(low) > len(suf):
            return low[: -len(suf)]
    return os.path.splitext(low)[0]


def _is_media(path: str) -> bool:
    low = path.lower()
    if any(low.endswith(s) for s in _COMPANIONS):
        return False
    return os.path.splitext(low)[1] in MEDIA_EXTS


def _mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _identical(a: str, b: str) -> bool:
    from core.common.file_organizer import _looks_identical
    return _looks_identical(a, b)


def _entries(folder: str, skip_finished: bool) -> List[os.DirEntry]:
    """The folder's entries; the next finished/ of the chain left out (it is walked as a level)."""
    try:
        with os.scandir(folder) as it:
            out = list(it)
    except OSError:
        return []
    if skip_finished:
        out = [e for e in out if not (e.name.lower() == FINISHED and e.is_dir())]
    return out


def levels(folder: str) -> Tuple[str, List[str]]:
    """(the folder everything goes to -- <folder>/finished --, the deeper levels below it).
    ("", []) when there is nothing deeper than the first finished/."""
    chain = finished_chain(os.path.normpath(folder))
    if len(chain) < 3:
        return "", []
    return chain[1], chain[2:]


def plan(folder: str) -> List[Action]:
    """The dry run for one chapter folder (Source or Depth Maps): what moves where, what goes to
    the Recycle Bin. Empty when nothing sits deeper than <folder>/finished."""
    target, deeper = levels(folder)
    if not target:
        return []
    actions: List[Action] = []
    _plan_merge(target, deeper, actions, paired=True, skip_finished=True)
    return actions


def _plan_merge(dst: str, srcs: List[str], actions: List[Action], paired: bool, skip_finished: bool) -> None:
    """Everything in `srcs` (shallow to deep) into `dst` (which may not exist yet)."""
    # name (case-insensitive, as Windows) -> [(level, path, is_dir)]; level 0 is dst's own
    names: Dict[str, List[Tuple[int, str, bool]]] = {}
    shown: Dict[str, str] = {}
    for level, folder in enumerate([dst] + list(srcs)):
        if level == 0 and not os.path.isdir(folder):
            continue
        for e in _entries(folder, skip_finished):
            key = e.name.lower()
            shown.setdefault(key, e.name)
            names.setdefault(key, []).append((level, e.path, e.is_dir()))

    groups: Dict[str, List[str]] = {}
    for key, cands in names.items():
        dirs = [c for c in cands if c[2]]
        if dirs:
            if len(dirs) != len(cands):
                logger.warning("Tidy: %s is a file in one folder and a folder in another; left as it is",
                               shown[key])
                continue
            if all(lvl == 0 for lvl, _p, _d in dirs):
                continue                    # only in dst already
            if all(lvl > 0 for lvl, _p, _d in dirs) and len(dirs) == 1:
                lvl, path, _d = dirs[0]
                actions.append(Action("move", path, os.path.join(dst, shown[key])))
            else:
                here = next((p for lvl, p, _d in dirs if lvl == 0), os.path.join(dst, shown[key]))
                _plan_merge(here, [p for lvl, p, _d in dirs if lvl > 0], actions, paired=False,
                            skip_finished=False)
            continue
        groups.setdefault(pair_key(key) if paired else key, []).append(key)

    for members in groups.values():
        win_level = _winning_level([c for k in members for c in names[k]])
        for key in sorted(members):
            _plan_name(dst, shown[key], names[key], win_level, actions)


def _winning_level(cands: List[Tuple[int, str, bool]]) -> Optional[int]:
    """The level whose copy of a pair is kept: the one holding its newest clip (its newest file when
    the pair has no clip). None when nothing of the pair clashes."""
    seen: Dict[str, int] = {}
    for _lvl, path, _d in cands:
        name = os.path.basename(path).lower()
        seen[name] = seen.get(name, 0) + 1
    if all(n == 1 for n in seen.values()):
        return None
    media = [c for c in cands if _is_media(c[1])] or cands
    # newest first; a tie goes to the shallowest level (fewest moves)
    lvl, _path, _d = max(media, key=lambda c: (_mtime(c[1]), -c[0]))
    return lvl


def _plan_name(dst: str, name: str, cands: List[Tuple[int, str, bool]], win_level: Optional[int],
               actions: List[Action]) -> None:
    if len(cands) == 1:
        lvl, path, _d = cands[0]
        if lvl > 0:
            actions.append(Action("move", path, os.path.join(dst, name)))
        return
    keep = next((c for c in cands if c[0] == win_level), None)
    if keep is None:
        keep = max(cands, key=lambda c: (_mtime(c[1]), -c[0]))
    for c in cands:
        if c is keep:
            continue
        why = "identical" if _identical(c[1], keep[1]) else "older"
        actions.append(Action("recycle", c[1], why=why))
    if keep[0] > 0:
        actions.append(Action("move", keep[1], os.path.join(dst, name)))


def apply(folder: str, actions: List[Action]) -> dict:
    """Carry out plan(folder). {"moved", "recycled", "kept": [[path, why], ...], "removed": folders}."""
    from core.common import recycle_bin
    target, deeper = levels(folder)
    moved = recycled = 0
    kept: List[List[str]] = []
    for a in actions:
        if not os.path.exists(a.src):
            continue
        if a.kind == "recycle":
            if recycle_bin.send_to_recycle_bin(a.src, may_delete_for_good=False):
                recycled += 1
                logger.info("Tidy: %s copy to the Recycle Bin: %s", a.why, a.src)
            else:
                kept.append([a.src, "could not go to the Recycle Bin"])
            continue
        if os.path.exists(a.dst):          # never overwrite (a copy that couldn't be recycled)
            kept.append([a.src, "another file of that name is still in " + os.path.dirname(a.dst)])
            continue
        try:
            os.makedirs(os.path.dirname(a.dst), exist_ok=True)
            os.rename(a.src, a.dst)
            moved += 1
        except OSError as e:
            kept.append([a.src, str(e.strerror or e)])
    removed = 0
    for top in deeper[:1]:                 # the chain below the target, deepest first
        for root, _dirs, _files in os.walk(top, topdown=False):
            try:
                os.rmdir(root)             # only an empty one
                removed += 1
            except OSError:
                pass
    if kept:
        for path, why in kept:
            logger.warning("Tidy: left %s (%s)", path, why)
    return {"moved": moved, "recycled": recycled, "kept": kept, "removed": removed}
