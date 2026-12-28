"""marker_mode.py -- a stage on a Resolve marker colour (marker_sets; user, 2026-12-05: picked in the chapter
dropdown, the stage works "in place" on that colour's clips -- each read from and written to its own chapter's
folders, nothing copied anywhere).

A stage is on a colour when its chapter number is one (marker_sets.is_marker): saved, restored and followed like a
chapter. Its folder fields are left as they were; its Upcoming Jobs lists the colour's clips chapter by chapter
(clip_queue, through `groups`), and Start / Process Selected run them one chapter at a time (marker_run).

Each controller calls `pick` first in its pickChapter, and `attach` once with its Upcoming Jobs list.
"""

from __future__ import annotations

import logging
import os
from typing import Dict, List, Optional, Sequence, Tuple

from studio.marker_sets import is_marker

logger = logging.getLogger(__name__)


def stage_entries(shell) -> List[dict]:
    """A stage's chapter list: the marker colours, then the chapters (a Shell without colours: the chapters)."""
    fn = getattr(shell, "listStageEntries", None)
    return fn() if fn is not None else shell.listChapters()


def marker_of(ctl) -> Optional[int]:
    """The marker entry `ctl` is on, or None."""
    num = getattr(ctl, "_chapter_num", -1)
    return int(num) if is_marker(num) else None


def fields_of(ctl) -> Sequence[Tuple[str, str]]:
    """(path role, setting key) pairs a chapter fills for `ctl`."""
    return getattr(ctl, "_CHAPTER_FIELDS", ()) or ()


def pick(ctl, stage: str, num: int) -> bool:
    """`ctl.pickChapter(num)`'s first step: True when `num` is a marker entry (handled here: the stage is on it,
    its fields untouched). False otherwise -- the caller picks the chapter as before; a stage leaving a colour
    has its list read again."""
    was = marker_of(ctl)
    if not is_marker(num):
        if was is not None:
            ctl._chapter_num = -1                 # the caller sets the new one
            _rescan(ctl)
        return False
    name = next((str(c.get("name", "")) for c in (getattr(ctl, "_chapters", None) or []) if c.get("num") == num), "")
    ctl._chapter_num = int(num)
    ctl._chapter_expected = {}
    ctl._needs_chapter = False             # a colour is a pick: never "Pick a chapter" (its getter would emit)
    ctl._shell.setStageChapter(stage, {"num": int(num), "name": name})
    ctl.chapterChanged.emit()
    _rescan(ctl)
    if not getattr(ctl, "_restoring", False) and hasattr(ctl, "toast"):
        groups = ctl._shell.markers.groups(num)
        clips = sum(len(g[2]) for g in groups)
        if groups:
            text = (f"{clips} clip{'s' if clips != 1 else ''} in {len(groups)} chapter{'s' if len(groups) != 1 else ''}. "
                    "Each is read from and written to its own chapter's folders.")
        else:
            n = len(ctl._shell.markers.loose(num))
            text = (f"{n} clip{'s' if n != 1 else ''}, found by name in this stage's folders "
                    "(they aren't in the project's chapters).")
        ctl.toast.emit("info", name.split(" · ")[0] or "Marked clips", text)
    return True


def groups(ctl, path_stage: str) -> Optional[List[dict]]:
    """While `ctl` is on a colour: its clips by chapter -- [{"key", "name", "stems": {stem: clip}, "values":
    {setting key: that chapter's folder}}] -- else None. A colour with none of its clips in the project's chapters
    (no project, the user's own folders): one group by name, key -1, "values" {} -- the folders the stage has."""
    num = marker_of(ctl)
    if num is None:
        return None
    loose = ctl._shell.markers.loose(num)
    if loose:
        return [{"key": -1, "name": "", "stems": {s: {} for s in loose}, "values": {}}]
    from studio.chapter_paths import INPUT_ROLES
    out = []
    cache: Dict[str, Dict[str, dict]] = {}
    for key, name, stems in ctl._shell.markers.groups(num):
        paths = ctl._shell.stagePaths(path_stage, key, name) or {}
        values = {k: str(paths[r]).replace("\\", "/") for r, k in fields_of(ctl) if paths.get(r)}
        # Each input folder at the "finished" level that holds the colour's clips (user, 2026-12-05: after
        # DepthCrafter ran the Cream clips, Splatting listed none -- its chapter folder is the chain's level nearest
        # the convention that holds ANY clip, and the marked ones sat three and four finished/ down). A chapter whose
        # marked clips lie at different levels becomes one group per level.
        roles = [(r, k) for r, k in fields_of(ctl) if r in INPUT_ROLES.get(path_stage, ()) and paths.get(r)]
        split: Dict[tuple, Dict[str, dict]] = {}
        for s, clip in dict(stems).items():
            combo = tuple(_level_of(str(paths[r]), s, cache) for r, _k in roles)
            split.setdefault(combo, {})[s] = clip
        for combo, sub in split.items():
            v = dict(values)
            for (_r, k), level in zip(roles, combo):
                if level:
                    v[k] = level.replace("\\", "/")
            out.append({"key": key, "name": name, "stems": sub, "values": v})
    return out


def _level_of(folder: str, stem: str, cache: Dict[str, Dict[str, dict]]) -> Optional[str]:
    """The level of `folder`'s finished chain (folder, folder/finished, ...) holding the NEWEST file of clip `stem`
    (deeper on a tie), else None. Newest, not deepest: a stage moves the clips it used one level down, keeping their
    dates -- but a fresh output lands at the top while older copies lie deeper (the Cream depth maps: today's at the
    top, an older one two finished/ down)."""
    from core.resolve.markers import clip_stem
    from studio import chapter_paths
    base, _depth = chapter_paths._split_finished(folder)
    if base not in cache:
        levels: Dict[str, dict] = {}
        for level in chapter_paths.finished_chain(base):
            found: Dict[str, float] = {}
            try:
                with os.scandir(level) as it:
                    for e in it:
                        if e.is_file():
                            st = clip_stem(e.name)
                            found[st] = max(found.get(st, 0.0), e.stat().st_mtime)
            except OSError:
                pass
            levels[level] = found
        cache[base] = levels
    hit, newest = None, -1.0
    for level, found in cache[base].items():      # the chain in order, top first: a tie goes deeper
        if stem in found and found[stem] >= newest:
            hit, newest = level, found[stem]
    return hit


def _rescan(ctl) -> None:
    q = getattr(ctl, "_marker_queue", None)
    target = q if q is not None else ctl          # Blend: no Upcoming Jobs, its own clip list
    if hasattr(target, "rescan"):
        try:
            target.rescan()
        except Exception:
            logger.debug("Marker list rescan failed", exc_info=True)


def attach(ctl, path_stage: str, queue=None) -> None:
    """Once, in the controller's __init__: its Upcoming Jobs list lists a colour's clips while it is on one, and
    a new import re-lists the colours. `path_stage`: whose chapter folders it reads (DVD / VDA: depthcrafter's)."""
    ctl._marker_queue = queue
    ctl._marker_path_stage = path_stage
    if queue is not None:
        queue.set_marker_source(lambda: groups(ctl, path_stage))
    markers = getattr(ctl._shell, "markers", None)
    if markers is not None and hasattr(ctl, "refreshChapters"):
        markers.changed.connect(lambda: _relist(ctl))


def _relist(ctl) -> None:
    """A new import: the colours listed again; a stage on a colour that has gone is off it."""
    try:
        ctl.refreshChapters()
    except Exception:
        logger.debug("Chapter list refresh failed", exc_info=True)
    _rescan(ctl)


def count_line(groups_: List[dict], picked: Dict[int, list]) -> str:
    """ "12 clips in 3 chapters" for a run."""
    clips = sum(len(v) for v in picked.values())
    ch = len([k for k, v in picked.items() if v])
    return f"{clips} clip{'s' if clips != 1 else ''} in {ch} chapter{'s' if ch != 1 else ''}"
