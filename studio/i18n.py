"""i18n.py -- Studio in other languages.

The code keeps its English everywhere: settings, sidecars, job records, the
log file and every comparison use it. Text is translated where it is DRAWN --
QML passes it through ``Tr.t()`` (qml/Studio/Tr.qml), Python's few native
texts (notifications) through ``tr()``.

A language is ``languages/<code>/*.json``: ``{"English": "translation"}``.
An English text with changing parts is a template: ``"{1} of {2} clips"``.
The drawn sentence is matched against it, so the code that builds it (an
f-string, a QML ``"a " + b``) needs no change. In the translation the blanks
may move, and ``{1|клип|клипа|клипов}`` picks the word for the number in blank 1.

The console window's lines go through ``log()`` (``Tr.log``): the same texts plus
``console.json``, which is kept out of the pages' own lookups. Only the drawing
is translated: the log file and what is copied stay English.

Anything without a translation shows in English. Templates and texts are
collected from the source by ``tools/i18n_extract.py``.
"""

from __future__ import annotations

import json
import logging
import re
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Property, QObject, Signal, Slot

logger = logging.getLogger("studio.i18n")

LANGUAGES_DIR = Path(__file__).resolve().parent / "languages"
#: The user's own tools' texts (git-ignored, not released): <code>/*.json, read only where the folder is.
PERSONAL_DIR = LANGUAGES_DIR.parents[1] / "personal" / "languages"

#: code -> its own name, as the setting lists it.
LANGUAGES = {"en": "English", "ru": "Русский", "it": "Italiano", "es": "Español"}

_BLANK = re.compile(r"\{(\d)\}")
_PLURAL = re.compile(r"\{(\d)\|([^{}]*)\}")
_WORD = re.compile(r"[A-Za-z]+")
#: What a blank may hold in a template with too few letters of its own to be
#: recognised by ("{1} of {2}" must not take a clip called "Lord of Rings").
_NUMERIC = r"[\s\d.,:%×x+\-–−~≈/]*\d[\s\d.,:%×x+\-–−~≈/]*"
_FEW_LETTERS = 8
#: ... and in the console, whose lines are sentences ("Moved {1} to {2}").
_FEW_LETTERS_CONSOLE = 4
_SEPARATORS = re.compile(r"(\n+|\s+·\s+|(?<=[.!?…])\s+(?=[A-Z0-9\"'(]))")
_CACHE_SIZE = 6000
#: The console's own texts, read only once the console draws a line.
CONSOLE_FILE = "console.json"
_TRACEBACK = "Traceback (most recent call last)"


def _plural_ru(number: float) -> int:
    if number != int(number):
        return 1                                   # 1,5 клипа
    n = abs(int(number))
    if n % 10 == 1 and n % 100 != 11:
        return 0
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return 1
    return 2


_PLURALS = {"ru": _plural_ru}


def _number(text: str) -> float:
    found = re.search(r"\d+(?:[.,]\d+)?", text.replace("\u00a0", "").replace(",", "") if "," in text else text)
    return float(found.group().replace(",", ".")) if found else 0.0


class Catalogue:
    """One language: exact texts, and templates for the texts with blanks."""

    def __init__(self, code: str, entries: Dict[str, str], console: frozenset = frozenset()):
        self.code = code
        self._console_keys = console               # the console's own texts among them
        self.plural = _PLURALS.get(code, lambda n: 0 if n == 1 else 1)
        self.exact: Dict[str, str] = {}
        self.upper: Dict[str, str] = {}
        self._by_word: Dict[str, List[Tuple[int, re.Pattern, List[int], str]]] = {}
        self._cache: "OrderedDict[str, str]" = OrderedDict()
        self.misses: Optional[set] = None          # a set collects what had no translation (checks)
        templates = []
        for english, translated in entries.items():
            if not translated:
                continue
            if _BLANK.search(english):
                templates.append((english, translated))
            else:
                key = english.strip()
                self.exact[key] = translated.strip()
                self.upper.setdefault(key.upper(), translated.strip().upper())
        self._index(templates)

    @classmethod
    def load(cls, code: str, folder: Path = LANGUAGES_DIR, console: bool = False) -> "Catalogue":
        entries: Dict[str, str] = {}
        paths = [p for p in sorted((folder / code).glob("*.json")) if console or p.name != CONSOLE_FILE]
        if folder == LANGUAGES_DIR:
            paths += sorted((PERSONAL_DIR / code).glob("*.json"))
        own: frozenset = frozenset()
        for path in paths:
            try:
                read = json.loads(path.read_text(encoding="utf-8"))
                entries.update(read)
                if path.name == CONSOLE_FILE:
                    own = frozenset(read)
            except (OSError, ValueError):
                logger.exception("Could not read the language file %s", path)
        return cls(code, entries, own)

    # ---- templates --------------------------------------------------------
    def _index(self, templates: List[Tuple[str, str]]) -> None:
        count: Dict[str, int] = {}
        prepared = []
        for english, translated in templates:
            few = _FEW_LETTERS_CONSOLE if english in self._console_keys else _FEW_LETTERS
            english, translated = english.strip(), translated.strip()
            parts = _BLANK.split(english)
            letters = sum(len(w) for lit in parts[::2] for w in _WORD.findall(lit))
            if not letters:
                continue
            blank = "(.+?)" if letters >= few else f"({_NUMERIC})"
            pattern, order, words = "", [], set()
            for i, part in enumerate(parts):
                if i % 2:
                    pattern += blank
                    order.append(int(part))
                    continue
                pattern += re.escape(part)
                for m in _WORD.finditer(part):
                    # a word touching a blank may be longer on screen ("clip{1}")
                    if (m.start() == 0 and i > 0) or (m.end() == len(part) and i < len(parts) - 1):
                        continue
                    words.add(m.group())
            prepared.append((letters, re.compile(pattern, re.S), order, translated, words))
            for w in words:
                count[w] = count.get(w, 0) + 1
        for letters, pattern, order, translated, words in prepared:
            key = min(words, key=lambda w: (count[w], -len(w))) if words else ""
            self._by_word.setdefault(key, []).append((letters, pattern, order, translated))

    def _template(self, text: str, depth: int) -> Optional[str]:
        found = list(self._by_word.get("", ()))
        for word in set(_WORD.findall(text)):
            found += self._by_word.get(word, ())
        for _letters, pattern, order, translated in sorted(found, key=lambda t: -t[0]):
            m = pattern.fullmatch(text)
            if m is None:
                continue
            values = dict(zip(order, m.groups()))

            def word_for(p: re.Match) -> str:
                forms = p.group(2).split("|")
                return forms[min(self.plural(_number(values.get(int(p.group(1)), ""))), len(forms) - 1)]

            out = _PLURAL.sub(word_for, translated)
            return _BLANK.sub(lambda b: self._text(values.get(int(b.group(1)), ""), depth + 1), out)
        return None

    # ---- lookup -----------------------------------------------------------
    def text(self, text: str) -> str:
        """``text`` in this language; itself where it has no translation."""
        hit = self._cache.get(text)
        if hit is not None:
            self._cache.move_to_end(text)
            return hit
        out = self._text(text, 0)
        self._cache[text] = out
        if len(self._cache) > _CACHE_SIZE:
            self._cache.popitem(last=False)
        return out

    def _text(self, text: str, depth: int) -> str:
        core = text.strip()
        if not core or not _WORD.search(core):
            return text
        out = self.exact.get(core)
        if out is None and core.isupper() and len(core) > 1:
            out = self.upper.get(core)
        if out is None and self.exact.get(core + ":", "").endswith(":"):
            out = self.exact[core + ":"][:-1]          # a dial's caption: the setting's name without its colon
        if out is None and core.endswith(":") and core[:-1] in self.exact:
            out = self.exact[core[:-1]] + ":"          # a name heading a line of its own (the folders in a hover help)
        if out is None and core + "..." in self.exact:
            out = self.exact[core + "..."].rstrip(".…")   # a menu item's row in Settings: without its dots
        if out is None and depth < 4:
            out = self._template(core, depth)
            if out is None:
                pieces = _SEPARATORS.split(core)
                if len(pieces) > 1:
                    out = self._pieces(pieces, depth)
        if out is None:
            if self.misses is not None:
                self.misses.add(core)
            return text
        if core is text or core == text:
            return out
        start = text.index(core)
        return text[:start] + out + text[start + len(core):]


    def _pieces(self, pieces: List[str], depth: int) -> str:
        """Texts put together from several: the longest known run at a time, then sentence by sentence."""
        out, i = [], 0
        while i < len(pieces):
            if i % 2 == 0:
                for end in range(len(pieces), i + 1, -2):
                    hit = self.exact.get("".join(pieces[i:end]).strip())
                    if hit is not None:
                        out.append(hit); i = end
                        break
                else:
                    out.append(self._text(pieces[i], depth + 1)); i += 1
            else:
                out.append(pieces[i]); i += 1
        return "".join(out)


_current: Optional[Catalogue] = None
_console: Optional[Catalogue] = None


def set_language(code: str) -> None:
    global _current, _console
    _console = None
    _current = Catalogue.load(code) if code in LANGUAGES and code != "en" else None


def tr(text: Any) -> Any:
    """For the few texts Python shows itself (Windows notifications)."""
    return _current.text(text) if _current is not None and isinstance(text, str) else text


def log(text: str) -> str:
    """A console line as the console window draws it. A traceback stays as it is."""
    global _console
    if _current is None or not text:
        return text
    if _console is None:
        _console = Catalogue.load(_current.code, console=True)
    head, mark, trace = text.partition(_TRACEBACK)
    return _console.text(head) + mark + trace


class Language(QObject):
    """The ``Lang`` context property behind Tr.qml."""

    changed = Signal()

    def __init__(self, code: str = "en", parent: Optional[QObject] = None):
        super().__init__(parent)
        self._code = "en"
        self.use(code)

    def use(self, code: str) -> None:
        code = code if code in LANGUAGES else "en"
        if code == self._code:
            return
        set_language(code)
        self._code = code
        self.changed.emit()

    code = Property(str, lambda self: self._code, notify=changed)

    @Slot(str, result=str)
    def text(self, text: str) -> str:
        return tr(text)

    @Slot(str, result=str)
    def log(self, text: str) -> str:
        return log(text)
