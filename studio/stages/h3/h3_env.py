"""h3_env.py -- where H3Depth lives, whether it is ready, and setting it up (Settings > Studio > Models).

H3Depth (Rowan3D, on MiniMax H3) runs in its OWN environment as a separate process, as ROSE does: it needs ComfyUI,
which pins other packages than Studio. Everything is in one folder of the models folder:

    H3Depth/
      .venv/                          its Python 3.13 (PyTorch cu130)
      ComfyUI/                        ComfyUI at COMFY_COMMIT; no server is ever started
      custom_nodes/h3_depth_tools/    Rowan's nodes at the pinned revision (GPL-3.0)
      models/                         MiniMax H3 (int8), its video VAE, the depth LoRA and the depth heads
      LICENSE, NOTICE                 MiniMax H3 Community License
      .studio_setup                   written last: what was set up, so a stopped set-up never counts as done

The model files are parts of the "h3" row (studio/model_catalog.py) and come down with the other models' downloader.
No Qt and no torch here.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, List, Optional

from core import weights_paths

logger = logging.getLogger("h3depth")

HERE = Path(__file__).resolve().parent
WORKER = HERE / "h3_worker.py"
REQUIREMENTS = HERE / "requirements.txt"
NAME, MARKER = "H3Depth", ".studio_setup"

#: ComfyUI v0.49.3, the version the tab was built and measured on
COMFY_COMMIT = "a75193d3fb7218b5bc53d8be6f2542a6cbcc5def"
COMFY_ZIP = f"https://github.com/Comfy-Org/ComfyUI/archive/{COMFY_COMMIT}.zip"
PYTHON = "3.13"
TORCH = ["torch==2.13.0", "torchvision==0.28.0"]
TORCH_INDEX = "https://download.pytorch.org/whl/cu130"
#: free room its packages want beside the models: the environment, ComfyUI and uv's cache
ENV_ROOM = 12e9

NODES = ("custom_nodes", "h3_depth_tools")
#: files of the pack with nothing in them: the downloader takes an empty file for a missing one
EMPTY = ["rowan3d/__init__.py", "vendor/__init__.py", "vendor/iw3/__init__.py", "vendor/nt_iw3/__init__.py",
         "vendor/nt_iw3/models/__init__.py", "vendor/nunif/__init__.py", "vendor/nunif/modules/__init__.py"]

UNET = "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
VAE = "minimax_h3_video_vae_fp16.safetensors"
LORA = "minimax_h3_depth_d10_step40000.safetensors"
HEAD = "h3_depth_head_c_d10.safetensors"
HEAD_2X = "h3_depth_head_2x_d10.safetensors"

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---- where, and what is there --------------------------------------------------------------------

def folder() -> Path:
    """H3Depth/ in the models folder, or in <repo>/weights when it was set up there."""
    return weights_paths.find(NAME, marker=MARKER)


def python(base: Optional[Path] = None) -> Path:
    return (base or folder()) / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def stamp() -> str:
    """What a finished set-up of this version of Studio is."""
    from studio import model_catalog as C
    torch = " ".join(TORCH)
    return f"comfyui {COMFY_COMMIT}\nh3depth {C.H3_NODES.revision}\n{torch}\n"


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _models(base: Path, two_x: bool) -> List[Path]:
    m = base / "models"
    out = [m / "diffusion_models" / UNET, m / "vae" / VAE, m / "loras" / LORA, m / "depth_heads" / HEAD]
    return out + ([m / "depth_heads" / HEAD_2X] if two_x else [])


def missing(two_x: bool = True) -> List[str]:
    """What isn't there yet ([]: ready). A set-up of an older Studio, or one that was stopped, says "its set-up"."""
    if os.environ.get("STUDIO_NO_H3"):          # the checks (_fixtures.py): as on a PC without it
        return ["its set-up"]
    base = folder()
    need = [python(base), base / "ComfyUI" / "main.py", base.joinpath(*NODES) / "long_video.py", *_models(base, two_x)]
    out = [p.name for p in need if not p.is_file()]
    if not out and _read(base / MARKER) != stamp():
        out.append("its set-up")
    return out


def ready() -> bool:
    return not missing()


# ---- setting it up -------------------------------------------------------------------------------

Say = Callable[[float, str], None]


def setup(progress: Say, stop: threading.Event, procs: Optional[list] = None,
          wait: Optional[Callable[[], str]] = None, check: bool = True) -> None:
    """Everything above, skipping what is there. progress(0..1, or -1 while there is no fraction, text). Safe to run
    again after a Stop or a failure. `wait()` gives a reason to hold back (a job running). Raises model_catalog.Stopped
    on a Stop and RuntimeError on a failure."""
    from studio import model_catalog as C
    base = folder()
    marker = base / MARKER
    base.mkdir(parents=True, exist_ok=True)
    if _read(marker) != stamp():
        marker.unlink(missing_ok=True)

    def hold() -> None:
        while wait is not None:
            why = wait()
            if not why:
                return
            progress(-1.0, f"Waiting: {why}")
            if stop.wait(2.0):
                raise C.Stopped()

    # the environment first: if this PC can't build it, that shows before the 27 GB
    hold()
    _comfy(base, progress, stop)
    hold()
    _packages(base, progress, stop, procs)
    nodes, seen = base.joinpath(*NODES), base / ".studio_nodes"
    if _read(seen) != C.H3_NODES.revision:          # another version's nodes, or none: these files alone, afresh
        shutil.rmtree(nodes, ignore_errors=True)
    C.download(C.H3_PARTS, progress, stop, root=base.parent, procs=procs, wait=wait)
    for rel in EMPTY:
        (nodes / rel).parent.mkdir(parents=True, exist_ok=True)
        (nodes / rel).touch()
    seen.write_text(C.H3_NODES.revision, encoding="utf-8")
    if check:
        hold()
        _check(base, progress, stop, procs)
    marker.write_text(stamp(), encoding="utf-8", newline="\n")
    weights_paths.refresh()
    progress(1.0, "H3 is set up.")


def _comfy(base: Path, progress: Say, stop: threading.Event) -> None:
    """ComfyUI's source at COMFY_COMMIT, as GitHub's zip: no git needed."""
    from studio import model_catalog as C
    dest, seen = base / "ComfyUI", base / ".studio_comfyui"
    if _read(seen) == COMFY_COMMIT and (dest / "main.py").is_file():
        return
    part, side = base / "ComfyUI.zip.part", base / "ComfyUI.new"
    progress(-1.0, "ComfyUI: starting")
    try:
        with urllib.request.urlopen(COMFY_ZIP, timeout=60) as r, open(part, "wb") as f:
            got = said = 0
            while True:
                block = r.read(1 << 18)
                if not block:
                    break
                f.write(block)
                got += len(block)
                if got - said >= 4e6:
                    said = got
                    progress(-1.0, f"ComfyUI: {got / 1e6:.0f} MB")
                if stop.is_set():
                    raise C.Stopped()
        progress(-1.0, "ComfyUI: unpacking")
        shutil.rmtree(side, ignore_errors=True)
        with zipfile.ZipFile(part) as z:
            z.extractall(side)
        inner = [p for p in side.iterdir() if (p / "main.py").is_file()]
        if len(inner) != 1:
            raise RuntimeError("ComfyUI's download isn't what was expected.")
        seen.unlink(missing_ok=True)
        if dest.exists():
            shutil.rmtree(dest)
        os.replace(inner[0], dest)
        seen.write_text(COMFY_COMMIT, encoding="utf-8")
    except (OSError, zipfile.BadZipFile) as e:
        raise RuntimeError(f"ComfyUI could not be downloaded: {e}") from e
    finally:
        part.unlink(missing_ok=True)
        shutil.rmtree(side, ignore_errors=True)


def _packages(base: Path, progress: Say, stop: threading.Event, procs: Optional[list]) -> None:
    """Its Python and packages. uv returns at once when they are all there, so a stopped install carries on."""
    from studio import model_catalog as C
    uv = C._uv()
    if not python(base).is_file():
        _run([*uv, "venv", "--python", PYTHON, str(base / ".venv")], "H3's Python", progress, stop, procs)
    into = [*uv, "pip", "install", "--python", str(python(base))]
    _run([*into, *TORCH, "--index-url", TORCH_INDEX], "PyTorch for H3", progress, stop, procs)
    _run([*into, "-r", str(REQUIREMENTS)], "H3's packages", progress, stop, procs)


def _check(base: Path, progress: Say, stop: threading.Event, procs: Optional[list]) -> None:
    """The worker starts, sees the graphics card and finds its files (no model is loaded)."""
    lines = _run([str(python(base)), "-u", str(WORKER), "--selfcheck"], "Checking that H3 starts", progress, stop, procs,
                 cwd=str(base), env=worker_env(base))
    said = next((json.loads(ln[ln.find("@H3 ") + 4:]) for ln in lines if "@H3 " in ln and '"selfcheck"' in ln), None)
    if said is None:
        raise RuntimeError("H3 didn't start:\n" + "".join(lines[-8:]).strip())
    logger.info("H3's self-check: %s", said)
    if not said.get("cuda"):
        raise RuntimeError("H3 needs an NVIDIA graphics card, and its PyTorch can't use one on this PC. "
                           "A newer NVIDIA driver may fix it.")
    if said.get("missing") or said.get("unseen"):
        raise RuntimeError("H3 can't find: " + ", ".join(os.path.basename(p) for p in said["missing"] or said["unseen"]))


def worker_env(base: Optional[Path] = None) -> dict:
    """The environment H3's process gets: its own Python's, not Studio's."""
    env = dict(os.environ, PYTHONUTF8="1", H3DEPTH_DIR=str(base or folder()))
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
        env.pop(key, None)
    return env


def _run(cmd: List[str], label: str, progress: Say, stop: threading.Event, procs: Optional[list], cwd: Optional[str] = None,
         env: Optional[dict] = None) -> List[str]:
    """One step as a process: its last line and its time to `progress`; its lines back."""
    from studio import model_catalog as C
    logger.info("H3 set-up: %s", " ".join(cmd))
    env = env or dict(os.environ, NO_COLOR="1", PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if procs is not None:
        procs.append(proc)
    lines: List[str] = []
    reader = threading.Thread(target=lambda: lines.extend(proc.stdout), daemon=True)
    reader.start()
    began, told = time.monotonic(), -10.0
    try:
        while proc.poll() is None:
            if stop.wait(0.25):
                raise C.Stopped()
            took = time.monotonic() - began
            if took - told >= 2.0:
                told = took
                said = next((s.strip() for s in reversed(lines) if s.strip() and "@H3 " not in s), "working")
                progress(-1.0, f"{label}: {said[:90]} ({int(took) // 60}:{int(took) % 60:02d})")
    finally:
        if proc.poll() is None:
            if sys.platform == "win32":     # and what it started: uv's python.exe is only a launcher
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
            else:
                proc.kill()
            proc.wait()
        reader.join(timeout=5)
        if proc.stdout is not None:
            proc.stdout.close()
        if procs is not None and proc in procs:
            procs.remove(proc)
    if proc.returncode != 0:
        raise RuntimeError(f"{label} failed (exit {proc.returncode}).\n\n" + "".join(lines[-10:]).strip())
    return lines


if __name__ == "__main__":      # python -m studio.stages.h3.h3_env [setup]
    logging.basicConfig(level=logging.INFO)
    if sys.argv[1:] == ["setup"]:
        setup(lambda f, t: print(f"{f:5.2f} {t}", flush=True), threading.Event())
    print("ready" if ready() else "missing: " + ", ".join(missing()))
