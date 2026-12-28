"""The path boxes' folder info (user, 2026-12-03: "do clip count, progress, size on disk/free space on drive").
Real app, offscreen; the boxes pointed (their own properties, not the stage's settings -- nothing loads) at
temp folders of placeholder .mp4 files, never real footage. Configs and last_jobs.json redirected. No GPU.

  * an input box: "3 clips · 1 finished", their size
  * an output box: "2 of 4 done", its size and the drive's free space
  * a box with no folder, or a single clip: nothing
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
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG
from PySide6.QtGui import QGuiApplication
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
def walk(it, out):
    for c in it.childItems():
        out.append(c); walk(c, out)
    return out
def is_box(c):
    mo = c.metaObject()
    while mo is not None:
        if mo.className().startswith("PathBox"):
            return True
        mo = mo.superClass()
    return False
def text_of(box, name):
    t = [c for c in walk(box, []) if c.objectName() == name]
    return (t[0].property("text") if t and t[0].isVisible() else None)

pump(1.0)
# placeholder clips: empty-ish .mp4 files, never footage
src, out = tmp / "src", tmp / "out"
for n, size in (("a", 2000), ("b", 2000), ("c", 2000)):
    (src).mkdir(exist_ok=True); (src / f"{n}.mp4").write_bytes(b"\0" * size)
(src / "finished").mkdir(); (src / "finished" / "d.mp4").write_bytes(b"\0" * 10)
out.mkdir(); (out / "a_splatted2.mp4").write_bytes(b"\0" * 500); (out / "d_splatted2.mp4").write_bytes(b"\0" * 500)

stage = [c for c in walk(win.contentItem(), []) if c.objectName() == "stage"][0]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(1.0)   # Splatting
boxes = [b for b in walk(win.contentItem(), []) if is_box(b) and b.isVisible()]
inb = [b for b in boxes if b.property("key") == "input_source_clips"]
outb = [b for b in boxes if b.property("key") == "output_splatted"]
check("Splatting's boxes found; the output one knows its input", bool(inb) and bool(outb)
      and outb[0].property("output") is True and inb[0].property("output") is False)
inb, outb = inb[0], outb[0]
inb.setProperty("path", str(src))
outb.setProperty("path", str(out)); outb.setProperty("progressOf", str(src))
end = time.time() + 5
while time.time() < end and not (outb.property("hasStats") and "of" in (outb.property("countText") or "")):
    pump(0.1)
check("an input box: its clips and those finished", text_of(inb, "pathBoxCount") == "3 clips · 1 finished",
      str(text_of(inb, "pathBoxCount")))
check("...and their size", (text_of(inb, "pathBoxSize") or "").endswith("KB") and "free" not in text_of(inb, "pathBoxSize"),
      str(text_of(inb, "pathBoxSize")))
check("an output box: how many of the input's clips it has (finished ones counted)",
      text_of(outb, "pathBoxCount") == "2 of 4 done", str(text_of(outb, "pathBoxCount")))
check("...its size and the drive's free space", "free" in (text_of(outb, "pathBoxSize") or ""),
      str(text_of(outb, "pathBoxSize")))
outb.setProperty("path", ""); pump(0.3)
check("a box with no folder: nothing", text_of(outb, "pathBoxCount") is None)
outb.setProperty("path", str(src / "a.mp4")); pump(0.3)
check("...a single clip: nothing", text_of(outb, "pathBoxCount") is None)

h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
check("last_jobs.json unchanged", h0 == h1)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails else 0)
