"""Meta Quest preview, stages 1 and 2 (user, 2026-11-07; studio/quest_display.py), real app,
offscreen, over the synthetic fixtures -- never a real OpenXR runtime: the loader and
runtime are faked as installed and the headset thread is a stand-in the check drives.

  * both pages list "Meta Quest"; greyed out with its own tip when nothing is installed
    (Glasses-Free 3D's tip unchanged beside it);
  * the engines render it as Glasses-Free 3D (the generated _Var.get) while the stored
    view stays "Meta Quest";
  * Merging / Splatting: the page shows the left eye, the full pair goes to the headset
    and not to the SR display;
  * picking it starts the headset thread with the last pair; the banner follows the
    thread's states; another view stops it after the grace; a job stops it at once
    ("paused") and it comes back with the last frame; a stopped thread's late reports
    are dropped; an error stops it until the view is picked again;
  * the screen: grip moves it, both grips resize it, sticks, presets; kept in
    config/quest.json;
  * the Headset Controls window is Full Preview's own controls window (transport, tools, UI Scale)
    with the screen's row, the backgrounds and the readout at its foot; see-through while worn;
  * stage 2, the Headset Controls window: shown while the headset is worn (and after, until
    the session ends), only the active stage's; each redraw copied to the panel (none while
    nothing changes); the mouse's arrow drawn in; the mouse kept in it while worn, Esc lets
    it go until the headset comes off and on; a stick on the panel resizes it; pointing picks
    the panel or the screen, a grip carries it, both grips size it;
  * no QML warnings. Configs and last_jobs.json redirected.
"""
import os, sys, tempfile, hashlib, time, json, math
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
os.environ["STUDIO_XR_CHECKS"] = "1"          # the hub runs -- with the stand-in thread below
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
import _fixtures
import numpy as np
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, QObject, QPointF, qInstallMessageHandler
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if (".qml" in m or "qml" in m.lower()) else None)
from PySide6.QtGui import QGuiApplication
from studio import quest_display as Q
from studio import sr_display

# ---- installed (faked), and the headset thread a stand-in -----------------------------
Q.loader_path = lambda: "C:/fake/openxr_loader.dll"
Q.active_runtime = lambda: "C:/fake/oculus_openxr_64.json"
threads = []


class FakeThread:
    def __init__(self, loader, report, screen):
        self.report, self.screen = report, dict(screen)
        self.pairs, self.panels, self.started, self.stopped = [], [], False, False
        self.presets, self.recentred, self.surrounds = [], 0, []
        self.tints = []
        self.picks = None
        threads.append(self)

    def start(self):
        self.started = True

    def is_alive(self):
        return self.started and not self.stopped

    def join(self, *_):
        pass

    def stop(self):
        self.stopped = True

    def set_pair(self, arr):
        self.pairs.append(arr)

    def set_panel(self, arr):
        self.panels.append(arr)

    def preset(self, name):
        self.presets.append(name)

    def recenter(self):
        self.recentred += 1

    def set_surround(self, name):
        self.surrounds.append(name)

    def set_picks(self, on):
        self.picks = on

    def set_tint(self, rgb):
        self.tints.append(tuple(rgb))


Q._XrThread = FakeThread
sr_offered = {}
sr_display.offer_frame = lambda stage, image: sr_offered.__setitem__(stage, image)

from studio import app as A
merge_fx = _fixtures.copy("merge", tmp / "mfx")
splat_fx = _fixtures.copy("small", tmp / "sfx")
MQ = Q.SOURCE

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
shell = objs["Shell"]
shell.setProperty("uiScale", "1.0")
win.show()
hub = objs["Quest"]
hub._stop_timer.setInterval(300)              # the grace, shortened for the check
fails = []


def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok:
        fails.append(label)


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)


def until(cond, sec=30):
    end = time.time() + sec
    while not cond() and time.time() < end:
        pump(0.05)
    return cond()


def find_all(it, pred, out):
    for c in it.childItems():
        if pred(c):
            out.append(c)
        find_all(c, pred, out)
    return out


def jsv(v):
    return v.toVariant() if hasattr(v, "toVariant") else v


pump(1.0)
stage = find_all(win.contentItem(), lambda c: c.objectName() == "stage", [])[0]


def page(index):
    QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", index), Q_ARG("QVariant", True)); pump(1.0)
    return stage.property("pages").property(index).toQObject()


def boxes(pg):
    return find_all(pg, lambda c: c.objectName() in ("flipFront", "flipBack"), [])


def banner(pg):
    t = find_all(pg, lambda c: c.objectName() == "questBannerText", [])
    b = find_all(pg, lambda c: c.objectName() == "questBanner", [])
    return (t[0].property("text") if t else None), (b[0].property("opacity") if b else None)


def report(th, kind, value):
    th.report(kind, value); pump(0.15)


# ---- listed on both pages; greyed with its own tip when not installed ----------------
check("the hub is up, nothing started", hub.property("available") is True and not threads, str(hub.property("whyNot")))
for index, name in ((1, "Splatting"), (3, "Merging")):
    bx = boxes(page(index))
    check(f"{name}: Meta Quest in Front and Back",
          len(bx) == 2 and all(MQ in list(jsv(b.property("model")) or []) for b in bx))
    check(f"{name}: ...not greyed out", all(MQ not in list(jsv(b.property("disabledItems")) or []) for b in bx))
hub._why = "Meta Quest needs a PC VR app set as the OpenXR runtime: test."
hub.changed.emit(); pump(0.3)
bx = boxes(page(3))
tips = [jsv(b.property("disabledTips")) or {} for b in bx]
check("not installed: greyed, with its own tip",
      all(MQ in list(jsv(b.property("disabledItems")) or []) for b in bx)
      and all(t.get(MQ) == hub._why for t in tips), str(tips))
check("...Glasses-Free 3D's tip unchanged beside it",
      all("Leia's SR platform" in (t.get("Glasses-Free 3D") or "") for t in tips), str(tips))
before = shell.property("mergeFlipFront")
QMetaObject.invokeMethod(bx[0], "activated", Q_ARG(int, list(jsv(bx[0].property("model"))).index(MQ))); pump(0.3)
check("...and a pick of it is not taken", shell.property("mergeFlipFront") == before and not threads)
hub._why = ""
hub.changed.emit(); pump(0.3)

# ---- Merging: rendered as Glasses-Free 3D, the pair to the headset ------------------------
mpage = page(3)
mg = objs["Merging"]; mst = mg.property("settings"); mpv = mg.property("previewer")
for k, v in {"inpainted_folder": str(merge_fx / "inpainted"), "original_folder": str(merge_fx / "orig"),
             "mask_folder": str(merge_fx / "mask"), "output_folder": str(tmp / "merged"),
             "encoding_encoder": "Force CPU", "codec": "H.264", "use_gpu": False,
             "preview_source": "Side-by-Side", "preview_size": "100%"}.items():
    mst.setProperty(k, v)
shell.setProperty("mergeFlipFront", "Blended Image"); pump(0.3)
mpv.load()
check("Merging: preview loads", until(lambda: mpv.property("loaded") and not mpv.property("loading"), 60))
pump(0.5)
shell.setProperty("mergeFlipFront", MQ); pump(0.3)
check("Merging: the stored view is Meta Quest", mst.property("preview_source") == MQ, str(mst.property("preview_source")))
check("Merging: Meta Quest shows the left eye (the clip's width)",
      until(lambda: mpv.property("stereo3d") and mpv.property("imageWidth") == 320, 15),
      f"{mpv.property('imageWidth')} stereo3d={mpv.property('stereo3d')}")
eng = mpv._engine
check("...the engine renders it as Glasses-Free 3D", eng.preview_source_var.get() == "Glasses-Free 3D"
      and Q.is_quest(eng), str(eng.preview_source_var.get()))
pair = hub._last.get("merging")
check("Merging: the headset gets the full side-by-side (each eye 320 wide)",
      pair is not None and pair.shape == (180, 640, 3), str(None if pair is None else pair.shape))
check("...and the SR display gets nothing", "merging" not in sr_offered, str(list(sr_offered)))
img = mpv.provider._images.get("frame")
shown = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())[:, :320 * 3].reshape(180, 320, 3)
check("Merging: the page's picture is that pair's left eye", pair is not None and np.array_equal(shown, pair[:, :320]))

# ---- the session follows the page ----------------------------------------------------------
check("picked: the headset thread started", until(lambda: len(threads) == 1 and threads[0].started, 3), str(len(threads)))
t1 = threads[0]
check("...handed the latest pair", until(lambda: any(p is not None and p.shape == (180, 640, 3) for p in t1.pairs), 5))
check("...with the saved screen (65 in at 2.5 m by default)", t1.screen == {**Q.DEFAULT_SCREEN, "panel_scale": 0.0}, str(t1.screen))
check("banner: starting", until(lambda: banner(mpage)[0] == Q.MESSAGES["starting"], 3), str(banner(mpage)))
for st in ("no_headset", "put_on", "on"):
    report(t1, "state", st)
    check(f"banner: {st}", banner(mpage)[0] == Q.MESSAGES[st] and hub.property("state") == st, str(banner(mpage)))
report(t1, "runtime", "Oculus")
check("the runtime's name kept", hub.property("runtimeName") == "Oculus")

shell.setProperty("mergeFlipFront", "Blended Image"); pump(0.1)
check("another view: kept through the grace (turning the card over doesn't cycle it)", not t1.stopped)
check("...then the session ends", until(lambda: t1.stopped, 3) and hub.property("state") == "idle")
check("...banner gone", until(lambda: (banner(mpage)[1] or 0) < 0.01, 2), str(banner(mpage)))
shell.setProperty("mergeFlipFront", MQ); pump(0.4)
check("picked again: a new session", len(threads) == 2 and threads[1].started)
t2 = threads[1]
report(t1, "state", "on")
check("...a stopped session's late report is dropped", hub.property("state") == "starting", hub.property("state"))
report(t2, "state", "on")

_fixtures.fake_busy(objs["Inpainting"], True); pump(0.4)
check("a job: the session ends at once", t2.stopped and hub.property("calm") is True)
check("...paused, said on the page", hub.property("state") == "paused" and banner(mpage)[0] == Q.MESSAGES["paused"],
      str(banner(mpage)))
_fixtures.fake_busy(objs["Inpainting"], False); pump(0.4)
check("job done: back, with the last frame",
      len(threads) == 3 and threads[2].started and any(p is not None and p.shape == (180, 640, 3) for p in threads[2].pairs))
t3 = threads[2]
report(t3, "error", "the active OpenXR runtime has no Direct3D 11 support")
check("an error: said on the page, the thread let go",
      hub.property("state") == "error" and "Direct3D 11" in (banner(mpage)[0] or "") and hub._thread is None)
pump(0.5)
check("...and not retried while the view stays", len(threads) == 3)
shell.setProperty("mergeFlipFront", "Blended Image"); pump(0.6)
shell.setProperty("mergeFlipFront", MQ); pump(0.4)
check("...picked again: retried", len(threads) == 4 and threads[3].started)

# ---- stage 2: the Headset Controls window ------------------------------------------------------
def controls(stage_name):
    ws = [w for w in qapp.topLevelWindows() if w.objectName() == "headsetControls" and w.property("stage") == stage_name]
    return ws[0] if ws else None


def item0(win_, name):
    got = find_all(win_.contentItem(), lambda c: c.objectName() == name, [])
    return got[0] if got else None


t4 = threads[3]
hc = controls("merging")
check("Headset Controls: one per stage, hidden before the headset is on",
      hc is not None and controls("splatting") is not None and not hc.isVisible())
report(t4, "state", "put_on")
check("...not while the headset waits to be put on", not hc.isVisible())
rails = [find_all(mpage, lambda c, n=n: c.objectName() == n, [])[0] for n in ("mergeLeftRail", "mergeRightRail")]
rail_geo = [(r.parentItem().objectName(), r.x(), r.y(), r.width(), r.height()) for r in rails]
report(t4, "state", "on")
check("headset on: Merging's window shows", until(lambda: hc.isVisible(), 3) and not controls("splatting").isVisible())
check("...Merging's two rails lent to it (the real controls)", all(r.window() is hc or r.window() == hc for r in rails),
      str([r.window() for r in rails]))
check("...in its columns, as wide as them", all(abs(r.width() - r.parentItem().width()) < 1 and r.x() == 0 for r in rails),
      str([(r.width(), r.parentItem().width()) for r in rails]))
_cn = item0(hc, "stereoClipName")
check("...the clip's name on it", _cn is not None and str(_cn.property("text")) == str(mpv.property("clips")[mpv.property("videoIndex")]),
      str(_cn and _cn.property("text")))
check("...copied to the panel", until(lambda: hub.grabs > 0 and any(p is not None for p in t4.panels), 3), str(hub.grabs))
pan = [p for p in t4.panels if p is not None][-1]
dpr = pan.shape[1] / hc.width()
check("worn: the window has no ground of its own, so its copy is see-through between the sections (and not on them)",
      hc.property("seeThrough") is True and pan[:, :, 3].min() < 40 and pan[:, :, 3].max() > 230,
      f"alpha {pan[:, :, 3].min()}..{pan[:, :, 3].max()}, {(pan[:, :, 3] < 40).mean():.0%} clear")
check("...the pane told the theme's ground", t4.tints and all(0 <= v <= 1 for v in t4.tints[-1]) and t4.tints[-1] != Q.TINT_DEFAULT,
      str(t4.tints[-1:]))
_name = item0(hc, "stereoClipName")
_pal, _names = shell.property("paletteIndex"), jsv(shell.property("palettes"))
for _dark in (True, False):
    shell.setProperty("paletteIndex", next(i for i, x in enumerate(_names) if bool(x["isDark"]) == _dark)); pump(0.8)
    check(f"worn, in a {'dark' if _dark else 'light'} theme: white text, and the pane told a dark ground",
          _name.property("color").lightnessF() > 0.75 and max(t4.tints[-1]) < 0.12,
          f"{_name.property('color').name()} {t4.tints[-1:]}")
shell.setProperty("paletteIndex", _pal); pump(0.8)
_full = [w for w in qapp.topLevelWindows() if w.objectName() == "stereoControls" and w.property("stage") == "merging"][0]
def names_in(w):
    return {c.objectName() for c in find_all(w.contentItem(), lambda c: bool(c.objectName()), [])}
_missing = {n for n in names_in(_full) if n.startswith("stereoControls") and "Prompt" not in n and "Toasts" not in n} - names_in(hc)
check("...it is Full Preview's window: all its own controls are on it", not _missing, str(sorted(_missing)))
check("...Full Preview's own one has no headset row", "headsetFoot" not in names_in(_full) and "headsetFoot" in names_in(hc))
check("...at the window's size (device px), RGBA", pan.shape[2] == 4 and abs(pan.shape[0] - hc.height() * dpr) <= 1,
      f"{pan.shape} for {hc.width()}x{hc.height()}")
pump(1.0)
g0 = hub.grabs
pump(1.0)
check("...nothing changes: no more copies (nothing redraws on its own)", hub.grabs == g0, f"{g0} -> {hub.grabs}")
mpv.seek(5); pump(1.0)
check("...the frame moves: copied again", hub.grabs > g0, f"{g0} -> {hub.grabs}")
hub._cursor_at = None
plain = hub.panel_picture()
hub._cursor_at = (40.0, 30.0, dpr)
arrowed = hub.panel_picture()
diff = np.argwhere(np.any(plain != arrowed, axis=2))
check("the mouse's arrow drawn in at the mouse", len(diff) > 20 and diff[:, 1].min() >= 38 and diff[:, 0].min() >= 28,
      f"{len(diff)} px from {diff.min(axis=0) if len(diff) else None}")
# ...on a 150% screen too: the copy carries dpr 1.5, and the arrow is in its own pixels, not 1.5x them
# (user, 2026-11-08: the arrow showed at 1.5x the mouse's place)
from PySide6.QtGui import QImage
_keep_img = hub._panel_img
_hi = QImage(900, 600, QImage.Format.Format_RGBA8888)
_hi.fill(0xFF202020)
_hi.setDevicePixelRatio(1.5)
hub._panel_img = _hi
hub._cursor_at = (500.0, 300.0, 1.5)
_arr = hub.panel_picture()
_white = np.argwhere(np.all(_arr[:, :, :3] > 240, axis=2))
check("the arrow at the mouse on a 150% copy (not at 1.5x it)",
      len(_white) > 20 and 500 <= _white[:, 1].min() <= 506 and 300 <= _white[:, 0].min() <= 306
      and _white[:, 1].max() < 560, f"{len(_white)} px from {_white.min(axis=0) if len(_white) else None}")
hub._panel_img = _keep_img
hub._cursor_at = None
check("the mouse kept in the window while the headset is on", until(lambda: hub._confined is not None, 2), str(hub._confined))
QMetaObject.invokeMethod(hub, "freeMouse"); pump(0.5)
check("Esc: let go", hub._confined is None and hub.property("mouseFree") is True)
hint = hc.findChild(QObject, "headsetMouseHint")
check("...the window says so", hint is not None and "free" in str(hint.property("text")).lower(), str(hint and hint.property("text")))
report(t4, "state", "put_on")
check("headset off: the window stays (until the session ends), the mouse free", hc.isVisible() and hub._confined is None)
report(t4, "state", "on")
check("headset back on: the mouse kept again", until(lambda: hub._confined is not None, 2) and hub.property("mouseFree") is False)
hc.resize(hc.minimumWidth() + 300, hc.minimumHeight() + 100); pump(0.3)
w_before, h_before = hc.width(), hc.height()
report(t4, "shape", (int(round(-120 * dpr)), int(round(-40 * dpr))))
_scr = hc.screen().availableGeometry()
_want_w = max(hc.minimumWidth(), min(int(_scr.width() * 0.95), w_before - 120))
_want_h = max(hc.minimumHeight(), min(int(_scr.height() * 0.9), h_before - 40))
check("a stick on the panel resizes the window", until(lambda: hc.width() == _want_w and hc.height() == _want_h, 2)
      and hc.height() < h_before,
      f"{w_before}x{h_before} -> {hc.width()}x{hc.height()}")
report(t4, "shape", (100000, 0))
scr = hc.screen().availableGeometry()
check("...never past 95% of its screen (nor under its minimum)",
      hc.width() == max(hc.minimumWidth(), int(scr.width() * 0.95)), f"{hc.width()} on {scr.width()}")
report(t4, "shape", (-100000, -100000))
check("...never past its minimum", hc.width() == hc.minimumWidth() and hc.height() == hc.minimumHeight(),
      f"{hc.width()}x{hc.height()}")
_fixtures.fake_busy(objs["Inpainting"], True); pump(0.5)
check("a job: the window goes, the mouse let go", not hc.isVisible() and hub._confined is None)
_fixtures.fake_busy(objs["Inpainting"], False); pump(0.5)
back = [(r.parentItem().objectName(), r.x(), r.y(), r.width(), r.height()) for r in rails]
check("...the rails back on the page, where they were", back == rail_geo, f"{back} vs {rail_geo}")
t5 = threads[-1]
report(t5, "state", "on")
check("job done, headset on: back", until(lambda: hc.isVisible(), 3) and t5 is not t4)
report(t5, "panel_scale", 0.0009)
saved = json.loads((tmp / "config" / "quest.json").read_text())
check("the panel's size kept too", abs(saved.get("panel_scale", 0) - 0.0009) < 1e-12, str(saved))
t4 = t5

# ---- the screen: kept, and the controllers' maths ------------------------------------------
report(t4, "screen", (3.0, 4.0))
saved = json.loads((tmp / "config" / "quest.json").read_text()) if (tmp / "config" / "quest.json").exists() else {}
check("the screen's size and distance kept in config/quest.json",
      saved.get("width") == 3.0 and saved.get("distance") == 4.0, str(saved))
hub.preset("theater"); pump(0.1)
check("a preset goes to the running session", t4.presets == ["theater"])
btn = hc.findChild(QObject, "headsetTv")
QMetaObject.invokeMethod(btn, "clicked"); pump(0.2)
check("...and from the window's TV button", t4.presets == ["theater", "tv"], str(t4.presets))

# ---- stage 3: the divergence readout, the IPD, what is around the screen ---------------------
def txt(win_, name):
    o = win_.findChild(QObject, name)
    return (str(o.property("text")), bool(o.property("visible"))) if o is not None else (None, False)


check("the readout: the active stage's frame width (each eye)", hub.property("frameWidth") == 320,
      str(hub.property("frameWidth")))
check("...the screen's size said", "3.00 m wide at 4.00 m" in txt(hc, "headsetScreenSize")[0], txt(hc, "headsetScreenSize")[0])
_r = txt(hc, "headsetReadout")[0]
check("...3 m wide, 63 mm assumed: the eyes diverge past 2.10% (7 px of 320)",
      "2.10%" in _r and "(7 px)" in _r and "(assumed)" in _r, _r)
check("...Merging has no clip's farthest background: no verdict", txt(hc, "headsetVerdict") == ("", False),
      str(txt(hc, "headsetVerdict")))
report(t4, "ipd", 0.068)
_r = txt(hc, "headsetReadout")[0]
check("the headset's IPD (68 mm) takes over: 2.27%", "IPD 68.0 mm" in _r and "assumed" not in _r and "2.27%" in _r, _r)
saved = json.loads((tmp / "config" / "quest.json").read_text())
check("...kept in config/quest.json", saved.get("ipd") == 0.068, str(saved))
report(t4, "ipd", 0.2)
check("...an unbelievable one ignored", hub.property("ipd") == 0.068)


def item(win_, name):          # a Repeater's items are the window's by sight, not by QObject parent
    got = find_all(win_.contentItem(), lambda c: c.objectName() == name, [])
    return got[0] if got else None


def kept():
    return json.loads((tmp / "config" / "quest.json").read_text())


def pick(key):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    it = item(hc, "headsetBackground_" + key)
    QTest.mouseClick(hc, Qt.LeftButton, Qt.NoModifier, it.mapToScene(QPointF(it.width() / 2, it.height() / 2)).toPoint())
    pump(0.25)


_foot = item(hc, "headsetFoot")
_keys = [b["key"] for b in jsv(_foot.property("backgrounds"))]
check("the backgrounds: every one the headset knows, Black first", sorted(_keys) == sorted(Q.SURROUNDS) and _keys[0] == "black", str(_keys))
check("...each with its picture", all((REPO / "studio/qml/Studio/skies" / f"{k}.png").exists() for k in Q.quest_render.SKIES))
check("a new user gets a background, and the session is told", hub.property("surround") == Q.SURROUND_DEFAULT
      and t4.surrounds[-1:] == [Q.SURROUND_DEFAULT], str(t4.surrounds))
for key in _keys:
    pick(key)
    check(f"{key} picked: to the session, kept, its tile ringed",
          t4.surrounds[-1] == key and hub.property("surround") == key and kept().get("surround") == key
          and [k for k in _keys if item(hc, "headsetBackground_" + k).property("picked")] == [key], str(t4.surrounds[-2:]))
report(t4, "surround_note", Q.PASSTHROUGH_HELP)
check("Passthrough refused: why, on the window", txt(hc, "headsetSurroundNote") == (Q.PASSTHROUGH_HELP, True),
      str(txt(hc, "headsetSurroundNote")))
pick("passthrough")
check("...picked again: tried again, the note cleared", t4.surrounds[-2:] == ["passthrough", "passthrough"]
      and txt(hc, "headsetSurroundNote")[1] is False, str(t4.surrounds))
ss.save(Q.OWNER, {"surround": "backrooms", "width": 2.0}); _h2 = Q.QuestHub(); Q._HUB = hub
check("a room kept by an older Studio: the default background instead", _h2.property("surround") == Q.SURROUND_DEFAULT
      and _h2.property("screenWidth") == 2.0, str(_h2.property("surround")))
pick("black")
pump(1.0)
hc.resize(hc.minimumWidth(), hc.minimumHeight()); pump(0.4)
_right = max(c.mapToScene(QPointF(c.width(), 0)).x() for c in find_all(_foot, lambda c: c.isVisible() and c.width() > 0, []))
_bottom = _foot.mapToScene(QPointF(0, _foot.height())).y()
check("at its smallest the window's foot still fits", 0 < _right <= hc.width() and _bottom <= hc.height(),
      f"right {_right:.0f} of {hc.width()}, bottom {_bottom:.0f} of {hc.height()}")
if os.environ.get("QUEST_SHOT"):
    hc.grabWindow().save(os.environ["QUEST_SHOT"])
_n0 = hub.grabs
pump(1.0)
check("...the readout redraws nothing on its own", hub.grabs == _n0, f"{_n0} -> {hub.grabs}")

head = ((0.0, 0.0, 0.0, 1.0), (0.0, 1.6, 0.0))
NONE2 = [None, None]
s = Q.Scene(1.44, 2.5)
s.update(head, NONE2, NONE2, [0, 0], NONE2, 0.016)
check("Scene: the screen placed 2.5 m in front, at eye height",
      all(abs(a - b) < 1e-6 for a, b in zip(s.screen.pose[1], (0.0, 1.6, -2.5))), str(s.screen.pose))
hand = ((0.0, 0.0, 0.0, 1.0), (0.3, 1.2, -0.4))
s.update(head, [None, hand], NONE2, [0, 1.0], NONE2, 0.016)
moved = ((0.0, 0.0, 0.0, 1.0), (0.8, 1.2, -0.4))
s.update(head, [None, moved], NONE2, [0, 1.0], NONE2, 0.016)
check("Scene: a grip pointing at nothing carries the screen", abs(s.screen.pose[1][0] - 0.5) < 1e-6
      and abs(s.screen.pose[1][2] + 2.5) < 1e-6, str(s.screen.pose[1]))
s.update(head, [None, moved], NONE2, [0, 0.0], NONE2, 0.016)
la, ra = ((0, 0, 0, 1), (-0.2, 1.2, -0.4)), ((0, 0, 0, 1), (0.2, 1.2, -0.4))
s.update(head, [la, ra], NONE2, [1.0, 1.0], NONE2, 0.016)
la2, ra2 = ((0, 0, 0, 1), (-0.4, 1.2, -0.4)), ((0, 0, 0, 1), (0.4, 1.2, -0.4))
s.update(head, [la2, ra2], NONE2, [1.0, 1.0], NONE2, 0.016)
check("Scene: both grips pulled twice as far apart: the screen twice as wide", abs(s.screen.width - 2.88) < 1e-4,
      f"{s.screen.width:.3f}")
s.update(head, [la2, ra2], NONE2, [0.0, 0.0], NONE2, 0.016)
w0 = s.screen.width
s.update(head, NONE2, NONE2, [0, 0], [None, (1.0, 0.0)], 0.1)
check("Scene: stick right: the screen bigger", s.screen.width > w0, f"{w0:.3f} -> {s.screen.width:.3f}")
d0 = s.distance
s.update(head, NONE2, NONE2, [0, 0], [None, (0.0, 1.0)], 0.1)
check("Scene: stick up: further away", s.distance > d0, f"{d0:.3f} -> {s.distance:.3f}")
s.preset("theater", head)
check("Scene: theater preset: 12 m wide at 15 m", s.screen.width == 12.0 and abs(s.distance - 15.0) < 1e-6
      and abs(Q.dist(head[1], s.screen.pose[1]) - 15.0) < 1e-6)
turned = ((0.0, math.sin(math.pi / 4), 0.0, math.cos(math.pi / 4)), (0.0, 1.6, 0.0))   # 90 deg to the left
s.place_screen(turned)
check("Scene: recentred where the head looks (90 deg left)", abs(s.screen.pose[1][0] + 15.0) < 1e-4
      and abs(s.screen.pose[1][2]) < 1e-4, str(s.screen.pose[1]))

# the panel: pointing picks it, a grip carries it (not the screen), both grips size it, a stick reshapes it
s = Q.Scene(1.44, 2.5)
s.set_panel_px((1200, 510))
s.update(head, NONE2, NONE2, [0, 0], NONE2, 0.016)
check("Scene: the panel placed below the eyes, 1.1 m wide", s.panel.pose is not None
      and s.panel.pose[1][1] < head[1][1] - 0.2 and abs(s.panel.width - Q.PANEL_WIDTH) < 1e-6, str(s.panel.pose))
at_panel = ((0.0, 0.0, 0.0, 1.0), (s.panel.pose[1][0], s.panel.pose[1][1], -0.2))   # pointing straight ahead at it
s.update(head, [None, at_panel], [None, at_panel], [0, 0], NONE2, 0.016)
check("Scene: pointing at the panel lights it (not the screen)", s.aimed[1] is s.panel
      and s.lit() == {id(s.panel)}, str(s.aimed))
screen_before, panel_before = s.screen.pose, s.panel.pose
s.update(head, [None, at_panel], [None, at_panel], [0, 1.0], NONE2, 0.016)
lifted = ((0.0, 0.0, 0.0, 1.0), (at_panel[1][0], at_panel[1][1] + 0.3, -0.2))
s.update(head, [None, lifted], [None, lifted], [0, 1.0], NONE2, 0.016)
check("Scene: a grip on the panel carries the panel, the screen stays",
      abs(s.panel.pose[1][1] - panel_before[1][1] - 0.3) < 1e-6 and s.screen.pose == screen_before,
      f"{s.panel.pose[1]} / {s.screen.pose[1]}")
s.update(head, [None, lifted], [None, lifted], [0, 0.0], NONE2, 0.016)
pl = ((0, 0, 0, 1), (s.panel.pose[1][0] - 0.1, s.panel.pose[1][1], -0.2))
pr = ((0, 0, 0, 1), (s.panel.pose[1][0] + 0.1, s.panel.pose[1][1], -0.2))
s.update(head, [pl, pr], [pl, pr], [1.0, 1.0], NONE2, 0.016)
pl2 = ((0, 0, 0, 1), (pl[1][0] - 0.05, pl[1][1], -0.2))
pr2 = ((0, 0, 0, 1), (pr[1][0] + 0.05, pr[1][1], -0.2))
s.update(head, [pl2, pr2], [pl2, pr2], [1.0, 1.0], NONE2, 0.016)
check("Scene: both grips on the panel size the panel (1.5x), the screen stays",
      abs(s.panel.width - 1.5 * Q.PANEL_WIDTH) < 1e-4 and abs(s.screen.width - 1.44) < 1e-6
      and abs(s.panel_scale - 1.5 * Q.PANEL_WIDTH / 1200) < 1e-9, f"{s.panel.width:.3f} {s.screen.width:.3f}")
s.update(head, [pl2, pr2], [pl2, pr2], [0.0, 0.0], NONE2, 0.016)
s.take_shape()
# held by one grip, the stick sizes and pushes the panel itself (user, 2026-12-28)
def _held(stick, n=5):
    s.update(head, [None, pr2], [None, pr2], [0, 1.0], NONE2, 0.016)
    w0, d0, sc0, px0 = s.panel.width, Q.dist(head[1], s.panel.pose[1]), s.panel_scale, s.panel_px
    for _ in range(n): s.update(head, [None, pr2], [None, pr2], [0, 1.0], [None, stick], 0.05)
    s.update(head, [None, pr2], [None, pr2], [0, 1.0], NONE2, 0.016)
    return s.panel.width / w0, Q.dist(head[1], s.panel.pose[1]) / d0, s.panel_scale / sc0
_scr = (s.screen.pose, s.screen.width)
_r, _l, _f, _b = _held((1.0, 0)), _held((-1.0, 0)), _held((0, 1.0)), _held((0, -1.0))
check("Scene: panel held + stick right: bigger, left: smaller, where it was", _r[0] > 1.1 and _l[0] < 0.9
      and abs(_r[1] - 1) < 1e-6 and abs(_r[0] - _r[2]) < 1e-6, f"{_r} {_l}")
check("Scene: ...forward: further away, back: closer, the same size, and it stays there", _f[1] > 1.1 and _b[1] < 0.9
      and abs(_f[0] - 1) < 1e-6, f"{_f} {_b}")
check("Scene: ...the window's shape and the screen untouched", s.take_shape() == (0, 0) and _scr == (s.screen.pose, s.screen.width))
s.update(head, NONE2, NONE2, [0, 0], NONE2, 0.016)
_p = s.panel.pose[1]; pr2 = ((0, 0, 0, 1), (_p[0], _p[1], _p[2] + 0.6))
s.update(head, NONE2, [None, pr2], [0, 0], [None, (1.0, -1.0)], 0.1)
dx, dy = s.take_shape()
check("Scene: a stick on the panel reshapes it (right: wider, down: taller), the screen untouched",
      dx > 0 and dy > 0 and abs(s.screen.width - 1.44) < 1e-6, f"{dx}, {dy}")
s.update(head, NONE2, NONE2, [0, 0], NONE2, 0.016)
check("Scene: nothing pointed at, nothing lit", s.lit() == set())

# the trigger on the film (user, 2026-12-28)
s = Q.Scene(1.44, 2.5); s.picks = True; s.set_panel_px((1200, 510))
def _aim(u, v):                     # a hand straight in front of that spot of the film
    return ((0, 0, 0, 1), (s.screen.pose[1][0] + (u - .5) * s.screen.width, s.screen.pose[1][1] + (.5 - v) * s.screen.height, -0.2))
def _pull(u, v, g, grip=0.0, dt=0.016):
    a = [None, _aim(u, v)]
    s.update(head, a, a, [0, grip], NONE2, dt); s.point(a, [0, g], dt); return s.take_picks()
near = lambda got, want: len(got) == 1 and abs(got[0][0] - want[0]) < 1e-6 and abs(got[0][1] - want[1]) < 1e-6
s.update(head, NONE2, NONE2, [0, 0], NONE2, 0.016)
check("Trigger: pointing only shows the dot there", _pull(.7, .3, 0) == [] and len(s.dots()) == 1
      and abs(s.dots()[0][0] - .2 * s.screen.width) < 1e-6 and s.dots()[0][1] > 0 and s.dots()[0][2] == 1, str(s.dots()))
_pull(.71, .3, .3); _got = _pull(.72, .3, .9)
check("...pressed: the spot it pointed at as the squeeze began", near(_got, (.7, .3)), str(_got))
check("...once a press", _pull(.7, .3, 1.0) == [] and _pull(.7, .3, .5) == [] and _pull(.7, .3, 0) == [] and near(_pull(.7, .3, 1.0), (.7, .3)))
_pull(.2, .2, 0); _pull(.2, .2, .3); _pull(.4, .6, .3, dt=.5); _got = _pull(.4, .6, .9)
check("...squeezed slowly while aiming: where it points as it goes down", near(_got, (.4, .6)), str(_got))
_pull(.5, .5, 0)
for _ in range(20): _pull(.505, .5, 0, dt=.2)
check("...the dot goes when the hand is still, and is back when it moves", s.dots() == [] and _pull(.6, .5, 0) == [] and len(s.dots()) == 1)
_pull(.5, .5, 0); check("...nothing while a grip carries the film", _pull(.5, .5, 1.0, grip=1.0) == [] and s.dots() == [])
_pull(.5, .5, 0)
_pp = [None, ((0, 0, 0, 1), (s.panel.pose[1][0], s.panel.pose[1][1], -0.2))]
s.update(head, _pp, _pp, [0, 0], NONE2, .016); s.point(_pp, [0, 1.0], .016)
check("...nor on the controls' panel", s.take_picks() == [] and s.dots() == [])
s.picks = False
check("...nor for a stage without Convergence", _pull(.5, .5, 0) == [] and _pull(.5, .5, 1.0) == [] and s.dots() == [])
check("...Merging is told so", threads[-1].picks is False)

# ---- Splatting: the same ---------------------------------------------------------------------
spage = page(1)
sp = objs["Splatting"]; sst = sp.property("settings"); spv = sp.preview
for k, v in {"input_source_clips": str(splat_fx / "src").replace("\\", "/"),
             "input_depth_maps": str(splat_fx / "depth").replace("\\", "/"),
             "output_splatted": str(splat_fx / "out").replace("\\", "/"),
             "multi_map": False, "preview_size": "100%", "auto_save_sidecar": False}.items():
    sst.setProperty(k, v)
shell.setProperty("splatFlipFront", MQ); pump(0.3)
spv.load()
check("Splatting: preview loads", until(lambda: spv.property("loaded") and not spv.property("loading"), 90))
check("Splatting: Meta Quest shows the left eye",
      until(lambda: spv.property("stereo3d") and spv.property("imageWidth") == 640, 30),
      f"{spv.property('imageWidth')} stereo3d={spv.property('stereo3d')}")
pair = hub._last.get("splatting")
check("Splatting: the headset gets the full side-by-side",
      pair is not None and pair.shape[1] == 1280 and pair.shape[0] == spv.property("imageHeight"),
      str(None if pair is None else pair.shape))
check("...and the SR display gets nothing", "splatting" not in sr_offered)
check("Splatting is now the stage on the headset", hub._active == "splatting", hub._active)
sq = find_all(spage, lambda c: c.objectName() == "splatJobQueue", [])[0]
sd = find_all(spage, lambda c: c.objectName() == "stereoDials", [])[0]
fx = [c for c in find_all(spage, lambda c: c.property("title") == "Special FX", [])][0]
lent = (sq, sd, fx)
lent_geo = [(i.window(), i.mapToScene(QPointF(0, 0)), i.width()) for i in lent]
report(threads[-1], "state", "on")
shc = controls("splatting")
check("Splatting's window shows, Merging's goes", until(lambda: shc.isVisible() and not hc.isVisible(), 3))
check("...with the clip list, Stereo Projection and Special FX on it", all(i.window() == shc for i in lent),
      str([i.window() for i in lent]))
check("...the clip list shown there", sq.isVisible() and sq.height() > 100, f"{sq.isVisible()} {sq.height()}")
check("Splatting: the trigger is on there", threads[-1].picks is True)
from studio.stages.splatting import preview as SPV
_got = []; spv.convergencePicked.connect(lambda v: _got.append(v))
_calls = []; _pd = SPV.pick_depth
SPV.pick_depth = lambda d, fx, fy, a=0.0: (_calls.append((fx, fy, _pd(d, fx, fy, a))), _calls[-1][2])[1]
sst.setProperty("auto_convergence_mode", "Average")
for _u, _v in ((0.25, 0.4), (0.8, 0.7)):
    _got.clear(); _calls.clear(); sst.setProperty("zero_disparity_anchor", 0.123); pump(0.2)
    report(threads[-1], "pick", (_u, _v))
    check(f"trigger at {_u}, {_v}: Convergence takes the depth there", until(lambda: bool(_got), 20)
          and until(lambda: abs(float(sst.property("zero_disparity_anchor")) - _calls[0][2]) < 0.006, 5)
          and _calls[0][:2] == (_u, _v), f"{_calls} -> {sst.property('zero_disparity_anchor')}")
check("...Auto-Converge off, so it stays", str(sst.property("auto_convergence_mode")) == "Off")
SPV.pick_depth = _pd
until(lambda: not spv.property("loading"), 10); pump(0.5)
sst.setProperty("zero_disparity_anchor", 0.5); sst.setProperty("max_disp", 30); pump(0.3)
report(threads[-1], "screen", (3.0, 4.0))
_v = txt(shc, "headsetVerdict")
check("Splatting: Convergence 0.5 x Disparity 30: the farthest background 1.50%, fine on a 3 m screen",
      _v[1] and "1.50%" in _v[0] and "comfortable" in _v[0], str(_v))
report(threads[-1], "screen", (12.0, 15.0))
_v = txt(shc, "headsetVerdict")
check("...on a 12 m cinema screen the eyes diverge (limit 0.57%)", _v[1] and "diverge" in _v[0] and "2.6x" in _v[0], str(_v))
sst.setProperty("max_disp", 4); pump(0.3)
_v = txt(shc, "headsetVerdict")
check("...Disparity 4: 0.20%, fine again", "0.20%" in _v[0] and "comfortable" in _v[0], str(_v))
shell.setProperty("splatFlipFront", "Dubois Anaglyph"); pump(0.3)
check("another view: the window goes after the grace", until(lambda: not shc.isVisible(), 3))
back = [(i.window(), i.mapToScene(QPointF(0, 0)), i.width()) for i in lent]
check("...and the blocks are back on the page where they were", back == lent_geo, f"{back} vs {lent_geo}")
shell.setProperty("splatFlipFront", MQ); pump(0.4)
shell.setProperty("splatFlipFront", "Dubois Anaglyph"); pump(0.3)
check("Splatting: another view: stereo3d off", until(lambda: not spv.property("stereo3d"), 30))

# ---- End VR Preview (user, 2026-12-28): at once, the view it had is back, the card's memory let go
_dials = find_all(sd, lambda c: c.objectName() == "dialArcs", [])
shell.setProperty("splatFlipFront", MQ); pump(0.4)
_t = threads[-1]; report(_t, "state", "on"); until(lambda: shc.isVisible(), 3)
_n = len(threads)
_freed = []; _free0 = hub._free; hub._free = lambda: (_freed.append(1), _free0())
_end = item0(shc, "headsetEnd")
check("End VR Preview is on the headset's controls", _end is not None and _end.isVisible() and _end.isEnabled())
_end.clicked.emit(); pump(0.4)
check("...the session ends at once, the window goes", _t.stopped and until(lambda: not shc.isVisible(), 2) and hub.property("state") == "idle")
check("...the page is back on the view it had", shell.property("splatFlipFront") == "Dubois Anaglyph", str(shell.property("splatFlipFront")))
report(_t, "ended", None)
check("...the thread done: the memory let go, once, and no frames kept", _freed == [1] and not hub._last and hub._panel_img is None, str(_freed))
pump(1.8)
check("...and it stays ended", len(threads) == _n and hub._thread is None)
check("...the dials back on the page with their arcs", len(_dials) >= 4 and all(d.window() == win and d.property("item") is not None
      for d in _dials), str(len(_dials)))
shell.setProperty("splatFlipFront", MQ); pump(0.4)
check("picked again: a new session", len(threads) == _n + 1 and threads[-1].started)
_b = find_all(spage, lambda c: c.objectName() == "questEnd", [])[0]
report(threads[-1], "state", "put_on")
check("...the page's own End button shows with its line (headset off)", _b.isVisible())
_b.clicked.emit(); pump(0.4)
check("...and ends it", threads[-1].stopped and shell.property("splatFlipFront") == "Dubois Anaglyph")
del hub._free

studio_warns = [w for w in warns if "Studio" in w or "qml" in w.lower()]
check("no QML warnings", not studio_warns, "\n    " + "\n    ".join(studio_warns[:12]))
_lj = h0 == (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None); print("last_jobs unchanged:", _lj)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(0 if not fails and _lj else 1)
