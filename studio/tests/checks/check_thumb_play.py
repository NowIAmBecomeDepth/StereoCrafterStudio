"""Each clip list's Play on the still (user, 2026-11-30: "add the play button to the different clip lists
depending on the stage and job done"): before a clip's job it plays the stage's input, after it the stage's
own result -- DepthCrafter the source then its depth map, Splatting the depth map then its Lo-Res splat,
Inpainting the Lo-Res splat then its own inpaint (V1 / V2 never each other's), Merging the inpainted clip
then its merge. Part 1: ClipQueue.thumbPlay for every kind, over TEMP copies of the small and merge
fixtures. Part 2: the real app offscreen -- every list shows it, and on DepthCrafter's and Splatting's
lists a hover's tip and a click switch from the input to the result once that is there (the PC's player
stood in for). The right-click Play items are checked unchanged. Configs and last_jobs.json redirected."""
import os, sys, tempfile, hashlib, time, shutil
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")     # nothing here needs the GPU
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
import _fixtures
FIX = tmp / "fx"; _fixtures.copy("small", FIX)
MFX = tmp / "mfx"; _fixtures.copy("merge", MFX)
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, QObject, Q_ARG, QPoint, QPointF, Qt, qInstallMessageHandler
from PySide6.QtTest import QTest
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if (".qml" in m or "qml" in m.lower()) else None)
from PySide6.QtGui import QGuiApplication

fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok: fails.append(label)
n = lambda p: os.path.normcase(os.path.normpath(str(p))) if p else ""

qapp = QGuiApplication(sys.argv)

# ================= Part 1: ClipQueue.thumbPlay, every kind =================
from studio.clip_queue import ClipQueue
SRC, DEPTH = FIX / "src" / "clipA.mp4", FIX / "depth" / "clipA_depth.mp4"
SPLAT = MFX / "mask" / "mA_320_splatted2.mp4"
INP = MFX / "inpainted" / "mA_320_inpainted_right_eye.mp4"
def q(kind, values):
    return ClipQueue(kind, lambda: dict(values))
def tp(queue, path):
    p = queue.thumbPlay(str(path))
    return n(p["input"]), n(p["result"]), bool(p["done"])

# DepthCrafter (DVD and VDA list the same way): source clip, then its depth map
dc_out = tmp / "p1_dc"; dc_out.mkdir()
dq = q("depthcrafter", {"output_dir": str(dc_out)})
check("DepthCrafter, before: the source clip, nothing done", tp(dq, SRC) == (n(SRC), "", False), str(tp(dq, SRC)))
shutil.copy(DEPTH, dc_out / "clipA_depth.mp4")
check("...after: its depth map", tp(dq, SRC) == (n(SRC), n(dc_out / "clipA_depth.mp4"), True), str(tp(dq, SRC)))
same = q("depthcrafter", {"output_dir": str(FIX / "src")})       # output = the source folder: never the clip itself
check("...output folder = the source's: the source clip is never its own result", tp(same, SRC)[2] is False, str(tp(same, SRC)))
vq = q("depthcrafter", {"output_dir": str(dc_out), "output_suffix": "_vda"})
shutil.copy(DEPTH, dc_out / "clipA_vda.mp4")
check("...a DVD / VDA suffix of its own: that file", tp(vq, SRC)[1] == n(dc_out / "clipA_vda.mp4"), str(tp(vq, SRC)))

# Splatting: the depth map, then the Lo-Res splat
sp_out = tmp / "p1_sp"; (sp_out / "lowres").mkdir(parents=True); (sp_out / "hires").mkdir()
sq = q("splatting", {"output_splatted": str(sp_out)})
sq._paths, sq._depths = [str(SRC)], [str(DEPTH)]
check("Splatting, before: the depth map", tp(sq, SRC) == (n(DEPTH), "", False), str(tp(sq, SRC)))
sq._depths = [str(tmp / "clipA_depth.npz")]
check("...a depth map that isn't a video: the source clip instead", tp(sq, SRC)[0] == n(SRC), str(tp(sq, SRC)))
sq._depths = [str(DEPTH)]
shutil.copy(SPLAT, sp_out / "hires" / "clipA_1280_splatted2.mp4")
check("...only a Hi-Res splat: that", tp(sq, SRC)[1] == n(sp_out / "hires" / "clipA_1280_splatted2.mp4"), str(tp(sq, SRC)))
shutil.copy(SPLAT, sp_out / "lowres" / "clipA_640_splatted2.mp4")
check("...after: the Lo-Res splat", tp(sq, SRC) == (n(DEPTH), n(sp_out / "lowres" / "clipA_640_splatted2.mp4"), True),
      str(tp(sq, SRC)))

# Inpainting V1 and V2: the Lo-Res splat, then each its own inpaint
ip_out = tmp / "p1_ip"; ip_out.mkdir()
v1 = q("inpainting", {"output_folder": str(ip_out)}); v2 = q("inpainting_v2", {"output_folder": str(ip_out)})
check("Inpainting, before: the Lo-Res splat", tp(v1, SPLAT) == (n(SPLAT), "", False) and tp(v2, SPLAT) == (n(SPLAT), "", False))
shutil.copy(INP, ip_out / "mA_320_inpainted_right_eye.v2.mp4")
check("...V2's inpaint made: V2 plays it, V1 still its splat",
      tp(v2, SPLAT)[1] == n(ip_out / "mA_320_inpainted_right_eye.v2.mp4") and tp(v1, SPLAT) == (n(SPLAT), "", False),
      f"{tp(v2, SPLAT)} {tp(v1, SPLAT)}")
shutil.copy(INP, ip_out / "mA_320_inpainted_right_eye.mp4")
check("...V1's made too: V1 plays its own, V2 still its own",
      tp(v1, SPLAT)[1] == n(ip_out / "mA_320_inpainted_right_eye.mp4")
      and tp(v2, SPLAT)[1] == n(ip_out / "mA_320_inpainted_right_eye.v2.mp4"))
check("...thumbPlayPath (V2's older call) gives the result", n(v2.thumbPlayPath(str(SPLAT))) == n(ip_out / "mA_320_inpainted_right_eye.v2.mp4"))

# Merging: the inpainted clip, then its merge
mg_out = tmp / "p1_mg"; mg_out.mkdir()
mq = q("merging", {"output_folder": str(mg_out)})
check("Merging, before: the inpainted clip", tp(mq, INP) == (n(INP), "", False), str(tp(mq, INP)))
shutil.copy(INP, mg_out / "mB_320_merged_half_sbs.mp4")               # another clip's merge: not this one's
check("...another clip's merge isn't taken", tp(mq, INP)[2] is False)
shutil.copy(INP, mg_out / "mA_320_merged_half_sbs.mp4")
check("...after: its merge", tp(mq, INP) == (n(INP), n(mg_out / "mA_320_merged_half_sbs.mp4"), True), str(tp(mq, INP)))
check("an empty row: nothing", ClipQueue("merging", lambda: {}).thumbPlay("") == {"input": "", "result": "", "done": False})

# ================= Part 2: the real app =================
from studio import app as A
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
objs["Shell"].setProperty("uiScale", "1.0")
win.show()
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
def until(cond, sec=60):
    end = time.time() + sec
    while not cond() and time.time() < end:
        pump(0.05)
    return cond()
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
names = lambda q: [str(x) for x in (q.property("src").property("clips") or [])]
def row_of(q, name):
    lst = one(q, "jobQueueList")
    i = [k for k, x in enumerate(names(q)) if name in x][0]
    QMetaObject.invokeMethod(lst, "positionViewAtIndex", Q_ARG(int, i), Q_ARG(int, 2)); pump(0.3)
    return [r for r in find_all(q, lambda c: c.objectName() == "jobQueueRow")
            if r.isVisible() and name in str(r.property("modelData"))][0]
played = []
os.startfile = lambda p, *a, **k: played.append(n(p))
def hover_play(q, name):
    """Hover the row's still: (its tip's file, plays the result?); then click it: what opened."""
    tpa = one(row_of(q, name), "jobQueueThumbPlay")
    if tpa is None:
        return None, None, None
    QTest.mouseMove(win, centre(tpa)); pump(0.5)
    path, res = n(tpa.property("playPath")), bool(tpa.property("playsResult"))
    del played[:]
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, centre(tpa)); pump(0.5)
    QTest.mouseMove(win, QPoint(5, 5)); pump(0.3)
    return path, res, (played[-1] if played else None)
def right_click_plays(q, name):
    m = [o for o in q.findChildren(QObject) if o.objectName() == "jobQueueRowMenu"][0]
    end = time.time() + 12
    while True:
        QTest.mouseClick(win, Qt.RightButton, Qt.NoModifier, centre(row_of(q, name))); pump(0.5)
        if m.property("opened") or time.time() > end:
            break
        pump(1.0)
    texts = [str(o.property("text")) for o in m.findChildren(QObject) if o.objectName() == "jobQueuePlay"]
    QMetaObject.invokeMethod(m, "close"); pump(0.3)
    return texts
stage = find_all(win.contentItem(), lambda c: c.objectName() == "stage")[0]
def show(i):
    QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", i), Q_ARG("QVariant", True)); pump(1.0)
win.setProperty("userSized", True); win.setWidth(1215); win.setHeight(1100); pump(0.5)

# every page's list: the still plays (each page shown once, so a lazily made list is there)
for i in range(4):
    show(i)
lists = find_all(win.contentItem(), lambda c: c.metaObject().className().startswith("JobQueue"))
check("every clip list's still plays, with a before and an after tip",
      len(lists) >= 5 and all(c.property("thumbPlays") and c.property("thumbPlayDoneLabel") for c in lists),
      str([(c.objectName(), c.property("thumbPlays")) for c in lists]))

# ---- DepthCrafter: the source, then the depth map
dc = objs["DepthCrafter"]; dst = dc.property("settings")
show(0)
page = stage.property("pages").property(0).toQObject()
for k, v in {"input_dir_or_file_var": str(FIX / "src"), "output_dir": str(tmp / "dc_out"),
             "process_as_segments_var": False}.items():
    dst.setProperty(k, v)
dc.save()
dqq = one(page, "dcJobQueue")
check("DepthCrafter: its list shows the clips", dqq is not None and until(lambda: names(dqq) == ["clipA.mp4", "clipB.mp4"], 20),
      str(names(dqq)) if dqq else "no list")
path, res, opened = hover_play(dqq, "clipA")
check("...before the job: the still plays the source clip", path == n(SRC) and not res and opened == n(SRC), f"{path} {res} {opened}")
(tmp / "dc_out").mkdir(exist_ok=True)
shutil.copy(DEPTH, tmp / "dc_out" / "clipA_depth.mp4")
path, res, opened = hover_play(dqq, "clipA")
check("...its depth map made: the still plays that, its tip saying so",
      path == n(tmp / "dc_out" / "clipA_depth.mp4") and res and opened == path, f"{path} {res} {opened}")
check("...right-click: Play Source Clip, unchanged", right_click_plays(dqq, "clipA") == ["Play Source Clip"])

# ---- Splatting: the depth map, then the Lo-Res splat
sp = objs["Splatting"]; pv = sp.preview
show(1)
for k, v in {"input_source_clips": str(FIX / "src").replace("\\", "/"), "input_depth_maps": str(FIX / "depth").replace("\\", "/"),
             "output_splatted": str(FIX / "out").replace("\\", "/"), "auto_save_sidecar": False}.items():
    sp._set(k, v)
pv.property("jobClips").rescan()
sqq = find_all(win.contentItem(), lambda c: c.objectName() == "splatJobQueue")[0]
check("Splatting: its list shows the clips", until(lambda: "clipA.mp4" in names(sqq), 20), str(names(sqq)))
path, res, opened = hover_play(sqq, "clipA")
check("...before the job: the still plays the depth map", path == n(DEPTH) and not res and opened == n(DEPTH), f"{path} {res} {opened}")
(FIX / "out" / "lowres").mkdir(parents=True, exist_ok=True)
shutil.copy(SPLAT, FIX / "out" / "lowres" / "clipA_640_splatted2.mp4")
path, res, opened = hover_play(sqq, "clipA")
check("...its Lo-Res splat made: the still plays that",
      path == n(FIX / "out" / "lowres" / "clipA_640_splatted2.mp4") and res and opened == path, f"{path} {res} {opened}")
check("...right-click: Play Source Clip and Play Depth Map, unchanged",
      right_click_plays(sqq, "clipA") == ["Play Source Clip", "Play Depth Map"])

check("no QML warnings", not warns, str(warns[:3]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
check("the real last_jobs.json untouched", h0 == h1)
print("PASS" if not fails else f"FAIL ({len(fails)})", fails)
_fixtures.exit_now(0 if not fails and h0 == h1 else 1)
