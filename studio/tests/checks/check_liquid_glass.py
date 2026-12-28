"""Liquid Glass (user, 2026-11-29; prototypes/liquid_glass_lab): the theme popout's switch turns the sections,
the stage key and the filled buttons into refractive glass over a backdrop Studio draws. Off by default and
then nothing of it is made (no backdrop texture in video memory); on, the sections go see-through over
their glass, the backdrop shows the picked texture, Frosted Glass makes way; while a job runs (Theme.calm)
the glass follows no pointer. Offscreen: Qt's software renderer draws no ShaderEffect, so this checks the
wiring, not the pixels (the lab's README has the frame count from a real window). Configs redirected.
"""
import os, sys, tempfile, hashlib, time
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
import _fixtures  # noqa: E402  -- exit_now
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from PySide6.QtCore import QCoreApplication, QEventLoop, QPoint, QPointF, Qt, QObject, QMetaObject
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtQml import QQmlEngine, QQmlExpression
from PySide6.QtTest import QTest
from studio import app as A

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
warnings = []
engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
win = engine.rootObjects()[0]
win.show()
fails = []


def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok:
        fails.append(label)


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)


def find_all(it, pred, out=None):
    out = [] if out is None else out
    for c in it.childItems():
        if pred(c):
            out.append(c)
        find_all(c, pred, out)
    return out


ctx = QQmlEngine.contextForObject(win)


def js(expr):
    e = QQmlExpression(ctx, win, expr)
    v = e.evaluate()
    return v[0] if isinstance(v, tuple) else v


def centre(item):
    p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    return QPoint(int(p.x()), int(p.y()))


pump(1.5)
root = win.contentItem().parentItem() or win.contentItem()
shell = objs["Shell"]
backdrop = find_all(root, lambda c: c.objectName() == "liquidBackdrop")
check("the backdrop is in the window", len(backdrop) == 1)
backdrop = backdrop[0]


def sections():
    return find_all(root, lambda c: c.isVisible() and c.metaObject().className().startswith(("Section_", "FoldSection_")))


def section_titles():
    """(title, its section) for every visible Section / FoldSection title"""
    out = []
    for t in find_all(root, lambda c: c.objectName() == "sectionTitle" and c.isVisible()):
        sec = t.parentItem()
        while sec is not None and not sec.metaObject().className().startswith(("Section_", "FoldSection_")):
            sec = sec.parentItem()
        if sec is not None and sec.isVisible() and sec.width() > 0:
            out.append((t, sec))
    return out


def title_side(t, sec):
    """where the title sits across its section: its centre, 0 = the section's left edge, 1 = its right"""
    x = t.mapToScene(QPointF(t.width() / 2, 0)).x() - sec.mapToScene(QPointF(0, 0)).x()
    return x / sec.width()


def glasses(visible=True):
    return find_all(root, lambda c: c.objectName() == "liquidGlass" and (c.isVisible() or not visible))


# ---- off (the default) ----
check("off by default", shell.property("liquidGlass") is False and js("Theme.liquid") is False)
check("...nothing of it is made: no backdrop source, no glass shown",
      js("Theme.liquidSharp === null && Theme.liquidSoft === null") is True and not backdrop.isVisible()
      and not glasses(), f"{len(glasses())} glass shown")
secs = sections()
check("...the sections are solid", bool(secs) and all(s.property("color").alpha() == 255 for s in secs),
      f"{len(secs)} sections")
_ts = section_titles()
check("...section titles as before: the heading font, set to the left (user: the picked face only under the glass)",
      bool(_ts) and all(t.property("font").family() == js("Theme.headingFont") and title_side(t, s) < 0.5
                        for t, s in _ts),
      f"{len(_ts)} titles, {sorted({t.property('font').family() for t, _ in _ts})}")

# ---- on ----
shell.setProperty("liquidTexture", "gradient"); shell.setProperty("liquidGradient", "moss-light")
shell.setProperty("liquidGlass", True); pump(1.0)
check("on: Theme.liquid follows the switch", js("Theme.liquid") is True)
check("...the backdrop shows, with its sharp and blurred sources",
      backdrop.isVisible() and js("Theme.liquidSharp !== null && Theme.liquidSoft !== null") is True)
check("...the textured gradients' mode (8), no patterns any more", backdrop.property("mode") == 8,
      str(backdrop.property("mode")))
secs = sections()
check("...the sections go see-through over their glass",
      bool(secs) and all(s.property("color").alpha() == 0 for s in secs))
gl = glasses()
in_sections = [g for g in gl if g.parentItem() in secs]
check("...each section shown has its glass", len(in_sections) >= len(secs), f"{len(in_sections)} / {len(secs)}")
key = find_all(root, lambda c: c.objectName() == "stageKey" and c.isVisible())
check("...the stage key is glass", bool(key) and any(g.parentItem() is key[0] for g in gl))
check("...the ground is the thinned tint", abs(js("Theme.groundAlpha") - js("Theme.liquidGroundKeep")) < 1e-6)
check("...text on bare ground gets the thicker bed", js("Theme.bedAlpha") > 0.5, f"{js('Theme.bedAlpha'):.2f}")
check("...Frosted Glass makes way", js("Theme.glass") == 0)

# the glass sits where it is drawn
g0 = in_sections[0]
o = g0.property("origin")
# the shader's own top-left: the card's less the margin round it for its shadow (floating cards, 2026-12-03)
p = g0.mapToItem(backdrop, QPointF(-g0.property("margin"), -g0.property("margin")))
check("...a section's glass knows where it sits on the backdrop",
      abs(o.x() - p.x()) < 1.5 and abs(o.y() - p.y()) < 1.5, f"{o.x():.0f},{o.y():.0f} vs {p.x():.0f},{p.y():.0f}")

# the pointer: followed while idle, not while a job runs
QTest.mouseMove(win, centre(g0)); pump(0.5)
QTest.mouseMove(win, centre(g0) + QPoint(12, 4)); pump(0.6)
check("idle: hovering a section lights its glass", g0.property("hoverAmt") > 0.9, f"{g0.property('hoverAmt'):.2f}")
js("Theme.calm = true"); pump(0.3)
m0 = g0.property("mouse")
QTest.mouseMove(win, centre(g0) + QPoint(-30, 10)); pump(0.4)
m1 = g0.property("mouse")
check("job running: the glass is still -- no highlight, the pointer not followed",
      g0.property("hoverAmt") == 0 and m0 == m1, f"hover {g0.property('hoverAmt')}")
js("Theme.calm = false"); pump(0.3)

# ---- the Apple look (user, 2026-11-29): the only one since 2026-12-03 (the Lab look: "that's trash") ----
kg = [g for g in glasses() if g.parentItem() is key[0]]
_top = win.contentItem().parentItem() or win.contentItem()
check("one look: no Look switch, no Calm Behind Text switch, no Lab look left in Theme or Shell",
      not find_all(_top, lambda c: c.objectName() in ("liquidStyle", "liquidCalmTextSwitch"))
      and js("typeof Theme.liquidStyle") == "undefined" and js("typeof Theme.liquidApple") == "undefined"
      and shell.property("liquidStyle") is None and shell.property("liquidCalmText") is None)
_kfx0 = [c for c in kg[0].childItems() if c.metaObject().className().startswith("QQuickShaderEffect")] if kg else []
check("...the stage key is clear glass: a capsule, transparent -- no tint, no white haze, no sheen (user, 2026-12-03) "
      "-- and its labels not magnified or bowed, bent only at the rim (user, 2026-12-04)",
      bool(kg) and abs(kg[0].property("radius") - kg[0].height() / 2) < 0.6 and kg[0].property("tintAmount") == 0
      and bool(_kfx0) and _kfx0[0].property("veil") == 0 and _kfx0[0].property("sheen") == 0
      and kg[0].property("magnify") == 0 and kg[0].property("curve") == 0,
      f"r {kg[0].property('radius') if kg else '-'} tint {kg[0].property('tintAmount') if kg else '-'}")
g0 = [g for g in glasses() if g.parentItem() in sections()][0]
# after the user's recording of iOS's glass folders (2026-12-02): not "uniformly reflective and bubbly" --
# a thin rim line gathered toward the light, no inner shade, a white veil, no colour fringe
fx0 = [c for c in g0.childItems() if c.metaObject().className().startswith("QQuickShaderEffect")][0]
# the user's own lab settings (2026-12-02, "i like these settings"): no tint, deep soft rim, bowed top, a
# little fringe, half frost, a thin gathered rim line, corners 35
# text clear of the round corners (user, 2026-12-03): a section's content further in under the Apple look
sec0 = [g.parentItem() for g in glasses() if g.parentItem() in sections()][0]
col0 = [c for c in sec0.childItems() if c.metaObject().className().startswith(("QQuickColumnLayout", "QQuickGridLayout"))]
check("...its sections' text sits clear of the round corners (24 px in, not 14)",
      js("Theme.sectionInset") == 24 and bool(col0) and col0[0].x() == 24, str(col0[0].x() if col0 else "-"))
# flat as the stage key (user, 2026-12-20: "flat, like the stage glass sliders" ... "dont have a 3D roundness"): a
# thin 12 px rim, no lens curve, no magnify, no sheen, no shading inside -- the rim alone bends
check("...the user's settings, flat: no tint, a thin 12 px rim, no curve, magnify, sheen or shade, fringe 0.43, "
      "frost from the dial, thin rim line, corners 35",
      fx0.property("tintAmount") == 0 and fx0.property("bevel") == 12 and fx0.property("curve") == 0
      and fx0.property("magnify") == 0 and fx0.property("refraction") > 0.1 and fx0.property("sheen") == 0
      and fx0.property("shade") == 0
      and abs(fx0.property("dispersion") - 0.43) < 1e-6 and abs(fx0.property("frost") - shell.property("liquidFrost")) < 1e-6
      and fx0.property("rimPower") >= 8 and fx0.property("radius") == 35,
      f"tint {fx0.property('tintAmount')} bevel {fx0.property('bevel')} radius {fx0.property('radius')}")

# the Frost dial (user, 2026-12-03: "i prefer translucent but we should add a dial"): the sections follow it,
# translucent (15 %) by default; the stage key keeps its own look
check("Frost: translucent by default (15 %)", abs(shell.property("liquidFrost") - 0.15) < 1e-6)
shell.setProperty("liquidFrost", 0.7); pump(0.3)
_kfx = [c for c in kg[0].childItems() if c.metaObject().className().startswith("QQuickShaderEffect")][0]
check("...the sections follow the dial; the stage key stays fully frosted, as the band under it (user, 2026-12-03)",
      abs(fx0.property("frost") - 0.7) < 1e-6 and abs(_kfx.property("frost") - 1.0) < 1e-6,
      f"section {fx0.property('frost')} key {_kfx.property('frost')}")
shell.setProperty("liquidFrost", 0.15); pump(0.3)

# Tint + Tint Colour + Bend (user, 2026-12-03): the sections take the tint; Bend scales every glass's bend
check("Tint: centred (0) by default; Bend 100 %", shell.property("liquidTint") == 0
      and abs(shell.property("liquidBend") - 1) < 1e-6)
shell.setProperty("liquidTint", -0.4); pump(0.3)
check("...left of centre darkens: the sections tint toward black, the stage key keeps its own",
      abs(fx0.property("tintAmount") - 0.4) < 1e-6 and fx0.property("tint").name() == "#000000"
      and abs(_kfx.property("tintAmount") - js("Theme.liquidLookFor('clear').tintAmount")) < 1e-6,
      f"section {fx0.property('tintAmount')} {fx0.property('tint').name()}; key {_kfx.property('tintAmount')}")
shell.setProperty("liquidTint", 0.6); pump(0.2)
check("...right of centre lightens: toward white",
      abs(fx0.property("tintAmount") - 0.6) < 1e-6 and fx0.property("tint").name() == "#ffffff",
      f"{fx0.property('tintAmount')} {fx0.property('tint').name()}")
shell.setProperty("liquidTint", -5); pump(0.1)
check("...held to -1..1", shell.property("liquidTint") == -1, shell.property("liquidTint"))
shell.setProperty("liquidTint", 0.0); pump(0.2)
check("...centred: no tint", fx0.property("tintAmount") == 0, fx0.property("tintAmount"))
# Text Guard: the sections' ink guard (what still darkened them at Tint 0); the stage key keeps its own
check("Text Guard: off by default on the sections (clear glass)", fx0.property("inkGuard") == 0)
shell.setProperty("liquidInkGuard", 1.0); pump(0.2)
check("...turned up, the sections guard their text", abs(fx0.property("inkGuard") - 1) < 1e-6)
_kg0 = _kfx.property("inkGuard")
shell.setProperty("liquidInkGuard", 0.0); pump(0.2)
check("...at 0 %: the sections no longer darken the backdrop, the stage key unchanged",
      fx0.property("inkGuard") == 0 and _kfx.property("inkGuard") == _kg0, f"{fx0.property('inkGuard')} key {_kfx.property('inkGuard')}")
# clear by default (user, 2026-12-03: "matching whatever color is behind it"): no haze, and the theme's veil over
# the backdrop is part of what the glass bends (inside liquidBackdrop), so a section is the shade round it
_gr = [c for c in find_all(root, lambda c: c.objectName() == "liquidGround")]
check("...the sections clear at Tint 0: no haze, and they bend the backdrop with its veil (the shade round them)",
      fx0.property("veil") == 0 and fx0.property("tintAmount") == 0 and bool(_gr)
      and _gr[0].parentItem().objectName() == "liquidBackdrop",
      f"veil {fx0.property('veil')} ground under {_gr[0].parentItem().objectName() if _gr else None}")

# Auto Text Colour (user, 2026-12-03): a light backdrop -> dark text on light surfaces; a dark one -> the theme's own
_dark_pal = js("Theme.p.isDark")
check("Auto Text Colour: on by default", shell.property("liquidAutoInk") is True)
pump(0.8)                              # Main's own measure after the dials above lands first
_fg0 = js("Theme.fg.toString()")
js("Theme.liquidBackdropLum = 0.8"); pump(1.0)
# (a section's glass guards toward its OWN spot's ink since 2026-12-05, local ink: checked against that, not the theme's)
_sec0 = fx0.parentItem().parentItem() if fx0 is not None else None
_li0 = _sec0.property("localInk") if _sec0 is not None else None
check("...a light backdrop: dark text, light surfaces, the sections' glass guards toward its own spot's ink",
      js("Theme.inkFlipped") is _dark_pal and js("Theme.isDark") is False and js("Theme.fg.toString()") == "#141414"
      and (bool(fx0.property("inkLight")) == (_li0 == "#f4f4f4") if _li0 else not fx0.property("inkLight")),
      f"flipped {js('Theme.inkFlipped')} fg {js('Theme.fg.toString()')} inkLight {fx0.property('inkLight')}")
_veil_flipped = (js("Theme.ground.toString()"), js("Theme.bed.toString()"))   # the veil over the backdrop
js("Theme.liquidBackdropLum = 0.02"); pump(1.0)
_veil_own = (js("Theme.ground.toString()"), js("Theme.bed.toString()"))
check("...the backdrop's own veil the same either way (Tint never reaches the background)",
      _veil_flipped == _veil_own, f"{_veil_flipped} vs {_veil_own}")
check("...a dark backdrop: light text", js("Theme.isDark") is True and js("Theme.fg.toString()") != "#141414",
      js("Theme.fg.toString()"))
js("Theme.liquidBackdropLum = 0.8"); shell.setProperty("liquidAutoInk", False); pump(1.0)
check("...off: the theme's own text whatever the backdrop", js("Theme.inkFlipped") is False
      and js("Theme.isDark") is _dark_pal, js("Theme.fg.toString()"))
shell.setProperty("liquidAutoInk", True); pump(0.8)   # its own measure first (the Shell change)
js("Theme.liquidBackdropLum = -1"); pump(1.0)
check("...unmeasured: the theme's own", js("Theme.inkFlipped") is False and js("Theme.fg.toString()") == _fg0)
# every section pane's text from its OWN spot (user, 2026-12-10: "splat settings not seeing darker colors too. check
# all section glass panes" -- the fold sections had no localInk and took the theme's dark ink over a dark backdrop)
_grid0 = js("Theme.liquidLumGrid.slice()")
_grid0 = _grid0.toVariant() if hasattr(_grid0, "toVariant") else _grid0
from PySide6.QtCore import QMetaObject as _QMO0, Q_ARG as _QA0
_stg = find_all(root, lambda c: c.objectName() == "stage")[0]
_cur0 = _stg.property("current")
_QMO0.invokeMethod(_stg, "show", _QA0("QVariant", 1), _QA0("QVariant", False)); pump(1.0)   # Splatting: fold sections
def _titles():
    out = []
    for t in find_all(root, lambda c: c.objectName() == "sectionTitle"):
        if not t.isVisible():
            continue
        par = t.parentItem().parentItem() if t.parentItem() is not None else None
        c = t.property("color")
        out.append((par.metaObject().className() if par is not None else "?", (c.red() + c.green() + c.blue()) / 3))
    return out
_folds = sum(1 for _ in find_all(root, lambda c: "FoldSection" in c.metaObject().className() and c.isVisible()))
for _lum, _light in ((0.0, True), (1.0, False)):
    js("Theme.liquidLumGrid = new Array(256).fill(%s)" % _lum); pump(0.6)
    _ts = _titles()
    _bad = [n for n, v in _ts if (v > 127) != _light]
    check("...a %s backdrop: every section title %s, fold sections too (%d titles, %d folds)"
          % ("dark" if _light else "light", "light" if _light else "dark", len(_ts), _folds),
          bool(_ts) and _folds > 0 and not _bad, f"wrong ink on {_bad[:6]}")
js("Theme.liquidLumGrid = %s" % (list(_grid0) if _grid0 else "[]")); pump(0.4)
_QMO0.invokeMethod(_stg, "show", _QA0("QVariant", _cur0 if _cur0 is not None and _cur0 >= 0 else 0),
                   _QA0("QVariant", False)); pump(1.0)
# the real measure: a white picture as the backdrop is grabbed, measured and flips the text
from PySide6.QtGui import QImage as _QI
_white = _QI(64, 64, _QI.Format_RGB32); _white.fill(0xFFFFFF); _wp = str(tmp / "white.png"); _white.save(_wp)
_tex0, _pic0 = shell.property("liquidTexture"), shell.property("liquidImage")
shell.setProperty("liquidImage", _wp); shell.setProperty("liquidTexture", "picture"); pump(1.8)
check("...a white picture behind: measured light, dark text", js("Theme.liquidBackdropLum") > 0.9
      and js("Theme.fg.toString()") == "#141414", f"lum {js('Theme.liquidBackdropLum')} fg {js('Theme.fg.toString()')}")
# ...and changed WHILE A JOB RUNS too (user, 2026-12-21: "text should be white on this gradient" -- picked mid-job, the
# text kept the old backdrop's ink until the job ended); a resize still waits for the job's end
_black = _QI(64, 64, _QI.Format_RGB32); _black.fill(0x101010); _bp = str(tmp / "black.png"); _black.save(_bp)
js("Theme.calm = true"); pump(0.5)
_was_calm = js("Theme.calm")
shell.setProperty("liquidImage", _bp); pump(1.8)
_t2 = _titles()
check("...a dark backdrop picked while a job runs: measured at once, the text light", _was_calm is True
      and js("Theme.liquidBackdropLum") < 0.05 and max(js("Theme.liquidLumGrid.slice()").toVariant()) < 0.05
      and bool(_t2) and all(v > 127 for _n, v in _t2),
      f"calm {_was_calm} lum {js('Theme.liquidBackdropLum')} titles {_t2[:4]}")
js("Theme.liquidBackdropLum = 0.5"); win.setWidth(win.width() + 40); pump(2.2)
check("...a resize during the job measures nothing", js("Theme.liquidBackdropLum") == 0.5, str(js("Theme.liquidBackdropLum")))
win.setWidth(win.width() - 40); pump(1.8)
js("Theme.calm = false"); pump(1.2)
check("...the job over: measured again", js("Theme.liquidBackdropLum") < 0.05, str(js("Theme.liquidBackdropLum")))
# a stage switch is no reason to measure again (user, 2026-12-04: "switching stages feels quite sluggish" -- the
# grab landed at the end of every switch's slide); a change of the backdrop is
js("Theme.liquidBackdropLum = 0.5")
from PySide6.QtCore import QMetaObject as _QMO, Q_ARG as _QA
_stage = find_all(root, lambda c: c.objectName() == "stage")[0]
_QMO.invokeMethod(_stage, "show", _QA("QVariant", 2), _QA("QVariant", False)); pump(1.0)
_QMO.invokeMethod(_stage, "show", _QA("QVariant", 1), _QA("QVariant", True)); pump(1.0)
check("a stage switch doesn't measure the backdrop again", js("Theme.liquidBackdropLum") == 0.5,
      str(js("Theme.liquidBackdropLum")))
shell.setProperty("liquidTexture", _tex0); shell.setProperty("liquidImage", _pic0); pump(1.2)
check("...a change of the backdrop does", js("Theme.liquidBackdropLum") != 0.5, str(js("Theme.liquidBackdropLum")))
_img = __import__("PySide6.QtGui", fromlist=["QImage"]).QImage(8, 8, __import__("PySide6.QtGui", fromlist=["QImage"]).QImage.Format_RGB32)
_img.fill(0xFFFFFF)
check("Shell.imageLuminance: white is 1, black 0", abs(shell.imageLuminance(_img, 0.0) - 1) < 1e-6
      and (_img.fill(0x000000) or shell.imageLuminance(_img, 0.0)) == 0)
_r0, _c0, _m0, _k0 = (fx0.property("refraction"), fx0.property("curve"), fx0.property("magnify"),
                      _kfx.property("refraction"))
shell.setProperty("liquidBend", 2.0); pump(0.3)
# (the stage key over its labels no more: the dial leaves the thumbs over text, user 2026-12-07)
check("Bend: a section's glass bends twice as much at 200 % (rim, lens curve, magnify), the stage key as before",
      abs(fx0.property("refraction") - 2 * _r0) < 1e-6 and abs(fx0.property("curve") - 2 * _c0) < 1e-6
      and abs(fx0.property("magnify") - 2 * _m0) < 1e-6 and abs(_kfx.property("refraction") - _k0) < 1e-6,
      f"{fx0.property('refraction')} vs {_r0}; key {_kfx.property('refraction')} vs {_k0}")
shell.setProperty("liquidBend", 0.0); pump(0.2)
check("...0 %: flat", fx0.property("refraction") == 0 and fx0.property("curve") == 0)
shell.setProperty("liquidBend", 1.0); pump(0.3)

# lifted (user, 2026-12-20: "have the glass lift when dragged so it magnifies the texture behind it"): held, a
# section eases to the old rim 35, lens 0.61 and magnify 0.08 (x Bend); let go, flat again; never under Theme.calm
check("Lift: a section at rest is flat, a thin 12 px rim", g0.property("liftAmt") == 0 and fx0.property("bevel") == 12
      and fx0.property("curve") == 0 and fx0.property("magnify") == 0)
g0.setProperty("pressed", True); pump(0.5)
check("...held: lifted -- rim 35, the lens bow and the magnify back",
      abs(g0.property("liftAmt") - 1) < 1e-6 and abs(fx0.property("bevel") - 35) < 1e-6
      and abs(fx0.property("curve") - 0.61) < 1e-6 and abs(fx0.property("magnify") - 0.08) < 1e-6,
      f"lift {g0.property('liftAmt')} bevel {fx0.property('bevel')} curve {fx0.property('curve')}")
shell.setProperty("liquidBend", 2.0); pump(0.3)
check("...the Bend dial scales the lifted lens too", abs(fx0.property("curve") - 1.22) < 1e-6
      and abs(fx0.property("magnify") - 0.16) < 1e-6)
shell.setProperty("liquidBend", 1.0); pump(0.2)
g0.setProperty("pressed", False); pump(0.5)
check("...let go: flat again", g0.property("liftAmt") == 0 and fx0.property("bevel") == 12 and fx0.property("curve") == 0)
js("Theme.calm = true"); g0.setProperty("pressed", True); pump(0.3)
check("...no lift while a job runs (Theme.calm)", g0.property("liftAmt") == 0 and fx0.property("curve") == 0)
g0.setProperty("pressed", False); js("Theme.calm = false"); pump(0.2)
check("...the stage key and buttons don't lift this way (no lift numbers in their looks)",
      kg[0].property("liftable") is False)

# the stage key (user, 2026-12-02): over the labels, bending them; drag it to a stage and let go to open it
kp = key[0]
labels_row = [c for c in kp.parentItem().childItems() if c.metaObject().className() == "QQuickRow"][0]
kfx = [c for c in kg[0].childItems() if c.metaObject().className().startswith("QQuickShaderEffect")][0]
check("stage key: lies over the labels and bends them (the labels drawn through it)",
      kp.property("z") > labels_row.property("z") and kfx.property("overlayOn") == 1,
      f"z {kp.property('z')} overlay {kfx.property('overlayOn')}")
bar = kp.parentItem()
start_i = bar.property("currentIndex")
target_i = 1 if start_i != 1 else 2
tabs_ = [c for c in labels_row.childItems() if c.property("current") is not None]
tgt = [t for t in tabs_ if t.property("index") == target_i][0]
a = centre(kp); b = centre(tgt)
QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, a); pump(0.1)
for i in range(1, 13):
    QTest.mouseMove(win, QPoint(a.x() + (b.x() - a.x()) * i // 12, a.y())); pump(0.03)
mid_x = kp.mapToScene(QPointF(0, 0)).x()
QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, b); pump(1.2)
check("...dragged across, it follows the pointer", abs(mid_x - (centre(tgt).x() - kp.width() / 2)) < tgt.width(),
      f"{mid_x:.0f}")
check("...let go over another stage, it opens that stage", bar.property("currentIndex") == target_i,
      f"{start_i} -> {bar.property('currentIndex')} (wanted {target_i})")
# Apple-style type (user, 2026-11-29): Inter / Segoe UI Variable, no capitals -- only in the Apple look
check("...Apple-style type: Inter or Segoe UI Variable, the words in their own case",
      js("Theme.headingFont") in ("Inter", "Segoe UI Variable Display", "Segoe UI")
      and js("Theme.bodyFont") in ("Inter", "Segoe UI Variable Text", "Segoe UI")
      and js("Theme.headingText('Output Settings')") == "Output Settings"
      and js("Theme.buttonText('Start Splatting')") == "Start Splatting", js("Theme.headingFont"))
check("...stage names stay in capitals (user, 2026-12-03)", js("Theme.tabText('Depth Map')") == "DEPTH MAP")
# the sections' titles (user, 2026-12-05): as the caption's name -- the heading face, DemiBold, 13 px, tracked
# 2.5, in capitals, flush left with the divider (centred fold sections stay centred)
_ts = section_titles()
_bad = [(t.property("text"), t.property("font").family(), t.property("font").pixelSize(), round(title_side(t, s), 2))
        for t, s in _ts
        if not (t.property("font").family() == js("Theme.headingFont") and t.property("font").pixelSize() == 13
                and getattr(t.property("font").weight(), "value", t.property("font").weight()) == 600
                and abs(t.property("font").letterSpacing() - 2.5) < 0.02   # (Qt keeps 1/64 px)
                and getattr(t.property("font").capitalization(), "value", t.property("font").capitalization()) == 1
                and (s.property("centred") is True or round(t.x()) == 0))]
check("...section titles as the caption's name: heading face, 600, 13 px, tracked 2.5, capitals, flush left",
      bool(_ts) and not _bad,
      f"{len(_ts)} titles; off: {_bad[:4]}")
# the folder sections swapped (user, 2026-12-04): the section sunk in (variant "well", recessed, no card shadow),
# the path boxes in it raised ("fieldRaised", no recess); fields outside a sunk section stay recessed
_sunk = [x for x in sections() if x.property("sunk") is True]
# every LiquidGlass by type (glasses() finds only those named "liquidGlass"; the path boxes' is "pathBoxGlass")
_all_glass = find_all(root, lambda c: c.isVisible() and c.metaObject().className().startswith("LiquidGlass"))
_wells = [g for g in _all_glass if g.property("variant") == "well"]
_fields = [g for g in _all_glass if g.property("variant") == "field"]
_raised = [g for g in _fields if g.property("inWell") is True]
# (2026-12-07) under Liquid Glass a path box is a glass folder (FolderFace) -- raised on its own -- not a raised field
_folders = [c for c in find_all(root, lambda c: c.objectName() == "pathBoxFolder" and c.isVisible())]
_flat = [g for g in _fields if g.property("inWell") is not True]
def _look(g, k):
    v = g.property("look")
    v = v.toVariant() if hasattr(v, "toVariant") else v
    return (v or {}).get(k)
check("...folder sections sunk in: recessed glass, no card shadow; their path boxes raised",
      bool(_sunk) and len(_wells) >= len(_sunk) and all(_look(g, "recess") == 1.0 and g.property("margin") == 0
                                                         for g in _wells)
      and (bool(_raised) or bool(_folders)) and all(not _look(g, "recess") and _look(g, "refraction") > 0 for g in _raised)
      and all(g.parentItem() is not None for g in _raised),
      f"{len(_sunk)} sunk sections, {len(_wells)} wells, {len(_raised)} raised fields, {len(_folders)} glass folders")
check("...fields elsewhere stay recessed", all(_look(g, "recess") == 1.0 for g in _flat),
      f"{len(_flat)} fields outside a sunk section")
_subs = [b for b in find_all(win.contentItem().parentItem() or win.contentItem(), lambda c: c.objectName() == "extraSwitch")]   # Extra's sub tabs (Depth Map's are a rail since 2026-12-21)
_sb = [c for c in find_all(win.contentItem().parentItem() or win.contentItem(), lambda c: c.objectName() == "statusBar")]
_st = [c for c in find_all(_sb[0], lambda c: c.objectName() == "statusText")] if _sb else []
_sf = [c for c in find_all(_sb[0], lambda c: c.objectName() == "statusFrost")] if _sb else []
check("...a frosted band just behind the status text (user, 2026-12-21)", bool(_sf) and bool(_st) and _sf[0].isVisible()
      and _sf[0].x() == _st[0].x() and abs(_sf[0].width() - _st[0].implicitWidth()) < 1)
check("the status line sits on the backdrop: no bar, no rule, the ink its own spot asks for",
      bool(_st) and _sb[0].property("color").alpha() == 0
      and not any(c.isVisible() for c in _sb[0].childItems() if c.metaObject().className() == "QQuickRectangle")
      and _st[0].property("color").name() == _st[0].property("spotInk").name() in ("#f4f4f4", "#141414"),
      f"bar {_sb[0].property('color').name(_sb[0].property('color').NameFormat.HexArgb) if _sb else None}")
_stg = [c for c in find_all(win.contentItem().parentItem() or win.contentItem(), lambda c: c.objectName() == "stage")]
from PySide6.QtCore import Q_ARG as _QA0
_cur0 = _stg[0].property("current")
QMetaObject.invokeMethod(_stg[0], "show", _QA0("QVariant", 4), _QA0("QVariant", True)); pump(0.8)
def _band_of(bar):
    fb = [c for c in bar.childItems() if c.objectName() == "tabFrost"]
    rw = [c for c in bar.childItems() if c.metaObject().className() == "QQuickRow"]
    return (fb[0] if fb else None), (rw[0] if rw else None)
_fbs = [_band_of(x) for x in (bar, _subs[0] if _subs else None) if x is not None]
check("a soft frosted band behind the stage tabs and the sub tabs, full over the labels only, fading 34 px all round "
      "(user, 2026-12-03)",
      len(_fbs) == 2 and all(fb is not None and rw is not None and fb.isVisible() and abs(fb.width() - (rw.width() - 24)) < 1e-6
                             and fb.property("fade") == 34 and fb.height() == 16 for fb, rw in _fbs),
      str([(fb.width() if fb else None, rw.width() if rw else None, fb.isVisible() if fb else None) for fb, rw in _fbs]))
# no bold under Liquid Glass (user, 2026-12-03): the current tab full size, the others a little smaller
_rows = [c for c in bar.childItems() if c.metaObject().className() == "QQuickRow"]
_tabs = [t for t in _rows[0].childItems() if t.property("current") is not None] if _rows else []
_lbls = [(t.property("current"), [c for c in find_all(t, lambda c: c.metaObject().className().startswith("QQuickText"))])
         for t in _tabs]
_cont = [(t.property("current"), [c for c in t.childItems() if c.metaObject().className() == "QQuickRow"]) for t in _tabs]
check("stage tabs: no bold, the current one full size, the rest smaller",
      bool(_tabs) and all(all(l.property("font").weight() < 600 for l in ls) for _, ls in _lbls)
      and all((abs(r[0].scale() - 1) < 1e-6) == cur for cur, r in _cont if r),
      str([(cur, round(r[0].scale(), 2)) for cur, r in _cont if r]))
check("...in the face they have off Liquid Glass, not the Apple one (user, 2026-12-03)",
      bool(_lbls) and all(l.property("font").family() == js("Theme.stageTabFont") for _, ls in _lbls for l in ls)
      and js("Theme.stageTabFont") != js("Theme.tabFont"), js("Theme.stageTabFont") + ' vs ' + js("Theme.tabFont"))
# the header's frosted band behind the theme button and the VRAM pill
_hf = find_all(root, lambda c: c.objectName() == "headerFrost")
check("...a frosted band behind the theme button (and the VRAM pill)", bool(_hf) and _hf[0].isVisible() and _hf[0].width() > 20,
      str([(h.isVisible(), h.width()) for h in _hf]))
QMetaObject.invokeMethod(_stg[0], "show", _QA0("QVariant", _cur0), _QA0("QVariant", True)); pump(0.6)
_subtxt = [t.property("text") for t in find_all(_subs[0], lambda c: c.metaObject().className().startswith("QQuickText"))] if _subs else []
check("...sub tabs in capitals, as the stages (user, 2026-12-04: \"lets make the sub stage names all caps\")",
      "SCENE CUT" in _subtxt and "Scene Cut" not in _subtxt, str(_subtxt[:8]))
# hovering another stage: its label grows, no pill behind it (user, 2026-12-04)
from PySide6.QtTest import QTest as _QT
from PySide6.QtCore import QPoint as _QP
_other = [t for t in _tabs if not t.property("current")]
if _other:
    _pt = _other[0].mapToScene(QPointF(_other[0].width() / 2, _other[0].height() / 2))
    _QT.mouseMove(win, _QP(int(_pt.x()), int(_pt.y()))); pump(0.5)
    _pill = [c for c in find_all(_other[0], lambda c: c.objectName() == "tabHoverPill")]
    check("...a hovered stage shows no pill behind its label", bool(_pill) and _pill[0].property("opacity") < 0.01
          and _other[0].property("hovered") is True, str([(p.property("opacity")) for p in _pill]) + f" hovered {_other[0].property('hovered')}")
    _QT.mouseMove(win, _QP(5, int(win.height()) - 5)); pump(0.3)
else:
    check("...a hovered stage shows no pill behind its label", False, "no other stage tab found")
# Calm Behind Text: the Apple look has none (the user's settings, 2026-12-02); the switch went with the Lab look
check("...the backdrop uncalmed (the user's settings)", g0.property("calmText") == 0)

# ---- the twenty textured gradients of the X post (user, 2026-12-03) ----
fx_bd = [c for c in backdrop.childItems() if c.metaObject().className().startswith("QQuickShaderEffect")][0]
check("twenty gradients and the thirteen light leaks (2026-12-07, 2026-12-14), each with its effect and five stops",
      js("Theme.liquidGradients.length") == 33 and js("Theme.liquidGradients.every(c => c.stops.length === 5)") is True)
# the five later leaks name their own texture; the first three keep theirs by place (rings, screen, dot grid)
check("...each light leak's built-in texture: Prism Leak rings, Amber Burn rings, Teal Drift the dot grid",
      js("Theme.builtinPatternIndex('prism-leak')") == 20 and js("Theme.builtinPatternIndex('amber-burn')") == 20
      and js("Theme.builtinPatternIndex('teal-drift')") == 22 and js("Theme.builtinPatternIndex('picture')") == -1)
# the dark purple gradients (user, 2026-12-14): the frag's leaks 8..12, the grain alone (no texture of their own)
check("...the five dark purple gradients: leaks 8..12, no texture of their own",
      [js(f"Theme.liquidLeakIndex('{k}')") for k in ("night-dune", "orbit-rim", "silk-ribbon", "ember-arc", "violet-dawn")]
      == [8, 9, 10, 11, 12] and js("Theme.builtinPatternIndex('orbit-rim')") == -1)
shell.setProperty("liquidGradient", "kyoto-dusk"); pump(0.3)
check("...Kyoto Dusk: its five stops and its effect (digits, 3)",
      fx_bd.isVisible() and fx_bd.property("c0").name() == "#0b1634" and fx_bd.property("c4").name() == "#e76c28"
      and fx_bd.property("effect") == 3, f"{fx_bd.property('c0').name()} {fx_bd.property('effect')}")
shell.setProperty("liquidGradient", "red-horizon"); pump(0.3)
check("...Red Horizon: the last, a 45-degree halftone (19)", fx_bd.property("effect") == 19)
shell.setProperty("liquidTexture", "stripes"); pump(0.3)
check("...an old pattern name saved before falls back to the gradients",
      backdrop.property("mode") == 8 and fx_bd.isVisible())
shell.setProperty("liquidTexture", "gradient"); shell.setProperty("liquidGradient", "moss-light"); pump(0.3)
# Texture Size (user, 2026-12-03: "some of the patterns are too big")
shell.setProperty("liquidTextureScale", 0.5); pump(0.3)
check("Texture Size: the backdrop draws its texture at the size picked",
      abs(fx_bd.property("scale") - 0.5) < 1e-6, str(fx_bd.property("scale")))
shell.setProperty("liquidTextureScale", 9.0); pump(0.2)
check("...kept within 30-200 %", abs(shell.property("liquidTextureScale") - 2.0) < 1e-6,
      str(shell.property("liquidTextureScale")))
shell.setProperty("liquidTextureScale", 1.0); pump(0.2)

# ---- the caption and the stage tabs on the bare ground (user, 2026-12-02) ----
bed = find_all(root, lambda c: c.objectName() == "stripBed")[0]
check("no dark band under the caption and the tabs", not bed.isVisible())
names = find_all(root, lambda c: c.objectName() == "titleName" and c.metaObject().className().startswith("QQuickText"))
shell.setProperty("liquidGradient", "moss-light"); pump(0.3)   # a light top (#dfe3d4)
ink_light_top = js("Theme.groundInk").name()
check("...over a light top the text is near-black", ink_light_top == "#141414", ink_light_top)
check("...the window's name takes it", bool(names) and names[0].property("color").name() == ink_light_top,
      names[0].property("color").name() if names else "-")
vt = find_all(root, lambda c: c.objectName() == "vramText")
check("...the VRAM pill's number too (where the pill shows)",
      not vt or not vt[0].isVisible() or vt[0].property("color").name() == ink_light_top,
      vt[0].property("color").name() if vt else "no pill")
# the section text stays readable whatever the backdrop: since 2026-12-03 ("default completely clear") by Auto Text
# Colour picking the ink, not by the glass darkening -- the guard is off unless Text Guard is turned up
gs = [g for g in glasses() if g.parentItem() in sections()]
gfx = [c for c in gs[0].childItems() if c.metaObject().className().startswith("QQuickShaderEffect")][0] if gs else None
check("...and the sections' glass stays clear (no ink guard by default), its ink the theme's",
      gfx is not None and gfx.property("inkGuard") == 0 and gfx.property("inkLight") == (1 if js("Theme.isDark") else 0))
shell.setProperty("liquidGradient", "indigo-hour"); pump(0.3)  # a dark top (#23284e)
check("...over a dark top, near-white", js("Theme.groundInk").name() == "#f4f4f4", js("Theme.groundInk").name())
shell.setProperty("liquidGradient", "moss-light"); pump(0.3)

# ---- the Splatting and Merging preview panels (user, 2026-12-03) ----
from PySide6.QtCore import QMetaObject, Q_ARG
stage_ = find_all(root, lambda c: c.objectName() == "stage")[0]
for idx, label in ((1, "Splatting"), (3, "Merging")):
    QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", idx), Q_ARG("QVariant", True)); pump(1.0)
    page_ = stage_.property("pages").property(idx).toQObject()
    pp = [c for c in find_all(page_, lambda c: c.objectName() == "previewPanel") if c.isVisible()]
    pg = [g for g in find_all(pp[0], lambda c: c.objectName() == "liquidGlass") if g.parentItem() is pp[0]] if pp else []
    check(f"{label}'s preview panel is glass: see-through over its own glass",
          bool(pp) and pp[0].property("color").alpha() == 0 and bool(pg) and pg[0].isVisible())
    area = [c for c in find_all(pp[0], lambda c: c.property("radius") == 8 and c.property("clip") is True
                                and c.metaObject().className().startswith("QQuickRectangle"))] if pp else []
    loaded = pp[0].property("pv").property("loaded") if pp else None
    check(f"...its picture area lets the glass through while nothing is loaded",
          bool(area) and not loaded and area[0].property("color").alpha() < 30,
          f"loaded {loaded} alpha {area[0].property('color').alpha() if area else '-'}")
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.6)

# ---- buttons and dimmed text on the glass (user, 2026-12-03: the preview's buttons were "hard to see") ----
_pal_was = shell.property("paletteIndex")
shell.setProperty("paletteIndex", [p["name"] for p in shell.property("palettes")].index("Warm Carbon")); pump(1.0)
outl = [c for c in find_all(root, lambda c: c.metaObject().className().startswith("AccentButton")
                            and c.property("kind") == "outline" and c.isVisible())]
acc = js("Theme.accent"); fgc = js("Theme.fg")
# raised glass since 2026-12-05 ("replace these simple outline buttons with glass"): its text its spot's ink, else the
# accent lifted toward the text's colour
check("an outline button is raised glass, its text its spot's ink (else the accent lifted toward the text's colour)",
      bool(outl) and outl[0].property("faceOn") and outl[0].property("tint").name() != acc.name()
      and outl[0].property("labelColor").name() == (outl[0].property("faceInk") or outl[0].property("tint").name()),
      f"{outl[0].property('tint').name() if outl else '-'} vs accent {acc.name()}")
check("...faint text is the text's own colour thinned, not mixed with the section colour",
      js("Theme.fgFaint").alpha() < 255 and js("Theme.fgFaint").name() == fgc.name())
check("...and a disabled control fades less (40 % -> 61 %)", abs(js("Theme.dim(0.4)") - 0.61) < 1e-6,
      str(js("Theme.dim(0.4)")))
shell.setProperty("paletteIndex", _pal_was); pump(1.0)

# ---- the sub-tab rows (user, 2026-12-03): the stage strip's style under Liquid Glass, the key a bit larger ----
from PySide6.QtCore import QMetaObject, Q_ARG
stage_ = find_all(root, lambda c: c.objectName() == "stage")[0]
# the engine rail (user, 2026-12-21): its thumb is the stage key's glass, over an upright, readable name
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(1.0)
_rl = [c for c in find_all(root, lambda c: c.objectName() == "dcEngineSwitch") if c.isVisible()]
_rg = find_all(_rl[0], lambda c: c.objectName() == "railThumbGlass") if _rl else []
check("Depth Map's engine rail: a glass thumb", len(_rl) == 1 and bool(_rg) and _rg[0].isVisible(), str((len(_rl), len(_rg))))
# Extra's row keeps the strip's style
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 4), Q_ARG("QVariant", True)); pump(1.2)
dcs = [c for c in find_all(root, lambda c: c.objectName() == "extraSwitch") if c.isVisible()]
skey = [c for c in find_all(dcs[0], lambda c: c.objectName() == "stageKey")] if dcs else []
dot = [c for c in find_all(dcs[0], lambda c: c.objectName() == "subTabDot")] if dcs else []
sg = [g for g in find_all(skey[0], lambda c: c.objectName() == "liquidGlass")] if skey else []
sfx = [c for c in sg[0].childItems() if c.metaObject().className().startswith("QQuickShaderEffect")] if sg else []
check("Extra's tool row: a glass key over its labels, no dot",
      bool(skey) and skey[0].isVisible() and bool(dot) and not dot[0].isVisible()
      and bool(sfx) and sfx[0].property("overlayOn") == 1)
check("...the key a bit larger: flush with the tab, 4 px from top and foot",
      dcs[0].property("keyInset") == 0 and dcs[0].property("keyTop") == 4 if dcs else False)
check("...on the bare ground: no backing, the backdrop's ink",
      dcs[0].property("ink").name() == js("Theme.groundInk").name() if dcs else False)
# grabbed, the key lifts at once (user, 2026-12-05: "bend the text immediately upon grabbing it"): its labels bent,
# its rim wide and its face a lens while held -- before any drag -- and flat again once let go where it was
if skey and sfx:
    held0 = (sfx[0].property("overlayBend"), sfx[0].property("bevel"), sfx[0].property("curve"),
             sfx[0].property("dispersion"), sfx[0].property("refraction"))
    QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, centre(skey[0])); pump(0.4)
    held = (skey[0].property("lift"), sfx[0].property("overlayBend"), sfx[0].property("bevel"), sfx[0].property("curve"),
            sfx[0].property("dispersion"), sfx[0].property("refraction"))
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, centre(skey[0])); pump(0.6)
    after = (sfx[0].property("overlayBend"), sfx[0].property("curve"))
    check("...at rest it bends no label", held0[0] == 0 and held0[2] == 0, str(held0))
    # mild (user, 2026-12-05: "too strong, just want to see mild warp on the text with colored fringes"), the wide
    # rim's roundness kept ("i did like the extra roundedness"): the rim 24 px wider, its refraction halved, a small
    # curve, the colour split at its fullest
    check("...grabbed (no drag yet): lifted -- a wide round rim, labels bent mildly, with colour fringes",
          held[0] > 0.99 and held[1] > 0.99 and abs(held[2] - held0[1] - 24) < 0.5 and 0.3 < held[3] < 0.6
          and abs(held[4] - held0[3] - 0.3) < 1e-6 and abs(held[5] - held0[4] * 0.7) < 1e-6, str(held))
    check("...let go where it was: flat again", after == (0, 0), str(after))
# drag the key to the next tool and let go: that tool opens
labels_ = [c for c in dcs[0].childItems() if c.metaObject().className() == "QQuickRow"][0]
tabs2 = [c for c in labels_.childItems() if c.property("current") is not None]
eng0 = dcs[0].property("currentIndex")
tgt2 = [t for t in tabs2 if t.property("index") == (2 if eng0 != 2 else 0)][0]
a2, b2 = centre(skey[0]), centre(tgt2)
QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, a2); pump(0.1)
for i in range(1, 11):
    QTest.mouseMove(win, QPoint(a2.x() + (b2.x() - a2.x()) * i // 10, a2.y())); pump(0.03)
QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, b2); pump(1.0)
check("...dragged to another tool and let go, that tool opens",
      dcs[0].property("currentIndex") == tgt2.property("index"), f"{eng0} -> {dcs[0].property('currentIndex')}")
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.3)

# ---- the Upcoming Jobs cards keep their floating shadow (user, 2026-12-05: "the shadow on the bottom of clip list on
# all except merging gets cut off"): a card with its whole height isn't clipped -- its shadow lies outside it
cards = []
for i in range(5):
    QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", i), Q_ARG("QVariant", True)); pump(0.8)
    cards += [c for c in find_all(root, lambda c: c.metaObject().className().startswith("JobQueue") and c.isVisible())
              if c not in cards]
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.3)
roomy = [c for c in cards if c.height() >= c.implicitHeight() - 0.5]
check("the Upcoming Jobs cards with room aren't clipped: their shadow shows", len(roomy) >= 4
      and not any(c.clip() for c in roomy), str([(c.objectName(), round(c.height()), c.clip()) for c in cards]))

# the Stereo Projection buttons' labels white (user, 2026-12-05)
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(0.8)
spb = [c for c in find_all(root, lambda c: c.metaObject().className().startswith("AccentButton")
                           and c.property("text") in ("Edit Depth Map", "Fill Reach", "Detect Text"))]
check("the Stereo Projection buttons read in white", len(spb) == 3
      and all(c.property("labelColor").name() == "#ffffff" for c in spb),
      str([(c.property("text"), c.property("labelColor").name()) for c in spb]))
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.3)

# the folder boxes in a sunk section take its shape; Hide Folders and the chapter list are raised glass (2026-12-05)
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(0.8)
pbs = [c for c in find_all(root, lambda c: c.metaObject().className().startswith("PathBox") and c.isVisible())]
inwell = [b for b in pbs if b.property("well") is not None]
faces = [b.property("background") for b in inwell if b.property("background") is not None]   # its face (PySide
                                                                                      # wrappers can't be compared by `is`)
check("the folder boxes in a sunk section have its corners, not a capsule's", bool(inwell) and bool(faces)
      and all(abs(f.property("radius") - min(12, f.height() / 2)) < 0.5 for f in faces),     # (a glass folder: its pocket's)
      str((len(pbs), len(inwell), [(round(f.property("radius")), round(f.height())) for f in faces])))
cf = [c for c in find_all(root, lambda c: c.objectName() == "changeFolders" and c.isVisible())]
check("Hide / Change Folders is raised glass, no outline", bool(cf) and all(c.property("faceOn") for c in cf)
      and all(g.isVisible() and g.property("variant") == "fieldRaised"
              for c in cf for g in find_all(c, lambda g: g.objectName() == "buttonFaceGlass")),
      str([c.property("faceOn") for c in cf]))
pg = find_all(root, lambda c: c.objectName() == "chapterPickerGlass")
check("the chapter list has its raised glass", bool(pg) and all(g.property("variant") == "fieldRaised" for g in pg),
      str(len(pg)))
# buttons on glass in capitals (user, 2026-12-13: kept from the ice-cube try when the capsules came back)
# (Hide Folders is an icon since 2026-12-28: any button on glass that shows its words)
_capb = [c for c in find_all(root, lambda c: c.property("glassCaps") is True and c.isVisible() and c.isEnabled()
                             and not c.property("iconOnly") and str(c.property("text") or "") != "")][:3]
_capt = [(t.property("text"), t.isVisible()) for c in _capb
         for t in find_all(c, lambda t: t.metaObject().className().startswith("QQuickText"))]
check("...buttons on glass read in bold CAPITALS, a little spaced", bool(_capb) and any(v for _, v in _capt)
      and _capb[0].property("font").weight() == QFont.Weight.DemiBold
      and all(x == x.upper() for x, v in _capt if v and x)
      and abs(_capb[0].property("font").letterSpacing() - 0.8) < 0.01, str(_capt))
# a tonal button keeps its glass (user, 2026-12-14: an armed "Stopping After Clip" -- kind tonal -- turned flat): the
# same raised face, tinted with the accent
if cf:
    _k0 = cf[0].property("kind")
    cf[0].setProperty("kind", "tonal"); pump(0.3)
    _tg = [g for g in find_all(cf[0], lambda g: g.objectName() == "buttonFaceGlass")]
    check("...a tonal button is glass too (accent-tinted), not a flat fill",
          cf[0].property("faceOn") is True and bool(_tg) and _tg[0].isVisible()
          and abs(_tg[0].property("tintAmount") - 0.32) < 1e-6
          and _tg[0].property("tint").name() == js("Theme.accent").name(),
          f"faceOn {cf[0].property('faceOn')}")
    cf[0].setProperty("kind", _k0); pump(0.3)
# flat as the stage key at rest; held, it lifts as the key does (user, 2026-12-14)
_fg = [g for g in find_all(cf[0], lambda g: g.objectName() == "buttonFaceGlass")] if cf else []
_fx = [c for c in _fg[0].childItems() if c.metaObject().className().startswith("QQuickShaderEffect")][0] if _fg else None
_rest = (_fx.property("curve"), _fx.property("sheen"), _fx.property("bevel")) if _fx else None
if cf: cf[0].setProperty("lift", 1.0); pump(0.3)
_up = (_fx.property("curve"), _fx.property("bevel"), _fx.property("dispersion")) if _fx else None
if cf: cf[0].setProperty("lift", 0.0); pump(0.3)
check("...flat at rest as the stage key (no lens curve, no sheen); held it lifts: rim +24 px, a lens curve",
      bool(_rest) and _rest[0] == 0 and _rest[1] == 0 and bool(_up) and _up[0] > 0.3
      and abs(_up[1] - _rest[2] - 24) < 1e-6, f"rest {_rest} lifted {_up}")
# the header's VRAM pill and theme button, and round ones for Settings and the bell: the key's glass, flat at
# rest, lifted while held (user, 2026-12-14)
def _fxof(g):
    l = [c for c in g.childItems() if c.metaObject().className().startswith("QQuickShaderEffect")]
    return l[0] if l else None
_hdr = {n: [g for g in find_all(root, lambda g, n=n: g.objectName() == n) if g.isVisible()]
        for n in ("themeButtonGlass", "iconButtonGlass")}
_hk = _hdr["themeButtonGlass"] + _hdr["iconButtonGlass"]
_round = all(abs(g.width() - g.height()) < 0.5 for g in _hdr["iconButtonGlass"])
_hrest = [(_fxof(g).property("curve"), _fxof(g).property("bevel")) for g in _hk]
for g in _hk: g.setProperty("lift", 1.0)
pump(0.3)
_hup = [(_fxof(g).property("curve"), _fxof(g).property("bevel")) for g in _hk]
for g in _hk: g.setProperty("lift", 0.0)
pump(0.3)
check("the theme button and round Settings + bell glass: flat at rest, lifted while held",
      len(_hdr["themeButtonGlass"]) == 1 and len(_hdr["iconButtonGlass"]) == 2 and _round
      and all(c == 0 for c, _ in _hrest) and all(u[0] > 0.3 and abs(u[1] - r[1] - 24) < 1e-6 for u, r in zip(_hup, _hrest)),
      f"{ {k: len(v) for k, v in _hdr.items()} } round {_round} rest {_hrest} up {_hup}")
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.3)

# ---- text boxes (user, 2026-12-03): frosted glass, always readable; none inside a popup ----
fglass = [g for g in glasses() if g.property("variant") == "field"]
check("text boxes, dropdowns and number fields are frosted glass", len(fglass) >= 3, f"{len(fglass)} on this page")
ffx = [c for c in fglass[0].childItems() if c.metaObject().className().startswith("QQuickShaderEffect")][0] if fglass else None
check("...always frosted (95 %, whatever the Frost dial), guarded but not calmed (no inner box), flat",
      ffx is not None and abs(ffx.property("frost") - 0.95) < 1e-6 and ffx.property("calmText") == 0
      and ffx.property("inkGuard") == 1 and ffx.property("refraction") <= 0.1 and ffx.property("dispersion") == 0)
check("...their own face see-through over it", fglass[0].parentItem().property("color").alpha() == 0 if fglass else False)
# inside a popup (Settings): no glass, the field's own solid colour
dlg_ = [c for c in find_all(root, lambda c: c.objectName() == "settingsDialog")]
if not dlg_:
    dlg_ = [o for o in engine.rootObjects()[0].findChildren(QObject) if o.objectName() == "settingsDialog"]
if dlg_:
    QMetaObject.invokeMethod(dlg_[0], "open"); pump(1.0)
    pop_fields = [g for g in find_all(win.contentItem().parentItem() or win.contentItem(),
                                      lambda c: c.objectName() == "liquidGlass" and c.property("inPopup") is True)]
    check("...inside a popup (Settings): no glass, the field solid", bool(pop_fields)
          and all(not g.isVisible() and g.parentItem().property("color").alpha() == 255 for g in pop_fields),
          f"{len(pop_fields)} in the popup: " + str([(g.isVisible(), g.parentItem().metaObject().className()[:14], g.parentItem().property("color").alpha() if g.parentItem().property("color") is not None else None) for g in pop_fields]))
    QMetaObject.invokeMethod(dlg_[0], "close"); pump(0.5)
else:
    check("...inside a popup (Settings): no glass, the field solid", False, "no settingsDialog found")

# ---- the theme gives only the accent; text boxes show the backdrop's colour; tooltips are glass (2026-12-03) ----
neutral = js("Theme.liquidNeutral").name()
sg0 = [g for g in glasses() if g.parentItem() in sections()][0]
check("the theme gives only the accent: the glass's tint and the ground's haze are neutral",
      sg0.property("tint").name() == neutral and js("Theme.ground").name() == neutral,
      f"tint {sg0.property('tint').name()} ground {js('Theme.ground').name()} neutral {neutral}")
fg0 = [g for g in glasses() if g.property("variant") == "field"
       and not g.parentItem().metaObject().className().startswith("EngineRail")][0]     # the rail's trough isn't a text box
check("...text boxes a light neutral haze, the backdrop's colour through them (12 %, was the field colour at 40 %)",
      abs(fg0.property("tintAmount") - 0.12) < 1e-6 and fg0.property("tint").name() == neutral)
# two kinds of glass (user, 2026-12-03): the sections raised and floating (a shadow under each), the fields sunk
# into them -- no bend, recessed
_sfx = [c for c in sg0.childItems() if c.metaObject().className().startswith("QQuickShaderEffect")][0]
check("the sections float: a shadow under each card, the gap between them wider",
      sg0.property("margin") > 0 and _sfx.property("shadow") > 0.5 and js("Theme.gap") == 14,
      f"margin {sg0.property('margin')} shadow {_sfx.property('shadow')} gap {js('Theme.gap')}")
_ffx0 = [c for c in fg0.childItems() if c.metaObject().className().startswith("QQuickShaderEffect")][0]
# no sheen on the sections since 2026-12-20 (flat as the stage key: "dont have a 3D roundness"): the light's angle only
check("a still light from the top left; no sheen inside the sections' rim (flat), none on the fields",
      _sfx.property("lightAngle") == 135 and _sfx.property("sheen") == 0 and fg0.childItems()
      and [c for c in fg0.childItems() if c.metaObject().className().startswith("QQuickShaderEffect")][0].property("sheen") == 0,
      f"angle {_sfx.property('lightAngle')} sheen {_sfx.property('sheen')}")
check("corners nest: the fields round to the section's corner less its inset",
      js("Theme.innerRadius") == js("Theme.sectionRadius") - js("Theme.sectionInset")
      and abs(fg0.property("radius") - min(js("Theme.innerRadius"), fg0.height() / 2)) < 0.6,
      f"{js('Theme.innerRadius')} field {fg0.property('radius')}")
_folds = find_all(root, lambda c: c.metaObject().className().startswith("FoldSection_") and not c.property("open")
                  and c.property("reveal") == 0)
_fg_ = [c for c in (_folds[0].childItems() if _folds else []) if c.objectName() == "liquidGlass"]
check("...the foldable sections float too (a shadow, unclipped when settled)",
      bool(_fg_) and _fg_[0].property("margin") > 0 and not _folds[0].clip(), str(len(_folds)))
# glass knobs (user, 2026-12-03): a slider's knob a clear lens over its track, a white face over it at rest
_stg = find_all(root, lambda c: c.objectName() == "stage")[0]
QMetaObject.invokeMethod(_stg, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(1.0)   # Splatting
_kn = [k for k in find_all(root, lambda c: c.objectName() == "sliderKnobGlass") if k.isVisible()]
# glass at rest too since 2026-12-05 ("make the sliders and dials glass always without grabbing it"): no solid face
check("slider knobs: a clear glass capsule that bends the track, glass at rest too (no solid face)",
      bool(_kn) and _kn[0].property("overlaySource") is not None and _kn[0].property("magnify") > 0.2
      and _kn[0].parentItem().width() == 26
      and not any(c.objectName() == "sliderKnobFace" and c.isVisible() for c in _kn[0].parentItem().childItems()),
      str(len(_kn)))
# ...and placed somewhere real (2026-12-07): the stretch's Scale read `parent`, undefined in a transform -- NaN, the
# knob (and its glass, placed on the backdrop by mapToItem) drawn nowhere
_pts = [k.parentItem().mapToScene(QPointF(k.parentItem().width() / 2, 0)) for k in _kn]
check("...each knob placed on the window (no NaN from its stretch)", bool(_pts)
      and all(p.x() == p.x() and p.y() == p.y() for p in _pts), str([(p.x(), p.y()) for p in _pts[:3]]))
# the segmented control's thumb: a lens over the labels, above them
_st = [t for t in find_all(root, lambda c: c.objectName() == "segThumbGlass") if t.isVisible()]
check("segmented controls: the thumb a lens over the labels (drawn above them, bending them)",
      bool(_st) and _st[0].property("overlaySource") is not None and _st[0].parentItem().z() == 2, str(len(_st)))
# the Bend dial bends the sections, not the thumbs and knobs over text (user, 2026-12-07: "bend but still be readable")
_thumbs = [t for t in find_all(root, lambda c: c.objectName() in ("segThumbGlass", "sliderKnobGlass", "toggleKnobGlass", "dialKnobGlass"))]
_secg = [g for g in find_all(root, lambda c: c.objectName() == "liquidGlass" and c.property("variant") == "regular")]
_rd = lambda: [(round(t.property("refraction"), 4), round(t.property("curve"), 4), round(t.property("magnify"), 4)) for t in _thumbs]
_b0 = shell.property("liquidBend"); _t1 = _rd(); _s1 = _secg[0].property("refraction") if _secg else 0
shell.setProperty("liquidBend", 3.0); pump(0.3)
check("Bend at 3: the sections bend 3x, the thumbs and knobs over text as at 1 (readable)",
      bool(_thumbs) and bool(_secg) and _rd() == _t1 and abs(_secg[0].property("refraction") - 3 * _s1) < 1e-4,
      f"{len(_thumbs)} thumbs, {sorted({t.objectName() for t in _thumbs})}")
shell.setProperty("liquidBend", _b0); pump(0.3)
QMetaObject.invokeMethod(_stg, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.8)
from PySide6.QtTest import QTest as _QT2
_QT2.mouseMove(win, QPoint(5, win.height() - 5)); pump(1.0)       # off the folder boxes: a path card holds the picture too
# Settings and the notifications as liquid glass (user, 2026-12-03), clear at 95 % frost over the window
for _pn, _gn in (("settingsDialog", "settingsGlass"), ("bellPopup", "bellGlass")):
    _pp = [o for o in win.findChildren(QObject) if o.objectName() == _pn and o.property("opened") is not None]
    if not _pp:
        check(f"{_pn}: found", False); continue
    QMetaObject.invokeMethod(_pp[0], "open"); pump(0.8)
    _pg = [c for c in find_all(_pp[0].property("background"), lambda c: c.objectName() == _gn)]
    check(f"{_pn}: clear glass at 95 % frost over the window, the face see-through",
          bool(_pg) and _pg[0].isVisible() and _pg[0].property("useWindow") is True
          and abs(_pg[0].property("frostSet") - 0.95) < 1e-6
          and _pp[0].property("background").property("color").alpha() == 0,
          str([(g.isVisible(), g.property("frostSet")) for g in _pg]))
    QMetaObject.invokeMethod(_pp[0], "close"); pump(0.6)
check("...closed, the window's picture let go", js("Theme.glassPopups") == 0 and js("Theme.liquidPageSharp === null") is True)
# ...and while a job runs (user, 2026-12-07: "job running, no glass"): one still picture as it opens, never live,
# with VRAM to spare as the tips; too little and the plain card
_bp = [o for o in win.findChildren(QObject) if o.objectName() == "bellPopup" and o.property("opened") is not None]
_ps = [o for o in win.findChildren(QObject) if o.objectName() == "pageSharp"]
if _bp and _ps:
    _bg = lambda: [c for c in find_all(_bp[0].property("background"), lambda c: c.objectName() == "bellGlass")]
    js("Theme.calm = true"); pump(0.2)
    win.setProperty("jobTipHeadroomGb", -1)
    QMetaObject.invokeMethod(_bp[0], "open"); pump(0.8)
    check("a glass popup while a job runs: still glass, from one picture (not live)",
          js("Theme.liquidPageSharp !== null") is True and _ps[0].property("live") is False
          and bool(_bg()) and _bg()[0].isVisible(), str((js("Theme.glassPopups"), _ps[0].property("live"))))
    QMetaObject.invokeMethod(_bp[0], "close"); pump(0.6)
    check("...closed, the picture let go", js("Theme.liquidPageSharp === null") is True)
    win.setProperty("jobTipHeadroomGb", 1e9)
    QMetaObject.invokeMethod(_bp[0], "open"); pump(0.8)
    check("...too little VRAM free: the plain card, no picture made",
          js("Theme.liquidPageSharp === null") is True and not (_bg() and _bg()[0].isVisible()))
    QMetaObject.invokeMethod(_bp[0], "close"); pump(0.6)
    win.setProperty("jobTipHeadroomGb", -1)
    js("Theme.calm = false"); pump(0.2)
    QMetaObject.invokeMethod(_bp[0], "open"); pump(0.8)
    check("...open before the job: live", _ps[0].property("live") is True)
    js("Theme.calm = true"); pump(0.3)
    check("...a job starts under it: it stays glass, the picture stilled", js("Theme.liquidPageSharp !== null") is True
          and _ps[0].property("live") is False and _bg()[0].isVisible())
    QMetaObject.invokeMethod(_bp[0], "close"); pump(0.6)
    js("Theme.calm = false"); pump(0.2)
    win.setProperty("jobTipHeadroomGb", 1.0)
else:
    check("bell popup and pageSharp found", False)
# the window's buttons stay plain (user, 2026-12-03: the glass ones went again)
check("the window's buttons are plain, no glass", not find_all(root, lambda c: c.objectName() == "captionGlass"))
check("...the fields recessed: sunk in, no bend", _ffx0.property("recess") == 1 and _ffx0.property("refraction") == 0
      and _sfx.property("recess") == 0, f"{_ffx0.property('recess')} {_ffx0.property('refraction')}")
# a tooltip: hover a row with one, wait for it, its glass bends the window as drawn
tips = [t for t in find_all(root, lambda c: c.metaObject().className().startswith("HoverTip")
                            and c.parentItem() is not None and c.parentItem().isVisible()
                            and c.property("tip") and c.parentItem().width() > 40)]
shown = None
for t in tips[:12]:
    QTest.mouseMove(win, centre(t.parentItem())); pump(0.15)
    QTest.mouseMove(win, centre(t.parentItem()) + QPoint(2, 1)); pump(1.0)
    if t.property("showing"):
        shown = t; break
check("a tooltip shows (hovered)", shown is not None and js("Theme.tipsShowing") >= 1, str(js("Theme.tipsShowing")))
if shown is not None:
    tg = [c for c in find_all(shown.property("bubble"), lambda c: c.objectName() == "liquidGlass")]
    check("...as glass over the window as drawn, its edges bent",
          bool(tg) and tg[0].isVisible() and tg[0].property("useWindow") is True
          and js("Theme.liquidPageSharp !== null") is True and tg[0].property("refraction") > 0
          and shown.property("bubble").property("color").alpha() == 0)
    # the Apple look's glass, no calming, just 50 % frost, round corners (user, 2026-12-03)
    _tfx = [c for c in tg[0].childItems() if c.metaObject().className().startswith("QQuickShaderEffect")] if tg else []
    _bub = shown.property("bubble")
    # 100 % frost, 15 % brighter since 2026-12-05 ("100% frost on tooltips with a 15% brightness increase")
    check("...no calming and no ink guard, 100 % frost, brighter (veil 0.20), no tint, corners round (a capsule up to 18 px)",
          bool(_tfx) and _tfx[0].property("calmText") == 0 and _tfx[0].property("inkGuard") == 0
          and abs(_tfx[0].property("frost") - 1.0) < 1e-6 and abs(_tfx[0].property("veil") - 0.20) < 1e-6
          and _tfx[0].property("tintAmount") == 0
          and abs(_bub.property("radius") - min(18, _bub.property("height") / 2)) < 1e-6,
          f"{[(_tfx[0].property(k)) for k in ('calmText', 'inkGuard', 'frost', 'tintAmount')] if _tfx else None} "
          f"radius {_bub.property('radius')} h {_bub.property('height')}")
    QTest.mouseMove(win, QPoint(5, win.height() - 5)); pump(1.0)
    check("...gone, and the window's picture let go", js("Theme.tipsShowing") == 0
          and js("Theme.liquidPageSharp === null") is True, str(js("Theme.tipsShowing")))
    # while a job runs: glass only with VRAM to spare, read as the tip opens (user, 2026-12-05: "do the vram headroom
    # one") -- the window's jobTipHeadroomGb set out of reach, then to nothing, to see both
    js("Theme.calm = true"); pump(0.2)
    win.setProperty("jobTipHeadroomGb", 1e9)
    QTest.mouseMove(win, centre(shown.parentItem())); pump(0.15)
    QTest.mouseMove(win, centre(shown.parentItem()) + QPoint(2, 1)); pump(1.0)
    check("...while a job runs, too little VRAM free: no picture of the window is made (the tip stays solid)",
          js("Theme.tipsShowing") > 0 and js("Theme.liquidPageSharp === null") is True, str(js("Theme.tipsShowing")))
    QTest.mouseMove(win, QPoint(5, win.height() - 5)); pump(0.6)
    win.setProperty("jobTipHeadroomGb", -1)
    QTest.mouseMove(win, centre(shown.parentItem())); pump(0.15)
    QTest.mouseMove(win, centre(shown.parentItem()) + QPoint(2, 1)); pump(1.0)
    _ps = [o for o in win.findChildren(QObject) if o.objectName() == "pageSharp"]
    check("...room to spare: the tip is glass, from one picture (not kept live during the job)",
          js("Theme.tipsShowing") > 0 and js("Theme.liquidPageSharp !== null") is True
          and bool(_ps) and _ps[0].property("live") is False, str((js("Theme.tipsShowing"), bool(_ps))))
    QTest.mouseMove(win, QPoint(5, win.height() - 5)); pump(0.6)
    check("...and let go when it closes", js("Theme.liquidPageSharp === null") is True)
    win.setProperty("jobTipHeadroomGb", 1.0)
    js("Theme.calm = false"); pump(0.2)

# ---- the progress foot (user, 2026-12-03): a bare one is a slab of glass, inset like a section; a titled
# one ("Progress" section) has its section's glass and no slab of its own -- Splatting's bare (Depth Map's
# titled since 2026-12-03)
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(0.8)
bars = [b for b in find_all(root, lambda c: c.objectName() == "actionBar") if b.isVisible()]
bare = [b for b in bars if b.property("title") == ""]
check("the bare progress foot is glass, its contents inset as a section's",
      bool(bare) and all(b.property("footGlass") and b.property("padX") == js("Theme.sectionInset")
                         + (12 if b.property("compact") else 22)
                         + b.property("pillInset") for b in bare),
      str([(b.property("footGlass"), b.property("padX"), b.property("pillInset")) for b in bare]))
# ...a floating pill (user, 2026-12-03): a capsule, a shadow under it, no wider than pillMax
_fg = [c for c in find_all(bare[0], lambda c: c.objectName() == "footGlass")] if bare else []
_ffx = [c for c in _fg[0].childItems() if c.metaObject().className().startswith("QQuickShaderEffect")] if _fg else []
check("...a floating pill: a capsule with a shadow, at most pillMax wide, centred",
      bool(_ffx) and abs(_ffx[0].property("radius") - _fg[0].height() / 2) < 0.6
      and _ffx[0].property("shadow") > 0.5 and _fg[0].width() <= bare[0].property("pillMax") + 0.5
      and abs(_fg[0].parentItem().x() - (bare[0].width() - _fg[0].width()) / 2) < 0.6,
      f"r {_ffx[0].property('radius') if _ffx else '-'} w {_fg[0].width() if _fg else '-'}")
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 2), Q_ARG("QVariant", True)); pump(1.0)
titled = [b for b in find_all(root, lambda c: c.objectName() == "actionBar") if b.property("title") != ""]
check("...a titled one (Inpainting's Progress section) no slab of its own",
      bool(titled) and all(not b.property("footGlass") and b.property("padX") == 0 for b in titled), str(len(titled)))
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.6)

# ---- the 8/10-bit switch (user, 2026-12-03: "update the encoding preset pill"): a frosted trough, an accent thumb
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(1.0)
_segs = [s for s in find_all(root, lambda c: c.metaObject().className().startswith("SegmentedControl")) if s.isVisible()]
_sg = lambda s, n: [g for g in find_all(s, lambda c: c.objectName() == n)]
check("the 8/10-bit switch is glass: a frosted trough, an accent glass thumb, no solid faces",
      bool(_segs) and all(_sg(s, "segTroughGlass")[0].isVisible() and _sg(s, "segThumbGlass")[0].isVisible()
                          and s.property("color").alpha() == 0 for s in _segs), str(len(_segs)))
QMetaObject.invokeMethod(stage_, "show", Q_ARG("QVariant", 0), Q_ARG("QVariant", True)); pump(0.6)

# ---- the stage strip's hover drop-downs (Depth Map, Extra; user 2026-12-03): frosted glass, as the tooltips
from PySide6.QtCore import QObject as _QO
def _bar_model(b):
    m = b.property("model")
    return list(m.toVariant() if hasattr(m, "toVariant") else m or [])
_strip = [b for b in find_all(root, lambda c: c.metaObject().className().startswith("StageTabBar"))
          if b.isVisible() and "Extra" in _bar_model(b)]
_menus = list(_strip[0].findChildren(_QO, "tabHoverMenu")) if _strip else []   # a Popup: a child object, not an item
_mn = _menus[0] if _menus else None
if _mn is not None:
    _mn.setProperty("tabIndex", _bar_model(_strip[0]).index("Extra"))
    QMetaObject.invokeMethod(_mn, "open"); pump(0.6)
    _mg = [g for g in find_all(_mn.property("background"), lambda c: c.objectName() == "tabMenuGlass")] if _mn.property("background") else []
    check("a stage tab's hover drop-down is frosted glass over the window, while it shows",
          bool(_mg) and _mg[0].isVisible() and js("Theme.liquidPageSharp !== null") is True
          and _mn.property("background").property("color").alpha() == 0,
          f"glass {len(_mg)} visible {_mg[0].isVisible() if _mg else None} opened {_mn.property('opened')} "
          f"tips {js('Theme.tipsShowing')} calm {js('Theme.calm')} modal {js('Theme.modalOpen')} "
          f"page {js('Theme.liquidPageSharp !== null')} bg {_mn.property('background').property('color').alpha()}")
    QMetaObject.invokeMethod(_mn, "close"); pump(0.6)
    check("...closed: the window's picture let go", js("Theme.liquidPageSharp === null") is True)
else:
    check("a stage tab's hover drop-down is frosted glass over the window, while it shows", False, "no tabHoverMenu found")

# ---- the Resolution Preset picker (85% frost) and the theme popout (90%): clear glass (user, 2026-12-03)
from PySide6.QtCore import QObject as _QO
def _popup_glass(pop, name, frost, label):
    QMetaObject.invokeMethod(pop, "open"); pump(0.8)
    bg = pop.property("background")
    gl = [g for g in find_all(bg, lambda c: c.objectName() == name)] if bg else []
    fx = [c for c in gl[0].childItems() if c.metaObject().className().startswith("QQuickShaderEffect")] if gl else []
    check(f"{label}: clear glass over the window at {round(frost * 100)}% frost",
          bool(fx) and gl[0].isVisible() and gl[0].property("variant") == "clear"
          and abs(fx[0].property("frost") - frost) < 1e-6 and bg.property("color").alpha() == 0
          and js("Theme.liquidPageSharp !== null") is True,
          f"glass {len(gl)} visible {gl[0].isVisible() if gl else None} "
          f"frost {fx[0].property('frost') if fx else None} page {js('Theme.liquidPageSharp !== null')} "
          f"opened {pop.property('opened')} tips {js('Theme.tipsShowing')} calm {js('Theme.calm')} modal {js('Theme.modalOpen')}")
    QMetaObject.invokeMethod(pop, "close"); pump(0.6)
    check(f"{label}: closed, the window's picture let go", js("Theme.liquidPageSharp === null") is True)
js("Theme.calm = false"); pump(0.2)
from PySide6.QtCore import Q_ARG as _QA
_stage = [c for c in find_all(win.contentItem(), lambda c: c.objectName() == "stage")][0]
QMetaObject.invokeMethod(_stage, "show", _QA("QVariant", 0), _QA("QVariant", True)); pump(0.8)   # Depth Map: the picker
_stage.property("pages").property(0).toQObject().setProperty("engine", 0); pump(0.8)   # DepthCrafter itself
_pbs = [o for o in find_all(win.contentItem(), lambda c: c.metaObject().className().startswith("PresetButton")) if o.isVisible()]
_pps = [c for pb in _pbs for c in pb.findChildren(_QO) if c.property("opened") is not None]   # the Popup, not its item
if _pps:
    _popup_glass(_pps[0], "presetGlass", 0.95, "the Resolution Preset picker")
else:
    check("the Resolution Preset picker: clear glass", False, f"no popup ({len(_pbs)} PresetButtons)")
for _nm, _gl, _lb in (("projectPicker", "projectPickerGlass", "the project list"),
                     ("projectFoldersPanel", "projectFoldersGlass", "the Project Folders panel")):
    _pp = [o for o in win.findChildren(_QO) if o.objectName() == _nm and o.property("opened") is not None]
    if _pp:
        _popup_glass(_pp[0], _gl, 0.95, _lb)
    else:
        check(f"{_lb}: clear glass", False, f"no {_nm}")
_tp = [o for o in win.findChildren(_QO) if o.objectName() == "themePopup"]
if _tp:
    _popup_glass(_tp[0], "themePopupGlass", 1.0, "the theme popout")      # frosted through, 2026-12-07
else:
    check("the theme popout: clear glass", False, "no themePopup")

# ---- off again ----
shell.setProperty("liquidGlass", False); pump(1.0)
check("...off: the 8/10-bit switch solid again", bool(_segs) and all(not _sg(s, "segTroughGlass")[0].isVisible()
      and not _sg(s, "segThumbGlass")[0].isVisible() and s.property("color").alpha() > 0 for s in _segs))
check("...off: the foot bare again, nothing inset",
      all(not b.property("footGlass") and b.property("padX") == (js("Theme.sectionInset") if b.property("compact") else 0)
          for b in bare), str([b.property("padX") for b in bare]))
_spb = [c for c in find_all(root, lambda c: c.metaObject().className().startswith("AccentButton")
                            and c.property("text") in ("Edit Depth Map", "Fill Reach", "Detect Text"))]
check("off again: the Stereo Projection buttons' labels the theme's own, not glass's white (user, 2026-12-05)",
      len(_spb) == 3 and all(c.property("labelColor").name() == js("Theme.accentFg").name() for c in _spb),
      str([(c.property("text"), c.property("labelColor").name()) for c in _spb]) + " accentFg " + js("Theme.accentFg").name())
check("off again: the sources are let go", js("Theme.liquidSharp === null && Theme.liquidSoft === null") is True)
secs = sections()
check("...the sections are solid again", bool(secs) and all(s.property("color").alpha() == 255 for s in secs))
check("...buttons and faint text as before", js("Theme.dim(0.4)") == 0.4 and js("Theme.fgFaint").alpha() == 255)
check("...the band back, the text in the theme's own ink",
      js("Theme.groundInk").name() == js("Theme.fg").name())

# the window's glass rim (rimBand) is Main's backdrop alone: every other user of the shader sets it 0 -- an unset
# uniform isn't 0, and the theme picker's tiles showed an X of bent edges (user, 2026-12-17)
import re as _re
_qdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "qml", "Studio")
_bad = []
for _f in sorted(os.listdir(_qdir)):
    if not _f.endswith(".qml") or _f == "Main.qml":
        continue
    _src = open(os.path.join(_qdir, _f), encoding="utf-8").read()
    for _m in _re.finditer(r'fragmentShader: "shaders/liquid_backdrop\.frag\.qsb"', _src):
        if "property real rimBand: 0" not in _src[max(0, _m.start() - 400):_m.start()]:
            _bad.append(_f)
check("only the window's backdrop bends at its rim (swatches and tool windows set rimBand 0)", not _bad, str(_bad))
check("no QML warnings", not warnings, "; ".join(warnings[:3]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
print("last_jobs unchanged:", h0 == h1)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails or h0 != h1 else 0)
