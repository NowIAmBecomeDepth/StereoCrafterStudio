"""The whole job's ETA on Splatting's and Merging's bars (studio/batch_eta.py; user, 2026-12-12: "an overall
eta to splat and merge? clips are fast so ... only an eta for more than 1 clip in a job").

The controllers fed as their jobs feed them -- Splatting's progress queue, Merging's engine vars -- with the
estimate's clock stood in, so no GPU and no render: "Batch N/A" until the first clip has finished, then the
pace x the frames left, in the same words as Inpainting's ("Batch 10 min · <finish time>"); a one-clip job
shows none. Offscreen, the ``small`` fixture's clips for the frame counts -- never the user's clips. Configs
and last_jobs.json redirected."""
import os, sys, tempfile, hashlib, time, types
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
for _s in (sys.stdout, sys.stderr): _s.reconfigure(encoding="utf-8", errors="backslashreplace")
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
import _fixtures
FIX = tmp / "fx"; _fixtures.copy("small", FIX)
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, qInstallMessageHandler
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if ("ActionBar" in m or "batchEta" in m) else None)
from PySide6.QtGui import QGuiApplication
from studio import app as A

fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok: fails.append(label)
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
def walk(it, out):
    for c in it.childItems():
        out.append(c); walk(c, out)
    return out
def shown(page, name):
    items = [c for c in walk(page, []) if c.objectName() == name and c.isVisible()]
    return items[0].property("text") if len(items) == 1 else f"<{len(items)} visible>"

class Clock:
    t = 1000.0
    def __call__(self): return self.t
class Alive:
    def is_alive(self): return True

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
objs["Shell"].setProperty("uiScale", "1.0")
win.show(); pump(0.8)
stage = [c for c in walk(win.contentItem(), []) if c.objectName() == "stage"][0]

# ---- Splatting: a two-clip batch, one clip at a time
sp = objs["Splatting"]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(1.0)
spp = stage.property("pages").property(1).toQObject()
clips = [str(FIX / "src" / f"{c}.mp4") for c in ("clipA", "clipB")]
clock = Clock()
def splat_run(n_clips):
    sp._run_values = {"enable_full_res": True, "enable_low_res": False, "high_vram_mode": False}
    sp._eta_begin(types.SimpleNamespace(only_videos=clips[:n_clips], is_test_mode=False))
    sp._eta._clock = clock
    sp._busy = True; sp._thread = Alive(); sp.stateChanged.emit()
    sp._queue.put(("total", n_clips))
def say(*msgs):
    for m in msgs:
        sp._queue.put(m)
    sp._drain(); pump(0.2)
def clip_starts(i, n):
    name = os.path.splitext(os.path.basename(clips[i]))[0]
    say(("clip", (i + 1, n)), ("update_info", {"filename": name}), ("update_info", {"frames": 48}),
        ("status", f"Processing Full-Resolution for {name}"))

splat_run(2)
check("Splatting: the plan's frames from Upcoming Jobs' counts (the fixture's 48 a clip)",
      [round(f) for f in sp._eta._plan.values()] == [48, 48], str(sp._eta._plan))
check("...nothing shown before the batch says how many clips", not sp.property("batchEtaShown"))
clip_starts(0, 2)
check("...shown once it says two", sp.property("batchEtaShown"))
clock.t += 300; say(("processed", 24))
check("...'Batch N/A' through the first clip", shown(spp, "batchEtaHeader") == "Batch N/A"
      and sp.property("batchEta") == -1, shown(spp, "batchEtaHeader"))
clock.t += 300; say(("processed", 48), ("tasks_done", 1))
clip_starts(1, 2)
# clipA's 48 frames took 600 s: clipB's 48 to go are 600 s -- 10 min
check("...then the job's pace x the frames left", abs(sp.property("batchEta") - 600) < 1e-6, str(sp.property("batchEta")))
txt = shown(spp, "batchEtaHeader")
check("...in Inpainting's words: 'Batch 10 min · <finish time>'", txt.startswith("Batch 10 min \u00b7 "), txt)
# ...clear of Open Console, which sat in the same corner of a bare foot (user, 2026-12-14: "console button and batch
# eta clash")
from PySide6.QtCore import QPointF, QRectF as _QR
def _rect(it):
    p0 = it.mapToScene(QPointF(0, 0)); return _QR(p0.x(), p0.y(), it.width(), it.height())
_eta = [c for c in walk(spp, []) if c.objectName() == "batchEtaHeader" and c.isVisible()]
_oc = [c for c in walk(spp, []) if c.objectName() == "openConsole" and c.isVisible()]
check("...beside Open Console, not under it", len(_eta) == 1 and len(_oc) == 1
      and not _rect(_eta[0]).intersects(_rect(_oc[0])) and _rect(_eta[0]).right() <= _rect(_oc[0]).left(),
      f"eta {[_rect(e).getRect() for e in _eta]} console {[_rect(o).getRect() for o in _oc]}")
clock.t += 300; say(("processed", 24))
check("...and it moves with the running clip", abs(sp.property("batchEta") - 300) < 1e-6
      and shown(spp, "batchEtaHeader").startswith("Batch 5 min"), shown(spp, "batchEtaHeader"))
sp._busy = False; sp._thread = None; sp.stateChanged.emit(); sp.infoChanged.emit(); pump(0.3)
check("...gone when the batch ends", shown(spp, "batchEtaHeader") == "<0 visible>", shown(spp, "batchEtaHeader"))

splat_run(1)
clip_starts(0, 1)
clock.t += 100; say(("processed", 24))
check("Splatting: a one-clip batch shows no ETA", not sp.property("batchEtaShown")
      and shown(spp, "batchEtaHeader") == "<0 visible>", shown(spp, "batchEtaHeader"))
sp._busy = False; sp._thread = None; sp.stateChanged.emit(); pump(0.2)

# ---- a finished batch's pace starts the next one like it, High VRAM Mode's too (user, 2026-12-28)
def splat_job(high):
    n = 4
    sp._run_values = {"enable_full_res": True, "high_vram_mode": high, "high_vram_jobs": 2, "codec": "H.265"}
    sp._eta_begin(types.SimpleNamespace(only_videos=clips, is_test_mode=False))
    sp._eta._clock = clock
    sp._busy = True; sp._thread = Alive(); sp.stateChanged.emit()
    say(("total", n)); first = None
    for i in range(0, n, 2 if high else 1):
        if high:
            say(("clip", (i + 2, n)), ("jobs", [{"name": f"j{k}.mp4", "frames": [0, 0], "done": [False, False]} for k in (i, i + 1)]))
        else:
            say(("clip", (i + 1, n)), ("update_info", {"filename": f"j{i}"}), ("update_info", {"frames": 48}))
        first = sp.property("batchEta") if first is None else first
        clock.t += 60
        if high:
            say(("job_done", f"j{i}"), ("job_done", f"j{i + 1}"), ("jobs", []))
    sp._eta_learn(True)
    sp._busy = False; sp._thread = None; sp.stateChanged.emit(); pump(0.1)
    return first
for _high, _want in ((False, 240), (True, 120)):
    _a, _b = splat_job(_high), splat_job(_high)
    check(f"Splatting: a batch like one done before has its ETA from the first clip (High VRAM Mode {_high})",
          _a == -1 and abs(_b - _want) < 2, f"{_a} {_b}")

# ---- Merging: three clips through the engine's vars
mg = objs["Merging"]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 3), Q_ARG("QVariant", True)); pump(1.0)
mgp = stage.property("pages").property(3).toQObject()
def merge_run():
    mg._eta_begin(None)
    mg._eta._clock = clock
    mg._busy = True; mg.stateChanged.emit(); mg.infoChanged.emit()
def merge_clip(name, frames, done):
    if done:
        mg._on_var("progress", done)
    mg._on_var("current_filename", name); mg._on_var("current_total_frames", str(frames)); pump(0.2)

merge_run()
mg._on_var("progress", 0); mg._on_var("progress_maximum", 3)
merge_clip("m1_inpainted_right_eye.mp4", 40, 0)
check("Merging: shown for a three-clip batch, 'Batch N/A' before a clip has finished",
      mg.property("batchEtaShown") and shown(mgp, "batchEtaHeader") == "Batch N/A", shown(mgp, "batchEtaHeader"))
clock.t += 120
merge_clip("m2_inpainted_right_eye.mp4", 80, 1)
# 40 frames in 120 s = 3 s a frame; m2's 80 and m3's (the mean, 60) to go = 420 s = 7 min
check("...then the pace x the frames left (an uncounted clip at the mean)",
      abs(mg.property("batchEta") - 420) < 1e-6, str(mg.property("batchEta")))
check("...on the Progress heading", shown(mgp, "batchEtaHeader").startswith("Batch 7 min \u00b7 "), shown(mgp, "batchEtaHeader"))
mg._busy = False; mg._eta_on = False; mg.stateChanged.emit(); mg.infoChanged.emit(); pump(0.3)
check("...gone when the batch ends", shown(mgp, "batchEtaHeader") == "<0 visible>", shown(mgp, "batchEtaHeader"))

merge_run()
mg._on_var("progress", 0); mg._on_var("progress_maximum", 1)
merge_clip("m1_inpainted_right_eye.mp4", 40, 0)
check("Merging: a one-clip batch shows no ETA", not mg.property("batchEtaShown")
      and shown(mgp, "batchEtaHeader") == "<0 visible>", shown(mgp, "batchEtaHeader"))
mg._busy = False; mg._eta_on = False; mg.stateChanged.emit(); pump(0.2)

# ---- the pace of a finished job starts the next one like it (user, 2026-12-28)
def job():
    merge_run()
    mg._on_var("progress", 0); mg._on_var("progress_maximum", 4)
    first = None
    for i in range(4):
        if i:
            mg._on_var("progress", i)
        mg._on_var("current_filename", f"m{i}_inpainted_right_eye.mp4"); mg._on_var("current_resolution", "3840x1038")
        mg._on_var("current_total_frames", "100"); pump(0.1)
        first = mg.property("batchEta") if first is None else first
        clock.t += 30
    mg._on_var("progress", 4)
    mg._eta_learn()
    mg._busy = False; mg._eta_on = False; mg.stateChanged.emit(); pump(0.1)
    return first
_one, _two = job(), job()
check("Merging: a job like one done before has its ETA from the first clip", _one == -1 and abs(_two - 120) < 1, f"{_one} {_two}")

check("no QML warnings from the bar", not warns, str(warns[:3]))
check("last_jobs.json untouched", (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None) == h0)
print("\nRESULT:", "PASS" if not fails else f"FAIL ({len(fails)})")
_fixtures.exit_now(1 if fails else 0)
