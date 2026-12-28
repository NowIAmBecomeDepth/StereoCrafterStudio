"""Resolve marker colours in the chapter dropdowns (user, 2026-12-05), in the real app offscreen: a chaptered
temp project (two chapters, two fixture clips each) with an import kept beside it (what Import Markers would
write: Yellow on one clip per chapter, Blue on one); the stages list "Yellow markers · 2 clips" and "Blue
markers · 1 clip" above the chapters; picking Yellow leaves the folder fields as they were and Upcoming Jobs
lists just the two marked clips from both chapters, each with its chapter; the picker shows the colour's dot
and the import entry; a chapter pick leaves the colour; the pick is remembered per project. Configs and
last_jobs.json redirected; temp folders and _fixtures clips only.

    python studio/tests/checks/check_marker_entries.py
"""
import os, sys, tempfile, hashlib, time, shutil
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
rec = REPO / "last_jobs.json"; h0 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
tmp = Path(tempfile.mkdtemp())
import _fixtures
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, QObject, Q_ARG
from PySide6.QtGui import QGuiApplication
warns = []
from PySide6.QtCore import qInstallMessageHandler
qInstallMessageHandler(lambda t, ctx, m: warns.append(m) if ("qml" in m.lower()) else None)
from studio import app as A
from core.resolve import markers as M

# ---- the project: SM <stage>/Chapter N - Name, two clips a chapter --------------------------------
root = tmp / "Projects"
film = root / "My Film"
CH = {"Chapter 6 - Six": ("clipA", "clipB"), "Chapter 7 - Seven": ("clipC", "clipD")}
src_clip = _fixtures.path("small") / "src" / "clipA.mp4"
for st in ("Source Clips", "DepthMaps", "Splats", "Inpainted", "Merged"):
    for ch in CH:
        (film / f"SM {st}" / ch).mkdir(parents=True)
for ch, clips in CH.items():
    (film / "SM Splats" / ch / "hires").mkdir()
    (film / "SM Splats" / ch / "lowres").mkdir()
    for c in clips:
        shutil.copy(src_clip, film / "SM Source Clips" / ch / f"{c}.mp4")
        shutil.copy(src_clip, film / "SM DepthMaps" / ch / f"{c}_depth.mp4")
# Blend's pairs: a DepthCrafter map and a VDA map of each clip, in the chapter's depth folder
from core.vda import output as OUT
for ch, clips in CH.items():
    for kind in ("dc", "vda"):
        d = film / "SM DepthMaps" / ch / OUT.KIND_FOLDERS[kind]
        d.mkdir(exist_ok=True)
        for c in clips:
            shutil.copy(src_clip, d / f"{c}_depth.mp4")
# what Import Markers keeps: the timeline holds merged results (their stems are the clips')
merged = lambda ch, c: str(film / "SM Merged" / ch / f"{c}_1920_merged_L.mov")
timeline = {"project": "My Film", "timeline": "Main", "clips": [
    {"path": merged("Chapter 6 - Six", "clipA"), "markers": [{"frame": 10, "color": "Yellow", "name": "", "note": "rim"}]},
    {"path": merged("Chapter 7 - Seven", "clipC"), "markers": [{"frame": 3, "color": "Yellow", "name": "", "note": ""}]},
    {"path": merged("Chapter 7 - Seven", "clipD"), "markers": [{"frame": 0, "color": "Blue", "name": "", "note": ""}]},
    {"path": str(tmp / "elsewhere" / "x.mov"), "markers": [{"frame": 0, "color": "Yellow", "name": "", "note": ""}]},
]}
placed = M.sets(str(film), timeline)

fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok: fails.append(label)
check("the import places 2 Yellow + 1 Blue, 1 outside",
      [len(placed["colors"].get(c, [])) for c in ("Yellow", "Blue")] == [2, 1]
      and len(placed["outside"].get("Yellow", [])) == 1, str({k: len(v) for k, v in placed["colors"].items()}))
M.save(str(film), timeline, placed)

qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
shell = objs["Shell"]
shell.setProperty("projectFolder", "")
shell.setProperty("projectsRoot", root.as_posix())
win.show()
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 10); time.sleep(0.005)
def walk(it, out=None):
    out = [] if out is None else out
    for c in it.childItems(): out.append(c); walk(c, out)
    return out
def pickers():
    return [c for c in walk(win.contentItem()) if c.metaObject().className().startswith("ChapterPicker")]
def picker_of(ctl):
    return next((p for p in pickers() if p.property("dc") is ctl), None)
def wait(fn, sec=8.0):
    end = time.time() + sec
    while time.time() < end:
        if fn(): return True
        pump(0.1)
    return False
def names(paths):
    return sorted(Path(p).stem for p in paths)

win.setProperty("userSized", True); win.setWidth(1500); win.setHeight(1000); pump(0.8)
QMetaObject.invokeMethod(win, "switchProject", Q_ARG("QVariant", film.as_posix())); pump(1.5)
sp, dc, mg = objs["Splatting"], objs["DepthCrafter"], objs["Merging"]

# ---- the entries ---------------------------------------------------------------------------------
for label, ctl in (("Splatting", sp), ("DepthCrafter", dc), ("Merging", mg), ("Inpainting", objs["Inpainting"]),
                   ("V2", objs["InpaintingV2"]), ("DVD", objs["DVD"]), ("VDA", objs["VDA"])):
    ent = ctl.property("chapters")
    first = [e["name"] for e in ent[:3]]
    check(f"{label}: the colours above the chapters", first[:2] == ["Blue markers · 1 clip", "Yellow markers · 2 clips"]
          and "Six" in first[2], str(first))

# ---- Splatting on Yellow --------------------------------------------------------------------------
sp.pickChapter(next(e["num"] for e in sp.property("chapters") if "Six" in e["name"])); pump(1.0)
q = sp.preview.queue
wait(lambda: len(q.property("clips") or []) == 2)
before = {k: sp._map.value(k) for k in ("input_source_clips", "input_depth_maps", "output_splatted")}
check("Splatting on Chapter 6 lists its two clips", names(q.property("clips") or []) == ["clipA", "clipB"],
      str(names(q.property("clips") or [])))
yellow = next(e["num"] for e in sp.property("chapters") if e.get("marker") == "Yellow")
check("Yellow's entry number is a marker key", yellow == -1003, str(yellow))
sp.pickChapter(yellow); pump(0.3)
wait(lambda: names(q.property("clips") or []) == ["clipA", "clipC"])
rows = q.property("clips") or []
check("Yellow: the two marked clips, from both chapters", names(rows) == ["clipA", "clipC"], str(names(rows)))
chs = list(q.property("clipChapters") or [])
check("each row carries its chapter", len(chs) == 2 and "Six" in chs[0] and "Seven" in chs[1], str(chs))
check("marker mode on", bool(q.property("markerMode")))
QMetaObject.invokeMethod(named_stage := [c for c in walk(win.contentItem()) if c.objectName() == "stage"][0], "show",
                        Q_ARG("QVariant", 1), Q_ARG("QVariant", True)); pump(1.5)
lines = [c.property("text") for c in walk(win.contentItem()) if c.objectName() == "jobQueueFrames" and c.isVisible()]
check("the rows show their chapter under the name", any("Chapter 6 - Six" in str(t) for t in lines)
      and any("Chapter 7 - Seven" in str(t) for t in lines), str(lines[:4]))
after = {k: sp._map.value(k) for k in before}
check("the folder fields untouched", after == before, str(after))
check("the stage is on Yellow", sp.property("chapterNum") == yellow, str(sp.property("chapterNum")))
pk = picker_of(sp)
check("the picker shows Yellow's dot", pk is not None and pk.property("currentMarker") == "Yellow",
      str(pk.property("currentMarker") if pk else None))
ents = pk.property("entries").toVariant() if pk else []
check("no import entry in the list (it's in Settings)", bool(ents) and not any(e.get("action") or "Import" in
      str(e.get("label")) for e in ents), str(ents[-1] if ents else None))
by = q.by_chapter(list(q._paths))
check("by_chapter splits them", [(n.split(" ")[0], names(p)) for _k, n, p in by] in
      ([("Chapter", ["clipA"]), ("Chapter", ["clipC"])],), str(by))
vals = q.chapter_values(by[1][0]) if len(by) > 1 else {}
check("chapter_values gives Chapter 7's folders", "Chapter 7" in str(vals.get("input_source_clips", "")), str(vals))

# Blue on DepthCrafter: one clip
blue = next(e["num"] for e in dc.property("chapters") if e.get("marker") == "Blue")
dc.pickChapter(blue); pump(0.3)
wait(lambda: names(dc.queue.property("clips") or []) == ["clipD"])
check("DepthCrafter on Blue: just clipD", names(dc.queue.property("clips") or []) == ["clipD"],
      str(names(dc.queue.property("clips") or [])))

# DepthCrafter's folder boxes on Yellow: the chapters' folders, not the stage's own last one (user, 2026-12-05)
yellow_dc = next(e["num"] for e in dc.property("chapters") if e.get("marker") == "Yellow")
dc._map.insert("input_dir_or_file_var", (tmp / "gone" / "old.mp4").as_posix())
dc.pickChapter(yellow_dc); pump(0.3)
inb = next(c for c in walk(win.contentItem()) if c.objectName() == "dmInputBox")
outb = next(c for c in walk(win.contentItem()) if c.objectName() == "dmOutputBox")
wait(lambda: inb.property("markedCount") != "" and outb.property("markedCount") != "")
mk = inb.property("marked").toVariant() if hasattr(inb.property("marked"), "toVariant") else inb.property("marked")
check("DC input box on Yellow: both chapters' source folders", inb.property("onMarker")
      and len(mk.get("folders", [])) == 2 and all("SM Source Clips" in f for f in mk["folders"]), str(mk))
check("...named after their parent, the colour under it", mk.get("leaf") == "SM Source Clips"
      and inb.property("markedWhere") == "Yellow markers · 2 chapters", str((mk.get("leaf"), inb.property("markedWhere"))))
check("...both marked clips found there", inb.property("markedCount") == "2 clips", str(inb.property("markedCount")))
check("DC output box: both depth maps done", outb.property("markedCount") == "2 of 2 done",
      str(outb.property("markedCount")))
names_shown = [c.property("text") for c in walk(inb) if c.objectName() == "pathBoxName"]
check("...the box shows the folder, not the old file", names_shown == ["SM Source Clips"], str(names_shown))
# a click on a box on a colour opens the picker (user, 2026-12-07: "input folders dont open on dc or dvd" -- it only
# showed the chapters' folders); the stage stays on its colour until a folder is picked, then leaves it
_browsed = []
inb.browse.connect(lambda: _browsed.append(1))
QMetaObject.invokeMethod(inb, "openPicker"); pump(0.5)            # what its click does (the panel is folded here)
check("a click on DC's input box on Yellow opens the folder picker, still on the colour",
      _browsed == [1] and inb.property("onMarker") and dc.property("chapterNum") == yellow_dc,
      str((_browsed, inb.property("onMarker"), dc.property("chapterNum"))))
dc._map.insert("input_dir_or_file_var", (film / "SM Source Clips" / "Chapter 7 - Seven").as_posix()); pump(0.5)
check("...a folder picked there leaves the colour for Manual paths, the folder kept", dc.property("chapterNum") == -1
      and "Chapter 7" in str(dc._map.value("input_dir_or_file_var")),
      str((dc.property("chapterNum"), dc._map.value("input_dir_or_file_var"))))
dc.pickChapter(yellow_dc); pump(0.5)
QMetaObject.invokeMethod(inb, "paste", Q_ARG("QVariant", (film / "SM Source Clips" / "Chapter 6 - Six").as_posix()))
pump(0.5)
check("a pasted folder leaves the colour for Manual paths", dc.property("chapterNum") == -1
      and not inb.property("onMarker") and "Chapter 6" in str(dc._map.value("input_dir_or_file_var")),
      str((dc.property("chapterNum"), dc._map.value("input_dir_or_file_var"))))

# a colour's run asks once first (user, 2026-12-05: a redo -- older copies in finished/ go to the Recycle Bin)
def answer_redo(label):
    pr = next(o for o in win.findChildren(QObject) if o.objectName() == "prompt")
    check(label, bool(pr.property("opened")) and str(pr.property("title")).startswith("Redo "), str(pr.property("title")))
    QMetaObject.invokeMethod(pr, "finish", Q_ARG("QVariant", 1)); pump(0.6)

# Start on Yellow: one batch per chapter with that chapter's folders (a stand-in records it, starts nothing)
from studio import marker_run
from studio.marker_mode import fields_of
sp.pickChapter(yellow); pump(0.3)
wait(lambda: names(q.property("clips") or []) == ["clipA", "clipC"])
calls = []
def fake_only(paths, *a, **k):
    calls.append((names(paths), sp._map.value("input_source_clips")))
    sp._phase_fake = True
sp.startOnly = fake_only
toasts = []
sp.toast.connect(lambda k, t, m: toasts.append((k, t, m)))
sp.start(); pump(0.4)
answer_redo("Start on a colour asks once first: Redo ...?")
check("Start on Yellow: Chapter 6's clip first, its folders in the fields",
      len(calls) == 1 and calls[0][0] == ["clipA"] and "Chapter 6" in str(calls[0][1]), str(calls))
check("a batch that didn't start ends the chain, said so", not marker_run.running(sp)
      and any(k == "warning" and "Chapter 6" in m for k, t, m in toasts), str(toasts[-1:]))
check("the fields back afterwards", {k: sp._map.value(k) for k in before} == before)
from core.common.file_organizer import REPLACE_ENV
check("...and the redo's Recycle Bin rule off again once the run ended", REPLACE_ENV not in os.environ)
calls.clear()
q.setChecked(q._paths[1], True); pump(0.2)
sp.startSelected(); pump(0.4)
answer_redo("...Process Selected asks too")
check("Process Selected on Yellow: the ticked clip, with Chapter 7's folders",
      len(calls) == 1 and calls[0][0] == ["clipC"] and "Chapter 7" in str(calls[0][1]), str(calls))
q.setChecked(q._paths[1], False)
del sp.startOnly
# Blend on Yellow: the marked pairs from both chapters, each blended beside its own maps
bl = objs["Blend"]
bl.pickChapter(next(e["num"] for e in bl.property("chapters") if "Six" in e["name"])); pump(0.5)
check("Blend on Chapter 6: its two pairs", sorted(bl.property("clips") or []) == ["clipA", "clipB"],
      str(bl.property("clips")))
blend_field = bl._map.value("depth_folder")
bl.pickChapter(yellow); pump(0.5)
outs = [p["out"] for p in bl._pairs]
check("Blend on Yellow: clipA + clipC, each out in its own chapter",
      sorted(bl.property("clips") or []) == ["clipA", "clipC"]
      and any("Chapter 6" in o for o in outs) and any("Chapter 7" in o for o in outs), str(outs))
check("Blend's depth folder untouched", bl._map.value("depth_folder") == blend_field)

# Edge Fill on Yellow (user, 2026-12-05: "like the other stages"): one grid of the marked merged clips of both
# chapters, each tile with its chapter and folder; sidecars kept in each clip's own folder; Fill chapter by chapter
ef = objs["EdgeFill"]
for ch, clips_ in CH.items():
    for c in clips_:
        for eye in ("L", "R"):
            shutil.copy(src_clip, film / "SM Merged" / ch / f"{c}_1920_merged_full_sbs_{eye}.mov")
other_side = {"clipB_1920_merged_full_sbs": {"steps": 9}}
from studio.stages.edgefill import settings as EFS
EFS.save_clip_settings(str(film / "SM Merged" / "Chapter 6 - Six"), other_side)   # an unmarked clip's sidecar
ef.refreshChapters(); pump(0.2)
yellow_ef = next((e["num"] for e in ef.property("chapters") if e.get("marker") == "Yellow"), None)
check("Edge Fill lists the colours", yellow_ef == yellow, str([e["name"] for e in ef.property("chapters")][:3]))
got = []
ef.scanned.connect(lambda info: got.append(info))
ef.pickChapter(yellow); pump(0.3)
ef.scan()
wait(lambda: any(i.get("marker") or i.get("error") for i in got), 15)
info = next((i for i in got if i.get("marker") or i.get("error")), {})
tiles = sorted((c["name"], c.get("chapter"), Path(c.get("folder", "")).name) for c in info.get("clips") or [])
check("Edge Fill on Yellow: the marked merged clips of both chapters, each with its chapter",
      tiles == [("clipA_1920_merged_full_sbs", "Chapter 6 - Six", "Chapter 6 - Six"),
                ("clipC_1920_merged_full_sbs", "Chapter 7 - Seven", "Chapter 7 - Seven")], str(info.get("error") or tiles))
pump(0.3)
ef.saveSidecar(["clipA_1920_merged_full_sbs", "clipC_1920_merged_full_sbs"]); pump(0.3)
six = EFS.load_clip_settings(str(film / "SM Merged" / "Chapter 6 - Six"))
seven = EFS.load_clip_settings(str(film / "SM Merged" / "Chapter 7 - Seven"))
check("...sidecars saved in each clip's own folder, the unmarked clip's kept",
      sorted(six) == ["clipA_1920_merged_full_sbs", "clipB_1920_merged_full_sbs"]
      and sorted(seven) == ["clipC_1920_merged_full_sbs"] and six["clipB_1920_merged_full_sbs"]["steps"] == 9,
      str((sorted(six), sorted(seven))))
ef.removeSidecar("clipC_1920_merged_full_sbs"); pump(0.2)
check("...a sidecar removed from its own folder only",
      not EFS.load_clip_settings(str(film / "SM Merged" / "Chapter 7 - Seven"))
      and len(EFS.load_clip_settings(str(film / "SM Merged" / "Chapter 6 - Six"))) == 2)
runs = []
ef._run = lambda names, merged, masks, plan=None: runs.append((list(names), plan))
ef.fill(["clipC_1920_merged_full_sbs", "clipA_1920_merged_full_sbs"]); pump(0.2)
plan = runs[0][1] if runs else []
check("Fill on Yellow: chapter by chapter, each with its own Merged + Mask folders",
      len(plan) == 2 and [Path(e[0]).name for e in plan] == ["Chapter 7 - Seven", "Chapter 6 - Six"]
      and all("SM Merged" in e[0] and "SM Splats" in e[1] for e in plan)
      and [e[3] for e in plan] == [["clipC_1920_merged_full_sbs"], ["clipA_1920_merged_full_sbs"]],
      str([(Path(e[0]).name, e[1], e[3]) for e in plan]))
del ef._run
eb = [c for c in walk(win.contentItem()) if c.objectName() == "edgeFillPathBoxes"]
ch_ = [c for c in walk(win.contentItem()) if c.objectName() == "edgeFillChapter"]
check("Edge Fill's chapter picker is on Yellow", bool(ch_) and ch_[0].property("currentMarker") == "Yellow",
      str(ch_[0].property("currentMarker") if ch_ else None))
seven_n = next(e["num"] for e in ef.property("chapters") if "Seven" in e["name"])
ef.pickChapter(seven_n); pump(0.3)
check("...a chapter pick leaves the colour", ef.property("chapterNum") == seven_n
      and "Chapter 7" in str(ef._map.value("merged_folder")), str(ef._map.value("merged_folder")))

# a marked clip not in its chapter's Merged folder (user, 2026-12-09: Yellow's clips sat in Merged/New folder, and
# Edge Fill listed none): the folder Resolve has it in
m7 = film / "SM Merged" / "Chapter 7 - Seven"
(m7 / "New folder").mkdir()
for eye in ("L", "R"):
    shutil.move(str(m7 / f"clipC_1920_merged_full_sbs_{eye}.mov"), str(m7 / "New folder" / f"clipC_1920_merged_full_sbs_{eye}.mov"))
rec_c = next(c for c in shell.markers._data["colors"]["Yellow"] if c.get("stem") == "clipc")
old_path = rec_c["path"]
rec_c["path"] = str(m7 / "New folder" / "clipC_1920_merged_full_sbs_L.mov")
got.clear()
ef.pickChapter(yellow); pump(0.3)
ef.scan()
wait(lambda: any(i.get("marker") or i.get("error") for i in got), 15)
info = next((i for i in got if i.get("marker") or i.get("error")), {})
tiles = sorted((c["name"], c.get("chapter"), Path(c.get("folder", "")).name) for c in info.get("clips") or [])
check("Edge Fill on Yellow: a marked clip in a subfolder found in the folder Resolve has it in",
      tiles == [("clipA_1920_merged_full_sbs", "Chapter 6 - Six", "Chapter 6 - Six"),
                ("clipC_1920_merged_full_sbs", "Chapter 7 - Seven", "New folder")], str(info.get("error") or tiles))
pump(0.3)
for eye in ("L", "R"):
    shutil.move(str(m7 / "New folder" / f"clipC_1920_merged_full_sbs_{eye}.mov"), str(m7 / f"clipC_1920_merged_full_sbs_{eye}.mov"))
rec_c["path"] = old_path
ef.pickChapter(seven_n); pump(0.3)

# the colour's clips at the finished level that holds them (user, 2026-12-05: after DepthCrafter ran the Cream clips,
# Splatting listed none -- the chapter's source folder resolves to the chain's first level with ANY clip, and the
# marked ones sat three finished/ down): Chapter 6's unmarked clipB one level down, the marked clipA three
src6 = film / "SM Source Clips" / "Chapter 6 - Six"
(src6 / "finished" / "finished" / "finished").mkdir(parents=True)
shutil.move(str(src6 / "clipB.mp4"), str(src6 / "finished" / "clipB.mp4"))
shutil.move(str(src6 / "clipA.mp4"), str(src6 / "finished" / "finished" / "finished" / "clipA.mp4"))
# ...and an OLDER depth map of clipA two finished/ down (a used one Splatting moved there; today's at the top)
dep6 = film / "SM DepthMaps" / "Chapter 6 - Six"
(dep6 / "finished" / "finished").mkdir(parents=True)
shutil.copy(src_clip, dep6 / "finished" / "finished" / "clipA_depth.mp4")
os.utime(dep6 / "finished" / "finished" / "clipA_depth.mp4", (time.time() - 86400, time.time() - 86400))
sp.pickChapter(next(e["num"] for e in sp.property("chapters") if "Seven" in e["name"])); pump(0.3)
sp.pickChapter(yellow); pump(0.3)
wait(lambda: names(q.property("clips") or []) == ["clipA", "clipC"])
check("Splatting on Yellow finds a marked clip three finished/ down (another clip one level down)",
      names(q.property("clips") or []) == ["clipA", "clipC"], str(names(q.property("clips") or [])))
# the preview loads the colour's clips, not a scan of the stage's own fields (user, 2026-12-05: "splatting wont load
# previews" -- "No matching source/depth pairs found"): its sources are the rows, each with its depth map
src_ = sp.preview._sources(None)
check("Splatting's preview on Yellow loads the colour's clips with their depth maps",
      sorted(Path(e["source_video"]).stem for e in src_) == ["clipA", "clipC"]
      and all(Path(e["depth_map"]).stem == Path(e["source_video"]).stem + "_depth" for e in src_),
      str([(Path(e["source_video"]).stem, Path(e["depth_map"]).name) for e in src_]))
# ...and keeps each clip's own map and sidecar folder (still grey after the list fix: v1's map handler looked the loaded
# clip's map up again in the stage's own Input Depth Maps -- "not found in Chapter 31" -- and blanked it)
from types import SimpleNamespace
class _Eng:
    multi_map_var = SimpleNamespace(get=lambda: False)
    def _get_sidecar_base_folder(self): return "OWN"
    def _on_map_selection_changed(self, *a, **k): self.blanked = True
_e = _Eng()
_put = []
_pv = SimpleNamespace(video_list=[{"source_video": "X/Ch7/clipC.mp4", "depth_map": "X/Ch7/maps/clipC_depth.mp4"}],
                      current_video_index=0, invalidate_frame_buffer=lambda: None,
                      replace_source_path_for_current_video=lambda k, v: _put.append((k, v)))
sp.preview._marker_hooks(_e, _pv)
_e._on_map_selection_changed()
# ...the handler puts the clip's OWN map back in place, which opens it and draws the frame (a plain no-op left the
# preview grey until the slider moved -- user, 2026-12-05)
check("...on a colour the preview keeps the clip's own depth map and draws it, its sidecars beside it",
      not getattr(_e, "blanked", False) and _put == [("depth_map", "X/Ch7/maps/clipC_depth.mp4")]
      and _e._get_sidecar_base_folder().replace("\\", "/") == "X/Ch7/maps",
      str((getattr(_e, "blanked", False), _put, _e._get_sidecar_base_folder())))
by6 = [b for b in q.by_group(list(q._paths)) if "Six" in b[1]]
check("...its batch reads that level's folder", bool(by6) and
      str(by6[0][3].get("input_source_clips", "")).replace("\\", "/").endswith("Chapter 6 - Six/finished/finished/finished"),
      str(by6[0][3].get("input_source_clips") if by6 else None))
check("...and the NEWEST depth map, at the top, not the older one deeper down", bool(by6) and
      str(by6[0][3].get("input_depth_maps", "")).replace("\\", "/").endswith("SM DepthMaps/Chapter 6 - Six"),
      str(by6[0][3].get("input_depth_maps") if by6 else None))
# back for what follows: fresh copies at the top (the moved ones are held open by the list's frame counts)
shutil.copy(src_clip, src6 / "clipA.mp4")
shutil.copy(src_clip, src6 / "clipB.mp4")

# one row per marked clip, its newest file (user, 2026-12-05: "i only splatted 16 clips but inpainting sees 27" --
# today's splats saved as "<name> (2)" beside last month's): Chapter 6's clipA has an old splat and a new "(2)" one
ip = objs["Inpainting"]
for ch, c in (("Chapter 6 - Six", "clipA"), ("Chapter 7 - Seven", "clipC")):
    lo = film / "SM Splats" / ch / "lowres"
    shutil.copy(src_clip, lo / f"{c}_1408_splatted2.mp4")
old = film / "SM Splats" / "Chapter 6 - Six" / "lowres" / "clipA_1408_splatted2.mp4"
os.utime(old, (time.time() - 3 * 86400, time.time() - 3 * 86400))
shutil.copy(src_clip, film / "SM Splats" / "Chapter 6 - Six" / "lowres" / "clipA_1408_splatted2 (2).mp4")
ip.pickChapter(yellow); pump(0.3)
wait(lambda: len(ip.queue.property("clips") or []) >= 2)
pump(0.5)
_rows = sorted(ip.queue.property("clips") or [])
check("Inpainting on Yellow: one row per marked clip, the newer splat of the two", _rows ==
      ["clipA_1408_splatted2 (2).mp4", "clipC_1408_splatted2.mp4"], str(_rows))
# a finished row plays its result from its own chapter's Output (user, 2026-12-05: "cant play the newly inpainted
# clips" -- the stage's own Output was read, and the moved splat played: "It isn't there any more")
(film / "SM Inpainted" / "Chapter 7 - Seven").mkdir(parents=True, exist_ok=True)
shutil.copy(src_clip, film / "SM Inpainted" / "Chapter 7 - Seven" / "clipC_1920_inpainted_right_eye.mp4")
_rowC = next(p for p in ip.queue._paths if "clipC" in Path(p).name)
_tp = ip.queue.thumbPlay(_rowC)
check("...a finished row plays its result, found in its own chapter's Output", bool(_tp["done"])
      and Path(_tp["result"]).parent.name == "Chapter 7 - Seven" and Path(_tp["result"]).exists(), str(_tp))

# Merging's preview on a colour: the colour's clips from every chapter (user, 2026-12-05: "merging preview wont open any
# other previews other than the first clip" -- its scan read Merging's own folders: "Video: 1 / 1")
(film / "SM Inpainted" / "Chapter 6 - Six").mkdir(parents=True, exist_ok=True)
shutil.copy(src_clip, film / "SM Inpainted" / "Chapter 6 - Six" / "clipA_1920_inpainted_right_eye.mp4")
for _ch, _c in (("Chapter 6 - Six", "clipA"), ("Chapter 7 - Seven", "clipC")):   # their hi-res splats: Merging's mask
    shutil.copy(src_clip, film / "SM Splats" / _ch / "hires" / f"{_c}_1920_splatted2.mp4")
mg.pickChapter(yellow); pump(0.5)
wait(lambda: len(mg.preview.queue.property("clips") or []) >= 2)
_mfound = mg.preview._marker_found(mg.preview._ensure_engine())
_mnames = sorted((Path(str(e.get("inpainted") or e.get("source_video"))).name,
                  Path(str(e.get("inpainted") or e.get("source_video"))).parent.name) for e in (_mfound or []))
check("Merging's preview on Yellow loads the colour's clips, each from its own chapter", _mnames ==
      [("clipA_1920_inpainted_right_eye.mp4", "Chapter 6 - Six"), ("clipC_1920_inpainted_right_eye.mp4", "Chapter 7 - Seven")],
      str(_mnames))
check("...and the engine's own fields back after", mg.preview._ensure_engine().store.values.get("inpainted_folder")
      == mg._map.value("inpainted_folder") or not mg.preview._ensure_engine().store.values.get("inpainted_folder"),
      str(mg.preview._ensure_engine().store.values.get("inpainted_folder")))

# leaving a colour: a chapter again
seven = next(e["num"] for e in sp.property("chapters") if "Seven" in e["name"])
sp.pickChapter(seven); pump(0.3)
wait(lambda: not q.property("markerMode"))
check("...off a colour the preview scans the stage's own fields again", sp.preview._marker_pairs is None)
sp.preview._marker_hooks(_e, _pv)
check("...and its own map handler and sidecar folder again", _e._get_sidecar_base_folder() == "OWN"
      and "_on_map_selection_changed" not in _e.__dict__, str(_e._get_sidecar_base_folder()))
wait(lambda: names(q.property("clips") or []) == ["clipC", "clipD"])
check("a chapter pick leaves the colour", names(q.property("clips") or []) == ["clipC", "clipD"]
      and not q.property("markerMode") and "Chapter 7" in str(sp._map.value("input_source_clips")),
      str(names(q.property("clips") or [])))

# remembered per project: Yellow again, then a switch away and back
sp.pickChapter(yellow); pump(0.5)
other = root / "Other"; (other / "input").mkdir(parents=True)
QMetaObject.invokeMethod(win, "switchProject", Q_ARG("QVariant", other.as_posix())); pump(1.5)
check("another project has no colours", not any(e.get("marker") for e in sp.property("chapters")))
QMetaObject.invokeMethod(win, "switchProject", Q_ARG("QVariant", film.as_posix())); pump(1.5)
check("back: Splatting is on Yellow again", sp.property("chapterNum") == yellow, str(sp.property("chapterNum")))

# Settings > Projects: the import row, and its look at Resolve (Resolve "closed" here: never the user's own)
M.resolve_running = lambda: False
dlg = next(o for o in win.findChildren(QObject) if o.objectName() == "settingsDialog")
dlg.open(); pump(2.0)
row = [c for c in walk(win.contentItem()) if c.objectName() == "resolveMarkersRow"]
row = row or [c for c in walk(dlg.property("contentItem")) if c.objectName() == "resolveMarkersRow"]
check("Settings has Import Markers from DaVinci Resolve", bool(row) and
      row[0].property("text") == "Import Markers from DaVinci Resolve", str(len(row)))
check("...and says Resolve isn't open", bool(row) and row[0].property("detail") == "DaVinci Resolve isn't open.",
      str(row[0].property("detail") if row else None))
# Remove Markers in DaVinci Resolve (user, 2026-12-10): a button per colour Resolve has, asked first -- Resolve a
# stand-in here: the look set by hand, remove_color recorded, never the user's own timeline
def in_dlg(name):
    found = [c for c in walk(win.contentItem()) if c.objectName() == name]
    return found or [c for c in walk(dlg.property("contentItem")) if c.objectName() == name]
for _i in range(20):                          # the page holding Projects (its place depends on the stages)
    dlg.setProperty("current", _i); pump(0.3)
    row = [r for r in in_dlg("resolveMarkersRow") if r.isVisible()]
    if row:
        break
_secrow = row[0].parentItem() if row else None
rrow = [r for r in in_dlg("resolveRemoveRow") if _secrow is not None and r.parentItem() == _secrow] or in_dlg("resolveRemoveRow")
check("Settings' Projects page is shown", bool(row) and row[0].isVisible())
check("Remove Markers: no row while Resolve isn't open", bool(rrow) and not rrow[0].isVisible())
shell.markers._probe = {"state": "ready", "timeline": "Timeline 1", "loose": {"Yellow": 3, "Red": 1}}
shell.markers.changed.emit(); pump(0.5)
btns = {str(c.objectName()): c for c in in_dlg("resolveRemove_Yellow") + in_dlg("resolveRemove_Red") if c.isVisible()}
check("...with it open, a button per colour it has", rrow[0].isVisible() and set(btns) == {"resolveRemove_Yellow", "resolveRemove_Red"}
      and btns["resolveRemove_Yellow"].property("text") == "Yellow · 3", str({k: v.property("text") for k, v in btns.items()}))
removed = []
_real_remove = M.remove_color
M.remove_color = lambda color, store, **k: removed.append(color) or {"removed": 0, "clips": 0, "timeline": "Timeline 1"}
QMetaObject.invokeMethod(btns["resolveRemove_Yellow"], "clicked"); pump(0.6)
pr = next(o for o in win.findChildren(QObject) if o.objectName() == "prompt")
check("...a click asks first, naming the colour and the backup", pr.property("opened") is True
      and "Yellow" in str(pr.property("title")) and M.BACKUP_DIR in str(pr.property("message")),
      f"{pr.property('title')} | {pr.property('message')}")
QMetaObject.invokeMethod(pr, "finish", Q_ARG("QVariant", 0)); pump(0.6)
check("...Cancel removes nothing", removed == [], str(removed))
QMetaObject.invokeMethod(btns["resolveRemove_Yellow"], "clicked"); pump(0.6)
QMetaObject.invokeMethod(pr, "finish", Q_ARG("QVariant", 1)); pump(1.5)
check("...Remove takes that colour off", removed == ["Yellow"], str(removed))
M.remove_color = _real_remove
dlg.close(); pump(0.5)
# ...and in the project popup, for a project's own setup
pp = next(o for o in win.findChildren(QObject) if o.objectName() == "projectPicker")
pp.open(); pump(1.0)
btn = [c for c in walk(pp.property("contentItem")) if c.objectName() == "projectImportMarkers"]
check("the project popup has Import Markers from DaVinci Resolve…", bool(btn) and btn[0].isVisible()
      and "Import Markers" in str(btn[0].property("text")), str(len(btn)))
pp.close(); pump(0.5)

# a project without chapters: its clips in Whole project, worked on in place
flat = root / "LaCasa"
for d in ("input", "depth", "splat/hires", "splat/lowres", "inpaint", "merged"):
    (flat / d).mkdir(parents=True)
for c in ("casaA", "casaB"):
    shutil.copy(src_clip, flat / "input" / f"{c}.mp4")
    shutil.copy(src_clip, flat / "depth" / f"{c}_depth.mp4")
tl_flat = {"project": "P", "timeline": "Casa", "clips": [
    {"path": str(flat / "merged" / "casaA_1920_merged_full_sbs_L.mov"), "markers": [{"frame": 1, "color": "Green"}]}]}
M.save(str(flat), tl_flat, M.sets(str(flat), tl_flat))
QMetaObject.invokeMethod(win, "switchProject", Q_ARG("QVariant", flat.as_posix())); pump(1.5)
green = next((e["num"] for e in sp.property("chapters") if e.get("marker") == "Green"), None)
check("a flat project lists its colour", green is not None, str([e["name"] for e in sp.property("chapters")]))
if green is not None:
    sp.pickChapter(green); pump(0.3)
    wait(lambda: names(q.property("clips") or []) == ["casaA"])
    check("...and lists just the marked clip", names(q.property("clips") or []) == ["casaA"],
          str(names(q.property("clips") or [])))

# no project at all, the user's own folders: the clips matched by name in the folders the stage has
shell.setProperty("projectFolder", ""); pump(1.0)
tl_own = {"project": "P", "timeline": "Own", "clips": [
    {"path": str(tmp / "my renders" / "clipB_1920_merged_full_sbs_L.mov"), "markers": [{"frame": 0, "color": "Red"}]}]}
M.save(str(ss.CONFIG_DIR), tl_own, M.sets("", tl_own))
shell.markers.reload(); pump(0.5)
sp.pickChapter(-1); pump(0.3)
sp._set("input_source_clips", (film / "SM Source Clips" / "Chapter 6 - Six").as_posix())
sp._set("input_depth_maps", (film / "SM DepthMaps" / "Chapter 6 - Six").as_posix()); pump(0.5)
red = next((e["num"] for e in sp.property("chapters") if e.get("marker") == "Red"), None)
check("no project: the colour is listed", red is not None and shell.markers.property("any"),
      str([e["name"] for e in sp.property("chapters")]))
check("...and the stage's chapter list shows", picker_of(sp) is not None and picker_of(sp).isVisible())
if red is not None:
    sp.pickChapter(red); pump(0.3)
    wait(lambda: names(q.property("clips") or []) == ["clipB"])
    check("...the clip found by name in the stage's folders", names(q.property("clips") or []) == ["clipB"],
          str(names(q.property("clips") or [])))
    calls.clear()
    sp.startOnly = fake_only
    sp.start(); pump(0.4)
    answer_redo("Start on a colour asks once first: Redo ...?")
    check("...Start runs it with the folders as they are", len(calls) == 1 and calls[0][0] == ["clipB"]
          and "Chapter 6" in str(calls[0][1]), str(calls))
    del sp.startOnly

check("no QML warnings", not warns, str(warns[:3]))
h1 = hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None
check("last_jobs.json unchanged", h0 == h1)
print("FAILED:" if fails else "ALL OK", fails if fails else "", flush=True)
_fixtures.exit_now(1 if fails else 0)
