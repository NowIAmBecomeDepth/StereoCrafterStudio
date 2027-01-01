"""Upcoming Jobs' clip list (JobQueue.qml), straight from the stage's input
folders -- not from Load Preview (user, 2026-09-27): the list is there as
soon as the folders are right, and it stays through a job (the preview lets
go of its clips for the job; this list does not), so the rows' bars fill as
the batch works through them.

The scans mirror the preview engines' pairing (their
``_find_preview_sources_callback``), without importing those engines (torch
and the rest) -- a few globs and stats, on a thread of their own.
"""
from __future__ import annotations

import glob
import json
import logging
import os
import re
import threading
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from studio import clip_facts, clip_thumbs

logger = logging.getLogger("studio.clip_queue")

VIDEO_GLOBS = ("*.mp4", "*.avi", "*.mov", "*.mkv")
SIDECAR_EXT = ".fssidecar"

from core.common.clip_names import is_own_file, natural_key  # noqa: E402


# ---------------------------------------------------------------------------
# Splatting: source clips that have a depth map (v2 preview_engine, 2A / 2B)
# ---------------------------------------------------------------------------

def _by_number(path: str) -> tuple:
    """Every stage's list in number order, clip_110 before clip_1009 (user, 2026-10-29: as
    DepthCrafter's already was); each batch runs in the same order."""
    return natural_key(os.path.basename(path))


def _fuzzy_depth(folder: str, base_name: str) -> Optional[str]:
    best, best_len = None, 0
    try:
        cands = glob.glob(os.path.join(folder, "*_depth.mp4")) + glob.glob(os.path.join(folder, "*_depth.npz"))
    except Exception:
        return None
    bn = base_name.lower()
    for dp in cands:
        core = re.sub(r"_depth\.(mp4|npz)$", "", os.path.basename(dp), flags=re.IGNORECASE).lower()
        if len(core) >= 5 and (bn.startswith(core) or core.startswith(bn)) and len(core) > best_len:
            best, best_len = dp, len(core)
    return best


def splat_pairs(values: dict) -> List[Tuple[str, str]]:
    """[(source clip, depth map)], in the batch's order."""
    source = str(values.get("input_source_clips") or "")
    depth = str(values.get("input_depth_maps") or "")
    if not source or not depth:
        return []
    if os.path.isfile(source):
        if os.path.isfile(depth):
            return [(source, depth)]
        if not os.path.isdir(depth):
            return []
        base = os.path.splitext(os.path.basename(source))[0]
        for dp in (os.path.join(depth, f"{base}_depth.mp4"), os.path.join(depth, f"{base}_depth.npz")):
            if os.path.exists(dp):
                return [(source, dp)]
        fz = _fuzzy_depth(depth, base)
        return [(source, fz)] if fz else []
    if not os.path.isdir(source) or not os.path.isdir(depth):
        return []
    from core.common.submask_files import is_subtitle_mask      # Detect Text's masks are not clips
    videos = sorted((p for ext in VIDEO_GLOBS for p in glob.glob(os.path.join(source, ext))
                     if not is_subtitle_mask(p)), key=_by_number)
    out: List[Tuple[str, str]] = []
    if values.get("multi_map"):
        try:
            folders = [os.path.join(depth, e) for e in os.listdir(depth)
                       if os.path.isdir(os.path.join(depth, e)) and e.lower() not in ("sidecars", "edit_history")]
        except OSError:
            return []
        for v in videos:
            base = os.path.splitext(os.path.basename(v))[0]
            hit = None
            for d in folders:
                for dp in (os.path.join(d, f"{base}_depth.mp4"), os.path.join(d, f"{base}_depth.npz")):
                    if os.path.exists(dp):
                        hit = dp
                        break
                if hit:
                    break
            if not hit:
                for d in folders:
                    hit = _fuzzy_depth(d, base)
                    if hit:
                        break
            if hit:
                out.append((v, hit))
        return out
    for v in videos:
        base = os.path.splitext(os.path.basename(v))[0]
        hit = next((dp for dp in (os.path.join(depth, f"{base}_depth.mp4"), os.path.join(depth, f"{base}_depth.npz"),
                                  os.path.join(depth, f"{base}.mp4"), os.path.join(depth, f"{base}.npz"))
                    if os.path.exists(dp)), None) or _fuzzy_depth(depth, base)
        if hit:
            out.append((v, hit))
    return out


def _sidecar_folder(values: dict) -> str:
    """v2 preview_engine _get_sidecar_base_folder, without creating anything."""
    base = str(values.get("input_depth_maps") or "")
    if base and os.path.isfile(base):
        base = os.path.dirname(base)
    return os.path.join(base, "sidecars") if values.get("multi_map") else base


def _edited_flags(depths: List[str]) -> List[bool]:
    """Per depth map: Splatting reads an edit from the Depth Map Editor (user,
    2026-09-30: a badge). One listing of each edit_history folder; the edit's
    record is read only for a map with a kept original."""
    from core.depthedit.project import HISTORY_DIR, depth_edited
    kept: Dict[str, set] = {}
    out = []
    for depth in depths:
        folder = os.path.dirname(depth)
        if folder not in kept:
            names = set()
            for sub in (HISTORY_DIR, os.path.join("edited", "originals")):
                try:
                    with os.scandir(os.path.join(folder, sub)) as it:
                        names.update(os.path.normcase(e.name) for e in it)
                except OSError:
                    pass
            kept[folder] = names
        stem, ext = os.path.splitext(os.path.basename(depth))
        maybe = {os.path.normcase(f"{stem}.original{ext}"), os.path.normcase(stem + ext)} & kept[folder]
        try:
            out.append(bool(maybe) and depth_edited(depth))
        except OSError:
            out.append(False)
    return out


def _erased_flags(clips: List[str]) -> List[bool]:
    """Per clip: Erase from Clip took an object out of it and it is still that erase (core.removal.erase's
    record beside it in edit_history, live -- user, 2026-10-16: a badge). One listing of each edit_history
    folder; the record is read only for a clip that has one."""
    from core.removal import erase as E
    from core.removal import putback as P
    names: Dict[str, set] = {}
    out = []
    for clip in clips:
        rec = os.path.normcase(os.path.basename(clip) + ".erase.json")
        hit = False
        # beside it, or where it was before a stage moved it into finished/ (E.history_candidates)
        for hist in E.history_candidates(os.path.dirname(clip)):
            if hist not in names:
                names[hist] = {os.path.normcase(n) for n in _listing(hist) if n.lower().endswith(".erase.json")}
            if rec in names[hist]:
                hit = True
                break
        try:
            out.append(hit and P.erased(clip) is not None)
        except Exception:
            out.append(False)
    return out


def _text_mask_flags(paths: List[str]) -> List[bool]:
    """Per source clip: Detect Text saved a mask for it -- the
    <clip>_submask.mp4 beside it that a render picks up (user, 2026-10-03: a
    badge). One listing of each clip folder, not a stat per clip."""
    names: Dict[str, set] = {}
    out = []
    for path in paths:
        folder = os.path.dirname(path)
        if folder not in names:
            try:
                with os.scandir(folder or ".") as it:
                    names[folder] = {os.path.normcase(e.name) for e in it if e.name.lower().endswith("_submask.mp4")}
            except OSError:
                names[folder] = set()
        stem = os.path.splitext(os.path.basename(path))[0]
        out.append(os.path.normcase(stem + "_submask.mp4") in names[folder])
    return out


def splat_fx(values: dict, depths: List[str], cache: Dict, paths: Optional[List[str]] = None) -> List[List[bool]]:
    """[keyframes, frame break, pop boost, sidecar saved, depth map edited,
    text mask, particles, object removed] per clip. The first four from its SAVED sidecar (what a
    render uses); a sidecar is read again only when its file changes. The
    fourth is whether the clip has a sidecar at all (user, 2026-09-28: a badge
    on the row); the fifth whether its depth map is an edit from the Depth Map
    Editor (2026-09-30); the sixth, given the source clips, whether Detect Text
    saved a mask for it (2026-10-03) -- False without them; the seventh whether its
    sidecar has Particles on (2026-10-08); the eighth an object erased from it (2026-10-16); the ninth
    whether its depth map came from Video Depth Anything (2026-10-25), the tenth from DVD, the thirteenth from
    Blend (2026-12-21), the fourteenth from H3 (2026-12-22)."""
    folder = _sidecar_folder(values)
    # One listing of the folder, not two stats per clip (Studio audit
    # 2026-09-28, PERF: 14 ms for 300 clips, on the UI thread, after most
    # preview jobs). On Windows scandir brings each file's time along.
    times: Dict[str, float] = {}
    try:
        with os.scandir(folder or ".") as it:
            for e in it:
                if e.name.lower().endswith(SIDECAR_EXT):
                    try:
                        if e.is_file():
                            times[os.path.normcase(e.name)] = e.stat().st_mtime
                    except OSError:
                        pass
    except OSError:
        pass
    out, particles = [], []
    # Rain: only a sidecar that SAVED it on, like the other effects (user, 2026-10-10: turning Rain on
    # in the page lit the badge on every clip, and off took it off every clip). Was the sidecar's,
    # else the page's (bug sweep 2026-10-09, A2) -- the batch still falls back to the page's Rain
    # for a clip whose sidecar never saved it (_saved_or).
    for depth in depths:
        flags = [False, False, False, False, None]
        try:
            name = os.path.splitext(os.path.basename(depth))[0] + SIDECAR_EXT
            path = os.path.join(folder, name)
            mtime = times.get(os.path.normcase(name))
            if mtime is not None:
                key = (path, mtime)
                flags = cache.get(key)
                if flags is None:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f) or {}
                    num = lambda k: float(data.get(k) or 0.0)  # noqa: E731
                    rain = data.get("rain_mode")
                    flags = [bool(data.get("keyframe_track")), num("frame_break_bars") > 0, num("boost_amount") > 0,
                             True, None if rain is None else str(rain).lower()]
                    cache[key] = flags
        except Exception:
            flags = [False, False, False, False, None]
        out.append(list(flags[:4]))
        particles.append(len(flags) > 4 and flags[4] in ("moving", "static"))
    for row, edited in zip(out, _edited_flags(depths)):
        row.append(edited)
    texts = _text_mask_flags(paths) if paths is not None else [False] * len(out)
    erased = _erased_flags(paths) if paths is not None else [False] * len(out)
    for row, text, part, gone in zip(out, texts, particles, erased):
        row.append(text)
        row.append(part)
        row.append(gone)            # the eighth: an object erased from it (2026-10-16)
    for row, kind in zip(out, _map_kinds(depths, cache)):
        row.append(kind == "vda")   # the ninth: a Video Depth Anything map (user, 2026-10-25)
        row.append(kind == "dvd")   # the tenth: a DVD map (user, 2026-11-07)
        # the thirteenth: a blended map (user, 2026-12-21); 11 and 12 are V2's and Reverse's, never on here
        row.extend([False, False, kind == "blend", kind == "h3"])
    return out


def _map_kinds(depths: List[str], cache: Dict) -> List[str]:
    """Per depth map: which model made it -- "vda", "dvd", "blend", "h3" or "dc" (its tag, core.vda.output.kind_of;
    "" for no map) -- read again only when the file changes (size, time)."""
    from core.vda.output import kind_of
    out = []
    for depth in depths:
        try:
            st = os.stat(depth)
        except OSError:
            out.append("")
            continue
        key = ("kind", depth, st.st_mtime, st.st_size)
        hit = cache.get(key)
        if hit is None:
            hit = cache[key] = kind_of(depth)
        out.append(hit)
    return out


def splat_finished_moves(values: dict, rows: List[Tuple[str, str]]) -> List[Tuple[str, str]]:
    """Move Selected to Finished (user, 2026-09-30): what a batch moves for a
    clip it finished (core.splatting.batch_processing), as (file, folder) --
    the clip, its Detect Text mask, its depth map and its sidecars; each goes
    into <folder>/finished."""
    ext = SIDECAR_EXT
    side_folder = _sidecar_folder(values)
    out = []
    for video, depth in rows:
        name = os.path.splitext(os.path.basename(video))[0]
        src_dir, depth_dir = os.path.dirname(video), os.path.dirname(depth) if depth else ""
        out.append((video, src_dir))
        mask = os.path.join(src_dir, name + "_submask.mp4")       # its Detect Text mask goes with it
        if os.path.isfile(mask):
            out.append((mask, src_dir))
        if depth:
            out.append((depth, depth_dir))
        for sc in (os.path.join(side_folder, f"{name}_depth{ext}"), os.path.join(src_dir, f"{name}{ext}"),
                   os.path.join(depth_dir, f"{name}_depth{ext}") if depth_dir else ""):
            if sc and os.path.isfile(sc) and (sc, src_dir) not in out and (sc, depth_dir) not in out:
                out.append((sc, src_dir if os.path.dirname(sc) == src_dir else depth_dir))
    return out


def merge_finished_moves(values: dict, paths: List[str]) -> List[Tuple[str, str]]:
    """Merging's side (user, 2026-09-30): the inpainted clip and its sidecars,
    its splat grid(s) in the mask folder, and its original with sidecars --
    what the batch moves for a merged clip, found as the batch finds them."""
    from core.common.sidecar_manager import find_video_by_core_name

    def folder(key):
        f = str(values.get(key) or "")
        return os.path.dirname(f) if f and os.path.isfile(f) else f
    mask, orig = folder("mask_folder"), folder("original_folder")
    out = []
    for p in paths:
        core = merge_core_name(p)
        home = os.path.dirname(p)
        out.append((p, home))
        for ext in (".fssidecar", ".json"):
            sc = os.path.splitext(p)[0] + ext
            if os.path.isfile(sc):
                out.append((sc, home))
        if not core:
            continue
        if mask and os.path.isdir(mask):
            pat = glob.escape(core) + "_*"
            for g in sorted(glob.glob(os.path.join(mask, pat))):
                low = os.path.basename(g).lower()
                # the clip's own, not a longer clip's ("shot" took "shot_02_..."; sweep 2026-10-14c)
                if (os.path.isfile(g) and is_own_file(core, os.path.basename(g))
                        and ("_splatted" in low or low.endswith("_splat.mov") or "_mask." in low)):
                    out.append((g, mask))
        if orig and os.path.isdir(orig):
            o = find_video_by_core_name(orig, core)
            if o:
                out.append((o, orig))
                for ext in (".fssidecar", ".json"):
                    sc = os.path.splitext(o)[0] + ext
                    if os.path.isfile(sc):
                        out.append((sc, orig))
    return out


def merge_related(values: dict, path: str) -> List[Tuple[str, str]]:
    """Merging's "Play" items beside the inpainted clip: its original, and its
    splat (the hi-res grid the merge reads), found as the merge finds them."""
    from core.common.sidecar_manager import find_video_by_core_name

    def folder(key):
        f = str(values.get(key) or "")
        return os.path.dirname(f) if f and os.path.isfile(f) else f
    core = merge_core_name(path)
    if not core:
        return []
    out = []
    orig = folder("original_folder")
    if orig and os.path.isdir(orig):
        o = find_video_by_core_name(orig, core)
        if o:
            out.append(("Play Original", o))
    mask = folder("mask_folder")
    if mask and os.path.isdir(mask):
        grids = sorted(g for g in glob.glob(os.path.join(mask, glob.escape(core) + "_*_splatted*"))
                       if os.path.isfile(g) and is_own_file(core, os.path.basename(g)))
        if grids:
            out.append(("Play Splat", grids[0]))
    return out


# ---------------------------------------------------------------------------
# Merging: inpainted clips that have their splat (v2 preview_engine scan)
# ---------------------------------------------------------------------------

_INPAINTED = re.compile(r"_inpainted_(right_eye|(dual_)?sbs)F?(?:\.v2)?\.(mp4|mov|mkv)$")


def merge_core_name(path: str) -> str:
    base = os.path.basename(path)
    m = _INPAINTED.search(base)
    if not m:
        return ""
    core = base[: -len(m.group(0))]
    i = core.rfind("_")
    return core[:i] if i > 0 else ""


def _listing(folder: str, cache: Optional[Dict[str, List[str]]] = None) -> List[str]:
    """The file names in `folder`, read once (one scandir), or [] when it can't be."""
    key = os.path.normcase(os.path.abspath(folder or "."))
    if cache is not None and key in cache:
        return cache[key]
    names: List[str] = []
    try:
        with os.scandir(folder or ".") as it:
            for e in it:
                try:
                    if e.is_file():
                        names.append(e.name)
                except OSError:
                    pass
    except OSError:
        pass
    if cache is not None:
        cache[key] = names
    return names


def merge_clips(values: dict) -> List[str]:
    inpainted = str(values.get("inpainted_folder") or "")
    if os.path.isfile(inpainted):
        videos = [inpainted]
    elif os.path.isdir(inpainted):
        videos = sorted((p for ext in ("*.mp4", "*.mov", "*.mkv") for p in glob.glob(os.path.join(inpainted, ext))),
                        key=_by_number)
    else:
        return []
    # each clip once, from its newest inpaint (tester carlobs, 2026-11-18: a low-res inpaint and a later hi-res
    # one of the same clip were both listed -- their names differ only by width)
    from core.common.finished_chain import chain, newest_per_core
    videos = newest_per_core(videos, lambda name: merge_core_name(name))
    mask = str(values.get("mask_folder") or "")
    if mask and os.path.isfile(mask):
        mask = os.path.dirname(mask)
    # the mask folder listed once, not globbed once per video (bug sweep A2); fnmatch is
    # glob's own matcher, case-blind on Windows as glob is. Its whole "finished" chain (tester, 2026-11-18): a
    # splat left a level up, or moved a level down after Merging's folder was set, is still the clip's.
    import fnmatch
    mask_names = [n for f in (chain(mask) or [mask]) for n in _listing(f)] if mask else []
    out = []
    for v in videos:
        core = merge_core_name(v)
        if not core:
            continue
        pat = glob.escape(core) + "_*_splatted[24]*"
        if mask and not any(fnmatch.fnmatch(n, pat) and is_own_file(core, n) for n in mask_names):
            continue                      # the preview and the batch both pass these by
        out.append(v)
    return out


def merge_fx(values: dict, paths: List[str]) -> List[List[bool]]:
    """Merging's badges (user, 2026-09-28): the same four flags as Splatting's,
    only the last used -- whether the clip has a sidecar (Grain Match's Save
    writes one), found as the merge finds it (core.common.sidecar_manager.
    read_clip_sidecar): <core>.fssidecar / .json in the inpainted folder, then
    the original clips' folder, then beside the clip."""
    folders = []
    is_file = {}                              # each setting asked once (the erased-original flag below too)
    for key in ("inpainted_folder", "original_folder"):
        f = str(values.get(key) or "")
        if f:
            is_file[key] = os.path.isfile(f)
            folders.append(os.path.dirname(f) if is_file[key] else f)
    # each folder listed once, not up to six isfile calls a clip on the UI thread
    # (bug sweep A2; splat_fx did the same in the 2026-09-28 audit)
    cache: Dict[str, List[str]] = {}

    def has(folder: str, name: str) -> bool:
        key = "\0set\0" + os.path.normcase(os.path.abspath(folder or "."))
        if key not in cache:
            cache[key] = {os.path.normcase(n) for n in _listing(folder)}
        return os.path.normcase(name) in cache[key]
    out = []
    for p in paths:
        core = merge_core_name(p)
        found = False
        try:
            exts = (".fssidecar", ".json")
            found = bool(core) and any(has(f, core + ext) for f in folders for ext in exts)
            stem = os.path.splitext(os.path.basename(p))[0]
            found = found or any(has(os.path.dirname(p), stem + ext) for ext in exts)
        except Exception:
            found = False
        out.append([False, False, False, found])
    # the eighth flag (Splatting's order): its original clip had an object erased -- Merging's Put Back
    # (2026-10-16), the erased clip found by its core name in the Original folder, as the merge finds it
    orig = str(values.get("original_folder") or "")
    # the setting and its edit_history folders looked at once, not once a clip on the UI thread
    orig_is_file = bool(orig) and is_file.get("original_folder", False)
    hists = None
    clips = []
    for p in paths:
        core = merge_core_name(p)
        clip = ""
        try:
            if orig_is_file:
                clip = orig if os.path.splitext(os.path.basename(orig))[0] == core else ""
            elif orig and core:
                if hists is None:
                    from core.removal import erase as _E
                    hists = list(_E.history_candidates(orig))   # also where it was before a move to finished/
                for hist in hists:
                    key = "\0erase\0" + os.path.normcase(os.path.abspath(hist))
                    if key not in cache:
                        cache[key] = [n[:-len(".erase.json")] for n in _listing(hist) if n.lower().endswith(".erase.json")]
                    clip = next((os.path.join(orig, n) for n in cache[key] if os.path.splitext(n)[0] == core), "")
                    if clip:
                        break
        except Exception:
            clip = ""
        clips.append(clip)
    gone = _erased_flags([c for c in clips if c])
    it = iter(gone)
    for row, clip in zip(out, clips):
        row.extend([False, False, False, next(it) if clip else False])
    # the eleventh (after Splatting's VDA and DVD, never Merging's): Inpainting V2 made it -- its name ends
    # ".v2" before the extension (user, 2026-11-25: "indicators like in merging to inform when its a v2 clip")
    from core.common.clip_names import is_v2_inpaint
    for row, p in zip(out, paths):
        row.extend([False, False, is_v2_inpaint(p)])
    return out


# ---------------------------------------------------------------------------
# DepthCrafter and Inpainting (user, 2026-10-10): their own lists
# ---------------------------------------------------------------------------

def dc_clips(values: dict) -> List[str]:
    """DepthCrafter: what a Start would process (its runner's own discovery) --
    the clips and image-sequence folders in the input folder, or the one input."""
    from studio.stages.depthcrafter.runner import InputError, discover_sources
    try:
        specs, _single = discover_sources(str(values.get("input_dir_or_file_var") or ""))
    except InputError:
        return []
    return sorted((s["path"] for s in specs), key=_by_number)


def inpaint_clips(values: dict) -> List[str]:
    """Inpainting V1: the Lo-Res splats a Start would process (the engine's own
    glob), or the one clip picked as the input."""
    folder = str(values.get("input_folder") or "")
    if os.path.isfile(folder):
        return [folder]
    if not os.path.isdir(folder):
        return []
    # .mkv too: Splatting's Container may be MKV (user, 2026-10-25), as the engine's own glob -- but not a
    # splat's Frame Break mask (<splat>_framebreak.mkv; user, 2026-11-03: it was inpainted as a clip)
    return sorted((p for p in glob.glob(os.path.join(folder, "*.mp4")) + glob.glob(os.path.join(folder, "*.mov"))
                   + glob.glob(os.path.join(folder, "*.mkv")) if not _frame_break_mask(p)), key=_by_number)


def _frame_break_mask(path: str) -> bool:
    """A splat's Frame Break mask, not a clip (core.common.video_io.is_frame_break_mask)."""
    return os.path.basename(path).lower().endswith("_framebreak.mkv")


#: Inpainting V2's input types (its engine's VIDEO_EXTENSIONS).
INPAINT_V2_EXTS = (".mp4", ".mkv", ".mov", ".avi", ".webm")


def inpaint_v2_clips(values: dict) -> List[str]:
    """Inpainting V2 (user, 2026-10-11: Upcoming Jobs as V1 has): the videos its Start
    would process -- the engine's own _gather_videos -- or the one clip picked."""
    folder = str(values.get("input_folder") or "")
    if os.path.isfile(folder):
        return [folder]
    if not os.path.isdir(folder):
        return []
    return [os.path.join(folder, n) for n in sorted(os.listdir(folder), key=natural_key)
            if n.lower().endswith(INPAINT_V2_EXTS) and not _frame_break_mask(n)]


def inpaint_v2_fx(values: dict, paths: List[str]) -> List[List[bool]]:
    """Inpainting V2's badges: flag 11, the clip goes in reverse (user, 2026-11-28; marked in its right-click
    menu, or Direction: Reverse for all). The other flags are Splatting's / Merging's, off here."""
    from studio.stages.inpainting_v2.reverse import clip_reversed
    return [[False] * 11 + [clip_reversed(p, values)] for p in paths]


def dc_finished_moves(paths: List[str]) -> List[Tuple[str, str]]:
    """DepthCrafter's side of Move to Finished: the source (a clip, or an image
    sequence's folder) into finished/ beside it, as the runner moves it."""
    return [(p, os.path.dirname(p)) for p in paths]


_SPLAT_SUFFIXES = ("_splatted2DF", "_splatted2D", "_splatted2F", "_splatted2", "_splatted4F", "_splatted4")


def inpaint_hires_of(low_res: str, hires_folder: str) -> str:
    """The Hi-Res splat Inpainting would blend with this Lo-Res one: the
    engine's own name match (_find_high_res_match), without reading the videos."""
    if not hires_folder or not os.path.isdir(hires_folder):
        return ""
    if os.path.normcase(os.path.normpath(hires_folder)) == os.path.normcase(os.path.normpath(os.path.dirname(low_res))):
        return ""
    stem = os.path.splitext(os.path.basename(low_res))[0]
    core = next((s for s in _SPLAT_SUFFIXES if stem.endswith(s)), None)
    if core is None:
        return ""
    with_dim = stem[: stem.rfind(core)]
    base = with_dim[: with_dim.rfind("_")] if "_" in with_dim else with_dim
    if not base:
        return ""
    # <base>_<width><core>: the clip's own hi-res, not a longer clip's (sweep 2026-10-14c)
    own = re.compile(re.escape(base) + r"_\d+" + re.escape(core) + r"\.(?:mp4|mkv|mov)$", re.IGNORECASE)
    hits = [m for ext in (".mp4", ".mov", ".mkv")
            for m in glob.glob(os.path.join(hires_folder, f"{glob.escape(base)}_*{core}{ext}"))
            if os.path.normcase(m) != os.path.normcase(low_res) and own.match(os.path.basename(m))]
    return hits[0] if hits else ""


def inpaint_finished_moves(values: dict, paths: List[str]) -> List[Tuple[str, str]]:
    """Inpainting's side: what its batch moves for a finished clip -- the Lo-Res
    splat and its .spsidecar into the input's finished/, its Hi-Res splat into
    the Hi-Res folder's."""
    hires = str(values.get("hires_blend_folder") or "")
    if hires and os.path.isfile(hires):
        hires = os.path.dirname(hires)
    out = []
    for p in paths:
        home = os.path.dirname(p)
        out.append((p, home))
        sc = os.path.splitext(p)[0] + ".spsidecar"
        if os.path.isfile(sc):
            out.append((sc, home))
        hi = inpaint_hires_of(p, hires)
        if hi:
            out.append((hi, hires))
    return out


def archived_rows(kind: str, values: dict) -> Tuple[List[str], List[str]]:
    """Show Finished (user, 2026-10-31): the clips this stage has finished and Resume moved
    into the finished levels below its input folder(s) (chapter_paths.finished_chain), found as
    its own list finds clips -- [(paths)], [(depth maps)] (Splatting's; [] elsewhere). A
    single file as the input has no archive."""
    from studio.chapter_paths import finished_chain

    def level(key):
        v = str(values.get(key) or "")
        return v if v and os.path.isdir(v) else ""
    paths: List[str] = []
    depths: List[str] = []
    seen = set()

    def add(p, d=""):
        k = os.path.normcase(os.path.abspath(p))
        if k not in seen:
            seen.add(k)
            paths.append(p)
            depths.append(d)
    if kind == "splatting":
        src, dep = level("input_source_clips"), level("input_depth_maps")
        if not src or not dep:
            return [], []
        dep_levels = finished_chain(dep)            # its map may be live still, or archived too
        for lv in finished_chain(src)[1:]:
            for d in dep_levels:
                for v, m in splat_pairs(dict(values, input_source_clips=lv, input_depth_maps=d)):
                    add(v, m)
        return paths, depths
    if kind in ("inpainting", "inpainting_v2"):
        lister = inpaint_clips if kind == "inpainting" else inpaint_v2_clips
        src = level("input_folder")
        for lv in finished_chain(src)[1:] if src else []:
            for v in lister(dict(values, input_folder=lv)):
                add(v)
        return paths, []
    if kind == "merging":
        src, mask = level("inpainted_folder"), level("mask_folder")
        masks = finished_chain(mask) if mask else [""]
        for lv in finished_chain(src)[1:] if src else []:
            for m in masks:
                for v in merge_clips(dict(values, inpainted_folder=lv, mask_folder=m)):
                    add(v)
        return paths, []
    return [], []


def frame_count(path: str, cache: Dict) -> int:
    """A clip's frame count from its header (clip_facts), cached by path and mtime:
    a rescan only opens new or changed files. 0 when unreadable."""
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return 0
    if key not in cache:
        cache[key] = clip_facts.read(path)[0]
    return cache[key]


def splat_panels(path: str) -> Tuple[int, int]:
    """(across, down): how many panels a splat's frame holds, by its name -- a _splatted2 is two
    side by side, a _splatted4 / _splatted2D a 2 x 2 grid; (1, 1) for anything else."""
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    if stem.endswith(("_splatted2", "_splatted2f")):
        return 2, 1
    if stem.endswith(("_splatted4", "_splatted4f", "_splatted2d", "_splatted2df")):
        return 2, 2
    return 1, 1


def clip_ratio(path: str, cache: Dict) -> str:
    """A clip's aspect-ratio class ("1.85:1") from its header (cv2: width x
    pixel aspect / height), cached by path and mtime; "" when unreadable
    (user, 2026-10-11: the shape beside each clip in the list). A splat's is one
    panel's -- the video's own shape, not the panels' together (user, 2026-10-14)."""
    return _clip_header(path, cache)[0]


def clip_size(path: str, cache: Dict) -> str:
    """One panel's size, "1184x640", from the same header read and cache as clip_ratio; "" when unreadable
    (user, 2026-12-11: Inpainting V2's estimate for any clip in the list, and for the whole list)."""
    _label, w, h = _clip_header(path, cache)
    return f"{w}x{h}" if w > 0 and h > 0 else ""


def _clip_header(path: str, cache: Dict) -> Tuple[str, int, int]:
    """(ratio class, panel width, panel height) from the clip's header, cached by path and mtime."""
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return "", 0, 0
    if key not in cache:
        label, pw, ph = "", 0, 0
        try:
            from studio.resolution_presets import ratio_class
            _n, w, h, sar = clip_facts.read(path)
            across, down = splat_panels(path)
            w, h = w / across, h / down
            label = (ratio_class(w * sar / h) or "") if w > 0 and h > 0 else ""
            pw, ph = (int(w), int(h)) if w > 0 and h > 0 else (0, 0)
        except Exception:
            label, pw, ph = "", 0, 0
        cache[key] = (label, pw, ph)
    return cache[key]


# ---------------------------------------------------------------------------

def _above_finished(folder: str) -> str:
    """The live level a finished/ level belongs to: `folder` with its trailing finished/ parts taken off."""
    from studio.chapter_paths import FINISHED
    d = os.path.normpath(folder)
    while os.path.basename(d).lower() == FINISHED and os.path.dirname(d) != d:
        d = os.path.dirname(d)
    return d


def bring_back_moves(kind: str, values: dict, rows: List[Tuple[str, str]]) -> List[Tuple[str, str]]:
    """Process Selected / Run Now on a Show Finished row (user, 2026-11-25: "Tick the clips ... first" with a
    finished clip ticked): what its Move to Finished took into finished/, as (file, the live folder it goes back
    to) -- the row's clip and the files of it at this stage, found in the finished/ levels below their own
    folders. `rows` are (path, depth) as the list has them (depth: Splatting's map, "" elsewhere). Old
    copies of the clip at another size (another splat width) stay where they are: only this clip's own files."""
    from studio.chapter_paths import FINISHED, finished_chain
    out: List[Tuple[str, str]] = []

    def add(f: str) -> None:
        if not f or not os.path.isfile(f) and not os.path.isdir(f):
            return
        home = _above_finished(os.path.dirname(f))
        if os.path.normcase(home) != os.path.normcase(os.path.normpath(os.path.dirname(f)))                 and all(os.path.normcase(f) != os.path.normcase(m[0]) for m in out):
            out.append((f, home))

    def beside(f: str, names) -> None:
        d = os.path.dirname(f)
        for n in names:
            add(os.path.join(d, n))

    def folder(key: str) -> str:
        v = str(values.get(key) or "")
        v = os.path.dirname(v) if v and os.path.isfile(v) else v
        return v if v and os.path.isdir(v) else ""

    def below(level: str) -> List[str]:
        return finished_chain(_above_finished(level))[1:] if level else []
    for path, depth in rows:
        stem = os.path.splitext(os.path.basename(path))[0]
        add(path)
        if kind == "splatting":
            beside(path, [stem + SIDECAR_EXT, stem + "_submask.mp4"])
            if depth:
                add(depth)
                beside(depth, [f"{stem}_depth{SIDECAR_EXT}"])
            side = _sidecar_folder(values)
            for d in below(side) if side and os.path.isdir(side) else []:
                add(os.path.join(d, f"{stem}_depth{SIDECAR_EXT}"))
        elif kind in ("inpainting", "inpainting_v2"):
            beside(path, [stem + ".spsidecar"])
            hires = folder("hires_blend_folder") if kind == "inpainting" else ""
            for d in below(hires):
                hi = inpaint_hires_of(path, d)
                if hi:
                    add(hi)
                    break
        elif kind == "merging":
            from core.common.sidecar_manager import find_video_by_core_name
            beside(path, [stem + ".fssidecar", stem + ".json"])
            core = merge_core_name(path)
            if not core:
                continue
            for d in below(folder("mask_folder")):
                for g in sorted(glob.glob(os.path.join(d, glob.escape(core) + "_*"))):
                    low = os.path.basename(g).lower()
                    if (os.path.isfile(g) and is_own_file(core, os.path.basename(g))
                            and ("_splatted" in low or low.endswith("_splat.mov") or "_mask." in low)):
                        add(g)
            for d in below(folder("original_folder")):
                o = find_video_by_core_name(d, core)
                if o:
                    add(o)
                    ostem = os.path.splitext(os.path.basename(o))[0]
                    beside(o, [ostem + ".fssidecar", ostem + ".json"])
                    break
    return out


def bring_back(queue, paths: List[str], toast=None, title: str = "Process Selected") -> Optional[List[str]]:
    """`paths` (rows of `queue`) with every Show Finished row's files moved back out of finished/ first (see
    bring_back_moves); the rows' new paths, in order -- None (and said why) when one wouldn't move. The list is
    read again after a move. A file already back at the live level stays; the archived copy is left alone."""
    archived = [p for p in paths if queue.is_archived(p)]
    if not archived:
        return list(paths)
    import shutil
    values = dict(queue._values_fn())
    depth_of = {queue._key(p): d for p, d in zip(queue._paths, queue._depths or [""] * len(queue._paths))}
    rows = [(p, depth_of.get(queue._key(p), "")) for p in archived]
    moved_to: Dict[str, str] = {}
    for src, home in bring_back_moves(queue._kind, values, rows):
        dest = os.path.join(home, os.path.basename(src))
        if not os.path.exists(dest):
            try:
                shutil.move(src, dest)
                logger.info("%s: %s back out of finished/ to run it again.", title, os.path.basename(src))
            except OSError as e:
                if toast is not None:
                    toast.emit("warning", "Couldn't bring it back",
                               f"{os.path.basename(src)} is still in finished/ (in use?): {e}")
                return None
        moved_to[queue._key(src)] = dest
    queue.rescan()
    return [moved_to.get(queue._key(p), p) for p in paths]


def move_pending(queue, toast=None) -> bool:
    """True (and said) while Upcoming Jobs' Move to Finished is still moving clips: a Start then
    would read the clips it's taking (bug sweep 2026-10-14c)."""
    if queue is not None and getattr(queue, "_moving", False):
        if toast is not None:
            toast.emit("info", "Moving clips", "Move to Finished is still moving clips; start again in a moment.")
        return True
    return False


class ClipQueue(QObject):
    """The list, rescanned (on its own thread) when a folder setting changes
    or Load Preview is pressed -- never while a job runs, so the job's clips
    stay listed with their bars even as the batch moves them to finished."""

    changed = Signal()
    #: the counts, shapes and sizes, which follow the rows: their own signal, so they don't rebuild every row (2026-12-31)
    factsChanged = Signal()
    #: the ticks (user, 2026-09-30): their own signal, so ticking a row does
    #: not hand the ListView a new model (every row rebuilt)
    checkedChanged = Signal()
    #: Move Selected to Finished is done: (moved clips, clips left behind)
    movedToFinished = Signal(int, "QVariantList")
    #: "Rerun in <stage before>" is done or refused: (target kind, ok, title, text) -- ok opens its page
    sentBack = Signal(str, bool, str, str)
    _sig_done = Signal(object)
    _sig_frames = Signal(object)
    _sig_moved = Signal(object)
    _sig_sent = Signal(object)

    def __init__(self, kind: str, values_fn: Callable[[], dict], parent=None):
        super().__init__(parent)
        self._kind = kind                      # "splatting" | "merging" | "depthcrafter" | "inpainting" | "inpainting_v2"
        self._values_fn = values_fn
        self._paths: List[str] = []
        self._depths: List[str] = []
        self._fx: List[List[bool]] = []
        self._fx_cache: Dict = {}
        self._frames: List[int] = []
        self._frames_cache: Dict = {}
        self._ratios: List[str] = []
        self._sizes: List[str] = []     # one panel's "WxH" per row, "" until read (V2's estimate)
        self._ratio_cache: Dict = {}
        self._hold = False
        self._stale = False     # a rescan was asked for while held: do it on release (#28)
        self._fx_stale = False  # ...or only the badges (a sidecar saved mid-job)
        self._running = False
        self._again = False
        self._timer = QTimer(self, singleShot=True, interval=250, timeout=self._start)
        self._checked: set = set()           # normcased paths of the ticked clips
        self._moving = False
        # Show Finished (user, 2026-10-31): the clips Resume moved into finished/, listed after
        # the others for "Rerun in <stage before>" only -- never processed or moved from here
        self._show_finished = False
        self._archived: set = set()          # normcased paths of those rows
        self._made: List[bool] = []          # Inpainting V2: per row, its V2 inpaint made already
        self._pending_ticks: Optional[set] = None    # ticks for the next scan (a send from the stage after)
        # A Resolve marker colour (marker_mode, 2026-12-05): the colour's clips by chapter, each row's chapter
        self._marker_fn: Optional[Callable[[], Optional[list]]] = None
        self._groups: List[dict] = []
        self._row_group: List[int] = []
        self._chain = (False, 0, 0)
        self._sig_done.connect(self._on_done)
        self._sig_frames.connect(self._on_frames)
        self._sig_moved.connect(self._on_moved)
        self._sig_sent.connect(self._on_sent)

    clips = Property("QVariantList", lambda self: [os.path.basename(p) for p in self._paths], notify=changed)
    clipPaths = Property("QVariantList", lambda self: list(self._paths), notify=changed)
    clipFx = Property("QVariantList", lambda self: [list(f) for f in self._fx], notify=changed)
    #: a clip in the list is Inpainting V2's (merge_fx's eleventh flag): Merging shows Local Color Match only then
    #: (user, 2026-11-25) -- worked out here, not by QML walking clipFx (a Python list there is N x N)
    anyV2 = Property(bool, lambda self: any(len(f) > 10 and f[10] for f in self._fx), notify=changed)
    #: Inpainting V2: per row, whether its V2 inpaint is there already, from any session (its row green)
    clipMade = Property("QVariantList", lambda self: list(self._made), notify=changed)
    def _upscales(self) -> List[bool]:
        return []

    #: per row: its depth map is there at 1x and can go up to 2x (a tab's own list says so; 2026-12-23). A method behind
    #: it, as canShowFinished: a Property defined again in a subclass crashes Qt when the page loads
    clipUpscale = Property("QVariantList", lambda self: self._upscales(), notify=changed)
    #: each clip's frame count (user, 2026-09-27); 0 until counted / unreadable
    clipFrames = Property("QVariantList", lambda self: list(self._frames), notify=factsChanged)
    #: each clip's aspect-ratio class, "1.85:1" (user, 2026-10-11); "" until read / unreadable
    clipRatios = Property("QVariantList", lambda self: list(self._ratios), notify=factsChanged)
    #: each clip's size, one panel's "1184x640" (user, 2026-12-11: V2's estimate per clip); "" until read
    clipSizes = Property("QVariantList", lambda self: list(self._sizes), notify=factsChanged)
    #: the rows say that size (user, 2026-12-22: "the resolution of the low res splat it will be inpainting"): the
    #: inpainters' lists, V1, V2 and M2S -- their clips are the low-res splats
    showSizes = Property(bool, lambda self: self._kind not in ("splatting", "depthcrafter", "merging"), constant=True)
    #: each row: one Resume moved into finished/ (Show Finished)
    clipArchived = Property("QVariantList", lambda self: [self._key(p) in self._archived for p in self._paths],
                            notify=changed)
    #: on a marker colour: each row's chapter ("" otherwise)
    clipChapters = Property("QVariantList", lambda self: self._chapters_of_rows(), notify=changed)
    markerMode = Property(bool, lambda self: bool(self._groups), notify=changed)

    def _chapters_of_rows(self) -> List[str]:
        if not self._groups:
            return [""] * len(self._paths)
        return [self._groups[g]["name"] if 0 <= g < len(self._groups) else "" for g in self._row_group]

    def set_marker_source(self, fn: Callable[[], Optional[list]]) -> None:
        """marker_mode.attach: while the stage is on a marker colour, `fn` gives its clips by chapter."""
        self._marker_fn = fn

    def by_chapter(self, paths: List[str]) -> List[Tuple[int, str, List[str]]]:
        """On a marker colour: `paths` (rows of this list) by chapter, in chapter order --
        [(chapter key, chapter name, paths)]; a path not listed here is left out."""
        where = {self._key(p): g for p, g in zip(self._paths, self._row_group)}
        out: Dict[int, List[str]] = {}
        for p in paths:
            g = where.get(self._key(p))
            if g is not None and 0 <= g < len(self._groups):
                out.setdefault(g, []).append(p)
        return [(self._groups[g]["key"], self._groups[g]["name"], out[g]) for g in sorted(out)]

    # A marker colour's run, chapter by chapter (marker_run; user, 2026-12-05: "the batch progress only shows the clips
    # in the single chapter ... when they complete they go back to blank"): whether one is going, how many of its
    # clips came before this chapter, how many in all -- Upcoming Jobs counts the whole run and keeps its done rows
    chainActive = Property(bool, lambda self: self._chain[0], notify=changed)
    chainBase = Property(int, lambda self: self._chain[1], notify=changed)
    chainTotal = Property(int, lambda self: self._chain[2], notify=changed)

    def set_chain(self, active: bool, base: int, total: int) -> None:
        chain = (bool(active), int(base), int(total))
        if chain != self._chain:
            self._chain = chain
            self.changed.emit()

    @Slot()
    def clearChain(self) -> None:
        """An ordinary run starts: the last colour's counts go."""
        self.set_chain(False, 0, 0)

    def by_group(self, paths: List[str]) -> List[Tuple[int, str, List[str], dict]]:
        """by_chapter with each group's own folder fields: a chapter whose marked clips lie at different finished
        levels is a group per level (marker_mode.groups), each run with its own folders (2026-12-05)."""
        where = {self._key(p): g for p, g in zip(self._paths, self._row_group)}
        out: Dict[int, List[str]] = {}
        for p in paths:
            g = where.get(self._key(p))
            if g is not None and 0 <= g < len(self._groups):
                out.setdefault(g, []).append(p)
        return [(self._groups[g]["key"], self._groups[g]["name"], out[g], dict(self._groups[g].get("values") or {}))
                for g in sorted(out)]

    def chapter_values(self, key: int) -> Optional[dict]:
        """On a marker colour: the folder fields of chapter `key` ({}: the stage's own -- a colour matched by
        name), None when it isn't one of the colour's."""
        return next((dict(g["values"]) for g in self._groups if g["key"] == key), None)

    def _can_show_finished(self) -> bool:
        from studio.send_back import PREV
        return self._kind in PREV

    #: the lists with a stage before them offer Show Finished
    canShowFinished = Property(bool, lambda self: self._can_show_finished(), constant=True)
    showFinished = Property(bool, lambda self: self._show_finished, notify=changed)

    @Slot(bool)
    def setShowFinished(self, on: bool) -> None:
        if bool(on) == self._show_finished:
            return
        self._show_finished = bool(on)
        self.changed.emit()
        self.rescan()

    def is_archived(self, path: str) -> bool:
        return self._key(path) in self._archived

    # ---- the ticks: Process Selected, Move Selected to Finished (user, 2026-09-30)

    @staticmethod
    def _key(path: str) -> str:
        return os.path.normcase(os.path.abspath(path))

    def _get_checked(self) -> list:
        return [self._key(p) in self._checked for p in self._paths]

    checked = Property("QVariantList", _get_checked, notify=checkedChanged)
    checkedCount = Property(int, lambda self: sum(self._get_checked()), notify=checkedChanged)
    moving = Property(bool, lambda self: self._moving, notify=checkedChanged)

    def checked_paths(self, finished_too: bool = False) -> List[str]:
        """The ticked clips, in the list's order -- not Show Finished's rows: a run never takes those. `finished_too`:
        theirs as well (Inpainting V2's Process Selected brings them back out of finished/ first, 2026-11-25)."""
        return [p for p in self._paths if self._key(p) in self._checked
                and (finished_too or self._key(p) not in self._archived)]

    def frames_of(self, paths, cap: int = -1) -> List[Tuple[str, int]]:
        """[(path, frames)] for a run's clips: the list's own counts, else the header's; at most
        `cap` each when it is set (Process Length). For the batch's ETA (job_stats.batch_begin)."""
        known = {self._key(p): f for p, f in zip(self._paths, self._frames)}
        out = []
        for p in paths:
            if self._key(p) in self._archived:      # Show Finished's rows: not the run's
                continue
            n = known.get(self._key(p)) or frame_count(p, self._frames_cache)
            out.append((p, min(n, cap) if cap and cap > 0 else n))
        return out

    @Slot(str, bool)
    def setChecked(self, path: str, on: bool) -> None:
        key = self._key(path)
        if on and key not in self._checked:
            self._checked.add(key)
        elif not on and key in self._checked:
            self._checked.discard(key)
        else:
            return
        self.checkedChanged.emit()

    @Slot("QVariantList", bool)
    def setCheckedMany(self, paths, on: bool) -> None:
        """Shift+click (a tester, 2026-10-29): a run of rows ticked or unticked at once, one change."""
        keys = {self._key(str(p)) for p in paths or []}
        before = set(self._checked)
        if on:
            self._checked |= keys
        else:
            self._checked -= keys
        if self._checked != before:
            self.checkedChanged.emit()

    @Slot()
    def checkAll(self) -> None:
        self._checked = {self._key(p) for p in self._paths}
        self.checkedChanged.emit()

    @Slot()
    def checkNone(self) -> None:
        self._checked = set()
        self.checkedChanged.emit()

    def _prune_checked(self) -> None:
        """A clip that left the list (moved, renamed) is no longer ticked."""
        listed = {self._key(p) for p in self._paths}
        if self._checked - listed:
            self._checked &= listed
        self.checkedChanged.emit()

    @Slot()
    def moveCheckedToFinished(self) -> None:
        """The ticked clips -- and what a batch would move with each -- into
        their folders' finished/, as if processed; they leave the list at once.
        Never while a job holds the list. The preview lets go of its readers
        first (Windows won't move an open file); the one it showed, if moved,
        is cleared rather than reloaded."""
        self._move_to_finished(lambda p: self._key(p) in self._checked)

    @Slot(str)
    def moveToFinished(self, path: str) -> None:
        """One clip's right-click Move to Finished (user, 2026-10-10): as the
        ticked clips' move, for that clip alone."""
        key = self._key(path)
        self._move_to_finished(lambda p: self._key(p) == key)

    @Slot(str, result=str)
    def depthOf(self, path: str) -> str:
        """Splatting: the depth map listed with this clip ("" if none was found)."""
        key = self._key(path)
        for p, d in zip(self._paths, self._depths or []):
            if self._key(p) == key:
                return d or ""
        return ""

    @Slot(str, "QVariantMap", result="QVariantMap")
    def sendPlan(self, path: str, chapter) -> dict:
        """"Send to <next stage>" (user, 2026-10-11): what the next stage loads for
        this finished clip (studio.send_on.plan); `chapter` is the next stage's
        chapter paths when this one is on a chapter."""
        from studio import send_on
        try:
            kind = "inpainting" if self._kind == "inpainting_v2" else self._kind     # V2 hands on as V1 does
            return send_on.plan(kind, path, dict(self._values_fn()), dict(chapter or {}))
        except Exception as e:
            logger.exception("Send to the next stage: no plan for %s", path)
            return {"error": str(e)}

    def _values_for(self, path: str) -> dict:
        """The folder fields a row's clip goes with: the stage's own, and on a marker colour its chapter's over them
        (user, 2026-12-05: "cant play the newly inpainted clips" -- the stage's own Output, which a colour leaves as
        it was, held no result, and the moved splat was played instead: "It isn't there any more")."""
        values = dict(self._values_fn())
        if self._groups:
            k = self._key(path)
            for p, g in zip(self._paths, self._row_group):
                if self._key(p) == k and 0 <= g < len(self._groups):
                    values.update(self._groups[g].get("values") or {})
                    break
        return values

    @staticmethod
    def _or_moved(path: str) -> str:
        """`path`, or its copy one finished/ down when the job has just moved it there (Resume)."""
        if path and not os.path.exists(path):
            moved = os.path.join(os.path.dirname(path), "finished", os.path.basename(path))
            if os.path.exists(moved):
                return moved
        return path

    def _related(self, path: str) -> list:
        """The files that go with this row's clip at this stage, as [(kind, path)], whether or not
        they are there: what "Play ..." and "Open ... in Explorer" offer."""
        values = self._values_for(path)
        if self._kind == "depthcrafter":
            return [("Image Sequence Folder" if os.path.isdir(path) else "Source Clip", path)]
        if self._kind == "splatting":
            return [("Source Clip", path), ("Depth Map", self.depthOf(path))]
        if self._kind == "inpainting":
            hires = str(values.get("hires_blend_folder") or "")
            return [("Lo-Res Splat", path),
                    ("Hi-Res Splat", hires if os.path.isfile(hires) else inpaint_hires_of(path, hires))]
        if self._kind == "inpainting_v2":
            # its inpainted clip too, once there (user, 2026-11-24: play a clip done while the batch goes on)
            from studio.send_on import inpainted_of
            # V2's own inpaint only, never a V1 one of the same clip (user, 2026-11-25)
            return [("Splat", path), ("Inpainted Clip", inpainted_of(path, values, v2_only=True))]
        return [("Inpainted Clip", path)] + [(text[len("Play "):] if text.startswith("Play ") else text, p)
                                             for text, p in merge_related(values, path)]

    def _play_input(self, path: str) -> str:
        """What a row's still plays before the clip's job: the stage's main input -- the row's clip, but
        Splatting's depth map (user, 2026-11-30), when it's a video that's there."""
        if self._kind == "splatting":
            depth = self.depthOf(path)
            if depth and os.path.isfile(depth) and os.path.splitext(depth)[1].lower() in (
                    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"):
                return depth
        return self._or_moved(path)

    def _play_result(self, path: str) -> str:
        """What the stage has made from the row's clip, "" until it's there (send_on.stage_result)."""
        from studio.send_on import stage_result
        return stage_result(self._kind, path, self._values_for(path))

    @Slot(str, result="QVariantMap")
    def thumbPlay(self, path: str) -> dict:
        """What a row's still plays (JobQueue.thumbPlays; user, 2026-11-25 for Inpainting V2, 2026-11-30 for every
        list): {"input": the stage's input, "result": what the stage made of it ("" until then), "done"}. Before
        the clip's job its input -- DepthCrafter's source clip, Splatting's depth map, Inpainting's Lo-Res splat,
        Merging's inpainted clip -- after it the stage's own result, this run's or any before. Looked up at the
        hover / click only (a folder listing; never one per row), so a clip that finished a moment ago plays
        its result before the list rescans."""
        if not path:
            return {"input": "", "result": "", "done": False}
        inp = path
        try:
            inp = self._play_input(path) or path
        except Exception:
            logger.debug("Still's play: no input looked up for %s", path, exc_info=True)
        result = ""
        try:
            result = self._play_result(path) or ""
        except Exception:
            logger.debug("Still's play: no result looked up for %s", path, exc_info=True)
        return {"input": inp, "result": result, "done": bool(result)}

    @Slot(str, result=str)
    def thumbPlayPath(self, path: str) -> str:
        """thumbPlay's file: the result once there, else the input."""
        p = self.thumbPlay(path)
        return p["result"] or p["input"]

    @Slot(str, result="QVariantList")
    def playables(self, path: str) -> list:
        """A row's "Play ..." items (user, 2026-10-10): the files that go with this
        clip at this stage, as [{text, path}] -- only those that are there."""
        out = []
        for kind, p in self._related(path):
            # a video or a folder only: a .npz depth map went to whatever Windows opens that with
            # (bug sweep 2026-10-14c)
            if p and os.path.exists(p) and (os.path.isdir(p) or os.path.splitext(p)[1].lower() in
                                            (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v")):
                out.append({"text": "Open " + kind if os.path.isdir(p) else "Play " + kind, "path": p})
        return out

    @Slot(str, result="QVariantList")
    def explorables(self, path: str) -> list:
        """A row's "Open ... in Explorer" items (user, 2026-10-18): each file that goes with the
        clip, selected in Explorer -- any kind of file (a .npz depth map too), only those there."""
        return [{"text": f"Open {kind} in Explorer", "path": p}
                for kind, p in self._related(path) if p and os.path.exists(p)]

    def _let_go_elsewhere(self):
        """The other stages' previews let go of their clips before a move (GpuJobs.let_go_of_files):
        [(preview, done)], [] without a GpuJobs."""
        owner = self.parent()
        jobs = getattr(owner, "jobs", None) or getattr(owner.parent() if owner is not None else None, "jobs", None)
        if jobs is None or not hasattr(jobs, "let_go_of_files"):
            return []
        try:
            return jobs.let_go_of_files(owner)
        except Exception:
            logger.exception("The other previews could not let go before a move")
            return []

    @staticmethod
    def _wait_let_go(released) -> None:
        from studio.gpu_jobs import GpuJobs
        GpuJobs.wait_let_go(released)

    @staticmethod
    def _put_back(released) -> None:
        from studio.gpu_jobs import GpuJobs
        GpuJobs.put_back(released)

    def _move_to_finished(self, wanted) -> None:
        if self._hold or self._moving:
            return
        rows = [(p, d) for p, d in zip(self._paths, self._depths or [""] * len(self._paths))
                if wanted(p) and self._key(p) not in self._archived]      # finished already
        if not rows:
            return
        values = dict(self._values_fn())
        listed = [p for p, _ in rows]
        moves = (splat_finished_moves(values, rows) if self._kind == "splatting"
                 else dc_finished_moves(listed) if self._kind in ("depthcrafter", "inpainting_v2")
                 else inpaint_finished_moves(values, listed) if self._kind == "inpainting"
                 else merge_finished_moves(values, listed))
        owner = self.parent()
        current = ""
        try:
            if owner is not None and owner.property("loaded"):
                paths, idx = list(owner.property("clipPaths") or []), int(owner.property("videoIndex") or 0)
                current = paths[idx] if 0 <= idx < len(paths) else ""
        except Exception:
            current = ""
        self._moving = True
        self.checkedChanged.emit()
        released = self._let_go_elsewhere()      # another stage's preview may have these clips open

        def work():
            from core.common.file_organizer import move_files_to_finished
            self._wait_let_go(released)
            try:
                # up to 15 s for a file something else has open a moment (a tester, 2026-11-17)
                move_files_to_finished(moves, logger=logger, wait_before_move=0.3, max_retries=30, retry_delay=0.5)
            except Exception:
                logger.exception("Move Selected to Finished failed")
            self._sig_moved.emit((rows, current, released))

        def go():
            threading.Thread(target=work, name=f"{self._kind}-move-finished", daemon=True).start()
        release = getattr(owner, "release_for_job", None)
        if release is not None:
            release(go)
        else:
            go()

    def _on_moved(self, out) -> None:
        rows, current, released = out if len(out) == 3 else (*out, [])
        self._moving = False
        self._put_back(released)
        from core.common.file_holders import holders
        left = []
        for p, _ in rows:
            if os.path.exists(p):
                who = holders(p)            # who has it open, when Windows can say
                left.append(os.path.basename(p) + (f" (open in {', '.join(who)})" if who else ""))
        moved = len(rows) - len(left)
        owner = self.parent()
        if owner is not None:
            if current and not os.path.exists(current):
                # the clip on screen went to finished: nothing to come back to
                if hasattr(owner, "_resume_after_job"):
                    owner._resume_after_job = False
                if hasattr(owner, "clear"):
                    owner.clear()
            if hasattr(owner, "restore_after_job"):
                owner.restore_after_job()
        logger.info("Move Selected to Finished: %d clip(s) moved%s.", moved,
                    f", {len(left)} left (in use?): {', '.join(left)}" if left else "")
        self.movedToFinished.emit(moved, left)
        self.checkedChanged.emit()
        self._timer.stop()
        self._start()                   # the list again now: the moved clips leave it

    # ---- "Rerun in <stage before>" (user, 2026-10-31; studio.send_back)

    def want_ticks(self, paths) -> None:
        """The stage after sent these clips back: the list read again, and just these ticked."""
        self._pending_ticks = {self._key(str(p)) for p in paths or []}
        self._timer.stop()
        if self._running:
            self._again = True
        elif not self._hold:
            self._start()

    #: the stage before's input folders a rerun puts the clips back into (send_back's plans)
    _BACK_INPUTS = {"splatting": ("input_source_clips", "input_depth_maps"),
                    "inpainting": ("input_folder",), "inpainting_v2": ("input_folder",)}

    def _follow_chapter(self, target: str, target_ctl, paths=()) -> None:
        """The stage before onto the clips' chapter when its own input folders aren't there (user, 2026-11-24:
        V2's Rerun in Splatting said "Set Splatting's Input Source Clips and Input Depth Maps folders first" while
        Splatting still had its first-run folders): it picks the chapter as a pick on its page would. The chapter
        is this stage's, or -- this stage on folders set by hand -- the one whose output for the stage before
        holds the clips (<project>/SM Splats/Chapter 6/lowres/finished/x.mp4: Splatting's Chapter 6). Folders it
        has that are there are left alone."""
        keys = self._BACK_INPUTS.get(target)
        if not keys or not hasattr(target_ctl, "pickChapter"):
            return
        try:
            values = dict(target_ctl._values())
            if all(str(values.get(k) or "") and os.path.exists(str(values.get(k))) for k in keys):
                return
            target_ctl.refreshChapters()
            chapters = list(getattr(target_ctl, "_chapters", None) or [])
            nums = {c.get("num") for c in chapters}
            num = getattr(self.parent(), "_chapter_num", -1)
            if not isinstance(num, int) or num not in nums:
                num = self._chapter_holding(target, target_ctl, chapters, paths)
            if num is None or num < 0 or getattr(target_ctl, "_chapter_num", -1) == num:
                return
            logger.info("Rerun: %s had no input folders; it takes chapter %d, the clips'.", target, num)
            target_ctl.pickChapter(num)
        except Exception:
            logger.exception("Rerun: %s couldn't take the chapter", target)

    @staticmethod
    def _chapter_holding(target: str, target_ctl, chapters, paths):
        """The chapter whose `target` output folder holds the first clip of `paths` (its deepest match), or None."""
        shell = getattr(target_ctl, "_shell", None)
        clip = next((str(p) for p in paths or () if p), "")
        if shell is None or not clip:
            return None
        here = os.path.normcase(os.path.abspath(clip))
        best, best_len = None, -1
        for c in chapters:
            out = str((shell.stagePaths(target, c.get("num"), c.get("name", "")) or {}).get("output") or "")
            if not out:
                continue
            out = os.path.normcase(os.path.abspath(out)).rstrip("\\/")
            if here.startswith(out + os.sep) and len(out) > best_len:
                best, best_len = c.get("num"), len(out)
        return best

    @Slot(str, "QVariantList", QObject)
    def sendBack(self, target: str, paths, target_ctl) -> None:
        """These rows back to the stage before (`target`, its controller `target_ctl`):
        send_back.plan, its moves off the UI thread once this stage's preview has let go of
        its files, then the stage before takes the clips (takeBack) and this list is read again."""
        from studio import send_back
        title = "Couldn't send them back"
        if self._hold or self._moving:
            self.sentBack.emit(target, False, title, "Wait for this stage's job to finish, then try again.")
            return
        if target_ctl is None or bool(target_ctl.property("busy")):
            self.sentBack.emit(target, False, f"{send_back.TITLES.get(target, target)} is busy",
                               "Wait for its job to finish, then try again.")
            return
        self._follow_chapter(target, target_ctl, [str(p) for p in paths or []])
        try:
            tv = dict(target_ctl._values())
            plan = send_back.plan(self._kind, target, [str(p) for p in paths or []], dict(self._values_fn()), tv)
        except Exception as e:
            logger.exception("Rerun: no plan for %s", paths)
            plan = {"error": str(e)}
        if plan.get("error"):
            self.sentBack.emit(target, False, title, plan["error"])
            return
        self._moving = True
        self.checkedChanged.emit()
        owner = self.parent()
        try:
            if owner is not None and owner.property("loaded"):
                shown, idx = list(owner.property("clipPaths") or []), int(owner.property("videoIndex") or 0)
                plan["shown"] = shown[idx] if 0 <= idx < len(shown) else ""
        except Exception:
            plan["shown"] = ""

        released = []

        def work():
            self._wait_let_go(released)
            plan["released"] = released
            try:
                plan["failed"] = send_back.apply(plan, logger)
            except Exception as e:
                logger.exception("Rerun: the moves failed")
                plan["failed"] = [str(e)]
            self._sig_sent.emit((plan, target_ctl))

        def go():
            threading.Thread(target=work, name=f"{self._kind}-send-back", daemon=True).start()
        if not plan.get("moves") and not plan.get("aside"):
            self._on_sent((plan, target_ctl))      # Resume off: nothing to move
            return
        released.extend(self._let_go_elsewhere())     # another stage's preview may have these files open
        release = getattr(owner, "release_for_job", None)
        if release is not None:
            release(go)
        else:
            go()

    def _on_sent(self, out) -> None:
        plan, target_ctl = out
        self._moving = False
        self._put_back(plan.pop("released", None))
        self.checkedChanged.emit()
        owner = self.parent()
        if owner is not None and (plan.get("moves") or plan.get("aside")):
            shown = plan.get("shown") or ""
            if shown and not os.path.exists(shown):
                # the clip on screen went back to the stage before: nothing to come back to
                if hasattr(owner, "_resume_after_job"):
                    owner._resume_after_job = False
                if hasattr(owner, "clear"):
                    owner.clear()
            if hasattr(owner, "restore_after_job"):
                owner.restore_after_job()
        failed = plan.get("failed") or []
        if failed:
            self.sentBack.emit(plan["target"], False, "Some files are in use",
                               ", ".join(failed) + " -- couldn't be moved. Close what has them open, then try again.")
        else:
            own = dict(plan.get("own_fields") or {})
            setter = getattr(owner, "_set", None)
            if own and setter is not None:
                # this stage reads where the rerun writes (send_back._to_splatting)
                for key, value in own.items():
                    setter(key, os.path.normpath(str(value)))
                if hasattr(owner, "save"):
                    owner.save()
            target_ctl.takeBack(plan)
            self.sentBack.emit(plan["target"], True, "", "")
        self._timer.stop()
        self._start()                   # this list again: what moved leaves or comes back

    @Slot()
    def rescan(self) -> None:
        if not self._hold:
            self._timer.start()
        else:
            self._stale = True

    @Slot()
    def refreshFx(self) -> None:
        """A sidecar may have been saved: the badges again (the same clips)."""
        if self._hold:
            self._fx_stale = True   # re-read when the job lets go (#28)
            return
        if (self._depths if self._kind == "splatting" else self._paths):
            fx = self._all_badges(dict(self._values_fn()))
            if fx or self._fx:
                self._fx = fx
                self.changed.emit()

    def _all_badges(self, values: dict) -> list:
        """_badges for every row; on a marker colour each chapter's rows with that chapter's folders."""
        if not self._groups:
            return self._badges(values)
        paths, depths = self._paths, self._depths
        out: List = [[] for _ in paths]
        try:
            for gi, g in enumerate(self._groups):
                rows = [i for i, r in enumerate(self._row_group) if r == gi]
                if not rows:
                    continue
                self._paths = [paths[i] for i in rows]
                if self._kind == "splatting":
                    self._depths = [depths[i] if i < len(depths) else "" for i in rows]
                v = dict(values)
                v.update(g.get("values") or {})
                fx = self._badges(v)
                for j, i in enumerate(rows):
                    if j < len(fx):
                        out[i] = fx[j]
        finally:
            self._paths, self._depths = paths, depths
        return out if any(out) else []

    def _badges(self, values: dict) -> list:
        """The rows' badges (fx), read on the GUI thread; a stage's own queue may give its own (2026-11-29)."""
        return (splat_fx(values, self._depths, self._fx_cache, self._paths) if self._kind == "splatting"
                else merge_fx(values, self._paths) if self._kind == "merging"
                else inpaint_v2_fx(values, self._paths) if self._kind == "inpainting_v2"
                else [])                    # DepthCrafter / Inpainting: no badges

    def hold(self, on: bool) -> None:
        """A job is running: keep the list as it is. When it is let go the
        folders are read again -- the clips the batch moved to finished leave
        the list, as DepthCrafter's always did (a tester, 2026-10-29: Splatting's
        and Merging's list didn't update after a job; audit #28 had kept the
        finished job's rows until something asked)."""
        was, self._hold = self._hold, bool(on)
        if was and not self._hold:
            self._stale = self._fx_stale = False
            self._timer.start()

    def _start(self) -> None:
        if self._running:
            self._again = True
            return
        self._running = True
        values = dict(self._values_fn())
        groups = None
        if self._marker_fn is not None:
            try:
                groups = self._marker_fn()
            except Exception:
                logger.debug("Marker groups failed", exc_info=True)
        # the colour's groups only when there are any: a list of its own may keep the one-argument _scan (the M2SVid
        # list's, personal/m2svid -- it raised on the second, 2026-12-05)
        threading.Thread(target=self._scan, args=(values,) if groups is None else (values, groups),
                         name=f"{self._kind}-clip-queue",
                         daemon=True).start()

    def _scan(self, values: dict, groups: Optional[list] = None) -> None:
        if groups is None:
            paths, depths, archived, made = self._scan_one(values)
            row_group: List[int] = []
            groups = []
        else:
            # a marker colour: each chapter's folders read as the stage would read them, its marked clips kept
            from core.resolve.markers import clip_stem
            paths, depths, archived, made, row_group = [], [], [], [], []
            for gi, g in enumerate(groups):
                v = dict(values)
                v.update(g.get("values") or {})
                gp, gd, ga, gm = self._scan_one(v)
                stems = g.get("stems") or {}
                # one row per marked clip: its NEWEST file in the folder (user, 2026-12-05: "i only splatted 16
                # clips but inpainting sees 27" -- today's splats were saved as "<name> (2)" beside last month's,
                # and both carry the clip's name)
                best: Dict[str, Tuple[int, float]] = {}
                for i, path in enumerate(gp):
                    st = clip_stem(path)
                    if st not in stems:
                        continue
                    try:
                        mt = os.path.getmtime(path)
                    except OSError:
                        mt = 0.0
                    if st not in best or mt >= best[st][1]:
                        best[st] = (i, mt)
                keep = {i for i, _mt in best.values()}
                for i, path in enumerate(gp):
                    if i not in keep:
                        continue
                    paths.append(path)
                    row_group.append(gi)
                    if self._kind == "splatting":
                        depths.append(gd[i] if i < len(gd) else "")
                    if i < len(gm):
                        made.append(gm[i])
                archived.extend(a for a in ga if clip_stem(a) in stems)
        self._sig_done.emit((paths, depths, archived, made, row_group, groups))
        # then the frame counts: the list shows first, the numbers follow
        frames = [frame_count(p, self._frames_cache) for p in paths]
        ratios = [clip_ratio(p, self._ratio_cache) for p in paths]
        sizes = [clip_size(p, self._ratio_cache) for p in paths]       # the same header read, cached
        clip_facts.save()
        self._sig_frames.emit((paths, frames, ratios, sizes))

    def _scan_one(self, values: dict):
        """One folder set's rows: (paths, depths, archived, made)."""
        try:
            if self._kind == "splatting":
                pairs = splat_pairs(values)
                paths, depths = [p for p, _ in pairs], [d for _, d in pairs]
            elif self._kind == "depthcrafter":
                paths, depths = dc_clips(values), []
            elif self._kind == "inpainting":
                paths, depths = inpaint_clips(values), []
            elif self._kind == "inpainting_v2":
                paths, depths = inpaint_v2_clips(values), []
            else:
                paths, depths = merge_clips(values), []
        except Exception:
            logger.debug("Clip list scan failed", exc_info=True)
            paths, depths = [], []
        archived: List[str] = []
        if self._show_finished:
            try:
                live = {self._key(p) for p in paths}
                fin, fin_depths = archived_rows(self._kind, values)
                for i, p in enumerate(fin):
                    if self._key(p) not in live:
                        archived.append(p)
                        paths = paths + [p]
                        if self._kind == "splatting":
                            depths = depths + [fin_depths[i] if i < len(fin_depths) else ""]
            except Exception:
                logger.debug("Show Finished scan failed", exc_info=True)
        if self._kind == "splatting" and paths:
            # the badges are read again on the GUI thread (_on_done), where 133 clips' sidecars and maps held Studio up
            # for 1.7 s the first time: read here first, they are in _fx_cache by then (user, 2026-12-31)
            try:
                rows = list(zip(paths, depths))
                splat_fx(values, [d for _p, d in rows], self._fx_cache, [p for p, _d in rows])
            except Exception:
                logger.debug("Reading the badges ahead failed", exc_info=True)
        made: List[bool] = []
        if self._kind == "inpainting_v2":         # a V2 inpaint of it there already: its row green (2026-11-25)
            try:
                from studio.send_on import v2_made
                made = v2_made(paths, values)
            except Exception:
                logger.debug("V2's made-before scan failed", exc_info=True)
        return paths, depths, archived, made

    def _on_done(self, out) -> None:
        self._running = False
        if self._hold:
            self._stale = True      # what it found is shown after the job (#28)
        else:
            if out[0] != self._paths:
                self._frames = []           # the new clips' counts follow
                self._ratios = []           # ...and their shapes
                self._sizes = []
            self._paths, self._depths = out[0], out[1]
            self._archived = {self._key(p) for p in (out[2] if len(out) > 2 else [])}
            self._made = list(out[3]) if len(out) > 3 else []
            self._row_group = list(out[4]) if len(out) > 4 else []
            self._groups = list(out[5]) if len(out) > 5 else []
            if self._pending_ticks is not None and not self._again:
                # a send from the stage after (send_back): its clips ticked, the rest not
                self._checked = set(self._pending_ticks)
                self._pending_ticks = None
            self._prune_checked()
            # the badges read here, not on the scan's thread: a sidecar saved
            # while the scan ran must not be overwritten by what it saw first
            self._fx = self._all_badges(dict(self._values_fn()))
            clip_thumbs.note_order(self._paths)
            self.changed.emit()
            self.factsChanged.emit()
        if self._again:
            self._again = False
            self._start()

    def _on_frames(self, out) -> None:
        paths, frames = out[0], out[1]
        ratios = out[2] if len(out) > 2 else []
        sizes = out[3] if len(out) > 3 else []
        # the counts of the clips listed now land even while a job holds the
        # list (#28: Splatting's H / L bars divide by them, and never filled)
        if paths == self._paths:
            self._frames = frames
            self._ratios = ratios
            self._sizes = sizes
            self.factsChanged.emit()
