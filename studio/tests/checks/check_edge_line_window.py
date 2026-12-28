"""Draw Fill Line's window (user, 2026-12-03; studio/qml/Studio/EdgeLineWindow.qml), offscreen, on a made-up
clip: it opens on the clip's eye at a frame, a click puts a point, a drag moves one, a right-click takes one away,
Left / Right Edge pick the side, Save hands EdgeFill.setLine the eye, the edge and the points top to bottom (as
fractions of the eye), and a clip's kept line comes back when it opens again. EdgeFill is a stand-in.

    python studio/tests/checks/check_edge_line_window.py
"""
import os, sys, tempfile, shutil, subprocess
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
tmp = Path(tempfile.mkdtemp())
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import numpy as np
from PySide6.QtCore import QObject, QPoint, QPointF, Qt, Signal, Slot, Property, QCoreApplication, QEventLoop, QElapsedTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtTest import QTest
from studio.clip_thumbs import EdgeThumbProvider

FAILS = []


def ok(cond, what, extra=""):
    print(f"  [{'OK ' if cond else 'BAD'}] {what} {extra}")
    if not cond:
        FAILS.append(what)


def pump(ms=50):
    t = QElapsedTimer(); t.start()
    while t.elapsed() < ms:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10)


def points(win):
    v = win.property("points")
    return v.toVariant() if hasattr(v, "toVariant") else list(v)


def wait_for(cond, ms=8000):
    t = QElapsedTimer(); t.start()
    while t.elapsed() < ms:
        if cond():
            return True
        pump(20)
    return cond()


class FakeEdgeFill(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.saved = []
        self.cleared = []
        self.kept = {}

    busy = Property(bool, lambda self: False, notify=changed)

    @Slot(str, result="QVariant")
    def lineOf(self, name):
        return dict(self.kept.get(name, {}))

    @Slot(str, str, str, "QVariantList")
    def setLine(self, name, eye, edge, points):
        self.saved.append((name, eye, edge, [list(p) for p in points]))

    @Slot(str)
    def clearLine(self, name):
        self.cleared.append(name)

    @Slot(str, str, result=int)
    def eyeWidthOf(self, path, part):          # the real one: it only reads the file's header
        from studio.stages.edgefill.controller import EdgeFillController
        return EdgeFillController.eyeWidthOf(self, path, part)


def main():
    clip = tmp / "shot_320_merged_full_sbs_R.mov"
    w, h, n = 320, 180, 6
    frames = b"".join(np.full((h, w, 3), 40 * i, np.uint8).tobytes() for i in range(n))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", "24",
                    "-i", "-", "-c:v", "mjpeg", "-q:v", "2", str(clip)], input=frames, check=True)

    app = QGuiApplication(sys.argv)
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(REPO / "studio" / "qml"))
    engine.addImageProvider("edgethumb", EdgeThumbProvider())
    ef = FakeEdgeFill()
    comp = QQmlComponent(engine)
    comp.setData(b'import QtQuick\nimport Studio\nEdgeLineWindow { width: 1000; height: 700 }', engine.baseUrl())
    win = comp.create()
    ok(win is not None, "the window builds", comp.errorString() if win is None else "")
    if win is None:
        return
    win.setProperty("ef", ef)
    src = {"name": "shot_320_merged_full_sbs", "thumb": str(clip).replace("\\", "/"), "part": "whole", "ver": "1",
           "frame": 2, "frames": n, "eye": "R", "stripFrac": 0.1, "stripEdge": "left"}
    win.openFor(src)
    pic = win.findChild(QObject, "efLinePicture")
    ok(wait_for(lambda: (pic.property("paintedWidth") or 0) > 0), "the clip's frame shows", pic.property("source"))
    ok(win.property("frame") == 2 and win.property("edge") == "left", "it opens at the frame given, on the strip's edge")
    pump(100)

    ox, oy = pic.property("ox"), pic.property("oy")
    pw, ph = pic.property("paintedWidth"), pic.property("paintedHeight")
    def at(fx, fy):
        p = pic.mapToScene(QPointF(ox + fx * pw, oy + fy * ph))
        return QPoint(int(p.x()), int(p.y()))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, at(0.10, 0.9)); pump()
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, at(0.05, 0.1)); pump()
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, at(0.30, 0.5)); pump()
    ok(len(points(win)) == 3, "three clicks, three points", points(win))
    QTest.mouseClick(win, Qt.RightButton, Qt.NoModifier, at(0.30, 0.5)); pump()
    ok(len(points(win)) == 2, "a right-click on a point takes it away")
    QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, at(0.10, 0.9)); pump()
    QTest.mouseMove(win, at(0.15, 0.95)); pump()
    QTest.mouseMove(win, at(0.20, 0.95)); pump()
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, at(0.20, 0.95)); pump()
    pts = points(win)
    near = lambda q, x, y: abs(q[0] - x) < 0.02 and abs(q[1] - y) < 0.02
    ok(len(pts) == 2 and any(near(q, 0.20, 0.95) for q in pts) and not any(near(q, 0.10, 0.9) for q in pts),
       "a drag moves a point", pts)

    # the cut in pixels (user, 2026-12-12: "add a pixel amount too so i know how many pixels wide i'm cutting it")
    import math
    ok(win.property("eyeWidth") == 320, "the eye's width is read from the clip", win.property("eyeWidth"))
    want = sorted(math.ceil(q[0] * 320) for q in pts)
    cut = win.property("cut"); cut = cut.toVariant() if hasattr(cut, "toVariant") else list(cut)
    ok([int(c) for c in cut] == [want[0], want[-1]], "the cut is the line's narrowest / widest reach in px", (cut, want))
    txt = win.findChild(QObject, "efLineCutPx").property("text")
    ok(f"{want[0]}\u2013{want[-1]} px" in txt and "widest " + str(want[-1]) in txt and "splat strip 32 px" in txt
       and "of 320" in txt, "...and reads so beside the edge buttons", txt)

    win.findChild(QObject, "efLineEdgeRight").clicked.emit(); pump()
    ok(win.property("edge") == "right", "Right Edge picks the right edge")
    win.findChild(QObject, "efLineEdgeLeft").clicked.emit(); pump()
    win.findChild(QObject, "efLineSave").clicked.emit(); pump()
    ok(len(ef.saved) == 1, "Save hands the line on", ef.saved)
    if ef.saved:
        name, eye, edge, got = ef.saved[0]
        ok((name, eye, edge) == ("shot_320_merged_full_sbs", "R", "left"), "...for the clip, its eye and edge")
        ok(got[0][1] < got[1][1] and abs(got[0][0] - 0.05) < 0.02 and abs(got[1][0] - 0.20) < 0.02,
           "...its points top to bottom, as fractions of the eye", got)
    ok(not win.property("visible"), "Save closes the window")

    ef.kept["shot_320_merged_full_sbs"] = {"eye": "R", "edge": "right", "points": [[0.7, 0.0], [0.8, 1.0]]}
    win.openFor(src); pump()
    ok(win.property("edge") == "right" and len(points(win)) == 2, "a kept line comes back on opening")
    cut = win.property("cut"); cut = cut.toVariant() if hasattr(cut, "toVariant") else list(cut)
    ok([int(c) for c in cut] == [64, 96], "from the right edge it counts in from the right", cut)
    ok(ef.eyeWidthOf(str(clip), "left") == 160 and ef.eyeWidthOf(str(tmp / "none.mov"), "whole") == 0,
       "half an SBS is half the width; no file, no width")
    rm = win.findChild(QObject, "efLineRemove")
    ok(rm.property("visible"), "Remove Line shows for a clip with a line")
    rm.clicked.emit(); pump()
    ok(ef.cleared == ["shot_320_merged_full_sbs"], "Remove Line forgets it")

    # one click alone is a straight line down the frame (user, 2026-12-03): Save takes it
    ef.kept.clear()
    win.openFor(src); pump(200)
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, at(0.06, 0.4)); pump()
    save = win.findChild(QObject, "efLineSave")
    ok(len(points(win)) == 1 and save.property("enabled"), "one click: Save is ready", points(win))
    txt = win.findChild(QObject, "efLineCutPx").property("text")
    ok(txt.startswith("Cut: ") and "\u2013" not in txt and "widest" not in txt, "one straight line: one width", txt)
    save.clicked.emit(); pump()
    ok(len(ef.saved) == 2 and len(ef.saved[1][3]) == 1, "...and hands on the one point", ef.saved[-1:])
    win.close(); pump()


try:
    main()
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("FAILS", len(FAILS), FAILS)
import _fixtures  # noqa: E402  -- ends without the DLLs' teardown (check hygiene)
_fixtures.exit_now(1 if FAILS else 0)
