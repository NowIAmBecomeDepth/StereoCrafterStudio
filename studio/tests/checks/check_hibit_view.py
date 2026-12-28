"""The 10-bit preview view (user, 2026-12-12; studio/hibit_display.py), real app, offscreen, over the
synthetic fixtures. Offscreen has no Direct3D window, so the hub is told it is available and its
renderer is replaced by a recorder of what it would draw:

  * the 10-bit switch beside Front / Back on both pages, on by default;
  * Merging (Blended Image) and Splatting (Splat Result): the view wants its engine's frames, the
    engine offers its picture before the 8-bit cast, the 10-bit window is shown over the visible
    picture and asked to draw the frame the page shows;
  * a view with no 10-bit picture (Side-by-Side): the 10-bit window hidden, the 8-bit picture shows;
  * the switch off: nothing wanted, the window hidden, no picture offered;
  * Glasses-Free 3D's and Meta Quest's views want none;
  * no QML warnings. Configs and last_jobs.json redirected.
Needs the GPU (nvidia-smi first): Splatting's preview renders on CUDA only.
"""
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
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Q_ARG, qInstallMessageHandler
warns = []
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if (".qml" in m or "qml" in m.lower()) else None)
from PySide6.QtGui import QGuiApplication
from studio import app as A
from studio import hibit_display as HB

merge_fx = _fixtures.copy("merge", tmp / "mfx")
splat_fx = _fixtures.copy("small", tmp / "sfx")

draws = []


class Recorder:
    """What the Direct3D thread would draw (offscreen has no window to draw in)."""
    def __init__(self):
        self.alive = True

    def start(self):
        pass

    def is_alive(self):
        return self.alive

    def stop(self):
        self.alive = False

    def join(self, *_):
        pass

    def draw(self, hwnd, stage, fid, crop):
        draws.append((stage, int(fid), tuple(crop)))


HB._Renderer = Recorder

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
shell = objs["Shell"]
shell.setProperty("uiScale", "1.0")
win.show()
hub = objs["HiBit"]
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


pump(1.0)
stage_item = find_all(win.contentItem(), lambda c: c.objectName() == "stage", [])[0]


def page(index):
    QMetaObject.invokeMethod(stage_item, "show", Q_ARG("QVariant", index), Q_ARG("QVariant", True)); pump(1.0)
    return stage_item.property("pages").property(index).toQObject()


check("offscreen: not offered by itself", hub.property("available") is False)
hub._available = True
hub.availableChanged.emit()
pump(0.3)
# no 10-bit switch any more (user, 2026-12-14: it cut the row off in a window): always on where it can be
check("no 10-bit setting left: always on", shell.property("preview10bit") is None)


def drawn_now(name):
    """the last draw is of the frame the page shows, and that frame is held"""
    if not draws or draws[-1][0] != name:
        return False
    fid = draws[-1][1]
    return hub._visible and hub._shown_id.get(name) == fid and HB._frame(name, fid) is not None


def run_stage(name, pg, pv, picture_source, flat_source, w, h):
    view = find_all(pg, lambda c: c.objectName() == "hiBitView", [])
    check(f"{name}: the view is on the page", len(view) == 1)
    sw = find_all(pg, lambda c: c.objectName() == "preview10bit", [])
    check(f"{name}: no 10-bit box on the page", len(sw) == 0)
    hv = view[0]
    check(f"{name}: the view wants the engine's frames", until(lambda: HB.wanted(name), 10))
    check(f"{name}: the 10-bit window over the picture, drawing the page's frame", until(lambda: drawn_now(name), 30),
          f"visible={hub._visible} draws={draws[-1:] if draws else None} shown={hub._shown_id.get(name)}")
    pic = HB._frame(name, draws[-1][1]) if draws else None
    check(f"{name}: the frame held is the picture's size ({w}x{h})",
          pic is not None and tuple(pic.shape) == (3, h, w), str(None if pic is None else tuple(pic.shape)))
    images = find_all(pg, lambda c: c.objectName() == "previewImage", [])
    p = images[0].mapRectToScene(images[0].boundingRect()) if images else None
    area = hv.property("area")
    a = area.mapRectToScene(area.boundingRect()) if area is not None else None
    vis = p.intersected(a) if p is not None and a is not None else None     # the picture's visible part
    geo = hub._geo
    check(f"{name}: placed over the visible picture", vis is not None and geo is not None
          and abs(geo.x() - vis.x()) <= 1 and abs(geo.y() - vis.y()) <= 1
          and abs(geo.width() - vis.width()) <= 1 and abs(geo.height() - vis.height()) <= 1, f"{geo} vs {vis}")
    want = ((vis.x() - p.x()) / p.width(), (vis.y() - p.y()) / p.height(),
            (vis.right() - p.x()) / p.width(), (vis.bottom() - p.y()) / p.height()) if vis is not None else None
    check(f"{name}: that part of the picture drawn (the crop)", want is not None
          and all(abs(x - y) < 1e-3 for x, y in zip(hub._crop, want)) and draws[-1][2] == hub._crop,
          f"{hub._crop} vs {want}")
    # a view with no 10-bit picture: hidden, the 8-bit one shows
    settings_set(name, flat_source)
    check(f"{name}: {flat_source}: the 10-bit window hidden", until(lambda: not hub._visible, 30))
    settings_set(name, picture_source)
    check(f"{name}: {picture_source} again: shown", until(lambda: drawn_now(name), 30))
    return hv


def settings_set(name, source):
    st = objs["Merging" if name == "merging" else "Splatting"].property("settings")
    st.setProperty("preview_source", source)
    pump(0.3)


# ---- Merging -----------------------------------------------------------------------------
mpage = page(3)
mg = objs["Merging"]; mst = mg.property("settings"); mpv = mg.property("previewer")
for k, v in {"inpainted_folder": str(merge_fx / "inpainted"), "original_folder": str(merge_fx / "orig"),
             "mask_folder": str(merge_fx / "mask"), "output_folder": str(tmp / "merged"),
             "encoding_encoder": "Force CPU", "codec": "H.264", "use_gpu": False,
             "preview_source": "Blended Image", "preview_size": "100%"}.items():
    mst.setProperty(k, v)
pump(0.3)
mpv.load()
check("Merging: preview loads", until(lambda: mpv.property("loaded") and not mpv.property("loading"), 60))
run_stage("merging", mpage, mpv, "Blended Image", "Side-by-Side", 320, 180)

# ---- Splatting ---------------------------------------------------------------------------
spage = page(1)
sp = objs["Splatting"]; sst = sp.property("settings"); spv = sp.preview
check("leaving Merging: its view let go", until(lambda: not HB.wanted("merging"), 5))
for k, v in {"input_source_clips": str(splat_fx / "src").replace("\\", "/"),
             "input_depth_maps": str(splat_fx / "depth").replace("\\", "/"),
             "output_splatted": str(splat_fx / "out").replace("\\", "/"),
             "multi_map": False, "preview_size": "100%", "auto_save_sidecar": False,
             "preview_source": "Splat Result"}.items():
    sst.setProperty(k, v)
pump(0.3)
spv.load()
check("Splatting: preview loads", until(lambda: spv.property("loaded") and not spv.property("loading"), 90))
run_stage("splatting", spage, spv, "Splat Result", "Side-by-Side", 640, 360)
settings_set("splatting", "Glasses-Free 3D")
check("Splatting: Glasses-Free 3D wants no 10-bit frames", until(lambda: not HB.wanted("splatting"), 10))
settings_set("splatting", "Splat Result")
check("Splatting: back: wanted again", until(lambda: HB.wanted("splatting"), 10))

studio_warns = [w for w in warns if "Studio" in w or "qml" in w.lower()]
check("no QML warnings", not studio_warns, "\n    " + "\n    ".join(studio_warns[:12]))
_lj = h0 == (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None); print("last_jobs unchanged:", _lj)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(0 if not fails and _lj else 1)
