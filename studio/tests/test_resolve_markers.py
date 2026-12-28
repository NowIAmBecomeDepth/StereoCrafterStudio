"""Clip markers from DaVinci Resolve, by colour (core.resolve.markers; user, 2026-12-05): a marked clip's file
is placed in its project chapter by folder and named by its clip stem, whatever stage the file is from."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

import studio.tests  # noqa: E402,F401  -- the settings and the job record go to a temp folder, before the project loads
from core.resolve import markers as M


class ClipStemTest(unittest.TestCase):
    def test_every_stage_file_is_the_same_clip(self):
        for name in ("ThinkHero00109059_1920_merged_full_sbs_L.mov", "ThinkHero00109059_1920_merged_full_sbs_R.mov",
                     "ThinkHero00109059_1920_merged_half_sbsx.mp4", "ThinkHero00109059_1920_splatted2.mov",
                     "ThinkHero00109059_1408_splatted2.mp4", "ThinkHero00109059_depth.mp4",
                     "ThinkHero00109059_1920_inpainted_right_eye.mp4", "ThinkHero00109059_1184_inpainted_right_eye.v2.mp4",
                     "ThinkHero00109059_1920_inpainting_results_right_eye.mp4", "ThinkHero00109059.mp4"):
            self.assertEqual(M.clip_stem(name), "thinkhero00109059", name)

    def test_digits_in_the_name_stay(self):
        self.assertEqual(M.clip_stem("powers2_00037935_1920_merged_full_sbs_L.mov"), "powers2_00037935")
        self.assertEqual(M.clip_stem("Peter's New Job00088089_1920_splatted2.mov"), "peter's new job00088089")
        self.assertEqual(M.clip_stem("Mr. Smith00012_depth.mp4"), "mr. smith00012")


class SetsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="resmarks_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.project = self.tmp / "Movie"
        for d in ("SM Source Clips/Chapter 3 - Bite", "SM Splats/Chapter 3 - Bite/hires/finished",
                  "SM Converted LR Clips/Chapter 26 - Hero/edge_fill_originals", "SM Converted LR Clips/Chapter 3 - Bite",
                  "SM DepthMaps/Chapter 3 - Bite", "SM Inpainted/Chapter 3 - Bite"):
            (self.project / d).mkdir(parents=True, exist_ok=True)

    def p(self, rel):
        return str(self.project / rel).replace("/", "\\")              # Resolve gives Windows paths

    def mark(self, color, frame, name="", note=""):
        return {"frame": frame, "color": color, "name": name, "note": note}

    def test_placed_by_folder_and_stem(self):
        lr = "SM Converted LR Clips/Chapter 26 - Hero/ThinkHero00109059_1920_merged_full_sbs_"
        timeline = {"project": "P", "timeline": "Timeline 1", "clips": [
            {"path": self.p(lr + "L.mov"), "markers": [self.mark("Yellow", 10, "edge", "left strip")]},
            {"path": self.p(lr + "R.mov"), "markers": [self.mark("Yellow", 4), self.mark("Red", 7)]},
            {"path": self.p("SM Splats/Chapter 3 - Bite/hires/finished/bite00014313_1920_splatted2.mov"),
             "markers": [self.mark("Yellow", 0)]},
            {"path": self.p("SM Converted LR Clips/Chapter 26 - Hero/edge_fill_originals/"
                            "ThinkHero00109567_1920_merged_full_sbs_R.mov"), "markers": [self.mark("Cream", 2)]},
            {"path": str(self.tmp / "elsewhere" / "x_1920_merged_full_sbs_L.mov"), "markers": [self.mark("Yellow", 1)]},
            {"path": self.p("SM Converted LR Clips/stray_1920_merged_full_sbs_L.mov"), "markers": [self.mark("Yellow", 1)]},
        ]}
        got = M.sets(str(self.project), timeline)
        self.assertEqual(list(got["colors"]), ["Yellow", "Red", "Cream"])           # Resolve's own colour order
        yellow = got["colors"]["Yellow"]
        self.assertEqual([(e["chapter"], e["stem"]) for e in yellow], [(3, "bite00014313"), (26, "thinkhero00109059")])
        hero = yellow[1]
        self.assertEqual(hero["frames"], [4, 10])                                  # L and R: one clip, every frame
        self.assertEqual(hero["notes"], ["edge left strip"])
        self.assertEqual(hero["unit"], "")
        self.assertEqual(hero["chapter_name"], "Chapter 26 - Hero")
        self.assertEqual(got["colors"]["Cream"][0]["stem"], "thinkhero00109567")    # an original set aside still counts
        self.assertEqual(len(got["outside"]["Yellow"]), 2)                         # not this project / no chapter

    def test_kept_and_read_back(self):
        timeline = {"project": "P", "timeline": "Timeline 1", "clips": [
            {"path": self.p("SM DepthMaps/Chapter 3 - Bite/bite00014313_depth.mp4"), "markers": [self.mark("Blue", 5)]}]}
        placed = M.sets(str(self.project), timeline)
        path = M.save(str(self.project), timeline, placed)
        self.assertTrue(os.path.isfile(path))
        back = M.load(str(self.project))
        self.assertEqual(back["timeline"], "Timeline 1")
        self.assertEqual(back["colors"]["Blue"][0]["stem"], "bite00014313")
        self.assertEqual(M.load(str(self.tmp / "nothing")), {})

    def test_a_flat_project_places_in_whole_project(self):
        flat = self.tmp / "LaCasa"
        for d in ("input", "depth", "splat/hires", "inpaint", "merged"):
            (flat / d).mkdir(parents=True)
        from core.ui import chapters
        timeline = {"project": "P", "timeline": "T", "clips": [
            {"path": str(flat / "merged" / "casa00012_1920_merged_full_sbs_L.mov"), "markers": [self.mark("Green", 3)]}]}
        got = M.sets(str(flat), timeline)
        self.assertEqual([(e["chapter"], e["stem"]) for e in got["colors"]["Green"]], [(chapters.WHOLE, "casa00012")])
        self.assertEqual(got["outside"], {})

    def test_every_marked_clip_is_kept_by_name_too(self):
        timeline = {"project": "P", "timeline": "T", "clips": [
            {"path": self.p("SM DepthMaps/Chapter 3 - Bite/bite00014313_depth.mp4"), "markers": [self.mark("Blue", 5)]},
            {"path": str(self.tmp / "my own" / "Shot_7_1920_merged_full_sbs_L.mov"), "markers": [self.mark("Blue", 1)]},
            {"path": str(self.tmp / "my own" / "Shot_7_1920_merged_full_sbs_R.mov"), "markers": [self.mark("Blue", 1)]}]}
        got = M.sets(str(self.project), timeline)
        self.assertEqual(got["loose"]["Blue"], ["bite00014313", "shot_7"])
        none = M.sets("", timeline)                       # no project open: nothing placed, every clip by name
        self.assertEqual(none["colors"], {})
        self.assertEqual(none["loose"]["Blue"], ["bite00014313", "shot_7"])

    def test_probe_without_resolve_running(self):
        import unittest.mock as mock
        with mock.patch.object(M, "resolve_running", return_value=False):
            self.assertEqual(M.probe(str(self.project)), {"running": False})

    def test_no_resolve_is_an_error_not_a_crash(self):
        got = M.import_markers(str(self.project), lib=str(self.tmp / "missing.dll"))
        self.assertIn("installed", got["error"])
        self.assertFalse((self.project / M.MARKERS_FILE).exists())


class _FakeItem:
    def __init__(self, name, path, marks, log):
        self.name, self.path, self.marks, self.log = name, path, dict(marks), log

    def GetMarkers(self):
        return dict(self.marks)

    def GetName(self):
        return self.name

    def GetStart(self):
        return 100

    def GetMediaPoolItem(self):
        item = self

        class _Mp:
            def GetClipProperty(self, key):
                return item.path
        return _Mp()

    def DeleteMarkersByColor(self, color):
        self.log.append(("delete", self.name, color))
        self.marks = {k: v for k, v in self.marks.items() if v["color"] != color}
        return True


class RemoveColorTest(unittest.TestCase):
    """Remove Markers (user, 2026-12-10): a colour's clip markers off the open timeline, each kept first in a backup;
    nothing deleted without it. The child script run against a stand-in Resolve."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="resremove_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.log = []
        y = {"color": "Yellow", "name": "edge", "note": "left strip", "duration": 1, "customData": ""}
        b = {"color": "Blue", "name": "", "note": "", "duration": 1, "customData": ""}
        self.items = [_FakeItem("a_1920_merged_full_sbs_L.mov", "X:\\a_L.mov", {10.0: y, 3.0: b}, self.log),
                      _FakeItem("b_1920_merged_full_sbs_L.mov", "X:\\b_L.mov", {0.0: dict(y, name="")}, self.log),
                      _FakeItem("c_1920_merged_full_sbs_L.mov", "X:\\c_L.mov", {5.0: b}, self.log)]

    def run_child(self, color, backup):
        import contextlib, importlib.machinery, io, json, sys
        import unittest.mock as mock
        items = self.items

        class _Tl:
            def GetTrackCount(self, kind):
                return 1

            def GetItemListInTrack(self, kind, t):
                return items

            def GetName(self):
                return "Timeline 1"

        class _Proj:
            def GetCurrentTimeline(self):
                return _Tl()

            def GetName(self):
                return "Movie"

        class _Resolve:
            def GetProjectManager(self):
                class _Pm:
                    def GetCurrentProject(self):
                        return _Proj()
                return _Pm()

        class _Mod:
            @staticmethod
            def scriptapp(name):
                return _Resolve()

        class _Loader:
            def __init__(self, *a):
                pass

            def exec_module(self, mod):
                pass
        buf = io.StringIO()
        with mock.patch.object(importlib.machinery, "ExtensionFileLoader", _Loader), \
                mock.patch("importlib.util.module_from_spec", lambda spec: _Mod()), \
                mock.patch("importlib.util.spec_from_loader", lambda *a: None), \
                mock.patch.object(sys, "argv", ["x", "lib.dll", color, str(backup)]), contextlib.redirect_stdout(buf):
            with self.assertRaises(SystemExit):
                exec(M._REMOVER, {"__name__": "__main__"})
        return json.loads(buf.getvalue())

    def test_the_colour_comes_off_after_its_backup(self):
        import json
        backup = self.tmp / "store" / M.BACKUP_DIR / "Yellow.json"
        got = self.run_child("Yellow", backup)
        self.assertEqual((got["removed"], got["clips"], got["left"]), (2, 2, 0))
        self.assertEqual([e[1][0] for e in self.log], ["a", "b"], "only the clips with a Yellow marker")
        self.assertEqual([m["color"] for it in self.items for m in it.marks.values()], ["Blue", "Blue"], "Blue stays")
        kept = json.loads(backup.read_text(encoding="utf-8"))
        self.assertEqual(kept["color"], "Yellow")
        self.assertEqual([(c["name"][0], [(m["frame"], m["name"], m["note"]) for m in c["markers"]]) for c in kept["clips"]],
                         [("a", [(10, "edge", "left strip")]), ("b", [(0, "", "left strip")])],
                         "every marker kept, to put back")

    def test_no_backup_no_removal(self):
        blocker = self.tmp / "file"
        blocker.write_text("x")
        got = self.run_child("Yellow", blocker / "sub" / "Yellow.json")      # a file where its folder would go
        self.assertEqual(got.get("error"), "backup")
        self.assertEqual(self.log, [], "nothing deleted")
        self.assertIn("none were removed", M.error_text(got))

    def test_a_colour_with_no_markers_writes_nothing(self):
        backup = self.tmp / "store" / M.BACKUP_DIR / "Red.json"
        got = self.run_child("Red", backup)
        self.assertEqual((got["removed"], got["clips"]), (0, 0))
        self.assertFalse(backup.exists())

    def test_not_a_resolve_colour_or_no_resolve(self):
        self.assertIn("Not one of", M.remove_color("Teal", str(self.tmp))["error"])
        self.assertIn("installed", M.remove_color("Yellow", str(self.tmp), lib=str(self.tmp / "missing.dll"))["error"])
        self.assertFalse((self.tmp / M.BACKUP_DIR).exists())


class RemoveFromStudioTest(unittest.TestCase):
    """Settings' Remove Markers: asked first, removed, the import made again, said in a toast."""

    def test_removed_reimported_and_said(self):
        import unittest.mock as mock
        from PySide6.QtCore import QCoreApplication, QObject
        from studio import marker_sets as MS
        app = QCoreApplication.instance() or QCoreApplication([])
        tmp = Path(tempfile.mkdtemp(prefix="resremove2_"))
        self.addCleanup(shutil.rmtree, tmp, True)

        class _Shell(QObject):
            projectFolder = str(tmp)
        ms = MS.MarkerSets(_Shell())
        ms._project = str(tmp)
        ms._probe = {"state": "ready", "timeline": "Timeline 1", "loose": {"Yellow": 11, "Blue": 1, "Teal": 2}}
        self.assertEqual(ms._removable(), [{"color": "Blue", "count": 1}, {"color": "Yellow", "count": 11}])
        said, calls = [], []
        ms.imported.connect(lambda k, t, x: said.append((k, t, x)))
        out = {"removed": 11, "clips": 11, "left": 0, "timeline": "Timeline 1", "backup": "B.json"}
        with mock.patch.object(M, "remove_color", lambda c, store: calls.append(("remove", c, store)) or dict(out)), \
                mock.patch.object(M, "import_markers", lambda p, s: calls.append(("import", p, s)) or {}), \
                mock.patch.object(MS.MarkerSets, "probe", lambda self: None):
            ms.askToRemove("Yellow")                  # no window to ask: it goes ahead
            for _ in range(200):
                app.processEvents()
                if said:
                    break
                import time
                time.sleep(0.02)
        self.assertEqual(calls, [("remove", "Yellow", str(tmp)), ("import", str(tmp), str(tmp))])
        self.assertEqual(said[0][:2], ("success", "Markers removed"))
        self.assertIn("11 Yellow markers removed from 11 clips", said[0][2])
        self.assertEqual(ms.removing, "")


if __name__ == "__main__":
    unittest.main()
