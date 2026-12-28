"""The chapter dropdown is the stage's, not the tab's (user, 2026-12-26), in the real app, offscreen: a chapter chosen
in one Depth Map tab's dropdown puts the stage's other tabs on it, folders and all, with one toast; the same between
the Inpainting tabs; other stages stay; a tab at work follows once it is free. The user's own tabs are checked too
where they are installed. Temp folders only.

    python studio/tests/checks/check_stage_chapter.py
"""
import os, sys, tempfile, hashlib, time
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
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, qInstallMessageHandler
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if "qml" in m.lower() else None)
from PySide6.QtGui import QGuiApplication
from studio import app as A, project_memory

for st in ("Source Clips", "DepthMaps", "Splats", "Inpainted", "Merged"):
    for ch in ("Chapter 1 - One", "Chapter 2 - Two", "Chapter 3 - Three"):
        (tmp / "Movie" / f"MV {st}" / ch).mkdir(parents=True)
qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]; win.show()
fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra if not ok else ''}", flush=True)
    if not ok: fails.append(label)
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
def pickers(it, out):
    for c in it.childItems():
        if c.metaObject().className().startswith("ChapterPicker"): out.append(c)
        pickers(c, out)
    return out
shell = objs["Shell"]
pump(0.5)
shell.projectFolder = (tmp / "Movie").as_posix(); pump(0.5)
def find(it, name):
    for c in it.childItems():
        r = c if c.objectName() == name else find(c, name)
        if r is not None: return r
stage = find(win.contentItem(), "stage")
DEPTH = [n for n in ("H3", "DepthCrafter", "VDA", "DVD", "Blend") if n in objs]
FILL = [n for n in ("Inpainting", "InpaintingV2", "InpaintingM2S") if n in objs]
OTHERS = ["Splatting", "Merging", "EdgeFill"]
def name_on(n):
    c = objs[n]
    return next((e["name"] for e in c._chapters if e["num"] == c._chapter_num), "-")
def choose(ctl, chapter, page):
    """Through the dropdown itself, as a click on its row does."""
    QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", page), Q_ARG("QVariant", True)); pump(0.8)
    box = next((p for p in pickers(win.contentItem(), []) if p.property("dc") is ctl), None)
    if box is None: return False
    i = next(k for k in range(box.property("count")) if chapter in str(box.property("entries").toVariant()[k]["label"]))
    box.activated.emit(i); pump(0.3)
    return True
shell.pickChapterForAll(next(c["num"] for c in shell.listChapters() if "One" in c["name"])); pump(0.3)
check("every tab starts on chapter 1", all("One" in name_on(n) for n in DEPTH + FILL + OTHERS), str({n: name_on(n) for n in DEPTH + FILL + OTHERS}))
print("  tabs:", DEPTH, FILL)

toasts = []
for n in DEPTH + FILL: objs[n].toast.connect(lambda *a, n=n: toasts.append((n, a[1])))
shown = [p.property("dc") for p in pickers(win.contentItem(), [])]
first = next((n for n in DEPTH if objs[n] in shown), "DepthCrafter")
check(f"the dropdown on {first}", choose(objs[first], "Two", 0))
check("the Depth Map tabs all went to chapter 2", all("Two" in name_on(n) for n in DEPTH), str({n: name_on(n) for n in DEPTH}))
for n in [d for d in DEPTH if d != "Blend"]:
    m = objs[n]._map
    check(f"...{n}'s folders with it", "Chapter 2" in str(m.value("input_dir_or_file_var")) and "Chapter 2" in str(m.value("output_dir")),
          str(m.value("output_dir")))
check("one toast, from the tab it was chosen on", [t for t in toasts if t[1] == "Chapter selected"] == [(first, "Chapter selected")], str(toasts))
check("the other stages stayed", all("One" in name_on(n) for n in FILL + OTHERS), str({n: name_on(n) for n in FILL + OTHERS}))

other = "Blend"                       # its folders are its own; the other depth tabs share one set of boxes
objs[other]._busy = True
check("(at work: held)", shell.chapterHeld(objs[other]))
choose(objs[first], "Three", 0); pump(project_memory.HELD_MS / 1000 + 0.3)
check("a tab at work keeps its chapter", "Two" in name_on(other) and "Three" in name_on(first), f"{name_on(other)} / {name_on(first)}")
objs[other]._busy = False; pump(project_memory.HELD_MS / 1000 + 0.3)
check("...and follows when it has finished", "Three" in name_on(other), name_on(other))

Q = objs["StageQueue"]
from studio.stage_queue import Step
Q._steps = [Step("depthcrafter_blend", "Blend", objs["Blend"]), Step("inpainting", "Inpainting", objs["Inpainting"])]
choose(objs[first], "Two", 0); pump(project_memory.HELD_MS / 1000 + 0.3)
check("a queued tab with folders of its own keeps its chapter", "Three" in name_on("Blend"), name_on("Blend"))
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 2), Q_ARG("QVariant", True)); pump(0.8)
v2 = objs["InpaintingV2"]; three = objs[first]._chapters[-1]["num"]
v2.pickChapter(three); shell.shareChapter(v2, three); pump(0.3)
ip = objs["Inpainting"]
check("a queued tab sharing the folder boxes goes with them, every folder", "Three" in name_on("Inpainting") and all(
      "Chapter 3" in str(ip._map.value(k)) for k in ip._landing_info[1]), str({k: ip._map.value(k) for k in ip._landing_info[1]}))
Q._steps = []; pump(project_memory.HELD_MS / 1000 + 0.3)
check("...and the other follows once it is out of the queue", "Two" in name_on("Blend"), name_on("Blend"))
check("the dropdown on an Inpainting tab", choose(objs["Inpainting"], "One", 2) or choose(objs["InpaintingV2"], "One", 2))
check("the Inpainting tabs all went to chapter 1", all("One" in name_on(n) for n in FILL), str({n: name_on(n) for n in FILL}))
check("the Depth Map tabs stayed", all("Two" in name_on(n) for n in DEPTH), str({n: name_on(n) for n in DEPTH}))
check("no QML warnings", not warns, str(warns[:3]))
check("last_jobs.json unchanged", (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None) == h0)
print("FAILS", len(fails), fails, flush=True)
win.close(); pump(0.3)
_fixtures.exit_now(1 if fails else 0)
