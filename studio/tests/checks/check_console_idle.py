"""The console stays still once open (2026-12-10): with a full tab at the user's text size (15) the list kept row 0
alive as its current item, ~60 000 px above the view, and placed it again every frame -- the console window
redrew at ~60 fps for as long as it sat open with no new lines. Measured here: frames drawn by the console in a
quiet second after opening, a job running and not; and how long Open Console holds the UI thread. Offscreen;
configs and last_jobs.json redirected; the lines are made up, no real log read."""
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
from PySide6.QtCore import QCoreApplication, QEventLoop, QObject
from PySide6.QtGui import QGuiApplication
from studio import app as A
from studio import log_model

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
win.show()
fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok: fails.append(label)
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
pump(0.8)

con = win.findChild(QObject, "consoleWindow")
hub = objs["Logs"]
objs["Shell"].setProperty("consoleFontSize", 15)          # the user's
# a full Extra tab: records and bars, as an Edge Fill run leaves it
m = hub.tab("extra")
for i in range(log_model.MAX_ROWS):
    if i % 3 == 0:
        m._on_append("  Covering: |" + "\u2588" * 20 + "-" * 20 + f"| 50.0% Zoom: clip{i} [1.0s]", 20, "00:00:00", False)
    else:
        m._on_append(f"edge fill: the clips are in A:\\made\\up\\{i}\\finished (expected A:/made/up/{i})", 20, "00:00:00", True)
pump(0.3)
con.setProperty("stageIndex", 4)                          # Extra

frames = []
con.frameSwapped.connect(lambda: frames.append(1))
for busy in (False, True):
    _fixtures.fake_busy(objs["Merging"], busy); pump(0.3)
    t0 = time.perf_counter()
    con.setProperty("open", True)
    QCoreApplication.processEvents(QEventLoop.AllEvents, 10)
    held = time.perf_counter() - t0
    pump(1.5)                                             # the opening frames
    frames.clear(); pump(1.0)
    tag = "a job running" if busy else "idle"
    check(f"Open Console ({tag}, {log_model.MAX_ROWS} lines): the UI thread held under 0.5 s", held < 0.5, f"{held * 1000:.0f} ms")
    check(f"...and the console still in a quiet second after it ({tag})", len(frames) <= 2, f"{len(frames)} frames")
    con.close(); pump(0.4)
    _fixtures.fake_busy(objs["Merging"], False); pump(0.2)

h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
check("the real last_jobs.json untouched", h0 == h1)
print("PASS" if not fails else f"FAIL ({len(fails)})")
_fixtures.exit_now(0 if not fails else 1)
