"""finished_chain.py -- a clip's files wherever its "finished" chain has them (tester carlobs, 2026-11-18).

Each stage moves what it has finished one "finished" level down (Splatting: <Source>/finished ->
<Source>/finished/finished; Inpainting: <Splats>/hires -> <Splats>/hires/finished), and a project gives Merging
those deeper folders -- but only the ones that exist when the stage is opened (resolve_subfolder), and a clip
done on its own (Splatting's single clip, Inpainting with no hi-res field) isn't moved at all. A lookup in that
one folder then missed the clip: "no original", or not in the Merge tab. These look through the chain instead.

No Qt here; core.common.sidecar_manager.find_video_by_core_name (Merging's every original lookup), the merge
preflight, Merging's list and its batch all use it.
"""

from __future__ import annotations

import glob
import os
from typing import Callable, Iterable, List, Optional

FINISHED = "finished"
#: how many levels above and below the folder are looked at
DEPTH = 2


def chain(folder: str, depth: int = DEPTH) -> List[str]:
    """The folders a clip's files may be in, those that exist, in the order to look: `folder`, the levels it
    was moved down from (its parents while they are "finished" folders), then the levels below it."""
    if not folder:
        return []
    folder = os.path.normpath(folder)
    out = [folder]
    up = folder
    for _ in range(depth):
        if os.path.basename(up).lower() != FINISHED:
            break
        up = os.path.dirname(up)
        out.append(up)
    down = folder
    for _ in range(depth):
        down = os.path.join(down, FINISHED)
        out.append(down)
    return [f for f in out if os.path.isdir(f)]


def dir_holding(folder: str, pattern: str, exts: Iterable[str] = (".mp4", ".mov", ".mkv")) -> str:
    """The folder of `folder`'s chain holding the NEWEST file that matches `pattern` (its own wildcards; callers
    escape names) with one of `exts` -- on a tie the earlier one in the chain; `folder` itself when none does (the
    caller reports what's missing). Newest, not first (user, 2026-12-09: TRANSFORMATION00018158 re-splatted into
    hires/ merged with the October splat still in Merging's hires/finished -- the fill out of line)."""
    exts = tuple(exts)
    best, newest = folder, None
    for f in chain(folder):
        base = glob.escape(f)
        for ext in exts:
            for m in glob.glob(os.path.join(base, pattern + ext)):
                try:
                    t = os.path.getmtime(m) if os.path.isfile(m) else None
                except OSError:
                    t = None
                if t is not None and (newest is None or t > newest):
                    best, newest = f, t
    return best


def newest_per_core(paths: List[str], core_of: Callable[[str], Optional[str]]) -> List[str]:
    """`paths` with only the newest file (by modified time) of each clip -- its core name, by `core_of` on the
    file name -- in `paths`' order. A low-res inpaint and a later hi-res one of the same clip differ only by
    width: the clip is merged once, from the one made last. A path with no core name is kept.
    Inpainting V2's inpaint (".v2" in its name) wins over V1's of the same clip, newer or not (user,
    2026-11-25: "Prefer V2" -- a clip inpainted by both was otherwise merged from whichever ran last)."""
    from core.common.clip_names import is_v2_inpaint
    best = {}
    for p in paths:
        core = core_of(os.path.basename(p))
        if not core:
            continue
        try:
            t = os.path.getmtime(p)
        except OSError:
            t = 0.0
        rank = (is_v2_inpaint(p), t)
        key = core.lower()
        if key not in best or rank > best[key][0]:
            best[key] = (rank, p)
    keep = {v[1] for v in best.values()}
    return [p for p in paths if p in keep or not core_of(os.path.basename(p))]
