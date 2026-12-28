"""Studio reopens on the model tab each stage was last on (user, 2026-12-28: "right now it keeps reopening to h3"):
Depth Map's DC / H3 / VDA / DVD / Blend and Inpainting's V1 / V2, over real restarts (one process each) on one
redirected config. Offscreen, no GPU, last_jobs.json unchanged.

    python studio/tests/checks/check_last_model.py
"""
import hashlib, json, os, subprocess, sys, tempfile, time
from pathlib import Path
REPO = Path(__file__).resolve().parents[3]
rec = REPO / "last_jobs.json"


def launch(cfg, h3, picks):
    """One Studio: prints where each stage opened, picks the tabs asked for, and closes as a quit does."""
    os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR="C:/Windows/Fonts", CUDA_VISIBLE_DEVICES="-1")
    sys.path.insert(0, str(REPO)); os.chdir(REPO)
    from studio.legacy import install; install()
    import studio.settings_store as ss; ss.CONFIG_DIR = Path(cfg) / "config"
    import core.ui.job_handoff as jh; jh._RECORD_PATH = str(Path(cfg) / "last_jobs.json")
    import _fixtures  # noqa: F401
    os.environ.pop("STUDIO_NO_H3", None)
    from studio.stages.h3 import h3_env as V
    V.missing = lambda two_x=True: [] if h3 else ["its set-up"]
    from PySide6.QtCore import QCoreApplication, QEventLoop
    from PySide6.QtGui import QGuiApplication
    from studio import app as A
    qapp = QGuiApplication(sys.argv[:1])
    engine, objs = A.build(qapp)
    win = engine.rootObjects()[0]; win.show()

    def pump(sec):
        end = time.time() + sec
        while time.time() < end:
            QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
    pump(1.5)
    from PySide6.QtCore import QMetaObject, Q_ARG
    stage = [c for c in _walk(win.contentItem().parentItem() or win.contentItem()) if c.objectName() == "stage"][0]
    got = {}
    for i in (0, 2):
        QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", i), Q_ARG("QVariant", True)); pump(0.8)
        page = stage.property("pages").property(i).toQObject()
        got[i] = page.property("engine")
        if picks[i] is not None:
            page.setProperty("engine", picks[i]); pump(0.5)
    got["run"] = objs["StageQueue"].property("inpaintEngine") if "StageQueue" in objs else None
    objs["Shell"].save()
    print("GOT " + json.dumps([got[0], got[2], got["run"]]), flush=True)
    os._exit(0)


def _walk(it):
    for c in it.childItems():
        yield c
        yield from _walk(c)


if __name__ == "__main__":
    if "--launch" in sys.argv:
        a = json.loads(sys.argv[-1]); launch(a[0], a[1], {0: a[2], 2: a[3]})
    h0 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
    fails = []

    def run(cfg, h3, dc=None, ip=None):
        r = subprocess.run([sys.executable, __file__, "--launch", json.dumps([cfg, h3, dc, ip])], capture_output=True,
                           text=True, encoding="utf8", errors="replace", timeout=100)
        line = [x for x in r.stdout.splitlines() if x.startswith("GOT ")]
        bad = [x for x in (r.stdout + r.stderr).splitlines() if ".qml:" in x and "Error" in x]
        if bad: fails.append(bad[0]); print("  [FAIL]", bad[0])
        return json.loads(line[0][4:])[:2] if line else r.stderr[-400:]

    def check(label, got, want):
        print(f"  [{'OK ' if got == want else 'FAIL'}] {label} {got}", flush=True)
        if got != want: fails.append(label)
    a = tempfile.mkdtemp()
    check("nothing used yet, H3 set up: H3, V1", run(a, True, dc=0, ip=1), [4, 0])
    check("closed on DC and V2: opens on them, not H3", run(a, True, dc=2), [0, 1])
    check("closed on DVD: opens on DVD, V2 still", run(a, True, dc=4, ip=0), [2, 1])
    check("closed on H3 and V1: opens on them", run(a, True), [4, 0])
    b = tempfile.mkdtemp()
    check("nothing used yet, no H3: DC, V1", run(b, False), [0, 0])
    if (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None) != h0: fails.append("last_jobs.json changed")
    print("FAILS", len(fails), fails)
    import _fixtures
    _fixtures.exit_now(1 if fails else 0)
