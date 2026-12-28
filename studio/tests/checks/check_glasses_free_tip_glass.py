"""Glasses-Free 3D stayed 2D with the lens on until a restart (user, 2026-12-06): a tooltip destroyed while it showed
(its owner rebuilt, e.g. a row on a clip load) never took itself off Theme.tipsShowing, so Main kept the window's glass
picture on for good -- and its full-window blur layer (pageBlur, in the overlay) counted as a popup over the picture,
so GlassesFreeView cut the whole woven picture out (now in a holder of no size, which it skips). In the real app, offscreen, Liquid Glass on, pages deferred as
main() builds them:
  * a tip open over the page: the 3D view's holes are the tip only, not the glass layer;
  * the tip destroyed while open: the count back to 0 and the glass layer gone.
Configs and last_jobs.json redirected."""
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
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, Q_RETURN_ARG
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent
import shiboken6
from studio import app as A
import _fixtures

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp, defer_pages=True)
objs["Shell"].setProperty("liquidGlass", True)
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
def walk(it, out):
    for c in it.childItems():
        out.append(c); walk(c, out)
    return out

pump(0.8)
stage = [c for c in walk(win.contentItem(), []) if c.objectName() == "stage"][0]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 3), Q_ARG("QVariant", True)); pump(1.0)
root = win.contentItem().parentItem() or win.contentItem()
ov = [c for c in walk(root, []) if c.metaObject().className().startswith("QQuickOverlay")][0]
def glass_layer_up():
    return any(c.objectName() == "pageBlur" and c.isVisible() for c in walk(ov, []))

def qml(src, name):
    c = QQmlComponent(engine)
    c.setData(("import QtQuick" + chr(10) + "import Studio" + chr(10) + src).encode(), (REPO / name).as_uri())
    o = c.create()
    if o is None:
        print([e.toString() for e in c.errors()], flush=True)
    else:
        o.setParent(win)             # held: an unowned object is collected
    _keep.append(c)
    return o
_keep = []
counter = qml("QtObject { property int n: Theme.tipsShowing }", "tipcount.qml")
check("idle: no tip counted, no glass layer", counter.property("n") == 0 and not glass_layer_up(),
      f"count {counter.property('n')}")

host = qml('Item { width: 200; height: 40; HoverTip { objectName: "probeTip"; tip: "probe" } }', "tiphost.qml")
host.setParentItem(win.contentItem()); pump(0.2)
tip = [c for c in host.childItems() if c.objectName() == "probeTip"][0]
pop = tip.findChildren(QQmlComponent)[0].create()
pop.setParent(tip); tip.setProperty("popup", pop)
QMetaObject.invokeMethod(pop, "open"); pump(0.6)
check("a tip open: counted, the glass layer up", counter.property("n") == 1 and glass_layer_up(),
      f"count {counter.property('n')}")

gfv = [c for c in walk(win.contentItem(), []) if c.metaObject().className().startswith("GlassesFreeView")]
check("Merging has a Glasses-Free view", len(gfv) > 0)
def holes_now():
    r = QMetaObject.invokeMethod(gfv[0], "holes", Q_RETURN_ARG("QVariant"), Q_ARG("QVariant", 0), Q_ARG("QVariant", 0),
                                 Q_ARG("QVariant", 5000), Q_ARG("QVariant", 5000))
    return [(round(h.width()), round(h.height())) for h in ((r.toVariant() if hasattr(r, "toVariant") else r) or [])]
if gfv:
    # (the deferred page and the tip settle on their own time: asked until the tip is there, 3 s at most)
    end = time.time() + 3
    holes = holes_now()
    while not holes and time.time() < end:
        pump(0.1); holes = holes_now()
    big = [h for h in holes if h[0] >= win.width() - 2 and h[1] >= win.height() - 2]
    check("the 3D view's holes: the tip only, not the window-sized glass layer", not big and len(holes) == 1,
          f"{holes}")

shiboken6.delete(pop); shiboken6.delete(host); pump(1.0)
check("the tip destroyed while open: the count back to 0", counter.property("n") == 0, f"count {counter.property('n')}")
check("...and the glass layer gone (the 3D picture not cut out for good)", not glass_layer_up())

check("last_jobs.json untouched", (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None) == h0)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails else 0)    # (os._exit can crash in the DLLs' teardown: exit 139 when green)
