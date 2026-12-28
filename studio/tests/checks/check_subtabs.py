"""The stages' engines as vertical tabs (EngineRail; user, 2026-12-21: "lets try vertical tabs for the substages",
"dont orient the actual text sideways... just abbreviate for depthcrafter to dc"): Depth Map's DC / VDA / DVD / Blend and
Inpainting's V1 / V2 down the page's left edge, the names upright, clear of the page; a click picks one, the thumb
follows. Extra's keeps the glow-dot row (user, 2026-11-01), the stage tabs their raised key. Real pointer events
(QTest) on the offscreen window. Configs redirected.
"""
import os, sys, tempfile, hashlib, time
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
import _fixtures  # noqa: E402  -- exit_now
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, QObject, QPoint, QPointF, Qt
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


def tabs_of(rail):
    """{label: its tab}"""
    return {str(next(t for t in find_all(c, lambda k: k.property("text") is not None)).property("text")): c
            for c in find_all(rail, lambda c: c.objectName() == "railTab")}


pump(1.5)
root = win.contentItem().parentItem() or win.contentItem()
stage = find_all(root, lambda c: c.objectName() == "stage")[0]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.6)

def rail_checks(page_i, name, want, content_name):
    page = stage.property("pages").property(page_i).toQObject()
    rail = [c for c in find_all(root, lambda c: c.objectName() == name) if c.isVisible()][0]
    tabs = tabs_of(rail)
    order = [n for n in sorted(tabs, key=lambda n: tabs[n].y()) if n != "H3"]      # under DC
    check(f"{name}: its tabs top to bottom", order[:len(want)] == want, str(order))
    texts = find_all(rail, lambda c: c.property("text") is not None and c.isVisible())
    check("...one under the other, the names upright and inside the rail", len({tabs[n].x() for n in order}) == 1
          and all(t.rotation() == 0 and t.implicitWidth() <= rail.width() - 8 for t in texts),
          str([(t.property("text"), t.rotation(), t.implicitWidth(), rail.width()) for t in texts]))
    content = [c for c in find_all(page, lambda c: c.objectName() == content_name) if c.isVisible()][0]
    gap = content.mapToScene(QPointF(0, 0)).x() - rail.mapToScene(QPointF(rail.width(), 0)).x()
    check("...at the page's left edge, clear of what is beside it", 4 <= gap <= 16 and rail.mapToScene(QPointF(0, 0)).x() <= 16, f"gap {gap}")
    thumb = find_all(rail, lambda c: c.objectName() == "railThumb")[0]
    over = lambda n: abs(centre(thumb).y() - centre(tabs[n]).y()) <= 2
    first, other = order[0], order[1]
    check(f"...the thumb on {first}", page.property("engine") == 0 and over(first))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, centre(tabs[other])); pump(1.5)
    check(f"...a click on {other} opens it, the thumb there", page.property("engine") == 1 and over(other))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, centre(tabs[first])); pump(1.2)
    check(f"...and back to {first}", page.property("engine") == 0 and over(first))


# Blend only on the user's own copy (it isn't released)
rail_checks(0, "dcEngineSwitch", ["DC", "VDA", "DVD"], "pageContent")
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 2), Q_ARG("QVariant", True)); pump(0.8)
rail_checks(2, "inpEngineSwitch", ["V1", "V2"], "pageContent")
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.6)

# the stage strip keeps its raised key (user, 2026-11-29: it was a pill and a glowing line)
strip = [b for b in find_all(root, lambda c: c.metaObject().className().startswith("StageTabBar"))
         if b.property("numbered") and b.property("subTabs") is False]
check("the stage tabs are not sub-tabs, their raised key shows",
      bool(strip) and any(c.isVisible() and c.objectName() == "stageKey" for c in strip[0].childItems()))
for name in ("extraSwitch",):
    b = find_all(root, lambda c: c.objectName() == name)
    check(f"{name} is a sub-tab row", bool(b) and b[0].property("subTabs") is True)
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
print("last_jobs unchanged:", h0 == h1)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails or h0 != h1 else 0)
