"""Inpainting V2's Inpaint Direction per clip (user, 2026-11-28: "so i could have 2 reversed and the rest normal") in
the real app, offscreen: the Direction dropdown on the page; a clip's right-click menu marks it "Inpaint This Clip in
Reverse" (saved, a REV badge on its row only), offers "Inpaint This Clip Forward" to undo it; with others ticked it
marks them all; Direction: Reverse badges every row. Stand-in splat files in a temp folder (only listed, never read);
configs and the job record redirected."""
import os, sys, tempfile, hashlib, json, time
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")     # nothing here needs the GPU
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
os.environ["STEREOCRAFTER_WEIGHTS"] = str(tmp / "weights")
_edge = tmp / "weights" / "v2-clean-edges"; _edge.mkdir(parents=True)     # there: V2's page asks for it when it opens
(_edge / "v2_clean_edges_r16.safetensors").write_bytes(b"x")
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, QObject, QPoint, QPointF, Qt, qInstallMessageHandler
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if (".qml" in m or "qml" in m.lower()) else None)
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from studio import app as A

INP = tmp / "splats"
INP.mkdir()
CLIPS = ["alpha00001_1184_splatted2.mp4", "bravo00002_1184_splatted2.mp4", "charlie00003_1184_splatted2.mp4"]
for c in CLIPS:
    (INP / c).write_bytes(b"x")

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
objs["Shell"].setProperty("uiScale", "1.0")
win.setProperty("userSized", True); win.setWidth(1500); win.setHeight(1100)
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
def one(root, name):
    got = [c for c in find_all(root, lambda c: c.objectName() == name) if c.isVisible()]
    return got[0] if got else None
def centre(item):
    c = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    return QPoint(int(c.x()), int(c.y()))
def names(q):
    return [str(n) for n in (q.property("src").property("clips") or [])]
def row_of(q, name):
    lst = one(q, "jobQueueList")
    i = [k for k, n in enumerate(names(q)) if name in n][0]
    QMetaObject.invokeMethod(lst, "positionViewAtIndex", Q_ARG(int, i), Q_ARG(int, 2)); pump(0.3)
    return [r for r in find_all(q, lambda c: c.objectName() == "jobQueueRow")
            if r.isVisible() and name in str(r.property("modelData"))][0]
def menu(q, name, act=None):
    """The row's right-click menu texts; act: the action clicked."""
    m = [o for o in q.findChildren(QObject) if o.objectName() == "jobQueueRowMenu"][0]
    end = time.time() + 12
    while True:
        QTest.mouseClick(win, Qt.RightButton, Qt.NoModifier, centre(row_of(q, name))); pump(0.5)
        if m.property("opened") or time.time() > end:
            break
        pump(1.0)
    items = [o for o in m.findChildren(QObject) if o.objectName().startswith("jobQueueAction_")]
    texts = [str(o.property("text")) for o in items]
    hit = [o for o in items if o.objectName() == "jobQueueAction_" + (act or "")]
    if hit:
        QMetaObject.invokeMethod(hit[0], "click"); pump(1.0)
    else:
        QMetaObject.invokeMethod(m, "close"); pump(0.3)
    return texts
def rev_badge(q, name):
    b = [c for c in find_all(row_of(q, name), lambda c: c.objectName() == "fxReverse")]
    return bool(b) and b[0].isVisible()
def saved_marks():
    f = tmp / "config" / "inpainting_v2.json"
    return json.loads(f.read_text(encoding="utf-8")).get("reverse_clips") if f.exists() else None

pump(0.6)
wan = objs["InpaintingV2"]
st = wan.property("settings")
stage = find_all(win.contentItem(), lambda c: c.objectName() == "stage")[0]
pages = stage.property("pages")
for i in range(8):
    p = pages.property(i).toQObject()
    if p is not None and p.metaObject().className().startswith("InpaintingPage"):
        page, idx = p, i
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", idx), Q_ARG("QVariant", True)); pump(1.0)
page.setProperty("engine", 1); pump(1.0)
v2 = one(page, "inpaintingV2Page")
st.setProperty("input_folder", str(INP)); wan.save(); pump(2.0)
q = one(v2, "v2JobQueue")
check("the three stand-in splats listed", q is not None and len(names(q)) == 3, names(q) if q else "")

d = one(v2, "v2Direction")
check("Direction on the page, Forward to begin with", d is not None and st.property("inpaint_direction") == "Forward")

a, b, c = (str(INP / n) for n in CLIPS)
texts = menu(q, "alpha", "reverse")
check("alpha's menu offers Inpaint This Clip in Reverse", "Inpaint This Clip in Reverse" in texts, texts)
pump(1.5)
check("...clicked: alpha marked, bravo not", wan.isClipReversed(a) and not wan.isClipReversed(b))
check("...saved in the settings file by clip name", saved_marks() == ["alpha00001"], saved_marks())
check("...a REV badge on alpha's row only", rev_badge(q, "alpha") and not rev_badge(q, "bravo"))

texts = menu(q, "alpha", "reverse")
check("alpha's menu now offers Inpaint This Clip Forward", "Inpaint This Clip Forward" in texts, texts)
pump(1.5)
check("...clicked: alpha unmarked, its badge gone", not wan.isClipReversed(a) and not rev_badge(q, "alpha")
      and saved_marks() == [], saved_marks())

jc = wan.property("jobClips")
QMetaObject.invokeMethod(jc, "setCheckedMany", Q_ARG("QVariantList", [b, c]), Q_ARG(bool, True)); pump(0.5)
texts = menu(q, "bravo", "reverse")
check("two ticked: Inpaint 2 Selected Clips in Reverse", "Inpaint 2 Selected Clips in Reverse" in texts, texts)
pump(1.5)
check("...both marked, alpha still Forward", wan.isClipReversed(b) and wan.isClipReversed(c) and not wan.isClipReversed(a)
      and saved_marks() == ["bravo00002", "charlie00003"], saved_marks())
check("...their badges, not alpha's", rev_badge(q, "bravo") and rev_badge(q, "charlie") and not rev_badge(q, "alpha"))

if os.environ.get("V2REV_GRAB"):   # a look at the rows (our own window only)
    r = row_of(q, "bravo"); top = r.mapToScene(QPointF(0, 0))
    win.grabWindow().copy(int(top.x()) - 10, int(top.y()) - 70, int(r.width()) + 20, 230).save(os.environ["V2REV_GRAB"])
st.setProperty("inpaint_direction", "Reverse"); wan.save(); pump(2.0)
check("Direction: Reverse badges every row", all(rev_badge(q, n) for n in ("alpha", "bravo", "charlie")))

bad = [w for w in warns if "JobQueue" in w or "InpaintingV2Page" in w]
check("no QML warnings from the page or the list", not bad, bad[:3])
check("last_jobs.json untouched", (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None) == h0)
print("FAILS", len(fails), fails, flush=True)
import _fixtures  # noqa: E402  -- ends without the DLLs' teardown (check hygiene)
_fixtures.exit_now(1 if fails else 0)
