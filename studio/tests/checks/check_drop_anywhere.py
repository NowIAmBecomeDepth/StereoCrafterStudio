"""A file or folder dropped on no box of a Depth Map tab: the tab's Input takes it, its folders shown or put away (offscreen;
configs redirected). The boxes themselves: check_drop_zones.py.

    python studio/tests/checks/check_drop_anywhere.py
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
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, QMimeData, QPoint, QPointF, QUrl, Qt
from PySide6.QtGui import QGuiApplication, QDragEnterEvent, QDragMoveEvent, QDragLeaveEvent, QDropEvent
from studio import app as A

fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok: fails.append(label)

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
win.show()
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
def find(it, pred):
    for c in it.childItems():
        if pred(c): return c
        r = find(c, pred)
        if r is not None: return r
def find_all(it, pred, out=None):
    out = [] if out is None else out
    for c in it.childItems():
        if pred(c): out.append(c)
        find_all(c, pred, out)
    return out
def shown(it):
    while it is not None:
        if not it.isVisible() or it.opacity() == 0: return False
        it = it.parentItem()
    return True
objs["Shell"].setProperty("showTips", False)
pump(0.6)
root = win.contentItem()
stage = find(root, lambda c: c.objectName() == "stage")
def show(i):
    QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", i), Q_ARG("QVariant", True)); pump(0.8)
def pg(i): return stage.property("pages").property(i).toQObject()

FIX = _fixtures.copy("small", tmp / "fx")
CLIP = sorted((FIX / "src").glob("*.mp4"))[0]
DEPTH = sorted((FIX / "depth").glob("*.mp4"))[0]
FOLDER = FIX / "src"

def mime(path):
    m = QMimeData(); m.setUrls([QUrl.fromLocalFile(str(path))]); return m
def pt(item):
    p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)); return QPoint(int(p.x()), int(p.y()))
DRAG_AT = [QPoint(40, 40)]      # where a drag comes in (in an open dialog, for its zones)
def drag_in(path, at=None):
    at = at or DRAG_AT[0]
    m = mime(path)
    QCoreApplication.sendEvent(win, QDragEnterEvent(at, Qt.CopyAction, m, Qt.LeftButton, Qt.NoModifier)); pump(0.15)
    return m
def is_box(c):
    """A PathBox, or a page's own component built on one (Merging's MPathBox, the editor's DePathBox)."""
    mo = c.metaObject()
    while mo is not None:
        if mo.className().startswith("PathBox"):
            return True
        mo = mo.superClass()
    return False
def boxes(key):
    top = win.contentItem().parentItem() or win.contentItem()
    return [b for b in find_all(top, lambda c: is_box(c) and c.property("key") == key) if shown(b)]
def zone(key):
    """A Drop Zone for `key` showing, or a path box for it with its dashed edge (a drag on)."""
    top = win.contentItem().parentItem() or win.contentItem()     # the overlay (dialogs) too
    zs = [z for z in find_all(top, lambda c: c.objectName() == "dropZone_" + key) if shown(z)]
    if zs: return zs[0]
    bs = [b for b in boxes(key) if b.property("dragging")]
    return bs[0] if bs else None
def drop(path, key):
    """Drag `path` in, over the zone for `key`, and let go. The zone (None when none showed)."""
    m = drag_in(path)
    z = zone(key)
    if z is None:
        QCoreApplication.sendEvent(win, QDragLeaveEvent()); pump(0.1)
        return None
    p = pt(z)
    QCoreApplication.sendEvent(win, QDragMoveEvent(p, Qt.CopyAction, m, Qt.LeftButton, Qt.NoModifier)); pump(0.1)
    if os.environ.get("DZ_GRAB"):
        win.grabWindow().save(str(Path(os.environ["DZ_GRAB"]) / f"drag_{key}_{Path(str(path)).suffix or 'folder'}.png"))
    QCoreApplication.sendEvent(win, QDropEvent(QPointF(p), Qt.CopyAction, m, Qt.LeftButton, Qt.NoModifier)); pump(0.9)
    return z
def norm(v): return str(v or "").replace("\\", "/").rstrip("/").lower()
def same(v, path): return norm(v) == norm(path)

def section_of(z):
    it = z
    if is_box(z):
        while it is not None and not it.metaObject().className().startswith("Section"):
            it = it.parentItem()
        return it
    while it is not None and it.metaObject().className().split("_")[0] != "DropZones":
        it = it.parentItem()
    return it.parentItem() if it is not None else None

def st(name): return objs[name].property("settings")
show(0); dcp = pg(0); dcp.setProperty("engine", 0); pump(0.8)
dm_in = boxes("input_dir_or_file_var")[0]
# a drop on no box (a 2.0 user, 2026-12-29): the tab's Input takes it, its folders shown or put away
def drop_at(p, what):
    m = drag_in(what)
    QCoreApplication.sendEvent(win, QDragMoveEvent(p, Qt.CopyAction, m, Qt.LeftButton, Qt.NoModifier)); pump(0.1)
    hot = dm_in.property("hot")
    QCoreApplication.sendEvent(win, QDropEvent(QPointF(p), Qt.CopyAction, m, Qt.LeftButton, Qt.NoModifier)); pump(0.5)
    return hot
def _in(): return dcp.property("engineCtl").property("settings").value("input_dir_or_file_var")
_mid_page = pt(dcp)
for e in (0, 1, 2, 4):
    dcp.setProperty("engine", e); pump(0.8)
    if dcp.property("engineCtl") is None: continue
    dcp.property("engineCtl")._clip = ("old.mp4", "1x1", "9")
    hot = drop_at(_mid_page, CLIP)
    check(f"engine {e}: a clip dropped on the middle of the page is the input, its box lit", hot and same(_in(), CLIP), repr(_in()))
    check("...the last job's clip no longer named", dcp.property("engineCtl").property("clipName") == "N/A")
    o0 = dcp.property("engineCtl").property("settings").value("output_dir")
    QMetaObject.invokeMethod(dcp, "toggleFolders"); pump(0.6)
    drop_at(_mid_page, FOLDER)
    check(f"...folders hidden: too, the output left alone", not boxes("input_dir_or_file_var") and same(_in(), FOLDER)
          and same(dcp.property("engineCtl").property("settings").value("output_dir"), o0), repr(_in()))
    drop_at(_mid_page, rec if rec.exists() else Path(__file__))
    check("...a file it can't take: refused", same(_in(), FOLDER), repr(_in()))
    QMetaObject.invokeMethod(dcp, "toggleFolders"); pump(0.6)
dcp.setProperty("engine", 3); pump(0.8); drop_at(_mid_page, CLIP)
check("...not from Blend", same(st("DepthCrafter").value("input_dir_or_file_var"), FOLDER))
show(1); drop_at(_mid_page, CLIP)
check("...nor from another stage", same(st("DepthCrafter").value("input_dir_or_file_var"), FOLDER))
show(0); dcp.setProperty("engine", 0); pump(0.8); drop(CLIP, "input_dir_or_file_var")
if rec.exists() or h0 is not None:
    check("last_jobs.json untouched", (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None) == h0)
print("FAILED:" if fails else "ALL OK", fails if fails else "")
_fixtures.exit_now(1 if fails else 0)
