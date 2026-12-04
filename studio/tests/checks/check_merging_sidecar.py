"""Merging's Create / Update Sidecar (user, 2026-11-19: "add sidecar saving for the merging stage for the mask
processing parameters and shadow settings ... a create sidecar / update sidecar button"). Real app, offscreen,
over the synthetic ``merge`` fixture (never the user's clips):

  * the dials changed on clip mA, Create Sidecar (a real click) writes them into mA's sidecar
  * the button then says Update Sidecar; the page's own values (config/merging.json) are untouched
  * Next: mB, which has no sidecar, shows the page's values -- Prev: mA's own come back
  * the batch merges mA with its own Mask Processing and mB with the page's (the engine's [mask] line)
  * no QML warnings. Configs and last_jobs.json redirected.

    python studio/tests/checks/check_merging_sidecar.py
"""
import hashlib
import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
rec = REPO / "last_jobs.json"; h0 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()  # noqa: E402,E702
import studio.settings_store as ss  # noqa: E402
ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh  # noqa: E402
jh._RECORD_PATH = str(tmp / "last_jobs.json")
import _fixtures  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, QPoint, QPointF, Qt, qInstallMessageHandler  # noqa: E402
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if (".qml" in m or "qml" in m.lower()) else None)
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from studio import app as A  # noqa: E402

root = _fixtures.copy("merge", tmp / "fx")
fails = []


def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok:
        fails.append(label)


def pump(sec):
    end = time.time() + sec                 # not QTest.qWait: it holds the GIL and starves the preview's worker
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10)
        time.sleep(0.005)


def until(cond, sec=30):
    end = time.time() + sec
    while not cond() and time.time() < end:
        pump(0.05)
    return cond()


def find(it, pred):
    for c in it.childItems():
        if pred(c):
            return c
        r = find(c, pred)
        if r is not None:
            return r


def click_item(item):
    c = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(int(c.x()), int(c.y())))


class Lines(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, r):
        self.lines.append(r.getMessage())


lines = Lines()
logging.getLogger("studio.stages.merging.engine").addHandler(lines)

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
objs["Shell"].setProperty("uiScale", "1.0")
win.resize(1700, 1200)
win.show()
pump(0.6)
mg = objs["Merging"]
st = mg.property("settings")
pv = mg.property("previewer")
stage = find(win.contentItem(), lambda c: c.objectName() == "stage")
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 3), Q_ARG("QVariant", True)); pump(1.2)
page = stage.property("pages").property(3).toQObject()
for k, v in {"inpainted_folder": str(root / "inpainted"), "original_folder": str(root / "orig"),
             "mask_folder": str(root / "mask"), "output_folder": str(tmp / "merged"),
             "encoding_encoder": "Force CPU", "codec": "H.264", "use_gpu": False,
             "preview_source": "Blended Image", "preview_size": "100%"}.items():
    st.setProperty(k, v)
pump(0.3)
DIL0, SH0 = st.property("mask_dilate_kernel_size"), st.property("shadow_shift")

click_item(find(page, lambda c: c.objectName() == "previewHint"))
check("the preview loads mA", until(lambda: pv.property("loaded") and not pv.property("loading"))
      and mg.property("clipName") == "mA_320_inpainted_right_eye.mp4", str(mg.property("clipName")))
btn = find(page, lambda c: c.objectName() == "mergeSaveSidecar")
note = find(page, lambda c: c.objectName() == "mergeSidecarNote")
check("the button is there: Create Sidecar, enabled", btn is not None and btn.property("text") == "Create Sidecar"
      and until(lambda: btn.property("enabled"), 5), str(btn and btn.property("text")))

st.setProperty("mask_dilate_kernel_size", 41.0)
st.setProperty("shadow_shift", 12.0)
st.setProperty("fill_sharpen", 2.0)                         # Fill Sharpen per clip too (2026-12-03)
st.setProperty("fill_sharpen_radius", 1.5)
pump(0.8)
toasts = []
mg.toast.connect(lambda *a: toasts.append(a))
click_item(btn)
pump(0.5)
side = [p for p in (root / "inpainted").glob("mA*.fssidecar")] + [p for p in (root / "orig").glob("mA*.fssidecar")]
data = json.loads(side[0].read_text()) if side else {}
check("Create Sidecar wrote mA's sidecar", data.get("mask_dilate_kernel_size") == 41 and data.get("shadow_shift") == 12
      and all(k in data for k in ("mask_binarize_threshold", "mask_blur_kernel_size", "shadow_decay_gamma",
                                  "shadow_start_opacity", "shadow_opacity_decay", "shadow_min_opacity")),
      f"{[str(p.relative_to(root)) for p in side]} {data}")
check("...with mA's Fill Sharpen", data.get("fill_sharpen") == 2.0 and data.get("fill_sharpen_radius") == 1.5,
      f"{data.get('fill_sharpen')} {data.get('fill_sharpen_radius')}")
check("...said so", bool(toasts) and toasts[-1][1] == "Sidecar created", str(toasts[-1:]))
check("...and the button now says Update Sidecar, the note shows",
      btn.property("text") == "Update Sidecar" and note is not None and note.property("visible"))
pump(1.0)                                                   # the save timer
cfg = json.loads((tmp / "config" / "merging.json").read_text()) if (tmp / "config" / "merging.json").exists() else {}
check("the page's own values are kept (config)", cfg.get("mask_dilate_kernel_size") == DIL0
      and cfg.get("shadow_shift") == SH0 and float(cfg.get("fill_sharpen", 0.0)) == 0.0,
      f"{cfg.get('mask_dilate_kernel_size')} {cfg.get('shadow_shift')} sharpen {cfg.get('fill_sharpen')}")

pv.jumpTo(2)
check("Next: mB", until(lambda: pv.property("videoIndex") == 1 and not pv.property("loading"), 20)
      and mg.property("clipName") == "mB_320_inpainted_right_eye.mp4", str(mg.property("clipName")))
check("...with the page's dials, not mA's", until(lambda: st.property("mask_dilate_kernel_size") == DIL0, 5)
      and st.property("shadow_shift") == SH0,
      f"{st.property('mask_dilate_kernel_size')} {st.property('shadow_shift')}")
check("...and the page's Fill Sharpen (off), not mA's", st.property("fill_sharpen") == 0.0
      and st.property("fill_sharpen_radius") == 1.0, f"{st.property('fill_sharpen')} {st.property('fill_sharpen_radius')}")
check("...and Create Sidecar again", btn.property("text") == "Create Sidecar" and not note.property("visible"))
pv.jumpTo(1)
check("Prev: mA's own come back", until(lambda: pv.property("videoIndex") == 0 and not pv.property("loading"), 20)
      and until(lambda: st.property("mask_dilate_kernel_size") == 41.0, 5) and st.property("shadow_shift") == 12.0,
      f"{st.property('mask_dilate_kernel_size')} {st.property('shadow_shift')}")
check("...its Fill Sharpen too", st.property("fill_sharpen") == 2.0 and st.property("fill_sharpen_radius") == 1.5,
      f"{st.property('fill_sharpen')} {st.property('fill_sharpen_radius')}")

mg.start()
check("the batch ran", until(lambda: not mg.property("busy") and not mg.property("loading")
                             and (tmp / "merged").exists() and len(list((tmp / "merged").glob("*.mp4"))) == 2, 180),
      str(list((tmp / "merged").glob("*")) if (tmp / "merged").exists() else None))
own = [ln for ln in lines.lines if ln.startswith("[mask]")]
check("mA merged with its own Mask Processing, mB with the page's",
      len(own) == 1 and "'mA'" in own[0] and "mask_dilate_kernel_size=41" in own[0] and "shadow_shift=12" in own[0],
      str(own))
check("...Fill Sharpen included", bool(own) and "fill_sharpen=2.0" in own[0] and "fill_sharpen_radius=1.5" in own[0])

mg.shutdown()
studio_warns = [w for w in warns if "Studio" in w or "qml" in w.lower()]
check("no QML warnings", not studio_warns, "\n    " + "\n    ".join(studio_warns[:12]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
check("real last_jobs.json unchanged", h0 == h1)
print("ALL OK" if not fails else f"FAILED: {fails}", flush=True)
_fixtures.exit_now(1 if fails else 0)
