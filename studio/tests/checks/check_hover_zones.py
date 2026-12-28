"""Tooltips only over the setting itself (user, 2026-09-30): in the real app
offscreen, a setting row's help shows with the pointer on its label's text or
on its control -- not anywhere else on the row's line (the empty space to the
right of a short field). The same for a checkbox row. Configs and
last_jobs.json redirected."""
import os, sys, tempfile, hashlib, time
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
import _fixtures
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, QPoint, QPointF, qInstallMessageHandler
from PySide6.QtTest import QTest
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if (".qml" in m or "qml" in m.lower()) else None)
from PySide6.QtGui import QGuiApplication
from studio import app as A

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
objs["Shell"].setProperty("uiScale", "1.0")
win.show()
fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok: fails.append(label)
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
def find_all(it, pred, out=None):
    out = [] if out is None else out
    for c in it.childItems():
        if pred(c): out.append(c)
        find_all(c, pred, out)
    return out
stage = find_all(win.contentItem(), lambda c: c.objectName() == "stage")[0]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(1.0)
win.setProperty("userSized", True); win.setWidth(1600); win.setHeight(1000); pump(0.8)
page = stage.property("pages").property(0).toQObject()

def tip_of(item):
    return [c for c in item.childItems() if c.metaObject().className().startswith("HoverTip")][0]
def shows_at(item, x, y):
    QTest.mouseMove(win, QPoint(5, 5)); pump(0.4)
    p = item.mapToScene(QPointF(x, y))
    QTest.mouseMove(win, QPoint(int(p.x()), int(p.y()))); pump(1.1)          # past the 600 ms delay
    return bool(tip_of(item).property("showing"))

page.setProperty("engine", 0); pump(0.8)          # DepthCrafter's tab (H3's opens first where it is set up)
# the compact card (user, 2026-12-21): the help is on the setting's name, its control right beside it
name = [r for r in find_all(page, lambda c: c.property("text") == "Inference Steps"
                            and any(k.metaObject().className().startswith("HoverTip") for k in c.childItems()))][0]
line = name.parentItem()
h = name.height() / 2
check("a setting's line is wider than its name (its control and room to the right)", line.width() > name.width() + 150,
      f"line {line.width()} name {name.width()}")
check("over the name: the help shows", shows_at(name, name.width() / 2, h))
check("just past the name: no help", not shows_at(name, name.width() + 6, h))
steps = [c for c in find_all(line, lambda c: c.objectName() == "dcSteps")][0]
gap = steps.x() + steps.width() + 12
check("on the empty rest of the line, past its control: no help", not shows_at(name, gap - name.x(), h), f"at {gap}")

cf = [c for c in find_all(page, lambda c: c.property("key") == "latent_checkpoint_var"
                          and c.property("text") == "Save Checkpoint")][0]
if not cf.isVisible():                       # in the card's drawer: opened by its head
    d = cf.parentItem()
    while d is not None and not d.metaObject().className().startswith("SettingDrawer"):
        d = d.parentItem()
    d.setProperty("open", True); pump(0.8)
p = cf.parentItem()
while p is not None:                         # scrolled into view
    if p.property("contentHeight") is not None and p.property("contentY") is not None and p.property("contentHeight") > p.height():
        y = cf.mapToItem(p.property("contentItem"), QPointF(0, 0)).y()
        p.setProperty("contentY", max(0.0, min(y - p.height() / 2, p.property("contentHeight") - p.height()))); pump(0.2)
    p = p.parentItem()
check("the switch is in view", cf.isVisible() and cf.mapToScene(QPointF(0, 0)).y() < win.height())
sw = [k for k in find_all(cf, lambda c: c.property("text") == "Save Checkpoint")
      if any(t.metaObject().className().startswith("HoverTip") for t in k.childItems())][0]      # its name carries the help
check("a switch: over its name, the help shows", shows_at(sw, 20, sw.height() / 2))
check("...past the switch: no help", not shows_at(sw, cf.width() + 30, sw.height() / 2), f"wide {cf.width()}")

check("no QML warnings", not warns, str(warns[:3]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
check("the real last_jobs.json untouched", h0 == h1)
print("PASS" if not fails else f"FAIL ({len(fails)})")
_fixtures.exit_now(0 if not fails else 1)
