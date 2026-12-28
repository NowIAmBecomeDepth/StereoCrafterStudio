"""The manual in Studio's other languages.

    python docs/manual/translate.py              # writes docs/manual/<code>/ for every language
    python docs/manual/translate.py --missing ru # lists what has no translation yet

The English pages are the only ones written by hand. A page is cut into its
pieces of text (a paragraph, a list item, a table cell, an alt text), each
looked up in ``languages/<code>.json`` and put back into the same markup, so
layout, links, pictures and markers can't drift. A piece without a translation
stays English.

In a piece, what isn't translated by hand is a numbered blank:
``Turn on {1:Auto Crop} in <a2>Splatting</a>``. The translation moves the blanks
as it likes (``{1}``). A setting's or button's name is filled in from Studio's
own language files (studio/languages), so the manual says what the screen says;
``names`` in the language file covers what those don't have, and a translation
may name one itself (``{1:...}``). Code, keys and icons stay as they are.
"""
from __future__ import annotations

import html as html_
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

PAGES = ["index.html", "part1.html", "part2.html", "part3.html", "part4.html", "part5.html", "appendices.html"]
LANGUAGES = ("ru", "it", "es")
#: What the manual's scripts and the offline copy say themselves.
SCRIPT_TEXTS = ["On this page", "Search the manual", "Nothing found for", "Backdrop", "Dark blue backdrop",
                "Red backdrop", "Rainbow backdrop",
                "offline copy", "StereoCrafter Studio Manual", "StereoCrafter Studio · Manual", "Back to top",
                "Contents", "Appendices", "Getting started", "The pipeline", "Depth Map Editor", "Running jobs",
                "Customising"]

_TOKEN = re.compile(r"<!--.*?-->|<(script|style|svg)\b.*?</\1>|<[^>]+>|[^<]+", re.S)
_INLINE = {"b", "i", "em", "strong", "span", "code", "kbd", "a", "br", "svg", "sup", "sub", "small", "u"}
_LETTER = re.compile(r"[A-Za-z]{2}|\b[aAI]\b")
_ATTR = re.compile(r'\b(alt|title|aria-label)="([^"]*)"')
_WHOLE = re.compile(r'<span class="(?:set|btn)">[^<]*</span>|<(code|kbd)\b[^>]*>.*?</\1>|<svg\b.*?</svg>'
                    r'|<a class="anchor".*?</a>|<span class="(?:num|n|fi|marker)"[^>]*>[^<]*</span>|<b>[^<]*</b>', re.S)
_NAMED = re.compile(r'<(?:span class="(?:set|btn)"|b)>([^<]*)</')
_WRAPPED = re.compile(r"(<(a|span|i|b)\b[^>]*>)([^<]+)(</\2>)$")
_BLANK = re.compile(r"\{(\d+)(?::([^{}]*))?\}")


def _squash(text: str) -> str:
    return " ".join(text.split())


class Names:
    """A setting's or button's name in one language."""

    def __init__(self, code: str, own: dict):
        from studio.i18n import LANGUAGES_DIR
        self.exact = {}
        for path in sorted((LANGUAGES_DIR / code).glob("*.json")):
            if path.name != "console.json":
                self.exact.update({k.strip(): v.strip() for k, v in json.loads(path.read_text(encoding="utf-8")).items() if v})
        self.own = own
        self.missing: set = set()

    def knows(self, name: str) -> bool:
        return self.find(name) is not None

    def find(self, name: str):
        """The manual writes a row's name without its colon, and a menu's dots as one character."""
        for table in (self.own, self.exact):
            for form, end in ((name, ""), (name + ":", ":"), (name.replace("…", "..."), "")):
                if form in table:
                    found = table[form]
                    return found[:-1].rstrip() if end and found.endswith(end) else found
        return None

    def get(self, name: str) -> str:
        plain = html_.unescape(_squash(name))
        if not _LETTER.search(plain):
            return name
        found = self.find(plain)
        if found is not None:
            return html_.escape(found, quote=False)
        self.missing.add(plain)
        return name


def template(piece: str, is_name) -> tuple:
    """(the piece as its key, {blank: markup}, {blank: English name}, {tag number: tag})."""
    blanks, names, tags = {}, {}, {}

    def whole(m: re.Match) -> str:
        raw = m.group(0)
        named = _NAMED.match(raw)
        if raw.startswith("<b>") and not is_name(html_.unescape(_squash(named.group(1)))):
            return raw
        n = len(blanks) + 1
        blanks[n] = raw
        shown = _squash(re.sub(r"<svg.*?</svg>|<[^>]+>", "", raw, flags=re.S))
        if named:
            names[n] = named.group(1)
        return "{%d:%s}" % (n, shown.replace("{", "(").replace("}", ")")) if shown else "{%d}" % n

    text = _WHOLE.sub(whole, piece)

    def tag(m: re.Match) -> str:
        n = len(tags) + 1
        tags[n] = m.group(0)
        return f"<{m.group(1)}{n}>"

    text = re.sub(r"<(\w+)\s[^>]*>", tag, text)
    return _squash(text), blanks, names, tags


def fill(translated: str, blanks: dict, english_names: dict, tags: dict, names: Names) -> str:
    def blank(m: re.Match) -> str:
        n = int(m.group(1))
        raw = blanks[n]
        if n not in english_names:
            return raw
        shown = m.group(2) if m.group(2) else names.get(english_names[n])
        return raw.replace(">" + english_names[n] + "<", ">" + shown + "<", 1)

    out = _BLANK.sub(blank, translated)
    return re.sub(r"<([a-z]+)(\d+)>", lambda m: tags[int(m.group(2))], out)


def pieces(page: str):
    """The page as (is_text, markup) runs: a text run is words and the tags inside a sentence."""
    run: list = []
    for m in _TOKEN.finditer(page):
        tok = m.group(0)
        name = re.match(r"</?(\w+)", tok)
        if tok.startswith("<") and (not name or name.group(1).lower() not in _INLINE):
            if run:
                yield True, "".join(run)
                run = []
            yield False, tok
        else:
            run.append(tok)
    if run:
        yield True, "".join(run)


class Translator:
    def __init__(self, code: str):
        path = HERE / "languages" / f"{code}.json"
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.code, self.texts = code, data.get("texts", {})
        self.names = Names(code, data.get("names", {}))
        # which <b> are names must not depend on the language: the same key in every file
        self.is_name = english_names().__contains__
        self.seen: dict = {}
        self.missing: list = []

    def plain(self, text: str) -> str:
        """A text without markup (an alt text, a script's own words)."""
        key = _squash(html_.unescape(text))
        if not _LETTER.search(key):
            return text
        self.seen.setdefault(key, key)
        if key in self.texts:
            return self.texts[key]
        if self.names.knows(key):
            return self.names.get(key)
        self.missing.append(key)
        return key

    def piece(self, markup: str) -> str:
        body = markup.strip()
        wrapped = _WRAPPED.match(body)
        if wrapped and not _WHOLE.fullmatch(body):     # a whole link, a caption: the words alone are the text
            return markup.replace(body, wrapped.group(1) + self.piece(wrapped.group(3)) + wrapped.group(4), 1)
        key, blanks, names, tags = template(body, self.is_name)
        letters = re.sub(r"\{\d+(:[^{}]*)?\}|<[^>]+>|&\w+;", " ", key)
        if not _LETTER.search(letters):                # names, code and pictures only
            if not names:
                return markup
            done = fill(self.texts.get(key, key if not names else _BLANK.sub(r"{\1}", key)), blanks, names, tags, self.names)
        else:
            self.seen.setdefault(key, body)
            if key in self.texts:
                done = fill(self.texts[key], blanks, names, tags, self.names)
            elif "<" not in key and "{" not in key and self.names.knows(html_.unescape(key)):
                done = self.names.get(html_.unescape(key))
            else:
                self.missing.append(key)
                return markup
        at = markup.index(body)
        return markup[:at] + done + markup[at + len(body):]

    def page(self, page: str) -> str:
        def attrs(tok: str) -> str:
            return _ATTR.sub(lambda m: f'{m.group(1)}="{html_.escape(self.plain(m.group(2)))}"' if m.group(2) else m.group(0), tok)

        out = []
        for is_text, markup in pieces(page):
            if is_text:
                out.append(attrs(self.piece(markup)) if markup.strip() else markup)
            elif markup.startswith(("<script", "<style", "<!--")):
                out.append(markup)
            else:
                out.append(attrs(markup))
        text = "".join(out).replace('<html lang="en">', f'<html lang="{self.code}">')
        # one folder further down; the pages and the search index are the language's own
        text = re.sub(r'((?:href|src)=")(manual\.css|manual\.js|glass\.js|search\.js|shots/|\.\./\.\./)', r"\1../\2", text)
        words = {t: self.plain(t) for t in SCRIPT_TEXTS}
        return text.replace('<script src="../manual.js">',
                            f"<script>window.MANUAL_TEXT = {json.dumps(words, ensure_ascii=False)};</script>\n"
                            '<script src="../manual.js">', 1)


_english: set = set()


def english_names() -> set:
    """Every English name Studio's Russian file has (all languages have the same)."""
    if not _english:
        _english.update(Names("ru", {}).exact)
    return _english


def write(code: str) -> Translator:
    tr = Translator(code)
    folder = HERE / code
    folder.mkdir(exist_ok=True)
    for name in PAGES:
        (folder / name).write_text(tr.page((HERE / name).read_text(encoding="utf-8")), encoding="utf-8")
    return tr


if __name__ == "__main__":
    if "--missing" in sys.argv:
        t = Translator(sys.argv[sys.argv.index("--missing") + 1])
        for page_name in PAGES:
            t.page((HERE / page_name).read_text(encoding="utf-8"))
        print("\n".join(dict.fromkeys(t.missing)))
        print("names:", sorted(t.names.missing))
    else:
        import build_offline
        for lang in LANGUAGES:
            t = write(lang)
            build_offline.search_index(HERE / lang)
            print(f"{lang}: {len(set(t.missing))} text(s) still English, names without a translation: {sorted(t.names.missing)}")
