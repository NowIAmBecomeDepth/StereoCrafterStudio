"""The next stage queued behind the one running, and Run Through to Merging (user, 2026-12-24; studio/stage_queue.py),
in the real app, offscreen: a made-up project with chapters. DepthCrafter, Splatting and Inpainting are stand-ins (their
busy flags, their files, their verdicts); the Start buttons, chapters, clip lists and the Merging are real.

    python studio/tests/checks/check_stage_queue.py [--shots DIR]
"""
import os, sys, tempfile, hashlib, time, shutil
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
rec = REPO / "last_jobs.json"; h0 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
import _fixtures
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, QPoint, QPointF, Qt, qInstallMessageHandler
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if "qml" in m.lower() else None)
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from studio import app as A
from studio.outcome import Outcome, verdict

SHOTS = Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None
fx = _fixtures.copy("merge", tmp / "fx")
P = tmp / "Movie"
for st in ("Source Clips", "DepthMaps", "Splats", "Inpainted", "Merged"):
    for ch in ("Chapter 1 - One", "Chapter 2 - Two", "Chapter 3 - Three"):
        (P / f"MV {st}" / ch).mkdir(parents=True)
def d(stage, n):
    return next((P / f"MV {stage}").glob(f"Chapter {n} *"))
def fill(n, names=("mA", "mB")):
    for c in names:
        shutil.copy(fx / "orig" / ("mA.mp4" if c != "mB" else "mB.mp4"), d("Source Clips", n) / f"{c}.mp4")
fill(1, ("mA", "mB", "bad")); fill(2); fill(3)

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
objs["Shell"].setProperty("uiScale", "1.0")
win.show()
fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra if not ok else ''}", flush=True)
    if not ok: fails.append(label)
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
def until(cond, sec=30):
    end = time.time() + sec
    while not cond() and time.time() < end: pump(0.05)
    return bool(cond())
def find(it, pred):
    for c in it.childItems():
        if pred(c): return c
        r = find(c, pred)
        if r is not None: return r
def click(item):
    QTest.mouseMove(win, QPoint(5, 5)); pump(0.15)
    c = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, c); pump(0.2)
shell, sp, dc, ip, wan, mg, Q = (objs[k] for k in ("Shell", "Splatting", "DepthCrafter", "Inpainting", "InpaintingV2",
                                                    "Merging", "StageQueue"))
pump(0.6)
stage = find(win.contentItem(), lambda c: c.objectName() == "stage")
def show(i):
    QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", i), Q_ARG("QVariant", True)); pump(1.0)
    return stage.property("pages").property(i).toQObject()
def btn(page, name):
    return find(page, lambda c: c.objectName() == name)
def shot(name):
    if SHOTS: SHOTS.mkdir(parents=True, exist_ok=True); win.grabWindow().save(str(SHOTS / f"{name}.png"))
notes = []
Q.toast.connect(lambda k, t, x: notes.append((k, t, x)))
mg.toast.connect(lambda k, t, x: notes.append((k, t, x)))
pages = {i: show(i) for i in (0, 1, 2, 3)}
starts = {1: "spStart", 2: "ipStart", 3: "mgStart"}
def text(i, name=None): return btn(pages[i], name or starts[i]).property("text")

# ---- the stand-ins: busy, files, verdict ----
runs = []
from studio.stage_queue import note_clips, waiting_clips
def dc_busy(on, clips=None):
    if on: note_clips(dc, clips if clips is not None else sorted(str(p) for p in Path(dc._map.value("input_dir_or_file_var")).glob("*.mp4")))
    dc._task = "batch" if on else ""; dc.stateChanged.emit()
def dc_ends(n, clips, **o):
    for c in clips:
        shutil.copy(fx / "orig" / "mA.mp4", d("DepthMaps", n) / f"{c}_depth.mp4")
        fin = d("Source Clips", n) / "finished"; fin.mkdir(exist_ok=True)
        shutil.move(str(d("Source Clips", n) / f"{c}.mp4"), str(fin / f"{c}.mp4"))
    dc_busy(False); dc.queue.rescan()
    verdict("DepthCrafter", Outcome(done=len(clips), **o), stopped=False)
from studio.stages.splatting.controller import Phase as SPh
from studio.stages.inpainting_v2.controller import Phase as VPh
def sp_begin(processor, settings, values, *_a, **_k):
    note_clips(sp, getattr(settings, "only_videos", None) or waiting_clips(sp.preview.queue))
    runs.append(("splatting", sorted(os.path.basename(p) for p in (getattr(settings, "only_videos", None) or [])), dict(values)))
    sp._go(SPh.RELEASING); sp._go(SPh.RUNNING)
sp._begin = sp_begin
def sp_ends(clips, **o):
    out = Path(sp._map.value("output_splatted"))
    for c in clips:
        for sub in ("lowres", "hires"):
            (out / sub).mkdir(parents=True, exist_ok=True)
            src = next((fx / "mask").glob(f"{c}_*"))
            shutil.copy(src, out / sub / src.name)
    sp._go(SPh.IDLE)
    verdict("Splatting", Outcome(done=len(clips), **o))
def v1_start(only, test=False):
    note_clips(ip, only or waiting_clips(ip.queue))
    runs.append(("inpainting", only and sorted(os.path.basename(p) for p in only), dict(ip._values())))
    ip._busy = True; ip.stateChanged.emit()
ip._start = v1_start
def ip_ends(clips, **o):
    out = Path(ip._map.value("output_folder")); out.mkdir(parents=True, exist_ok=True)
    for c in clips:
        shutil.copy(fx / "inpainted" / f"{c}_320_inpainted_right_eye.mp4", out)
    ip._busy = False; ip.stateChanged.emit()
    verdict("Inpainting", Outcome(done=len(clips), **o))
def v2_begin():
    runs.append(("inpainting_v2", wan._only, {})); wan._go(VPh.RUNNING)
wan._begin = v2_begin
dc_start = []
def dc_run(*_a, **_k):
    dc_start.append(1); dc_busy(True)
dc.start = dc_run
for k, v in {"encoding_encoder": "Force CPU", "codec": "H.264", "use_gpu": False, "grain_enable": False,
             "grain_automatch": False, "resume": False}.items():
    mg.property("settings").setProperty(k, v)
sp.property("settings").setProperty("enable_low_res", True)

shell.setProperty("projectFolder", P.as_posix()); pump(0.5)
def chapter(n):
    for c in (dc, sp, ip, wan, mg):
        c.refreshChapters(); c.pickChapter(n)
    pump(0.6)
chapter(1)

print("== the buttons")
check("nothing running: every one says Start", [text(i) for i in (1, 2, 3)] == ["Start"] * 3, [text(i) for i in (1, 2, 3)])
dc_busy(True); pump(0.2)
check("depth maps running: Splatting offers the queue, the ones after it don't",
      [text(i) for i in (1, 2, 3)] == ["Queue after DepthCrafter", "Start", "Start"], [text(i) for i in (1, 2, 3)])
show(1); shot("splat_offer"); click(btn(pages[1], "spStart"))
check("clicked: queued, not started", text(1) == "Queued after DepthCrafter" and not runs, (text(1), runs))
shot("splat_queued")
check("both inpainters can go behind it", (text(2), text(2, "v2Start")) == ("Queue after Splatting",) * 2, text(2))
show(2); click(btn(pages[2], "ipStart")); show(3); shot("merge_offer"); click(btn(pages[3], "mgStart"))
check("the whole chain", [text(i) for i in (1, 2, 3)] == ["Queued after DepthCrafter", "Queued after Splatting",
      "Queued after Inpainting"], [text(i) for i in (1, 2, 3)])
show(2); click(btn(pages[2], "ipStart"))
check("a click takes it out, with what waited behind it", list(Q.property("waiting")) == ["splatting"], Q.property("waiting"))
Q.queue("inpainting"); Q.queue("merging")

print("== the chain runs")
dc_ends(1, ["mA", "mB"], failed=1)
check("Splatting starts by itself", until(lambda: runs, 8) and runs[0][0] == "splatting", runs[:1])
from studio.clip_queue import splat_pairs
got = sorted(os.path.basename(s) for s, _ in splat_pairs(sp._values()))
check("...on the clips done, not the failed one", runs[0][1] == ["mA.mp4", "mB.mp4"], runs[0][1])
check("...their folder set to the finished clips", got == ["mA.mp4", "mB.mp4"], (got, sp._map.value("input_source_clips")))
check("...and stays on its chapter", sp.property("chapterNum") == 1, sp.property("chapterNum"))
check("the next one waits for it", text(2) == "Queued after Splatting", text(2))
pump(1.5); check("nothing else started", len(runs) == 1, runs)
sp_ends(["mA", "mB"])
check("then Inpainting", until(lambda: len(runs) == 2, 8) and runs[1][0] == "inpainting", [r[0] for r in runs])
ip_ends(["mA", "mB"])
merged = lambda n: sorted(p.name for p in d("Merged", n).glob("*.*") if p.suffix in (".mp4", ".mkv", ".mov"))
check("then the real Merging, to its end", until(lambda: len(merged(1)) >= 2 and not mg.is_busy(), 60), (merged(1), notes[-3:]))
check("the queue is empty again", until(lambda: not Q.property("waiting") and Q._watch is None, 8) and text(3) == "Start", text(3))

print("== only the clips of the job before, in its chapter")
runs.clear(); notes.clear()
def splat_in(n, names):
    for sub in ("lowres", "hires"):
        (d("Splats", n) / sub).mkdir(exist_ok=True)
        s = next((fx / "mask").glob("mA_*")); [shutil.copy(s, d("Splats", n) / sub / s.name.replace("mA_", c + "_")) for c in names]
fill(3, ("mA", "mB", "old"))
for c in ("mB", "old"): shutil.copy(fx / "orig" / "mA.mp4", d("DepthMaps", 3) / f"{c}_depth.mp4")     # waiting there already
splat_in(3, ["old"])
chapter(3); [c.pickChapter(2) for c in (sp, ip)]; pump(0.6)                 # the pages after it on another chapter
dc_busy(True, [str(d("Source Clips", 3) / "mA.mp4")]); Q.queue("splatting"); Q.queue("inpainting")
dc_ends(3, ["mA"])
check("Splatting takes that clip alone, though two others wait there", until(lambda: runs, 8) and runs[0][1] == ["mA.mp4"], (runs[:1], notes))
check("...in the job's own chapter", sp.property("chapterNum") == 3, sp.property("chapterNum"))
sp_ends(["mA"])
check("Inpainting takes its splat alone, not the older one beside it", until(lambda: len(runs) == 2, 8)
      and len(runs[1][1] or []) == 1 and runs[1][1][0].startswith("mA_") and ip.property("chapterNum") == 3, runs[1:])
Q.queue("merging"); shutil.copy(fx / "inpainted" / "mB_320_inpainted_right_eye.mp4", d("Inpainted", 3))
ip_ends(["mA"])
check("the real Merging merges that one alone", until(lambda: merged(3) and not mg.is_busy() and Q._watch is None, 60)
      and [n[:2] for n in merged(3)] == ["mA"], (merged(3), notes))
runs.clear(); notes.clear()
dc_busy(True, [str(d("Source Clips", 3) / "gone.mp4")]); Q.queue("splatting"); dc_busy(False); verdict("DepthCrafter", Outcome(done=1))
check("none of its clips there: nothing starts, and it says so", until(lambda: notes, 8) and notes[0][1] == "Queue stopped"
      and "None of the clips" in notes[0][2] and not runs, (notes, runs))
runs.clear(); notes.clear(); sp.pickChapter(-1); keep = tmp / "mine"; sp._set("output_splatted", keep.as_posix()); pump(0.4)
dc_busy(True, [str(d("Source Clips", 3) / "mB.mp4")]); Q.queue("splatting"); dc_busy(False); verdict("DepthCrafter", Outcome(done=1))
check("a page on folders picked by hand keeps its output folder", until(lambda: runs, 8) and runs[0][1] == ["mB.mp4"]
      and sp.property("chapterNum") == -1 and str(sp._map.value("output_splatted")).endswith("mine"), (runs, notes))
sp._go(SPh.IDLE); verdict("Splatting", Outcome(done=1)); until(lambda: Q._watch is None, 8); chapter(1); runs.clear(); notes.clear()

print("== not on half a job")
runs.clear(); notes.clear()
for name, end in (("stopped", lambda: verdict("DepthCrafter", Outcome(done=1), stopped=True)),
                  ("stopped after the clip", lambda: verdict("DepthCrafter", Outcome(done=1, halted=True))),
                  ("failed", lambda: verdict("DepthCrafter", Outcome(error="no card"))),
                  ("ended without a word", lambda: None)):
    dc_busy(True); Q.queue("splatting"); dc_busy(False); end()
    check(f"{name}: the queue is off and says so", until(lambda: notes, 8) and notes[0][1] == "Queue stopped" and not runs
          and text(1) == "Start", (notes, runs))
    notes.clear()
dc._test_run = True; dc_busy(True); pump(0.2)
check("no queue behind a Test Render", text(1) == "Start", text(1))
dc._test_run = False; dc_busy(False); pump(0.2)

print("== Run Through to Merging")
chapter(2); [c.pickChapter(1) for c in (sp, ip, mg)]; pump(0.5); show(0)
acts = find(pages[0], lambda c: c.objectName() == "footMore" and c.isVisible())
check("the ... menu is there", acts is not None); click(acts); pump(0.4)
item = None
for w in qapp.allWindows():
    item = item or find(w.contentItem(), lambda c: c.objectName() == "runThrough" and c.isVisible()) if hasattr(w, "contentItem") else item
check("...with Run Through to Merging", item is not None and item.property("enabled")); shot("depth_menu")
click(item)
check("the depth maps start, three stages behind them", until(lambda: dc_start, 5)
      and list(Q.property("waiting")) == ["inpainting", "merging", "splatting"], dict(Q.property("waiting")))
check("the menu now calls the rest off", Q.property("through")); shot("depth_through")
shutil.copy(fx / "orig" / "mA.mp4", d("Splats", 2) / "x.mp4")       # noise in the folder
dc_ends(2, ["mA", "mB"])
check("Splatting, on the depth page's chapter and just those clips", until(lambda: runs, 8)
      and runs[0][1] == ["mA.mp4", "mB.mp4"] and sp.property("chapterNum") == 2, runs[:1])
sp_ends(["mA", "mB"])
(d("Source Clips", 2) / "finished" / "mA.mp4").unlink()             # one original gone (mB carries its left eye in its grid) by Merging's turn
check("Inpainting on their splats", until(lambda: len(runs) == 2, 8) and len(runs[1][1]) == 2
      and all("splatted" in n for n in runs[1][1]), runs[1:])
ip_ends(["mA", "mB"])
check("Merging: the clip with no original is left out, the other merged, no question left open",
      until(lambda: merged(2) and not mg.is_busy() and Q._watch is None, 60) and len(merged(2)) == 1
      and any(n[1] == "Some clips left out" for n in notes)
      and not (pages[3].property("prompt") and pages[3].property("prompt").property("opened")), (merged(2), notes))
check("...and the end is said", any(n[1] == "Run Through finished" for n in notes), [n[1] for n in notes])

print("== on folders picked by hand, V2")
notes.clear(); runs.clear(); dc_start.clear()
import studio.stages.inpainting_v2.controller as V2C
V2C.weights_installed = lambda root=None: True
Q.setProperty("inpaintEngine", 1)
H = tmp / "hand"; (H / "src").mkdir(parents=True); shutil.copy(fx / "orig" / "mA.mp4", H / "src")
dc.pickChapter(-1)
dc._map.insert("input_dir_or_file_var", str(H / "src")); dc._map.insert("output_dir", str(H / "depth")); dc.queue.rescan(); pump(0.8)
Q.runThrough("depthcrafter")
check("refused while a stage would write into a chapter", notes and "is on a chapter" in notes[-1][2] and not dc_start, notes)
for c, k, f in ((sp, "output_splatted", "splats"), (wan, "output_folder", "inp"), (mg, "output_folder", "merged")):
    c.pickChapter(-1); c._set(k, (H / f).as_posix())
sp.property("settings").setProperty("enable_low_res", False); notes.clear(); Q.runThrough("depthcrafter")
check("refused without the Low Res splats", notes and "Low Res" in notes[-1][2] and not dc_start, notes)
sp.property("settings").setProperty("enable_low_res", True)
Q.runThrough("depthcrafter"); pump(0.3)
(H / "depth").mkdir(); shutil.copy(fx / "orig" / "mA.mp4", H / "depth" / "mA_depth.mp4")
(H / "src" / "finished").mkdir(); shutil.move(str(H / "src" / "mA.mp4"), str(H / "src" / "finished"))
dc_busy(False); verdict("DepthCrafter", Outcome(done=1))
check("Splatting reads what the depth job left", until(lambda: runs, 8) and runs[0][1] == ["mA.mp4"], (runs, notes))
sp_ends(["mA"])
check("then V2, the tab picked", until(lambda: len(runs) == 2, 8) and runs[1][0] == "inpainting_v2" and len(runs[1][1]) == 1, runs[1:])
(H / "inp").mkdir(); shutil.copy(fx / "inpainted" / "mA_320_inpainted_right_eye.mp4", H / "inp")
wan._go(VPh.IDLE); verdict("Inpainting V2", Outcome(done=1))
check("then Merging, beside the originals and splats", until(lambda: list((H / "merged").glob("mA*")) and not mg.is_busy(), 60), notes)
until(lambda: Q._watch is None, 8)

print("== called off")
runs.clear(); fill(3, ("late",)); dc._map.insert("input_dir_or_file_var", str(d("Source Clips", 3))); dc.queue.rescan(); pump(0.8)
Q.runThrough("depthcrafter"); check("a run is on", Q.property("through")); Q.cancelThrough(); dc_busy(False)
verdict("DepthCrafter", Outcome(done=1)); pump(4)
check("called off: nothing follows", not runs and not Q.property("through") and not Q._timer.isActive(), runs)
bad = [w for w in warns if "QueueStart" in w or "RunThrough" in w or "StageQueue" in w]
check("no QML warnings from the new parts", not bad, bad[:3])

h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
print("last_jobs unchanged:", h0 == h1, flush=True)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails or h0 != h1 else 0)
