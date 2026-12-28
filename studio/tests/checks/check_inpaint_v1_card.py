"""Inpainting V1's card (user, 2026-12-14: "redesign inpaint v1's page to be similar to v2 ... these controls can go
in a drawer group ... add a similar vram estimation area too"): one Parameters card (V1Settings) with the Hole Mask
drawer folded, the VRAM dial at its foot priced by V1Estimate (fitted to the 2026-09/10 measurements), Current Clip
Info under Upcoming Jobs, Tiles Off / 2 x 2 / 3 x 3.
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


def type_into(box, text):
    # as typing then Enter does: the box writes back on commit() (TextBox.qml)
    box.setProperty("text", text)
    QMetaObject.invokeMethod(box, "commit"); pump(0.3)


pump(1.0)
stage = named("stage")[0]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 2), Q_ARG("QVariant", True)); pump(0.8)
ip = objs["Inpainting"]
st = ip.property("settings")
card = named("v1Parameters")
check("V1's page is one Parameters card", len(card) == 1)
foot = [c for c in named("actionBar") if c.property("statsOwner") == "v1"]
dial = named("footVramDial")
check("...the VRAM estimate in the Progress foot, not on the card (user, 2026-12-21)", len(dial) == 1 and len(foot) == 1
      and foot[0].property("compact") is True and foot[0].property("estimateShown") is True and not named("v1VramDial")
      and dial[0].mapToScene(QPointF(0, 0)).y() >= foot[0].mapToScene(QPointF(0, 0)).y())
from PySide6.QtQml import QQmlEngine, QQmlExpression
_ms = card[0].parentItem() if card else None
def ev(expr):
    """the card's estimate, read in QML (a QtObject's wrapper doesn't outlive the call)"""
    v = QQmlExpression(QQmlEngine.contextForObject(_ms), _ms, expr).evaluate()
    return v[0] if isinstance(v, tuple) else v
# the measured point: 1408x768, 25-frame chunks, 2 x 2 tiles, "model" offload ~8.5 GB; 15 steps with Sage ~118 s a chunk
for k, v in (("frames_chunk", "25"), ("frame_overlap", "5"), ("tile_num", "2"), ("offload_type", "model"),
             ("num_inference_steps", "15"), ("use_tensorrt", False), ("use_compile", False)):
    st.setProperty(k, v)
pump(0.4)
tot = ev("calc.total") if _ms else -1
check("...the estimate at the measured point: ~8.5 GB for 1408x768, 2 x 2, model offload", abs(tot - 8.5) < 0.3, f"{tot}")
chunk_s = (ev("calc.seconds") - 30 - ev("calc.nf") * ev("calc.tailRate")) / max(1, ev("calc.chunks")) if _ms else -1
check("...and ~118 s a chunk at 15 steps (Sage)", abs(chunk_s - 118) < 3, f"{chunk_s:.1f}")
# the hi-res blend + encode after the chunks, while Skip Hi-Res Blend is off (user, 2026-12-14): a learned rate, else
# 0.26 s a frame (this check's config is a temp one: nothing learned yet); off with Skip on (no "lowres" learned)
st.setProperty("skip_hires_blend", False); pump(0.3)
_with = ev("calc.seconds"); _rate = ev("calc.tailRate")
st.setProperty("skip_hires_blend", True); pump(0.3)
_without = ev("calc.seconds")
check("...the hi-res blend counted while Skip Hi-Res Blend is off (0.26 s a frame until a run learns one)",
      abs(_rate - 0.26) < 1e-6 and abs((_with - _without) - 0.26 * ev("calc.nf")) < 0.5,
      f"{_with:.0f} s with, {_without:.0f} s without, rate {_rate}")
st.setProperty("skip_hires_blend", False); pump(0.3)
check("...tiles cut as the engine does: 768x448 at 2 x 2", _ms and ev("calc.tileW") == 768 and ev("calc.tileH") == 448,
      f"{ev("calc.tileW") if _ms else '-'}x{ev("calc.tileH") if _ms else '-'}")
st.setProperty("tile_num", "1"); pump(0.3)
check("...Tiles off at that size won't fit a 16 GB card", ev("calc.fit") == "over" or ev("calc.card") > 16,
      f"{ev("calc.total"):.1f} of {ev("calc.card")}")
st.setProperty("tile_num", "2"); st.setProperty("num_inference_steps", "10"); pump(0.3)
seg = named("v1Tiles")
check("Tiles / axis: Off, 2 x 2, 3 x 3", bool(seg) and list(seg[0].property("model").toVariant()
      if hasattr(seg[0].property("model"), "toVariant") else seg[0].property("model")) == ["Off", "2 × 2", "3 × 3"])
# every switch right beside its name, in two straight columns (user, 2026-12-21: "aligned vertically")
L, R = named("v1LeftColumn"), named("v1RightColumn")
_sw = {}
for n in ("v1Compile", "v1TensorRT", "v1ColorTransfer", "v1KeepCache", "v1SkipHiRes", "v1Resume"):
    f_ = (named(n) or [None])[0]
    gs = [c for c in (walk(f_, []) if f_ else []) if c.metaObject().className().startswith("GlassSwitch")]
    if gs:
        _sw[n] = round(gs[0].mapToScene(QPointF(0, 0)).x())
check("the switches in two straight columns", len(_sw) == 6 and _sw["v1Compile"] == _sw["v1ColorTransfer"] == _sw["v1SkipHiRes"]
      and _sw["v1TensorRT"] == _sw["v1KeepCache"] == _sw["v1Resume"], str(_sw))
check("...in the right column", bool(R) and all(named(n)[0].mapToScene(QPointF(0, 0)).x() >= R[0].mapToScene(QPointF(0, 0)).x() - 1 for n in _sw))
_fc = [c for c in everything() if c.isVisible() and c.property("key") == "frames_chunk" and c.property("to") is not None]
check("Frames / chunk goes up to 40", bool(_fc) and _fc[0].property("to") == 40, str([c.property("to") for c in _fc]))
_hd = named("v1MaskDrawerHead")
check("the Hole Mask drawer's head is a bar you can see (its own fill, 30+ px)", bool(_hd)
      and _hd[0].property("color").alpha() > 0 and _hd[0].height() >= 30 if _hd else False)
# its title in the settings' own name style (RowName), no icon, no "5 thresholds and kernels" (user, 2026-12-20)
_ht = named("v1MaskDrawerTitle")
def _under(it):
    out = []
    for c in it.childItems():
        out.append(c); out.extend(_under(c))
    return out
_hdt = _under(_hd[0]) if _hd else []
_cls = [c.metaObject().className() for c in _hdt]
check("...titled \"Hole mask\" in the settings' name font; no icon but the chevron, no hint beside it",
      bool(_ht) and _ht[0].property("text") == "Hole mask" and _ht[0].metaObject().className().startswith("RowName")
      and sum(k.startswith("Icon") for k in _cls) == 1 and not any(k.startswith("RowHint") for k in _cls)
      and not [c for c in _hdt if c.property("text") in ("HOLE MASK", "5 thresholds and kernels")],
      str(_cls[:12]))
# the Hole Mask drawer
drawer = named("v1MaskDrawer")
ms = card[0].parentItem() if card else None
mask_boxes = lambda: [c for c in everything() if c.property("key") == "inpaint_mask_initial_threshold" and c.isVisible()]
check("the Hole Mask drawer, folded by default", len(drawer) == 1 and ms.property("maskOpen") is False and not mask_boxes())
click(named("v1MaskDrawerHead")[0]); pump(0.6)
check("...a click opens it: the five mask settings", ms.property("maskOpen") is True and len(mask_boxes()) == 1
      and all([c for c in everything() if c.property("key") == k and c.isVisible()] for k in
              ("inpaint_mask_post_threshold", "inpaint_mask_morph_kernel_size", "inpaint_mask_dilate_kernel_size",
               "inpaint_mask_blur_kernel_size")))
click(named("v1MaskDrawerHead")[0]); pump(0.6)
check("...and again folds it", ms.property("maskOpen") is False)
# the foot: a click on a clip isn't here (no clips); a job's facts and buttons take the estimate's place at the same height
_h = foot[0].height()
_fixtures.fake_busy(ip, True); pump(0.5)
check("a job running: the estimate gives way to the job, the foot as tall", foot[0].property("estimateShown") is False
      and not named("footVramDial") and named("clipBar") and abs(foot[0].height() - _h) < 1, f"{_h} -> {foot[0].height()}")
_fixtures.fake_busy(ip, False); pump(0.5)
check("...over: how it ended stays up", foot[0].property("resultShown") is True and not named("footVramDial"))
st.setProperty("num_inference_steps", "12"); pump(0.4)
check("...until a setting changes: the estimate is back", foot[0].property("resultShown") is False and bool(named("footVramDial")))
# a slider's "25.0" still passes Start's check
st.setProperty("frames_chunk", 25.0); pump(0.3)
check("a slider's whole number is stored whole (Start's int())", st.value("frames_chunk") == "25", repr(st.value("frames_chunk")))
check("no QML warnings", not warns, "\n".join(warns[:8]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
print("last_jobs unchanged:", h1 == h0, flush=True)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails or h1 != h0 else 0)
