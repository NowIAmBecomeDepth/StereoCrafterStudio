"""Inpainting V2's info section and the missing Fewer-Steps LoRA (user, 2026-11-28), in the real app offscreen:
no Experimental notice (2026-12-11), "How to get a better result" the Parameters heading's (i) with its four points;
with theLoRA ticked but not downloaded, Start, Inpaint This Clip Now, Test Render and Process Selected each ask first --
Open Models opens the Models window at the LoRA's row, Run Without It starts, Cancel starts nothing -- and with
the LoRA there (or unticked) Start goes straight on. The weights folder is an empty temp one (Start then stops at
"download V2's weights", which shows it was called); configs and the job record redirected."""
import os, sys, tempfile, hashlib, time
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")     # nothing here needs the GPU
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
os.environ["STEREOCRAFTER_WEIGHTS"] = str(tmp / "weights")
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
(INP / "alpha00001_1184_splatted2.mp4").write_bytes(b"x")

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
st.setProperty("input_folder", str(INP)); wan.save(); pump(1.5)
prompt = v2.property("prompt")
models = [o for o in win.findChildren(QObject) if o.objectName() == "modelsDialog"][0]

# ---- the Clean Edges LoRA not here (user, 2026-12-27): said when V2's page opens, once per Studio run
def asked_edge():
    return prompt.property("opened") and "Clean Edges" in str(prompt.property("title"))
check("V2's page opened without the Clean Edges LoRA: the popup", asked_edge(), repr(prompt.property("title")))
check("...what happens without it, and it isn't said V2 stops", "Without it V2 still runs" in str(prompt.property("message"))
      and "extra ear" in str(prompt.property("message")))
if os.environ.get("V2INFO_GRAB"):
    win.grabWindow().save(os.environ["V2INFO_GRAB"].replace(".png", "_edge.png"))
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 1)); pump(0.8)
check("...Open Models: the Models window at its row", models.property("visible")
      and models.property("focusKey") == "edge_lora", f"{models.property('focusKey')!r}")
QMetaObject.invokeMethod(models, "close"); pump(0.5)
page.setProperty("engine", 0); pump(0.8); page.setProperty("engine", 1); pump(1.2)
check("...once per run: not again on the next visit", not asked_edge())
from core.common import wan_edge_lora
ef = Path(wan_edge_lora.lora_path())
check("(its place is in the temp models folder)", str(ef).startswith(str(tmp)), str(ef))
ef.parent.mkdir(parents=True, exist_ok=True); ef.write_bytes(b"x")
v2.setProperty("edgeAsked", False)
page.setProperty("engine", 0); pump(0.8); page.setProperty("engine", 1); pump(1.2)
check("...with the file there: no popup", not asked_edge())

msgs = []
wan.message.connect(lambda k, t, m: msgs.append(m))

# ---- the Experimental notice went (user, 2026-12-11: "it's finally moving out of that stage"): How to get a better
# result is the Parameters heading's (i), its tip the five points and the findings
texts = [str(c.property("text")) for c in find_all(v2, lambda c: c.property("text") is not None
                                                     and "400%" in str(c.property("text")))]
check("no Experimental notice", not texts and not find_all(v2, lambda c: c.property("title") == "Experimental"),
      texts[:1])
better = one(v2, "v2BetterResult")
sec = better.parentItem() if better else None
while sec is not None and sec.property("title") is None:
    sec = sec.parentItem()
check("How to get a better result: the (i) on the Parameters heading", better is not None and sec is not None
      and sec.property("title") == "Parameters")
tip = [c for c in better.childItems() if c.property("tip") is not None][0] if better else None
t = str(tip.property("tip")) if tip else ""
check("...its tip: the four points, no speed results", "5060" not in t and "Close-ups" not in t and all(k in t for k in ("How to get a better result", "1. Splat holes", "2. V2 usually",
                                                          "3. With the Fewer-Steps LoRA, 3 steps", "raise to 5 or 6 steps", "4. Offload mode", "MMGP")), t[:80])
QTest.mouseMove(win, centre(better)); pump(1.2)
check("...shown on hover", tip.property("showing") is True)
QTest.mouseMove(win, QPoint(5, 5)); pump(0.5)

# ---- the LoRA ticked but not here
check("the LoRA isn't here and is ticked (the default)", not wan.property("distillLoraAvailable")
      and st.property("use_distill_lora") is True)
start = one(v2, "v2Start")
def asked():
    return prompt.property("opened") and "Fewer-Steps LoRA" in str(prompt.property("title"))
msgs.clear()
QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, centre(start)); pump(0.6)
check("Start asks about the LoRA first, nothing started", asked() and not msgs, f"{prompt.property('title')!r} {msgs}")
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 1)); pump(0.8)
check("...Open Models: the Models window at the LoRA's row", models.property("visible")
      and models.property("focusKey") == "distill_lora" and not msgs, f"{models.property('focusKey')!r}")
QMetaObject.invokeMethod(models, "close"); pump(0.5)
QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, centre(start)); pump(0.6)
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 0)); pump(0.5)
check("...Cancel: nothing started", not msgs and not wan.property("busy"))
QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, centre(start)); pump(0.6)
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 2)); pump(0.8)
check("...Run Without It: Start goes on (here to 'download V2's weights')", msgs and "Download V2 Weights" in msgs[-1], msgs[-1:])
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 1)); pump(0.4)

q = one(v2, "v2JobQueue")
QMetaObject.invokeMethod(q, "rowAction", Q_ARG(str, "run"), Q_ARG(str, str(INP / "alpha00001_1184_splatted2.mp4"))); pump(0.6)
check("Inpaint This Clip Now asks too", asked())
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 0)); pump(0.4)
QMetaObject.invokeMethod(q, "rowAction", Q_ARG(str, "test"), Q_ARG(str, str(INP / "alpha00001_1184_splatted2.mp4"))); pump(0.6)
check("Test Render asks too", asked())
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 0)); pump(0.4)
jc = wan.property("jobClips")
QMetaObject.invokeMethod(jc, "setCheckedMany", Q_ARG("QVariantList", [str(INP / "alpha00001_1184_splatted2.mp4")]), Q_ARG(bool, True)); pump(0.5)
ps = one(q, "queueProcessSelected")
msgs.clear()
QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, centre(ps)); pump(0.6)
check("Process Selected asks too, nothing started", asked() and not msgs)
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 0)); pump(0.4)

# ---- unticked, or there: straight on
st.setProperty("use_distill_lora", False); pump(0.3)
msgs.clear()
QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, centre(start)); pump(0.6)
check("LoRA unticked: Start goes straight on", not asked() and msgs and "Download V2 Weights" in msgs[-1])
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 1)); pump(0.4)
st.setProperty("use_distill_lora", True); pump(0.3)
from core.common import wan_lora
lf = Path(wan_lora.lora_path())
check("(the LoRA's place is in the temp models folder)", str(lf).startswith(str(tmp)), str(lf))
lf.parent.mkdir(parents=True, exist_ok=True); lf.write_bytes(b"x")
wan.distillLoraChanged.emit(); pump(0.5)
msgs.clear()
QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, centre(start)); pump(0.6)
check("LoRA there: Start goes straight on", wan.property("distillLoraAvailable") and not asked()
      and msgs and "Download V2 Weights" in msgs[-1])
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 1)); pump(0.4)

# ---- Settings > Inpainting: V1's and V2's menus under their own headings; the LoRA's switch and strength in V2's
dlg = win.findChild(QObject, "settingsDialog")
QMetaObject.invokeMethod(dlg, "open"); pump(0.6)
dlg.setProperty("current", 0); pump(0.5)
heads = [str(c.property("text")) for c in find_all(dlg.property("contentItem"), lambda c: c.isVisible()
         and c.metaObject().indexOfProperty("font") >= 0 and str(c.property("text")) in ("Inpainting V1", "Inpainting V2"))]
check("Settings: Inpainting V1 and Inpainting V2 headings", heads == ["Inpainting V1", "Inpainting V2"], heads)
rows = {str(r.property("text")): r for r in find_all(dlg.property("contentItem"), lambda c: c.objectName() == "settingsItem")}
check("...the LoRA's switch there, on", "Fewer-Steps LoRA" in rows and rows["Fewer-Steps LoRA"].property("on") is True)
sv = [c for c in find_all(rows.get("Fewer-Steps LoRA strength", dlg.property("contentItem")), lambda c: c.objectName() == "settingsValue")]
check("...its strength as a number box", len(sv) == 1 and sv[0].property("key") == "distill_lora_strength", str(list(rows))[:200])
if sv:
    st.setProperty("distill_lora_strength", 0.8); pump(0.3)
    check("...showing V2's value", "0.8" in str(sv[0].property("text") or sv[0].property("shown") or ""), str(sv[0].property("text")))
    st.setProperty("distill_lora_strength", 1.0); pump(0.2)
if os.environ.get("V2INFO_GRAB"):
    r = rows.get("Fewer-Steps LoRA strength") or list(rows.values())[0]
    top = r.mapToScene(QPointF(0, 0))
    win.grabWindow().copy(max(0, int(top.x()) - 40), max(0, int(top.y()) - 420), int(r.width()) + 80, 640).save(
        os.environ["V2INFO_GRAB"].replace(".png", "_settings.png"))
QMetaObject.invokeMethod(dlg, "close"); pump(0.4)

if os.environ.get("V2INFO_GRAB"):   # a look at the section (our own window only)
    sec = better.parentItem()
    while sec is not None and sec.property("title") != "Parameters":
        sec = sec.parentItem()
    top = sec.mapToScene(QPointF(0, 0))
    win.grabWindow().copy(int(top.x()), int(top.y()), int(sec.width()), int(sec.height())).save(os.environ["V2INFO_GRAB"])

bad = [w for w in warns if "InpaintingV2Page" in w or "JobQueue" in w]
check("no QML warnings from the page or the list", not bad, bad[:3])
check("last_jobs.json untouched", (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None) == h0)
print("FAILS", len(fails), fails, flush=True)
import _fixtures  # noqa: E402  -- ends without the DLLs' teardown (check hygiene)
_fixtures.exit_now(1 if fails else 0)
