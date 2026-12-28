"""Auto Mode only borrows the stages' settings (user, 2026-12-21: "do not let auto modes settings permanently change
studios" -- a run's Full SBS stayed on Merging, which was on Split L/R): the real stages and adapters, a run made up
through the sequencer's state. While it runs the stages have the run's settings; ended, paused or stopped they have the
page's own back; one changed by hand during the run keeps that; Studio closed mid-run puts them back at the next start.
Offscreen, no stage is started; configs and last_jobs.json redirected.
"""
import json
import os, sys, tempfile, hashlib, time, json
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
import _fixtures
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, QObject, QPoint, QPointF, Q_ARG, Qt, qInstallMessageHandler
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if (".qml" in m or "qml" in m.lower()) else None)
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from studio import app as A

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
objs["Shell"].setProperty("uiScale", "1.0")
win = engine.rootObjects()[0]
win.resize(1400, 950); win.show()
fails = []


def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok:
        fails.append(label)


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)


def walk(it, out):
    for c in it.childItems():
        out.append(c); walk(c, out)
    return out


def everything():
    root = win.contentItem()
    while root.parentItem():
        root = root.parentItem()
    return walk(root, [])


def named(n):
    return [c for c in everything() if c.objectName() == n and c.isVisible()]



from studio.autoconvert import adapters as AD
from studio.autoconvert.plan import Options
ac = objs["AutoConvert"]; seq = ac.sequencer
seq = seq() if callable(seq) else seq
ads = seq._adapters
mg, sp, ip, v2, dc = (objs[n] for n in ("Merging", "Splatting", "Inpainting", "InpaintingV2", "DepthCrafter"))
OWN = [(mg, "output_format", "Split L/R Output"), (mg, "pad_to_16_9", True), (mg, "dnxhr_fullres_split", True),
       (sp, "enable_full_res", False), (sp, "multi_map", True), (sp, "auto_strength", False), (sp, "max_disp", "26.0"),
       (ip, "skip_hires_blend", True), (v2, "inference_steps", "7"), (v2, "tile_num", "3"),
       (dc, "auto_resolution_var", True), (dc, "process_as_segments_var", True)]
def own():
    for ctl, k, v in OWN:
        ctl._map.insert(k, v); ctl._on_value_changed(k, v)
    pump(0.2)
    return all_values()
def all_values():
    return {(c.__class__.__name__, k): c._map.value(k) for c in (mg, sp, ip, v2, dc) for k in c._map.keys()}
def differ(a, b): return {k: (a[k], b[k]) for k in a if a[k] != b[k]}
run = {"source": "", "project_dir": str(tmp / "movie"), "inpaint_engine": "v2", "inpaint_resolution": "896x480", "dc_resolution": "1024x576",
       "strength_mode": "auto", "auto_min": 5.0, "auto_mid": 9.0, "auto_max": 12.0, "quality": "balanced", "dnxhr": False}
def borrow():
    """What each stage's start does to its page, without starting it."""
    AD.retarget(ads, str(tmp / "movie"), run)
    seq._set(state="running"); seq.changed.emit(); pump(0.1)
    for a in (ads["depthcrafter"], ads["splatting"], ads["inpainting"].v1, ads["inpainting"].v2, ads["merging"]):
        a.apply_options()
    pump(0.2)
def ended(state):
    seq._set(state=state); seq.changed.emit(); pump(0.4)

before = own()
borrow()
check("a run puts its own settings on the stages", mg._map.value("output_format") == "Full SBS (Left-Right)"
      and sp._map.value("enable_full_res") is True and str(v2._map.value("inference_steps")) == "4", str(len(differ(before, all_values()))))
for state in ("finished", "paused", "stopped", "attention"):
    ended(state)
    left = differ(before, all_values())
    check(f"{state}: every page has its own settings back, Merging on Split L/R", not left, str(left)[:400])
    before = own(); borrow()
mg._map.insert("output_format", "Double SBS"); mg._on_value_changed("output_format", "Double SBS")
ads["splatting"].apply_options()                    # the next stage of the same run
ended("finished")
left = differ(before, all_values())
check("one changed by hand during the run stays as it was set", list(left) == [("MergingController", "output_format")]
      and mg._map.value("output_format") == "Double SBS", str(left)[:300])
# Studio closed mid-run: the settings files hold the run's values, the record beside them the page's own
before = own(); borrow(); borrow()
from studio.autoconvert import borrow as BR
seq._state = "idle"
BR.borrowed._held = {}                              # a new session knows only the file
BR.borrowed.open(); pump(0.4)
left = differ(before, all_values())
check("closed mid-run: the next start puts them back", not left, str(left)[:300])
pump(1.5)
saved = json.loads((ss.CONFIG_DIR / "merging.json").read_text(encoding="utf-8"))
check("...and the settings file has them", saved.get("output_format") == "Split L/R Output", str(saved.get("output_format")))
check("no QML warnings", not warns, str(warns[:3]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
print("last_jobs unchanged:", h1 == h0, flush=True)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails or h1 != h0 else 0)
