"""Merging's Merge All to One Video (user, 2026-10-11), in the real app, offscreen,
on a made-up project: the button left of View Output Folder; its dialog lists the
two scenes with no merged output, each needing its own stage; Send to Splatting
loads that scene there (source + depth map + the chapter's splat folder) and opens
Splatting; Merge Anyway writes the whole movie -- every scene in order, black for
the missing ones, at their length -- with Merging busy meanwhile; with every scene
merged the dialog offers Merge instead; Encoding Options has the Merge All tab.
Temp folders; configs and last_jobs.json redirected.

    python studio/tests/checks/check_merge_all.py
"""
import os, sys, tempfile, hashlib, time, subprocess
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
rec = REPO / "last_jobs.json"; h0 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from studio import app as A
from studio import merge_all as M

EW, EH = 256, 144
DNX = ["-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p"]
def clip(path, frames, codec=("-c:v", "libx264", "-pix_fmt", "yuv420p"), colour=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    src = f"color={colour}:s={EW}x{EH}:r=24" if colour else f"testsrc2=s={EW}x{EH}:r=24"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", src,
                    "-frames:v", str(frames)] + list(codec) + [path], check=True)

P = tmp / "Movie"
src, dep, spl, mer = (str(P / n) for n in ("M Source Clips", "M DepthMaps", "M Splats", "M Merged"))
os.makedirs(str(P / "M Inpainted" / "Chapter 2 - Two"), exist_ok=True)
for ch, stem, n in (("Chapter 1 - One", "shot00000100", 5), ("Chapter 1 - One", "shot00000300", 4),
                    ("Chapter 2 - Two", "shot00000600", 3), ("Chapter 2 - Two", "shot00000900", 4)):
    clip(os.path.join(src, ch, "finished", "finished", stem + ".mp4"), n)
for ch, stem, n in (("Chapter 1 - One", "shot00000100", 5), ("Chapter 2 - Two", "shot00000900", 4)):
    for eye, c in (("L", "red"), ("R", "blue")):
        clip(os.path.join(mer, ch, f"{stem}_{EW}_merged_full_sbs_{eye}.mov"), n, DNX, c)
clip(os.path.join(dep, "Chapter 1 - One", "shot00000300_depth.mp4"), 4)     # 300: needs Splatting
os.makedirs(os.path.join(spl, "Chapter 1 - One", "lowres"), exist_ok=True)  # 600: needs DepthCrafter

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
def until(cond, sec=30):
    end = time.time() + sec
    while not cond() and time.time() < end:
        pump(0.05)
    return cond()
def _tree(it, out):
    for c in it.childItems():
        out.append(c); _tree(c, out)
    return out
def items(name):
    # the visual tree from the window's root (popups sit in its overlay; a Repeater's
    # rows are not QObject children of the window, so findChildren misses them)
    root = win.contentItem().parentItem() or win.contentItem()
    return [o for o in _tree(root, []) if o.objectName() == name]
def shown(name):
    return [i for i in items(name) if i.isVisible()]
def click(item):
    p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p.toPoint()); pump(0.3)
toasts = []
for name in ("Merging", "Splatting", "DepthCrafter"):
    objs[name].toast.connect(lambda k, t, m: toasts.append((k, t, m)))
errors = []
objs["Merging"].message.connect(lambda k, t, m: errors.append((k, t, m)))

shell, mg, sp = objs["Shell"], objs["Merging"], objs["Splatting"]
pump(0.6)
shell.setProperty("projectFolder", P.as_posix()); pump(0.4)
out_dir = (tmp / "out").as_posix()
mg.settings.setProperty("mergeall_output_folder", out_dir)
for k, v in (("mergeall_codec", "H.264"), ("mergeall_encoder", "Force CPU"), ("mergeall_quality", "Fastest"),
             ("mergeall_crf", "30")):
    mg.settings.setProperty(k, v)
shell.openStage(3, -1); pump(0.6)

def merge_all_item():
    """Merge All, in the foot's "..." menu (2026-12-21), the menu opened."""
    if not shown("mgMergeAll"):
        click(shown("footMore")[0]); pump(0.3)
    return shown("mgMergeAll")
w0 = win.width()
for w in (w0, 1280, 1600):
    win.setWidth(w); pump(0.6)
    span = lambda it: (it.mapToScene(QPointF(0, 0)).x(), it.mapToScene(QPointF(it.width(), 0)).x())
    (m0, m1), (t0, t1), (a0, a1) = span(shown("abButtons")[0]), span(shown("footMore")[0].parentItem()), span(shown("actionBar")[0])
    check(f"the foot's buttons, then its icons, inside the bar at {w} wide", a0 < m0 and m1 <= t0 + 1 and t1 <= a1 + 1,
          f"{m0:.0f}-{m1:.0f}, {t0:.0f}-{t1:.0f} in {a0:.0f}-{a1:.0f}")
win.setWidth(w0); pump(0.4)
# two rows, the tips under the glass, Options a drawer (user, 2026-12-21)
_st, _sp, _bar = shown("mgStart")[0], shown("mgStop")[0], shown("actionBar")[0]
_top = lambda it: it.mapToItem(_bar, QPointF(0, 0)).y()      # in the bar's own px: the window may be scaled
check("Start on top, Stop under it, as wide", _top(_sp) >= _top(_st) + _st.height() and abs(_st.width() - _sp.width()) < 1,
      f"{_top(_st)} {_top(_sp)} {_st.width()} {_sp.width()}")
shell_ = objs["Shell"]; _tips = shell_.property("showTips"); shell_.setProperty("showTips", True); pump(0.4)
_tip = shown("tipTicker")[0]
check("the tip is above the Progress glass (user, 2026-12-22)", _bar.property("slabTop") > 0
      and _top(_tip) >= 0 and _top(_tip) + _tip.height() <= _bar.property("slabTop"), f"{_top(_tip)} {_bar.property('slabTop')}")
shell_.setProperty("showTips", _tips)
_opt = shown("mergeOptions")[0]; _h = _opt.height()
shell_.setProperty("mergeOptionsOpen", False); pump(0.7)
check("Options folds to its heading", _opt.height() < 50 < _h, f"{_h} -> {_opt.height()}")
shell_.setProperty("mergeOptionsOpen", True); pump(0.7)
check("...and opens again", abs(_opt.height() - _h) < 1, str(_opt.height()))
btn = merge_all_item()
check("Merging's ... menu has Merge All to One Video", len(btn) == 1)

dlg = next(o for o in win.findChildren(QObject) if o.metaObject().className().startswith("MergeAllDialog"))
click(btn[0])
check("the dialog opens and looks", until(lambda: dlg.property("phase") != "scanning", 30), dlg.property("phase"))
check("...two scenes have no merged output", dlg.property("phase") == "missing" and len(dlg.property("missing") or []) == 2,
      str(dlg.property("phase")))
miss = dlg.property("missing") or []
check("...each with the stage it needs", [(m["stem"], m["stage"]) for m in miss] ==
      [("shot00000300", "splatting"), ("shot00000600", "depthcrafter")], str([(m["stem"], m["stage"]) for m in miss]))
rows = shown("mergeAllSend")
check("...a Send button per scene, named for its stage", [r.property("text") for r in rows] ==
      ["Send to Splatting", "Send to DepthCrafter"], str([r.property("text") for r in rows]))
check("...Merge Anyway offered, Merge not", bool(shown("mergeAllAnyway")) and not shown("mergeAllGo"))

if rows:
    click(rows[0])
    pump(0.5)
    check("Send to Splatting: the dialog closes", not dlg.property("visible"))
    check("...Splatting reads that scene and its depth map",
          str(sp.settings.property("input_source_clips")).replace("\\", "/").endswith("shot00000300.mp4")
          and str(sp.settings.property("input_depth_maps")).replace("\\", "/").endswith("shot00000300_depth.mp4"),
          (sp.settings.property("input_source_clips"), sp.settings.property("input_depth_maps")))
    check("...into the chapter's splat folder", "M Splats" in str(sp.settings.property("output_splatted")),
          str(sp.settings.property("output_splatted")))
    stage = next(i for i in win.findChildren(QQuickItem) if i.objectName() == "stage")
    check("...and Splatting is showing", stage.property("current") == 1, stage.property("current"))

shell.openStage(3, -1); pump(0.5)
click(merge_all_item()[0])
until(lambda: dlg.property("phase") == "missing", 30)
click(shown("mergeAllAnyway")[0])
check("Merge Anyway: Merging is busy", until(lambda: mg.property("busy"), 10))
check("...and says it is merging all", mg.property("mergingAll") and "Merge All" in mg.property("status"), mg.property("status"))
check("...and finishes", until(lambda: not mg.property("busy"), 120), mg.property("status"))
outs = [os.path.join(out_dir, f) for f in os.listdir(out_dir)] if os.path.isdir(out_dir) else []
check("one movie written, nothing else left there", [os.path.basename(p) for p in outs] == ["Movie - 3D Full SBS.mkv"], str(outs))
if outs:
    i = M.probe(outs[0])
    check("...every scene, black for the missing ones at their length", (i["w"], i["h"], i["frames"]) == (2 * EW, EH, 5 + 4 + 3 + 4),
          str(i))
check("...a success toast names it", any(k == "success" and "Movie - 3D Full SBS.mkv" in m for k, _t, m in toasts),
      str(toasts[-1:]))
check("...no error", not errors, str(errors))

# every scene merged now: the dialog asks to merge
for stem, n in (("shot00000300", 4), ("shot00000600", 3)):
    ch = "Chapter 1 - One" if stem.endswith("300") else "Chapter 2 - Two"
    for eye, c in (("L", "red"), ("R", "blue")):
        clip(os.path.join(mer, ch, f"{stem}_{EW}_merged_full_sbs_{eye}.mov"), n, DNX, c)
click(merge_all_item()[0])
check("all merged: the dialog offers Merge", until(lambda: dlg.property("phase") == "ready", 30)
      and bool(shown("mergeAllGo")) and not shown("mergeAllAnyway"), dlg.property("phase"))
check("...and says where it goes", "Movie - 3D Full SBS.mkv" in (shown("mergeAllReady")[0].property("text") if shown("mergeAllReady") else ""))
dlg.close(); pump(0.4)

# no project open (a tester, 2026-11-06): the button still works -- it joins the Output folder's clips
shell.setProperty("projectFolder", ""); pump(0.4)
_it = merge_all_item()
check("no project: Merge All is still clickable", bool(_it) and _it[0].property("enabled"))
shell.setProperty("projectFolder", P.as_posix()); pump(0.4)

# Encoding Options: the Merge All tab
enc = next(o for o in win.findChildren(QObject) if o.metaObject().className().startswith("EncodingDialog")
           and o.property("mergeAll"))
enc.open(); pump(0.5)
tabs = shown("encTabs")
check("Encoding Options has Clips | Merge All tabs", len(tabs) == 1)
enc.setProperty("tab", 1); pump(0.4)
check("...Merge All shows its section: layout, codec, the movie's sound, the folder",
      bool(shown("encMergeAll")) and bool(shown("encMergeAudio")) and bool(shown("encMergeOut")))
check("...and fits the window", enc.property("height") <= win.height(), f"{enc.property('height')} / {win.height()}")
lay = shown("encMergeLayout")
_fmt0 = mg.settings.property("output_format")
mg.settings.setProperty("output_format", "Full SBS Cross-eye (Right-Left)"); pump(0.3)
t1 = lay[0].property("text") if lay else ""
mg.settings.setProperty("output_format", "Split L/R Output"); pump(0.3)
t2 = lay[0].property("text") if lay else ""
mg.settings.setProperty("output_format", _fmt0); pump(0.3)
check("...its Layout follows Merging's Output Format (no dropdown of its own)",
      t1.startswith("Full SBS Cross-eye") and t2.startswith("L and R files"), f"{t1!r} / {t2!r}")
enc.close(); pump(0.3)

h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
print("last_jobs unchanged:", h0 == h1, flush=True)
print("FAILS", len(fails), fails, flush=True)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _fixtures  # noqa: E402
_fixtures.exit_now(1 if fails or h0 != h1 else 0)
