"""check_autoconvert_start.py -- Studio opened IN Auto Convert's Cinema mode (it's remembered between sessions;
user, 2026-11-16: "i was able to resize it horizontally, it's still on the frame that it first loaded, and the
frame picker ... still not loaded any frames"). Offscreen, temp config (Cinema mode on, a fixture clip as the
movie), the real last_jobs.json untouched. Asserts: the window is 16:9 from the start and WinFrame holds the
shape; the backdrop's frame is picked without the mode being switched; "Don't like this frame?" has frames.

    python studio/tests/checks/check_autoconvert_start.py
"""
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
os.environ["STEREOCRAFTER_OFFLINE"] = "1"          # no Wikipedia from a check (a stand-in answers below)
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).resolve().parent))
rec = REPO / "last_jobs.json"; h0 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()  # noqa: E402,E702
import studio.settings_store as ss  # noqa: E402
ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh  # noqa: E402
jh._RECORD_PATH = str(tmp / "last_jobs.json")
import _fixtures  # noqa: E402

clips = _fixtures.copy("small", tmp / "fixture")
movie = sorted((clips / "src").glob("*.mp4"))[0]
ss.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
(ss.CONFIG_DIR / "autoconvert_ui.json").write_text(json.dumps({"simple": True}), encoding="utf-8")
(ss.CONFIG_DIR / "autoconvert.json").write_text(json.dumps({"source": str(movie).replace("\\", "/"),
                                                            "project_dir": str(tmp / "Project").replace("\\", "/")}),
                                                encoding="utf-8")

from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from studio import app as A  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"  [{'OK ' if ok else 'FAIL'}] {name} {detail}")


def wait_until(pred, ms=8000):
    """Events processed, then a real sleep: QTest.qWait holds Python's lock while it waits, and starved the
    frame picker's worker (34 s instead of 0.34 s, measured 2026-11-16) -- the app's own exec() doesn't."""
    for _ in range(ms // 20):
        if pred():
            return True
        qapp.processEvents()
        time.sleep(0.02)
    return pred()


qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
ac = objs["AutoConvert"]
ac._relief_fn = None          # no Video Depth Anything on the GPU for the Convergence picture in a check
src = str(movie).replace("\\", "/")
check("opened in Cinema mode", bool(ac.property("simpleMode")))
check("the window is 16:9 from the start", wait_until(lambda: abs(win.width() / max(1, win.height()) - 16 / 9) < 0.01),
      f"{win.width()} x {win.height()}")
frame = objs["WinFrame"]
check("...and WinFrame holds the shape (corners only)", not frame.property("active") or frame._aspect > 1.7, str(frame._aspect))
check("...its own smaller minimum, not the hidden stage page's", win.minimumHeight() <= 700 and win.minimumWidth() <= 1250,
      f"min {win.minimumWidth()} x {win.minimumHeight()}")
# (offscreen the screen is 800 x 800: a window can't be widened past it here, so the hold is tried on the height)
tall0 = win.height()
win.setHeight(tall0 + 150)
check("an edge that changes the height alone is pulled back to 16:9",
      wait_until(lambda: abs(win.width() / max(1, win.height()) - 16 / 9) < 0.01 and win.height() < tall0 + 150),
      f"{win.width()} x {win.height()}")
check("the backdrop's frame is picked without switching the mode",
      wait_until(lambda: ac.property("backdropFrames").get(src, -1) >= 0, 20000), str(ac.property("backdropFrames")))
check("...and \"Don't like this frame?\" has frames to offer", len(ac.property("backdropChoices").get(src) or []) >= 2,
      str(ac.property("backdropChoices").get(src)))
ac.setSimpleMode(False)
QTest.qWait(300)
check("Studio mode: any shape again", frame._aspect == 0, str(frame._aspect))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
check("real last_jobs.json unchanged", h0 == h1)
bad = [n for n, ok in results if not ok]
print("ALL OK" if not bad else f"FAILED: {bad}")
_fixtures.exit_now(1 if bad else 0)
