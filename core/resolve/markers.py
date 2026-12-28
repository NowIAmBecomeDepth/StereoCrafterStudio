"""Clip markers from DaVinci Resolve, by colour (user, 2026-12-05: "import all color markers ... once they are
imported they can be selected as a drop down option in the chapter dropdown above the chapters").

Every colour of clip marker on the open timeline becomes a set of clips: each marked clip's file is placed in
the project by its folder (core.ui.chapters.locate_chapter -- any file inside a chapter of any stage folder:
the merged L/R in "SM Converted LR Clips/Chapter 26 ...", a splat, a source clip) and named by its clip stem
(clip_stem: "ThinkHero00109059" for every stage's file of it). A stage then works on a colour's clips in their
own chapter folders.

The timeline is read through Resolve's own scripting module (fusionscript, from its install folder) in a child
process -- a Resolve that hangs or a module that won't load never takes Studio with it. An import writes nothing to
Resolve. The result is kept per project in MARKERS_FILE (replaced on every import, so a marker taken off in
Resolve leaves the set).

Remove Markers (user, 2026-12-10: "an option to remove color markers in davinci from studio") is the one thing that
writes to Resolve: every clip marker of one colour on the open timeline, each kept first in a backup file
(remove_color) -- nothing is deleted unless that file was written.

Not every user keeps chapters (user, 2026-12-05: "will it still work if a user isnt using the chapter folders but
has their own setup organization?"): a project without chapters places its clips in its Whole project entry, and
every marked clip that isn't placed is kept by name too (`loose`) -- with no project open, or files kept outside
the project's stage folders, a stage on the colour works on the clips of those names in the folders it has.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional

#: in the project folder
MARKERS_FILE = ".resolve_markers.json"
#: Resolve's marker colours, in its own order (Timeline > Markers); a colour's place is its dropdown key
COLORS = ("Blue", "Cyan", "Green", "Yellow", "Red", "Pink", "Purple", "Fuchsia", "Rose", "Lavender", "Sky",
          "Mint", "Lemon", "Sand", "Cocoa", "Cream")
#: where Resolve keeps its scripting module, unless RESOLVE_SCRIPT_LIB names it
DEFAULT_LIB = r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"
#: a 4000-clip timeline reads in a few seconds
TIMEOUT_S = 120

# Run in the child: prints one JSON object -- every video clip's file path and its markers (all colours).
_READER = r"""
import importlib.machinery, importlib.util, json, sys
lib = sys.argv[1]
def out(d):
    sys.stdout.write(json.dumps(d)); sys.stdout.flush(); raise SystemExit(0)
try:
    loader = importlib.machinery.ExtensionFileLoader("fusionscript", lib)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("fusionscript", loader))
    loader.exec_module(mod)
except Exception as e:
    out({"error": "lib", "detail": str(e)})
resolve = mod.scriptapp("Resolve")
if not resolve:
    out({"error": "connect"})
project = resolve.GetProjectManager().GetCurrentProject()
tl = project.GetCurrentTimeline() if project else None
if not tl:
    out({"error": "timeline"})
clips = []
for t in range(1, (tl.GetTrackCount("video") or 0) + 1):
    for it in tl.GetItemListInTrack("video", t) or []:
        marks = it.GetMarkers() or {}
        if not marks:
            continue
        mp = it.GetMediaPoolItem()
        path = mp.GetClipProperty("File Path") if mp else ""
        if not path:
            continue
        clips.append({"path": path, "markers": [
            {"frame": int(float(k)), "color": str(v.get("color") or ""), "name": str(v.get("name") or ""),
             "note": str(v.get("note") or "")} for k, v in marks.items()]})
out({"project": project.GetName(), "timeline": tl.GetName(), "clips": clips})
"""

# Run in the child: every video clip's markers of one colour, written to the backup file (argv[3]) first, then
# deleted from the clip. Prints {"removed", "clips", "left", "project", "timeline"} or {"error"}.
_REMOVER = r"""
import importlib.machinery, importlib.util, json, os, sys
lib, color, backup = sys.argv[1], sys.argv[2], sys.argv[3]
def out(d):
    sys.stdout.write(json.dumps(d)); sys.stdout.flush(); raise SystemExit(0)
try:
    loader = importlib.machinery.ExtensionFileLoader("fusionscript", lib)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("fusionscript", loader))
    loader.exec_module(mod)
except Exception as e:
    out({"error": "lib", "detail": str(e)})
resolve = mod.scriptapp("Resolve")
if not resolve:
    out({"error": "connect"})
project = resolve.GetProjectManager().GetCurrentProject()
tl = project.GetCurrentTimeline() if project else None
if not tl:
    out({"error": "timeline"})
found = []
for t in range(1, (tl.GetTrackCount("video") or 0) + 1):
    for i, it in enumerate(tl.GetItemListInTrack("video", t) or []):
        marks = {k: v for k, v in (it.GetMarkers() or {}).items() if str(v.get("color") or "") == color}
        if not marks:
            continue
        mp = it.GetMediaPoolItem()
        found.append((it, {"track": t, "index": i, "name": it.GetName(), "start": it.GetStart(),
                           "path": (mp.GetClipProperty("File Path") if mp else "") or "",
                           "markers": [{"frame": int(float(k)), "color": color, "name": str(v.get("name") or ""),
                                        "note": str(v.get("note") or ""), "duration": int(v.get("duration") or 1),
                                        "customData": str(v.get("customData") or "")} for k, v in marks.items()]}))
if not found:
    out({"removed": 0, "clips": 0, "left": 0, "project": project.GetName(), "timeline": tl.GetName()})
try:
    os.makedirs(os.path.dirname(backup), exist_ok=True)
    tmp = backup + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"resolve_project": project.GetName(), "timeline": tl.GetName(), "color": color,
                   "clips": [c for _it, c in found]}, f, indent=1)
    os.replace(tmp, backup)
except Exception as e:
    out({"error": "backup", "detail": str(e)})
removed = 0
for it, c in found:
    if it.DeleteMarkersByColor(color):
        removed += len(c["markers"])
left = sum(1 for _it, c in found for v in (_it.GetMarkers() or {}).values() if str(v.get("color") or "") == color)
out({"removed": removed, "clips": len(found), "left": left, "project": project.GetName(), "timeline": tl.GetName()})
"""

#: what each child error means, for the toast
ERRORS = {
    "backup": "Couldn't write the backup of the markers, so none were removed.",
    "lib": "Couldn't load DaVinci Resolve's scripting module. Is DaVinci Resolve installed?",
    "connect": "Couldn't reach DaVinci Resolve. Open it, and set Preferences > System > General > "
               "External scripting using to Local.",
    "timeline": "DaVinci Resolve has no timeline open.",
    "timeout": "DaVinci Resolve didn't answer in time.",
}

#: a clip's name ends at the first stage suffix (and the size before it): "_1920_merged_full_sbs_L",
#: "_1408_splatted2", "_depth", "_1920_inpainted_right_eye", "_inpainting_results_right_eye"
_STAGE_SUFFIX = re.compile(r"(?:_\d{3,5})?_(?:depth|splatted\w*|splatting_results\w*|inpainted\w*|"
                           r"inpainting_results\w*|merged\w*)(?=$|[_\-. ])", re.IGNORECASE)


def clip_stem(name: str) -> str:
    """The clip a file is of, the same at every stage, lower case: "ThinkHero00109059_1920_merged_full_sbs_L.mov",
    "..._1408_splatted2.mp4", "..._depth.mp4" and "ThinkHero00109059.mp4" are all "thinkhero00109059"."""
    stem = os.path.splitext(os.path.basename(str(name or "")))[0]   # "_right_eye.v2": the suffix still ends it
    m = _STAGE_SUFFIX.search(stem)
    return (stem[:m.start()] if m else stem).strip().lower()


def color_key(color: str) -> int:
    """A colour's place in COLORS (-1: not one of Resolve's)."""
    try:
        return COLORS.index(str(color))
    except ValueError:
        return -1


def script_lib() -> str:
    return os.environ.get("RESOLVE_SCRIPT_LIB") or DEFAULT_LIB


def read_timeline(lib: Optional[str] = None, timeout: float = TIMEOUT_S) -> Dict[str, Any]:
    """The open Resolve timeline's marked clips: {"project", "timeline", "clips": [{"path", "markers":
    [{"frame", "color", "name", "note"}]}]}, or {"error": <ERRORS key or text>}."""
    lib = lib or script_lib()
    if not os.path.isfile(lib):
        return {"error": "lib"}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        run = subprocess.run([sys.executable, "-I", "-c", _READER, lib], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        return {"error": "timeout"}
    except OSError as e:
        return {"error": str(e)}
    try:
        data = json.loads(run.stdout.strip() or "{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict) or not ("clips" in data or "error" in data):
        tail = (run.stderr or "").strip().splitlines()[-1:] or [f"exit code {run.returncode}"]
        return {"error": f"DaVinci Resolve's reader stopped: {tail[0]}"}
    return data


#: beside MARKERS_FILE: one backup per Remove Markers, by colour and time
BACKUP_DIR = ".resolve_markers_removed"


def remove_color(color: str, store: str, lib: Optional[str] = None, timeout: float = TIMEOUT_S) -> Dict[str, Any]:
    """Every clip marker of `color` off the timeline open in Resolve now, each kept first in a backup file in
    `store`/BACKUP_DIR (the project folder, or Studio's config folder): {"removed": markers, "clips", "left": any
    still there, "timeline", "backup": path or ""} or {"error": text}. Nothing is deleted unless the backup was
    written. (user, 2026-12-10)"""
    if color_key(color) < 0:
        return {"error": f"Not one of DaVinci Resolve's marker colours: {color}"}
    lib = lib or script_lib()
    if not os.path.isfile(lib):
        return {"error": error_text({"error": "lib"})}
    backup = os.path.join(store, BACKUP_DIR, f"{color}_{datetime.now():%Y-%m-%d_%H%M%S}.json")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        run = subprocess.run([sys.executable, "-I", "-c", _REMOVER, lib, color, backup], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        return {"error": error_text({"error": "timeout"})}
    except OSError as e:
        return {"error": str(e)}
    try:
        data = json.loads(run.stdout.strip() or "{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict) or not ("removed" in data or "error" in data):
        tail = (run.stderr or "").strip().splitlines()[-1:] or [f"exit code {run.returncode}"]
        return {"error": f"DaVinci Resolve's marker remover stopped: {tail[0]}"}
    if "error" in data:
        return {"error": error_text(data)}
    data["backup"] = backup if data.get("removed") or data.get("clips") else ""
    return data


def error_text(result: Dict[str, Any]) -> str:
    err = str(result.get("error") or "")
    return ERRORS.get(err, err)


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def _inside(path: str, folder: str) -> bool:
    p = os.path.normcase(os.path.normpath(path))
    f = os.path.normcase(os.path.normpath(folder)).rstrip("\\/")
    return p == f or p.startswith(f + os.sep)


def _has_chapters(unit: str) -> bool:
    from core.ui import chapters
    return any(chapters.chapters_in(d) for d in chapters.find_stage_dirs(unit).values())


def sets(project: str, timeline: Dict[str, Any]) -> Dict[str, Any]:
    """The timeline's marked clips as sets by colour, placed in `project`:
    {"colors": {color: [{"stem", "unit", "chapter", "chapter_name", "path", "frames", "notes"}]},
     "outside": {color: [path]}}. `unit` is the episode folder relative to the project ("" for a movie);
    a clip on the timeline twice (or as L and R) is one entry with every frame. `outside`: marked files that
    aren't in a chapter of this project (or no project: every file); "loose": {color: [stem]} -- every marked
    clip's stem, placed or not, for a stage that matches by name. A project without chapters places its clips in
    its whole-project entry (chapter WHOLE)."""
    from core.ui import chapters
    project = os.path.normpath(str(project)) if project else ""
    loose: Dict[str, List[str]] = {}
    colors: Dict[str, Dict[tuple, Dict[str, Any]]] = {}
    outside: Dict[str, List[str]] = {}
    for c in timeline.get("clips") or []:
        path = str(c.get("path") or "")
        by_color: Dict[str, List[dict]] = {}
        for m in c.get("markers") or []:
            by_color.setdefault(str(m.get("color") or ""), []).append(m)
        if not by_color:
            continue
        for color in by_color:
            st = clip_stem(path)
            if st and st not in loose.setdefault(color, []):
                loose[color].append(st)
        # its folder: locate_chapter reads folders (a file right in a flat project's stage folder is placed too)
        loc = chapters.locate_chapter(os.path.dirname(path)) if path and project and _inside(path, project) else None
        if loc is not None and loc[1] == chapters.WHOLE and _has_chapters(loc[0]):
            loc = None                       # loose in a chaptered project's stage folder: no chapter of it
        if loc is None:
            for color in by_color:
                if path not in outside.setdefault(color, []):
                    outside[color].append(path)
            continue
        unit_dir, num, chapter_name = loc
        unit = "" if _same(unit_dir, project) else os.path.relpath(unit_dir, project).replace("\\", "/")
        stem = clip_stem(path)
        for color, marks in by_color.items():
            entry = colors.setdefault(color, {}).setdefault((unit, num, stem), {
                "stem": stem, "unit": unit, "chapter": int(num), "chapter_name": chapter_name,
                "path": path.replace("\\", "/"), "frames": [], "notes": []})
            for m in marks:
                f = int(m.get("frame") or 0)
                if f not in entry["frames"]:
                    entry["frames"].append(f)
                note = " ".join(s for s in (str(m.get("name") or "").strip(), str(m.get("note") or "").strip()) if s)
                if note and note not in entry["notes"]:
                    entry["notes"].append(note)
    out = {}
    for color in sorted(colors, key=lambda k: (color_key(k) < 0, color_key(k), k)):
        clips = sorted(colors[color].values(), key=lambda e: (e["unit"], e["chapter"], e["stem"]))
        for e in clips:
            e["frames"].sort()
        out[color] = clips
    loose = {c: sorted(v) for c, v in sorted(loose.items(), key=lambda kv: (color_key(kv[0]) < 0,
                                                                               color_key(kv[0]), kv[0]))}
    return {"colors": out, "outside": outside, "loose": loose}


def save(project: str, timeline: Dict[str, Any], placed: Dict[str, Any]) -> str:
    """Keep an import in the project's MARKERS_FILE; its path."""
    from core.common.atomic_json import write_json_atomic
    path = os.path.join(project, MARKERS_FILE)
    write_json_atomic(path, {"imported": datetime.now().isoformat(timespec="seconds"),
                             "resolve_project": timeline.get("project") or "",
                             "timeline": timeline.get("timeline") or "",
                             "colors": placed.get("colors") or {}, "outside": placed.get("outside") or {},
                             "loose": placed.get("loose") or {}}, indent=1)
    return path


def load(project: str) -> Dict[str, Any]:
    """The project's last import ({} when none, or the file won't read)."""
    try:
        with open(os.path.join(str(project or ""), MARKERS_FILE), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, TypeError):
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("colors"), dict):
        return {}
    return data


def summary(timeline: Dict[str, Any], placed: Dict[str, Any]) -> Dict[str, Any]:
    """{"project", "timeline", "counts": {color: clips placed in the project}, "loose": {color: clips by name},
    "outside": {color: files not placed}}."""
    return {"project": timeline.get("project") or "", "timeline": timeline.get("timeline") or "",
            "counts": {c: len(v) for c, v in placed["colors"].items()},
            "loose": {c: len(v) for c, v in (placed.get("loose") or {}).items()},
            "outside": {c: len(v) for c, v in placed["outside"].items()}}


def import_markers(project: str, store: Optional[str] = None, lib: Optional[str] = None,
                   timeout: float = TIMEOUT_S) -> Dict[str, Any]:
    """Read the timeline open in Resolve now (its current project's current timeline: the one last worked on),
    place its marked clips in `project` ("" for none) and keep them in `store` (default: the project). {"error":
    text} or summary() + {"saved": path}."""
    timeline = read_timeline(lib, timeout)
    if "error" in timeline:
        return {"error": error_text(timeline)}
    placed = sets(project, timeline)
    saved = save(store or project, timeline, placed)
    return dict(summary(timeline, placed), saved=saved)


def probe(project: str, lib: Optional[str] = None, timeout: float = TIMEOUT_S) -> Dict[str, Any]:
    """What an import would find now, nothing kept: {"running": False} when Resolve isn't running, else
    {"running": True} + summary() or {"error"}."""
    if not resolve_running():
        return {"running": False}
    timeline = read_timeline(lib, timeout)
    if "error" in timeline:
        return {"running": True, "error": error_text(timeline)}
    return dict(summary(timeline, sets(project, timeline)), running=True)


def resolve_running() -> bool:
    """DaVinci Resolve is open (its process; nothing asked of it)."""
    try:
        import psutil
        return any((p.info.get("name") or "").lower() == "resolve.exe" for p in psutil.process_iter(["name"]))
    except Exception:
        return False
