"""The compact pages' controls (user, 2026-12-21): DepthCrafter's Window Size and Overlap sliders go by 5 while their
boxes take any number; the engine rail's key and the selectors (Direction, Tiles, VDA's model size) can be dragged
under Liquid Glass -- the card's own GlassPull took the drag from them -- and the switches stand in straight columns.
"""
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


def click(item):
    p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(int(p.x()), int(p.y()))); pump(0.4)



def page(i):
    QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", i), Q_ARG("QVariant", True)); pump(0.8)
    return stage.property("pages").property(i).toQObject()


def at(item, fx, fy):
    p = item.mapToScene(QPointF(item.width() * fx, item.height() * fy))
    return QPoint(int(p.x()), int(p.y()))


def drag(a, b, let_go=True):
    QTest.mouseMove(win, a); pump(0.1)
    QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, a); pump(0.05)
    for i in range(1, 15):
        QTest.mouseMove(win, QPoint(a.x() + (b.x() - a.x()) * i // 14, a.y() + (b.y() - a.y()) * i // 14)); pump(0.02)
    if let_go:
        QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, b); pump(0.8)


def switch_x(root):
    """{setting: its switch's x} of the visible named switches under root"""
    out = {}
    for c in walk(root, []):
        if c.metaObject().className().startswith("GlassSwitch") and c.isVisible():
            p = c.parentItem()
            while p and not p.property("key"):
                p = p.parentItem()
            if p:
                out[str(p.property("key"))] = round(c.mapToScene(QPointF(0, 0)).x())
    return out


pump(1.0)
objs["Shell"].setProperty("liquidGlass", True); pump(1.0)
stage = named("stage")[0]
p0 = page(0)
p0.setProperty("engine", 0); pump(0.6)
st = objs["DepthCrafter"].property("settings")

for key, box_name, typed in (("window_size", "dc_window_size", "97"), ("overlap", "dc_overlap", "13")):
    row = [c for c in walk(p0, []) if c.metaObject().className().startswith("SliderRow") and c.property("key") == key][0]
    sl = [c for c in walk(row, []) if c.objectName() == "rowSlider"][0]
    st.setProperty(key, 60 if key == "window_size" else 20); pump(0.3)
    got = set()
    a = at(sl, 0.2, 0.5); b = at(sl, 0.8, 0.5)
    QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, a); pump(0.05)
    for i in range(1, 30):
        QTest.mouseMove(win, QPoint(a.x() + (b.x() - a.x()) * i // 29, a.y())); pump(0.01)
        got.add(int(float(st.value(key))))
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, b); pump(0.3)
    check(f"{key}: dragged, it only stops on fives", len(got) > 5 and all(v % 5 == 0 for v in got), str(sorted(got)))
    box = named(box_name)[0]
    click(box); QTest.keyClick(win, Qt.Key_A, Qt.ControlModifier)
    for ch in typed:
        QTest.keyClick(win, Qt.Key(ord(ch)))
    QTest.keyClick(win, Qt.Key_Return); pump(0.4)
    check(f"...typed {typed}: kept exactly, the slider there too", str(st.value(key)) == typed and box.property("text") == typed
          and row.property("value") == float(typed) and abs(sl.property("value") - float(typed)) < 1e-6,
          f"{st.value(key)!r} box {box.property('text')} slider {sl.property('value')}")
    click(named("actionBar")[0]); pump(0.2)
    check("...and it stays when the box is left", str(st.value(key)) == typed, repr(st.value(key)))

xs = switch_x(named("dcSwitches")[0])
check("DepthCrafter: its switches in one straight column", len(xs) >= 3 and len(set(xs.values())) == 1, str(xs))
fmt = [c for c in walk(p0, []) if c.metaObject().className().startswith("Dropdown") and c.isVisible() and c.property("key") == "cpu_offload"]
if fmt:
    check("...under the boxes above them", abs(fmt[0].mapToScene(QPointF(0, 0)).x() - list(xs.values())[0]) <= 1)

# the rail: its key dragged to DVD and back, and a small jiggle leaves it
rail = named("dcEngineSwitch")[0]
tabs = sorted([c for c in walk(rail, []) if c.objectName() == "railTab"], key=lambda c: c.y())
if "H3" in objs: del tabs[1]       # H3's is right under DC
thumb = [c for c in walk(rail, []) if c.objectName() == "railThumb"][0]
drag(at(thumb, .5, .5), at(tabs[2], .5, .5))
check("the engine rail: its key dragged to DVD opens it", p0.property("engine") == 2
      and abs(at(thumb, .5, .5).y() - at(tabs[2], .5, .5).y()) <= 2, str(p0.property("engine")))
check("...DVD's switches straight", len(set(list(switch_x(named("dvdTensorRT")[0].parentItem()).values()))) == 1)
drag(at(thumb, .5, .5), at(tabs[1], .5, .5)); pump(0.5)
check("...and to VDA", p0.property("engine") == 1, str(p0.property("engine")))
check("...VDA's switches straight", len(set(switch_x(named("vdaResume")[0].parentItem()).values())) == 1)


def seg_drag(name, frm, to, want):
    s = named(name)[0]
    b0 = s.property("currentIndex")
    drag(at(s, frm, .5), at(s, to, .5))
    check(f"{name}: its slab dragged from {b0} to {want}", b0 != want and s.property("currentIndex") == want, str(s.property("currentIndex")))


_m = named("vdaModelSize")[0]; _i = _m.property("currentIndex")
seg_drag("vdaModelSize", 0.85 if _i == 2 else 0.12, 0.12 if _i == 2 else 0.9, 0 if _i == 2 else 2)
p2 = page(2); p2.setProperty("engine", 0); pump(0.6)
ist = objs["Inpainting"].property("settings"); ist.setProperty("tile_num", "2"); pump(0.3)
seg_drag("v1Tiles", 0.5, 0.9, 2)
seg_drag("v1Direction", 0.15, 0.9, 2)
p2.setProperty("engine", 1); pump(0.8)
seg_drag("v2Direction", 0.2, 0.8, 1)
xs = switch_x(named("v2Switches")[0])
check("V2: its switches in one straight column", len(xs) >= 2 and len(set(xs.values())) == 1, str(xs))

check("no QML warnings", not warns, str(warns[:5]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
print("last_jobs unchanged:", h1 == h0, flush=True)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails or h1 != h0 else 0)
