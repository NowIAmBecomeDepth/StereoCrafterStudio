"""Depth Map's H3 tab (studio/stages/h3) in the real app, offscreen, with a stand-in for the model's process
(_fake_h3.py) and no GPU: the page; a folder run (one model load for it, the maps' values, tag, frame count and rate, a
DepthCrafter map set aside, finished / failed, a fresh process after a failure and a crash); Stop, which ends the process
and its child and leaves nothing behind; a Start with something missing; Rerun with H3; the badge.

    python studio/tests/checks/check_h3.py [--shots DIR]
    python studio/tests/checks/check_h3.py --new        # not set up yet: the tab, the Models row, the licence question
Configs and last_jobs.json redirected.
"""
import glob, hashlib, json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
NEW = "--new" in sys.argv
SHOTS = Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None
rec = REPO / "last_jobs.json"; h0 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
tmp = Path(tempfile.mkdtemp())
os.environ["FAKE_H3_LOG"] = str(tmp / "h3.log")
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
import _fixtures
os.environ.pop("STUDIO_NO_H3", None)
from core import weights_paths
from studio import model_catalog as C
from studio.stages.h3 import h3_env as V, runner as R, upscale as U
gone = ["its set-up"] if NEW else []
V.missing = lambda two_x=True: list(gone)
V.folder = lambda: tmp / "models" / "H3Depth"; V.folder().mkdir(parents=True)
R.python_exe = lambda: sys.executable
R.WORKER = str(Path(__file__).with_name("_fake_h3.py"))
import numpy as np
import psutil
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, qInstallMessageHandler
warns = []
qInstallMessageHandler(lambda t, ctx, m: (warns.append(m), print("QML:", m[:300], flush=True)) if "qml" in m.lower() else None)
from PySide6.QtGui import QGuiApplication
from studio import app as A
from core.vda import output as OUT

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
objs["Shell"].setProperty("uiScale", "1.0"); win.show()
fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {'' if ok else extra}", flush=True)
    if not ok: fails.append(label)
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
def until(cond, sec=60):
    end = time.time() + sec
    while not cond() and time.time() < end: pump(0.05)
    return bool(cond())
def walk(it, name, out):
    for c in it.childItems():
        if c.objectName() == name: out.append(c)
        walk(c, name, out)
    return out
def one(name):
    got = [c for c in walk(win.contentItem(), name, []) if c.isVisible()]
    return got[0] if got else None
def shot(name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True); pump(0.6); win.grabWindow().save(str(SHOTS / f"{name}.png"))
stage = walk(win.contentItem(), "stage", [])[0]
def show(i): QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", i), Q_ARG("QVariant", True)); pump(1.0)
def procs(): return [json.loads(x) for x in open(tmp / "h3.log")] if (tmp / "h3.log").exists() else []
def ff(path, entry):
    return subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries", f"stream={entry}", "-of", "csv=p=0",
                           str(path)], capture_output=True, text=True).stdout.strip()

show(0)
page = stage.property("pages").property(0).toQObject()
names = one("dcEngineSwitch").property("model").toVariant()
if NEW:
    # ---- as a new user has it: nothing set up. The set-up itself is a stand-in (studio/tests/test_h3_env.py has the real steps)
    from PySide6.QtCore import QObject, QPoint, Qt
    from PySide6.QtTest import QTest
    h3, models = objs["H3"], objs["Models"]
    def click(it): QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, it.mapToScene(it.boundingRect().center()).toPoint()); pump(0.8)
    def anywhere(name): return next((o for o in win.findChildren(QObject, name) if o.property("visible")), None) or one(name)
    def overlay(text):
        out = []
        def go(it):
            for ch in it.childItems():
                if ch.isVisible():
                    if ch.property("text") == text: out.append(ch)
                    go(ch)
        go(win.contentItem().parentItem() or win.contentItem()); return out[0] if out else None
    check("Studio starts on DC, H3's tab under it", page.property("engine") == 0 and names == ["DC", "H3", "VDA", "DVD", "Blend"], f"{page.property('engine')} {names}")
    one("dcEngineSwitch").activated.emit(1); pump(1.0); shot("n1_not_set_up")
    toasts = []; h3.toast.connect(lambda *a: toasts.append(a)); h3.start(); pump(0.3)
    check("Start refuses and says why", not h3.property("busy") and bool(toasts) and "set up" in toasts[-1][2], str(toasts))
    asked = []
    def fake(progress, stop, procs=None, wait=None, check=True):
        asked.append(1); progress(0.4, "MiniMax H3: 10.5 GB of 27.5 GB"); time.sleep(1.5)
        if stop.is_set(): raise C.Stopped()
        gone.clear(); weights_paths.refresh()
    V.setup = fake
    click(one("h3SetUp")); until(lambda: overlay("H3Depth (MiniMax H3)") is not None, 15); pump(1.0)
    row = next((r for r in models.property("rows") if r["key"] == "h3"), None)
    check("Set Up H3 opens the Models window at its row", row is not None and row["state"] == "missing" and row["size"] == "27.5 GB" and overlay("H3Depth (MiniMax H3)") is not None, str(row))
    shot("n2_models")
    btn = lambda: next(iter([o for o in walk(win.contentItem().parentItem() or win.contentItem(), "modelsDownload_h3", []) if o.isVisible()]), None)
    check("without a yes to the licence nothing starts", "licence" in models.start("h3") and not asked)
    until(btn, 10); click(btn()); until(lambda: overlay("I Agree, Set Up H3") is not None, 10); pump(0.4); shot("n3_licence")
    check("its button asks first", overlay("I Agree, Set Up H3") is not None and overlay("Read the Licence") is not None and overlay("Get Permission") is not None and not asked)
    check("it says who made H3Depth, with his Ko-fi", overlay("Support Rowan on Ko-fi") is not None)
    tick = lambda: next(o for o in walk(win.contentItem().parentItem() or win.contentItem(), "promptTick", []) if o.isVisible())
    click(overlay("I Agree, Set Up H3")); pump(0.3)
    check("agreeing waits for the tick", not asked and models._agreed() == [] and overlay("I Agree, Set Up H3") is not None)
    click(tick()); pump(0.5); shot("n3_licence_ticked")
    click(overlay("Cancel")); check("Cancel starts nothing, and it asks again", not asked and models._agreed() == [])
    click(btn()); until(lambda: overlay("I Agree, Set Up H3") is not None, 10); pump(0.4)
    check("the tick is off again the next time", not tick().property("checked"))
    click(tick()); pump(0.3); click(overlay("I Agree, Set Up H3")); check("a yes starts it", until(lambda: asked, 5) and models._agreed() == ["h3"]); shot("n4_installing")
    check("then the tab is ready", until(lambda: h3.property("weightsInstalled"), 10) and until(lambda: not models.property("download")["key"], 10))
    pump(0.5); check("the page didn't jump", page.property("engine") == 4 and one("h3Missing") is None); shot("n5_ready")
else:
    h3 = objs["H3"]; st = h3.property("settings"); toasts = []
    h3.toast.connect(lambda *a: toasts.append(a))
    def run():
        h3.start(); ok = until(lambda: h3.property("busy"), 10); until(lambda: not h3.property("busy"), 90); pump(0.3); return ok
    check("Studio starts on H3, its page up", page.property("engine") == 4 and one("h3Content") is not None)
    sheen = one("h3Sheen")
    check("the gold sheen is on H3's name", sheen is not None and sheen.property("label").property("text") == "H3" and until(lambda: sheen.property("sweep") > 0.4, 6))
    if SHOTS:
        for k in range(3):
            until(lambda: 0.35 < sheen.property("sweep") < 0.65, 6); win.grabWindow().save(str(SHOTS / f"0_sheen{k}.png")); pump(0.9)
    clips, out = tmp / "clips", tmp / "maps"
    clips.mkdir(); out.mkdir()
    def clip(name, n=30):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x160:rate=24000/1001", "-frames:v",
                        str(n), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clips / name)], check=True)
    for c in ("a.mp4", "bad.mp4", "c.mp4", "crash.mp4", "e.mp4"): clip(c)
    check("H3 is right under DC", names == ["DC", "H3", "VDA", "DVD", "Blend"], str(names))
    rail = one("dcEngineSwitch")
    for tab, eng in enumerate((0, 4, 1, 2, 3)):
        rail.activated.emit(tab); pump(0.5)
        check(f"the {names[tab]} tab opens its own page", page.property("engine") == eng and rail.property("currentIndex") == tab)
    rail.activated.emit(1); pump(1.2)
    check("its page shows, with the shared Input Source", one("h3Content") is not None and one("sharedInputSource") is not None)
    from PySide6.QtCore import QObject, QPoint, QUrl, Qt, Slot
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtTest import QTest
    class Links(QObject):
        got = []
        @Slot(QUrl)
        def open(self, u): self.got.append(u.toString())
    links = Links(); QDesktopServices.setUrlHandler("https", links, "open")      # no browser opens here
    link = one("pageCreditLink"); at = link.mapToScene(link.boundingRect().center()).toPoint() if link else QPoint()
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, at); pump(0.3)
    check("the credit's link opens his Ko-fi", links.got == ["https://ko-fi.com/rowan3d"], f"{link} {links.got}")
    check("...bottom right, on H3 only", at.x() > win.width() * 0.8 and at.y() > win.height() - 40, str(at))
    rail.activated.emit(0); pump(0.4); check("...not on DC", one("pageCredit") is None); rail.activated.emit(1); pump(0.8)
    check("the page fits the window", win.width() >= page.property("requiredWidth"), f"{win.width()} {page.property('requiredWidth')}")
    QMetaObject.invokeMethod(page, "sharePath", Q_ARG("QVariant", "input_dir_or_file_var"), Q_ARG("QVariant", str(clips)))
    QMetaObject.invokeMethod(page, "sharePath", Q_ARG("QVariant", "output_dir"), Q_ARG("QVariant", str(out))); pump(0.5)
    check("the shared folders are H3's and DVD's alike", st.value("input_dir_or_file_var") == str(clips)
          == objs["DVD"].property("settings").value("input_dir_or_file_var"))
    st.setProperty("long_side", "1000"); st.setProperty("window", "130"); pump(0.2)
    check("typed values snap (1000 -> 992, 130 -> 124)", (st.value("long_side"), st.value("window")) == (992, 124),
          f"{st.value('long_side')} {st.value('window')}")
    st.setProperty("long_side", 1280)
    until(lambda: len(h3.property("jobClips").property("clips")) == 5, 10); shot("1_idle")

    # ---- the time estimate while no job runs (2026-12-24) ----
    from studio.stages.h3 import eta as E0, settings as HS0
    lst = lambda v: v.toVariant() if hasattr(v, "toVariant") else v
    foot = lambda n: one(n).property("text") if one(n) else None
    est = page.findChild(QObject, "h3Estimate") or win.findChild(QObject, "h3Estimate")
    check("the list's time shows, no VRAM", until(lambda: (foot("estTime") or "").endswith("for all 5 clips"), 10) and "min" in foot("estTime")
          and foot("estTitle") == "Time estimate (rough)" and one("estFit") is None and one("footVramDial") is None, f"{foot('estTitle')} | {foot('estTime')}")
    qrows = one("h3JobQueue"); qrows.setProperty("pickedPath", lst(qrows.property("paths"))[0]); pump(0.4)
    check("a clicked clip shows its own", "a.mp4" in foot("estTime") or " for a" in foot("estTime"), foot("estTime")); shot("1b_clicked")
    one_x = est.property("listSeconds"); st.setProperty("two_x", True); pump(0.3); shot("1c_two_x")
    check("2x Upscale adds its own pass", est.property("listSeconds") > one_x and [p["name"] for p in lst(est.property("parts"))] == ["Depth", "2x", "Finish"])
    st.setProperty("two_x", False); qrows.setProperty("pickedPath", ""); pump(0.3)
    real = E0.price(HS0.snapshot({}), ["1920x800"], [240], [False], -1, {"1280x544|Auto": 0.88})
    check("a size timed before isn't rough, and is near its real 316 s", not real["rough"] and abs(real["seconds"] - 330) < 40, str(real))
    # DepthCrafter's layout (2026-12-24): the same settings, no drawer (user)
    card = one("h3Parameters")
    def keys(it, out):
        for c in it.childItems():
            k, s_ = c.property("key"), c.property("store")
            if isinstance(k, str) and k and s_ is not None: out.append(k)
            else: keys(c, out)
        return out
    want = sorted(k for k in HS0.DEFAULTS if k not in ("input_dir_or_file_var", "output_dir"))
    check("every setting is on the card, once", sorted(keys(card, [])) == want, f"{sorted(keys(card, []))} {want}")
    need = page.property("requiredHeight"); y = lambda n: one(n).mapToScene(QPoint(0, 0)).y()
    check("no Depth Range drawer; Normalise under Output Format and Suffix, over the switches", one("h3RangeDrawer") is None
          and y("h3OutputFormat") < y("h3Normalise") < y("h3Spark"))
    st.setProperty("normalise_mode", "EMA"); pump(0.3); shot("2_ema")
    check("EMA's boxes show under it, the window no taller", one("h3Decay") is not None and y("h3Normalise") < y("h3Decay") < y("h3Spark")
          and page.property("requiredHeight") == need, f"{page.property('requiredHeight')} {need}")
    in_card = lambda i: i.mapToItem(card, QPoint(0, 0)).x() + i.width() <= card.width() - 10
    check("nothing runs past the card's edge", all(in_card(one(n)) for n in ("h3TwoX", "h3Buffer", "h3OutputFormat", "h3Sizes")))
    st.setProperty("normalise_mode", "Whole clip"); pump(0.2); check("...EMA's boxes only on EMA", one("h3Decay") is None)
    gone.append("minimax_h3_ref2va_pruned_int8_convrot.safetensors"); weights_paths.refresh(); pump(0.3); shot("3_missing"); toasts.clear(); h3.start(); pump(0.3)
    check("something missing: the page says so, and Start refuses", one("h3Missing") is not None and not h3.property("busy")
          and bool(toasts) and "set up" in toasts[-1][2], str(toasts))
    gone.clear(); weights_paths.refresh(); pump(0.3)

    # ---- a folder ----
    shutil.copy(clips / "a.mp4", out / "a_depth.mp4")          # as a DepthCrafter map: no tag
    toasts.clear()
    check("Start runs", run())
    log = [p for p in procs() if "start" in p]
    check("the model loads once, and again only after the failure and the crash", len(log) == 3, str(log))
    check("...with the settings", log and " ".join(log[0]["start"]) == "--serve --long-side 1280 --window 124 --context 12 "
          "--handover 5 --packing auto --sensitivity 1.0", str(log[:1]))
    check("a, c and e have maps; bad and crash don't", sorted(p.name for p in out.glob("*.mp4")) == ["a_depth.mp4", "c_depth.mp4", "e_depth.mp4"],
          str(os.listdir(out)))
    check("tagged H3's, the old map set aside", OUT.kind_of(str(out / "a_depth.mp4")) == "h3" and (out / "DepthCrafter" / "a_depth.mp4").is_file())
    m = out / "c_depth.mp4"
    check("30 frames at 24000/1001, 10-bit, 128x64", ff(m, "width,height,pix_fmt,r_frame_rate,nb_read_frames") == "128,64,yuv420p10le,24000/1001,30",
          ff(m, "width,height,pix_fmt,r_frame_rate,nb_read_frames"))
    y = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(m), "-f", "rawvideo", "-pix_fmt", "yuv420p10le", "-"],
                                     capture_output=True).stdout, "<u2").reshape(30, -1)[:, :128 * 64].reshape(30, 64, 128).astype(float)
    want = np.stack([64 + 876 * np.linspace(0, 1, 128) * (k + 1) / 30 for k in range(30)])[:, None, :]
    check("every frame's depth is the worker's, near = bright, within a code", np.abs(y - want).max() <= 1.0, str(np.abs(y - want).max()))
    check("done clips in finished/, the others in failed/", sorted(os.listdir(clips / "finished")) == ["a.mp4", "c.mp4", "e.mp4"]
          and sorted(os.listdir(clips / "failed")) == ["bad.mp4", "crash.mp4"])
    check("nothing left beside the maps", not glob.glob(str(out / ".*")), str(glob.glob(str(out / ".*"))))
    print("     toast:", toasts[-1:], flush=True)
    check("no process left", not any(psutil.pid_exists(p["pid"]) for p in log))
    fx = {}
    from studio import clip_queue as Q
    check("Splatting's list: the H3 badge", [r[13] for r in Q.splat_fx({"input_depth_maps": str(out)}, [str(m)], fx)] == [True])
    check("the handoff is DepthCrafter's, made by H3", (json.load(open(jh._RECORD_PATH)).get("depthcrafter") or {}).get("_origin") == "h3")

    # ---- 2x Upscale on its own (upscale.py; user, 2026-12-23) ----
    kept = ss.load("h3_eta")
    qu = h3.property("jobClips"); names_ = lambda: list(qu.property("clips"))
    until(lambda: len(names_()) == 3, 10); pump(1.0)
    check("the clips just done stay listed: green, each with a 2x icon", names_() == ["a.mp4", "c.mp4", "e.mp4"]
          and list(qu.property("clipUpscale")) == [True] * 3 == list(qu.property("clipMade")) and
          len([b for b in walk(win.contentItem(), "jobQueueUpscale", []) if b.isVisible()]) == 3,
          f"{names_()} {list(qu.property('clipUpscale'))} {list(qu.property('clipMade'))}")
    shot("3b_2x_icons")
    row = [r for r in walk(win.contentItem(), "jobQueueRow", []) if r.isVisible() and r.property("modelData") == "c.mp4"][0]
    QTest.mouseClick(win, Qt.RightButton, Qt.NoModifier, row.mapToScene(QPoint(150, 12)).toPoint()); pump(0.6)
    from PySide6.QtCore import QObject as QO
    item = [m for m in win.findChildren(QO, "jobQueueAction_up2x")]
    check("right-click offers it", len(item) == 1 and item[0].property("text") == "Upscale Map to 2x" and item[0].property("enabled"),
          str([m.property("text") for m in item]))
    shot("3c_menu"); QTest.keyClick(win, Qt.Key_Escape); pump(0.3)
    def ycodes(p, w, h):
        return np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-f", "rawvideo", "-pix_fmt", "yuv420p10le", "-"],
            capture_output=True).stdout, "<u2").reshape(-1, w * h * 3 // 2)[:, :w * h].reshape(-1, h, w)
    before, mt = ycodes(m, 128, 64), os.stat(out / "a_depth.mp4").st_mtime_ns
    os.environ["FAKE_H3_HANG"] = "1"
    old = m.read_bytes(); h3.upscale([str(clips / "finished" / "c.mp4")]); until(lambda: h3.property("framesPhase") == "2x", 30); pump(0.4); shot("3d_2x_running")
    h3.stop(); until(lambda: not h3.property("busy"), 20); pump(0.6)
    check("Stop leaves the old map as it was, nothing beside it", m.read_bytes() == old and not glob.glob(str(out / ".*")))
    os.environ.pop("FAKE_H3_HANG"); toasts.clear(); until(lambda: len(names_()) == 3, 10); pump(0.8)
    b = [b for b in walk(win.contentItem(), "jobQueueUpscale", []) if b.isVisible()]
    b = sorted(b, key=lambda i: i.mapToScene(QPoint(0, 0)).y())[1]
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, b.mapToScene(b.boundingRect().center()).toPoint())
    check("the icon starts it", until(lambda: h3.property("busy"), 5)); until(lambda: not h3.property("busy"), 60); pump(1.2)
    print("     toast:", toasts[-1:], flush=True)
    check("only the 2x step was asked for", procs()[-1]["start"] == ["--serve", "--upscale"], str(procs()[-1]))
    after = ycodes(m, 256, 128)
    check("the map is 2x, in the old one's place, its frames, rate and depth kept", ff(m, "width,height,pix_fmt,r_frame_rate,nb_read_frames")
          == "256,128,yuv420p10le,24000/1001,30" and np.abs(after[:, ::2, ::2].astype(int) - before).max() <= 1)
    check("...still H3's, and known as 2x", OUT.kind_of(str(m)) == "h3" and U.scale_of(str(m)) == 2)
    check("its row stays green without the icon; the others keep theirs", names_() == ["a.mp4", "c.mp4", "e.mp4"]
          and list(qu.property("clipUpscale")) == [True, False, True] and list(qu.property("clipMade")) == [True] * 3,
          f"{names_()} {list(qu.property('clipUpscale'))}")
    check("the other maps, the clips and the folder untouched", os.stat(out / "a_depth.mp4").st_mtime_ns == mt
          and sorted(os.listdir(clips / "finished")) == ["a.mp4", "c.mp4", "e.mp4"] and not glob.glob(str(out / ".*")))
    shot("3e_after")
    h3.upscale([str(clips / "finished" / n) for n in ("a.mp4", "e.mp4")]); pump(0.5); until(lambda: not h3.property("busy"), 60); pump(1.0)
    check("two at once; then nothing is left to upscale", ff(out / "a_depth.mp4", "width") == ff(out / "e_depth.mp4", "width") == "256"
          and True not in list(qu.property("clipUpscale")), str(list(qu.property("clipUpscale"))))
    check("the finished clips' own Splatting handoff is unchanged", (json.load(open(jh._RECORD_PATH)).get("depthcrafter") or {}).get("source") == str(clips))
    kept2 = ss.load("h3_eta"); check("the 2x step's speed is kept", "2x" in kept2, str(kept2))
    h3.queue._session.clear(); h3.queue._last.clear(); h3.queue.rescan(); pump(1.0)
    check("a new session's list is as before", names_() == [], str(names_()))
    h3.queue.setShowFinished(True); pump(1.2)
    check("Show Finished lists them", names_() == ["a.mp4", "c.mp4", "e.mp4"], str(names_())); h3.queue.setShowFinished(False); pump(0.8)

    # ---- the time left (eta.py), on the run of 2026-12-22 this PC timed ----
    from studio.stages.h3 import eta as E, settings as HS
    now = [0.0]
    e = E.Eta(HS.snapshot({}), [(240, 1920, 800), (39, 1920, 800)], {}, lambda: now[0])
    check("nothing to say before a clip starts", e.left() == (-1.0, -1.0))
    e.clip(0, 240, 1920, 800); off = []
    for at, ev in ((0, (0, 0, 0)), (134.6, (1, 102, 134.6)), (252.1, (2, 187, 252.1))):
        now[0] = at; e.window(*ev); off.append(round(e.left()[0] - (316.3 - at)))
    check(f"the clip's time left, off by {off} s of 316", all(abs(x) < 40 for x in off))
    check("the batch's is the clip's and the next one's (44 to 50 s)", 40 < e.left()[1] - e.left()[0] < 55, str(e.left()))
    check("each clip's speed is kept", "1280x640|Auto" in kept, str(kept))

    # ---- Stop ----
    clip("slow.mp4"); clip("t.mp4"); h3.queue.rescan(); until(lambda: len(h3.queue.property("clipPaths")) == 2 and all(h3.queue.property("clipFrames")), 10)
    h3.start(); until(lambda: any("kid" in p for p in procs()), 30); pump(0.3); shot("4_running")
    text = lambda n: one(n).property("text") if one(n) else None
    print("     ", text("jobEtaText"), "|", text("batchEtaHeader"), flush=True)
    check("the clip's and the batch's ETA show", (text("jobEtaText") or "").startswith("Clip ETA") and (text("batchEtaHeader") or "").startswith("Batch")
          and "min" in text("jobEtaText") and "min" in text("batchEtaHeader"))
    check("...still while a job runs", not sheen.property("playing") and sheen.property("sweep") == 0)
    told = h3.property("clipEta"), h3.property("batchEta")
    h3._on_eta(-1.0, -1.0); pump(0.3); shot("4b_calculating")
    check("not known yet: calculating", (text("jobEtaText"), text("batchEtaHeader")) == ("Clip ETA calculating\u2026", "Batch calculating\u2026"),
          f"{text('jobEtaText')} {text('batchEtaHeader')}")
    h3._on_eta(*told)
    check("H3 is Main's running stage", (win.property("runningStage").toVariant() or {}).get("name") == "H3")
    pids = [procs()[-2]["pid"], procs()[-1]["kid"]]
    t = time.time(); h3.stop(); until(lambda: not h3.property("busy"), 20)
    check(f"Stop ends it ({time.time() - t:.1f} s), its child too", not h3.property("busy") and not any(psutil.pid_exists(p) for p in pids))
    check("...no map, no part file, the clip where it was", not (out / "slow_depth.mp4").exists() and not glob.glob(str(out / ".*"))
          and (clips / "slow.mp4").is_file(), str(os.listdir(out)))
    shot("5_stopped"); os.remove(clips / "slow.mp4"); os.remove(clips / "t.mp4")

    # ---- 2x, Max Frames, Rerun with H3 ----
    check("Spark-Attn is off until switched on, and never asked for before", st.value("spark_attn") is False and one("h3Spark") is not None
          and not any("--spark-attn" in p["start"] for p in procs() if "start" in p))
    clip("f.mp4"); st.setProperty("two_x", True); st.setProperty("spark_attn", True); st.setProperty("process_length", 7); run()
    check("2x asks for the 2x head; Max Frames 7 gives 7", "--two-x" in [p for p in procs() if "start" in p][-1]["start"]
          and ff(out / "f_depth.mp4", "nb_read_frames") == "7", ff(out / "f_depth.mp4", "nb_read_frames"))
    from studio import settings_store as SS
    check("Spark-Attn asks for it, and its speed is learned apart", "--spark-attn" in [p for p in procs() if "start" in p][-1]["start"]
          and any(k.endswith(" spark") for k in SS.load("h3_eta")), str(SS.load("h3_eta")))
    shot("5b_switches"); st.setProperty("spark_attn", False)
    sp = objs["Splatting"]
    clip("g.mp4"); shutil.copy(clips / "g.mp4", out / "g_depth.mp4")
    for k, v in {"input_source_clips": str(clips), "input_depth_maps": str(out), "multi_map": False}.items(): sp._set(k, v)
    show(1); sp.preview.queue.rescan(); shot("6_splatting")
    sp.preview.queue.sendBack("h3", [str(clips / "g.mp4")], h3)
    check("Rerun with H3 loads the clip", until(lambda: os.path.normpath(st.value("input_dir_or_file_var")) == str(clips / "g.mp4"), 20),
          st.value("input_dir_or_file_var"))
check("no QML warnings", not warns, str(warns[:4]))
check("the real last_jobs.json untouched", h0 == (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None))
print("PASS" if not fails else f"FAIL ({len(fails)}) {fails}", flush=True)
shutil.rmtree(tmp, ignore_errors=True)
_fixtures.exit_now(1 if fails else 0)
