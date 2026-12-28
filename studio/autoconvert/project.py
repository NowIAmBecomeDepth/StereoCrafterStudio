"""project.py -- the one flat project folder an Auto Convert run works in (Auto Convert, 2026-11-16).

The user's choice: one project folder, no chapter folders, so a conversion is a single click.
The folder holds one folder per stage, named as core.ui.chapters names a new project's
(chapters.DEFAULT_NAMES -- what stage_dirs() would make), so chapters' own keyword matching
finds every one of them and the project is a FLAT unit with its WHOLE entry:

    <project>/
        Source Clips/      Scene Cut writes the clips here; DepthCrafter reads them
        DepthMaps/         DepthCrafter's maps, the clips' sidecars (Prepare writes them)
        Splats/hires/      Splatting's two outputs
        Splats/lowres/
        Inpainted/         Inpainting V1's
        Merged/            Merging's
        .studio_autorun.json   the run file (journal.py)

Each stage moves what it has used one "finished" level down (core.ui.job_handoff
resolve_subfolder), so a clip's file may sit one or two levels below where it was made:
clip_outputs() looks along the whole finished chain, with the same naming functions the
stages' own lists (studio.clip_queue) and "Send to" (studio.send_on) use.

Plain Python: no Qt, no torch, nothing moved, the movie never touched.
"""

from __future__ import annotations

import bisect
import logging
import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.ui import chapters
from studio import chapter_paths

logger = logging.getLogger("studio.autoconvert.project")

#: The stage folders' roles, in pipeline order (chapters.ROLES).
ROLES = chapters.ROLES
#: The stage keys chapters.stage_paths knows, for the stages Auto Convert runs.
PATH_STAGES = ("scenecut", "depthcrafter", "splatting", "inpainting", "merging")
#: A clip's sidecar (Splatting's: <depth folder>/<clip>_depth.fssidecar, core/splatting/batch_processing.py:994).
SIDECAR_EXT = ".fssidecar"
#: The folder DepthCrafter moves a source it couldn't make a map for into (runner._move_original_source).
FAILED = "failed"


def _fwd(path: str) -> str:
    return str(path or "").replace("\\", "/").rstrip("/")


def _key(path: str) -> str:
    return os.path.normcase(os.path.normpath(str(path or "")))


def wanted_dirs(project_dir: str) -> Dict[str, str]:
    """{role: folder} an Auto Convert project's stage folders are: the unit's own choices
    (PROJECT_FILE) where it has them, else chapters' default name for a new project's."""
    project = _fwd(project_dir)
    pinned = chapters.overrides(project)
    return {role: _fwd(pinned.get(role) or f"{project}/{chapters.DEFAULT_NAMES[role]}") for role in ROLES}


def describe(project_dir: str) -> Dict[str, object]:
    """The project as chapters sees it now (nothing made): {"project", "dirs", "project_file", "flat",
    "units"}."""
    project = _fwd(project_dir)
    return {
        "project": project,
        "dirs": {r: _fwd(p) for r, p in chapters.stage_dirs(project).items()},
        "project_file": os.path.isfile(os.path.join(project, chapters.PROJECT_FILE)),
        "flat": chapters.is_flat(project),
        "units": chapters.find_units(project) if os.path.isdir(project) else [""],
    }


def create(movie_path: str, project_dir: str) -> Dict[str, object]:
    """Make the project folder and its five stage folders (idempotent: on an Auto Convert project
    already made, nothing changes and the same dict comes back). PROJECT_FILE is written only when
    chapters' name matching alone would not find exactly these folders (another folder in the
    project folder outranking one of them). The movie is never touched. OSError when a folder
    can't be made."""
    project = _fwd(project_dir)
    if not project:
        raise ValueError("No project folder.")
    os.makedirs(project, exist_ok=True)
    wanted = wanted_dirs(project)
    for folder in wanted.values():
        os.makedirs(folder, exist_ok=True)
    found = chapters.find_stage_dirs(project)
    if any(_key(found.get(r, "")) != _key(wanted[r]) for r in ROLES):
        logger.info("Auto Convert: %s's folder names alone don't single out its stage folders; "
                    "naming them in %s.", project, chapters.PROJECT_FILE)
        if not chapters.write_override_file(project, wanted):
            raise OSError(f"Couldn't write {chapters.PROJECT_FILE} in {project}.")
    info = describe(project)
    info["movie"] = _fwd(movie_path)
    info["name"] = Path(str(movie_path or "")).stem or os.path.basename(project)
    return info


def paths(project_dir: str, resolve: bool = False) -> Dict[str, Dict[str, str]]:
    """Every folder each stage reads and writes on the project's WHOLE entry, from chapters'
    own stage_paths: {"dirs": {role: stage folder}, "scenecut": {...}, "depthcrafter": {...},
    "splatting": {...}, "inpainting": {...}, "merging": {...}}. `resolve`: each input moved to the
    finished level that holds its clips now, as Shell.stagePaths does (chapter_paths.resolve)."""
    project = _fwd(project_dir)
    out: Dict[str, Dict[str, str]] = {"dirs": {r: _fwd(p) for r, p in chapters.stage_dirs(project).items()}}
    for stage in PATH_STAGES:
        got = chapters.stage_paths(stage, project, chapters.WHOLE)
        if resolve:
            got = chapter_paths.resolve(stage, got)
        out[stage] = {role: _fwd(p) for role, p in got.items()}
    return out


# ---- one clip's files --------------------------------------------------------------------------------------

def _levels(folder: str) -> List[str]:
    """`folder` and the finished levels below it (chapter_paths.finished_chain), [] when not there."""
    if not folder or not os.path.isdir(folder):
        return []
    return chapter_paths.finished_chain(folder) or [folder]


class ClipIndex:
    """Each stage folder's videos along its finished chain, listed once and looked up per clip -- so a
    stage's results for 2000 clips are one listing of each folder, not 2000 (a made_from per clip lists
    the whole chain every time). The lookup is send_on.made_from's own rule over that listing: the
    newest video named for the clip (clip_names.is_own_file) that holds `must`."""

    def __init__(self, project_dir: str):
        self.project = _fwd(project_dir)
        self.dirs = wanted_dirs(project_dir)
        self._lists: Dict[str, List[Tuple[str, str]]] = {}

    def listing(self, folder: str) -> List[Tuple[str, str]]:
        """[(name in lower case, path)] of the videos along `folder`'s finished chain, sorted."""
        from studio.send_on import VIDEO_EXTS as SEND_ON_EXTS
        key = _key(folder)
        if key not in self._lists:
            entries: List[Tuple[str, str]] = []
            for level in _levels(folder):
                try:
                    with os.scandir(level) as it:
                        for e in it:
                            if os.path.splitext(e.name)[1].lower() in SEND_ON_EXTS and e.is_file():
                                entries.append((e.name.lower(), e.path))
                except OSError:
                    continue
            entries.sort()
            self._lists[key] = entries
        return self._lists[key]

    def _starting(self, folder: str, stem: str) -> List[Tuple[str, str]]:
        entries = self.listing(folder)
        low = stem.lower()
        i = bisect.bisect_left(entries, (low, ""))
        out = []
        while i < len(entries) and entries[i][0].startswith(low):
            out.append(entries[i])
            i += 1
        return out

    def made_from(self, folder: str, stem: str, must: str = "") -> str:
        """send_on.made_from(folder, stem, must), over the listing."""
        from core.common.clip_names import is_own_file
        hits = [p for n, p in self._starting(folder, stem) if is_own_file(stem, os.path.basename(p)) and must in n]
        if not hits:
            return ""
        try:
            return max(hits, key=os.path.getmtime)
        except OSError:
            return hits[0]

    def named(self, folder: str, stem: str) -> str:
        """The first video along `folder`'s chain whose name without its extension is `stem`."""
        low = stem.lower()
        for n, p in self._starting(folder, stem):
            if os.path.splitext(n)[0] == low:
                return p
        return ""


def find_source(project_dir: str, clip_id: str, index: Optional["ClipIndex"] = None) -> Tuple[str, str]:
    """(where clip `clip_id` is now along the Source folder's finished chain, "") -- or ("", the
    file in a "failed" folder there) when DepthCrafter put it aside -- or ("", "")."""
    index = index or ClipIndex(project_dir)
    src = index.dirs["source"]
    hit = index.named(src, clip_id)
    if hit:
        return _fwd(hit), ""
    for level in _levels(src):
        bad = index.named(os.path.join(level, FAILED), clip_id)
        if bad:
            return "", _fwd(bad)
    return "", ""


def clip_outputs(project_dir: str, clip_id: str, index: Optional["ClipIndex"] = None) -> Dict[str, str]:
    """Where each stage's output for clip `clip_id` is now ("" when there is none):

        source         the clip itself, at whichever finished level of Source Clips it is
        source_failed  the clip in a "failed" folder there (DepthCrafter couldn't map it)
        depth          its depth map (<clip>_depth.mp4), any finished level of DepthMaps
        sidecar        <depth map's folder>/<clip>_depth.fssidecar -- where Splatting reads it
        hires, lowres  its splats (<clip>_<width>_splatted*), Splats/hires and Splats/lowres
        inpainted      Inpainting's (<clip>_<width>_inpainted_*)
        merged         Merging's (<clip>_<width>_merged_*)

    Found as the stages find them: send_on.made_from's rule (the newest video named for the clip along
    the finished chain, clip_names.is_own_file) and clip_queue.merge_core_name for the inpainted clip.
    `index`: a ClipIndex to share between clips (one listing of each folder for them all)."""
    from studio.clip_queue import merge_core_name
    ix = index or ClipIndex(project_dir)
    dirs = ix.dirs
    source, failed = find_source(project_dir, clip_id, ix)
    depth = ix.made_from(dirs["depth"], clip_id, "_depth")
    splats = dirs["splats"]
    hires = ix.made_from(os.path.join(splats, "hires"), clip_id, "_splatted")
    lowres = ix.made_from(os.path.join(splats, "lowres"), clip_id, "_splatted")
    if not (hires or lowres):          # an M2S warp's splats (send_on.plan does the same)
        hires = ix.made_from(os.path.join(splats, "m2s", "hires"), clip_id, "_splatted")
        lowres = ix.made_from(os.path.join(splats, "m2s", "lowres"), clip_id, "_splatted")
    inpainted = ix.made_from(dirs["inpainted"], clip_id, "_inpainted")
    if inpainted and merge_core_name(inpainted).lower() != clip_id.lower():
        inpainted = ""
    merged = ix.made_from(dirs["merged"], clip_id, "_merged")
    sidecar = os.path.join(os.path.dirname(depth), f"{clip_id}_depth{SIDECAR_EXT}") if depth else ""
    return {"source": _fwd(source), "source_failed": _fwd(failed), "depth": _fwd(depth), "sidecar": _fwd(sidecar),
            "hires": _fwd(hires), "lowres": _fwd(lowres), "inpainted": _fwd(inpainted), "merged": _fwd(merged)}


def is_complete(path: str) -> bool:
    """An output that is finished: there, not empty, and no <path>.part beside it (a re-render of it
    under way -- core.common.partial_output)."""
    from core.common.partial_output import part_path
    if not path:
        return False
    try:
        return os.path.isfile(path) and os.path.getsize(path) > 0 and not os.path.exists(part_path(path))
    except OSError:
        return False


# ---- Scene Cut's clips -------------------------------------------------------------------------------------

def scene_pattern(movie_path: str) -> "re.Pattern[str]":
    """Scene Cut's clip names for this movie: <movie stem>-Scene-<number>.mp4, as its split names
    them and as it recognises its own (studio/stages/scenecut/engine.py:1459 and :1587)."""
    prefix = Path(str(movie_path or "")).stem
    return re.compile(re.escape(prefix) + r"-Scene-(\d{3,})\.mp4", re.IGNORECASE)


def scene_clips(project_dir: str, movie_path: str) -> List[Tuple[str, int, str]]:
    """[(clip id, scene number, path)] of every clip Scene Cut made of this movie, wherever along the
    Source folder's finished chain (or in a "failed" folder there) it is now, in scene order."""
    pat = scene_pattern(movie_path)
    src = wanted_dirs(project_dir)["source"]
    found: Dict[str, Tuple[str, int, str]] = {}
    for level in _levels(src):
        for folder in (level, os.path.join(level, FAILED)):
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for name in names:
                m = pat.fullmatch(name)
                if not m or not os.path.isfile(os.path.join(folder, name)):
                    continue
                stem = os.path.splitext(name)[0]
                found.setdefault(stem.lower(), (stem, int(m.group(1)), _fwd(os.path.join(folder, name))))
    return sorted(found.values(), key=lambda t: (t[1], t[0].lower()))


def clip_seconds(path: str) -> float:
    """A clip's length in seconds: OpenCV's frame count over its rate (a few ms), ffprobe's when OpenCV can't
    say; 0 when neither can."""
    try:
        import cv2
        cap = cv2.VideoCapture(path)
        try:
            frames, fps = cap.get(cv2.CAP_PROP_FRAME_COUNT), cap.get(cv2.CAP_PROP_FPS)
        finally:
            cap.release()
        if frames > 0 and fps > 0:
            return float(frames) / float(fps)
    except Exception:
        pass
    import subprocess
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=30,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
        return float(out) if out else 0.0
    except Exception:
        return 0.0


#: Each Scene Cut clip's length, kept beside the clips' project (read once a clip): {stem: [size, mtime, s]}
LENGTHS_RECORD = ".autoconvert_lengths.json"


def scene_times(project_dir: str, movie_path: str,
                length_fn=None) -> List[Tuple[str, int, str, float, float]]:
    """scene_clips with where each scene starts in the movie and how long it is: [(clip id, number, path,
    start s, length s)] -- the scenes laid end to end, as Scene Cut cut them from the movie."""
    from core.common.atomic_json import read_json, write_json_atomic
    record_path = os.path.join(project_dir, LENGTHS_RECORD)
    try:
        record = read_json(record_path)
        record = record if isinstance(record, dict) else {}
    except (OSError, ValueError):
        record = {}
    out, at, changed = [], 0.0, False
    for stem, n, path in scene_clips(project_dir, movie_path):
        try:
            st = os.stat(path)
            stamp = [st.st_size, round(st.st_mtime, 3)]
        except OSError:
            stamp = None
        row = record.get(stem)
        if isinstance(row, list) and len(row) == 3 and row[:2] == stamp:
            seconds = float(row[2])
        else:
            seconds = float((length_fn or clip_seconds)(path) or 0.0)
            record[stem] = (stamp or [0, 0]) + [seconds]
            changed = True
        out.append((stem, n, path, at, seconds))
        at += seconds
    if changed:
        try:
            write_json_atomic(record_path, record, indent=1)
        except OSError:
            pass
    return out


def in_range(rows, start: Optional[float], end: Optional[float]):
    """The scene_times rows that show any of [start, end) (None: the movie's own start / end)."""
    if start is None and end is None:
        return list(rows)
    lo = start if start is not None else float("-inf")
    hi = end if end is not None else float("inf")
    return [r for r in rows if r[3] < hi and r[3] + max(r[4], 1e-6) > lo]


def missing_scenes(numbers: List[int], expected: Optional[int] = None) -> List[int]:
    """The scene numbers missing from 1..max (or 1..`expected`)."""
    top = expected if expected is not None else (max(numbers) if numbers else 0)
    have = set(numbers)
    return [n for n in range(1, top + 1) if n not in have]
