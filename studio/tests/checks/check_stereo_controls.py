"""The Stereo Controls window (user, 2026-12-24): Splatting's / Merging's own controls in a window of their own beside
Full Preview, for a second monitor. The real app, offscreen, on two pretended screens (a 2560x1440 with a 1920x1080
under it), over the synthetic fixtures; configs and last_jobs.json redirected.

  * the button beside Full Preview's X opens it on the screen the preview isn't on, at that screen's UI Scale;
  * the page's real blocks are in it, each fitting its column, and a dial there sets the page's setting;
  * the page behind keeps its shape (window, preview panel, Preview Scale), and has every block back in its place after;
  * Pick Convergence is picked off the full screen; a question is asked in the window; its place is remembered;
  * closing it leaves the full screen, leaving full screen (or the stage) closes it.

    python studio/tests/checks/check_stereo_controls.py [--only splatting|merging] [--small] [--shots FOLDER]
"""
import os, sys, tempfile, hashlib, time, json
from pathlib import Path
tmp = Path(tempfile.mkdtemp())
SHOTS = Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None
SMALL = "--small" in sys.argv       # one laptop screen: the pages compact, the window over the full screen
_one = {"name": "ONE", "x": 0, "y": 0, "width": 1366, "height": 768, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}
SCREENS = ["ONE"] if SMALL else ["BIG", "SMALL"]
FULL, SIDE, ZOOM = ("ONE", "ONE", 0.75) if SMALL else ("BIG", "SMALL", 0.85)
(tmp / "screens.json").write_text(json.dumps({"screens": [_one] if SMALL else [
    {"name": "BIG", "x": 0, "y": 0, "width": 2560, "height": 1440, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1},
    {"name": "SMALL", "x": 0, "y": 1440, "width": 1920, "height": 1080, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}))
os.chdir(tmp)       # the platform string splits at ':', so no drive letter in the file's path
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=screens.json"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); sys.path.insert(0, str(Path(__file__).parent))
rec = REPO / "last_jobs.json"; h0 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
import _fixtures
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, QObject, QPoint, QPointF, Q_ARG, Qt, qInstallMessageHandler
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if "qml" in m.lower() else None)
from PySide6.QtGui import QGuiApplication, QWindow
from PySide6.QtTest import QTest
qapp = QGuiApplication(sys.argv)
os.chdir(REPO)
from studio import app as A

fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra if not ok else ''}", flush=True)
    if not ok: fails.append(label)
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
def until(cond, sec=60):
    end = time.time() + sec
    while not cond() and time.time() < end: pump(0.05)
    return cond()
def walk(it, out=None):
    out = [] if out is None else out
    for c in it.childItems(): out.append(c); walk(c, out)
    return out
def named(root, name): return next(c for c in walk(root) if c.objectName() == name)
def click(w, item, x=0.5, y=0.5):
    c = item.mapToScene(QPointF(item.width() * x, item.height() * y)).toPoint()
    QTest.mouseMove(w, c); pump(0.05); QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, c); pump(0.3)
POS = (30, 60) if SMALL else (100, 1500)
def shot(w, name):
    if SHOTS: SHOTS.mkdir(parents=True, exist_ok=True); w.grabWindow().save(str(SHOTS / f"{name}.png"))

engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
shell = objs["Shell"]
check("the pretended screens", [s.name() for s in qapp.screens()] == SCREENS, [s.name() for s in qapp.screens()])
win.setScreen(qapp.screens()[0]); win.show(); win.requestActivate(); pump(0.8)
stage = named(win.contentItem(), "stage")

SP = _fixtures.copy("small", tmp / "sp"); MG = _fixtures.copy("merge", tmp / "mg")
sp, mg = objs["Splatting"], objs["Merging"]
def u(p): return str(p).replace("\\", "/")

def run(idx, name, load, blocks, dial_key, dial_value, value):
    print(f"--- {name}", flush=True)
    if SMALL and name == "merging": shell.setProperty("uiScale", "1.0"); pump(0.4)      # at 75 % Merging is wide even here
    QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", idx), Q_ARG("QVariant", True)); pump(1.2)
    page = stage.property("pages").property(idx).toQObject()
    pv = load()
    # the clip first, however long a busy PC takes: loaded later, it changes the page under the layout noted below
    check("a clip is loaded", until(lambda: pv.property("loaded") and not pv.property("loading"), 90))
    check("a clip is in the preview", until(lambda: pv.property("loaded") and not pv.property("loading") and pv.property("imageWidth") > 0,
                                                   8 if os.environ.get("CUDA_VISIBLE_DEVICES") == "-1" else 60))      # Splatting draws none without the card
    pump(1.5)
    fp = next(o for o in win.findChildren(QWindow) if o.metaObject().className().startswith("FullPreviewWindow") and o.property("stage") == name)
    sc = next(o for o in win.findChildren(QWindow) if o.objectName() == "stereoControls" and o.property("stage") == name)
    ctl = sp if name == "splatting" else mg
    st = ctl.property("settings")
    panel = named(page, "previewPanel")
    items = {b: named(page, b) if isinstance(b, str) else b for b in blocks}
    def shape():
        return {"win": (win.width(), win.height()), "min": (win.minimumWidth(), win.minimumHeight()),
                "panel": (panel.x(), panel.y(), panel.width(), panel.height()), "scale": str(st.value("preview_size"))}
    def home(): return {b: (i.parentItem().objectName(), round(i.x(), 1), round(i.y(), 1), round(i.width(), 1), round(i.height(), 1), i.isVisible()) for b, i in items.items()}
    # Special FX's folds opened push the clip list down (user, 2026-12-26: after the window they ran over it)
    def folded():
        got = []
        for on in (True, False):
            page.setProperty("keyOpen", on); pump(0.8)
            q = items["splatJobQueue"]
            got.append((round(q.y(), 1), sorted(round(c.height(), 1) for c in q.parentItem().childItems())))
            if on: shot(win, f"{name}_fold")
        return got
    folds = folded() if name == "splatting" else None
    if folds: check("a Special FX fold opened moves the clip list down", folds[0][0] > folds[1][0] + 50, folds)
    before, homes = shape(), home()
    check("the page is " + ("compact" if SMALL else "wide"), page.property("wide") is not SMALL)
    shot(win, f"{name}_page_before")
    if name == "splatting":      # user, 2026-12-24: the sidecar button in Progress itself, not in its "..." menu
        def spans():
            r = lambda n: next(c for c in walk(page) if c.objectName() == n and c.isVisible())
            a = lambda i: (i.mapToItem(page, QPointF(0, 0)).x(), i.mapToItem(page, QPointF(i.width(), 0)).x())
            return a(r("spSidecar")), a(r("abButtons")), a(r("footMore")), a(r("clipFacts"))
        (s0, s1), (b0, b1), (m0, m1), (c0, c1) = spans()
        check("Progress has the sidecar button, between the clip's line and Start", c1 < s0 and s1 < b0 and b1 < m0 and c1 - c0 > 200, spans())
        side = next(c for c in walk(page) if c.objectName() == "spSidecar" and c.isVisible())
        check("...live, and out of the menu", side.property("enabled") and side.property("text") == "Create Sidecar"
              and win.findChild(QObject, "footMoreMenu") is not None and len([o for o in win.findChildren(QObject, "spSidecar")]) == 1)
        click(win, side); until(lambda: pv.property("sidecarExists"), 10); pump(0.3)
        check("a click saves the clip's sidecar, and it says Update from then on", bool(list(SP.rglob("*.fssidecar")))
              and side.property("text") == "Update Sidecar", (list(SP.rglob("*.fssidecar")), side.property("text")))
    QMetaObject.invokeMethod(page, "openFullPreview"); pump(0.6)
    check("full screen is on Studio's screen", fp.visibility() == QWindow.Visibility.FullScreen and fp.screen().name() == FULL, fp.screen().name())
    btn = named(fp.contentItem(), "fullPreviewControls")
    x = named(fp.contentItem(), "fullPreviewClose")
    check("the button is beside the X", btn.isVisible() and btn.mapToScene(QPointF(btn.width(), 0)).x() < x.mapToScene(QPointF(0, 0)).x())
    shot(fp, f"{name}_full_before")
    click(fp, btn); pump(1.2)
    check("it opens the controls", sc.isVisible())
    check("...on the other screen, all of it", sc.screen().name() == SIDE and qapp.screens()[-1].geometry().contains(sc.geometry()), f"{sc.screen().name()} {sc.geometry()}")
    check("...at that screen's UI Scale", abs(sc.property("zoom") - (1.0 if SMALL and name == "merging" else ZOOM)) < 1e-6, sc.property("zoom"))
    check("...the full screen still up", fp.isVisible())
    root = sc.contentItem()
    inside = walk(root)
    check("every block is in it, showing", all(i in inside and i.isVisible() for i in items.values()), {b: (i in inside, i.isVisible()) for b, i in items.items()})
    if name == "splatting":      # user, 2026-12-24: the sidecar button under Stereo Projection, not in the top bar
        side, col = named(root, "stereoSidecar"), named(root, "stereoColB")
        top, own = side.mapToItem(col, QPointF(0, 0)).y(), [side] + walk(side)
        above = max(c.mapToItem(col, QPointF(0, c.height())).y() for c in walk(col)
                    if c not in own and c.isVisible() and c.property("text") not in (None, ""))
        check("the sidecar button is in the middle column, under everything of Stereo Projection", side.isVisible() and side in walk(col)
              and top > above, (top, above))
        check("...once, centred", sum(c.objectName() == "stereoSidecar" for c in walk(root)) == 1
              and abs(side.mapToItem(col, QPointF(side.width() / 2, 0)).x() - col.width() / 2) < 2)
        # user, 2026-12-24: "add crosshair controls to the window"
        cross, white, multi = (named(root, "stereoCrosshair" + n) for n in ("", "White", "Multi"))
        check("Crosshair is in the top bar, White and Multi only while it is on", cross.isVisible() and not white.isVisible() and not multi.isVisible())
        flip, n = named(root, "stereoFlip"), pv.property("imageSerial")
        at = flip.mapToScene(QPointF(0, 0)).x()
        click(sc, cross); drawn = until(lambda: pv.property("imageSerial") != n and pv.property("imageWidth") > 0, 8)
        check("...ticked there, the page's setting is on and both show", st.value("crosshair_enabled") is True and white.isVisible() and multi.isVisible())
        check("...and the full screen draws it", drawn)
        check("...nothing beside them moved", abs(flip.mapToScene(QPointF(0, 0)).x() - at) < 1, (at, flip.mapToScene(QPointF(0, 0)).x()))
        click(sc, white); click(sc, multi)
        check("White and Multi set the page's too", st.value("crosshair_white") is True and st.value("crosshair_multi") is True)
        shot(fp, "splatting_full_crosshair")
    def misfits():
        bad = []
        for n in ("stereoHead", "stereoColumns"):      # the window's own rows: a too-wide one pushes every column out
            c = named(root, n); r = c.mapToScene(QPointF(c.width(), 0)).x()
            if r > sc.width() - 10 * min(1, sc.property("zoom")): bad.append((n, round(r), sc.width()))
        for cname in ("stereoColA", "stereoColB", "stereoColC", "stereoColD"):
            col = named(root, cname)
            if not col.property("used"): continue
            for c in walk(col):
                if not c.isVisible() or c.width() < 2 or c.property("text") in (None, ""): continue
                a = c.mapToItem(col, QPointF(0, 0)).x(); b = c.mapToItem(col, QPointF(c.width(), 0)).x()
                if a < -1 or b > col.width() + 1: bad.append((cname, str(c.property("text"))[:30], round(a), round(b), round(col.width())))
        return bad
    check("nothing runs past its column", not misfits(), misfits()[:6])
    check("the page behind keeps its shape", shape() == before, f"{before} -> {shape()}")
    note = named(page, "controlsAwayNote")
    check("...and says where its controls went", note.isVisible())
    shot(sc, f"{name}_controls"); shot(win, f"{name}_page_away")
    # user, 2026-12-26: a UI Scale of the window's own, live with or without a clip
    box, z0, main0, pw = named(root, "stereoScale"), sc.property("zoom"), named(win.contentItem(), "zoomRoot").scale(), sc.width()
    check("UI Scale is in the window, on Auto", box.isVisible() and box.isEnabled() and box.property("displayText") == "Auto" and shell.property("controlsScale") == "Auto")
    scr = sc.screen().geometry()
    for pick in ("60%", "125%", "150%"):
        shell.setProperty("controlsScale", pick); pump(0.8)
        want, most = int(pick[:-1]) / 100, (scr.width() - 20) / sc.property("needWidth")
        check(f"{pick}: drawn that big, or as big as fits the screen", abs(sc.property("zoom") - min(want, max(most, z0))) < 1e-6, (sc.property("zoom"), most))
        check("...Studio's own scale and page as they were", named(win.contentItem(), "zoomRoot").scale() == main0 and shape() == before)
        check("...nothing runs past its column", not misfits(), misfits()[:6])
        check("...all across its screen", sc.x() >= scr.x() and sc.x() + sc.width() <= scr.x() + scr.width(), (sc.x(), sc.width(), scr))
        shot(sc, f"{name}_controls_{pick[:-1]}")
    off = sc.property("tooBig"); off = off.toVariant() if hasattr(off, "toVariant") else off
    check("sizes too big for the screen are greyed in the list", all((int(s[:-1]) / 100 > most) == (s in off) for s in shell.property("controlsScales") if s != "Auto"), off)
    shell.setProperty("controlsScale", "70%"); pump(0.4); sc.requestActivate(); pump(0.2)
    QTest.keyClick(sc, Qt.Key.Key_Equal, Qt.ControlModifier); pump(0.3); up = shell.property("controlsScale")
    QTest.keyClick(sc, Qt.Key.Key_Minus, Qt.ControlModifier); pump(0.3)
    check("Ctrl+= and Ctrl+- step it", (up, shell.property("controlsScale")) == ("75%", "70%"), (up, shell.property("controlsScale")))
    shell.setProperty("controlsScale", "Auto"); pump(0.6)
    check("Auto again: Studio's", abs(sc.property("zoom") - z0) < 1e-6)
    # Liquid Glass: a list and a question here bend THIS window's backdrop; Studio's own picture can't be drawn in it
    # and came out black (user, 2026-12-26)
    was = shell.property("liquidGlass"); shell.setProperty("liquidGlass", True); pump(1.0)
    def bends(glass):
        g = next((c for c in walk(sc.contentItem()) if c.objectName() == glass and c.isVisible()), None)
        t = g.property("target") if g else None
        return "no glass" if t is None else "its own" if t.objectName() == "glassBackdrop" else "Studio's"
    click(sc, box); pump(0.6)
    check("Liquid Glass: an open list there bends its own window", bends("dropdownGlass") == "its own", bends("dropdownGlass"))
    click(sc, box); pump(0.6)
    QMetaObject.invokeMethod(page, "confirm", Q_ARG("QVariant", "T"), Q_ARG("QVariant", "M"), Q_ARG("QVariant", "Yes"), Q_ARG("QVariant", None)); pump(0.8)
    check("...and so does a question", bends("promptGlass") == "its own", bends("promptGlass"))
    sc.requestActivate(); QTest.keyClick(sc, Qt.Key.Key_Escape); pump(0.8)
    shell.setProperty("liquidGlass", was); pump(1.0)
    sc.setWidth(pw); pump(0.3)
    sc.resize(sc.minimumWidth(), sc.height()); pump(0.6)
    check("nothing runs past at its narrowest", not misfits(), misfits()[:6])
    shot(sc, f"{name}_controls_narrow")
    sc.resize(1300 if SMALL else 1400, 640 if SMALL else 860); pump(0.4)

    # a dial out there sets the page's setting
    d = next(c for c in walk(root) if c.property("key") == dial_key and c.metaObject().indexOfProperty("fillFrom") >= 0 and c.isVisible())
    knob = next(c for c in walk(d) if c.metaObject().indexOfProperty("inputMode") >= 0)
    n = pv.property("imageSerial")
    QMetaObject.invokeMethod(knob, "forceActiveFocus"); knob.setProperty("value", dial_value); pump(0.3)
    check(f"{dial_key} turned there is the page's setting", abs(value() - dial_value) < 0.011, value())
    check("...and the full screen draws it", until(lambda: pv.property("imageSerial") != n, 20))
    # keys
    f = pv.property("frame"); sc.requestActivate(); pump(0.2)
    QTest.keyClick(sc, Qt.Key.Key_Right); until(lambda: pv.property("frame") == f + 1, 10)
    check("the arrow keys step frames there", pv.property("frame") == f + 1, (f, pv.property("frame")))
    fac = page.findChild(QObject, "flipCard").property("facing")
    click(sc, named(root, "stereoFlip")); until(lambda: not page.findChild(QObject, "flipCard").property("busy"), 20)
    check("Flip turns the picture over", page.findChild(QObject, "flipCard").property("facing") != fac, fac)
    until(lambda: not pv._jobs if hasattr(pv, "_jobs") else True, 20); pump(0.8)

    if name == "splatting":
        page.setProperty("pickingConv", True); pump(0.2)
        got = []; pv.convergencePicked.connect(got.append)
        click(fp, named(fp.contentItem(), "fullPreviewPick"), 0.4, 0.5); until(lambda: got, 20)
        check("Pick Convergence is picked off the full screen", bool(got) and not page.property("pickingConv"), got)
        # a side button set to Pick Convergence: one click on the picture, nothing armed; the other one does nothing
        until(lambda: not pv._jobs, 20); pump(0.5); got.clear()
        shell.setProperty("mouseBackAction", "Pick Convergence"); shell.setProperty("mouseForwardAction", "None")
        area = named(fp.contentItem(), "fullPreviewPick").parentItem()
        at = QPoint(int(area.width() * 0.25), int(area.height() * 0.5))
        QTest.mouseClick(fp, Qt.ForwardButton, Qt.NoModifier, at); pump(0.6)
        check("a side button set to None picks nothing in full screen", not got, got)
        QTest.mouseClick(fp, Qt.BackButton, Qt.NoModifier, at); until(lambda: got, 20); pump(0.3)
        check("the side button picks Convergence off the full screen", len(got) == 1, got)
        check("...and the page's setting takes it", bool(got) and abs(float(st.value("zero_disparity_anchor")) - got[0]) < 0.011,
              (got, st.value("zero_disparity_anchor")))
        QMetaObject.invokeMethod(page, "confirm", Q_ARG("QVariant", "T"), Q_ARG("QVariant", "M"), Q_ARG("QVariant", "Yes"), Q_ARG("QVariant", None)); pump(0.5)
        pr = sc.findChild(QObject, "stereoControlsPrompt"); mp = win.findChild(QObject, "prompt")
        check("a question is asked in the window, not under the full screen", bool(pr.property("visible")) and not mp.property("visible"))
        shot(sc, f"{name}_prompt")
        QTest.keyClick(sc, Qt.Key.Key_Escape); pump(0.6)
        check("...Escape answers it, the window stays", not pr.property("visible") and sc.isVisible())

    # closed: the page as it was; its place remembered
    sc.setPosition(*POS); pump(0.2)
    sc.requestActivate(); pump(0.2); QTest.keyClick(sc, Qt.Key.Key_Escape); pump(1.0)
    check("Escape closes it, the full screen stays", not sc.isVisible() and fp.isVisible())
    check("every block is back in its place", home() == homes, f"\n {homes}\n {home()}")
    check("...and the page's shape", shape() == before, f"{before} -> {shape()}")
    QMetaObject.invokeMethod(page, "toggleControls"); pump(0.8)
    check("opened again where it was", (sc.x(), sc.y()) == POS, (sc.x(), sc.y()))
    fp.close(); pump(1.0)
    check("leaving full screen closes it and gives everything back", not sc.isVisible() and home() == homes and not sc.property("out"))
    shot(win, f"{name}_page_after")
    if folds:
        again = folded()
        check("...and still does after the window has had it", again == folds, f"\n {folds}\n {again}")
    QMetaObject.invokeMethod(page, "openFullPreview"); pump(0.4); QMetaObject.invokeMethod(page, "toggleControls"); pump(0.6)
    QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(1.0)
    check("another stage shown: both close", not sc.isVisible() and not fp.isVisible())
    # the main window made narrow and wide again: the restored bindings are live
    QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", idx), Q_ARG("QVariant", True)); pump(1.0)
    w = win.width(); a = {b: i.x() for b, i in items.items()}
    win.setWidth(w + 160); pump(0.8); moved = {b: i.x() for b, i in items.items()}
    win.setWidth(w); pump(0.8)
    check("the page still lays itself out after", moved != a and {b: i.x() for b, i in items.items()} == a, (a, moved))

def load_sp():
    for k, v in {"input_source_clips": u(SP / "src"), "input_depth_maps": u(SP / "depth"), "output_splatted": u(SP / "out"),
                 "multi_map": False, "border_mode": "Manual", "max_disp": 30, "auto_convergence_mode": "Off"}.items(): sp._set(k, v)
    pump(1.0); sp.preview.load(); return sp.preview
def load_mg():
    pv = mg.property("previewer")
    for k, v in {"inpainted_folder": u(MG / "inpainted"), "original_folder": u(MG / "orig"), "mask_folder": u(MG / "mask"),
                 "output_folder": u(MG / "out")}.items(): mg.property("settings").setProperty(k, v)
    pump(1.0); pv.load(); return pv

if not SMALL: win.setWidth(1920); win.setHeight(1240); pump(0.5)
ONLY = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""      # one stage: two runs side by side
if ONLY != "merging":
    run(1, "splatting", load_sp, ["splatJobQueue", "stereoDials", "preprocessDials", "rainSection", "splatAutoSize"],
    "max_disp", 41, lambda: float(sp.settings.value("max_disp")))
if ONLY != "splatting":
    run(3, "merging", load_mg, ["mergeLeftRail", "mergeRightRail"], "mask_dilate_kernel_size", 7, lambda: float(mg.property("settings").value("mask_dilate_kernel_size")))

studio_warns = [w for w in warns if "Studio" in w or ".qml" in w]
check("no QML warnings", not studio_warns, "\n    " + "\n    ".join(studio_warns[:12]))
same = h0 == (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
print("last_jobs unchanged:", same); print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(0 if not fails and same else 1)
