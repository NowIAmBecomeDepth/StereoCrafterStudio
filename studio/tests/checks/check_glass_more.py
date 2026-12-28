"""More Liquid Glass (user, 2026-12-04): the checkboxes as glass cubes; the folder picker, Encoding Settings, the
centred prompts, the dropdown lists and the toasts as glass; the Depth Map Editor's picture on a glass panel and
its text boxes frosted; the dials' knob a lens that grows when grabbed over a reflective accent arc; the Glass
page's Text Box Frost; the accent picked on a colour wheel in place of the themes (with Dark / Light), Import
Background and Film Grain on the Glass page; the tool windows' own backdrop; the title bar's frost; Edge Fill's
path boxes wrapping instead of squashing. Offscreen: Qt's software renderer draws no ShaderEffect, so this checks
the wiring, not the pixels. Configs redirected; last_jobs.json untouched.
"""
import os, sys, tempfile, hashlib, time
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
import _fixtures  # noqa: E402
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QMetaObject, Q_ARG, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlEngine, QQmlExpression, QQmlComponent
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
    v = QQmlExpression(ctx, win, expr).evaluate()
    return v[0] if isinstance(v, tuple) else v


def named(it, name, visible=True):
    return [c for c in find_all(it, lambda c: c.objectName() == name) if c.isVisible() or not visible]


def ejs(obj, expr):
    v = QQmlExpression(QQmlEngine.contextForObject(obj), obj, expr).evaluate()
    return v[0] if isinstance(v, tuple) else v


def popup_of(name):
    return [o for o in win.findChildren(QObject) if o.objectName() == name and o.property("opened") is not None]


pump(1.5)
root = win.contentItem().parentItem() or win.contentItem()
shell = objs["Shell"]
stage = named(root, "stage", False)[0]
shell.setProperty("liquidTexture", "gradient")
shell.setProperty("liquidGlass", True); pump(1.0)
check("Liquid Glass on", js("Theme.liquid") is True)

# ---- the title bar frosted
check("the title bar's frost shows", bool(named(root, "titleFrost")))

# ---- toasts: glass over the backdrop (they live in the window, not a popup)
js('Theme.toast("info", "Glass", "a toast")'); pump(0.6)
tg = named(root, "toastGlass")
check("a toast is glass", bool(tg) and tg[0].parentItem().property("color").alpha() == 0)

# ---- the centred prompt: clear glass over the window, counted, no dimming
g0 = js("Theme.glassPopups")
js('win.pagePrompt.ask({ title: "Glass", message: "a question" })'); pump(0.8)
pg = [o for o in win.findChildren(QObject) if o.objectName() == "promptGlass"]
check("the prompt is glass", any(o.isVisible() for o in pg) and js("Theme.glassPopups") == g0 + 1,
      f"glassPopups {js('Theme.glassPopups')}")
pr = popup_of("prompt")
if pr:
    QMetaObject.invokeMethod(pr[0], "close"); pump(0.6)
check("...closed: no longer counted", js("Theme.glassPopups") == g0)

# ---- Splatting: the Blur Left Mix dropdown's list, a checkbox, a dial
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", False)); pump(1.2)
sp = stage.property("pages").property(1).toQObject()
drops = [c for c in find_all(sp, lambda c: c.metaObject().className().startswith("Dropdown") or
                             c.metaObject().className().startswith("SpDrop")) if c.isVisible()]
check("Splatting shows dropdowns", bool(drops), str(len(drops)))
if drops:
    def djs(expr):
        v = QQmlExpression(QQmlEngine.contextForObject(drops[0]), drops[0], expr).evaluate()
        return v[0] if isinstance(v, tuple) else v
    djs("popup.open()"); pump(0.6)
    dg = [o for o in win.findChildren(QObject) if o.objectName() == "dropdownGlass" and o.isVisible()]
    check("...a dropdown's list is glass", bool(dg) and js("Theme.glassPopups") == g0 + 1)
    djs("popup.close()"); pump(0.5)
    check("...closed: no longer counted", js("Theme.glassPopups") == g0)
cubes = [c for c in find_all(root, lambda c: c.objectName() == "checkCubeGlass") if c.isVisible()]
check("the checkboxes are glass cubes", bool(cubes), str(len(cubes)))
if cubes:
    box = cubes[0].parentItem()
    check("...the box itself clear over the glass, no outline", box.property("color").alpha() == 0
          and ejs(box, "border.width") == 0)
knobs = [c for c in find_all(root, lambda c: c.objectName() == "dialKnobGlass") if c.isVisible()]
check("the dials' knobs are glass", bool(knobs), str(len(knobs)))
if knobs:
    check("...clear while held: no haze, no ink guard", knobs[0].property("veilSet") == 0
          and knobs[0].property("inkGuard") == 0)
    # glass at rest too (user, 2026-12-05: "make the sliders and dials glass always without grabbing it"), less shiny
    check("...glass at rest too (no solid face over it), its light dimmed, no sheen", not [c for c in
          knobs[0].parentItem().childItems() if c.objectName() == "dialKnobFace" and c.isVisible()]
          and knobs[0].property("sheenSet") == 0 and knobs[0].property("light") < 0.21,
          str((knobs[0].property("light"), knobs[0].property("sheenSet"))))
check("the dials' accent arcs are reflective glass", bool(named(root, "dialGlassArc")))
sk = [c for c in find_all(root, lambda c: c.objectName() == "sliderKnobGlass") if c.isVisible()]
check("the sliders' grab glass is untinted", bool(sk) and all(k.property("veilSet") == 0 and k.property("inkGuard") == 0
                                                             for k in sk))

# ---- Text Box Frost
check("Text Box Frost: 95 % by default", abs(shell.property("liquidFieldFrost") - 0.95) < 1e-6
      and abs(js("Theme.liquidLookFor('field').frost") - 0.95) < 1e-6)
shell.setProperty("liquidFieldFrost", 0.4); pump(0.2)
check("...the text boxes follow it", abs(js("Theme.liquidLookFor('field').frost") - 0.4) < 1e-6)
shell.setProperty("liquidFieldFrost", 0.95); pump(0.1)

# ---- Extra: the Depth Map Editor, then Edge Fill
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 4), Q_ARG("QVariant", False)); pump(0.6)
extra = stage.property("loaders").property(4).toQObject().property("item")
extra.setProperty("tool", 1); pump(2.0)
check("the Depth Map Editor's picture sits on a glass panel", bool(named(root, "dePreviewPanel")))
fb = [c for c in find_all(root, lambda c: c.objectName() == "fieldBackGlass") if c.isVisible()]
check("...its text boxes are frosted field glass", bool(fb), str(len(fb)))
extra.setProperty("tool", 2); pump(1.5)
boxes = named(root, "edgeFillPathBoxes")
kids = [c for c in boxes[0].childItems() if c.isVisible()] if boxes else []
check("Edge Fill's path boxes never squashed (each >= 200 px; they wrap)", bool(kids)
      and all(c.width() >= 200 for c in kids), str([round(c.width()) for c in kids]))

# ---- the folder picker and Encoding Settings
fp = popup_of("folderPicker")
check("a folder picker is there", bool(fp))
if fp:
    fp[0].setProperty("visible", True); pump(0.8)
    fg = [o for o in win.findChildren(QObject) if o.objectName() == "folderPickerGlass" and o.isVisible()]
    check("...it is glass", bool(fg))
    fp[0].setProperty("visible", False); pump(0.6)
enc = [o for o in win.findChildren(QObject) if o.property("mergeAll") is not None and o.property("opened") is not None]
check("Encoding Settings are there", bool(enc))
if enc:
    QMetaObject.invokeMethod(enc[0], "open"); pump(0.8)
    eg = [o for o in win.findChildren(QObject) if o.objectName() == "encodingGlass" and o.isVisible()]
    check("...glass", bool(eg))
    QMetaObject.invokeMethod(enc[0], "close"); pump(0.6)
check("every glass popup let go", js("Theme.glassPopups") == g0, str(js("Theme.glassPopups")))

# ---- the accent on a colour wheel
acc0 = js("Theme.accent").name()
shell.setProperty("liquidAccent", "#ff8800"); pump(1.2)
check("the wheel's accent is the accent", js("Theme.accent").name() == "#ff8800", js("Theme.accent").name())
check("...a light one takes the dark ink", js("Theme.accentLight") is True and js("Theme.accentFg").name() == "#101010")
shell.setProperty("liquidAccent", "#202060"); pump(1.2)
check("...a dark one white", js("Theme.accentLight") is False and js("Theme.accentFg").name() == "#ffffff")
tp = popup_of("themePopup")
tp[0].parent().setProperty("page", 0)
QMetaObject.invokeMethod(tp[0], "open"); pump(1.0)
body = tp[0].property("contentItem")
# two pages since 2026-12-07, the page the look: Liquid Glass's has six accents from the background and More...,
# the wheel in a popup of its own
check("the Liquid Glass page: six accent ideas and More..., not the themes", len(named(body, "accentIdea")) == 6
      and bool(named(body, "accentMore")) and not named(body, "darkPalettes") and not named(body, "lightPalettes"))
check("...Dark / Light offered, as the grabber's clear glass", bool(named(body, "liquidDarkLight"))
      and named(body, "liquidDarkLight")[0].property("clearThumb") is True)
ap = [o for o in win.findChildren(QObject) if o.objectName() == "accentPopup"]
if ap:
    QMetaObject.invokeMethod(ap[0], "open"); pump(0.8)
    check("...More... opens the wheel, its brightness and the themes' own accents",
          ap[0].property("opened") is True and bool(named(ap[0].property("contentItem"), "accentPresets"))
          and bool(named(ap[0].property("contentItem"), "accentBrightness")))
    QMetaObject.invokeMethod(ap[0], "close"); pump(0.5)
else:
    check("...More... opens the wheel", False, "no accentPopup")
check("...the gradients, light streaks and textures; Film Grain; the dials under Adjust Glass",
      all(named(body, n) for n in ("liquidGradients", "liquidStreaks", "liquidPatterns", "glassGrainSwitch",
                                   "liquidFieldFrost")))
# the light streak pictures (user, 2026-12-08): six pictures after the light leaks, sharp at 4K, the leaks' live grain
# on them, and your own picture kept apart
from PySide6.QtGui import QImageReader, QImage
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
_sr = named(body, "liquidStreaks")[0]
_lt = lambda: [t for t in find_all(_sr, lambda c: c.objectName() == "liquidTile")]
_pk = [k["key"] for k in js("Theme.liquidStreakPictures").toVariant()] if hasattr(js("Theme.liquidStreakPictures"), "toVariant") \
    else [k["key"] for k in js("Theme.liquidStreakPictures")]
check("the light streaks row: the thirteen leaks, then the six pictures",
      len(_lt()) == 19 and sorted(t.property("streakKey") for t in _lt() if t.property("streakKey")) == sorted(_pk),
      f"{len(_lt())} tiles, {_pk}")
_sz = [QImageReader(str(REPO / "studio/qml/Studio/streaks" / (k + ".jpg"))).size() for k in _pk]
check("...each picture on disk, 3840 x 2880 (a full 4K screen, cover-cropped)",
      len(_sz) == 6 and all(s.width() == 3840 and s.height() == 2880 for s in _sz), str([(s.width(), s.height()) for s in _sz]))
_own = tmp / "own.png"; _oi = QImage(64, 48, QImage.Format_RGB32); _oi.fill(0x336699); _oi.save(str(_own))
shell.setProperty("liquidImage", str(_own)); shell.setProperty("liquidOwnImage", str(_own))
shell.setProperty("liquidTexture", "picture"); pump(0.4)
_bs = [o for o in win.findChildren(QObject) if o.metaObject().indexOfProperty("picGrain") >= 0
       and o.property("bgKind") is not None and o.metaObject().className().startswith("QQuickShaderEffect")]


def _tap(item):
    p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(int(p.x()), int(p.y()))); pump(0.5)


_st = [t for t in _lt() if t.property("streakKey") == "spectrum-blade"][0]
QMetaObject.invokeMethod(_sr, "positionViewAtEnd"); pump(0.4)
_tap(_st)
check("...a click on Spectrum Blade: the picture background is it, the tile picked",
      shell.property("liquidTexture") == "picture" and shell.property("liquidImage").replace("\\", "/").endswith(
          "/streaks/spectrum-blade.jpg") and _st.property("current") is True, shell.property("liquidImage"))
check("...the backdrop puts the leaks' live grain on it", bool(_bs) and _bs[0].property("picGrain") == 1,
      str([b.property("picGrain") for b in _bs]))
# the bare picture UNDER the shader that draws it with its texture and grain (user, 2026-12-08: "they do not overlay
# on the new backgrounds" -- declared after it, the plain Image covered the shader's output)
_bk = named(root, "liquidBackdrop", visible=False)
_kids = _bk[0].childItems() if _bk else []
_img = [c for c in _kids if c.metaObject().className().startswith("QQuickImage")]
_shd = [c for c in _kids if c is _bs[0]] if _bs else []
_stack = lambda it: (it.z(), _kids.index(it))
check("...the bare picture is drawn under the shader (its texture and grain show)",
      bool(_img) and bool(_shd) and _stack(_img[0]) < _stack(_shd[0]),
      str([(c.metaObject().className(), c.z()) for c in _kids]))
_ownt = [t for t in find_all(named(body, "liquidGradients")[0], lambda c: c.objectName() == "liquidTile")
         if t.property("isPicture")]
check("...your own picture's tile not picked, still yours", bool(_ownt) and _ownt[0].property("current") is False
      and _ownt[0].property("ownImage") == str(_own))
QMetaObject.invokeMethod(named(body, "liquidGradients")[0], "positionViewAtEnd"); pump(0.4)
_tap(_ownt[0])
check("...its click puts your picture back, no grain on it", shell.property("liquidImage") == str(_own)
      and _ownt[0].property("current") is True and _bs[0].property("picGrain") == 0)
shell.setProperty("liquidTexture", "gradient"); shell.setProperty("liquidImage", ""); shell.setProperty("liquidOwnImage", "")
pump(0.3)
QMetaObject.invokeMethod(tp[0], "close"); pump(0.6)
shell.setProperty("liquidAccent", ""); pump(1.2)
check("Use the Theme's Own: the theme's accent back", js("Theme.accent").name() == acc0, js("Theme.accent").name())
shell.setProperty("liquidAccent", "#ff8800")
shell.setProperty("liquidGlass", False); pump(1.2)
check("without Liquid Glass the wheel's accent is ignored", js("Theme.accent").name() == acc0)
shell.setProperty("liquidAccent", "")
shell.setProperty("liquidGlass", True); pump(1.0)

# ---- a tool window's own backdrop: the glass in it bends that, not Main's
comp = QQmlComponent(engine)
comp.setData(b'''import QtQuick
import QtQuick.Window
import Studio
Window {
    width: 300; height: 200; visible: true
    property Item glassBackdrop: Theme.liquid ? own : null
    GlassBackdrop { id: own }
    Item { objectName: "probe"; x: 20; y: 20; width: 100; height: 40; LiquidGlass { objectName: "probeGlass" } }
}''', QUrl("file:///probe.qml"))
tw = comp.create()
check("a tool window builds with its own backdrop", tw is not None, "; ".join(e.toString() for e in comp.errors()))
if tw is not None:
    pump(0.6)
    pg2 = [o for o in tw.findChildren(QObject) if o.objectName() == "probeGlass"][0]
    own = [o for o in tw.findChildren(QObject) if o.objectName() == "glassBackdrop"][0]
    check("...its glass bends the window's own backdrop", pg2.property("target") == own and pg2.isVisible())
    tw.close(); tw.deleteLater(); pump(0.2)

# ---- second round (user, 2026-12-04)
tf = named(root, "titleFrost")
check("the title frost reaches the window's top: the bar's whole height", bool(tf) and tf[0].y() == 0
      and abs(tf[0].height() - tf[0].parentItem().height()) < 0.5, str([(c.y(), c.height()) for c in tf]))
tbtn = named(root, "themeButton")
check("the theme button says Liquid Glass", bool(tbtn) and any(
    c.property("text") == "Liquid Glass" for c in find_all(tbtn[0], lambda c: c.property("text") is not None)))
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", False)); pump(1.0)
th = [c for c in find_all(root, lambda c: c.objectName() == "segThumbGlass") if c.isVisible()]
check("the segmented grabbers bend only at the rim: no magnify, no bow", bool(th) and all(
    t.property("magnify") == 0 and t.property("curve") == 0 for t in th), str(len(th)))
kk = [c for c in find_all(root, lambda c: c.objectName() == "stageKey") if c.isVisible()]
kkg = [g for g in find_all(kk[0], lambda c: c.objectName() == "liquidGlass")] if kk else []
check("...the stage key too", bool(kkg) and kkg[0].property("magnify") == 0 and kkg[0].property("curve") == 0,
      str([(k.property("motion"), k.property("lift"), k.property("x"), k.property("restX")) for k in kk]))
check("the sliders' tracks are glass (a groove, a glass rod)", bool(named(root, "sliderTroughGlass"))
      and bool(named(root, "sliderFillGlass")))
tp[0].parent().setProperty("page", 0)
QMetaObject.invokeMethod(tp[0], "open"); pump(1.0)
body = tp[0].property("contentItem")
check("the Liquid Glass page: no Frosted Glass or Opacity (they're Minimalist's)",
      not named(body, "frostedGlassCard") and not named(body, "glassOpacityKnob") and not named(body, "glassSwitch"))
QMetaObject.invokeMethod(tp[0], "close"); pump(0.6)
cw = [o for o in win.findChildren(QObject) if o.objectName() == "consoleWindow"]
cw = cw or [o for o in qapp.topLevelWindows() if o.objectName() == "consoleWindow"]
check("the console window is there", bool(cw))
if cw:
    cw[0].setProperty("open", True); pump(1.0)
    cg = [o for o in cw[0].findChildren(QObject) if o.objectName() == "consoleGlass"]
    cb = [o for o in cw[0].findChildren(QObject) if o.objectName() == "glassBackdrop"]
    check("...Liquid Glass: its own backdrop, the log on glass", bool(cg) and cg[0].isVisible() and bool(cb)
          and cg[0].property("target") == cb[0], f"{len(cg)} {len(cb)}")
    cw[0].setProperty("open", False); pump(0.6)

shell.setProperty("liquidGlass", False); pump(1.0)
check("glass off: checkboxes solid again", not [c for c in find_all(root, lambda c: c.objectName() == "checkCubeGlass")
                                               if c.isVisible()])
check("no QML warnings", not warnings, "; ".join(warnings[:3]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
print("last_jobs unchanged:", h0 == h1)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails or h0 != h1 else 0)
