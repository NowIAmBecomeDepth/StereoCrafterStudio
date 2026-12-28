"""The manual in Studio's languages (docs/manual/translate.py): every text translated, every blank kept,
the generated pages up to date with the English ones, and F1 opening the right one.

    python -m unittest studio.tests.test_manual_languages
"""
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MANUAL = REPO / "docs" / "manual"
sys.path.insert(0, str(MANUAL))
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data

import translate  # noqa: E402

from studio.i18n import LANGUAGES  # noqa: E402

BLANK = re.compile(r"\{(\d+)[:}]")
TAG = re.compile(r"</?[a-z]+\d*>")


class ManualLanguages(unittest.TestCase):
    def test_every_studio_language_has_a_manual(self):
        self.assertEqual(set(LANGUAGES) - {"en"}, set(translate.LANGUAGES))

    def test_translated_and_up_to_date(self):
        """A changed English page needs its new texts translated and `python docs/manual/translate.py` run."""
        for code in translate.LANGUAGES:
            told = translate.Translator(code)
            for name in translate.PAGES:
                made = told.page((MANUAL / name).read_text(encoding="utf-8"))
                self.assertEqual(made, (MANUAL / code / name).read_text(encoding="utf-8"),
                                 f"{code}/{name} is out of date: run docs/manual/translate.py")
            self.assertEqual([], told.missing, code)
            self.assertEqual([], sorted(told.names.missing), code)

    def test_blanks_and_tags_kept(self):
        for code in translate.LANGUAGES:
            for key, text in translate.Translator(code).texts.items():
                self.assertEqual(sorted(BLANK.findall(key)), sorted(BLANK.findall(text)), (code, key))
                self.assertEqual(sorted(TAG.findall(key)), sorted(TAG.findall(text)), (code, key))

    def test_links_and_pictures_exist(self):
        ids = {}
        for code in translate.LANGUAGES:
            for name in translate.PAGES:
                ids[code, name] = set(re.findall(r'\bid="([^"]+)"', (MANUAL / code / name).read_text(encoding="utf-8")))
            for name in translate.PAGES:
                page = (MANUAL / code / name).read_text(encoding="utf-8")
                for ref in re.findall(r'\b(?:href|src)="([^"]+)"', page):
                    if re.match(r"https?:|mailto:|data:", ref):
                        continue
                    file, _, section = ref.partition("#")
                    self.assertTrue(not file or (MANUAL / code / file).exists(), (code, name, ref))
                    if section and (not file or file in translate.PAGES):
                        self.assertIn(section, ids[code, file or name], (code, name, ref))


class OpenManual(unittest.TestCase):
    def opened(self, language, where):
        from unittest import mock
        from studio import shell
        with mock.patch.object(shell.QDesktopServices, "openUrl", return_value=True) as go:
            class Fake:
                pass
            fake = Fake()
            fake.language = language
            self.assertTrue(shell.StudioShell.openManual(fake, where))
        return go.call_args[0][0].toLocalFile().replace("\\", "/")

    def test_the_page_in_studios_language(self):
        self.assertTrue(self.opened("ru", "part2.html").endswith("docs/manual/ru/part2.html"))
        self.assertTrue(self.opened("es", "").endswith("docs/manual/es/index.html"))
        self.assertTrue(self.opened("en", "part2.html").endswith("docs/manual/part2.html"))

    def test_english_when_the_language_has_no_page(self):
        self.assertTrue(self.opened("xx", "part2.html").endswith("docs/manual/part2.html"))


if __name__ == "__main__":
    unittest.main()
