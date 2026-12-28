"""What Studio keeps about a movie (studio/autoconvert/library.py; user, 2026-11-16): the name it searches,
Wikipedia's film page picked (a stand-in answers: no test reaches the internet), the movie file's own cover
art (a real FFmpeg round trip on a fixture clip) and Studio's own copy of a poster that outlives its original."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio.autoconvert import library as L  # noqa: E402

FIXTURES = REPO / "studio" / "tests" / "checks"
sys.path.insert(0, str(FIXTURES))


def wiki(pages, summaries):
    """A stand-in for Wikipedia: the search's pages, then each page's summary by key."""
    asked = []

    def get(url):
        asked.append(url)
        if "/search/page" in url:
            return {"pages": pages}
        key = url.rsplit("/", 1)[-1]
        from urllib.parse import unquote
        return summaries.get(unquote(key), {})
    return get, asked


class NameTest(unittest.TestCase):
    def test_release_names_cleaned(self):
        self.assertEqual(L.search_name("Spy.Kids.2001.1080p.BluRay.x264-GRP"), {"name": "Spy Kids", "year": "2001"})
        self.assertEqual(L.search_name("Tears of Steel (2012) [Director's Cut]"), {"name": "Tears of Steel", "year": "2012"})
        self.assertEqual(L.search_name("1917"), {"name": "1917", "year": ""})                  # a year that IS the title
        self.assertEqual(L.search_name("whatever", "Step Up 3D"), {"name": "Step Up 3D", "year": ""})   # the tag wins


class LookUpTest(unittest.TestCase):
    def setUp(self):
        self._off = os.environ.pop("STEREOCRAFTER_OFFLINE", None)
        self.addCleanup(lambda: os.environ.__setitem__("STEREOCRAFTER_OFFLINE", self._off) if self._off is not None else None)

    def test_the_film_page_not_a_namesake(self):
        get, asked = wiki(
            [{"key": "Spy_Kids_(album)", "title": "Spy Kids (album)", "description": "2001 soundtrack album"},
             {"key": "Spy_Kids", "title": "Spy Kids", "description": "2001 film by Robert Rodriguez"}],
            {"Spy_Kids": {"title": "Spy Kids", "description": "2001 film by Robert Rodriguez",
                          "extract": "Spy Kids is a 2001 spy comedy film. It stars two children. " + "More words. " * 40,
                          "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Spy_Kids"}}}})
        got = L.look_up("Spy Kids", "2001", get_json=get)
        self.assertEqual((got["title"], got["year"], got["url"]), ("Spy Kids", "2001", "https://en.wikipedia.org/wiki/Spy_Kids"))
        self.assertTrue(got["description"].startswith("Spy Kids is a 2001 spy comedy film."))
        self.assertLessEqual(len(got["description"]), L.DESCRIPTION_CHARS)
        self.assertIn("Spy%20Kids%202001%20film", asked[0])

    def test_the_film_itself_before_its_sequel(self):
        get, _ = wiki([{"key": "Spy_Kids_2", "title": "Spy Kids 2: The Island of Lost Dreams", "description": "2002 film"},
                       {"key": "Spy_Kids", "title": "Spy Kids", "description": "2001 film by Robert Rodriguez"}],
                      {"Spy_Kids": {"title": "Spy Kids", "description": "2001 film", "extract": "Spy Kids is a 2001 film."},
                       "Spy_Kids_2": {"title": "Spy Kids 2: The Island of Lost Dreams", "extract": "A 2002 film."}})
        self.assertEqual(L.look_up("Spy Kids", "", get_json=get)["title"], "Spy Kids")
        self.assertEqual(L.look_up("Spy Kids 2", "", get_json=get)["title"], "Spy Kids 2: The Island of Lost Dreams")

    def test_a_number_title_gets_its_real_year(self):
        get, _ = wiki([{"key": "1917_(2019_film)", "title": "1917 (2019 film)", "description": "British war film"}],
                      {"1917_(2019_film)": {"title": "1917 (2019 film)", "extract": "1917 is a 2019 British war film."}})
        got = L.look_up("1917", "", get_json=get)
        self.assertEqual((got["title"], got["year"]), ("1917", "2019"))

    def test_none_rather_than_a_wrong_film(self):
        get, _ = wiki([{"key": "Other", "title": "Other Movie", "description": "1999 film"},
                       {"key": "Spy_Kids_2", "title": "Spy Kids 2", "description": "2002 film"}], {})
        self.assertIsNone(L.look_up("Spy Kids", "2001", get_json=get))      # the year doesn't match: none
        self.assertIsNone(L.look_up("Missing Film", "", get_json=get))       # no page of that name: none

    def test_offline_asks_nothing(self):
        os.environ["STEREOCRAFTER_OFFLINE"] = "1"
        get, asked = wiki([], {})
        self.assertIsNone(L.look_up("Spy Kids", "2001", get_json=get))
        self.assertEqual(asked, [])


class PosterTest(unittest.TestCase):
    def setUp(self):
        import _fixtures
        self.tmp = Path(tempfile.mkdtemp(prefix="ac-lib-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        clips = _fixtures.copy("small", self.tmp / "fx")
        self.clip = sorted((clips / "src").glob("*.mp4"))[0]

    def picture(self, name, color="#3366aa", size=(400, 600)):
        from PySide6.QtGui import QColor, QImage
        im = QImage(size[0], size[1], QImage.Format.Format_RGB32)
        im.fill(QColor(color))
        p = self.tmp / name
        im.save(str(p))
        return p

    def test_cover_art_inside_the_file_becomes_studios_copy(self):
        cover = self.picture("cover.png")
        movie = self.tmp / "With Cover.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(self.clip), "-i", str(cover), "-map", "0", "-map", "1",
                        "-c", "copy", "-disposition:v:1", "attached_pic", str(movie)], check=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        streams = L.file_poster_streams(str(movie))
        self.assertEqual([s["kind"] for s in streams], ["attached_pic"])
        raw = L.extract_file_poster(str(movie), self.tmp / "out")
        self.assertTrue(raw and os.path.getsize(raw) > 0, raw)
        kept = L.keep_poster(str(movie), raw, "file")
        self.assertTrue(kept and Path(kept).is_file())
        import studio.settings_store as ss
        self.assertIn(Path(ss.CONFIG_DIR).resolve(), Path(kept).resolve().parents)    # in Studio, not beside the movie
        self.assertEqual(L.load(str(movie))["poster_from"], "file")
        self.assertEqual(L.extract_file_poster(str(self.clip), self.tmp / "none"), "")     # no cover art: ""

    def test_ffmpeg_stopped_once_the_picture_is_whole(self):
        """FFmpeg writes an attached picture at once and then reads on through the whole movie (90 s on an 89 GB
        MKV, user 2026-11-16): it's stopped as soon as the picture is complete."""
        jpg = self.tmp / "cover.jpg"
        from PySide6.QtGui import QColor, QImage
        im = QImage(200, 300, QImage.Format.Format_RGB32); im.fill(QColor("#224466")); im.save(str(jpg), "JPG")
        data = jpg.read_bytes()
        out = self.tmp / "from_file.jpg"

        class Hangs:
            killed = False

            def __init__(self, cmd, **kw):
                out.write_bytes(data)            # the picture, at once...

            def poll(self):
                return None if not Hangs.killed else -9   # ...then never done on its own

            def kill(self):
                Hangs.killed = True

            def wait(self, t=None):
                return -9
        t0 = time.time()
        L._write_and_stop(["ffmpeg"], out, "jpg", limit_s=20, popen=Hangs)
        self.assertLess(time.time() - t0, 2.0)
        self.assertTrue(Hangs.killed)
        self.assertTrue(L._complete(out, "jpg"))
        out.write_bytes(data[: len(data) // 2])      # half a picture isn't complete
        self.assertFalse(L._complete(out, "jpg"))

    def test_a_users_picture_outlives_its_original(self):
        pic = self.picture("mine.png", size=(1200, 1800))
        kept = L.keep_poster(str(self.clip), str(pic), "user")
        pic.unlink()
        self.assertTrue(Path(kept).is_file())
        self.assertEqual(L.poster_path(str(self.clip)), kept)
        from PySide6.QtGui import QImage
        self.assertEqual(QImage(kept).height(), L.POSTER_HEIGHT)               # kept no taller than needed
        self.assertEqual(L.keep_poster(str(self.clip), str(self.tmp / "not a picture.txt"), "user"), "")
        L.forget_poster(str(self.clip))
        self.assertEqual(L.poster_path(str(self.clip)), "")


class ControllerInfoTest(unittest.TestCase):
    """AutoConvert.movieInfo / movieTitle / movieFacts with the lookup and the file's cover art stood in."""

    def setUp(self):
        from PySide6.QtCore import QCoreApplication
        self.app = QCoreApplication.instance() or QCoreApplication([])
        self.tmp = Path(tempfile.mkdtemp(prefix="ac-info-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.movie = str(self.tmp / "Spy.Kids.2001.1080p.mkv").replace("\\", "/")
        Path(self.movie).write_bytes(b"x")
        import studio.settings_store as ss
        ss.save("autoconvert", {})          # each test from the defaults (a switch saved by another stays off)
        ss.save("autoconvert_ui", {"simple": False})

    def make(self, asked, **kw):
        from studio.autoconvert.controller import AutoConvert
        from studio.autoconvert.sequencer import Sequencer

        def lookup(name, year):
            asked.append((name, year))
            return {"title": "Spy Kids", "year": "2001", "description": "A family spy film.", "url": "https://x/Spy_Kids"}
        kw.setdefault("lookup_fn", lookup)
        kw.setdefault("file_poster_fn", lambda path, out: "")
        return AutoConvert({}, busy_fn=lambda: "", sequencer=Sequencer({}, keep_awake=lambda on: None),
                           shapes_fn=lambda src, auto_crop=True, abort=None: {"shapes": ["16:9"]},
                           auto_crop_fn=lambda: True, probe_fn=lambda src: {"duration": 5450.0, "width": 1920, "height": 1040},
                           length_fn=lambda p: 0.0, top_luma_fn=lambda p: 0.2, frame_fn=lambda p, n: [1], **kw)

    def spin(self, pred, s=5.0):
        end = time.time() + s
        while time.time() < end and not pred():
            self.app.processEvents(); time.sleep(0.01)
        return pred()

    def test_title_year_description_once(self):
        asked = []
        ac = self.make(asked)
        ac.setOption("source", self.movie)
        self.assertTrue(self.spin(lambda: ac.property("movieInfo").get("description") == "A family spy film."))
        self.assertEqual(asked, [("Spy Kids", "2001")])                         # the cleaned-up name, once
        self.assertEqual(ac.property("movieTitle"), "Spy Kids")
        self.assertTrue(ac.property("movieFacts").startswith("2001  ·  1 h 30 min"), ac.property("movieFacts"))
        again = self.make(asked)                                                  # kept: not asked again
        again.setOption("source", "")
        again.setOption("source", self.movie)
        self.spin(lambda: False, 0.3)
        self.assertEqual(len(asked), 1)
        self.assertEqual(again.property("movieInfo")["year"], "2001")

    def test_the_title_shows_before_the_poster_is_read(self):
        import threading
        gate = threading.Event()
        asked = []
        ac = self.make(asked, file_poster_fn=lambda path, out: gate.wait(10) and "")
        ac.setOption("source", self.movie)
        # Wikipedia's answer is in while the poster still reads
        self.assertTrue(self.spin(lambda: bool(asked) and bool(ac.property("movieInfo").get("title"))))
        self.assertEqual(ac.property("movieTitle"), "Spy Kids")
        self.assertTrue(ac.property("movieInfo")["looking"])
        gate.set()
        self.assertTrue(self.spin(lambda: not ac.property("movieInfo")["looking"]))

    def test_switched_off_nothing_is_asked(self):
        asked = []
        ac = self.make(asked)
        ac.setOption("look_up_movie", False)
        ac.setOption("source", self.movie)
        self.spin(lambda: False, 0.4)
        self.assertEqual(asked, [])
        self.assertEqual(ac.property("movieTitle"), "Spy Kids")      # cleaned, never the raw release name

    def test_choose_and_remove_a_poster(self):
        from PySide6.QtGui import QColor, QImage
        asked = []
        ac = self.make(asked)
        ac.setOption("source", self.movie)
        pic = self.tmp / "p.png"
        im = QImage(300, 450, QImage.Format.Format_RGB32); im.fill(QColor("#aa3311")); im.save(str(pic))
        ac.choosePoster(str(pic))
        poster = ac.property("movieInfo")["poster"]
        self.assertTrue(poster.startswith("file:") and "movie_library" in poster, poster)
        self.assertEqual(ac.property("movieInfo")["posterFrom"], "user")
        pic.unlink()
        self.assertTrue(ac.property("movieInfo")["poster"])                     # Studio's copy stays
        ac.removePoster()
        self.assertEqual(ac.property("movieInfo")["poster"], "")


class PlotTest(unittest.TestCase):
    """What the movie is about: its plot section, not the lead's "an American film made in 1965" (user,
    2026-11-16); and never the raw file name on the page."""

    TEXT = ("Lead paragraph. It is a 1965 American film.\n\n== Plot ==\nA farmer finds a map. He sets out to "
            "find the treasure with his brother. They argue all the way.\n\n=== Ending ===\nHe wins.\n\n"
            "== Cast ==\nSomeone as the farmer.")

    def test_plot_section(self):
        got = L.plot_from(self.TEXT)
        self.assertTrue(got.startswith("A farmer finds a map."), got)
        self.assertNotIn("Someone", got)
        self.assertNotIn("Lead paragraph", got)

    def test_synopsis_and_none(self):
        self.assertEqual(L.plot_from("Lead.\n== Synopsis ==\nA girl and a dragon."), "A girl and a dragon.")
        self.assertEqual(L.plot_from("Lead only.\n== Cast ==\nX."), "")

    def test_premise_from_the_lead(self):
        """The lead's own premise, when it has one (user, 2026-12-28: a plot's start told only the first scene)."""
        def p(lead, title="Farm Film (1965 film)"):
            return L.premise_from(lead + "\n\n== Plot ==\nA rooster crows.", title)
        made = "Farm Film is a 1965 American film directed by J. Doe. "
        self.assertEqual(p(made + "The plot follows a farmer (Roe) who finds a map to a lost treasure. He sets out with his "
                           "brother. The film was released in May."),
                         "The plot follows a farmer who finds a map to a lost treasure. He sets out with his brother.")
        self.assertEqual(p(made + "Set in a dry future, the short film features a group of farmers who look for water."),
                         "Set in a dry future, the short film features a group of farmers who look for water.")
        self.assertEqual(p(made + "Starring A. Roe and B. Poe, the film follows a farmer looking for a lost treasure."),
                         "The film follows a farmer looking for a lost treasure.")
        self.assertEqual(p(made + "It stars A. Roe as a farmer who finds a map to a lost treasure."),
                         "It stars A. Roe as a farmer who finds a map to a lost treasure.")
        self.assertEqual(p(made + "It is set during World War I. The film follows two farmers looking for their lost brother."),
                         "The film follows two farmers looking for their lost brother.")

        self.assertEqual(p("Starring A. Roe, eXistenZ follows a game designer who is hunted by assassins.", "eXistenZ"),
                         "EXistenZ follows a game designer who is hunted by assassins.")    # a title in lower case

    def test_no_premise_in_the_lead(self):
        """Who made it, who's in it and how it did are never the premise."""
        for lead in ("It features an ensemble cast that includes A. Roe, B. Poe and C. Low in leading roles.",
                     "It is the first instalment in the Farm trilogy, which chronicles a family of farmers.",
                     "The story takes place in Berk, a small village.",
                     "The film grossed $35 million and received positive reviews from critics for its tone."):
            self.assertEqual(L.premise_from("Farm Film is a 1965 American film. " + lead, "Farm Film"), "", lead)
        self.assertEqual(L.premise_from("", "Farm Film"), "")

    def test_look_up_prefers_the_premise(self):
        text = ("Farm Film is a 1965 American film. The film follows a farmer who finds a map to a lost treasure.\n\n"
                "== Plot ==\nA rooster crows.")
        def get_json(url):
            if "rest.php" in url:
                return {"pages": [{"key": "Farm_Film", "title": "Farm Film", "description": "1965 film"}]}
            if "rest_v1" in url:
                return {"title": "Farm Film", "extract": "Farm Film is a 1965 American film.", "description": "1965 film"}
            return {"query": {"pages": [{"extract": text}]}}
        with mock.patch.object(L, "offline", return_value=False):
            got = L.look_up("Farm Film", "", get_json)
        self.assertEqual(got["description"], "The film follows a farmer who finds a map to a lost treasure.")

    def test_look_up_uses_the_plot(self):
        def get_json(url):
            if "rest.php" in url:
                return {"pages": [{"key": "Farm_Film", "title": "Farm Film", "description": "1965 film"}]}
            if "rest_v1" in url:
                return {"title": "Farm Film", "extract": "Farm Film is a 1965 American film.", "description": "1965 film"}
            return {"query": {"pages": [{"extract": self.TEXT}]}}
        with mock.patch.object(L, "offline", return_value=False):
            got = L.look_up("Farm Film", "", get_json)
        self.assertTrue(got["description"].startswith("A farmer finds a map."), got)
        def no_plot(url):
            return {"query": {"pages": [{"extract": "Lead only."}]}} if "api.php" in url else get_json(url)
        with mock.patch.object(L, "offline", return_value=False):
            got = L.look_up("Farm Film", "", no_plot)
        self.assertEqual(got["description"], "Farm Film is a 1965 American film.")

    def test_display_name(self):
        self.assertEqual(L.display_name("Spider-Man.Brand.New.Day.2026.WEB-DL.IMAX.HDR.2160p-GRP"),
                         "Spider-Man Brand New Day")
        self.assertEqual(L.display_name("the.matrix.1999.1080p"), "The Matrix")
        self.assertEqual(L.display_name("x", "Blade Runner 2049"), "Blade Runner 2049")


class EpisodeTest(unittest.TestCase):
    """A TV episode is named for its show too (user, 2026-11-19: only the episode's title showed)."""

    def test_names(self):
        self.assertEqual(L.episode("Breaking.Bad.S01E02.Cats.in.the.Bag.1080p.BluRay.x264"),
                         {"show": "Breaking Bad", "code": "S01E02", "title": "Cats in the Bag"})
        self.assertEqual(L.episode("Severance.S02E01.2160p.WEB-DL.DV", "Hello, Ms. Cobel"),      # the title tag
                         {"show": "Severance", "code": "S02E01", "title": "Hello, Ms. Cobel"})
        self.assertEqual(L.episode("friends.1x05.720p"), {"show": "Friends", "code": "S01E05", "title": ""})
        self.assertEqual(L.episode("Pilot", "Pilot", "Mad Men"), {"show": "Mad Men", "code": "", "title": "Pilot"})
        for film in ("Spy.Kids.2001.1080p.BluRay.x264", "Blade Runner 2049", "Tears of Steel (2012) - test"):
            self.assertIsNone(L.episode(film), film)

    def test_the_show_is_looked_up_as_a_tv_series(self):
        get, asked = wiki([{"key": "Breaking_Bad_(film)", "title": "Breaking Bad (film)", "description": "2019 film"},
                           {"key": "Breaking_Bad", "title": "Breaking Bad", "description": "American television series"}],
                          {"Breaking_Bad": {"title": "Breaking Bad", "extract": "Breaking Bad is an American crime drama."}})
        with mock.patch.object(L, "offline", return_value=False):
            got = L.look_up("Breaking Bad", "", get, tv=True)
        self.assertEqual(got["title"], "Breaking Bad")
        self.assertIn("TV%20series", asked[0])

    def test_the_page_names_show_and_episode(self):
        from PySide6.QtCore import QCoreApplication
        app = QCoreApplication.instance() or QCoreApplication([])
        tmp = Path(tempfile.mkdtemp(prefix="ac-ep-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        movie = str(tmp / "Breaking.Bad.S01E02.Cats.in.the.Bag.1080p.mkv").replace("\\", "/")
        Path(movie).write_bytes(b"x")
        import studio.settings_store as ss
        ss.save("autoconvert", {})
        ss.save("autoconvert_ui", {"simple": False})
        asked = []
        t = ControllerInfoTest()
        ac = t.make(asked, lookup_fn=lambda name, year: asked.append((name, year)) or
                    {"title": "Breaking Bad", "year": "2008", "description": "A chemistry teacher.", "url": ""})
        t.app = app
        ac.setOption("source", movie)
        self.assertTrue(t.spin(lambda: ac.property("movieInfo").get("title") == "Breaking Bad"))
        self.assertEqual(asked, [("Breaking Bad", "")])                    # the show, not the episode
        self.assertEqual(ac.property("movieTitle"), "Breaking Bad – Cats in the Bag")
        self.assertTrue(ac.property("movieFacts").startswith("S01E02"), ac.property("movieFacts"))


if __name__ == "__main__":
    unittest.main()
