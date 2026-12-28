"""The stage pages made after the first frame (user, 2026-12-04: "how else can we make ui navigation and startup
faster"): as the app starts (build(defer_pages=True), main()'s way), only the stage showing is made before the
window's first frame; the others follow right after it; a stage asked for before its turn is made there and then,
and works. Real app, offscreen; configs and last_jobs.json redirected; no clips. No GPU.
"""
import os, sys, tempfile, hashlib, time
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
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, QObject
from PySide6.QtGui import QGuiApplication
from studio import app as A

fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok: fails.append(label)

qapp = QGuiApplication(sys.argv)
warnings = []
t0 = time.perf_counter()
engine, objs = A.build(qapp, defer_pages=True)
engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
built_ms = (time.perf_counter() - t0) * 1000
win = engine.rootObjects()[0]
def walk(it, out):
    for c in it.childItems():
        out.append(c); walk(c, out)
    return out
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
stage = [c for c in walk(win.contentItem(), []) if c.objectName() == "stage"][0]
def made():
    return [stage.property("loaders").property(i).toQObject().property("item") is not None for i in range(5)]

first = made()
cur = stage.property("current")
check("before the first frame: only the stage showing is made", first == [i == cur for i in range(5)],
      f"{first} (showing {cur}; build {built_ms:.0f} ms)")
other = 3 if cur != 3 else 1
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", other), Q_ARG("QVariant", True))
check("a stage asked for before its turn is made there and then",
      made()[other] and stage.property("current") == other)
pg = stage.property("loaders").property(other).toQObject().property("item")
check("...and shows", pg is not None and pg.property("visible") is True)
win.show()
end = time.time() + 10
while time.time() < end and not all(made()):
    pump(0.1)
check("after the first frame: every page made", all(made()), str(made()))
check("allPagesMade says so", stage.property("allPagesMade") is True)
# a page in a Loader's Component once bound `prompt: prompt` to itself (null): About and every question broke
dlg = [o for o in win.findChildren(QObject) if o.objectName() == "prompt"]
got = [stage.property("loaders").property(i).toQObject().property("item").property("prompt") for i in range(5)]
check("every page asks through the window's Prompt", len(dlg) == 1 and all(g is dlg[0] for g in got),
      str([type(g).__name__ for g in got]))
# no freeze on a first visit while torch is still loading (it no longer loads at the start): every stage, Depth
# Map's model tabs and Extra's tools, a 10 ms timer watching the window's thread
from PySide6.QtCore import QTimer
gaps = []; last = [time.perf_counter()]
def tick():
    t = time.perf_counter(); gaps.append((t - last[0]) * 1000); last[0] = t
timer = QTimer(); timer.setInterval(10); timer.timeout.connect(tick); timer.start()
pages = lambda i: stage.property("loaders").property(i).toQObject().property("item")
# Extra opens on Scene Cut, whose engine starts loading (torch with it); the Depth Map Editor straight after
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 4), Q_ARG("QVariant", False)); pump(0.05)
pages(4).setProperty("tool", 1); pump(4.0)
for t in (2, 0, 1):
    pages(4).setProperty("tool", t); pump(1.0)
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", False)); pump(0.6)
for e in (1, 2, 3, 0):
    pages(0).setProperty("engine", e); pump(0.6)
timer.stop()
check("first visits while torch loads: the window never stops for long", max(gaps) < 400,
      f"worst {max(gaps):.0f} ms; torch loaded by now: {'torch' in sys.modules}")
for i in range(5):
    QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", i), Q_ARG("QVariant", False)); pump(0.6)
    p = stage.property("loaders").property(i).toQObject().property("item")
    check(f"stage {i} shows (switched with the slide)", stage.property("current") == i and p.property("visible") is True
          and abs(p.property("x")) < 1 and p.property("opacity") > 0.99)
check("no QML warnings", not warnings, "; ".join(warnings[:3]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
check("last_jobs.json unchanged", h0 == h1)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails else 0)
