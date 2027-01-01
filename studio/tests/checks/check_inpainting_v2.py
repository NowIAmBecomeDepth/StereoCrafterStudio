"""Inpainting V2 (Wan VACE) in the real app, offscreen: the page fits and does
not clip, v1's MMGP rule hides "Free text encoder", Start runs v1's own runner
end to end (model calls faked -- the 14B model is never loaded), v1's
validation dialog shows in the page, the V1/V2 guard works both ways, and the
Settings > Inpainting V2's Sage switch drives V2's setting. Configs redirected."""
import os, sys, tempfile, hashlib, time
from pathlib import Path
# a 2560 x 1440 screen, as the user's 4K at 150 %: maximized, the rows have room for their icon buttons. The
# path is relative to the repo (the app starts after the chdir below): a drive letter's colon ends Qt's argument
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=studio/tests/checks/offscreen_1440p.json"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
# V2's weights looked for in an empty models folder, and only there (core.weights_paths): the download
# row shows (user, 2026-10-18)
os.environ["STEREOCRAFTER_WEIGHTS"] = str(tmp / "weights")
_edge = tmp / "weights" / "v2-clean-edges"; _edge.mkdir(parents=True)     # there: V2's page asks for it when it opens
(_edge / "v2_clean_edges_r16.safetensors").write_bytes(b"x")
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from studio.stages.inpainting_v2 import weights as W
from core import weights_paths
# the Fewer-Steps LoRA there (a stand-in in the temp models folder): it's on by default, and Start asks about a
# missing one first (2026-11-28; check_v2_lora_prompt covers the asking)
from core.common import wan_lora as _wl0
_lf0 = Path(_wl0.lora_path()); _lf0.parent.mkdir(parents=True, exist_ok=True); _lf0.write_bytes(b"x")
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, QPoint, QPointF, Qt, qInstallMessageHandler
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if (".qml" in m or "qml" in m.lower()) else None)
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from studio import app as A

# the overflow audit, shared with check_fit
_src = (Path(__file__).with_name("measure_v2_width.py")).read_text(encoding="utf-8")
exec(_src[_src.index("def eff_visible"):_src.index("def ab_overlaps")])
exec(_src[_src.index("def audit"):_src.index("names = {")])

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
def find(it, pred):
    for c in it.childItems():
        if pred(c): return c
        r = find(c, pred)
        if r is not None: return r
def click_item(item):
    c = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(int(c.x()), int(c.y())))
pump(0.6)
wan, ip = objs["InpaintingV2"], objs["Inpainting"]
stage = find(win.contentItem(), lambda c: c.objectName() == "stage")
pages = stage.property("pages")
for i in range(6):
    p = pages.property(i).toQObject()
    if p is not None and p.metaObject().className().startswith("InpaintingPage"):
        page, idx = p, i
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", idx), Q_ARG("QVariant", True)); pump(1.0)
page.setProperty("engine", 1); pump(1.0)
v2 = find(page, lambda c: c.objectName() == "inpaintingV2Page")
check("V2 page shown", v2 is not None and v2.isVisible() and v2.opacity() > 0.99)
from studio.stages.inpainting_v2.controller import weights_installed
note = find(v2, lambda c: c.objectName() == "weightsStorageNote")
dl_btn = find(v2, lambda c: c.objectName() == "v2DownloadWeights")
check("weights missing: the note says what's to download, 46.6 GB, with Download V2 Weights beside it",
      not weights_installed() and note is not None and note.isVisible() and "46.6 GB" in note.property("text")
      and dl_btn is not None and dl_btn.isVisible() and dl_btn.isEnabled(), str(note.property("text") if note else None))
_msgs = []
wan.message.connect(lambda k, t, m: _msgs.append(m))
wan.start(); pump(0.3)
check("...Start says to download them first, and starts nothing",
      _msgs and "Download V2 Weights" in _msgs[-1] and not wan.property("busy") and not wan.property("loading"),
      str(_msgs[-1:]))
_pr = page.property("prompt"); pump(0.4)                 # its open transition
check("...asked in the page", _pr.property("opened") and "Download V2 Weights" in str(_pr.property("message")),
      f"opened {_pr.property('opened')} message {_pr.property('message')!r}")
QMetaObject.invokeMethod(_pr, "finish", Q_ARG("QVariant", 1)); pump(0.3)
need = wan.weightsNeed()
check("...the dialog's numbers: 11.9 GB + 34.7 GB, and the free space",
      [p["size"] for p in need["parts"]] == ["11.9 GB", "34.7 GB"] and need["size"] == "46.6 GB" and need["free"],
      str(need))
# a download running: its bar, its text and Stop (the state set as the thread sets it)
wan._dl = {"what": "weights", "progress": 0.4, "text": "StereoCrafter2: 18.6 GB of 46.6 GB, about 20 min left"}
wan.downloadChanged.emit(); pump(0.3)
bar = find(v2, lambda c: c.objectName() == "v2DownloadProgress")
stat = find(v2, lambda c: c.objectName() == "v2DownloadStatus")
check("...while it downloads: the bar, the text and Stop; the button gone",
      bar is not None and bar.isVisible() and abs(bar.property("value") - 0.4) < 1e-6 and stat.isVisible()
      and "18.6 GB of 46.6 GB" in stat.property("text") and not dl_btn.isVisible()
      and find(v2, lambda c: c.objectName() == "v2DownloadStop").isVisible())
wan.cancelDownload(); pump(0.2)
check("...Stop asks the download to stop", wan._dl_stop.is_set() and wan.property("download")["text"] == "Stopping...")
wan._dl = {"what": "", "progress": 0.0, "text": ""}; wan._dl_stop.clear()
# every file there: the row goes; FP8 resident picked without its model: the FP8 row
for part in W.REQUIRED:
    for path, _n in part.files:
        f = weights_paths.root() / part.folder / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"1")
weights_paths.refresh(); pump(0.3)       # as a finished download does: the page and the engine look again
block = find(v2, lambda c: c.objectName() == "v2WeightsBlock")
check("weights all there: the download row is gone", weights_installed() and not block.isVisible())
_off = wan.settings.property("offload_mode")
wan.settings.setProperty("offload_mode", "FP8 resident"); pump(0.3)
fp8note = find(v2, lambda c: c.objectName() == "fp8StorageNote")
check("FP8 resident picked, its model missing: Download FP8 Model, 17.4 GB",
      block.isVisible() and fp8note.isVisible() and "17.4 GB" in fp8note.property("text")
      and find(v2, lambda c: c.objectName() == "v2DownloadFp8").isVisible(), str(fp8note.property("text")))
wan.settings.setProperty("offload_mode", _off); pump(0.3)
check("...another offload mode: no FP8 row", not block.isVisible())

# ---- fit: the window grows to the page's need; nothing clipped at the stage width
need = page.property("requiredHeight")
# one Parameters card with Memory and the VRAM dial (user, 2026-12-11): a little taller than the old two cards
check("V2 page fits a 1440p screen", 0 < need < 1100, f"{need:.0f}")
probs = audit(v2)
check("no clipping / elision on V2", not probs, str(probs[:5]))
content = find(v2, lambda c: c.objectName() == "pageContent")
bottom = content.mapToItem(v2, QPointF(0, content.height())).y()
check("content fits the page height", bottom <= v2.height() + 0.5, f"bottom {bottom:.0f} page {v2.height():.0f}")

# ---- v1's MMGP rule: Free text encoder hidden, value kept
st = wan.property("settings")
def free_te():
    return find(v2, lambda c: c.metaObject().className().startswith("CheckField") and c.property("key") == "free_text_encoder")
st.setProperty("offload_mode", "MMGP streaming (int8)"); pump(0.6)
check("MMGP hides Free text encoder", not free_te().isVisible())
st.setProperty("offload_mode", "Group offload"); pump(0.6)
check("other modes show it, value kept", free_te().isVisible() and st.property("free_text_encoder") is True)

# ---- Torch Compile where Use SageAttention was (user, 2026-10-11: that one is in Settings)
def field(key):
    return find(v2, lambda c: c.metaObject().className().startswith("CheckField") and c.property("key") == key)
comp = field("use_compile")
check("Torch Compile on the page, Use SageAttention not", comp is not None and comp.isVisible()
      and comp.property("text") == "Torch Compile" and field("use_sageattention") is None)
check("...off to begin with", st.property("use_compile") is False)
if comp is not None:
    box = find(comp, lambda c: c.metaObject().indexOfProperty("checked") >= 0 and c.metaObject().indexOfSignal("toggled()") >= 0)
    p = (box or comp).mapToScene(QPointF((box or comp).width() / 2 if box else 12, (box or comp).height() / 2))
    QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p.toPoint()); pump(0.4)
    check("...a click turns it on", st.property("use_compile") is True, st.property("use_compile"))
    st.setProperty("use_compile", False); pump(0.2)

# ---- Start, with the model calls faked (v1's runner itself runs)
import studio.stages.inpainting_v2.engine as E       # ~9 s: torch, diffusers
inp, out = tmp / "in", tmp / "out"; inp.mkdir()
for n in ("x_splatted2.mp4", "y_splatted2.mp4"):
    (inp / n).write_bytes(b"x")
(tmp / "base").mkdir(); (tmp / "xf").mkdir()
E.PRE_TRAINED_PATH, E.TRANSFORMER_PATH = str(tmp / "base"), str(tmp / "xf")
class FakeEngine:
    text_encoder = object(); _prompt_cache = {}; released = 0; vae_scale_factor_temporal = 4
    def release(self): FakeEngine.released += 1
calls = []
import threading
gate = threading.Event()
def fake_run(engine, video, out_dir, **kw):
    if not calls:       # the first clip: a chunk and two steps, held while the page is read
        kw["progress_cb"]("inpaint", 0, 50, "Processing chunk [0:49]")
        for n in (1, 2):
            if E.STEP_HOOK is not None:
                E.STEP_HOOK(n, 10)
            time.sleep(0.05)
        gate.wait(20)
    kw["progress_cb"]("denoise", 1, 1, "done")
    calls.append(os.path.basename(video)); time.sleep(0.2)
E.load_models = lambda *a, **k: FakeEngine()
E.run_inpaint = fake_run
st.setProperty("input_folder", str(inp).replace("\\", "/")); st.setProperty("output_folder", str(out).replace("\\", "/"))
st.setProperty("move_to_finished", False)
start = find(v2, lambda c: c.objectName() == "v2Start"); stop = find(v2, lambda c: c.objectName() == "v2Stop")
click_item(start); pump(0.3)
# V1's numbers on V2's page, its own job's only (user, 2026-10-24: M2S's ring mirrored V1's run)
JS = objs["JobStats"]
end = time.time() + 60
while JS.property("frames") != 50 and time.time() < end:
    pump(0.05)
pump(0.3)
v2bar = find(v2, lambda c: c.objectName() == "v2ActionBar")
v1bar = find(page, lambda c: c.objectName() == "actionBar" and c.property("statsOwner") == "v1")
check("V2's job is V2's in JobStats", (JS.property("stage"), JS.property("owner")) == ("inpainting", "v2"),
      f"{JS.property('stage')} / {JS.property('owner')}")
check("...V2's bar shows it: a chunk of how many, 0 / 50 frames inpainted",
      v2bar is not None and v2bar.property("statsMine") and JS.property("chunks") >= 1
      and v2bar.property("framesText") == "0 / 50 frames inpainted", v2bar and v2bar.property("framesText"))
rate = find(v2bar, lambda c: c.objectName() == "jobRateText") if v2bar is not None else None
check("...with the steps' s/it", rate is not None and rate.property("text") not in ("", "—"), rate and rate.property("text"))
check("...V1's bar doesn't", v1bar is not None and not v1bar.property("statsMine")
      and find(v1bar, lambda c: c.objectName() == "jobRateText").property("text") in ("", "—"))
gate.set()
end = time.time() + 60
while (wan.property("busy") or wan.property("loading") or len(calls) < 2) and time.time() < end:
    pump(0.05)
pump(0.4)
status = find(v2bar, lambda c: c.objectName() == "abStatus").property("text")
check("Start by mouse ran v1's batch", calls == ["x_splatted2.mp4", "y_splatted2.mp4"], str(calls))
check("v1's finish line in the status", status.startswith("Finished") and "2 done, 0 failed" in status, status)
check("progress full, Start back, Stop off", wan.property("progress") == 100.0 and start.isEnabled() and not stop.isEnabled())
# the batch done, its models go (user, 2026-11-24: "v2 should have released it, theres no job running" --
# v1 kept them for the next Start; Studio held 36 GB with nothing running)
end = time.time() + 10
while wan.holds_gpu() and time.time() < end:
    pump(0.1)
check("the batch done, the engine is released", not wan.holds_gpu() and FakeEngine.released >= 1,
      f"holds {wan.holds_gpu()}, released {FakeEngine.released}")

# ---- Upcoming Jobs (user, 2026-10-11: V1's clip list for V2 too)
jq = find(v2, lambda c: c.objectName() == "v2JobQueue")
def wait_idle(n):
    end = time.time() + 60
    while (wan.property("busy") or wan.property("loading") or len(calls) < n) and time.time() < end:
        pump(0.05)
    pump(0.4)
q = wan.property("jobClips")
end = time.time() + 10
while sorted(os.path.basename(x) for x in (q.property("clipPaths") or [])) != ["x_splatted2.mp4", "y_splatted2.mp4"] and time.time() < end:
    pump(0.1)
check("Upcoming Jobs on V2, listing the input's clips", jq is not None and jq.isVisible()
      and sorted(os.path.basename(x) for x in (q.property("clipPaths") or [])) == ["x_splatted2.mp4", "y_splatted2.mp4"],
      str(q.property("clipPaths")))
if jq is not None:
    jx, sx = jq.mapToScene(QPointF(0, 0)), find(v2, lambda c: c.property("title") == "Parameters").mapToScene(QPointF(0, 0))
    check("...beside the settings, not under them", jx.x() > sx.x() + 100 and abs(jx.y() - sx.y()) < 60, f"{jx} {sx}")

# ---- a click on a clip in Upcoming Jobs prices that clip in the VRAM estimate, and the whole list's time shows under
# it (user, 2026-12-11). The fixtures aren't videos: the list's sizes and lengths are given as its scan would.
# the user's own V2 settings, those the 5 s a frame was measured at (config, 2026-12-11) -- first: a change rescans
# the list, which would read the fixtures' (unreadable) sizes over the ones given below
_was = {k: st.property(k) for k in ("offload_mode", "use_fp8_matmul", "tile_num", "tile_overlap", "inference_steps",
                                    "frames_chunk", "frames_overlap")}
for k, v in (("offload_mode", "MMGP streaming (int8)"), ("use_fp8_matmul", True), ("tile_num", "2"), ("tile_overlap", "128"),
             ("inference_steps", "3"), ("frames_chunk", "81"), ("frames_overlap", "10")):
    st.setProperty(k, v)
pump(2.0)
q._sizes = ["1184x640", "592x320"]
q._frames = [491, 100]
q.changed.emit(); q.factsChanged.emit(); pump(0.4)
def _under(it, out):
    for c in it.childItems():
        out.append(c); _under(c, out)
    return out
_lines = [c for c in _under(jq, []) if c.objectName() == "jobQueueSize" and c.isVisible()]
_said = sorted(str(c.property("text")) for c in _lines)
check("each row says its low-res splat's size (user, 2026-12-22)", len(_said) == 2 and _said == ["1184x640", "592x320"]
      and not any(c.property("truncated") for c in _lines), str(_said))
from PySide6.QtQml import QQmlProperty
class _Calc:        # V2Settings' estimate (a QML-typed object: read through the card, as "calc.<name>")
    def __init__(self, card): self.card = card
    def property(self, name): return QQmlProperty.read(self.card, "calc." + name)
_calc = _Calc(find(v2, lambda c: c.property("pickedIndex") is not None))
# the estimate is the Progress foot's (user, 2026-12-21): one time line, the list's or the clicked clip's
def _items(it, out):
    for c in it.childItems():
        out.append(c); _items(c, out)
    return out
_foot = lambda n: next((c for c in _items(v2bar, []) if c.objectName() == n and c.isVisible()), None)
_txt = lambda n: str(_foot(n).property("text")) if _foot(n) is not None else ""
def _row_of(name):
    return find(jq, lambda c: c.objectName() == "jobQueueRow" and str(c.property("path")).endswith(name))
check("the whole list's time in the foot, for both clips", _txt("estTime").endswith("for all 2 clips")
      and _calc.property("listSeconds") > 0, _txt("estTime"))
check("...with its total frames, no 'typical clip'", _txt("estDetail").startswith("591 frames") and "typical" not in _txt("estDetail"), _txt("estDetail"))
click_item(_row_of("x_splatted2.mp4")); pump(0.3)
_sx, _tx = _calc.property("seconds"), _txt("estTime")
check("...a click on a clip prices it: its name, its size and length",
      _row_of("x_splatted2.mp4").property("selected") and "x_splatted2" in _tx
      and (_calc.property("fw"), _calc.property("fh"), _calc.property("nf")) == (1184, 640, 491),
      f"{_tx} {_calc.property('fw')}x{_calc.property('fh')} {_calc.property('nf')}")
# the user's batches: ~5 s a frame at 1184x640, 3 steps, 2 x 2 tiles (user, 2026-12-11: "no chance ... a 491 frame clip
# will not take 8 mins") -- 491 frames is about 41 min
check("...its time near the user's real runs (~5 s a frame: 491 frames ~41 min)", 30 * 60 < _sx < 55 * 60,
      f"{_sx / 60:.1f} min")
check("...its frame count beside it, and the list's time", _txt("estDetail").startswith("491 frames") and "all 2:" in _txt("estDetail"), _txt("estDetail"))
click_item(_row_of("y_splatted2.mp4")); pump(0.3)
_sy, _ty = _calc.property("seconds"), _txt("estTime")
check("...another clip, its own (smaller and shorter: less time)",
      _row_of("y_splatted2.mp4").property("selected") and not _row_of("x_splatted2.mp4").property("selected")
      and "y_splatted2" in _ty and (_calc.property("fw"), _calc.property("nf")) == (592, 100) and 0 < _sy < _sx,
      f"{_ty} {_sx:.0f}s -> {_sy:.0f}s")
# ...plus the batch's one-time load (models, prompt, first step's warm-up: V2Estimate.batchSec, refitted 2026-12-14)
_bs = _calc.property("batchSec")
check("...the list's time is the two clips' added up, plus the batch's one-time load",
      _bs > 0 and abs(_calc.property("listSeconds") - (_sx + _sy + _bs)) < 0.5,
      f"{_calc.property('listSeconds'):.1f} vs {_sx + _sy:.1f} + {_bs}")
# ...and by each clip's own resolution (user, 2026-12-11: "i have also done 1408x768"): its logged step 22.6 s against
# 16.3 s at 1184x640 (x1.39) = the tiles' pixels (x1.37 at 128 px tile overlap)
q._sizes = ["1408x768", "592x320"]
q.changed.emit(); q.factsChanged.emit(); pump(0.3)
click_item(_row_of("x_splatted2.mp4")); pump(0.3)
_s14 = _calc.property("seconds")
_want = (768 * 448) / (656 * 384)
# (2026-12-14 refit: the steps scale with the tiles' pixels, the prep and decode less exactly -- about x1.3-1.4 in all)
check("...a 1408x768 clip: its time grows with the tiles' pixels (~x1.37)",
      1.25 < (_s14 - 5) / (_sx - 5) < 1.45, f"{_s14 / 60:.1f} min, x{(_s14 - 5) / (_sx - 5):.3f} (tiles x{_want:.3f})")
jq.setProperty("pickedPath", ""); pump(0.2)
for k, v in _was.items():
    st.setProperty(k, v)
pump(0.2)

# ---- a clip the run failed on: red, not the finished green (user, 2026-12-14: one ran out of VRAM with Resolve open
# and showed green) -- the engine's own "Failed on <clip>: <error>" line, through its logger, as the run logs it
import logging as _lg
from PySide6.QtGui import QColor as _QC
_lg.getLogger("studio.stages.inpainting_v2.engine").error("Failed on %s: %s", "x_splatted2.mp4", "CUDA error: out of memory")
pump(0.4)
_fx, _fy = _row_of("x_splatted2.mp4"), _row_of("y_splatted2.mp4")
_red = _fx is not None and _fx.property("failed") is True and _fx.property("finished") is False
_c = _fx.property("color") if _fx is not None else None
check("a clip the run failed on: its row red (not the finished green), no Send to Merging",
      _red and _c is not None and _c.red() > _c.green() and _c.alpha() > 0, f"{_c.name(_QC.HexArgb) if _c else '-'}")
check("...the other clip as it was", _fy is not None and _fy.property("failed") is False)
check("...the stage lists it", list(wan.property("failedClips") or []) == ["x_splatted2.mp4"], str(wan.property("failedClips")))

# ---- the V2 sub-tab's gold sheen: a pass every 2 s (user, 2026-12-11), none while a job runs
import _fixtures
_sheen = find(win.contentItem(), lambda c: c.objectName() == "v2Sheen")
check("the V2 tab's sheen: a pass every 2 s, playing while idle",
      _sheen is not None and _sheen.property("glide") + _sheen.property("rest") == 2000 and _sheen.property("playing"),
      _sheen and f"{_sheen.property('glide')} + {_sheen.property('rest')}, playing {_sheen.property('playing')}")
_fixtures.fake_busy(wan, True); pump(0.3)
check("...stopped while a job runs", _sheen is not None and not _sheen.property("playing"))
_fixtures.fake_busy(wan, False); pump(0.3)
check("...and back after it", _sheen is not None and _sheen.property("playing"))
# ...and it stands out on white lettering too (user, 2026-12-11: "kind of hard to see when V2 is white")
from PySide6.QtGui import QColor
def _lum(c):
    return 0.299 * c.redF() + 0.587 * c.greenF() + 0.114 * c.blueF()
if _sheen is not None and _sheen.parentItem() is not None:
    _lbl = _sheen.parentItem()
    for _ink in ("white", "black"):
        _lbl.setProperty("color", QColor(_ink)); pump(0.4)   # the rail's names fade to a colour
        _core = _sheen.property("coreGold")
        check(f"...its bright core stands apart from {_ink} lettering",
              abs(_lum(_core) - _lum(QColor(_ink))) > 0.35, f"core lum {_lum(_core):.2f}")

# ---- a row's still plays its Lo-Res splat (user, 2026-11-25): hovered it dims, an accent play icon shows;
# a click opens the splat in the PC's player (os.startfile stood in for) and doesn't load it into the preview
import studio.shell as _shell_mod
from PySide6.QtCore import QObject
_opened = []
_real_startfile = _shell_mod.os.startfile
_shell_mod.os.startfile = lambda p: _opened.append(os.path.basename(p))
def _items(it, out):
    for c in it.childItems():
        out.append(c); _items(c, out)
    return out
plays = [c for c in (_items(jq, []) if jq is not None else [])
         if c.objectName() == "jobQueueThumbPlay" and c.isVisible()]
check("V2's rows: each still can play its clip", len(plays) == 2, str(len(plays)))
if plays:
    tp = plays[0]
    dim = find(tp, lambda c: c.objectName() == "jobQueueThumbDim")
    icon = find(tp, lambda c: c.objectName() == "jobQueueThumbPlayIcon")
    check("...not dimmed until hovered", dim is not None and dim.property("color").alphaF() == 0.0
          and icon is not None and icon.property("opacity") == 0.0)
    cpt = tp.mapToScene(QPointF(tp.width() / 2, tp.height() / 2))
    QTest.mouseMove(win, QPoint(int(cpt.x()), int(cpt.y()))); pump(0.6)
    check("...hovered: the whole still dims and the play icon shows",
          dim.property("color").alphaF() > 0.3 and icon.property("opacity") == 1.0,
          f"dim {dim.property('color').alphaF():.2f}, icon {icon.property('opacity')}")
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(int(cpt.x()), int(cpt.y()))); pump(0.5)
    check("...a click plays its Lo-Res splat", len(_opened) == 1 and _opened[0].endswith("_splatted2.mp4"), str(_opened))
    QTest.mouseMove(win, QPoint(5, 5)); pump(0.5)
    check("...and the dim goes with the pointer", dim.property("color").alphaF() == 0.0)
    # ...and once V2 has made its inpaint, the still plays that (user, 2026-11-25: "switch to play the new
    # inpainted result when it finishes") -- found at the hover/click, before the list rescans
    out.mkdir(exist_ok=True)
    _row_core = (_opened[0] if _opened else "x_splatted2.mp4").split("_splatted")[0]    # the row's own clip
    (out / f"{_row_core}_960_inpainted_right_eye.mp4").write_bytes(b"v1")    # a V1 inpaint beside it: never played
    (out / f"{_row_core}_960_inpainted_right_eye.v2.mp4").write_bytes(b"v2")
    _opened.clear()
    QTest.mouseMove(win, QPoint(int(cpt.x()), int(cpt.y()))); pump(0.6)
    check("...V2's inpaint made: the tip says it plays the inpainted result",
          tp.property("playsResult") and tp.property("playPath").endswith(".v2.mp4"), str(tp.property("playPath")))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(int(cpt.x()), int(cpt.y()))); pump(0.5)
    check("...and a click plays V2's inpaint, not the splat or V1's", _opened == [f"{_row_core}_960_inpainted_right_eye.v2.mp4"],
          str(_opened))
    QTest.mouseMove(win, QPoint(5, 5)); pump(0.5)
    for f in out.glob(f"{_row_core}_960_inpainted_right_eye*"):
        f.unlink()
# ---- the rows' icon buttons (user, 2026-11-25): the right-click menu's Play splat, Open splat in Explorer, Rerun in
# Splatting, Move to Finished and Inpaint Now, between the name and the bar -- only while the window is enlarged
import core.ui.folder_open as _fo
_revealed = []
_real_reveal = _fo.reveal_file
_fo.reveal_file = lambda p: (_revealed.append(os.path.basename(p)), (True, ""))[1]
def _row_buttons():
    return [c for c in (_items(jq, []) if jq is not None else []) if c.objectName() == "jobQueueRowButtons" and c.isVisible()]
check("windowed: no row buttons", jq is not None and not _row_buttons() and not jq.property("enlarged"))
win.showMaximized(); pump(0.8)
rbs = _row_buttons()
check("maximized: each row gets its buttons", jq.property("enlarged") and len(rbs) == 2, f"{jq.property('enlarged')} {len(rbs)}")
if rbs:
    rb0 = rbs[0]
    names = [c.objectName().replace("jobQueueRowButton_", "") for c in rb0.childItems() if c.isVisible() and c.objectName().startswith("jobQueueRowButton_")]
    check("...Play, Explorer, Rerun in Splatting, Move to Finished, Inpaint Now", names == ["play", "explore", "rerun", "finished", "run"], str(names))
    rowi = rb0.parentItem().parentItem()          # Loader -> the row
    name = find(rowi, lambda c: c.objectName() == "jobQueueName"); bar = find(rowi, lambda c: c.objectName() == "jobQueueBar")
    nx = name.mapToItem(rowi, QPointF(name.property("paintedWidth"), 0)).x(); bx = bar.mapToItem(rowi, QPointF(0, 0)).x()
    mid = rb0.mapToItem(rowi, QPointF(rb0.width() / 2, 0)).x()
    check("...centred between the name's end and the bar's start", nx < rb0.mapToItem(rowi, QPointF(0, 0)).x()
          and rb0.mapToItem(rowi, QPointF(rb0.width(), 0)).x() < bx and abs(mid - (nx + bx) / 2) <= 2, f"{nx:.0f} {mid:.0f} {bx:.0f}")
    def _btn(id_):
        return find(rb0, lambda c: c.objectName() == "jobQueueRowButton_" + id_)
    _opened.clear()
    click_item(_btn("play")); pump(0.4)
    check("...Play opens the row's splat", len(_opened) == 1 and _opened[0].endswith("_splatted2.mp4"), str(_opened))
    click_item(_btn("explore")); pump(0.4)
    check("...Explorer shows the same splat", _revealed == _opened, f"{_revealed} vs {_opened}")
    calls.clear()
    click_item(_btn("run")); wait_idle(1)
    check("...Inpaint Now runs just that clip", calls == _opened, f"{calls} vs {_opened}")
win.showNormal(); pump(0.8)
check("...and back in a window they hide", not _row_buttons())
_fo.reveal_file = _real_reveal
_shell_mod.os.startfile = _real_startfile
calls.clear()
wan.startClip(str(inp / "y_splatted2.mp4")); wait_idle(1)
check("Inpaint This Clip Now runs just that clip", calls == ["y_splatted2.mp4"], str(calls))
calls.clear()
q.setChecked(str(inp / "x_splatted2.mp4"), True); pump(0.1)
picked = q.checked_paths()
wan.startSelected(); wait_idle(1)
check("Process Selected runs only the ticked clip", picked and calls == ["x_splatted2.mp4"], f"{picked} -> {calls}")
calls.clear()
click_item(start); wait_idle(2)
check("...and Start still runs them all", calls == ["x_splatted2.mp4", "y_splatted2.mp4"], str(calls))

# ---- the clip's facts, a line in the Progress foot since 2026-12-21 (Current Clip Info, user 2026-11-25): the last
# clip's name kept after the run; Open Console there too, whatever the width
bar_oc = find(v2bar, lambda c: c.objectName() == "openConsole" and c.isVisible())
check("Open Console in the foot", bar_oc is not None)
win.showMaximized(); pump(0.8)
info = _foot("clipFacts")
check("the clip's facts in the foot (maximized)", info is not None and audit(v2) == [], str(audit(v2)[:3]))
if info is not None:
    check("...the last clip's name kept after the run", "y_splatted2.mp4" in str(info.property("text")), str(info.property("text")))
    check("...its size and length read from the file (N/A: the fixture isn't a video)",
          wan.property("clipResolution") == "N/A" and wan.property("clipFrames") == "N/A",
          f'{wan.property("clipResolution")} {wan.property("clipFrames")}')
win.showNormal(); pump(0.8)

# ---- a clip just run, Resume moved it into finished/, Show Finished lists it: ticked, Process Selected runs it
# again (user, 2026-11-25: "Tick the clips to process in Upcoming Jobs first" with it ticked), back out of finished/
(inp / "finished").mkdir(exist_ok=True)
(inp / "finished" / "z_splatted2.mp4").write_bytes(b"x")
(inp / "finished" / "z_splatted2.spsidecar").write_text("{}")
q.setShowFinished(True)
end = time.time() + 10
while not any(os.path.basename(x) == "z_splatted2.mp4" for x in (q.property("clipPaths") or [])) and time.time() < end:
    pump(0.1)
zrow = next((x for x in (q.property("clipPaths") or []) if os.path.basename(x) == "z_splatted2.mp4"), "")
check("Show Finished lists the finished clip", bool(zrow) and q.is_archived(zrow), zrow)
for x in list(q.checked_paths(finished_too=True)):
    q.setChecked(x, False)
q.setChecked(zrow, True); pump(0.1)
_calls_before = list(calls)       # the guard below counts the earlier runs
calls.clear(); msgs = []
wan.message.connect(lambda k, t, m: msgs.append(t))
wan.startSelected(); wait_idle(1)
check("...ticked, Process Selected runs it (no 'Tick the clips' message)", calls == ["z_splatted2.mp4"] and not msgs,
      f"{calls} {msgs}")
check("...back in the input folder, its sidecar with it", (inp / "z_splatted2.mp4").is_file()
      and (inp / "z_splatted2.spsidecar").is_file() and not (inp / "finished" / "z_splatted2.mp4").exists())
q.setShowFinished(False); pump(0.3)
calls[:] = _calls_before
for f in (inp / "z_splatted2.mp4", inp / "z_splatted2.spsidecar"):
    f.unlink()

# ---- v1's validation dialog, in the page
prompt = page.property("prompt")
st.setProperty("frames_overlap", "90"); pump(0.3)
click_item(start); pump(0.6)
check("v1 validation error asked in the page", prompt.property("opened")
      and prompt.property("message") == "'frames_overlap' must be smaller than 'frames_chunk'.", prompt.property("message"))
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 1)); pump(0.3)
# bug sweep 2026-10-09 (A7): a chunk of 82 holds 81 frames (4n + 1): an overlap of 81
# passed and failed the clip after its first chunk; now it is refused up front
_chunk = st.property("frames_chunk")
st.setProperty("frames_chunk", "82"); st.setProperty("frames_overlap", "81"); pump(0.3)
n_calls = len(calls)
click_item(start); pump(0.6)
check("an overlap the real (4n + 1) chunk can't hold is refused up front", prompt.property("opened")
      and "holds 81 frames" in prompt.property("message") and "at most 80" in prompt.property("message")
      and len(calls) == n_calls, prompt.property("message"))
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 1)); pump(0.3)
st.setProperty("frames_chunk", _chunk)
st.setProperty("frames_overlap", "10"); pump(0.3)

# ---- the V1 / V2 guard (v1's shell _sibling_guard)
ip._busy = True
click_item(start); pump(0.6)
check("V2 refused while V1 renders", prompt.property("opened") and "Inpainting V1 is currently processing" in prompt.property("message")
      and len(calls) == 2, prompt.property("message"))
QMetaObject.invokeMethod(prompt, "finish", Q_ARG("QVariant", 1)); pump(0.3)
ip._busy = False
# V2 loaded again for the guard's cases below (a batch end now lets it go)
end = time.time() + 10
while wan.holds_gpu() and time.time() < end:
    pump(0.1)
wan._runner.engine = FakeEngine(); FakeEngine.released = 0
toasts = []; ip.toast.connect(lambda k, t, m: toasts.append((k, t, m)))
ipst = ip.property("settings"); ipst.setProperty("input_folder", str(tmp / "nowhere"))
ip.start(); pump(0.3)
# audit 2026-09-28 (minor): a V1 start refused by its own checks left V2
# unloaded; V2 is released only once V1 is really starting
check("a refused V1 Start leaves V2's engine loaded", FakeEngine.released == 0 and wan.holds_gpu()
      and toasts and toasts[-1][1] == "Cannot start" and not ip.property("busy"), f"{FakeEngine.released} {toasts[-1:]}")
ipst.setProperty("input_folder", str(tmp)); ipst.setProperty("output_folder", str(tmp)); pump(0.3)
ip._claim = lambda: False            # the GPU claim refused (another stage running)
ip.start(); pump(0.3)
# bug sweep 2026-10-09 (A7): V2 is released only once V1 has the GPU -- a start the
# claim refused used to unload it anyway (test_inpainting covers the granted claim)
check("a V1 Start the GPU claim refuses leaves V2's engine loaded",
      FakeEngine.released == 0 and wan.holds_gpu(), f"{FakeEngine.released} {toasts[-1:]}")
del ip._claim

# ---- Settings > Inpainting: V1's menu and V2's apart (user, 2026-11-28); V2's Sage drives V2's setting, not V1's
from PySide6.QtCore import QObject
_menus = [page.property("stageMenus").property(i).toQObject() for i in range(3)]
check("Inpainting V1, Inpainting V2 and Help menus", [m.property("title") for m in _menus]
      == ["Inpainting V1", "Inpainting V2", "Help"], str([m.property("title") for m in _menus]))
menu = _menus[1]
item = None
for ch in menu.findChildren(QObject):
    _t = str(ch.property("text") or "")     # "Use " + Theme.sageName since SageAttention 1 (f35c5f3)
    if _t.startswith("Use SageAttention") and ch.metaObject().indexOfSignal("triggered()") >= 0:
        item = ch
v1_sage = ipst.property("use_sageattention")
check("V2's Sage item present, no '(for V2)' left", item is not None and not any(
    "(for V2)" in str(ch.property("text") or "") for m in _menus for ch in m.findChildren(QObject)))
before = st.property("use_sageattention")
QMetaObject.invokeMethod(item, "toggle"); QMetaObject.invokeMethod(item, "triggered"); pump(0.3)
check("it toggles V2's Sage, V1's untouched", st.property("use_sageattention") is (not before)
      and ipst.property("use_sageattention") == v1_sage, f"{before} -> {st.property('use_sageattention')}")

# ---- the page cleaned up (user, 2026-11-23): Grow Outward gone; Close Holes (on by default), Steady Context
# and LCM in Settings > Inpainting; the LoRA under Inference steps, Resume under Seed. Soft Edge removed (user,
# 2026-11-23: it drew a stretch, then a flat white fill, and doubled the dark band on deliverus00130927)
moved = ("close_holes", "steady_context", "use_lcm_sampler")
check("Grow Outward and the three moved switches are off the page",
      all(field(k) is None for k in moved + ("grow_outward", "soft_edge")),
      str([k for k in moved + ("grow_outward", "soft_edge") if field(k)]))
v2_sw = {ch.objectName(): ch for ch in menu.findChildren(QObject)
         if ch.objectName() in ("v2CloseHoles", "v2SteadyContext", "v2SoftEdge", "v2LcmSampler")}
check("...and in Settings > Inpainting V2; no Soft Edge", len(v2_sw) == 3 and "v2SoftEdge" not in v2_sw
      and all(m.property("checkable") for m in v2_sw.values()), str(list(v2_sw)))
from studio.stages.inpainting_v2 import settings as _S0
check("Soft Edge gone from the settings", "soft_edge" not in _S0.DEFAULTS and "soft_edge" not in _S0.BOOLS)
for name, key in (("v2CloseHoles", "close_holes"), ("v2SteadyContext", "steady_context")):
    m = v2_sw.get(name)
    if m is None:
        continue
    was = st.property(key)
    check(f"...{name} shows V2's {key}", m.property("checked") is bool(was))
    QMetaObject.invokeMethod(m, "toggle"); QMetaObject.invokeMethod(m, "triggered"); pump(0.2)
    check(f"...and flips it", st.property(key) is (not was), f"{was} -> {st.property(key)}")
    st.setProperty(key, was); pump(0.1)
from studio.stages.inpainting_v2 import settings as _S
check("Close Holes on by default", _S.DEFAULTS["close_holes"] is True)
lcm = v2_sw.get("v2LcmSampler")
if lcm is not None:
    _lora = st.property("use_distill_lora")
    st.setProperty("use_distill_lora", False); pump(0.2)
    off = lcm.property("enabled")
    st.setProperty("use_distill_lora", True); pump(0.2)
    check("LCM greyed out without the Fewer-Steps LoRA", off is False and lcm.property("enabled") is True)
    st.setProperty("use_distill_lora", _lora); pump(0.1)
steps_box = find(v2, lambda c: c.property("key") == "inference_steps")
seed_box = find(v2, lambda c: c.property("key") == "seed")
resume = field("move_to_finished")
# the Fewer-Steps LoRA off the page, on by default, its switch and strength in Settings > Inpainting V2 (user, 2026-11-28)
check("the LoRA isn't on the page", field("use_distill_lora") is None and field("distill_lora_strength") is None)
_lora_sw = next((c for c in menu.findChildren(QObject) if c.objectName() == "v2DistillLora"), None)
_lora_st = next((c for c in menu.findChildren(QObject) if c.objectName() == "v2LoraStrength"), None)
check("...its switch in Inpainting V2, on by default", _lora_sw is not None and _lora_sw.property("checkable")
      and _lora_sw.property("checked") is True and _S.DEFAULTS["use_distill_lora"] is True)
check("...its strength there as a number", _lora_st is not None and _lora_st.property("valueKey") == "distill_lora_strength")
check("Inference steps 3 by default, its tip: the LoRA never needs more than 6",
      str(_S.DEFAULTS["inference_steps"]) == "3" and steps_box is not None and "never needs more than 6" in str(
          steps_box.parentItem().property("help") or steps_box.parentItem().parentItem().property("help") or ""))
if steps_box is not None and seed_box is not None and resume is not None:
    sp, dp, rp = (i.mapToScene(QPointF(0, 0)) for i in (steps_box, seed_box, resume))
    check("Resume under Seed, in its column", 0 < rp.y() - dp.y() < 140, f"seed {dp} resume {rp}")

# ---- bug sweep 2026-10-09 (A7): Restore Finished / Load / Save Settings not during a batch
import _fixtures
def v2_item(name):
    found = []
    def walk(it):
        for c in it.childItems():
            if c.objectName() == name:
                found.append(c)
            walk(c)
    walk(win.contentItem())
    return found[0] if found else None
# Restore Finished is in the foot's "..." menu since 2026-12-21: its row there
def v2_item(name):
    acts = v2bar.property("moreActions"); acts = acts.toVariant() if hasattr(acts, "toVariant") else acts
    hit = [a for a in (acts or []) if a.get("name") == name]
    if not hit:
        return None
    class _Row:
        def property(self, k): return hit[0].get(k)
    return _Row()
names = ("v2RestoreFinished",)
# Load / Save V2 Settings moved into Settings > Inpainting, as V1's are (user, 2026-10-11)
v2_menu = {ch.property("text"): ch for ch in menu.findChildren(QObject)
           if ch.property("text") in ("Load V2 Settings...", "Save V2 Settings...")
           and ch.metaObject().indexOfSignal("triggered()") >= 0}
check("Load / Save V2 Settings in Settings, not on the page", len(v2_menu) == 2
      and v2_item("v2LoadSettings") is None and v2_item("v2SaveSettings") is None, str(list(v2_menu)))
check("V2's Restore and the Settings items are live while idle", all(v2_item(n) is not None and v2_item(n).property("enabled")
                                                                     for n in names)
      and all(m.property("enabled") for m in v2_menu.values()))
_fixtures.fake_busy(wan, True); pump(0.2)
check("...and greyed out while V2 runs a batch", not any(v2_item(n).property("enabled") for n in names)
      and not any(m.property("enabled") for m in v2_menu.values()))
fin = tmp / "v2_restore_in"; (fin / "finished").mkdir(parents=True, exist_ok=True)
(fin / "finished" / "clip_640_splatted2.mp4").write_bytes(b"x")
was_in = wan.settings.value("input_folder")
wan._map.insert("input_folder", str(fin)); pump(0.1)
wan.restoreFinished(); pump(0.3)
check("...Restore Finished called anyway moves nothing", (fin / "finished" / "clip_640_splatted2.mp4").exists()
      and not (fin / "clip_640_splatted2.mp4").exists())
cfg = tmp / "v2_load.json"; cfg.write_text('{"tile_num": 7}')
before_tiles = wan.settings.value("tile_num")
wan.loadSettingsFrom(str(cfg)); pump(0.2)
check("...nor does Load Settings change the page", wan.settings.value("tile_num") == before_tiles,
      f"{before_tiles} -> {wan.settings.value('tile_num')}")
_fixtures.fake_busy(wan, False); pump(0.2)
wan._map.insert("input_folder", was_in)

wan.shutdown()
studio_warns = [w for w in warns if "Studio" in w or "qml" in w.lower()]
check("no QML warnings", not studio_warns, "\n    " + "\n    ".join(studio_warns[:12]))
check("config written to temp only", (tmp / "config" / "inpainting_v2.json").exists())
_lj = h0 == (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None); print("last_jobs unchanged:", _lj)
print("FAILS", len(fails), fails, flush=True)
import _fixtures
_fixtures.exit_now(0 if not fails and _lj else 1)
