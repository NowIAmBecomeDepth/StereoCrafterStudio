"""Upcoming Jobs' depth map pills on Splatting (VDA, DVD, BLEND): one on each clip whose map carries that engine's tag,
none on DepthCrafter's; the letters inside the pill with an even gap (user, 2026-12-21); all three in the legend.
Offscreen, TEMP clips; configs and last_jobs.json redirected.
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


import subprocess
from core.vda.output import BLEND_TAG, DVD_TAG, TAG
src, dep = tmp / "src", tmp / "depth"
src.mkdir(); dep.mkdir()
want = {"a": "", "b": TAG, "c": DVD_TAG, "d": BLEND_TAG}
for n, tag in want.items():
    for p in (src / f"{n}.mp4", dep / f"{n}_depth.mp4"):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x192:r=24:d=0.5", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-metadata", f"comment={tag if p.parent == dep else ''}", str(p)], check=True)
pump(1.0)
stage = named("stage")[0]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(0.6)
st = objs["Splatting"].property("settings")
st.setProperty("input_source_clips", str(src).replace(chr(92), "/")); st.setProperty("input_depth_maps", str(dep).replace(chr(92), "/"))
end = time.time() + 12
while time.time() < end and not named("fxBlend"):
    pump(0.3)
for name, text in (("fxVda", "VDA"), ("fxDvd", "DVD"), ("fxBlend", "BLEND")):
    got = named(name)
    pills = [c for g in got for c in walk(g, []) if c.metaObject().className().startswith("TagPill") and c.isVisible()]
    ok = len(got) == 1 and len(pills) == 1 and pills[0].property("text") == text
    check(f"{name}: on its one clip, reading {text}", ok, f"{len(got)} {[p.property('text') for p in pills]}")
    if ok:
        gap = (pills[0].width() - pills[0].property("inkW")) / 2
        check("...the pill as wide as its letters and an even gap", 4.4 <= gap <= 5.6 and abs(got[0].width() - pills[0].width()) < 0.01, f"{gap:.2f}")
win.resize(2100, 1300); pump(0.8)           # wide: the legend fits (the page sized the window to itself)
labels = [str(c.property("text")) for c in everything() if c.property("text") is not None and c.isVisible()]
check("the legend names all three", all(any(t == l for l in labels) for t in ("VDA map", "DVD map", "Blended map")),
      str([l for l in labels if "map" in l][:12]))
# lined up (user, 2026-12-22): in each column the badges centred on one line and the names starting on another
seen = set()
for w in (1950, 2100, 2500):
    win.resize(w, 1300); pump(0.8)
    leg = named("jobQueueLegend")
    if not leg:
        check(f"window {w}: the legend shows", False); continue
    at = lambda c, x: c.mapToItem(leg[0], QPointF(x, 0)).x()
    items, cols = named("jobQueueLegendItem"), {}
    for it in items:
        b = [c for c in walk(it, []) if c.objectName() == "jobQueueLegendBadge"][0]
        n = [c for c in walk(it, []) if c.objectName() == "jobQueueLegendName"][0]
        cols.setdefault(round(at(it, 0)), []).append((at(b, b.width() / 2), at(n, 0), at(n, n.width())))
    sizes = [len(cols[k]) for k in sorted(cols)]; seen.add(len(sizes))
    even = lambda v, i: max(x[i] for x in v) - min(x[i] for x in v)     # a badge sits on a whole pixel: half of one off at most
    check(f"window {w}: the legend lines up in columns", len(items) == 12 and sizes in ([4, 4, 4], [6, 6])
          and all(even(v, 0) <= 0.6 and even(v, 1) <= 0.01 for v in cols.values()), str(sizes))
    right, box = max(x[2] for v in cols.values() for x in v), leg[0].parentItem().width()
    check("...inside the box", right <= box + 0.5, f"{right:.0f} of {box:.0f}")
    if os.environ.get("LEGEND_SHOT"):
        im = win.grabWindow(); k = im.width() / win.width(); p = leg[0].mapToScene(QPointF(0, 0))
        im.copy(int((p.x() - 30) * k), int((p.y() - 90) * k), int((box + 40) * k), int((leg[0].height() + 120) * k)).save(f"{os.environ['LEGEND_SHOT']}{w}.png")
check("three columns where there is room", 3 in seen, str(seen))
check("no QML warnings", not warns, str(warns[:4]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
print("last_jobs unchanged:", h1 == h0, flush=True)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails or h1 != h0 else 0)
