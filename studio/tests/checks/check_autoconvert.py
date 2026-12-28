"""Auto Convert's Cinema mode (AutoConvertMode.qml + AutoConvertAdvanced.qml over
studio/autoconvert/controller.py) in the real app, offscreen: the title bar's pill switches Studio and the
mode, the name turns letter-spaced; the setup reads the movie (title, facts, a project folder beside it),
the four simple controls set the real options (Depth -> Auto 3D's range, Comes out of the screen ->
convergence, Quality, For -> output format) and follow changes made elsewhere; the Advanced drawer opens with
the range on its RangeSlider and a size row per aspect ratio; Convert shows only what stops it, then a run with
no stage adapters stops at once and the problem sheet says so; a made-up run of 24 scenes (the fixture's clips
as each scene) draws the scene strip, a click opens a scene's card, "View finished 3D scenes" opens the
carousel page, Back returns; Studio Mode leaves the run as it is; the stage pages' own dialogs stay shut while
Auto Convert drives. Nothing runs a stage. Configs, the job record and the project live in a temp folder; the
movie and scenes are the `small` fixture. PNGs of each view through grabWindow."""
import os, sys, tempfile, hashlib, shutil, time
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
os.environ["STEREOCRAFTER_OFFLINE"] = "1"          # no Wikipedia from a check (a stand-in answers below)
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).resolve().parent))
rec = REPO / "last_jobs.json"; h0 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
import _fixtures
from PySide6.QtCore import QMetaObject, QObject, QPoint, QPointF, Qt, QUrl, qInstallMessageHandler
from PySide6.QtQml import QQmlProperty
from PySide6.QtTest import QTest
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if (".qml" in m or "qml" in m.lower()) else None)
from PySide6.QtGui import QGuiApplication
from studio import app as A
from studio.autoconvert import journal as J
from studio.autoconvert import project as P
from studio.autoconvert.plan import CLIP_STAGES, Options
from studio.autoconvert.preflight import Check

OUT = Path(os.environ.get("AUTOCONVERT_GRABS", str(tmp / "grabs")))
OUT.mkdir(parents=True, exist_ok=True)
clips_dir = _fixtures.copy("small", tmp / "fixture")
fixture_videos = sorted((clips_dir / "src").glob("*.mp4"))
movie = fixture_videos[0]
project = tmp / "Movie Project"

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
shell = objs["Shell"]
names = [p["name"] for p in shell.property("palettes")]
if "Warm Carbon" in names:
    shell.setProperty("paletteIndex", names.index("Warm Carbon"))
shell.setProperty("uiScale", "1.0")
shell.setProperty("showTips", False)
win.show(); QTest.qWait(700)
ac = objs["AutoConvert"]
# the Convergence picture from a made-up depth (a dome): no Video Depth Anything on the GPU in a check
import numpy as _np
from studio.autoconvert import relief as _relief


def _dome(rgb):
    h, w = rgb.shape[:2]
    ys, xs = _np.mgrid[0:h, 0:w].astype(_np.float32)
    r = _np.hypot((xs - w * 0.6) / (h * 0.4), (ys - h * 0.55) / (h * 0.4))
    return _np.where(r < 1, 0.15 + 0.8 * _np.sqrt(_np.clip(1 - r * r, 0, 1)), 0.15 - 0.1 * ys / h).astype(_np.float32)


ac._relief_fn = lambda path, frame: _relief.build(path, frame, depth_fn=_dome)
ac._lookup_fn = lambda name, year: {"title": "Clip A", "year": "2012", "url": "https://en.wikipedia.org/wiki/Clip_A",
                                    "description": "A short test clip of colour bars. It is made for Studio's checks."}

fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}")
    if not ok: fails.append(label)


def find(it, pred):
    for c in it.childItems():
        if pred(c): return c
        r = find(c, pred)
        if r is not None: return r


def named(n, root=None): return find(root or win.contentItem(), lambda c: c.objectName() == n)


def wait_until(pred, ms=4000):
    for _ in range(ms // 20):
        if pred(): return True
        QTest.qWait(20)
    return pred()


def into_panel(item):
    """Scroll the Split panel so `item` is in sight (a short window scrolls its controls), as a person would."""
    flick = named("simplePanelScroll")
    if flick is None or item is None:
        return
    top = item.mapToItem(flick.childItems()[0], QPointF(0, 0)).y()      # in the content
    view = flick.height()
    cy = flick.property("contentY")
    if top < cy or top + item.height() > cy + view:
        flick.setProperty("contentY", max(0.0, min(top - 20, flick.property("contentHeight") - view)))
        QTest.qWait(100)


def click(item, x=None, y=None):
    pt = item.mapToScene(QPointF(item.width() / 2 if x is None else x, item.height() / 2 if y is None else y))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, pt.toPoint()); QTest.qWait(250)


def button_in(item):
    return find(item, lambda c: c.inherits("QQuickAbstractButton")) if item is not None else None


def text_in(item):
    """Every piece of text inside an item, joined (a pill or button keeps its words in a child)."""
    out, todo = [], [item] if item is not None else []
    while todo:
        it = todo.pop()
        t = it.property("text")
        if isinstance(t, str) and t:
            out.append(t)
        todo.extend(it.childItems())
    return " ".join(out)


def visible(n):
    it = named(n)
    return it is not None and it.isVisible()


def flatten_layers(item):
    """The offscreen platform draws no layer effect (a filled button's face, the soft backdrop): off for the
    pictures only, so they show what the screen does; the assertions ran with the layers as they are."""
    layered, todo = [], [item]
    while todo:
        it = todo.pop()
        if QQmlProperty.read(it, "layer.enabled"):
            layered.append(it)
        if not it.inherits("QQuickMultiEffect"):        # its blur is built from layers: leave it whole
            todo.extend(it.childItems())
    for it in layered:
        QQmlProperty.write(it, "layer.enabled", False)


def grab(name):
    flatten_layers(win.contentItem())
    QTest.mouseMove(win, QPoint(int(win.width()) - 5, int(win.height()) - 5))   # no hover tip in the picture
    QTest.qWait(400)
    img = win.grabWindow()
    path = OUT / f"cinema_{name}.png"
    img.save(str(path))
    check(f"{name}: saved {path.name}", path.is_file() and img.width() > 0, f"{img.width()}x{img.height()}")


# ---- the title bar's pill switches the mode ---------------------------------------------------------------
pill = named("studioAutoMode")                  # the tab row's glass button (2026-12-14; it was in the caption)
mode = named("autoConvertMode")
before = (win.width(), win.height())
check("the mode is there, off", mode is not None and not mode.isVisible() and not ac.property("simpleMode"))
if pill is not None and pill.isVisible():
    check("the pill says Switch to Auto Mode", "Switch to Auto Mode" in text_in(pill), text_in(pill))
    check("...at the right of the tab row, in glass", pill.mapToScene(QPointF(0, 0)).y() > named("titleBar").height()
          and pill.mapToScene(QPointF(pill.width(), 0)).x() > win.width() * 0.7
          and (find(pill, lambda c: c.objectName() == "studioAutoModeGlass") is not None),
          f"{pill.mapToScene(QPointF(0, 0)).x():.0f}, {pill.mapToScene(QPointF(0, 0)).y():.0f}")
    click(pill)
else:
    ac.setSimpleMode(True); QTest.qWait(300)
check("a click on it turns Cinema mode on", wait_until(lambda: bool(ac.property("simpleMode")) and mode.isVisible()))
name_text = named("titleName")
def title_names():
    out, todo = [], [win.contentItem()]
    while todo:
        it = todo.pop()
        if it.objectName() == "titleName":
            out.append(text_in(it))
        todo.extend(it.childItems())
    return out


def title_items():
    out, todo = [], [win.contentItem()]
    while todo:
        it = todo.pop()
        if it.objectName() == "titleName":
            out.append(it)
        todo.extend(it.childItems())
    return out


def shown(n):
    """The first item named n that is on screen (the Split panel and the run's top bar each have a theme pill,
    an Enter Studio Mode and the name)."""
    out, todo = None, [win.contentItem()]
    while todo:
        it = todo.pop(0)
        if it.objectName() == n and it.isVisible():
            return it
        todo.extend(it.childItems())
    return out


check("the name, letter-spaced capitals, over the picture", text_in(shown("simpleName")) == "STEREOCRAFTER STUDIO 2",     # the 2 (user, 2026-12-14)
      text_in(shown("simpleName")))
check("...the title bar's own name and pill stand aside",
      not [t for t in title_items() if t.isVisible() and text_in(t)] and not (pill is not None and pill.isVisible()),
      repr([(text_in(t), t.isVisible(), t.parentItem().objectName()) for t in title_items()]))
check("the setup shows: the Split panel and the caption", visible("simpleSetup") and visible("simpleCaption")
      and not visible("simpleRunning") and not visible("simpleTopBar"))
check("the setup page's window is 16:9", wait_until(lambda: abs(win.width() / max(1, win.height()) - 16 / 9) < 0.01),
      f"{win.width()} x {win.height()} (was {before[0]} x {before[1]})")
check("...WinFrame holds the shape (corners only)", objs["WinFrame"]._aspect > 1.7 or not objs["WinFrame"].property("active"),
      str(objs["WinFrame"]._aspect))
grab("empty")

# ---- the setup ---------------------------------------------------------------------------------------------
ac.setOption("source", str(movie).replace("\\", "/"))
check("the movie is read", wait_until(lambda: ac.property("shapesState") != "looking" and bool(ac.property("movieFacts")), 30000),
      ac.property("movieFacts"))
o = ac.property("options")
check("a project folder beside the movie", o["project_dir"].endswith("/" + movie.stem + " 3D"), o["project_dir"])
ac.setOption("project_dir", str(project).replace("\\", "/"))
check("the title is Wikipedia's name for the film", wait_until(lambda: named("simpleTitle").property("text") == "Clip A", 10000),
      named("simpleTitle").property("text"))
# long titles fit at the smallest window (user, 2026-11-17): shrunk on one line, then two lines, never cut off
_t = named("simpleTitle")
_src = ac.property("options")["source"]
_cap, _panel = named("simpleCaption"), named("simpleSetup")
check("the setup is at the window's smallest size", win.width() <= win.minimumWidth() + 2 and win.height() <= win.minimumHeight() + 2,
      f"{win.width()} x {win.height()}, smallest {win.minimumWidth()} x {win.minimumHeight()}")
_was_info = dict(ac._info.get(_src, {}))
for _k, (_name, _lines, _min_px) in enumerate((("Clip A", 1, 30), ("The Hunger Games: Mockingjay – Part 1", 2, 24),
                                              ("Dr. Strangelove or: How I Learned to Stop Worrying and Love the Bomb", 2, 20))):
    ac._info[_src] = dict(_was_info, title=_name); ac.movieChanged.emit(); QTest.qWait(250)
    _px = _t.property("font").pixelSize()
    check(f"\"{_name[:28]}...\" whole, not cut off", not _t.property("truncated") and _t.property("text") == _name,
          f"truncated={_t.property('truncated')}")
    check(f"...at most {_lines} line{'s' if _lines > 1 else ''}, {_min_px} px or more ({_px} px)",
          _t.property("lineCount") <= _lines and _px >= _min_px,
          f"{_t.property('lineCount')} lines at {_px} px")
    _top = _cap.mapToScene(QPointF(0, 0)).y()
    check("...the caption stays in the window, clear of the panel and the name at the top",
          _top > named("simpleName").mapToScene(QPointF(0, named("simpleName").height())).y()
          and _cap.mapToScene(QPointF(_cap.width(), 0)).x() <= _panel.mapToScene(QPointF(0, 0)).x(),
          f"caption top {_top:.0f}")
    grab("long_title_%d" % _k)
ac._info[_src] = _was_info; ac.movieChanged.emit(); QTest.qWait(150)
check("the facts line, the year first", wait_until(lambda: str(named("simpleFacts").property("text")).startswith("2012"))
      and "640 × 360" in named("simpleFacts").property("text"), named("simpleFacts").property("text"))
check("the description and its credit", visible("simpleDescription") and "colour bars" in named("simpleDescription").property("text")
      and visible("simpleWikiCredit"), str(named("simpleDescription").property("text")))
check("no cover art in the clip: \"Add a poster\"", visible("simplePoster") and not visible("simplePosterImage"))
# a picture of the user's own: Studio keeps a copy, the original may go
from PySide6.QtGui import QImage, QColor
pic = tmp / "my poster.png"
im = QImage(400, 600, QImage.Format.Format_RGB32); im.fill(QColor("#8a5a2b")); im.save(str(pic))
ac.choosePoster(str(pic).replace("\\", "/"))
check("a chosen poster shows", wait_until(lambda: visible("simplePosterImage") and bool(ac.property("movieInfo")["poster"])),
      str(ac.property("movieInfo")["poster"]))
kept = ac.property("movieInfo")["poster"]
local = Path(QUrl(kept).toLocalFile())
check("...from Studio's own copy, in its folder", local.is_file() and Path(ss.CONFIG_DIR).resolve() in local.resolve().parents,
      str(local))
pic.unlink()
check("...and still there with the original gone", local.is_file())
check("no problems once the movie is in", list(ac.property("optionProblems")) == [], str(list(ac.property("optionProblems"))))
check("Quality starts on Balanced", named("simpleQuality").property("currentIndex") == 1)
# ---- the time estimate before a run (user, 2026-12-14: it follows the settings) ----
_est = lambda: ac.property("timeEstimate")  # noqa: E731
check("the time estimate shows once the movie is read", visible("simpleTimeEstimate")
      and str(named("simpleTimeEstimate").property("text")).startswith("About") and _est()["seconds"] > 0,
      str(named("simpleTimeEstimate").property("text")))
_t_v1 = _est()["seconds"]
ac.setOption("inpaint_engine", "v2"); QTest.qWait(100)
_t_v2 = _est()["seconds"]
ac.setOption("v2_steps", 6); QTest.qWait(100)
_t_v26 = _est()["seconds"]
check("...longer with V2, longer again at 6 steps", _t_v1 < _t_v2 < _t_v26, f"{_t_v1:.0f} < {_t_v2:.0f} < {_t_v26:.0f} s")
check("...its tip gives the stages", "Inpainting V2" in _est()["tip"] and "Depth maps" in _est()["tip"])
ac.setOption("v2_steps", 4); ac.setOption("inpaint_engine", "v1"); QTest.qWait(100)
check("Convert to 3D is glass too", find(named("simpleConvert"), lambda c: c.objectName() == "simpleConvertGlass").isVisible())
# ---- Inpaint Engine (user, 2026-12-14): V1 by default; V2 with its steps and offload ----
check("Inpaint Engine starts on V1, V2's box hidden", ac.property("options")["inpaint_engine"] == "v1"
      and bool(named("simpleEngine_v1").property("on")) and not visible("simpleV2Box"))
into_panel(named("simpleEngine_v2")); click(named("simpleEngine_v2"))
check("...a click on V2 picks it and shows its steps and offload", wait_until(lambda: ac.property("options")["inpaint_engine"] == "v2"
      and visible("simpleV2Box") and visible("simpleV2Offload")))
check("...4 steps by default", ac.property("options")["v2_steps"] == 4 and bool(named("simpleV2Steps_4").property("on")))
into_panel(named("simpleV2Steps_6")); click(named("simpleV2Steps_6"))
check("...6 steps as High quality", wait_until(lambda: ac.property("options")["v2_steps"] == 6 and bool(named("simpleV2Steps_6").property("on"))))
check("...offload Auto (MMGP streaming) by default, the plan line says so", ac.property("options")["v2_offload"] == "auto"
      and "MMGP streaming" in named("simpleV2Plan").property("text")
      and named("simpleV2Offload").property("currentText") == "Auto (MMGP streaming)", named("simpleV2Plan").property("text"))
ac.setOption("v2_offload", "Transformer only"); QTest.qWait(100)
check("...the drop-down follows the pick", named("simpleV2Offload").property("currentText") == "Transformer only")
for _k, _v in (("v2_offload", "auto"), ("v2_steps", 4), ("inpaint_engine", "v1")):
    ac.setOption(_k, _v)
QTest.qWait(100)
check("...back on V1, V2's box hides", not visible("simpleV2Box"))
# ---- Auto Mode's Liquid Glass (user, 2026-12-14: the default, even in Minimalist) ----
check("Studio Mode is Minimalist here (Liquid Glass off)", not shell.property("liquidGlass"))
_lg = find(named("simpleSetup"), lambda c: c.objectName() == "liquidGlass")
check("...Auto Mode's setup panel is Liquid Glass anyway, bending its own backdrop", _lg is not None and _lg.isVisible()
      and _lg.property("backdropItem") is not None and _lg.property("backdropItem").objectName() == "simpleGlassBack")
# (layer.enabled itself can't be read here: grab() turns every layer off for the offscreen pictures)
check("...the movie's title has its glass letters (GlassInk)", QQmlProperty.read(named("simpleTitle"), "layer.effect") is not None)
shell.setProperty("autoLiquidGlass", False); QTest.qWait(100)
check("...its switch off: the frosted panel back", not _lg.isVisible())
shell.setProperty("autoLiquidGlass", True); QTest.qWait(100)
check("...and on again", _lg.isVisible())
# ---- the setup page's motion (user, 2026-12-14): moving frames on by default, the entrance leaves every card shown ----
_mode = named("autoConvertMode")
check("Moving frames on by default; the page's motion on in the setup", bool(shell.property("autoBackdropMotion"))
      and bool(QQmlProperty.read(_mode, "motionOn")))
QQmlProperty.write(_mode, "intro", QQmlProperty.read(_mode, "intro") + 1)
_cards = []
_todo = [named("simpleSetup")]
while _todo:
    _it = _todo.pop()
    if _it.objectName() == "simpleCardGlass":
        _cards.append(_it.parentItem())
    _todo.extend(_it.childItems())
check("...an entrance settles every card in, fully shown", wait_until(lambda: all(abs(c.opacity() - 1) < 1e-3 for c in _cards), 6000)
      and len(_cards) >= 9, f"{len(_cards)} cards")
shell.setProperty("autoBackdropMotion", False); QTest.qWait(100)
check("...its switch off: still", not QQmlProperty.read(_mode, "motionOn"))
shell.setProperty("autoBackdropMotion", True); QTest.qWait(100)
check("3D output starts on Full SBS", ac.property("options")["final_layout"] == "Full SBS"
      and bool(named("simpleOutput_Full SBS").property("on")), ac.property("options")["final_layout"])
# four groups (user, 2026-11-17); the one holding the format in use open: only its formats show
check("...four output groups, SBS lit and open", all(named("simpleOutputGroup_" + g) is not None for g in ("SBS", "TB", "Anaglyph", "Extra"))
      and bool(named("simpleOutputGroup_SBS").property("on")) and bool(named("simpleOutputGroup_SBS").property("open"))
      and "Full SBS" in named("simpleOutputGroup_SBS").property("sub"))
check("...SBS's formats only: Full and Half SBS", named("simpleOutput_Half SBS") is not None and named("simpleOutput_Full TB") is None
      and named("simpleOutput_Red/Cyan") is None)
for _g, _shows, _hides in (("TB", "Half TB", "Full SBS"), ("Anaglyph", "Red/Cyan", "Half TB"), ("Extra", "Split L/R", "Amber/Blue")):
    into_panel(named("simpleOutputGroup_" + _g)) if "into_panel" in globals() else None
    click(named("simpleOutputGroup_" + _g))
    check(f"...a click on {_g} opens its formats, hides the others'", wait_until(lambda: named("simpleOutput_" + _shows) is not None
          and named("simpleOutput_" + _hides) is None and bool(named("simpleOutputGroup_" + _g).property("open"))))
check("...opening a group picks nothing", ac.property("options")["final_layout"] == "Full SBS")
click(named("simpleOutputGroup_Extra"))
check("...a click on the open one folds it away", wait_until(lambda: named("simpleOutput_Split L/R") is None
      and not named("simpleOutputGroup_Extra").property("open")))
_panel = named("simpleSetup")
check("the panel starts below the window's buttons", _panel.mapToScene(QPointF(0, 0)).y() >= named("captionMin").mapToScene(QPointF(0, named("captionMin").height())).y(),
      str(_panel.mapToScene(QPointF(0, 0)).y()))
check("Auto gamma on, under Auto depth", bool(ac.property("options")["auto_gamma"]) and shown("simpleAutoGamma") is not None)
o = ac.property("options")
check("encoding defaults: 10-bit MP4 maps, H.265 in an MP4, DNxHR off",
      (o["depth_format"], o["final_codec"], o["final_container"], o["dnxhr"]) == ("main10_mp4", "H.265", "MP4", False),
      str((o["depth_format"], o["final_codec"], o["final_container"], o["dnxhr"])))
# ---- Depth: Auto (the range, Mid) or one depth; Convergence: Auto (Average / Hybrid / Peak) or one position ----
check("Depth starts on Auto: the range, not the slider", visible("simpleRangeBox") and not visible("simpleDepth")
      and bool(named("simpleAutoDepth").property("checked")))
rs = named("simpleRange")
ac.setOption("auto_min", 14.0); ac.setOption("auto_max", 46.0); QTest.qWait(100)
check("...the range holds Min and Max", (round(QQmlProperty.read(rs, "first.value")), round(QQmlProperty.read(rs, "second.value"))) == (14, 46),
      f"{QQmlProperty.read(rs, 'first.value')}..{QQmlProperty.read(rs, 'second.value')}")
check("...the Mid box is the option's", str(named("simpleMid").property("text")).strip() in ("30", "30.0"),
      str(named("simpleMid").property("text")))
into_panel(named("simpleAutoDepth"))
click(named("simpleAutoDepth"))
check("Auto Depth off: one depth for every scene", wait_until(lambda: ac.property("options")["strength_mode"] == "fixed")
      and visible("simpleDepth") and not visible("simpleRangeBox"))
ac.setOption("disparity", 33.0); QTest.qWait(100)
check("...the slider follows the disparity", abs(QQmlProperty.read(named("simpleDepth"), "value") - 33) < 0.6,
      str(QQmlProperty.read(named("simpleDepth"), "value")))
grab("setup_fixed_depth")
into_panel(named("simpleAutoDepth"))
click(named("simpleAutoDepth"))
check("...and back on: Auto 3D's range", wait_until(lambda: ac.property("options")["strength_mode"] == "auto") and visible("simpleRangeBox"))
check("Convergence starts on Auto, Hybrid", visible("simpleConvMode") and named("simpleConvMode").property("currentIndex") == 1
      and not visible("simpleConvergence"))
seg = named("simpleConvMode")
into_panel(seg)
click(seg, x=seg.width() * 5 / 6)
check("...a click picks Peak", wait_until(lambda: ac.property("options")["convergence_mode"] == "Peak"))
into_panel(named("simpleAutoConv"))
click(named("simpleAutoConv"))
check("Auto Convergence off: Fixed, one slider", wait_until(lambda: ac.property("options")["convergence_mode"] == "Fixed")
      and visible("simpleConvergence") and not visible("simpleConvMode"))
into_panel(named("simpleAutoConv"))
click(named("simpleAutoConv"))
check("...and back on: the mode it had (Peak)", wait_until(lambda: ac.property("options")["convergence_mode"] == "Peak"))

# ---- the one 3D picture for Depth and Convergence (user, 2026-11-17: "the convergence slider animation", the
# depth one, connected, then "they both draw the same pop up") ----------------------------------------------------
pop = named("simpleConvPop")          # what the Convergence controls ask for (no picture of its own)
dpop = named("simpleDepthPop")        # ...the Depth controls
rpop = named("simpleReliefPop")       # the one picture
view = named("simpleRelief")
check("one picture: the two deciders draw nothing", pop is not None and dpop is not None and not pop.isVisible()
      and not dpop.isVisible() and named("simpleConvRelief") is None and named("simpleDepthRelief") is None)
# (the Peak click just above holds it open a moment, as it should: wait that out, the pointer off the panel)
QTest.mouseMove(win, QPoint(5, int(win.height()) - 5))
check("the picture: hidden until asked", rpop is not None and wait_until(lambda: not rpop.isVisible(), 5000))
ac.wantRelief()
check("...made for the movie's frame", wait_until(lambda: ac.property("reliefInfo").get("state") == "ready", 15000),
      str(ac.property("reliefInfo").get("state")))
QQmlProperty.write(pop, "hold", True)
check("...Convergence brings it up, left of the panel", wait_until(lambda: rpop.isVisible() and rpop.property("opacity") > 0.99)
      and rpop.mapToScene(QPointF(rpop.width(), 0)).x() <= named("simpleSetup").mapToScene(QPointF(0, 0)).x(),
      str(rpop.mapToScene(QPointF(0, 0))))
_at_conv = rpop.mapToScene(QPointF(0, 0))
check("...Convergence lit under it", rpop.property("lead") == "conv")
_peak = ac.property("reliefInfo")["peak"]
check("...Peak: the plane at this frame's near end", wait_until(lambda: abs(view.property("conv") - _peak) < 0.01),
      f"{view.property('conv')} vs {_peak}")
grab("relief_peak")
ac.setOption("convergence_mode", "Fixed"); ac.setOption("convergence", 0.1)
check("...Fixed 0.10: the plane glides there", wait_until(lambda: abs(view.property("conv") - 0.1) < 0.01),
      str(view.property("conv")))
ac.setOption("convergence", 0.9)
check("...Fixed 0.90", wait_until(lambda: abs(view.property("conv") - 0.9) < 0.01), str(view.property("conv")))
QQmlProperty.write(pop, "hold", False)
check("...hidden again", wait_until(lambda: not rpop.isVisible()))
ac.setOption("convergence", 0.5); ac.setOption("convergence_mode", "Peak"); QTest.qWait(50)

ac.setOption("strength_mode", "fixed"); ac.setOption("disparity", 5)
# (Fixed depth's slider is shorter than Auto's range: the panel, and with it the picture, sit a little differently --
# measure where Convergence brings it up in this layout, then hand over to Depth with it still showing)
QQmlProperty.write(pop, "hold", True)
wait_until(lambda: rpop.isVisible() and rpop.property("opacity") > 0.99); QTest.qWait(100)
_at_conv = rpop.mapToScene(QPointF(0, 0))
QQmlProperty.write(dpop, "hold", True)
QQmlProperty.write(pop, "hold", False)
check("...Depth brings up the SAME picture, in the same place", wait_until(lambda: rpop.isVisible() and rpop.property("opacity") > 0.99)
      and rpop.mapToScene(QPointF(0, 0)) == _at_conv and len(ac.property("reliefInfo").get("depths") or []) == 11,
      f"{rpop.mapToScene(QPointF(0, 0))} vs {_at_conv}")
check("...Depth lit under it", rpop.property("lead") == "depth")
check("...Depth 5: the second picture alone", wait_until(lambda: abs(view.property("at") - 1.0) < 0.01)
      and named("simpleDepthPopValue").property("text") == "Depth 5", f"{view.property('at')} {named('simpleDepthPopValue').property('text')}")
check("...its screen where Convergence puts it (Peak)", abs(view.property("conv") - pop.property("target")) < 0.01,
      f"{view.property('conv')} vs {pop.property('target')}")
grab("relief_depth_05")
ac.setOption("disparity", 47)
check("...Depth 47: between 45 and 50", wait_until(lambda: abs(view.property("at") - 9.4) < 0.01), str(view.property("at")))
QQmlProperty.write(pop, "hold", True)
check("...both at once: still the one picture", rpop.isVisible() and rpop.mapToScene(QPointF(0, 0)) == _at_conv)
QQmlProperty.write(pop, "hold", False)
ac.setOption("strength_mode", "auto")
check("...Auto: it shows Mid", wait_until(lambda: named("simpleDepthPopValue").property("text") == "Mid " + str(round(ac.property("options")["auto_mid"]))),
      named("simpleDepthPopValue").property("text"))
QQmlProperty.write(dpop, "hold", False)
check("...hidden again", wait_until(lambda: not rpop.isVisible()))
# ---- Gamma moves the same picture (user, 2026-11-19): the frame at the Depth in hand, drawn at each gamma ----
gpop = named("simpleGammaPop")


def idle_until(pred, ms=20000):
    """As the app waits: events, then a sleep -- the pictures are drawn on a worker, which QTest.qWait (holding
    Python's lock while it spins Qt's loop) all but stops."""
    end = time.time() + ms / 1000
    while time.time() < end:
        QGuiApplication.processEvents()
        if pred():
            return True
        time.sleep(0.02)
    return pred()


ac.setOption("auto_gamma", False); ac.setOption("gamma", 0.6); QTest.qWait(100)
QQmlProperty.write(gpop, "hold", True); gpop.ask()
check("Gamma brings up the same picture, Gamma lit", wait_until(lambda: rpop.isVisible() and rpop.property("lead") == "gamma"),
      str(rpop.property("lead")))
check("...drawn at each gamma", idle_until(lambda: ac.property("gammaReliefInfo").get("state") == "ready")
      and len(ac.property("gammaReliefInfo")["depths"]) == 9, str(ac.property("gammaReliefInfo").get("state")))
check("...the view shows the gamma pictures, at 0.60", idle_until(lambda: abs(view.property("depth") - 0.6) < 0.01
      and view.property("info").get("key") == ac.property("gammaReliefInfo").get("key")), str(view.property("depth")))
QTest.qWait(300)                                  # the pictures come off the provider
grab("relief_gamma_060")
ac.setOption("gamma", 2.4)
check("...Gamma 2.40: between 2.25 and 2.5", idle_until(lambda: abs(view.property("at") - 7.6) < 0.02),
      str(view.property("at")))
QTest.qWait(300)
grab("relief_gamma_240")
QQmlProperty.write(gpop, "hold", False)
ac.setOption("gamma", 1.0); ac.setOption("auto_gamma", True)
check("...hidden again", wait_until(lambda: not rpop.isVisible()))
ac.setOption("convergence_mode", "Hybrid"); QTest.qWait(50)
ac.setDepthAmount(0.45); QTest.qWait(100)
into_panel(named("simpleOutputGroup_Anaglyph")) if "into_panel" in globals() else None
click(named("simpleOutputGroup_Anaglyph"))
wait_until(lambda: named("simpleOutput_Amber/Blue") is not None)
QTest.qWait(300)                                  # the row slides open
into_panel(named("simpleOutput_Amber/Blue")) if "into_panel" in globals() else None
click(named("simpleOutput_Amber/Blue"))
check("a click on Amber/Blue picks it", ac.property("options")["final_layout"] == "Anaglyph Amber-Blue",
      ac.property("options")["final_layout"])
check("...Anaglyph now lit, saying Amber/Blue", bool(named("simpleOutputGroup_Anaglyph").property("on"))
      and named("simpleOutputGroup_Anaglyph").property("sub") == "Amber/Blue" and not named("simpleOutputGroup_SBS").property("on"))
grab("setup_output_anaglyph")
ac.setOption("final_layout", "Full SBS"); QTest.qWait(50)
grab("setup")

# ---- "Don't like this frame?": the movie's other good frames (user, 2026-11-16) ----------------------------
src = ac.property("options")["source"]
check("the backdrop's frames are picked on a worker", wait_until(lambda: len(ac.property("backdropChoices").get(src) or []) >= 2, 20000),
      str(ac.property("backdropChoices").get(src)))
choices = list(ac.property("backdropChoices").get(src) or [])
check("...the backdrop shows Studio's pick", choices and ac.property("backdropFrames").get(src) == choices[0],
      f"{ac.property('backdropFrames').get(src)} vs {choices[:1]}")
click(named("simpleOtherFrames"))
frame_pop = win.findChild(QObject, "simpleFramePopup")
check("the link opens the other frames", wait_until(lambda: frame_pop is not None and bool(frame_pop.property("opened"))))
QTest.qWait(1200)                     # the stills come off the provider's thread
grab("other_frames")
click(named("simpleFrameChoice_1"))
check("a click switches the backdrop to that frame", wait_until(lambda: ac.property("backdropFrames").get(src) == choices[1]),
      f"{ac.property('backdropFrames').get(src)} vs {choices[1] if len(choices) > 1 else None}")
check("...and the strip closes", wait_until(lambda: not frame_pop.property("opened")))
ac.chooseBackdrop(src, choices[0]); QTest.qWait(100)

# ---- the simplified theme picker: every palette, without leaving the mode --------------------------------
theme_pill = shown("simpleTheme")
into_panel(theme_pill)
click(theme_pill)
theme_pop = theme_pill.findChild(QObject, "simpleThemePopup")
QTest.qWait(400)                      # the popup grows in
check("the theme button opens the swatches", theme_pop is not None and bool(theme_pop.property("opened")))
was = shell.property("paletteIndex")
other = next(i for i in range(len(names)) if i != was)
sw = named("simpleThemeSwatch_%d" % other)
check("...one swatch per palette", sw is not None and sw.isVisible())
click(sw)
check("a swatch changes the colours", wait_until(lambda: shell.property("paletteIndex") == other, 3000), f"{was} -> {shell.property('paletteIndex')}")
grab("theme")
shell.setProperty("paletteIndex", was); QTest.qWait(300)
QQmlProperty.write(theme_pop, "visible", False); QTest.qWait(200)

# ---- Advanced settings: the drawer --------------------------------------------------------------------
# the foot of the panel (2026-11-17): Try a few scenes first, Advanced settings as quiet pills
check("Try 3 scenes first sits by Advanced", visible("simpleTryScenes")
      and "Try 3 scenes first" in text_in(named("simpleTryScenes")), text_in(named("simpleTryScenes")))
ac.setOption("trial_scenes", 1); QTest.qWait(50)
check("...one scene says so", "Try 1 scene first" in text_in(named("simpleTryScenes")), text_in(named("simpleTryScenes")))
ac.setOption("trial_scenes", 3); QTest.qWait(50)
# a finished test run of this movie beside the project: Open test scenes (user, 2026-12-14)
check("no Open test scenes before any test run", not visible("simpleOpenTests"))
_o = ac.property("options")
from studio.autoconvert.controller import movie_folder as _movie_folder, trial_project as _trial_project
# "<movie> (test)" (2026-12-14) beside the movie's own folder, inside the Output folder (2026-12-19)
_tdir = _trial_project(_movie_folder(_o["project_dir"], _o["source"]), _o["source"])
_tj = J.Journal.create(Options.from_dict(dict(_o, project_dir=_tdir, trial=True, trial_scenes=3)))
_tj.set_clips(["t1", "t2", "t3"]); _tj.finished(); _tj.save()
ac._refresh_resume(); QTest.qWait(150)
check("...a finished one shows it, for its 3 scenes", visible("simpleOpenTests")
      and "Open test scenes" in text_in(named("simpleOpenTests")) and ac.property("testScenes").get("scenes") == 3,
      str(ac.property("testScenes")))
_opened = []
_old_open = ac.openPath
ac.openPath = lambda path: _opened.append(path)
ac.openTestScenes()
ac.openPath = _old_open
check("...and opens its folder", _opened == [ac.property("testScenes")["folder"]], str(_opened))
import shutil as _sh
_sh.rmtree(_tdir, ignore_errors=True)                                    # just the test run's folder
ac._refresh_resume(); QTest.qWait(150)
check("...gone with it", not visible("simpleOpenTests"))
check("Enter converts on the setup", bool(win.findChild(QObject, "simpleKeyEnter").property("enabled")))
check("Space does nothing on the setup", not win.findChild(QObject, "simpleKeySpace").property("enabled"))
drawer = win.findChild(QObject, "autoConvertAdvanced")
click(named("simpleAdvanced"))
check("Advanced settings opens the panel", wait_until(lambda: bool(drawer.property("opened"))))
check("...the setup's tips are off under it (a tip stayed up over it, 2026-12-14)",
      named("autoConvertMode").property("tipsOff") is True)
_rows = [win.findChild(QObject, n) for n in ("advancedCodec", "advancedContainer", "advancedPreset", "advancedCrf", "advancedEncoder", "advancedAudio")]
_dr = drawer.property("contentItem")
check("...every encoding row inside the drawer", all(r is not None for r in _rows) and all(
      r.mapToItem(_dr, r.width(), 0).x() <= drawer.property("width") - 24 for r in _rows),
      str([round(r.mapToItem(_dr, r.width(), 0).x()) for r in _rows if r is not None]) + f" of {drawer.property('width'):.0f}")
check("...in the middle of the window", abs(drawer.property("x") + drawer.property("width") / 2 - win.width() / 2) < 2,
      f"x {drawer.property('x')} w {drawer.property('width')} win {win.width()}")
check("...the window behind it blurred", bool(QQmlProperty.read(mode, "layer.enabled")))
check("...its encoding: MP4 finished video, and no depth map choice (10-bit only, user 2026-12-19)",
      named("advancedContainer").property("currentIndex") == 0 and win.findChild(QObject, "advancedDepthFormat") is None)
ac.setOption("final_container", "MKV"); QTest.qWait(50)
check("...MKV picked follows", named("advancedContainer").property("currentIndex") == 1)
ac.setOption("final_container", "MP4"); ac.setOption("dnxhr", True); QTest.qWait(50)
check("...DNxHR on: the codec row stands aside", not named("advancedCodec").isEnabled())
ac.setOption("dnxhr", False); QTest.qWait(50)
check("...3D strength and convergence aren't in it any more (they're on the panel)",
      named("advancedStrength") is None and named("advancedConvergence") is None)
ac._take_options(Options.from_dict(dict(ac.property("options"), movie_shapes=["2.39:1", "1.85:1"],
                                        movie_shapes_for=ac.property("options")["movie_shapes_for"])))
QTest.qWait(200)
check("a size row for another shape", visible("advancedDcRes_1.85:1") and visible("advancedInpaintRes_1.85:1"))
check("...its picker says Quality's size", "Balanced" in str(button_in(named("advancedDcRes_1.85:1")).property("text")),
      str(button_in(named("advancedDcRes_1.85:1")).property("text")))
check("the new settings are there: part of the movie, test scenes, the 3D and the checks",
      all(named(n) is not None for n in ("advancedStart", "advancedEnd", "advancedTrialScenes", "advancedSmoothCuts",
                                           "advancedCheckScenes", "advancedHdrRetag", "advancedStereoTags")))
ac.setOption("start_time", "abc"); QTest.qWait(80)
check("...a start time that isn't one is said", any("Start time" in p for p in ac.property("optionProblems")),
      str(ac.property("optionProblems")))
ac.setOption("start_time", ""); QTest.qWait(50)
grab("advanced")
QQmlProperty.write(drawer, "visible", False); QTest.qWait(300)
check("closed", not drawer.property("visible"))
ac._take_options(Options.from_dict(dict(ac.property("options"), movie_shapes=["16:9"])))
QTest.qWait(100)

# ---- Convert: only what stops it shows -----------------------------------------------------------------
def mixed(source, project_dir, options, busy_fn=None, **_more):
    return [Check("tools", "FFmpeg and graphics driver", "ok", "Ready."),
            Check("hdr", "Colour", "warn", "This video is tagged HDR."),
            Check("models:stereocrafter", "StereoCrafter (Inpainting)", "fail",
                  "StereoCrafter isn't in your models folder: a 6.1 GB download.", "download:stereocrafter"),
            Check("disk", "Disk space", "ok", "Needs about 191 GB, 1.2 TB free on F:.")]


ac._preflight_run = mixed
click(named("simpleConvert"))
check("Convert with a problem: the sheet says what stops it",
      wait_until(lambda: visible("simpleBlockers") and len(ac.property("blockers")) == 1),
      str([b["title"] for b in ac.property("blockers")]))
check("...the note row isn't shown, and nothing started", ac.property("view") == "setup" and ac.property("state") in ("idle", ""),
      ac.property("state"))
grab("blockers")
ac._preflight_run = lambda *a, **k: [r for r in mixed(*a, **k) if r.state != "fail"]
ac.sequencer._adapters = {}           # no stage runs here: the run stops at once and says why
ac._retarget_fn = None
click(named("simpleConvert"))
check("Convert with none: it starts", wait_until(lambda: ac.property("view") == "progress"))
check("...and with no stages it waits for you, the problem sheet open",
      wait_until(lambda: ac.property("state") == "attention" and visible("simpleProblem")), ac.property("reason"))
grab("problem")

# ---- a made-up run: 24 scenes, the fixture's clips as each ---------------------------------------------
ac.stop(); QTest.qWait(100)
ac.dismiss(); QTest.qWait(100)
J_path = J.run_path(str(project))
if os.path.exists(J_path):
    os.remove(J_path)
opts = Options.from_dict(dict(ac.property("options"), order="per_stage"))
dirs = P.create(str(movie), str(project))["dirs"]
scenes = [f"{movie.stem}-Scene-{i:03d}" for i in range(1, 25)]
for i, sc in enumerate(scenes):
    shutil.copyfile(fixture_videos[i % len(fixture_videos)], os.path.join(dirs["source"], sc + ".mp4"))
j = J.Journal.create(opts)
j.begin_step(0); j.set_clips(scenes); j.finish_step(0)
# scenes 1-14 in 3D but scene 8 (its depth failed); 15-18 part done (depth + prepare); 19 on now; 20-24 waiting
for stage in CLIP_STAGES:
    for k, sc in enumerate(scenes):
        if k == 7:
            if stage == "depthcrafter":
                j.mark_clip(stage, sc, "failed", "Its frames couldn't be read (a damaged spot in the file).")
        elif k < 14 or (k < 18 and stage in ("depthcrafter", "prepare")):
            j.mark_clip(stage, sc, "done")
j.begin_step(1)                       # DepthCrafter's step, scene 19 next: the run is in hand
for k, sc in enumerate(scenes[:14]):
    if sc != scenes[7]:
        shutil.copyfile(fixture_videos[k % len(fixture_videos)],
                        os.path.join(dirs["merged"], f"{sc}_640_merged_full_sbs.mp4"))
# shown as the sequencer would publish a run in hand (no stage is driven here)
ac._journal = j
ac._run = {"state": "running", "stage": "Prepare", "reason": "", "summary": j.summary(), "busy": True}
ac.runChanged.emit()
ac._sync_view(); ac._sync_scenes(); QTest.qWait(600)
check("the run's page shows", visible("simpleRunning") and not visible("simpleSetup"))
check("...any shape while a run shows", objs["WinFrame"]._aspect == 0, str(objs["WinFrame"]._aspect))
sc_list = ac.property("scenes")
states = [s["state"] for s in sc_list]
check("24 scenes: 13 done, 1 kept in 2D, one now", (len(states), states.count("done"), states.count("failed"), states.count("now"))
      == (24, 13, 1, 1), str({k: states.count(k) for k in set(states)}))
pct = named("simplePercent").property("text")
check("the percentage", pct.endswith("%") and 0 < int(pct[:-1]) < 100, pct)
check("the line says what it's doing", "scene" in named("simpleDoing").property("text"), named("simpleDoing").property("text"))
check("Pause offered while running", visible("simplePause"))

# ---- each scene in its stage's colour, the legend, the line live, the engine bar (user, 2026-11-16) ----
def seg_color(i):
    """The colour a scene's bar shows: its fill's (each scene its own bar since 2026-11-17)."""
    fill = named("simpleSegFill_%d" % i)
    if fill is not None and fill.isVisible():
        return QQmlProperty.read(fill, "color").name()
    seg = named("simpleSeg_%d" % i)
    return QQmlProperty.read(seg, "color").name() if seg is not None else None


def seg_fill(i):
    """How far scene i's own bar is filled, 0..1."""
    fill, seg = named("simpleSegFill_%d" % i), named("simpleSeg_%d" % i)
    return 0.0 if fill is None or not fill.isVisible() else fill.width() / max(1.0, seg.width())


# the strip's colours come from Theme.strip (corrected 2026-11-17: readable on black)
_levels = QQmlProperty.read(named("autoConvertMode"), "levelColors")
_levels = _levels.toVariant() if hasattr(_levels, "toVariant") else _levels
STRIP = {k: (v.name() if hasattr(v, "name") else str(v).lower()) for k, v in dict(_levels).items()}
check("a merged scene is green", seg_color(0) == STRIP["merge"], str(seg_color(0)))
# each scene its own bar (2026-11-17): merged full, the 2D one empty, depth + its 3D settings two fifths
check("...a merged scene's bar full", abs(seg_fill(0) - 1) < 0.02, f"{seg_fill(0):.2f}")
check("...a scene kept in 2D: an empty bar", seg_fill(next(i for i, s in enumerate(ac.property("scenes")) if s["state"] == "failed")) == 0)
# (user, 2026-11-19) each step fills the whole bar in its colour, the next filling over it
check("...depth map + its 3D settings: the whole bar, white", abs(seg_fill(15) - 1) < 0.02, f"{seg_fill(15):.2f}")
check("...a scene not started: empty", seg_fill(23) == 0, f"{seg_fill(23):.2f}")
check("a scene with only its depth map is white", seg_color(15) == STRIP["depth"], str(seg_color(15)))
def fill_color(i):
    """The colour of the step the scene in hand is on: its fill over the bar, shown or not yet."""
    return QQmlProperty.read(named("simpleSegStep_%d" % i), "color").name()


def step_fill(i):
    """How far the step in hand has filled scene i's bar, 0..1."""
    st, seg = named("simpleSegStep_%d" % i), named("simpleSeg_%d" % i)
    return 0.0 if st is None or not st.isVisible() else st.width() / max(1.0, seg.width())


# the scene in hand: outlined, its bar filling in its stage's colour (empty until the stage reports)
_outline = [c for c in named("simpleSeg_18").childItems() if QQmlProperty.read(c, "border.width") == 2]
check("the scene being worked on: its stage's colour, outlined", fill_color(18) == STRIP["depth"] and _outline,
      str(fill_color(18)))
# each stage counts every scene that has reached it (user, 2026-12-20): Depth map holds the merged ones too
_order = ["", "depth", "splat", "inpaint", "merge"]
_reached = {lv: sum(1 for s in ac.property("scenes") if s["state"] != "failed"
                    and _order.index(s.get("level") or "") >= _order.index(lv)) for lv in _order[1:]}
check("the legend counts each colour", "Merged  13" in text_in(named("simpleLegend_merge"))
      and _reached["depth"] > 13 and f"Depth map  {_reached['depth']}" in text_in(named("simpleLegend_depth"))
      and f"Splatted  {_reached['splat']}" in text_in(named("simpleLegend_splat"))
      and "Kept in 2D  1" in text_in(named("simpleLegend_failed")),
      " | ".join(text_in(named("simpleLegend_" + k)) for k in ("merge", "depth", "failed")))
check("the stage in words", "Creating depth map..." in named("simpleDoing").property("text")
      and "scene 19 of 24" in named("simpleDoing").property("text"), named("simpleDoing").property("text"))
# what the sequencer's look shows while DepthCrafter works: scenes 19 and 20 have their maps already
seq = ac.sequencer
old_live, old_journal = seq.live, seq._journal
seq._journal = j
seq.live = lambda: {"stage": "depthcrafter", "clips": scenes[18:], "done": {scenes[18], scenes[19]}}
ac._sync_scenes(); QTest.qWait(300)
check("...live: the line moves on before the stage ends", "scene 21 of 24" in named("simpleDoing").property("text"),
      named("simpleDoing").property("text"))
check("...and the finished ones turn white, the whole bar", seg_color(19) == STRIP["depth"] and abs(seg_fill(19) - 1) < 0.02
      and fill_color(20) == STRIP["depth"], f"{seg_color(19)} {seg_fill(19):.2f} {fill_color(20)}")
seq.live, seq._journal = old_live, old_journal
ac._sync_scenes(); QTest.qWait(200)
# for the picture, every colour: scene 15 splatted, 16 inpainted too
j.mark_clip("splatting", scenes[14], "done"); j.mark_clip("splatting", scenes[15], "done")
j.mark_clip("inpainting", scenes[15], "done")
ac._sync_scenes(); QTest.qWait(200)
check("splatted is blue, inpainted rose", seg_color(14) == STRIP["splat"] and seg_color(15) == STRIP["inpaint"],
      f"{seg_color(14)} {seg_color(15)}")
# a TensorRT engine being built: a little bar of its own
import types as _types
_engine = {"label": "UNet", "phase": "Building engine", "fraction": 0.4, "started": time.time() - 150}
_old_trt = sys.modules.get("pipelines.trt_unet")
sys.modules["pipelines.trt_unet"] = _types.SimpleNamespace(build_state=lambda: dict(_engine))
ac._read_engine(); QTest.qWait(200)
check("an engine build shows its bar", shown("simpleEngine") is not None
      and "UNet" in text_in(shown("simpleEngine")) and "40%" in text_in(shown("simpleEngine")),
      text_in(shown("simpleEngine")) if shown("simpleEngine") else "hidden")
grab("engine")
_engine.clear()
ac._read_engine(); QTest.qWait(200)
check("...gone when it ends", shown("simpleEngine") is None)
if _old_trt is not None:
    sys.modules["pipelines.trt_unet"] = _old_trt
else:
    sys.modules.pop("pipelines.trt_unet", None)
# the top: no glass bar, Auto Mode's tips centred; the title bottom right (user, 2026-11-17)
_bar = named("simpleTopBar")
check("no frosted bar over the top any more", find(_bar, lambda c: c.objectName() == "glassFill") is None)
shell.setProperty("showTips", True); QTest.qWait(150)       # off for the rest of the check (Settings > Show Tips)
_tip = named("simpleTips")
_tip_text = text_in(_tip) if _tip is not None else ""
_tl, _trt = _tip.mapToScene(QPointF(0, 0)).x(), _tip.mapToScene(QPointF(_tip.width(), 0)).x()
_nr = named("simpleName").mapToScene(QPointF(named("simpleName").width(), 0)).x()
check("an Auto Mode tip at the top, between the name and the pills, whole", _tip is not None and _tip.isVisible()
      and "TIP" in _tip_text and _tl > _nr and _trt < named("simpleStudioMode").mapToScene(QPointF(0, 0)).x() - 20
      and not find(_tip, lambda c: c.objectName() == "tipText").property("truncated"), _tip_text)
_title = named("simpleRunTitle")
_tr = _title.mapToScene(QPointF(_title.width(), 0))
_strip = named("simpleStrip").mapToScene(QPointF(named("simpleStrip").width(), 0))
check("the title bottom right, above the strip", _tr.x() > win.width() * 0.7 and abs(_tr.x() - _strip.x()) < 3
      and _strip.y() - 120 < _tr.y() < _strip.y(), f"title right {_tr.x():.0f} y {_tr.y():.0f}; strip right {_strip.x():.0f} y {_strip.y():.0f}")
check("...the movie's title, whole", "CLIP A" in str(_title.property("text")).upper() and not _title.property("truncated"))
grab("running")
shell.setProperty("showTips", False); QTest.qWait(100)
check("...and no tip with Show Tips off", not named("simpleTips").isVisible())
# the run's buttons sit under the top bar; the time under the legend (user, 2026-11-16)
check("the run's buttons sit under the top bar", named("simpleRunButtons").mapToScene(QPointF(0, 0)).y()
      >= named("simpleTopBar").mapToScene(QPointF(0, named("simpleTopBar").height())).y())
check("the time left is under the legend", shown("simpleTimeLeft") is None
      or shown("simpleTimeLeft").mapToScene(QPointF(0, 0)).y() > named("simpleLegend_waiting").mapToScene(QPointF(0, 0)).y())
# the live time left (user, 2026-12-14): from the estimate until the run has timed a stage, counting down between
# the run's updates, held while paused
_pg = named("autoConvertMode")
_prior = ac._run_prior(j)
check("the run's time left starts from the estimate", _prior is not None and ac.property("runFacts").get("left_s", -1) >= 0,
      f"prior {_prior and round(_prior['seconds'])}, left_s {ac.property('runFacts').get('left_s')}")
_b0 = _pg.property("baseLeft")
_t0 = str(shown("simpleTimeLeft").property("text")) if shown("simpleTimeLeft") else ""
_pg.setProperty("sinceBase", max(0.0, _b0 - 30) * 1000.0); QTest.qWait(100)   # running since the figure: 30 s left
_t1 = str(shown("simpleTimeLeft").property("text")) if shown("simpleTimeLeft") else ""
check("...and counts down between the run's updates", _b0 > 90 and abs(_pg.property("leftNow") - 30) < 1
      and _t0.startswith("about ") and _t1 == "less than a minute left", f"{_b0:.0f} s: {_t0!r} -> {_t1!r}")
from PySide6.QtCore import QObject as _QObject
_tk = _pg.findChild(_QObject, "simpleLeftTicker")
check("...ticking once a minute", _tk is not None and _tk.property("interval") == 60000)
_pg.setProperty("sinceBase", 0.0)
# while DepthCrafter reports how far through its scene: the scene's % on the left, the whole movie's right
_js = objs["JobStats"]
_js._stage, _js._chunks, _js._done, _js._chunk, _js._part = "depthcrafter", 4, 1, 2, 0.5
_js.changed.emit(); QTest.qWait(150)
# one big number, the whole movie's (2026-11-17); the scene's small beside the words
check("the big number is the whole movie's", str(named("simplePercent").property("text")) != "37%"
      and str(named("simplePercentLabel").property("text")) == "the whole movie", str(named("simplePercent").property("text")))
_jt = ac._journal._options.trial                  # (.options is a copy)
ac._journal._options.trial = True; ac.runChanged.emit()
QTest.qWait(100)
check("...a test run's: these N test scenes", str(named("simplePercentLabel").property("text")) == f"these {ac.property('runFacts').get('scenes')} test scenes",
      str(named("simplePercentLabel").property("text")))
ac._journal._options.trial = _jt; ac.runChanged.emit()
QTest.qWait(100)
check("...the scene's small beside the words", visible("simpleScenePercent")
      and str(named("simpleScenePercent").property("text")) == "this scene 37%", str(named("simpleScenePercent").property("text")))
grab("running_scene")
_js._stage = ""; _js.changed.emit(); QTest.qWait(100)
_now_i = next(i for i, s in enumerate(ac.property("scenes")) if s["state"] == "now")
_js._stage, _js._chunks, _js._done, _js._chunk, _js._part = "depthcrafter", 4, 1, 2, 0.5
_js.changed.emit(); QTest.qWait(150)
_with = step_fill(_now_i)
_js._stage = ""; _js.changed.emit(); QTest.qWait(100)
check("the scene in hand's step fills its bar as it goes (37 %), over the step before", abs(_with - 0.37) < 0.02
      and step_fill(_now_i) == 0, f"{_with:.3f} then {step_fill(_now_i):.3f}")
check("...and gone when no stage reports", not visible("simpleScenePercent"))
check("no theme picker on the running page", shown("simpleTheme") is None)
# one main action, the rest in the More menu (2026-11-17): Pause now says what it costs
check("Pause now isn't on the bar", not visible("simplePauseNow"))
_menu = win.findChild(QObject, "simpleMoreMenu")      # a Popup: not in the item tree
click(named("simpleMore")); QTest.qWait(250)
_pn = find(QQmlProperty.read(_menu, "contentItem"), lambda c: c.objectName() == "simplePauseNow") if _menu else None
check("More opens its menu with Pause now", bool(_menu and _menu.property("opened")) and _pn is not None and _pn.isVisible())
check("...which says what it costs", _pn is not None and "Stops at once" in text_in(_pn), text_in(_pn) if _pn else "")
# the keys: Qt's Shortcut doesn't take synthesized key clicks offscreen (tried on a bare window), so each one
# is checked to be on when it should be, then fired as the key would (its activated signal)
def key(name):
    sc = win.findChild(QObject, name)
    on = bool(sc is not None and sc.property("enabled"))
    if on:
        QMetaObject.invokeMethod(sc, "activated")
    QTest.qWait(200)
    return on

grab("more_menu")
check("Esc is on", key("simpleKeyEscape"))
check("Esc closes the menu", not _menu.property("opened"))
# the keyboard: the arrows walk the strip from the scene in hand, Esc closes the card, Space pauses
check("Right is on while running", key("simpleKeyRight"))
check("Right opens the scene being worked on", visible("simpleSceneCard") and "Scene 19" in text_in(named("simpleSceneCard")),
      text_in(named("simpleSceneCard")))
key("simpleKeyRight")
check("...and the next", "Scene 20" in text_in(named("simpleSceneCard")), text_in(named("simpleSceneCard")))
key("simpleKeyEscape")
check("Esc closes the card", not visible("simpleSceneCard"))
_paused = []
_old_pause = ac._seq.pause
ac._seq.pause = lambda: _paused.append(1)
check("Space is on while running", key("simpleKeySpace"))
check("Enter is off while running", not win.findChild(QObject, "simpleKeyEnter").property("enabled"))
ac._seq.pause = _old_pause
check("Space pauses after this scene", _paused == [1], str(_paused))
strip = named("simpleStrip")
click(strip, x=(7.5 / 24) * strip.width())
check("a click on a scene opens its card", visible("simpleSceneCard"))
card_text = " ".join(str(c.property("text")) for c in [find(named("simpleSceneCard"), lambda c: "kept in 2D" in str(c.property("text") or ""))] if c is not None)
check("...the kept-in-2D scene's, with why", "kept in 2D" in card_text, card_text)
grab("scene_card")
click(strip, x=(7.5 / 24) * strip.width())
check("a second click closes it", not visible("simpleSceneCard"))
# ...and a click anywhere else closes it too (user, 2026-12-19); one on the card itself leaves it open
click(strip, x=(7.5 / 24) * strip.width())
_card = named("simpleSceneCard")
click(_card, x=_card.width() - 24, y=_card.height() - 12)          # its empty corner, nothing there takes it
check("a click on the open card leaves it open", visible("simpleSceneCard"))
QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(int(win.width() * 0.5), int(win.height() * 0.42)))
QTest.qWait(250)
check("a click on the frame, away from the card, closes it", not visible("simpleSceneCard"))
# the name black over a light top of the frame, white over a dark one, as the window's caption (user, 2026-12-19)
_was = (list(ac._header_dark), ac._motion)
ac._motion = False
ac._header_dark = [True, True]; ac.headerChanged.emit(); QTest.qWait(600)
_ink = QQmlProperty.read(shown("simpleName"), "color").name()
ac._header_dark = [False, False]; ac.headerChanged.emit(); QTest.qWait(600)
check("the name turns black over a light top, white again over a dark one",
      _ink == "#141414" and QQmlProperty.read(shown("simpleName"), "color").name() == "#ffffff",
      f"{_ink} / {QQmlProperty.read(shown('simpleName'), 'color').name()}")
ac._header_dark, ac._motion = _was; ac.headerChanged.emit()
click(button_in(named("simpleViewFinished")) or named("simpleViewFinished"))
check("View finished 3D scenes opens their page", wait_until(lambda: visible("simpleFinished") and not visible("simpleRunning")))
check("...with every finished scene", QQmlProperty.read(named("simpleCarousel"), "count") == 13,
      str(QQmlProperty.read(named("simpleCarousel"), "count")))
QTest.qWait(1200)                     # the thumbnails come off a worker
grab("finished")
click(button_in(named("simpleBack")) or named("simpleBack"))
check("Back returns to the run", visible("simpleRunning"))

# ---- Studio Mode leaves the run as it is -------------------------------------------------------------------
check("the run's top bar shows, the Split panel doesn't", visible("simpleTopBar") and not visible("simpleSetup"))
check("Enter Studio Mode is in the top bar", shown("simpleStudioMode") is not None)
click(shown("simpleStudioMode"))
check("Studio Mode: the mode closes", wait_until(lambda: not mode.isVisible()))
check("...the window gets back the size it had", wait_until(lambda: abs(win.width() - before[0]) <= 2 and abs(win.height() - before[1]) <= 2),
      f"{win.width()} x {win.height()} vs {before[0]} x {before[1]}")
check("...the run untouched", ac.property("state") == "running" and ac.property("view") == "progress")
ac.setSimpleMode(True); QTest.qWait(200)
check("back in: the run's page again", visible("simpleRunning"))
ac.setSimpleMode(False); QTest.qWait(200)

# ---- the stage pages' own dialogs stay shut while Auto Convert drives -------------------------------------
# No stage runs: each controller's signal is emitted here, as the stage emits it, with AutoConvert.driving
# on (the run's state as the sequencer would publish it) and off. The adapters aren't driving, so they
# answer nothing; the dialog opened with driving off is closed (its safe answer, harmless with no job).
prompt_dlg = win.findChild(QObject, "prompt")
check("the window's PromptDialog is there, nothing asked yet", prompt_dlg is not None and not prompt_dlg.property("asking"))
real_run = dict(ac._run)


def set_driving(on):
    ac._run = dict(real_run, busy=bool(on))
    ac.runChanged.emit(); QTest.qWait(50)


gated = [("Scene Cut's message", "Success",
          lambda: objs["SceneCut"].message.emit("info", "Success", "Done! Found 4 scenes.\nTook 1 s.")),
         ("DepthCrafter's prompt", "Resume From Latent Checkpoint?",
          lambda: objs["DepthCrafter"].promptRequested.emit("Resume From Latent Checkpoint?", "Resume?", True)),
         ("Merging's message", "Merging",
          lambda: objs["Merging"].message.emit("error", "Merging", "The merging engine could not be loaded.")),
         ("Merging's missing originals", "No original for some clips",
          lambda: objs["Merging"].missingOriginals.emit("No original for some clips", "No original for X."))]
for label, title, emit in gated:
    set_driving(True)
    check("AutoConvert.driving reads true", bool(ac.property("driving")))
    emit(); QTest.qWait(150)
    check(f"{label}: no dialog while Auto Convert drives", not prompt_dlg.property("asking"))
    set_driving(False)
    emit(); QTest.qWait(150)
    check(f"{label}: the dialog opens when it doesn't", bool(prompt_dlg.property("asking"))
          and prompt_dlg.property("title") == title, repr(prompt_dlg.property("title")))
    QMetaObject.invokeMethod(prompt_dlg, "close")
    check(f"{label}: ...and closes", wait_until(lambda: not prompt_dlg.property("asking")
                                                 and not prompt_dlg.property("visible")))
ac._run = real_run
ac.runChanged.emit(); QTest.qWait(50)

# ---- the end credits kept in 2D (user, 2026-12-27) ---------------------------------------------------------
was_nav, was_credits = ac._run, ac._credits_fn
ac._credits_fn = lambda *a, **k: [(1.0, 2.0)]
box = win.findChild(QObject, "simpleCredits2d")
check("the setup page has the End Credits box, off", box is not None and not box.property("checked"))
ac.setOption("credits_2d", True)
check("ticked: they're looked for and the line says where", wait_until(lambda: "They stay in 2D" in
      str(win.findChild(QObject, "simpleCreditsFound").property("text"))), ac.property("creditsText"))
check("...and the box follows", bool(box.property("checked")))
ac.setOption("credits_2d", False)
check("off again: no line", wait_until(lambda: win.findChild(QObject, "simpleCreditsFound").property("text") == ""))
ac._credits_fn = was_credits

# ---- a scene that failed: offered for two minutes, then asked about before the join (user, 2026-12-27) ----
bad = scenes[7]
ac.setSimpleMode(True); QTest.qWait(400)          # the card and the pop-up are the simple page's
ac._run = dict(real_run, busy=True, state="running", offer_waits=True, offers=[
    {"clip": bad, "stage": "splatting", "error": "Out of memory.", "until_ms": (time.time() + 90) * 1000}])
ac.runChanged.emit(); QTest.qWait(300)
check("a failed scene is offered on the page", visible("sceneOffer"), named("sceneOfferTitle").property("text"))
check("...by its number", "Scene 8 " in named("sceneOfferTitle").property("text"))
left = named("sceneOfferTime").property("text")
check("...with the time left", "1:2" in left or "1:30" in left, left)
QTest.qWait(1300)
check("...counting down while the run waits", named("sceneOfferTime").property("text") != left)
grab("offer")
said = []
ac._seq.redoOffered = lambda: said.append("redo")
ac._seq.leaveOffered = lambda: said.append("leave")
click(named("sceneOfferRedo")); click(named("sceneOfferLeave"))
check("its buttons answer", said == ["redo", "leave"], str(said))
ac._run = dict(real_run, busy=False, state="attention", asking=True, reason="1 scene couldn't be converted to 3D.")
ac.runChanged.emit()
pop = win.findChild(QObject, "failedScenes")
check("before the join: the pop-up opens by itself", wait_until(lambda: bool(pop.property("opened"))))
def popped(n): return find(pop.property("contentItem"), lambda c: c.objectName() == n)
check("...and lists the scene", popped("failedScenesList").property("count") == 1
      and "1 scene" in popped("failedScenesTitle").property("text"), popped("failedScenesTitle").property("text"))
grab("failed")
click(popped("failedScenesLater"))
check("Decide later: the page's panel stays, with the way back", wait_until(lambda: not pop.property("visible")
      and visible("simpleProblem") and visible("simpleProblemScenes") and not visible("simpleProblemResume")))
click(named("simpleProblemScenes"))
check("...which opens it again", wait_until(lambda: bool(pop.property("opened"))))
ac._run_failed_again = lambda: said.append("again")
ac._seq.keepIn2D = lambda: said.append("keep")
click(popped("failedScenesAgain")); click(popped("failedScenesKeep"))
check("its buttons answer", said[2:] == ["again", "keep"], str(said))
ac._run = real_run
ac.runChanged.emit()
check("it closes when the run goes on", wait_until(lambda: not pop.property("visible")))
ac.setSimpleMode(False); QTest.qWait(200)

mine = [w for w in warns if "AutoConvert" in w or "autoConvert" in w]
check("no QML warning from Auto Convert", not mine, "; ".join(mine[:5]))
check("no QML warnings or errors at all", not warns, "; ".join(warns[:5]))
check("the run file is in the temp project only", str(project).startswith(str(tmp)))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
check("real last_jobs.json unchanged", h0 == h1)
print("FAILED:" if fails else "ALL OK", fails)
print("PNGs in", OUT)
_fixtures.exit_now(1 if fails else 0)
