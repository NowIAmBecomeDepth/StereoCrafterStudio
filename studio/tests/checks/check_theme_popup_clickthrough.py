"""The theme popout's clicks stay in it (user, 2026-12-03: "selecting a gradient/texture also selects the input
folders behind it"): a gradient tile over a stage's path box picks the gradient and never opens the box's folder
browser. Offscreen; configs redirected; last_jobs.json unchanged.
"""
import os, sys, tempfile, hashlib, time
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
import _fixtures  # noqa: E402,F401
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from PySide6.QtCore import QCoreApplication, QEventLoop, QPoint, QPointF, Qt, QObject, QMetaObject, Q_ARG, SIGNAL
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from studio import app as A

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
win.resize(1700, 1000); win.show()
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


def is_path_box(c):
    mo = c.metaObject()
    while mo is not None:
        if mo.className().startswith("PathBox"):
            return True
        mo = mo.superClass()
    return False


pump(1.5)
root = win.contentItem().parentItem() or win.contentItem()
shell = objs["Shell"]
shell.setProperty("liquidTexture", "gradient"); shell.setProperty("liquidGradient", "moss-light")
shell.setProperty("liquidGlass", True); pump(0.8)
shell.setProperty("uiScale", "1"); pump(0.8)          # 100 %: the folder boxes reach down under the accent row
stage = find_all(root, lambda c: c.objectName() == "stage")[0]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(1.2)

boxes = [b for b in find_all(root, is_path_box) if b.isVisible() and not b.property("modal")]
browsed = []
for b in boxes:
    QObject.connect(b, SIGNAL("browse()"), lambda b=b: browsed.append(b.property("key")))
check("the stage shows path boxes", len(boxes) >= 2, str(len(boxes)))

pop = [p for p in find_all(root, lambda c: c.objectName() == "themePopup")]
pop = pop or [o for o in win.findChildren(QObject) if o.objectName() == "themePopup" and o.property("opened") is not None]
picker = pop[0].parent()
picker.setProperty("page", 0)       # the Liquid Glass page: the gradients (2026-12-07: two pages, one per look)
QMetaObject.invokeMethod(pop[0], "open"); pump(1.0)
check("the theme popout opens", pop[0].property("opened") is True)
# scroll bars that show there is more (user, 2026-12-28): the page's beside it, each row's under its tiles
_pc = pop[0].property("contentItem")
for _n in ("liquidGradients", "liquidStreaks", "liquidPatterns"):
    _r = [c for c in find_all(_pc, lambda c: c.objectName() == _n)][0]
    _b = [c for c in find_all(_r, lambda c: c.objectName() == "tileRowBar")]
    _over = _r.property("contentWidth") > _r.width() + 1
    _h = _b[0].property("contentItem") if _b else None
    check(f"{_n}: a scroll bar under its tiles while it overflows", _over and _h is not None and _h.property("opacity") > 0.4
          and 3 <= _h.height() <= 8 and _b[0].y() + _h.y() >= _r.property("tileH"),
          str((_over, _h and (_h.width(), _h.height(), _h.property("opacity")), _b and _b[0].y())))
_vb = [c for c in find_all(_pc, lambda c: c.objectName() == "themeScrollBar")]
_body = [c for c in find_all(_pc, lambda c: c.objectName() == "themeBody")]
_long = _pc.property("contentHeight") > _pc.height() + 1
check("the page's own bar: shown while it overflows, beside the page", bool(_vb and _body)
      and (_vb[0].property("contentItem").property("opacity") > 0.4) == _long
      and _vb[0].x() + _vb[0].property("contentItem").x() >= _body[0].width() - 0.5,
      str((_long, _vb and (_vb[0].x(), _vb[0].width()), _body and _body[0].width())))
if os.environ.get("THEME_SHOT"):
    win.grabWindow().save(os.environ["THEME_SHOT"])
# the dials are out from the start, further down the one page (user, 2026-12-28)
check("Adjust Glass is on the page, nothing to open", bool([c for c in find_all(_pc, lambda c: c.objectName() == "glassDialsCard") if c.isVisible()])
      and picker.property("dialsOpen") is None)
if os.environ.get("THEME_SHOT"):
    _pc.setProperty("contentY", max(0, _pc.property("contentHeight") - _pc.height())); pump(0.6)
    win.grabWindow().save(os.environ["THEME_SHOT"].replace(".png", "_end.png")); _pc.setProperty("contentY", 0); pump(0.3)
# grouped rows (user, 2026-12-03): the Glass page's dials in one card, a line between each
_gc = [c for c in find_all(pop[0].property("contentItem"), lambda c: c.objectName() == "glassDialsCard") if c.isVisible()]
_gl = [c for c in find_all(_gc[0], lambda c: c.objectName() == "groupLine") if c.isVisible()] if _gc else []
# three groups since 2026-12-07 (user: "cleaner and more organized"); dials side by side since 2026-12-20 ("change the
# sliders to dials to save space"): Texture one row, Glass one row, Text the switch + a row -> one line, in Text
_gg = [c for c in find_all(_gc[0], lambda c: c.objectName() in ("glassDialsTexture", "glassDialsGlass", "glassDialsText"))] if _gc else []
check("...its Glass dials in three groups (Texture, Glass, Text), a line under Text's switch", len(_gg) == 3 and len(_gl) == 1,
      f"{len(_gg)} groups, {len(_gl)} lines")
_DN = ("liquidTextureSize", "liquidTextureLevel", "liquidFrost", "liquidTint", "liquidBend", "liquidInkGuard",
       "liquidTextBacking", "liquidFieldFrost")
_st = [c for c in find_all(_gc[0], lambda c: c.objectName() in _DN and c.isVisible())] if _gc else []
check("...eight dials, not sliders, the wheel off on each", len(_st) == 8
      and all(c.property("stored") is not None and c.property("wheel") is False for c in _st)
      and not [c for c in find_all(_gc[0], lambda c: c.metaObject().className().startswith("SliderRow"))],
      str([c.metaObject().className() for c in _st]))
_rows = {}
for c in _st:
    _rows.setdefault(round(c.mapToScene(QPointF(0, 0)).y()), []).append(c)
check("...side by side: three rows (2 + 3 + 3), each dial whole inside the popout",
      sorted(len(v) for v in _rows.values()) == [2, 3, 3]
      and all(c.mapToItem(_gc[0], QPointF(0, 0)).x() >= 0
              and c.mapToItem(_gc[0], QPointF(c.width(), 0)).x() <= _gc[0].width() + 0.5 for c in _st),
      str({k: len(v) for k, v in _rows.items()}))
# the wheel over a dial (user, 2026-12-20: "remove the ability to use the scroll wheel to move sliders the mouse hovers
# over"): its value stays
from PySide6.QtGui import QWheelEvent
_d = [c for c in _st if c.objectName() == "liquidFrost"]
_f0 = shell.property("liquidFrost")
if _d:
    # the pointer over the dial's face first (a wheel turn counts only while hovered), then the wheel at it
    _tgt = win
    _pt = _d[0].mapToScene(QPointF(_d[0].width() / 2, 28))
    _gp = win.mapToGlobal(_pt.toPoint())
    QTest.mouseMove(win, _pt.toPoint()); pump(0.2)
    for _dy in (120, 120, -120):
        QCoreApplication.sendEvent(_tgt, QWheelEvent(_pt, QPointF(_gp), QPoint(0, 0), QPoint(0, _dy), Qt.NoButton,
                                                    Qt.NoModifier, Qt.NoScrollPhase, False))
        pump(0.1)
check("...the wheel over a dial leaves its value", bool(_d) and shell.property("liquidFrost") == _f0,
      f"{_f0} -> {shell.property('liquidFrost')}")
if _d:      # the control: the same events turn it with its wheel on -- they do reach the dial
    _d[0].setProperty("wheel", True); pump(0.1)
    for _dy in (120, 120):
        QCoreApplication.sendEvent(_tgt, QWheelEvent(_pt, QPointF(_gp), QPoint(0, 0), QPoint(0, _dy), Qt.NoButton,
                                                    Qt.NoModifier, Qt.NoScrollPhase, False))
        pump(0.1)
    check("...(control: with its wheel on, the same events turn it)", shell.property("liquidFrost") != _f0,
          f"{_f0} -> {shell.property('liquidFrost')}")
    _d[0].setProperty("wheel", False); shell.setProperty("liquidFrost", _f0); pump(0.1)

ov = win.contentItem()
tiles = [t for t in find_all(pop[0].property("contentItem"), lambda c: c.property("card") is not None and c.property("isPicture") is False)
         if t.isVisible()]
# the accent ideas too (2026-12-07): they lie nearest the folders now, the gradients lower down
tiles += [t for t in find_all(pop[0].property("contentItem"), lambda c: c.objectName() == "accentIdea") if t.isVisible()]


def under_box(pt):
    for b in boxes:
        q = b.mapFromScene(QPointF(pt))
        if 0 <= q.x() <= b.width() and 0 <= q.y() <= b.height():
            return b
    return None


over = []
for t in tiles:
    # a point of the tile with a path box under it (the popout overlaps the folders only in part)
    hit = None
    for fy in range(2, int(t.height()) - 1, 2):
        for fx in range(4, int(t.width()) - 3, 6):
            c = t.mapToScene(QPointF(fx, fy)); pt = QPoint(int(c.x()), int(c.y()))
            if under_box(pt) is not None:
                hit = pt; break
        if hit: break
    if hit is not None:
        over.append((t, hit))
check("some tiles lie over a path box (the premise)", bool(over), f"{len(tiles)} tiles, {len(over)} over a box")
for t, pt in over[:3]:
    if t.objectName() == "accentIdea":
        want = str(t.property("modelData")).lower()
        QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, pt); pump(0.4)
        check(f"...a click on the accent {want} picks it", str(shell.property("liquidAccent")).lower() == want,
              str(shell.property("liquidAccent")))
        continue
    card = t.property("card"); card = card.toVariant() if hasattr(card, "toVariant") else card
    key = card["key"]
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, pt); pump(0.4)
    check(f"...a click on {key} picks it", shell.property("liquidGradient") == key, shell.property("liquidGradient"))
check("...and opens no folder browser behind it", not browsed, str(browsed))

QMetaObject.invokeMethod(pop[0], "close"); pump(0.6)

# ---- nothing behind a popout takes a click (user, 2026-12-04: "theme selection on inpainting page clicking in front
# of m2s selected m2s. make sure nothing can be selected behind popout windows"): on Inpainting, the popout's every
# page clicked where it lies over the engine switches -- the engine never changes. The engines are a rail down the
# page's left edge since 2026-12-21, out of the popout's reach: the page's own segmented rows (Direction, Tiles) stand
# in for them, and the rail must be dead while it is open
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 2), Q_ARG("QVariant", True)); pump(1.2)
inp = stage.property("pages").property(2).toQObject()
eng0 = inp.property("engine")
sw = [c for c in find_all(inp, lambda c: c.objectName() == "inpEngineSwitch") if c.isVisible()]
check("Inpainting's engine rail found", len(sw) == 1 and inp.property("engineNames") is not None, str(len(sw)))
etabs = [c for c in find_all(inp, lambda c: c.metaObject().className().startswith(("SegmentedControl", "Dropdown", "GlassSwitch"))) if c.isVisible()]
_ist = objs["Inpainting"].property("settings")
_keys = [str(k) for k in _ist.keys()]
_state = lambda: (inp.property("engine"), [str(_ist.value(k)) for k in _keys])
_st0 = _state()
behind, clicked = [], 0
for page_i in range(2):
    picker.setProperty("page", page_i)
    QMetaObject.invokeMethod(pop[0], "open"); pump(0.8)
    if pop[0].property("opened") is not True:
        continue
    pc = pop[0].property("contentItem")
    pts = []
    for t in etabs:
        for fy in range(3, int(t.height()) - 2, 5):
            for fx in range(3, int(t.width()) - 2, 7):
                c = t.mapToScene(QPointF(fx, fy))
                q = pc.mapFromScene(c)
                if 0 <= q.x() <= pc.width() and 0 <= q.y() <= pc.height():
                    pts.append(QPoint(int(c.x()), int(c.y())))
    for pt in pts[::max(1, len(pts) // 24)][:24]:
        if pop[0].property("opened") is not True:
            QMetaObject.invokeMethod(pop[0], "open"); pump(0.5)
        QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, pt); pump(0.15); clicked += 1
        if _state() != _st0:
            behind.append((page_i, pt.x(), pt.y())); _st0 = _state(); pump(0.2)
    QMetaObject.invokeMethod(pop[0], "close"); pump(0.5)
check("...the popout lies over them (the premise)", clicked > 0, f"{clicked} clicks")
check("...a click on the popout over them never changes the engine or a setting", not behind, str(behind[:5]))
# ...and whatever a popout lets fall through ends on the catcher over every page; the tab strips are not live
QMetaObject.invokeMethod(pop[0], "open"); pump(0.6)
_mc = [c for c in find_all(root, lambda c: c.objectName() == "modalCatcher")]
check("...while it is open a catcher covers the whole window, above the pages",
      len(_mc) == 1 and _mc[0].isVisible() and _mc[0].isEnabled() and _mc[0].width() >= win.width() - 1
      and _mc[0].height() >= win.height() - 1, str([(c.isVisible(), c.width(), c.height()) for c in _mc]))
check("...the stage and sub tab strips answer nothing", bool(sw) and sw[0].property("pointerLive") is False)
QMetaObject.invokeMethod(pop[0], "close"); pump(0.6)
check("...closed: the catcher gone, the strips live again", not _mc[0].isVisible() and sw[0].property("pointerLive") is True)
# ---- glass presets (user, 2026-12-07): save the look, change it, put it back whole, delete it -- by real clicks
# and typing (the first build passed when called through Shell and did nothing on a click: the Save button's
# function couldn't see the name box, and the chip's tap swallowed its x)
shell.setProperty("liquidFrost", 0.35); shell.setProperty("liquidGradient", "teal-drift"); shell.setProperty("liquidAccent", "#ff8800")
picker.setProperty("page", 0)
QMetaObject.invokeMethod(pop[0], "open"); pump(0.8)
_ci = pop[0].property("contentItem")
def _one(n):
    r = [c for c in find_all(_ci, lambda c: c.objectName() == n) if c.isVisible()]
    return r[0] if r else None
def _click(it, move=False):
    c = it.mapToScene(QPointF(it.width() / 2, it.height() / 2)); pt = QPoint(int(c.x()), int(c.y()))
    if move:
        QTest.mouseMove(win, pt); pump(0.3)
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, pt); pump(0.5)
_click(_one("glassPresetSaveOpen"))
check("glass presets: Save Current… opens a name box with the cursor in it",
      _one("glassPresetNaming") is not None and _one("glassPresetName").property("activeFocus") is True)
for _ch in "Check Look":
    QTest.keyClick(win, _ch); pump(0.02)
_click(_one("glassPresetSave"))
_pre = shell.property("glassPresets")
check("...typing a name and clicking Save keeps the look under it", len(_pre) == 1 and _pre[0]["name"] == "Check Look"
      and abs(_pre[0]["values"]["liquidFrost"] - 0.35) < 1e-6 and _pre[0]["values"]["liquidGradient"] == "teal-drift", str(_pre)[:200])
check("...its chip shows on the Liquid Glass page", _one("glassPreset") is not None)
shell.setProperty("liquidFrost", 0.9); shell.setProperty("liquidGradient", "moss-light"); shell.setProperty("liquidAccent", ""); pump(0.3)
_click(_one("glassPreset"))
check("...a click on the chip puts the whole look back (frost, background, accent)",
      abs(shell.property("liquidFrost") - 0.35) < 1e-6 and shell.property("liquidGradient") == "teal-drift"
      and shell.property("liquidAccent") == "#ff8800", str((shell.property("liquidFrost"), shell.property("liquidGradient"))))
QMetaObject.invokeMethod(shell, "saveGlassPreset", Q_ARG(str, "check look")); pump(0.3)
check("...saving under the same name (any case) replaces it", len(shell.property("glassPresets")) == 1)
shell.setProperty("liquidFrost", 0.6); pump(0.2)
_click(_one("glassPresetDelete"), move=True)
check("...its x deletes it, and doesn't put the look back as well",
      len(shell.property("glassPresets")) == 0 and abs(shell.property("liquidFrost") - 0.6) < 1e-6)
QMetaObject.invokeMethod(pop[0], "close"); pump(0.4)
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
check("last_jobs.json unchanged", h0 == h1)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails else 0)
