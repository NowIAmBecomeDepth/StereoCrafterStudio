"""again.py -- Auto Convert's scenes that failed, put back to be run once more (user, 2026-12-27).

Before the finished movie is joined, the scenes that couldn't be converted are shown and may be tried again
(sequencer.askFailed, the page's pop-up). A stage reads its clips from fixed folders, and each stage moves what it
has used one "finished" level down (studio.chapter_paths), so for every scene:

* the step to begin again from is found: the one that failed, or an earlier one when its input isn't there. A
  merged scene the check turned down goes back to the step whose file is wrong (a flat depth map: DepthCrafter;
  a wrong length: the first file of that length);
* that step's inputs come back up to the level it reads (never down: with Move to Finished off nothing has moved),
  a clip DepthCrafter put in failed/ included;
* what that step and the later ones made of it goes into a "replaced" folder beside it, as send_back does: out of
  every scan, never deleted. The merged file last, so a move cut short is still known as turned down.

No Qt here; move() is for a worker thread (a file in use is waited for).
"""

from __future__ import annotations

import logging
import os
from typing import Dict, List, Tuple

from studio import chapter_paths
from studio.autoconvert import project as P
from studio.autoconvert.plan import CLIP_STAGES

logger = logging.getLogger("studio.autoconvert.again")

#: each stage's inputs: (clip_outputs' name, how many finished levels down the stage reads it) -- as
#: core.ui.chapters.stage_paths has them. "prepare" reads what Splatting does.
INPUTS: Dict[str, Tuple[Tuple[str, int], ...]] = {
    "depthcrafter": (("source", 0),),
    "prepare": (("source", 1), ("depth", 0)),
    "splatting": (("source", 1), ("depth", 0)),
    "inpainting": (("lowres", 0), ("hires", 0)),
    "merging": (("inpainted", 0), ("hires", 1), ("source", 2)),
}
#: what each stage makes
OUTPUTS: Dict[str, Tuple[str, ...]] = {
    "depthcrafter": ("depth",), "prepare": (), "splatting": ("hires", "lowres"), "inpainting": ("inpainted",),
    "merging": ("merged",),
}


def _frames(path: str) -> int:
    from studio import merge_all
    try:
        return int(merge_all.probe(path)["frames"])
    except Exception:
        return 0


def _wrong_step(out: Dict[str, str], why: str) -> str:
    """The step to blame for a merged scene its check turned down (adapters.check_scene's `why`)."""
    from studio.autoconvert import adapters as A
    if why == A.FLAT_WHY:
        return "depthcrafter"
    want = _frames(out["source"]) if out["source"] else 0
    if want > 0:
        for stage in ("depthcrafter", "splatting", "inpainting"):
            for name in OUTPUTS[stage]:
                got = _frames(out[name]) if out[name] else 0
                if got > 0 and abs(got - want) > max(A.FRAME_SLACK, A.FRAME_SHARE * want):
                    return stage
    return "merging"


def begin_from(out: Dict[str, str], failed_in: str, why: str = "") -> str:
    """The step a scene begins again from. `out`: its files (project.clip_outputs)."""
    stage = failed_in
    if stage == "merging" and P.is_complete(out["merged"]):
        stage = _wrong_step(out, why)
    if stage == "merging" and not (P.is_complete(out["inpainted"]) and P.is_complete(out["hires"])):
        stage = "inpainting"
    if stage == "inpainting" and not (P.is_complete(out["lowres"]) and P.is_complete(out["hires"])):
        stage = "splatting"
    if stage in ("splatting", "prepare") and not P.is_complete(out["depth"]):
        stage = "depthcrafter"
    return stage


def _parts(clip: str, name: str, path: str) -> List[str]:
    """`path` and the clip's other files of that kind beside it (a DNxHR splat is several); a source is one."""
    from core.common.clip_names import is_own_file
    if name == "source":
        return [path]
    must = {"depth": "_depth", "inpainted": "_inpainted"}.get(name, "_splatted")
    folder = os.path.dirname(path)
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return [path]
    ext = os.path.splitext(path)[1].lower()
    more = [os.path.join(folder, n) for n in names if must in n.lower() and os.path.splitext(n)[1].lower() == ext
            and is_own_file(clip, n) and n.lower() != os.path.basename(path).lower()]
    return [path] + more


def _companions(path: str) -> List[str]:
    """The files that belong with a video: its sidecars, and a splat's Frame Break mask."""
    folder, name = os.path.split(path)
    stem = os.path.splitext(name)[0].lower()
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names
            if n.lower() != name.lower() and os.path.isfile(os.path.join(folder, n))
            and (os.path.splitext(n)[0].lower() == stem or n.lower() == stem + "_framebreak.mkv")]


def _to(path: str, folder: str, free: bool = False) -> None:
    """`path` into `folder`; OSError with the reason when it can't be. `free`: under a free name there."""
    from studio import send_back
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, os.path.basename(path))
    if os.path.exists(dest):
        if not free:
            raise OSError(f"{os.path.basename(path)} is in {folder} already.")
        dest = send_back._free(dest)
    err = send_back._move(path, dest)
    if err:
        raise OSError(f"{os.path.basename(path)} couldn't be moved: {err}")


def _set_aside(path: str) -> None:
    from studio.send_back import REPLACED
    folder = os.path.join(os.path.dirname(path), REPLACED)
    for p in _companions(path) + [path]:
        _to(p, folder, free=True)


def _bring_up(path: str, base: str, level: int) -> None:
    """`path` (somewhere along `base`'s finished chain, or in a failed/ folder there) up to `level`."""
    here = os.path.dirname(path)
    if os.path.basename(here).lower() == P.FAILED:
        want = base
    else:
        depth = chapter_paths._split_finished(os.path.relpath(here, base))[1] if P._key(here) != P._key(base) else 0
        if depth <= level:
            return
        want = os.path.join(base, *(["finished"] * level))
    for p in _companions(path):
        if not os.path.exists(os.path.join(want, os.path.basename(p))):
            _to(p, want)
    _to(path, want)


def move(project_dir: str, clip: str, failed_in: str, why: str = "") -> str:
    """The scene's files put back for another go; the step it begins from. OSError when one can't be moved."""
    out = P.clip_outputs(project_dir, clip)
    source = out["source"] or out["source_failed"]
    if not source:
        raise OSError("Its clip isn't in Source Clips any more.")
    stage = begin_from(out, failed_in, why)
    dirs = P.wanted_dirs(project_dir)
    bases = {"source": dirs["source"], "depth": dirs["depth"], "inpainted": dirs["inpainted"]}
    for name in ("hires", "lowres"):
        bases[name] = os.path.join(dirs["splats"], name)
    for name, level in INPUTS[stage]:
        path = source if name == "source" else out[name]
        if path:
            for part in _parts(clip, name, path):
                if os.path.exists(part):               # a Frame Break mask went along with its splat already
                    _bring_up(part, bases[name], level)
    for later in CLIP_STAGES[CLIP_STAGES.index(stage):]:
        for name in OUTPUTS[later]:
            for _ in range(20):                        # an older copy further down the chain too
                path = P.clip_outputs(project_dir, clip)[name]
                if not path:
                    break
                _set_aside(path)
    logger.info("Auto Convert: %s runs again from %s.", clip, stage)
    return stage
