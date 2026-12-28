"""Auto Text Colour's local ink reaches the text that lies over its glass or on a tool window's backdrop (user, 2026-12-28:
Scene Cut's and Edge Fill's tip and Ready, and Detect Text's labels, stayed dark on navy): a backdrop light at the top and
dark at the bottom, the text at the bottom must be light. And the editor's Erase drop-downs show their choice in full.
Offscreen, configs redirected."""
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
shell.setProperty("liquidTexture", "gradient"); shell.setProperty("liquidGlass", True); pump(1.5)
js("Theme.liquidLumGrid = Array.from({length: 256}, (_, i) => i < 128 ? 0.8 : 0.02)")      # light above, dark below
from PySide6.QtGui import QColor
from PySide6.QtCore import Q_ARG
light = lambda c: QColor(c).lightnessF() > 0.6
stage = next(c for c in find_all(root, lambda c: c.objectName() == "stage"))
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 4), Q_ARG("QVariant", True)); pump(1.0)
extra = stage.property("pages").property(4).toQObject()
# both ways round, so whichever ink the theme has of its own, one of them needs the other
def grid(dark_below):
    pump(0.7)            # Main measures its own 0.4 s after a change: let that land first, or it takes this one's place
    js("Theme.liquidLumGrid = Array.from({length: 256}, (_, i) => (i < 128) === %s ? 0.8 : 0.02)" % ("true" if dark_below else "false")); pump(0.6)


for tool, name in ((0, "Scene Cut"), (2, "Edge Fill")):
    extra.setProperty("tool", tool); pump(1.0)
    for below in (True, False):
        grid(below); where = "dark" if below else "light"
        st = find_all(root, lambda c: c.objectName() == "abStatus" and c.isVisible())
        check(f"{name}: the status line readable over a {where} foot", bool(st) and all(light(c.property("color")) == below for c in st),
              [QColor(c.property("color")).name() for c in st])
        tips = find_all(root, lambda c: c.objectName() == "tipTicker" and c.isVisible())
        check(f"{name}: a tip there too", all(light(c.property("textColor")) == below for c in tips), len(tips))

# the model tabs' glass key: its name follows what is behind the key (user, 2026-12-28: dark "DC" on a navy key)
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(1.0)
rail = next(c for c in find_all(root, lambda c: c.objectName() == "dcEngineSwitch"))
key = next(c for c in find_all(rail, lambda c: c.objectName() == "railThumb"))
rail.activated.emit(0); pump(1.2)
for dark in (True, False):
    pump(0.7); js("Theme.liquidLumGrid = Array.from({length: 256}, () => %s)" % ("0.02" if dark else "0.8")); pump(0.6)
    tab = [c for c in find_all(rail, lambda c: c.objectName() == "railTab") if c.property("current")][0]
    ink = next(c for c in find_all(tab, lambda c: bool(c.property("text")))).property("color")
    check(f"the model tabs' key over a {'dark' if dark else 'light'} spot: its name {'white' if dark else 'dark'}", light(ink) == dark, QColor(ink).name())

QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(1.0)
page = stage.property("pages").property(1).toQObject()
for wname, w, h in (("subMaskWin", 1180, 820), ("fillReachWin", 1100, 820)):
    tw = page.findChild(QObject, wname)
    tw.setProperty("visible", True); tw.resize(w, h); pump(1.2)
    for below in (True, False):
        grid(below); seen = []
        for c in find_all(tw.contentItem(), lambda c: c.isVisible() and bool(c.property("text")) and c.metaObject().className().startswith("Note")):
            y = c.mapToScene(QPointF(0, c.height() / 2)).y() / tw.height()
            if y < 0.42 or y > 0.62: seen.append((str(c.property("text"))[:22], (y > 0.5) == below, light(c.property("color"))))
        check(f"{wname}: every label in its own spot's ink, {'dark' if below else 'light'} below", bool(seen) and all(d == li for _t, d, li in seen),
              [s for s in seen if s[1] != s[2]] or len(seen))
    tw.setProperty("visible", False); pump(0.3)

QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 4), Q_ARG("QVariant", True)); extra.setProperty("tool", 1); pump(2.0)
for n in ("deEraseSize", "deEraseWindow", "deErasePrefill"):
    d = next((c for c in find_all(root, lambda c: c.objectName() == n)), None)
    if d is None: check(f"{n} is there", False); continue
    if not d.property("count"): d.setProperty("model", {"deEraseSize": ["480p", "720p"], "deEraseWindow": ["81", "161"]}.get(n, ["Auto", "On", "Off"]))
    d.setProperty("currentIndex", 0); pump(0.3)
    txt = d.property("contentItem")
    check(f"{n} shows its choice in full", not txt.property("truncated"), f"{d.width():.0f} px")

# ---- Edge Fill in its narrowest window: the Clips row and Resolution not cut (user, 2026-12-28), every language
extra.setProperty("tool", 2); pump(0.5)
win.resize(win.minimumWidth(), win.minimumHeight()); pump(0.8)
ef = next(c for c in find_all(root, lambda c: c.objectName() == "edgeFillPage"))
ef.setProperty("phase", "list")
counts = set()
for code in ("en", "ru", "it", "es"):
    shell.setProperty("language", code); pump(0.8)
    row = next(c for c in find_all(ef, lambda c: c.objectName() == "fillEdgesSelectAll")).parentItem()
    texts = [c for n in ("edgeFillPickedCount", "fillEdgesThumbWord", "fillEdgesPerRow") for c in find_all(row, lambda c: c.objectName() == n) if c.isVisible()]
    counts.add(texts[0].property("text"))
    kids = [c for c in row.childItems() if c.isVisible() and c.width() > 0]
    over = max(c.x() + c.width() for c in kids) - row.width()
    check(f"Edge Fill's Clips row in {code}: nothing cut, nothing past its end", row.isVisible() and len(texts) >= 2 and over < 1
          and not any(c.property("truncated") for c in texts), ([c.property("text") for c in texts], round(row.width()), round(over)))
    rs = next(c for c in find_all(ef, lambda c: c.objectName() == "fillEdgesSize"))
    cut = []
    for s in list(ef.property("ef").property("sizes")) if ef.property("ef") else []:
        rs.property("store").setProperty(rs.property("key"), s); pump(0.15)
        t = rs.property("contentItem"); cut.append((t.property("text"), bool(t.property("truncated"))))
    check(f"...Resolution in {code}", len(cut) == 3 and not any(c for _s, c in cut), (cut, round(rs.width())))
    if os.environ.get("STUDIO_UI_GRABS"): win.grabWindow().save(os.path.join(os.environ["STUDIO_UI_GRABS"], f"edgefill_{code}.png"))

check("...straight from one language to the next, the text follows", len(counts) == 4, counts)
check("no QML warnings", not warnings, warnings[:2])
check("last_jobs untouched", h0 == (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None))
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails else 0)
