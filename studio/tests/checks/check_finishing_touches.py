"""The four finishing touches (user, 2026-12-03: "lets do all 4 finishing touches"):

  * secondary text tinted by the backdrop: under Liquid Glass the muted and faint text borrow the backdrop's hue
    (Theme.liquidBackdropColor, measured by Main); a grey backdrop leaves them neutral
  * one set of line icons: the player and tool buttons draw Theme.icon glyphs, no unicode symbols as labels
  * popups spring open from their button: the anchored popups share PopIn / PopOut
  * a guidance line where a page is empty: the Depth Map Editor says what to do next

Real app, offscreen; configs and last_jobs.json redirected; no clip is loaded. No GPU.
"""
import os, sys, tempfile, hashlib, time, re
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
from PySide6.QtGui import QGuiApplication, QColor
from PySide6.QtQml import QQmlEngine, QQmlExpression
from studio import app as A

QML = REPO / "studio" / "qml" / "Studio"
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
ctx = QQmlEngine.contextForObject(win)
def js(expr):
    v = QQmlExpression(ctx, win, expr).evaluate()
    return v[0] if isinstance(v, tuple) else v
def hsl(name):
    c = QColor(js(f"Theme.{name}.toString()"))
    return c.hslHueF(), c.hslSaturationF()

pump(1.0)
shell = objs["Shell"]

# 1. secondary text tinted by the backdrop
shell.setProperty("liquidTexture", "gradient"); shell.setProperty("liquidGradient", "moss-light")
_bc0 = js("Theme.liquidBackdropColor.toString()")
shell.setProperty("liquidGlass", True); pump(0.8)
# Studio measures the backdrop's colour itself a moment after the switch (Main.measureBackdrop, an async grab):
# waited for, or under a loaded machine (the full suite) it lands after the blue below and overwrites it
_t = time.time()
while js("Theme.liquidBackdropColor.toString()") == _bc0 and time.time() - _t < 8:
    pump(0.1)
pump(0.3)
js('Theme.liquidBackdropColor = "#2a5fd0"'); pump(0.1)
h, s = hsl("fgMuted"); h2, s2 = hsl("fgFaint"); _, s0 = hsl("fg")
check("a blue backdrop: the muted text leans blue", 0.55 < h < 0.7 and s > s0 + 0.05,
      f"hue {h:.2f} sat {s:.2f} (fg {s0:.2f})")
check("...the faint text too", 0.55 < h2 < 0.7 and s2 > s0 + 0.05, f"hue {h2:.2f} sat {s2:.2f}")
js('Theme.liquidBackdropColor = "#808080"'); pump(0.1)
_, s = hsl("fgMuted")
check("a grey backdrop: no hue borrowed", abs(s - s0) < 0.03, f"sat {s:.2f} (fg {s0:.2f})")
js('Theme.liquidBackdropColor = "#2a5fd0"'); shell.setProperty("liquidGlass", False); pump(0.5)
h, s = hsl("fgMuted"); _, s0 = hsl("fg")
check("Liquid Glass off: the muted text keeps its own colour", not (0.55 < h < 0.7 and s > s0 + 0.05),
      f"hue {h:.2f} sat {s:.2f}")

# 2. one set of line icons
stage = [c for c in walk(win.contentItem(), []) if c.objectName() == "stage"][0]
QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(1.0)   # Splatting
play = [c for c in walk(win.contentItem(), []) if c.objectName() == "playButton" and c.isVisible()]
check("Splatting's play button draws the play icon, no text",
      bool(play) and play[0].property("text") == "" and play[0].property("iconGlyph") == js("Theme.icon.play"))
symbols = "\u2039\u203a\u25b6\u25c0\u275a\u00bb\u00ab\u27f2\u27f3\u2248\u2261\u223f"
bad = []
for f in sorted(QML.glob("*.qml")):
    for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        m = re.search(r'\btext:\s*"([^"]*)"', line)
        if m and any(ch in m.group(1) for ch in symbols) and len(m.group(1).strip()) <= 7:
            bad.append(f"{f.name}:{n}")
check("no button labelled with a unicode symbol", not bad, ", ".join(bad[:6]))

# 3. popups spring open from their button
anchored = ["Dropdown", "ChapterPicker", "PresetButton", "StudioMenu", "StageTabBar", "ChapterChipPopup",
            "SettingsDialog", "AutoConvertMode", "ProjectPicker", "ProjectFoldersPanel", "PalettePicker",
            "ThemePicker", "NotificationBell"]
missing = [n for n in anchored if (QML / f"{n}.qml").exists()      # (Auto Convert's page isn't in every tree)
           and "enter: PopIn" not in (QML / f"{n}.qml").read_text(encoding="utf-8")]
check("the anchored popups share PopIn", not missing, ", ".join(missing))
drops = [c for c in walk(win.contentItem(), []) if c.metaObject().className().startswith("Dropdown") and c.isVisible()]
def on(obj, expr):
    v = QQmlExpression(QQmlEngine.contextForObject(obj), obj, expr).evaluate()
    return v[0] if isinstance(v, tuple) else v
enter = on(drops[0], "String(popup.enter)") if drops else ""
check("...a Dropdown's list opens with it", enter.startswith("PopIn") and on(drops[0], "popup.enter.ms") == 320,
      enter)

# 4. guidance on an empty page
de = (QML / "DepthEditPage.qml").read_text(encoding="utf-8")
check("the Depth Map Editor says what to do with no clip",
      'objectName: "deEmptyGuide"' in de and "then Load Clip" in de)

h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
check("last_jobs.json unchanged", h0 == h1)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails else 0)
