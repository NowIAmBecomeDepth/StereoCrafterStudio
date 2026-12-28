"""Inpainting's Encoding Options (user, 2026-10-30): out of Settings, a thin solid accent button at the
right end of the V1 / V2 tabs -- Splatting's and Merging's button, thinner to sit in that row. It opens
Inpainting's Encoding dialog on V1 and V2 alike.

    python studio/tests/checks/check_inpaint_encoding_button.py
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
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, QObject, QPointF, Q_ARG, qInstallMessageHandler
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if (".qml" in m or "qml" in m.lower()) else None)
from PySide6.QtGui import QGuiApplication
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


def under(cls_prefix):
    return [c for c in walk(win.contentItem(), []) if c.metaObject().className().startswith(cls_prefix)]


pump(0.8)
stage = [c for c in walk(win.contentItem(), []) if c.objectName() == "stage"][0]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 2), Q_ARG("QVariant", True)); pump(0.8)
page = under("InpaintingPage")[0]
# V1's and V2's Encoding Options: a row of the Progress foot's "..." menu since 2026-12-21; M2S's page keeps the button
button = [c for c in walk(page, []) if c.objectName() == "encodingButton"]
check("the Encoding Options button is off V1's page", not any(b.isVisible() for b in button), str(len(button)))
dialogs = [o for o in win.findChildren(QObject) if o.metaObject().className().startswith("EncodingDialog")]
mine = [d for d in dialogs if d.property("ctl") is objs["Inpainting"]]
check("Inpainting's Encoding dialog is there", len(mine) == 1, str(len(mine)))
for engine_i, name in ((0, "V1"), (1, "V2")):
    page.setProperty("engine", engine_i); pump(0.6)
    foot = [c for c in walk(page, []) if c.metaObject().className().startswith("CompactFoot") and c.isVisible()][0]
    more = [c for c in walk(foot, []) if c.objectName() == "footMore"]
    items = [o for o in foot.findChildren(QObject) if str(o.objectName()).lower().endswith("encodingmenu")]
    check(f"{name}: the foot's ... button, with Encoding Options in its menu", bool(more) and more[0].isVisible()
          and len(items) == 1 and str(items[0].property("text")).startswith("Encoding Options"), str((len(more), len(items))))
    QMetaObject.invokeMethod(items[0], "triggered"); pump(0.6)
    check(f"{name}: it opens Inpainting's Encoding dialog", bool(mine) and mine[0].property("opened") is True,
          str([d.property("opened") for d in dialogs]))
    for d in dialogs:
        QMetaObject.invokeMethod(d, "close")
    pump(0.4)
page.setProperty("engine", 0); pump(0.3)

studio_warns = [w for w in warns if "Studio" in w or "qml" in w.lower()]
check("no QML warnings", not studio_warns, "\n    " + "\n    ".join(studio_warns[:12]))
_lj = h0 == (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None); print("last_jobs unchanged:", _lj)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(0 if not fails and _lj else 1)
