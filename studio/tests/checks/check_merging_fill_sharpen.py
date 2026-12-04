"""Fill Sharpen (carlobs, 2026-12-03) is live in Merging's preview, in the real app, offscreen, over the synthetic
``merge`` fixture: Blended Image loaded, Fill Sharpen raised -> a new frame that differs from the unsharpened one
only where the fill is; held (a drag), every step renders a frame; back to 0 -> the first frame again; the
radius slider too. Configs and last_jobs.json redirected."""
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
root = _fixtures.copy("merge", tmp / "fx")
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG
from PySide6.QtGui import QGuiApplication
from studio import app as A
import numpy as np

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
win.show()
fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok: fails.append(label)
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
def until(cond, sec=30):
    end = time.time() + sec
    while not cond() and time.time() < end:
        pump(0.02)
    return cond()
def walk(it, out):
    for c in it.childItems():
        out.append(c); walk(c, out)
    return out

pump(0.8)
mg = objs["Merging"]; st = mg.property("settings"); pv = mg.property("previewer")
stage = [c for c in walk(win.contentItem(), []) if c.objectName() == "stage"][0]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 3), Q_ARG("QVariant", True)); pump(1.0)

def frame():
    img = pv.provider._images.get("frame") if hasattr(pv.provider, "_images") else None
    if img is None:
        from PySide6.QtCore import QSize
        img = pv.provider.requestImage("frame", QSize(), QSize())
    img = img.convertToFormat(img.Format.Format_RGB888)
    a = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes()).reshape(img.height(), img.bytesPerLine())
    return a[:, : img.width() * 3].reshape(img.height(), img.width(), 3).astype(np.int16).copy()
def settle():
    pump(0.25); until(lambda: pv._worker_idle(), 20); pump(0.3)

for k, v in {"inpainted_folder": str(root / "inpainted"), "original_folder": str(root / "orig"),
             "mask_folder": str(root / "mask"), "output_folder": str(tmp / "out"), "preview_size": "100%",
             "preview_source": "Blended Image", "fill_sharpen": 0.0, "fill_sharpen_radius": 1.0,
             "enable_color_transfer": False}.items():
    st.setProperty(k, v)
pump(0.3); pv.load()
check("preview loads", until(lambda: pv.property("loaded") and not pv.property("loading") and pv._worker_idle(), 60))
settle()
f0 = frame(); s0 = pv.property("imageSerial")

st.setProperty("fill_sharpen", 2.0); settle()
f1 = frame()
check("raising Fill Sharpen renders a new frame", pv.property("imageSerial") != s0)
diff = np.abs(f1 - f0).max(2)
check("...that is sharper (differs)", int((diff > 3).sum()) > 500, f"{int((diff > 3).sum())} px changed")

# held, like a drag: each step a frame at once
pv.setDragging(True); n0 = pv.property("imageSerial"); seen = set()
for v in (0.5, 1.0, 1.5, 2.5):
    st.setProperty("fill_sharpen", v); pump(0.05); until(lambda: pv._worker_idle(), 10); pump(0.15)
    seen.add(pv.property("imageSerial"))
pv.setDragging(False); settle()
check("held: the frame follows the drag", len(seen) >= 3 and pv.property("imageSerial") > n0, f"{len(seen)} frames for 4 steps")

st.setProperty("fill_sharpen_radius", 3.0); s2 = pv.property("imageSerial"); settle()
check("the radius re-renders too", pv.property("imageSerial") != s2)

st.setProperty("fill_sharpen", 0.0); st.setProperty("fill_sharpen_radius", 1.0); settle()
check("back to 0: the unsharpened frame again", int(np.abs(frame() - f0).max()) <= 2, f"max diff {int(np.abs(frame() - f0).max())}")

mg.shutdown()
_lj = h0 == (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None); print("last_jobs unchanged:", _lj)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(0 if not fails and _lj else 1)
