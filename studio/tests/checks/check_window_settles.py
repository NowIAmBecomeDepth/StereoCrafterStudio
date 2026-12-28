"""The window settles at its fitted width on start (user, 2026-12-03: "the window opens and then gradually resizes
itself squeezing until it can't resize anymore"). Under Liquid Glass's Apple look the Merging preview's controls
sit further in (Theme.sectionInset); its minimum width still added the old fixed 20 px of margins, so the page
asked for 20 px less than it had every frame and the window shrank to its floor. Needs the WIDE layout, so the
offscreen screen is 2560 x 1440 (the user's 4K at 150 %) through a screen config file. Configs redirected.
"""
import os, sys, tempfile, hashlib, time, json
from pathlib import Path
tmp = Path(tempfile.mkdtemp())
(tmp / "screen.json").write_text(json.dumps({"synchronousWindowSystemEvents": False, "windowFrameMargins": False,
                                             "screens": [{"name": "big", "x": 0, "y": 0, "width": 2560, "height": 1440,
                                                          "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}))
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=screen.json"     # relative: a drive colon would split it
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
import _fixtures  # noqa: E402  -- exit_now
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
(tmp / "config").mkdir()
(tmp / "config" / "studio.json").write_text(json.dumps({"liquid_glass": True,
                                                        "last_stage": 3, "ui_scale": "1.0"}))
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from PySide6.QtCore import QCoreApplication, QEventLoop
from PySide6.QtGui import QGuiApplication
from studio import app as A

os.chdir(tmp); qapp = QGuiApplication(sys.argv); os.chdir(REPO)
engine, objs = A.build(qapp)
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


check("the screen is the wide one (2560 x 1440)", qapp.primaryScreen().size().width() == 2560)
pump(1.5)
page = win.property("currentPage")
w1, r1 = win.width(), page.property("requiredWidth")
pump(1.5)
w2, r2 = win.width(), page.property("requiredWidth")
check("Merging, Apple look: the page's wide layout", page.property("wide") is True, str(page.property("wide")))
check("...the window keeps its width once fitted (no squeeze)", w1 == w2 and r1 == r2,
      f"{w1} -> {w2}, required {r1} -> {r2}")
check("...and is as wide as the page asks", w2 >= r2, f"{w2} vs {r2}")
objs["Shell"].setProperty("liquidGlass", False); pump(1.0)
w3 = win.width(); pump(1.0)
check("Liquid Glass off: steady too", win.width() == w3, f"{w3} -> {win.width()}")

h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
print("last_jobs unchanged:", h0 == h1)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(1 if fails or h0 != h1 else 0)
