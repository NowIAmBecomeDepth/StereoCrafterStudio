"""preflight.py -- the checklist Auto Convert shows before a run starts, so a run that lasts days never stops
on something that was missing at the start: a tool, the movie itself, a model, room on the drive.

run() returns one row (a Check) per thing looked at, in a fixed order; each row comes from its own small
function, so the page can look again at one row (after a download, say) without redoing the rest. A row
is "ok", "warn" (the run can start, but the user should know) or "fail" (it can't start); `fix` names
what the page can offer to do about it. No row ever raises: a check that breaks is itself a "fail" row.

Everything outside this module -- PATH and the NVIDIA driver, ffprobe, the models folder, free space,
whether a stage is running -- comes through a callable argument with a real default (as env_check.py
does), so the tests need nothing from the machine. No Qt, no torch, no GPU here.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from studio import env_check
from studio.autoconvert import disk

logger = logging.getLogger("studio.autoconvert.preflight")

#: The run file a conversion keeps in its project folder (how far it got).
RUN_FILE = ".studio_autorun.json"

#: The convergence model Auto convergence loads (dependency/convergence_estimator.py): shipped with Studio.
REPO = Path(__file__).resolve().parents[2]
CONVERGENCE_WEIGHTS = REPO / "dependency" / "iw3_sod_v1_20260122.pth"

#: Scene Cut's detectors (core/scenecut/detection.DETECTORS) -> their row in the Models window.
SCENECUT_MODELS = {"AutoShot": "autoshot", "TransNetV2": "transnetv2", "OmniShotCut": "omnishotcut"}
#: Scene Cut's own default detector (studio/stages/scenecut/settings.py "detector_type").
DEFAULT_DETECTOR = "AutoShot"

#: Auto 3D's two weight files (core/splatting/auto_estimate: FOLDER, VISUAL_FP16, CHECKPOINT -- not imported
#: from there: it imports torch). Either one is enough; the Models window knows only the full checkpoint.
AUTO3D_FOLDER = "AutoStrength"
AUTO3D_FILES = ("clip_vitb32_laion400m_visual_fp16.pth", "vit_b_32-quickgelu-laion400m_e32-46683a32.pt")

#: The stages' default folder names (their settings' "./name" defaults). A project folder inside one of
#: these beside the movie would mix the run's files into a stage's own inputs or outputs.
STAGE_FOLDERS = ("input_clips", "output_depthmaps", "input_source_clips", "input_depth_maps",
                 "output_splatted", "output_splatted_hires", "completed_output", "final_videos")

#: The option values the checks read, when the page didn't give one (Auto Convert's own defaults).
DEFAULT_OPTIONS: Dict[str, Any] = {
    "strength_mode": "auto",
    "convergence_mode": "Hybrid",
    "order": "per_stage",
    "group_size": 20,
    "keep_intermediates": True,
    "dc_segments": False,
    "inpaint_resolution": "",
    "scenecut_detector": DEFAULT_DETECTOR,
    "clips": 0,
    "packages": (),             # package rows a stage's settings need ("tensorrt" with a TensorRT box on)
}

#: Free space this much above the estimate is comfortable; below it, a warning.
MARGIN = 1.15

#: HDR transfer tags: PQ and HLG.
HDR_TRANSFERS = ("smpte2084", "arib-std-b67")

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PROBE_TIMEOUT_S = 30


@dataclass
class Check:
    """One row of the checklist."""
    id: str
    title: str
    state: str                  # "ok" | "warn" | "fail"
    detail: str                 # one plain sentence: what was found, or what to do
    fix: str = ""               # "download:<model key>" | "choose_folder" | "open_models" | ""


_RANK = {"ok": 0, "warn": 1, "fail": 2}


def ready(checks: Sequence[Check]) -> bool:
    """The run can start: no row failed."""
    return all(c.state != "fail" for c in checks)


def worst(checks: Sequence[Check]) -> str:
    """The worst state among the rows ("ok" for none)."""
    return max((c.state for c in checks), key=lambda s: _RANK.get(s, 2), default="ok")


def _guard(row_id: str, title: str, fn: Callable[[], Any]) -> List[Check]:
    """fn's row(s); a check that raises becomes one "fail" row saying so."""
    try:
        got = fn()
        return list(got) if isinstance(got, (list, tuple)) else [got]
    except Exception as e:
        logger.exception("Auto Convert check %s failed", row_id)
        return [Check(row_id, title, "fail", f"Couldn't check this: {e}")]


def _options(options: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    out = dict(DEFAULT_OPTIONS)
    if options:
        out.update({k: v for k, v in options.items() if v is not None})
    return out


# ---- 1. tools -------------------------------------------------------------------------------

def check_tools(problems_fn: Callable[[], List[Tuple[str, str]]] = env_check.problems) -> Check:
    """FFmpeg, ffprobe and the NVIDIA driver (env_check.problems)."""
    found = problems_fn()
    if not found:
        return Check("tools", "FFmpeg and graphics driver", "ok", "FFmpeg, ffprobe and the NVIDIA driver are ready.")
    return Check("tools", "FFmpeg and graphics driver", "fail", " ".join(text for _title, text in found))


# ---- 2. source ------------------------------------------------------------------------------

def _num(value: Any) -> Optional[float]:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _rate(text: Any) -> Optional[float]:
    """"24000/1001" -> 23.976; None for "0/0" or junk."""
    s = str(text or "")
    if "/" in s:
        a, b = (_num(x) for x in s.split("/", 1))
        return a / b if a and b else None
    f = _num(s)
    return f if f and f > 0 else None


def _clock(text: Any) -> Optional[float]:
    """A Matroska DURATION tag ("01:23:45.123000000") in seconds."""
    m = re.match(r"^\s*(\d+):(\d+):(\d+(?:\.\d+)?)\s*$", str(text or ""))
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None


def _bit_depth(stream: Mapping[str, Any]) -> int:
    raw = _num(stream.get("bits_per_raw_sample"))
    if raw and raw >= 8:
        return int(raw)
    fmt = str(stream.get("pix_fmt") or "").lower()
    if fmt.startswith("p0") and fmt[2:4].isdigit():           # p010le, p016le
        return int(fmt[1:4])
    m = re.search(r"p(\d{2})(le|be)$", fmt)                  # yuv420p10le, gbrp12le
    return int(m.group(1)) if m else 8


def probe_source(path: str, run: Callable[..., Any] = subprocess.run) -> Optional[dict]:
    """What the movie is, from one ffprobe call: {width, height, fps, frames, duration, bit_depth,
    color_transfer, has_audio, title}; None when ffprobe can't read it or it has no video stream. `title` is
    the file's own title tag ("" when it has none)."""
    cmd = ["ffprobe", "-v", "error", "-show_entries",
           "stream=codec_type,width,height,avg_frame_rate,r_frame_rate,nb_frames,duration,pix_fmt,"
           "bits_per_raw_sample,color_transfer,field_order:stream_tags=DURATION:format=duration:format_tags=title,show",
           "-of", "json", str(path)]
    try:
        r = run(cmd, capture_output=True, text=True, timeout=PROBE_TIMEOUT_S, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning("ffprobe couldn't run on %s: %s", path, e)
        return None
    if getattr(r, "returncode", 1) != 0:
        logger.warning("ffprobe couldn't read %s: %s", path, (getattr(r, "stderr", "") or "").strip()[:300])
        return None
    try:
        data = json.loads(getattr(r, "stdout", "") or "{}")
    except ValueError:
        return None
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video" and s.get("width")), None)
    if video is None:
        return None
    fps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate")) or 0.0
    duration = (_num(video.get("duration")) or _clock((video.get("tags") or {}).get("DURATION"))
                or _num((data.get("format") or {}).get("duration")) or 0.0)
    frames = int(_num(video.get("nb_frames")) or 0)
    if frames <= 0 and fps and duration:
        frames = int(round(duration * fps))
    if not duration and fps and frames:
        duration = frames / fps
    return {
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "fps": float(fps),
        "frames": frames,
        "duration": float(duration),
        "bit_depth": _bit_depth(video),
        "color_transfer": str(video.get("color_transfer") or ""),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
        "title": _title((data.get("format") or {}).get("tags") or {}),
        # a TV episode's show (MP4's tvsh, an MKV's SHOW): the page names the show too (user, 2026-11-19)
        "show": _title((data.get("format") or {}).get("tags") or {}, "show"),
        # interlaced (fields, not frames: combing in every moving edge) and variable frame rate (the clips'
        # frame counts and the sound drift apart) -- warned about, not fixed (user, 2026-11-17)
        "interlaced": str(video.get("field_order") or "").lower() in ("tt", "bb", "tb", "bt"),
        "vfr": _vfr(video.get("r_frame_rate"), video.get("avg_frame_rate")),
    }


#: avg_frame_rate this far (as a share) from r_frame_rate: a variable frame rate
VFR_SHARE = 0.01


def _vfr(r_rate: Any, avg_rate: Any) -> bool:
    r, a = _rate(r_rate), _rate(avg_rate)
    return bool(r and a and abs(r - a) / r > VFR_SHARE)


def _title(tags: dict, name: str = "title") -> str:
    """The container's `name` tag (MKV writes TITLE, MP4 title), one line, trimmed; "" when none."""
    for key, value in tags.items():
        if str(key).lower() == name:
            return " ".join(str(value or "").split())
    return ""


def _length(seconds: float) -> str:
    m = int(round(seconds / 60.0))
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else (f"{m} min" if m else f"{int(round(seconds))} s")


def check_source(source: str, facts: Optional[dict] = None,
                 probe_fn: Callable[[str], Optional[dict]] = probe_source) -> Check:
    """The movie is there and ffprobe reads it; the detail says what it is."""
    title = "Movie"
    if not str(source or "").strip():
        return Check("source", title, "fail", "Choose the movie to convert.")
    if not os.path.isfile(source):
        return Check("source", title, "fail", f"{source} isn't there any more; choose the movie again.")
    facts = facts if facts is not None else probe_fn(source)
    if not facts:
        return Check("source", title, "fail", "Studio can't read this file as a video; choose another file.")
    parts = [f"{facts['width']} x {facts['height']}"]
    if facts.get("fps"):
        parts.append(f"{facts['fps']:.3f}".rstrip("0").rstrip(".") + " fps")
    if facts.get("frames"):
        n = f"{facts['frames']:,} frames"
        parts.append(n + (f" ({_length(facts['duration'])})" if facts.get("duration") else ""))
    elif facts.get("duration"):
        parts.append(_length(facts["duration"]))
    parts.append(f"{facts.get('bit_depth', 8)}-bit")
    return Check("source", title, "ok", ", ".join(parts) + ".")


# ---- 3. hdr ---------------------------------------------------------------------------------

def check_hdr(facts: Optional[dict], retag: bool = False) -> Check:
    """Warns about an HDR (PQ or HLG) tag: testers' results looked oversaturated until retagged. With Auto
    Convert's retag on (`retag`) it says that's taken care of."""
    title = "Colour"
    if not facts:
        return Check("hdr", title, "warn", "Couldn't tell whether this video is HDR, because it couldn't be read.")
    if str(facts.get("color_transfer") or "").lower() in HDR_TRANSFERS:
        if retag:
            return Check("hdr", title, "ok", "Tagged HDR: every step and the finished video are tagged Rec.709, "
                                             "so it doesn't play oversaturated.")
        return Check("hdr", title, "warn", "This video is tagged HDR; the 3D result can look oversaturated "
                                           "unless it is retagged to Rec.709.")
    return Check("hdr", title, "ok", "Standard (not HDR) colour.")


def check_scan(facts: Optional[dict]) -> Check:
    """Warns about an interlaced picture or a variable frame rate (both read from the movie's tags)."""
    title = "Picture"
    if not facts:
        return Check("scan", title, "ok", "Nothing to say until the movie can be read.")
    said = []
    if facts.get("interlaced"):
        said.append("it is interlaced: moving edges will comb in 3D. Deinterlace it first (for example to "
                    "progressive H.264 with a deinterlacing filter) for a clean result")
    if facts.get("vfr"):
        said.append("its frame rate varies: the scenes' lengths and the sound can drift apart. Convert it to a "
                    "constant frame rate first")
    if said:
        return Check("scan", title, "warn", "This movie " + "; and ".join(said) + ".")
    return Check("scan", title, "ok", "Progressive, constant frame rate.")


# ---- 4. models ------------------------------------------------------------------------------

def catalog_missing(key: str) -> Optional[int]:
    """None when the Models window's row `key` is installed, else the bytes still to download (0 when it
    isn't a download: a manual or bundled model)."""
    from studio import model_catalog as mc
    model = mc.MODELS_BY_KEY[key]
    if key == "auto3d":
        from core import weights_paths
        if any(weights_paths.find(AUTO3D_FOLDER, f).is_file() for f in AUTO3D_FILES):
            return None
    if model.kind == "download":
        left = mc.to_download(model.parts)
        return None if left <= 0 else int(left)
    return None if mc.status(model).get("state") == "installed" else 0


def needed_models(options: Optional[Mapping[str, Any]] = None) -> List[Tuple[str, str]]:
    """[(Models window key, why it's needed)] for this run."""
    o = _options(options)
    detector = str(o.get("scenecut_detector") or DEFAULT_DETECTOR)
    out = [(SCENECUT_MODELS.get(detector, SCENECUT_MODELS[DEFAULT_DETECTOR]), "Scene Cut"),
           ("depthcrafter", "DepthCrafter"),
           ("svd", "DepthCrafter and Inpainting"),
           ("stereocrafter", "Inpainting")]
    if str(o.get("strength_mode")) == "auto":
        out.append(("auto3d", "Auto 3D"))
    return out


def _model_name(key: str) -> str:
    try:
        from studio import model_catalog as mc
        return mc.MODELS_BY_KEY[key].name
    except Exception:
        return key


def check_model(key: str, why: str, missing_fn: Callable[[str], Optional[int]] = catalog_missing) -> Check:
    """One model's row: there, or what to download."""
    name = _model_name(key)
    title = f"{name} ({why})"
    left = missing_fn(key)
    if left is None:
        return Check(f"models:{key}", title, "ok", "In your models folder.")
    from studio import model_catalog as mc
    kind = mc.MODELS_BY_KEY[key].kind if key in mc.MODELS_BY_KEY else "download"
    if kind == "download":
        size = f": a {mc.gb(left)} download" if left else ""
        rough = (" Without it Auto 3D would only make a rough guess at each clip's 3D strength."
                 if key == "auto3d" else "")
        return Check(f"models:{key}", title, "fail",
                     f"{name} isn't in your models folder{size}.{rough}", f"download:{key}")
    return Check(f"models:{key}", title, "fail",
                 f"{name} isn't in your models folder; see Settings > Studio > Models for how to get it.",
                 "open_models")


def check_convergence(exists_fn: Callable[[str], bool] = os.path.isfile,
                      path: Path = CONVERGENCE_WEIGHTS) -> Check:
    """The convergence model that comes with Studio (Auto convergence reads it)."""
    title = "Auto convergence model"
    if exists_fn(str(path)):
        return Check("models:convergence", title, "ok", "Comes with Studio and is in place.")
    return Check("models:convergence", title, "fail",
                 f"The file {path.name} is missing from Studio's dependency folder; reinstall or update Studio, "
                 "or set convergence to Fixed.")


def check_models(options: Optional[Mapping[str, Any]] = None,
                 missing_fn: Callable[[str], Optional[int]] = catalog_missing,
                 exists_fn: Callable[[str], bool] = os.path.isfile) -> List[Check]:
    """A row per model the run needs (a broken one fails alone, the others still say their state)."""
    o = _options(options)
    rows: List[Check] = []
    for key, why in needed_models(o):
        rows += _guard(f"models:{key}", f"{_model_name(key)} ({why})", lambda k=key, w=why: check_model(k, w, missing_fn))
    if str(o.get("convergence_mode")) != "Fixed":
        rows += _guard("models:convergence", "Auto convergence model", lambda: check_convergence(exists_fn))
    return rows


# ---- 5. packages ----------------------------------------------------------------------------

def needed_packages(options: Optional[Mapping[str, Any]] = None) -> List[str]:
    """The package rows (Models window, kind "package") this run needs: what the needed models carry
    (none today) and what the caller says the stages' settings need (options "packages")."""
    from studio import model_catalog as mc
    o = _options(options)
    keys = [k for k, _w in needed_models(o) if k in mc.MODELS_BY_KEY and mc.MODELS_BY_KEY[k].extra]
    keys += [str(k) for k in (o.get("packages") or ())]
    return list(dict.fromkeys(keys))


def _packages_ready(key: str) -> bool:
    from studio import model_catalog as mc
    return mc.packages_ready(mc.MODELS_BY_KEY[key])


def check_packages(keys: Sequence[str], ready_fn: Callable[[str], bool] = _packages_ready) -> Optional[Check]:
    """None when no package is needed; else one row."""
    if not keys:
        return None
    lacking = [k for k in keys if not ready_fn(k)]
    if not lacking:
        return Check("packages", "Extra packages", "ok", "Installed.")
    names = " and ".join(_model_name(k) for k in lacking)
    return Check("packages", "Extra packages", "fail",
                 f"{names} {'is' if len(lacking) == 1 else 'are'} switched on in the stages' settings but not "
                 "installed; install from Settings > Studio > Models, or switch it off.", "open_models")


# ---- 6. project folder ----------------------------------------------------------------------

def write_probe(folder: Path) -> str:
    """"" when a file can be written in `folder` (one uniquely named temp file, made and removed),
    else why not."""
    try:
        fd, name = tempfile.mkstemp(prefix=".studio_preflight_", dir=str(folder))
    except OSError as e:
        return e.strerror or str(e)
    try:
        os.close(fd)
    finally:
        try:
            os.remove(name)
        except OSError:
            pass
    return ""


def _existing(path: Path) -> Optional[Path]:
    """`path`, or its nearest parent that exists."""
    p = path
    while not p.exists():
        if p.parent == p:
            return None
        p = p.parent
    return p


def _inside(child: Path, parent: Path) -> bool:
    c, p = os.path.normcase(os.path.abspath(str(child))), os.path.normcase(os.path.abspath(str(parent)))
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


def check_project(project_dir: str, source: str = "",
                  writer: Callable[[Path], str] = write_probe) -> Check:
    """The project folder: there or can be made, takes a file, isn't one of the stage folders beside the
    movie; says when it holds a paused conversion or other files."""
    title = "Project folder"
    if not str(project_dir or "").strip():
        return Check("project", title, "fail", "Choose a project folder for the conversion.", "choose_folder")
    p = Path(project_dir).expanduser()
    if not p.is_absolute():
        return Check("project", title, "fail", "Give the project folder's whole path, with the drive.", "choose_folder")
    if p.exists() and not p.is_dir():
        return Check("project", title, "fail", "That is a file, not a folder; choose a folder.", "choose_folder")
    if source:
        beside = Path(source).expanduser().parent
        for name in STAGE_FOLDERS:
            if _inside(p, beside / name):
                return Check("project", title, "fail", f"This folder is inside the movie's own {name} folder, "
                             "where a stage keeps its files; choose another folder.", "choose_folder")
    base = _existing(p)
    if base is None or not base.is_dir():
        return Check("project", title, "fail", "Neither this folder nor its drive can be found.", "choose_folder")
    why = writer(base)
    if why:
        return Check("project", title, "fail", f"Studio can't write in {base}: {why}.", "choose_folder")
    if base != p:
        return Check("project", title, "ok", "The folder will be made when the conversion starts.")
    if (p / RUN_FILE).is_file():
        return Check("project", title, "ok", "A paused conversion is here and can be resumed.")
    if any(p.iterdir()):
        return Check("project", title, "warn", "This folder already holds other files; the conversion will add "
                     "its own beside them.", "choose_folder")
    return Check("project", title, "ok", "Empty and ready.")


# ---- 7. disk --------------------------------------------------------------------------------

def _inpaint_height(value: Any) -> Optional[int]:
    m = re.search(r"(\d{3,4})", str(value or ""))
    return int(m.group(1)) if m else None


def check_disk(project_dir: str, facts: Optional[dict], options: Optional[Mapping[str, Any]] = None,
               free_fn: Callable[[str], Any] = shutil.disk_usage,
               estimate_fn: Callable[..., Dict[str, int]] = disk.estimate) -> Check:
    """disk.estimate's peak against the free space on the project's drive."""
    title = "Disk space"
    if not facts or not facts.get("frames"):
        return Check("disk", title, "fail", "The space needed can't be worked out until the movie can be read.")
    o = _options(options)
    frames = int(facts["frames"])
    if facts.get("duration"):                    # the end credits, when they stay in 2D, take next to nothing
        from studio.autoconvert.plan import Options
        frames = max(1, int(frames * Options.from_dict(dict(options or {})).converted_share(float(facts["duration"]))))
    need = int(estimate_fn(facts["width"], facts["height"], frames, order=str(o["order"]),
                           group_size=int(o["group_size"]), clips=int(o.get("clips") or 0),
                           keep_intermediates=bool(o["keep_intermediates"]),
                           inpaint_height=_inpaint_height(o.get("inpaint_resolution")))["peak"])
    p = Path(project_dir).expanduser() if str(project_dir or "").strip() else None
    base = _existing(p) if p is not None else None
    if base is None:
        return Check("disk", title, "fail", f"Needs about {disk.human(need)}; choose a project folder on a drive "
                     "that exists to check its free space.", "choose_folder")
    got = free_fn(str(base))
    free = int(getattr(got, "free", got))
    where = base.drive or base.anchor or str(base)
    said = f"Needs about {disk.human(need)}, {disk.human(free)} free on {where}"
    if free < need:
        return Check("disk", title, "fail", said + "; free some space or choose a folder on a bigger drive.",
                     "choose_folder")
    if free < need * MARGIN:
        return Check("disk", title, "warn", said + ", which is cutting it close.", "choose_folder")
    return Check("disk", title, "ok", said + ".")


# ---- 8. settings ----------------------------------------------------------------------------

def check_settings(validators: Sequence[Tuple[str, Callable[[], str]]] = ()) -> List[Check]:
    """A row per stage validator ((title, fn returning "" or a problem sentence)); none: one "ok" row."""
    if not validators:
        return [Check("settings", "Stage settings", "ok", "Nothing to check.")]
    rows: List[Check] = []
    for i, (title, fn) in enumerate(validators, start=1):
        def one(title=title, fn=fn, i=i) -> Check:
            problem = str(fn() or "").strip()
            if problem:
                return Check(f"settings:{i}", title, "fail", problem)
            return Check(f"settings:{i}", title, "ok", "Settings are fine.")
        rows += _guard(f"settings:{i}", title, one)
    return rows


# ---- 9. machine -----------------------------------------------------------------------------

def nothing_running() -> str:
    """The default for busy_fn: this module can't see Studio's stages; the page passes its own
    (GpuJobs.running()'s name)."""
    return ""


def check_machine(busy_fn: Callable[[], str] = nothing_running) -> Check:
    """No stage is running a job now."""
    name = str(busy_fn() or "").strip()
    if name:
        return Check("machine", "Graphics card", "fail", f"{name} is running; wait for it to finish or stop it.")
    return Check("machine", "Graphics card", "ok", "No other job is running.")


# ---- the whole list -------------------------------------------------------------------------

def run(source: str, project_dir: str, options: Optional[Mapping[str, Any]] = None, *,
        problems_fn: Callable[[], List[Tuple[str, str]]] = env_check.problems,
        probe_fn: Callable[[str], Optional[dict]] = probe_source,
        missing_fn: Callable[[str], Optional[int]] = catalog_missing,
        exists_fn: Callable[[str], bool] = os.path.isfile,
        packages_fn: Callable[[str], bool] = _packages_ready,
        writer: Callable[[Path], str] = write_probe,
        free_fn: Callable[[str], Any] = shutil.disk_usage,
        estimate_fn: Callable[..., Dict[str, int]] = disk.estimate,
        settings_checks: Sequence[Tuple[str, Callable[[], str]]] = (),
        busy_fn: Callable[[], str] = nothing_running) -> List[Check]:
    """Every row, in order: tools, source, hdr, models, packages (only when one is needed), project,
    disk, settings, machine. `options` are Auto Convert's (plan.Options.to_dict(), plus "clips",
    "scenecut_detector" and "packages" when known). Never raises."""
    o = _options(options)
    facts: Dict[str, Any] = {}

    def probed() -> Optional[dict]:
        if "v" not in facts:
            try:
                ok = bool(str(source or "").strip()) and os.path.isfile(source)
                facts["v"] = probe_fn(source) if ok else None
            except Exception:
                logger.exception("Probing %s failed", source)
                facts["v"] = None
        return facts["v"]

    rows: List[Check] = []
    rows += _guard("tools", "FFmpeg and graphics driver", lambda: check_tools(problems_fn))
    rows += _guard("source", "Movie", lambda: check_source(source, probed() or {}, probe_fn))
    rows += _guard("hdr", "Colour", lambda: check_hdr(probed(), bool(o.get("hdr_retag"))))
    rows += _guard("scan", "Picture", lambda: check_scan(probed()))
    rows += _guard("models", "Models", lambda: check_models(o, missing_fn, exists_fn))
    rows += _guard("packages", "Extra packages",
                   lambda: [c for c in [check_packages(needed_packages(o), packages_fn)] if c is not None])
    rows += _guard("project", "Project folder", lambda: check_project(project_dir, source, writer))
    rows += _guard("disk", "Disk space", lambda: check_disk(project_dir, probed(), o, free_fn, estimate_fn))
    rows += _guard("settings", "Stage settings", lambda: check_settings(settings_checks))
    rows += _guard("machine", "Graphics card", lambda: check_machine(busy_fn))
    return rows
