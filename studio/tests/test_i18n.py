"""Studio's languages (studio/i18n.py): lookup, blanks, plurals, and each language file against the source."""

import json
import re
import unittest

import studio.tests  # noqa: F401  (Studio's data goes to a temp folder, before any project import)
from studio import i18n
from studio.tools import i18n_extract, i18n_mark


class LookupTest(unittest.TestCase):
    def setUp(self):
        self.c = i18n.Catalogue("ru", {
            "Start": "Старт",
            "Depth maps": "Карты глубины",
            "{1} clips finished": "{1|Готов|Готовы|Готово} {1} {1|клип|клипа|клипов}",
            "{1} of {2}": "{1} из {2}",
            "{1} is running; wait for {2}.": "Подождите {2}: работает «{1}».",
            "Done.": "Готово.",
            "Nothing was changed.": "Ничего не изменено.",
        })

    def test_exact_case_and_spaces(self):
        self.assertEqual(self.c.text("Start"), "Старт")
        self.assertEqual(self.c.text(" Start\n"), " Старт\n")
        self.assertEqual(self.c.text("DEPTH MAPS"), "КАРТЫ ГЛУБИНЫ")

    def test_plurals(self):
        for n, want in ((1, "Готов 1 клип"), (3, "Готовы 3 клипа"), (11, "Готово 11 клипов"), (21, "Готов 21 клип"),
                        (112, "Готово 112 клипов"), (0, "Готово 0 клипов")):
            self.assertEqual(self.c.text(f"{n} clips finished"), want)

    def test_blanks_move_and_are_translated(self):
        self.assertEqual(self.c.text("Depth maps is running; wait for shot_01.mp4."),
                         "Подождите shot_01.mp4: работает «Карты глубины».")

    def test_a_short_template_leaves_names_alone(self):
        self.assertEqual(self.c.text("3 of 12"), "3 из 12")
        self.assertEqual(self.c.text("Lord of Rings"), "Lord of Rings")

    def test_joined_sentences(self):
        self.assertEqual(self.c.text("Done. Nothing was changed."), "Готово. Ничего не изменено.")
        self.assertEqual(self.c.text("Start  ·  3 of 4\nDone."), "Старт  ·  3 из 4\nГотово.")

    def test_unknown_text_and_paths_stay(self):
        for s in ("", "42 %", "Q:/Movies/Start/clip 1.mp4", "Something new"):
            self.assertEqual(self.c.text(s), s)

    def test_a_name_heading_a_line(self):
        self.assertEqual(self.c.text("Done.\n\nDepth maps:\n  C:/b"), "Готово.\n\nКарты глубины:\n  C:/b")

    def test_two_plural_forms(self):
        c = i18n.Catalogue("it", {"{1} frames": "{1} {1|fotogramma|fotogrammi}"})
        self.assertEqual([c.text(f"{n} frames") for n in (0, 1, 2, 21)],
                         ["0 fotogrammi", "1 fotogramma", "2 fotogrammi", "21 fotogrammi"])

    def test_english_looks_nothing_up(self):
        i18n.set_language("en")
        self.assertEqual(i18n.tr("Start"), "Start")


class ConsoleTest(unittest.TestCase):
    """The console window's lines: translated as drawn, English everywhere else."""

    def setUp(self):
        i18n.set_language("ru")
        self.addCleanup(i18n.set_language, "en")

    def test_a_line_is_translated_and_its_names_stay(self):
        self.assertEqual(i18n.log("Moved D:/a/Web 01.mp4 to D:/a/finished"), "D:/a/Web 01.mp4 перемещён в D:/a/finished")

    def test_the_pages_do_not_know_the_console_lines(self):
        self.assertEqual(i18n.tr("No scenes were detected."), "No scenes were detected.")

    def test_a_traceback_stays(self):
        trace = 'Traceback (most recent call last):\n  File "x.py", line 1\nValueError: Stop'
        self.assertEqual(i18n.log("Preview load failed\n" + trace), "Не удалось загрузить просмотр\n" + trace)

    def test_copying_gives_english(self):
        from PySide6.QtCore import QCoreApplication
        from studio.log_model import LogModel
        app = QCoreApplication.instance() or QCoreApplication([])
        m = LogModel()
        m.post("Moved clip_a.mp4 to finished", 20, True)
        app.processEvents()
        prefix = m.data(m.index(0), m.PrefixRole)
        drawn = prefix + i18n.log("Moved clip_a.mp4 to finished")
        english = prefix + "Moved clip_a.mp4 to finished"
        self.assertEqual(m.textRange(0, 0, 0, len(drawn)), english)
        at = drawn.index("clip_a.mp4")
        self.assertEqual(m.textRange(0, at, 0, at + 10), "clip_a.mp4")
        at = drawn.index("перемещён")
        self.assertEqual(m.textRange(0, at, 0, at + 4), english)
        self.assertEqual(m.allText(), english)

    def test_the_log_file_is_the_same_in_every_language(self):
        import io
        from studio.log_model import StreamTee
        class Hub:
            def post(self, *a, **k): pass
            def __getattr__(self, n): return lambda *a, **k: None
        for code in i18n.LANGUAGES:
            i18n.set_language(code)
            out = io.StringIO()
            StreamTee(Hub(), out).write("No scenes were detected.\n")
            self.assertEqual(out.getvalue(), "No scenes were detected.\n")


class SourceTest(unittest.TestCase):
    def test_every_drawn_text_is_marked(self):
        files = {p: p.read_text(encoding="utf-8") for p in i18n_mark.QML.glob("**/*.qml")}
        base = i18n_mark.bases({p: i18n_mark.blank(t) for p, t in files.items()})
        self.assertEqual([p.name for p, t in files.items() if i18n_mark.mark(t, base)[1]], [],
                         "run studio/tools/i18n_mark.py")

    def test_collector_reads_sums_and_choices(self):
        js = i18n_extract.Js('text: "a " + n + (n === 1 ? " clip" : " clips") + ` x`')
        self.assertEqual(js.texts()[:2], ["a {1} clip{2}", "a {1} clips{2}"])
        py = i18n_extract.Py("f\"{n} clip{'s' if n != 1 else ''} left\"")
        self.assertEqual(sorted(py.texts()), ["{1} clip left", "{1} clips left"])


class LanguageFilesTest(unittest.TestCase):
    def test_every_language_has_every_text(self):
        keys = {code: {en for path in (i18n.LANGUAGES_DIR / code).glob("*.json")
                       for en in json.loads(path.read_text(encoding="utf-8"))} for code in i18n.LANGUAGES if code != "en"}
        everything = set().union(*keys.values())
        for code, have in keys.items():
            self.assertEqual(sorted(everything - have), [], code)

    def test_every_language_has_every_console_line(self):
        from studio.tools import i18n_extract
        wanted = set(i18n_extract.collect_console())
        for code in i18n.LANGUAGES:
            if code != "en":
                self.assertEqual(sorted(wanted - set(i18n_extract.translated(code)))[:5], [], code)

    def test_blanks_match(self):
        for code in i18n.LANGUAGES:
            for path in (i18n.LANGUAGES_DIR / code).glob("*.json"):
                for en, out in json.loads(path.read_text(encoding="utf-8")).items():
                    want = set(re.findall(r"\{(\d)\}", en))
                    got = set(re.findall(r"\{(\d)[}|]", out))
                    # a plural may swallow its number ("{1|...}"), and " (s)"-like blanks may go; none may be invented
                    self.assertLessEqual(got, want, f"{path.name}: {en!r}")
                    self.assertEqual(set(re.findall(r"\{(\d)\}", out)) | got, want, f"{path.name}: {en!r}")
                    self.assertNotRegex(re.sub(r"\{\d(\|[^{}]*)?\}", "", out), r"\{\d", path.name)


if __name__ == "__main__":
    unittest.main()
