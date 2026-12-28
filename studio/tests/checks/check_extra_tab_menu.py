"""The Extra tab's hover menu (user, 2026-10-18): hovering Extra drops down its three tools; picking one opens
Extra on that tool; a click on Extra itself still opens the one last used; the list closes once the pointer
has left the tab and the list. Real pointer events (QTest) on the offscreen window. Configs redirected.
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
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from studio import app as A

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
win.show()
fails = []


def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok:
        fails.append(label)


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)


def find_all(it, pred, out=None):
    out = [] if out is None else out
    for c in it.childItems():
        if pred(c):
            out.append(c)
        find_all(c, pred, out)
    return out


def centre(item):
    p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    return QPoint(int(p.x()), int(p.y()))


def move(item):
    QTest.mouseMove(win, centre(item)); pump(0.05)


def click(item):
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, centre(item)); pump(0.3)


pump(1.5)
root = win.contentItem().parentItem() or win.contentItem()
bars = [b for b in find_all(root, lambda c: c.metaObject().className().startswith("StageTabBar"))
        if b.objectName() != "extraSwitch"]
def _model(b):
    m = b.property("model")
    return list(m.toVariant() if hasattr(m, "toVariant") else m or [])
tabs_bar = next(b for b in bars if "Extra" in _model(b))          # the stage strip (not a page's own)
from PySide6.QtCore import QObject
menu = next(m for m in tabs_bar.findChildren(QObject, "tabHoverMenu"))
labels = find_all(tabs_bar, lambda c: c.metaObject().className().startswith("QQuickText") and c.property("text") in ("EXTRA", "Extra", "DEPTH MAP", "Depth Map", "SPLATTING", "Splatting"))
tab = {str(t.property("text")).lower(): t.parentItem().parentItem() for t in labels}
extra_tab, dm_tab, sp_tab = tab["extra"], tab["depth map"], tab["splatting"]
stage = find_all(root, lambda c: c.objectName() == "stage")[0]
extra = stage.property("pages").property(4).toQObject()

QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.5)
extra.setProperty("tool", 2); pump(0.2)                      # last used: Edge Fill

move(sp_tab); pump(0.4)
check("hovering a tab without a menu opens nothing", not menu.property("opened"))
move(extra_tab); pump(0.05)
check("...nor at once on Extra (a pass across the strip)", not menu.property("opened"))
pump(0.6)
check("...nor after 0.6 s on it (user, 2026-11-01: a 1 s rest first)", not menu.property("opened"))
pump(0.7)
check("hovering Extra drops down its tools", menu.property("opened"))
rows = [r for r in find_all(root, lambda c: c.objectName() == "tabMenuItem") if r.isVisible()]
names = [str(r.property("modelData")) for r in sorted(rows, key=lambda r: r.mapToScene(QPointF(0, 0)).y())]
check("...the three, in pipeline order", names == ["Scene Cut", "Depth Map Editor", "Edge Fill"], str(names))
# no tick for the one last used (user, 2026-10-25: "i don't think theres any use case for it")
check("...none ticked", not [i for r in rows for i in find_all(r, lambda c: c.metaObject().className().startswith("Icon")) if i.isVisible()])
check("...under the Extra tab", rows and abs(rows[0].mapToScene(QPointF(0, 0)).x() - extra_tab.mapToScene(QPointF(0, 0)).x()) < 20)
check("hovering alone switches nothing", stage.property("current") == 0, str(stage.property("current")))

dme = next(r for r in rows if r.property("modelData") == "Depth Map Editor")
move(dme); pump(0.4)
check("the list stays open on the way from the tab into it", menu.property("opened"))
click(dme); pump(0.6)
check("picking Depth Map Editor opens Extra on it", stage.property("current") == 4 and extra.property("tool") == 1,
      f"stage {stage.property('current')} tool {extra.property('tool')}")
check("...and closes the list", not menu.property("opened"))

QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.5)
click(extra_tab); pump(0.6)
check("a click on Extra opens the tool last used", stage.property("current") == 4 and extra.property("tool") == 1,
      f"stage {stage.property('current')} tool {extra.property('tool')}")

move(extra_tab); pump(1.3)
opened = menu.property("opened")
QTest.mouseMove(win, QPoint(int(win.width() / 2), int(win.height() * 0.8))); pump(0.6)
check("leaving the tab and the list closes it", opened and not menu.property("opened"), f"opened first {opened}")

# Depth Map: its two models drop down too (user, 2026-10-25)
dcpage = stage.property("pages").property(0).toQObject()
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(0.5)
QTest.mouseMove(win, QPoint(int(win.width() / 2), int(win.height() * 0.8))); pump(0.5)
move(dm_tab); pump(1.3)
rows = [r for r in find_all(root, lambda c: c.objectName() == "tabMenuItem") if r.isVisible()]
names = [str(r.property("modelData")) for r in sorted(rows, key=lambda r: r.mapToScene(QPointF(0, 0)).y())]
# Blend only on the user's own copy (it isn't released)
_dm = ["DepthCrafter"] + (["H3"] if "H3" in objs else []) + ["VDA", "DVD"] + (["Blend"] if os.path.isfile("studio/qml/Studio/BlendPage.qml") else [])
check("hovering Depth Map drops down " + ", ".join(_dm), menu.property("opened") and names == _dm, str(names))
check("...under the Depth Map tab", rows and abs(rows[0].mapToScene(QPointF(0, 0)).x() - dm_tab.mapToScene(QPointF(0, 0)).x()) < 20)
vda_row = next(r for r in rows if r.property("modelData") == "VDA")
move(vda_row); pump(0.4); click(vda_row); pump(0.6)
check("picking VDA opens Depth Map on its VDA tab", stage.property("current") == 0 and dcpage.property("engine") == 1,
      f"stage {stage.property('current')} engine {dcpage.property('engine')}")
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(0.5)
click(dm_tab); pump(0.6)
check("...and a click on Depth Map opens the tab last used", stage.property("current") == 0 and dcpage.property("engine") == 1)
move(dm_tab); pump(1.3)
dc_row = next(r for r in find_all(root, lambda c: c.objectName() == "tabMenuItem") if r.isVisible() and r.property("modelData") == "DepthCrafter")
move(dc_row); pump(0.4); click(dc_row); pump(0.6)
check("...picking DepthCrafter goes back to it", stage.property("current") == 0 and dcpage.property("engine") == 0,
      f"stage {stage.property('current')} engine {dcpage.property('engine')} menu {menu.property('opened')}")

_lj = h0 == (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None); print("last_jobs unchanged:", _lj)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(0 if not fails and _lj else 1)
