"""Headless: changing Input Source Clips or Input Depth Maps reloads the preview (fixture only).

User, 2026-11-29: a Depth Pro 2 map wouldn't preview. The clip was loaded while Input Depth Maps still
pointed somewhere else, the name lookup found no map there, and the clip kept an empty depth path:
every frame after failed ("could not load depth frame (reader=None, path=None)") although the right
map was then chosen, until Studio was restarted and Load Preview pressed. Now a change to either path
while a preview is up reloads it at the clip and frame on screen, as Load Preview does.
"""
import os, sys, shutil, tempfile, hashlib, time, threading
from pathlib import Path
import _fixtures
os.environ["QT_QPA_PLATFORM"] = "offscreen"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
FIX = tmp / "fx"; _fixtures.copy("small", FIX)
WRONG = tmp / "elsewhere" / "Desktop"; WRONG.mkdir(parents=True)     # a folder without the clip's map
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from PySide6.QtCore import QCoreApplication, QEventLoop
from PySide6.QtGui import QGuiApplication
app = QGuiApplication(sys.argv)
from studio.shell import StudioShell
from studio.stages.splatting.controller import SplattingController
fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok: fails.append(label)
def settle(pv, t=60):
    end = time.time() + t
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 20); time.sleep(0.02)
        with pv._cv:
            idle = not pv._jobs
        if idle and not pv._loading and pv._idle.is_set() and not any(
                getattr(pv, n).isActive() for n in ("_render_timer", "_overlay_timer", "_path_timer")
                if hasattr(pv, n)):
            for _ in range(10):
                QCoreApplication.processEvents(QEventLoop.AllEvents, 20); time.sleep(0.02)
            return
fwd = lambda p: str(p).replace("\\", "/")
clip_a, clip_b = sorted((FIX / "src").glob("*.mp4"))[:2]
DEPTH2 = tmp / "depth2"; shutil.copytree(FIX / "depth", DEPTH2, ignore=shutil.ignore_patterns("*.fssidecar"))
shell = StudioShell()
ctl = SplattingController(shell)
pv = ctl.preview
pv._idle = threading.Event(); pv._idle.set()
_o = pv._do
def _do(*a, **k):
    pv._idle.clear()
    try: return _o(*a, **k)
    finally: pv._idle.set()
pv._do = _do
errors = []
pv.toast.connect(lambda k, t, m: errors.append((k, t, m)) if k == "error" else None)

# 1) the user's case: the clip loaded with Input Depth Maps on a folder without its map
for k, v in {"input_source_clips": fwd(clip_a), "input_depth_maps": fwd(WRONG),
             "output_splatted": fwd(FIX / "out"), "multi_map": False,
             "preview_source": "Splat Result", "preview_size": "100%"}.items():
    ctl._set(k, v)
pv.load(); settle(pv)
check("loaded with the wrong depth folder: no map", pv._depth == "", f"depth {pv._depth!r}")
ctl._set("input_depth_maps", fwd(FIX / "depth" / f"{clip_a.stem}_depth.mp4"))
settle(pv)
check("Input Depth Maps changed: the clip now has its map",
      Path(pv._depth or "x").name == f"{clip_a.stem}_depth.mp4", f"depth {pv._depth!r}")
check("...and a frame was drawn", pv._loaded and pv._image_w > 0, f"loaded {pv._loaded} w {pv._image_w}")

# 2) folders, a clip and frame other than the first: another depth folder, and the reload lands where it was
ctl._set("input_source_clips", fwd(FIX / "src")); settle(pv)
ctl._set("input_depth_maps", fwd(FIX / "depth")); settle(pv)
pv.step(1); settle(pv)
pv.seek(3); settle(pv)
at = (pv.videoIndex, pv._frame)
ctl._set("input_depth_maps", fwd(DEPTH2)); settle(pv)
check("a path change keeps the clip and frame on screen, with the new folder's map",
      at == (1, 3) and (pv.videoIndex, pv._frame) == at and Path(pv._depth or "x").parent == DEPTH2
      and Path(pv._depth).name == f"{clip_b.stem}_depth.mp4", f"{at} -> {(pv.videoIndex, pv._frame)} depth {pv._depth!r}")

# 3) typed letter by letter: one reload, not one a keystroke
loads = []
_s = pv._submit
pv._submit = lambda kind, arg=None: (loads.append(kind) if kind == "load" else None, _s(kind, arg))[1]
base = fwd(FIX / "depth")
for i in range(1, len(base) + 1):
    ctl._set("input_depth_maps", base[:i])
    QCoreApplication.processEvents(QEventLoop.AllEvents, 5)
settle(pv)
check("a path typed out reloads once", loads.count("load") == 1, f"loads {loads.count('load')}")
pv._submit = _s

# 4) no preview up: nothing loads by itself
pv.clear(); settle(pv)
loads.clear(); pv._submit = lambda kind, arg=None: (loads.append(kind) if kind == "load" else None, _s(kind, arg))[1]
ctl._set("input_depth_maps", fwd(WRONG)); settle(pv)
check("no preview shown: a path change loads nothing", not loads and not pv._loaded, f"loads {loads}")
pv._submit = _s
check("no error toasts", not errors, str(errors)[:300])
pv.shutdown()
_lj = h0 == (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None); print("last_jobs unchanged:", _lj)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(0 if not fails and _lj else 1)
