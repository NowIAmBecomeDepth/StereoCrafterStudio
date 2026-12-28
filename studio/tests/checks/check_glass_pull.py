"""Liquid Glass (user, 2026-11-29; prototypes/liquid_glass_lab): the theme popout's switch turns the sections,
the stage key and the filled buttons into refractive glass over a backdrop Studio draws. Off by default and
then nothing of it is made (no backdrop texture in video memory); on, the sections go see-through over
their glass, the backdrop shows the picked texture, Frosted Glass makes way; while a job runs (Theme.calm)
the glass follows no pointer. Offscreen: Qt's software renderer draws no ShaderEffect, so this checks the
wiring, not the pixels (the lab's README has the frame count from a real window). Configs redirected.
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
from PySide6.QtCore import QCoreApplication, QEventLoop, QPoint, QPointF, Qt, QObject, QMetaObject
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlEngine, QQmlExpression
from PySide6.QtTest import QTest
from studio import app as A

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
warnings = []
engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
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


ctx = QQmlEngine.contextForObject(win)


def js(expr):
    e = QQmlExpression(ctx, win, expr)
    v = e.evaluate()
    return v[0] if isinstance(v, tuple) else v


def centre(item):
    p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    return QPoint(int(p.x()), int(p.y()))


pump(1.5)
root = win.contentItem().parentItem() or win.contentItem()
shell = objs["Shell"]
shell.setProperty("liquidTexture", "gradient"); shell.setProperty("liquidGradient", "moss-light")
shell.setProperty("liquidGlass", True); pump(1.0)


def secs():
    return [s for s in find_all(root, lambda c: c.isVisible() and c.metaObject().className().startswith(("Section_", "FoldSection_")))
            if s.width() > 200 and s.height() > 60]


def drag(p, dx, dy, steps=12):
    QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, p); pump(0.05)
    for i in range(1, steps + 1):
        QTest.mouseMove(win, p + QPoint(int(dx * i / steps), int(dy * i / steps))); pump(0.02)


def pull_of(s):
    return [c for c in s.children() if c.objectName() == "glassPull"][0]


def glass_of(s):
    return [c for c in s.childItems() if c.objectName() == "liquidGlass"][0]


def on_screen(s):
    p = s.mapToScene(QPointF(0, 0))
    return 0 <= p.x() and 0 <= p.y() and p.x() + 40 < win.width() and p.y() + 40 < win.height()


cands = [s for s in secs() if not s.property("sunk") and on_screen(s)]
check("a floating glass section on screen", bool(cands), f"{len(secs())} sections")
s = cands[0]
pl = pull_of(s)
check("...its pull is on", pl.property("enabled") is True)
# a spot on the glass itself: the top-left padding, clear of the title and the controls
p0 = s.mapToScene(QPointF(6, 4)); p0 = QPoint(int(p0.x()), int(p0.y()))
QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, p0); pump(0.05)
for i in range(1, 21):
    QTest.mouseMove(win, p0 + QPoint(i * 12, i * 6)); pump(0.02)
pump(0.6)
tx, ty = pl.property("pullX"), pl.property("pullY")
t = pl.property("activeTranslation")
import math
want = 10 * math.tanh(t.x() / 40)
QTest.mouseMove(win, p0 + QPoint(20, 6)); QCoreApplication.processEvents()
t2 = pl.property("activeTranslation"); now = pl.property("pullX")
check("...held, it sits where the pointer puts it at once (no spring trailing the drag)",
      abs(tx - want) < 0.01 and abs(now - 10 * math.tanh(t2.x() / 40)) < 0.01, f"{now:.2f} at {t2.x():.0f} px")
QTest.mouseMove(win, p0 + QPoint(240, 120)); pump(0.1)
check("dragged 240 x 120 px: it follows, right and down, but no further than its reach (10)",
      pl.property("active") and 4 < tx <= 10.01 and 1 < ty <= 10.01 and tx > ty, f"{tx:.2f}, {ty:.2f}")
check("...its glass pressed (bends harder)", glass_of(s).property("pressed") is True)
QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, p0 + QPoint(240, 120)); pump(0.05)
mid = abs(pl.property("pullX"))
pump(2.5)
check("let go: it springs back home", abs(pl.property("pullX")) < 0.1 and abs(pl.property("pullY")) < 0.1
      and glass_of(s).property("pressed") is False, f"{mid:.2f} -> {pl.property('pullX'):.3f}")

# a control keeps its press: a slider or a button on a section doesn't drag the card
ctl, cs = [], None
for cs in cands:
    ctl = [c for c in find_all(cs, lambda c: c.isVisible() and c.width() > 20
                                and c.metaObject().className().startswith(("DcBox", "DcDrop", "DcCheck", "PresetButton")))]
    if ctl:
        break
check("a control on a floating section to press", bool(ctl), str(sorted({c.metaObject().className().split("_QML")[0] for x in cands for c in find_all(x, lambda c: c.isVisible())})[:40]))
if ctl:
    pl = pull_of(cs)
    c0 = centre(ctl[0])
    QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, c0); pump(0.05)
    for i in range(1, 11):
        QTest.mouseMove(win, c0 + QPoint(i * 6, i * 6)); pump(0.02)
    check("a drag on a control on it leaves the card where it is", not pl.property("active") and abs(pl.property("pullX")) < 0.1,
          ctl[0].metaObject().className())
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, c0 + QPoint(60, 60)); pump(0.5)
    pl = pull_of(s)

# a text box keeps its drag, to select its text (user, 2026-12-21: "dont let a drag move the glass panel, i'm trying to
# highlight text"): sideways, straight down and out of the box, on every kind of box a page has
# (the first drag's press only closes the presets' menu, open from the drag above: the box selects nothing then)
_seen, _first = set(), True
for cs in cands:
    for tb in find_all(cs, lambda c: c.isVisible() and c.property("cursorPosition") is not None and c.property("selectByMouse")
                       and c.property("placeholderText") is not None and c.width() > 30 and on_screen(c)):
        kind = tb.metaObject().className().split("_QML")[0]
        if kind in _seen:
            continue
        _seen.add(kind)
        old = tb.property("text"); tb.setProperty("text", "123456"); pump(0.1)
        pt = pull_of(cs)
        for dx, dy, way in ((60, 0, "sideways"), (0, 60, "down"), (60, 60, "out of the box")):
            q = tb.mapToScene(QPointF(tb.property("leftPadding") + 1, tb.height() / 2)); q = QPoint(int(q.x()), int(q.y()))
            QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, q); pump(0.05)
            moved = 0.0
            for i in range(1, 16):
                QTest.mouseMove(win, q + QPoint(dx * i // 15, dy * i // 15)); pump(0.02)
                moved = max(moved, abs(pt.property("pullX")), abs(pt.property("pullY")))
            sel = tb.property("selectedText")
            QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, q + QPoint(dx, dy)); pump(0.4)
            check(f"a drag {way} in a {kind}: its text selected, the glass still", moved < 0.01 and (sel != "" or dx == 0 or _first),
                  f"moved {moved:.2f} selected {sel!r}")
            _first = False
        tb.setProperty("text", old)
check("text boxes were found to drag in", bool(_seen), str(_seen))
# ...and the glass beside them still pulls
drag(p0, 120, 60); pump(0.1)
check("...the glass itself still pulls after", pl.property("active") and pl.property("pullX") > 3, f"{pl.property('pullX'):.2f}")
QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, p0 + QPoint(120, 60)); pump(2.0)

wells = [x for x in secs() if x.property("sunk")]
check("the sunk folder wells stay put (no pull)", all(pull_of(w).property("enabled") is False for w in wells),
      f"{len(wells)} wells")

# the glass buttons (user, 2026-12-07): a drag pulls one and takes the press over, so it isn't clicked
btns = [b for b in find_all(root, lambda c: c.isVisible() and c.metaObject().className().startswith("AccentButton")
                             and c.width() > 40 and on_screen(c))
        if [h for h in b.children() if h.objectName() == "glassPull"][0].property("enabled")]
check("glass buttons on screen with a pull", bool(btns), f"{len(btns)}")
if btns:
    bt = btns[0]; bp = pull_of(bt); clicks = []
    bt.clicked.connect(lambda: clicks.append(1))
    c0 = centre(bt)
    drag(c0, 0, 120); pump(0.1)
    check("...a drag pulls it (down, at most its reach of 8)",
          bp.property("active") and 3 < bp.property("pullY") <= 8.01, f"{bp.property('pullY'):.2f}")
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, c0 + QPoint(0, 120)); pump(2.5)
    check("...let go: home, and not clicked", abs(bp.property("pullY")) < 0.1 and not clicks, f"{len(clicks)} clicks")

# the preview panels (user, 2026-12-07): their glass pulls, the loaded picture keeps its own drags
from PySide6.QtCore import Q_ARG
stage_ = find_all(root, lambda c: c.objectName() == "stage")[0]
for idx, label in ((1, "Splatting"), (3, "Merging")):
    QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", idx), Q_ARG("QVariant", True)); pump(1.0)
    page_ = stage_.property("pages").property(idx).toQObject()
    pp = [c for c in find_all(page_, lambda c: c.objectName() == "previewPanel") if c.isVisible()]
    if not pp:
        check(f"{label}: preview panel found", False); continue
    pn = pp[0]; ppl = pull_of(pn)
    q0 = pn.mapToScene(QPointF(4, pn.height() / 2)); q0 = QPoint(int(q0.x()), int(q0.y()))
    QTest.mouseMove(win, q0); pump(0.1)
    drag(q0, 100, 0); pump(0.1)
    check(f"{label}: a drag on the panel's glass pulls it", ppl.property("active") and ppl.property("pullX") > 3,
          f"{ppl.property('pullX'):.2f}")
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, q0 + QPoint(100, 0)); pump(2.5)
    # a preview loaded (its flag alone, no clip): the whole panel stays put, the page's other glass still pulls (user,
    # 2026-12-26: "turn off the glass dragging on the preview pane but the others can still drag")
    pv = pn.property("pv")
    pv = pv.toQObject() if hasattr(pv, "toQObject") else pv
    pv._loaded = True; pv.changed.emit(); pump(0.2)
    for at, where in ((q0, "its edge"), (centre(pn), "the picture")):
        QTest.mouseMove(win, at); pump(0.1)
        drag(at, 100, 0); pump(0.1)
        check(f"{label}: a preview loaded, a drag on {where} pulls nothing",
              not ppl.property("active") and abs(ppl.property("pullX")) < 0.01, f"{ppl.property('pullX'):.2f}")
        QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, at + QPoint(100, 0)); pump(0.3)
    foot = [c for c in find_all(page_, lambda c: c.objectName() == "footGlass") if c.isVisible()]
    f0 = foot[0].mapToScene(QPointF(foot[0].width() / 2, 4)); f0 = QPoint(int(f0.x()), int(f0.y()))
    x0 = foot[0].mapToScene(QPointF(0, 0)).x()
    QTest.mouseMove(win, f0); pump(0.1)
    drag(f0, 100, 0); pump(0.1)
    moved = foot[0].mapToScene(QPointF(0, 0)).x() - x0
    check(f"{label}: ...the Progress glass still pulls", moved > 3, f"{moved:.2f}")
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, f0 + QPoint(100, 0)); pump(2.5)
    pv._loaded = False; pv.changed.emit(); pump(0.2)
    QTest.mouseMove(win, q0); pump(0.1)
    drag(q0, 100, 0); pump(0.1)
    check(f"{label}: ...the preview closed, the panel pulls again", ppl.property("pullX") > 3, f"{ppl.property('pullX'):.2f}")
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, q0 + QPoint(100, 0)); pump(2.5)

# what lies on the glass moves with it (user, 2026-12-11: "make the info and text move with the glass panels when a user
# drags the panel around in the parameters and the progress. splatting progress the glass doesnt move at all")
def held_shift(glass_item, rider, at):
    """Drag `glass_item` from `at` (its own coordinates) and say how far it and `rider` moved, in scene px, while held."""
    g0, r0 = glass_item.mapToScene(QPointF(0, 0)), rider.mapToScene(QPointF(0, 0))
    q = glass_item.mapToScene(at); q = QPoint(int(q.x()), int(q.y()))
    QTest.mouseMove(win, q); pump(0.1)
    drag(q, 160, 80); pump(0.15)
    g1, r1 = glass_item.mapToScene(QPointF(0, 0)), rider.mapToScene(QPointF(0, 0))
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, q + QPoint(160, 80)); pump(2.5)
    return (g1.x() - g0.x(), g1.y() - g0.y()), (r1.x() - r0.x(), r1.y() - r0.y())


def same(a, b):
    return abs(a[0] - b[0]) < 0.6 and abs(a[1] - b[1]) < 0.6


# Splatting's foot (one row, as Merging's, since 2026-12-22): its slab pulls, and the ring, bar and text with it
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(1.0)
sp_page = stage_.property("pages").property(1).toQObject()
slabs = [c for c in find_all(sp_page, lambda c: c.objectName() == "footGlass") if c.isVisible()]
check("Splatting's Progress foot has its glass", bool(slabs))
if slabs:
    slab = slabs[0]
    col = [c for c in find_all(sp_page, lambda c: c.objectName() == "clipFacts") if c.isVisible()][0]
    gs, rs = held_shift(slab, col, QPointF(slab.width() / 2, 4))
    check("...a drag on it pulls the glass", gs[0] > 3 and gs[1] > 1, f"{gs}")
    check("...and its text and buttons move with it", same(gs, rs), f"glass {gs} column {rs}")

# the compact feet (DepthCrafter's, V2's; user, 2026-12-21): their slab pulls, the VRAM dial and the info with it
def compact_foot(page, name):
    slabs = [c for c in find_all(page, lambda c: c.objectName() == "footGlass") if c.isVisible()]
    dials = [c for c in find_all(page, lambda c: c.objectName() == "footVramDial") if c.isVisible()]
    check(f"{name}'s Progress foot has its glass and its VRAM dial", len(slabs) == 1 and len(dials) == 1, f"{len(slabs)} {len(dials)}")
    if slabs and dials:
        gs, rs = held_shift(slabs[0], dials[0], QPointF(slabs[0].width() / 2, 4))
        check("...a drag on it pulls the glass", gs[0] > 3, f"{gs}")
        check("...and the dial and the info move with it", same(gs, rs), f"glass {gs} dial {rs}")


QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(1.0)
compact_foot(stage_.property("pages").property(0).toQObject(), "DepthCrafter")
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 2), Q_ARG("QVariant", True)); pump(1.0)
inp_page = stage_.property("pages").property(2).toQObject()
inp_page.setProperty("engine", 1); pump(1.0)
compact_foot(inp_page, "V2")
inp_page.setProperty("engine", 0); pump(0.5)
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.8)

# a drop-down open over the glass (user, 2026-12-12: a drag to scroll the chapter list "grabs the clip list glass
# behind it instead"): the list keeps its drag, and the wheel moves it several rows a notch
from PySide6.QtGui import QWheelEvent
from PySide6.QtCore import QPointF as _P
dd = js("Qt.createQmlObject('import Studio; Dropdown { width: 260; model: Array.from({length: 60}, (_, i) => \"Item \" + i) }', "
        "win.contentItem, 'dd')")
def on_dd(expr):
    v = QQmlExpression(ctx, dd, expr).evaluate()
    return v[0] if isinstance(v, tuple) else v


pl = pull_of(s)
dd.setProperty("x", p0.x() - 10); dd.setProperty("y", p0.y() - 60); pump(0.2)
on_dd("popup.open()"); pump(0.8)
lists = [c for c in find_all(win.contentItem().parentItem() or win.contentItem(),
                             lambda c: c.isVisible() and c.metaObject().className().startswith("QQuickListView")
                             and c.property("count") == 60)]
check("a drop-down of 60 open over a glass section", bool(lists) and on_dd("popup.visible") is True)
check("...the section's pull is off while it is open", pl.property("enabled") is False)
if lists:
    lv = lists[0]
    at = centre(lv)
    y0 = lv.property("contentY")
    QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, at); pump(0.05)
    for i in range(1, 16):
        QTest.mouseMove(win, at - QPoint(0, i * 8)); pump(0.02)
    moved = lv.property("contentY") - y0
    check("...a drag on the list scrolls it, not the glass behind",
          moved > 40 and abs(pl.property("pullY")) < 0.01, f"list {moved:.0f} px, pull {pl.property('pullY'):.2f}")
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, at - QPoint(0, 120)); pump(1.5)
    lv.setProperty("contentY", 0); pump(0.2)
    pt = _P(at)
    ev = QWheelEvent(pt, _P(win.mapToGlobal(at)), QPoint(0, 0), QPoint(0, -120), Qt.NoButton, Qt.NoModifier,
                     Qt.NoScrollPhase, False)
    QCoreApplication.sendEvent(win, ev); pump(0.6)
    check("...one wheel notch moves it 4 rows (120 px)", abs(lv.property("contentY") - 120) < 2,
          f"{lv.property('contentY'):.0f} px")
on_dd("popup.close()"); pump(0.6)
check("...closed: the pull is back", pl.property("enabled") is True)
dd.deleteLater(); pump(0.2)

js("Theme.calm = true"); pump(0.2)
check("a job running: the pull is off", pl.property("enabled") is False)
QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, p0); pump(0.05)
for i in range(1, 11):
    QTest.mouseMove(win, p0 + QPoint(i * 12, 0)); pump(0.02)
check("...a drag moves nothing", abs(pl.property("pullX")) < 0.01, f"{pl.property('pullX')}")
QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, p0 + QPoint(120, 0)); pump(0.2)
js("Theme.calm = false"); pump(0.2)

shell.setProperty("liquidGlass", False); pump(0.5)
check("Liquid Glass off: no pull", pl.property("enabled") is False)

check("no QML warnings", not warnings, "; ".join(warnings[:3]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
print("last_jobs unchanged:", h0 == h1)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails or h0 != h1 else 0)
