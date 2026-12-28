"""library.py -- what Studio keeps about a movie for Auto Convert's page (user, 2026-11-16): its year, its title
and a light description from Wikipedia, and a poster -- the one inside the movie file, or one the user gave --
COPIED into Studio's own folder, so it still shows whatever happens to the original.

    <config>/movie_library/<key>/info.json     {"for", "title", "year", "description", "url", "looked_up",
                                                "poster", "poster_from"}
    <config>/movie_library/<key>/poster.jpg    Studio's copy (at most POSTER_HEIGHT tall)

<key> comes from the movie's path. The online lookup sends only the movie's cleaned-up name (and year) to
Wikipedia, and only while Options.look_up_movie is on; STEREOCRAFTER_OFFLINE=1 (the tests) stops it outright.
Nothing here touches Qt widgets or the GPU; the controller calls it on a worker.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("studio.autoconvert.library")

POSTER_HEIGHT = 900
#: a generic client name for Wikipedia (it asks every client for one); nothing about the user
USER_AGENT = "StereoCrafterStudio/1.0 (Auto Convert movie info; https://www.mediawiki.org/wiki/API:Etiquette)"
SEARCH_URL = "https://en.wikipedia.org/w/rest.php/v1/search/page?q={q}&limit=8"
SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/{key}"
#: the article as plain text, its section headings kept ("== Plot =="): the plot comes from there
EXTRACT_URL = ("https://en.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1&exsectionformat=wiki"
               "&format=json&formatversion=2&redirects=1&titles={title}")
#: what the kept description is: bumped when it changes, so a movie looked up before is asked once again
#: ("plot", user 2026-11-16: the lead said "an American film made in 1965", not what it's about; "premise", user
#: 2026-12-28: the plot section's start often tells only the first scene, so the lead's premise goes first)
DESCRIPTION_KIND = "premise"
#: the sections a film's story is under, in the order they're wanted
PLOT_SECTIONS = ("plot", "plot summary", "synopsis", "premise", "story", "summary")
TIMEOUT_S = 10
DESCRIPTION_CHARS = 320
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
#: release-name junk stripped from a file name before it's searched
_JUNK = re.compile(r"\b(2160p|1080p|720p|480p|4k|uhd|hdr10?\+?|hdr|dv|dolby ?vision|bluray|blu-ray|bdrip|brrip|web-?dl|"
                   r"webrip|hdtv|dvdrip|remux|x26[45]|h\.?26[45]|hevc|avc|aac|ac3|dts(-hd)?|atmos|truehd|10bit|8bit|"
                   r"proper|repack|extended|unrated|remastered|imax|hsbs)\b.*$", re.IGNORECASE)
_YEAR = re.compile(r"\b(19[0-9]{2}|20[0-9]{2})\b")


def offline() -> bool:
    return os.environ.get("STEREOCRAFTER_OFFLINE", "") not in ("", "0")


def root() -> Path:
    from studio import settings_store
    return Path(settings_store.CONFIG_DIR) / "movie_library"


def key(path: str) -> str:
    return hashlib.sha1(os.path.normcase(os.path.abspath(path)).encode("utf-8")).hexdigest()[:16]


def folder(path: str) -> Path:
    return root() / key(path)


def load(path: str) -> Dict[str, Any]:
    """What's kept for this movie ({} when nothing is)."""
    try:
        data = json.loads((folder(path) / "info.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path: str, data: Dict[str, Any]) -> Dict[str, Any]:
    d = folder(path)
    d.mkdir(parents=True, exist_ok=True)
    out = dict(load(path), **data, **{"for": path})
    tmp = d / "info.json.tmp"
    tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, d / "info.json")
    return out


def clear(path: str, *keys: str) -> None:
    """These keys taken out of what's kept for the movie (so they count as never tried)."""
    data = load(path)
    if not data or not any(k in data for k in keys):
        return
    for k in keys:
        data.pop(k, None)
    tmp = folder(path) / "info.json.tmp"
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, folder(path) / "info.json")


def poster_path(path: str) -> str:
    """Studio's copy of the movie's poster, "" when there is none."""
    p = folder(path) / "poster.jpg"
    return str(p) if p.is_file() else ""


# ---- the name to search -------------------------------------------------------------------------------------

def search_name(stem: str, tag_title: str = "") -> Dict[str, str]:
    """{"name", "year"} to look up: the file's title tag when it has one, else the file name with its
    release-name junk ("Spy.Kids.2001.1080p.BluRay.x264" -> "Spy Kids", "2001")."""
    text = (tag_title or stem or "").strip()
    year = ""
    m = _YEAR.search(text)
    if m and m.start() > 0:                     # a year that IS the title ("1917", "2012") stays the title
        year = m.group(1)
    text = re.sub(r"[._]+", " ", text)
    text = _JUNK.sub("", text)
    if year:
        text = text[: text.find(year)] if year in text else text
    text = re.sub(r"[\[\(\{][^\]\)\}]*[\]\)\}]?", " ", text)      # (2001), [Director's Cut]
    text = re.sub(r"\s+", " ", text).strip(" -_.,")
    return {"name": text or (stem or "").strip(), "year": year}


#: a TV episode's code in a file name: S01E02 (S1E2, s01e02e03) or 1x02, with the show's name before it
_EPISODE = re.compile(r"^(?P<show>.*?)[\s._-]*\b(?:S(?P<s>\d{1,2})[\s._-]?E(?P<e>\d{1,3})(?:-?E\d{1,3})*|(?P<s2>\d{1,2})x(?P<e2>\d{2,3}))\b"
                      r"[\s._-]*(?P<rest>.*)$", re.IGNORECASE)


def episode(stem: str, tag_title: str = "", show_tag: str = "") -> Optional[Dict[str, str]]:
    """A TV episode's {"show", "code" (S01E02), "title" (the episode's own, "" when none)} from its file
    name (and its show / title tags), None for a film (user, 2026-11-19: Auto Mode named an episode by its
    episode title alone, never its show)."""
    m = _EPISODE.match(re.sub(r"[._]+", " ", (stem or "").strip()))
    if not m and not show_tag:
        return None
    season = int((m.group("s") or m.group("s2")) if m else 0) if m else 0
    number = int((m.group("e") or m.group("e2")) if m else 0) if m else 0
    show = (show_tag or "").strip() or (display_name(search_name(m.group("show"))["name"]) if m else "")
    if not show:
        return None
    rest = _JUNK.sub("", m.group("rest") or "").strip(" -_.") if m else ""
    rest = re.sub(r"\s+", " ", re.sub(r"[\[\(\{][^\]\)\}]*[\]\)\}]?", " ", rest)).strip(" -")
    title = (tag_title or "").strip()
    if not title or re.sub(r"\W+", "", title.lower()) == re.sub(r"\W+", "", show.lower()) or _EPISODE.match(title):
        title = rest                            # the tag is the show's name, or the file's own name: not a title
    code = f"S{season:02d}E{number:02d}" if m else ""
    return {"show": show, "code": code, "title": title}


def display_name(stem: str, tag_title: str = "") -> str:
    """The movie's name for the page when Wikipedia hasn't one: the file's title tag, else its name, with the
    release-name junk taken off ("Spider-Man.Brand.New.Day.2026.WEB-DL..." -> "Spider-Man Brand New Day")."""
    text = (tag_title or stem or "").strip()
    if re.search(r"[._]", text):                # a release name: its junk, year and separators off
        name = search_name(stem, tag_title)["name"]
    else:                                       # a name written plainly keeps its numbers ("Blade Runner 2049")
        name = re.sub(r"\s+", " ", re.sub(r"[\[\(\{][^\]\)\}]*[\]\)\}]?", " ", text)).strip(" -")
    name = name or text
    if name and (name.islower() or name.isupper()):
        name = " ".join(w[:1].upper() + w[1:].lower() if w.isalpha() else w for w in name.split())
    return name


# ---- Wikipedia ----------------------------------------------------------------------------------------------

def plot_from(text: str) -> str:
    """The first sentences of the article's plot section (PLOT_SECTIONS), "" when it has none."""
    if not text:
        return ""
    found = {}
    for m in re.finditer(r"^(={2,})\s*(.+?)\s*\1\s*$", text, flags=re.MULTILINE):
        found.setdefault(m.group(2).strip().lower(), (m.end(), len(m.group(1))))
    for name in PLOT_SECTIONS:
        if name not in found:
            continue
        start, depth = found[name]
        body = text[start:]
        nxt = re.search(r"^={2,%d}[^=].*?={2,}\s*$" % depth, body, flags=re.MULTILINE)
        body = body[: nxt.start()] if nxt else body
        body = re.sub(r"^=+.*?=+\s*$", " ", body, flags=re.MULTILINE)   # its own sub-headings
        short = _short(body)
        if short:
            return short
    return ""


#: where a lead says what the film is about: "The plot follows ...", "Set in 1985, it follows ...", "In the film, ..."
_PREMISE_VERB = (r"(?:(?:also )?(?:follows|focus(?:es)? on|cent(?:er|re)s (?:on|around)|revolves around|tells|chronicles|"
                 r"depicts|portrays|presents|concerns|involves|is about|is set (?:in|on|during|after|before)|takes place|"
                 r"features an? (?:group|team|band|pair|young|man|woman|boy|girl|family|couple)))\b")
#: "... stars X as a thief who steals ...": the next best, when nothing above is there
_PREMISE_ROLE = re.compile(r"\bstar(?:s|ring)?\b.*?\bas\b.*?\bwho\b")
#: a sentence about the making of it, its cast or its reception: never part of the premise
_MAKING = re.compile(r"\b(?:box[- ]office|premiered|released|gross(?:ed|ing)|budget|screenplay|script|critics|critical(?:ly)?|"
                     r"reviews?|awards?|nominat\w+|sequels?|prequel|instal?lments?|franchise|trilogy|film(?:ing|ed) (?:took|began|in|on)|"
                     r"principal photography|production|produced|producers?|directed|directors?|directorial|written by|wrote|"
                     r"screenwriters?|studios?|novel(?:la)?|adapt\w*|rights|ensemble|soundtrack|visual effects|audiences?|"
                     r"themes|supporting (?:cast|roles?)|cast)\b", re.IGNORECASE)
#: how a sentence that goes on with the story starts (or it names somebody the premise named)
_GOES_ON = re.compile(r"(?:He|She|They|His|Her|Their|When|After|As|With|Along|Together|Meanwhile|However|But|There|Soon|A|An)\b")
#: no sentence ends after these: "J. Robert Oppenheimer", "Dr. Jones"
_NOT_AN_END = re.compile(r"(?:\b[A-HJ-Z]|\b(?:Dr|Mr|Mrs|Ms|St|Jr|Sr|Lt|Sgt|Col|Gen|Capt|Prof|vs|No))\.$")


def _sentences(text: str) -> List[str]:
    out: List[str] = []
    for part in re.split(r"(?<=[.!?])\s+", " ".join(text.split())):
        if out and _NOT_AN_END.search(out[-1]):
            out[-1] += " " + part
        elif part:
            out.append(part)
    return out


def _no_brackets(text: str) -> str:
    """Without its brackets: a lead's are the actors' names, "Neo (Reeves)"."""
    while True:
        out = re.sub(r"\s*\([^()]*\)", "", text)
        if out == text:
            return re.sub(r"\s+([,.;:])", r"\1", " ".join(out.split()))
        text = out


def premise_from(text: str, title: str = "") -> str:
    """What the film is about in a sentence or two, from the article's lead; "" when the lead only says who made
    it (many do): the plot section is used then."""
    lead = re.split(r"^==", text or "", maxsplit=1, flags=re.MULTILINE)[0]
    name = _KIND_TAIL.sub("", title or "").strip()
    kinds = r"(?:short |feature |animated |television |TV )?(?:film|short|movie|story|plot|storyline|narrative|series|show|miniseries|documentary)"
    subject = r"(?:[Ii]t|(?:[Tt]he|[Ii]ts) " + kinds + (r"|" + re.escape(name) if name else "") + r")"
    told = re.compile(r"(?:^|(?<=, )|(?<= and ))" + subject + r"(?: itself)? " + _PREMISE_VERB)
    role = ""
    for para in [p for p in lead.split("\n") if p.strip()][:2]:
        said = _sentences(_no_brackets(para))
        for i, s in enumerate(said):
            m = told.search(s)
            tells = s[m.start():] if m else s           # the sentence from "the film follows" on
            if m and m.start() and not re.match(r"(?:Set|Filmed and set|In)\b", s) and not re.match(r"\s*(?:them|him|her)\b", s[m.end():]):
                s = s[m.start()].upper() + s[m.start() + 1:]        # "Starring A, B and C, the film follows ..."
            setting = re.match(r"(?:Set (?:in|on|during|after|before)|In the (?:film|story|series|movie),)", s)
            if not (m or setting):
                if not role and i and _PREMISE_ROLE.search(s) and s.count(" as ") <= 2 and not _MAKING.search(
                        re.sub(r"^The \w+ (?:film|instal?lment) in [^,]*, ", "", s)):
                    role = _go_on(re.sub(r"^The \w+ (?:film|instal?lment) in [^,]*, (\w)", lambda k: k.group(1).upper(), s),
                                  said[i + 1:], name)
                continue
            if _MAKING.search(tells) or len(s) < 50:
                continue
            out = _go_on(s, said[i + 1:], name)
            if out == s and len(s) < 100 and re.search(r" (?:is set|takes place) ", s) and not re.search(r"\b(?:where|when|follows)\b", s):
                continue                        # only where it happens ("The story takes place in Berk, ...")
            return out
    return role


def _go_on(first: str, rest: List[str], name: str) -> str:
    """The premise with the sentences that go on with its story, up to DESCRIPTION_CHARS."""
    out = first
    people = set(re.findall(r"(?<=\s)[A-Z][a-z]{2,}", first)) - set(name.split())
    for s in rest:
        if (len(out) + 1 + len(s) > DESCRIPTION_CHARS or _MAKING.search(s) or _YEAR.search(s)
                or re.search(r"\b(?:film|series|show|movie|title)\b", s) or (name and s.startswith(name + " "))
                or not (_GOES_ON.match(s) or s.split()[0].strip(",'s") in people)):
            break
        out += " " + s
    return _short(out)


def plot(title: str, get_json: Callable[[str], Any] = None) -> str:
    """What the film of the page called `title` is about: its lead's premise, else its plot section's start;
    "" when it can't be read or has neither."""
    get_json = get_json or _get_json
    try:
        pages = ((get_json(EXTRACT_URL.format(title=urllib.parse.quote(title))) or {}).get("query") or {}).get("pages") or []
    except Exception as e:
        logger.info("Auto Convert: Wikipedia's article text didn't come for %r: %s", title, e)
        return ""
    text = str((pages[0] if pages else {}).get("extract") or "")
    return premise_from(text, title) or plot_from(text)


def _get_json(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return json.loads(r.read().decode("utf-8"))


def _is_film(description: str) -> bool:
    d = (description or "").lower()
    return any(w in d for w in ("film", "movie", "animated feature"))


def _is_series(description: str) -> bool:
    d = (description or "").lower()
    return any(w in d for w in ("television series", "tv series", "web series", "sitcom", "miniseries",
                                "anime series", "animated series", "television program", "tv show"))


#: the kind words a page's name ends with, taken off for the title: "(film)", "(2012 film)", "(TV series)"
_KIND_TAIL = re.compile(r"\s*\((?:\d{4} )?(?:[a-z ]+ )?(?:film|tv series|television series|miniseries|series)\)\s*$",
                        re.IGNORECASE)


def _short(extract: str) -> str:
    """The lead's first sentences, up to DESCRIPTION_CHARS."""
    text = " ".join((extract or "").split())
    out = ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if out and len(out) + 1 + len(sentence) > DESCRIPTION_CHARS:
            break
        out = (out + " " + sentence).strip()
    if len(out) > DESCRIPTION_CHARS:
        out = out[: DESCRIPTION_CHARS - 1].rsplit(" ", 1)[0] + "…"
    return out


def look_up(name: str, year: str = "", get_json: Callable[[str], Any] = _get_json,
            tv: bool = False) -> Optional[Dict[str, str]]:
    """{"title", "year", "description", "url"} for the film called `name` (made in `year` when given), from
    Wikipedia; None when no page reads as that film (a wrong film's page is worse than none). `tv`: the TV
    series called `name` instead (an episode's show, 2026-11-19)."""
    if offline() or not name:
        return None
    kind = "TV series" if tv else "film"
    is_kind = _is_series if tv else _is_film
    query = f"{name} {year} {kind}" if year else f"{name} {kind}"
    pages = (get_json(SEARCH_URL.format(q=urllib.parse.quote(query))) or {}).get("pages") or []
    pick = None
    want = re.sub(r"[^a-z0-9]+", "", name.lower())
    close = []                                  # film pages that contain the name: a sequel, a subtitle
    for p in pages:
        desc = str(p.get("description") or "")
        if not is_kind(desc):
            continue
        if year and year not in desc and year not in str(p.get("title") or ""):
            continue
        title = _KIND_TAIL.sub("", str(p.get("title") or ""))
        flat = re.sub(r"[^a-z0-9]+", "", title.lower())
        if want and flat == want:               # the name itself: "Spy Kids", not "Spy Kids 2"
            pick = p
            break
        if want and want in flat:
            close.append(p)
    if pick is None and close:
        pick = close[0]
    if pick is None:
        return None
    d = get_json(SUMMARY_URL.format(key=urllib.parse.quote(str(pick.get("key") or ""), safe=""))) or {}
    desc = str(d.get("description") or pick.get("description") or "")
    title = _KIND_TAIL.sub("", str(d.get("title") or pick.get("title") or ""))
    # the year: the page's own name first ("1917 (2019 film)"), then its short description, then the lead --
    # never a number that IS the title (1917, 2012)
    found = ""
    for text in (str(pick.get("key") or "").replace("_", " "), str(pick.get("title") or ""), desc,
                 str(d.get("extract") or "")):
        for m in _YEAR.finditer(text):
            if m.group(1) not in title:
                found = m.group(1)
                break
        if found:
            break
    # what it's about: the lead's premise, else the plot section's first sentences; the lead's own start ("...is a
    # 1965 American film...") only when the page has neither
    story = plot(str(d.get("title") or pick.get("title") or pick.get("key") or ""), get_json)
    return {"title": title, "year": found or year, "description": story or _short(str(d.get("extract") or "")),
            "url": str(((d.get("content_urls") or {}).get("desktop") or {}).get("page") or "")}


# ---- posters ------------------------------------------------------------------------------------------------

def file_poster_streams(path: str, run: Callable[..., Any] = subprocess.run) -> List[Dict[str, Any]]:
    """The movie's own cover art: an attached picture (MP4 / MKV) or an image attachment (MKV), the one named
    "cover" first. Each {"index", "kind": "attached_pic" | "attachment", "ext"}."""
    cmd = ["ffprobe", "-v", "error", "-show_entries",
           "stream=index,codec_type,codec_name:stream_disposition=attached_pic:stream_tags=mimetype,filename",
           "-of", "json", path]
    try:
        r = run(cmd, capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW)
        streams = json.loads(r.stdout or "{}").get("streams") or []
    except Exception:
        return []
    out = []
    for s in streams:
        codec = str(s.get("codec_name") or "").lower()
        tags = s.get("tags") or {}
        mime = str(tags.get("mimetype") or "").lower()
        name = str(tags.get("filename") or "").lower()
        if (s.get("disposition") or {}).get("attached_pic") == 1:
            out.append({"index": int(s["index"]), "kind": "attached_pic", "ext": "png" if codec == "png" else "jpg",
                        "cover": True})
        elif s.get("codec_type") == "attachment" and mime.startswith("image/"):
            out.append({"index": int(s["index"]), "kind": "attachment",
                        "ext": "png" if "png" in mime else "jpg", "cover": "cover" in name or "poster" in name})
    out.sort(key=lambda s: not s["cover"])
    return out


def _complete(out: Path, ext: str) -> bool:
    """The picture is all there: a JPEG ends with its end-of-image marker, a PNG with its IEND chunk."""
    try:
        with open(out, "rb") as f:
            f.seek(max(0, out.stat().st_size - 16))
            tail = f.read()
    except OSError:
        return False
    return tail.rstrip(b"\x00").endswith(b"\xff\xd9") if ext == "jpg" else b"IEND" in tail


def _write_and_stop(cmd: List[str], out: Path, ext: str, limit_s: float = 30.0,
                    popen: Callable[..., Any] = subprocess.Popen) -> None:
    """FFmpeg writes an attached picture at once, then reads on through the WHOLE movie looking for more of
    that stream -- 90 s and counting on an 89 GB MKV (user, 2026-11-16: the poster "didn't show up"). So it is
    stopped as soon as the picture is complete (its size steady, its end marker there)."""
    proc = popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    end, last = time.time() + limit_s, -1
    try:
        while time.time() < end:
            if proc.poll() is not None:
                return
            size = out.stat().st_size if out.exists() else 0
            if size > 0 and size == last and _complete(out, ext):
                return
            last = size
            time.sleep(0.1)
    finally:
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(5)
            except Exception:
                pass


def extract_file_poster(path: str, out_dir: Path, run: Callable[..., Any] = subprocess.run,
                        popen: Callable[..., Any] = subprocess.Popen) -> str:
    """The movie's own cover art written to out_dir (raw, as it is in the file); "" when it has none."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for s in file_poster_streams(path, run):
        out = out_dir / f"from_file.{s['ext']}"
        try:
            if out.exists():
                out.unlink()
            if s["kind"] == "attached_pic":
                cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", path, "-map", f"0:{s['index']}",
                       "-frames:v", "1", "-c:v", "copy", str(out)]
                _write_and_stop(cmd, out, s["ext"], popen=popen)
            else:   # an MKV attachment: dumped as the input opens; a null output ends it at once
                cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", f"-dump_attachment:{s['index']}", str(out), "-i", path,
                       "-t", "0", "-f", "null", "-"]
                run(cmd, capture_output=True, timeout=60, creationflags=_NO_WINDOW)
        except Exception:
            logger.debug("No cover art out of %s (stream %s)", path, s["index"], exc_info=True)
        if out.is_file() and out.stat().st_size > 0 and _complete(out, s["ext"]):
            return str(out)
    return ""


def keep_poster(path: str, image_file: str, source: str) -> str:
    """`image_file` copied into Studio as the movie's poster (re-saved as a JPEG at most POSTER_HEIGHT tall);
    `source` "file" or "user". Studio's copy's path, "" when it isn't a picture."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    img = QImage(str(image_file))
    if img.isNull():
        return ""
    if img.height() > POSTER_HEIGHT:
        img = img.scaledToHeight(POSTER_HEIGHT, Qt.TransformationMode.SmoothTransformation)
    d = folder(path)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "poster.tmp.jpg"
    if not img.convertToFormat(QImage.Format.Format_RGB888).save(str(tmp), "JPG", 92):
        return ""
    os.replace(tmp, d / "poster.jpg")
    save(path, {"poster": "poster.jpg", "poster_from": source, "poster_time": time.time()})
    return str(d / "poster.jpg")


def forget_poster(path: str) -> None:
    try:
        (folder(path) / "poster.jpg").unlink()
    except OSError:
        pass
    save(path, {"poster": "", "poster_from": "none", "poster_time": time.time()})
