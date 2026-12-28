"""i18n_extract.py -- every text Studio can show, for translating.

    python studio/tools/i18n_extract.py                 how many, per source
    python studio/tools/i18n_extract.py --missing ru    those without a translation, as JSON
    ... --console                                         the same for the console's lines (console.json)

Texts with changing parts come out as templates ("{1} of {2} clips"; see
studio/i18n.py). A part that is one of a few fixed words ("clip" / "clips")
gives one text per word instead of a blank.
"""

from __future__ import annotations

import ast
import itertools
import json
import re
import subprocess
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from studio.tools.i18n_mark import blank  # noqa: E402

GAP = object()                    # a changing part
Parts = Tuple                     # of str | GAP
MOST = 24                         # variants of one text before its choices become blanks

HELP = ["dependency/beginner_help.json", "dependency/depthedit_help.json", "dependency/inpaint_help.json",
        "dependency/merge_help.json", "dependency/scenecut_help.json", "dependency/splatter_help.json",
        "depthcrafter/help_content.json"]


def join(*alts: List[Parts]) -> Optional[List[Parts]]:
    n = 1
    for a in alts:
        n *= len(a)
    if n > MOST:
        return None
    return [tuple(itertools.chain(*c)) for c in itertools.product(*alts)]


def template(parts: Parts) -> str:
    out, n, last_gap = "", 0, False
    for p in parts:
        if p is GAP:
            if not last_gap:
                n += 1
                out += "{%d}" % n
            last_gap = True
        elif p:
            out += p
            last_gap = False
    return out if n < 10 else ""


def is_text(s: str) -> bool:
    """Prose or a label, not a key, path, filter or colour."""
    s = s.strip()
    bare = re.sub(r"\{\d\}", "", s)
    if not re.search(r"[A-Za-z]{2}", bare) or len(bare) < 2:
        return False
    if re.match(r"^(#|qrc:|file:|https?://|--?[a-z]|\.|\\|/|[a-z]+=|image://|Theme\.)", s):
        return False
    if re.search(r"(\(\?|\\[dwsb.]|\[\^|::|==|__|\w+=\w+:\w+=|</?[a-z]+ [a-z]+=)", s) and " " not in s:
        return False
    if " " in bare.strip():
        return True
    return bool(re.match(r"^[^A-Za-z]*[A-Z][a-z]+[^_=/\\]*$", bare)) and not re.search(r"[a-z][A-Z]|\.\w{2,4}$", bare)


# ---- QML ---------------------------------------------------------------------
class Js:
    """The string sums in a QML file: "a " + x + (y ? " b" : " c")."""

    def __init__(self, src: str):
        self.src, self.b = src, blank(src)

    def strings(self):
        for m in re.finditer(r'"_*"|\'_*\'|`_*`', self.b):
            yield m.start(), m.end()

    def _skip(self, i: int, step: int) -> int:
        while 0 <= i < len(self.b) and self.b[i].isspace():
            i += step
        return i

    def _match(self, i: int) -> int:
        pairs, depth = {"(": ")", "[": "]", "{": "}"}, 0
        while i < len(self.b):
            if self.b[i] in "([{":
                depth += 1
            elif self.b[i] in ")]}":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        return len(self.b)

    def _match_back(self, i: int) -> int:
        depth = 0
        while i >= 0:
            if self.b[i] in ")]}":
                depth += 1
            elif self.b[i] in "([{":
                depth -= 1
                if depth == 0:
                    return i
            i -= 1
        return 0

    def operand_end(self, i: int) -> int:
        """The end of the primary (with its calls and members) at i."""
        b = self.b
        while i < len(b) and b[i] in "!-+~":
            i = self._skip(i + 1, 1)
        if i < len(b) and b[i] in "\"'`":
            i = b.index(b[i], i + 1) + 1
        elif i < len(b) and b[i] in "([{":
            i = self._match(i)
        else:
            m = re.compile(r"[\w$.]+").match(b, i)
            i = m.end() if m else i + 1
        while True:
            j = i
            if j < len(b) and b[j] in "([":
                i = self._match(j)
                continue
            m = re.compile(r"\s*\.\s*[A-Za-z_$][\w$]*").match(b, j)
            if m:
                i = m.end()
                continue
            return i

    def operand_start(self, i: int) -> int:
        """The start of the primary that ends just before i."""
        b = self.b
        while True:
            i = self._skip(i - 1, -1)
            if b[i] in ")]}":
                i = self._match_back(i)
                k = i - 1
                if k >= 0 and (b[k].isalnum() or b[k] in "_$)]"):
                    i = k + 1
                    continue
            elif b[i] in "\"'`":
                i = b.rindex(b[i], 0, i)
            else:
                while i >= 0 and (b[i].isalnum() or b[i] in "_$."):
                    i -= 1
                i += 1
            k = self._skip(i - 1, -1)
            if b[k] == "." or b[i] == ".":
                i = k if b[k] == "." else i
                continue
            return i

    def chain(self, start: int, stop: int = -1) -> Tuple[int, int, List[Tuple[int, int]]]:
        """The whole + chain round the operand at start."""
        b, s = self.b, start
        while True:
            k = self._skip(s - 1, -1)
            if stop < 0 and k > 0 and b[k] == "+" and b[k - 1] != "+":
                s = self.operand_start(k)
            else:
                break
        ops, i = [], s
        while True:
            e = self.operand_end(i)
            # a * b and the like inside the sum are part of the same (unknown) operand
            while re.compile(r"\s*[*/%-]\s*(?![/*])").match(b, e):
                e = self.operand_end(self._skip(re.compile(r"\s*[*/%-]\s*").match(b, e).end(), 1))
            ops.append((i, e))
            k = self._skip(e, 1)
            if k < len(b) and b[k] == "+" and b[k + 1] not in "+=" and (stop < 0 or k < stop):
                i = self._skip(k + 1, 1)
            else:
                return s, e, ops

    def literal(self, i: int, e: int) -> str:
        body = self.src[i + 1:e - 1]
        if self.src[i] == "`":
            return ""
        return re.sub(r"\\(u[0-9A-Fa-f]{4}|.)", lambda m: chr(int(m.group(1)[1:], 16)) if len(m.group(1)) == 5 else
                      {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), body, flags=re.S)

    def value(self, i: int, e: int, used: set) -> Optional[List[Parts]]:
        """The variants of the expression in [i, e); None if it holds no known text."""
        b = self.b
        i = self._skip(i, 1)
        while e > i and b[e - 1].isspace():
            e -= 1
        q = self._top(i, e, "?")
        if q >= 0:
            c = self._colon(q + 1, e)
            if c < 0:
                return None
            left, right = self.value(q + 1, c, used), self.value(c + 1, e, used)
            if left is None and right is None:
                return None
            both = (left or [(GAP,)]) + (right or [(GAP,)])
            return both if len(both) <= MOST else None
        if self._top(i, e, "|&=<>,") >= 0:
            return None
        s, end, ops = self.chain(i, e)
        if end < e:
            return None
        if len(ops) == 1:
            a, z = ops[0]
            if b[a] in "\"'":
                if b.index(b[a], a + 1) + 1 != z:
                    return None
                used.add(a)
                return [(self.literal(a, z),)]
            if b[a] == "(" and self._match(a) == z:
                return self.value(a + 1, z - 1, used)
            return None
        alts, known = [], False
        for a, z in ops:
            mine: set = set()
            v = self.value(a, z, mine)
            if v is not None:
                trial = join(*alts, v)
                if trial is None:
                    v = None
                else:
                    known = True
                    used |= mine
            alts.append(v or [(GAP,)])
        return join(*alts) if known else None

    def _top(self, i: int, e: int, chars: str) -> int:
        depth = 0
        while i < e:
            c = self.b[i]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            elif depth == 0 and c in chars and not (c == "?" and self.b[i + 1] in ".?"):
                return i
            i += 1
        return -1

    def _colon(self, i: int, e: int) -> int:
        depth = nest = 0
        while i < e:
            c = self.b[i]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            elif depth == 0 and c == "?" and self.b[i + 1] not in ".?":
                nest += 1
            elif depth == 0 and c == ":":
                if nest == 0:
                    return i
                nest -= 1
            i += 1
        return -1

    def texts(self) -> List[str]:
        out, used = [], set()
        for i, _e in self.strings():
            if i in used:
                continue
            # outward while the sum sits in brackets that are an operand themselves
            s, e, _ = self.chain(i)
            while True:
                p = self._open(s)
                if p < 0 or self.b[p] != "(" or (p and (self.b[p - 1].isalnum() or self.b[p - 1] in "_$)")):
                    break
                z = self._match(p)
                s2, e2, ops = self.chain(p)
                if len(ops) < 2:
                    break
                s, e = s2, e2
            mine: set = set()
            v = self.value(s, e, mine)
            if v is None or i not in mine:
                used.add(i)
                q = self.b.index(self.b[i], i + 1) + 1
                out.append(self.literal(i, q))
                if v is None:
                    continue
            used |= mine
            out += [template(p) for p in v]
        return out

    def _open(self, i: int) -> int:
        depth = 0
        i -= 1
        low = max(0, i - 4000)
        while i >= low:
            if self.b[i] in ")]}":
                depth += 1
            elif self.b[i] in "([{":
                if depth == 0:
                    return i
                depth -= 1
            elif self.b[i] == ";" and depth == 0:
                return -1
            i -= 1
        return -1


# ---- Python ------------------------------------------------------------------
class Py:
    def __init__(self, src: str):
        self.tree = ast.parse(src)
        self.out: List[str] = []

    def value(self, n: ast.AST, rest: list) -> Optional[List[Parts]]:
        """The variants of n; the sub-expressions left as blanks go to rest."""
        if isinstance(n, ast.Constant):
            return [(n.value,)] if isinstance(n.value, str) else None
        if isinstance(n, ast.IfExp):
            r2: list = []
            a, b = self.value(n.body, r2), self.value(n.orelse, r2)
            if a is None and b is None:
                return None
            rest += r2 + [n.test] + ([n.body] if a is None else []) + ([n.orelse] if b is None else [])
            return (a or [(GAP,)]) + (b or [(GAP,)])
        if isinstance(n, ast.JoinedStr):
            alts = []
            for v in n.values:
                inner = v.value if isinstance(v, ast.FormattedValue) else v
                alts.append(self._part(inner, alts, rest))
            return join(*alts)
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            r2 = []
            a, b = self.value(n.left, r2), self.value(n.right, r2)
            if a is None and b is None:
                return None
            both = join(a or [(GAP,)], b or [(GAP,)])
            if both is not None:
                rest += r2 + ([n.left] if a is None else []) + ([n.right] if b is None else [])
            return both
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod):
            left = self.value(n.left, rest)
            if left and len(left) == 1 and len(left[0]) == 1 and isinstance(left[0][0], str):
                rest.append(n.right)
                bits = re.split(r"%[-+0 #]*[\d*]*(?:\.\d+)?[sdfgirx]", left[0][0].replace("%%", "\0"))
                return [tuple(x for b in bits for x in (b.replace("\0", "%"), GAP))[:-1]]
            return None
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "format":
            left = self.value(n.func.value, rest)
            if left and len(left) == 1 and len(left[0]) == 1:
                rest += n.args + [k.value for k in n.keywords]
                bits = re.split(r"\{[^{}]*\}", left[0][0])
                return [tuple(x for b in bits for x in (b, GAP))[:-1]]
        return None

    def _part(self, inner, alts, rest):
        r2: list = []
        v = self.value(inner, r2)
        if v is not None and join(*alts, v) is not None:
            rest += r2
            return v
        rest.append(inner)
        return [(GAP,)]

    def walk(self, n: ast.AST) -> None:
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = n.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                body = body[1:]
            for c in body:
                self.walk(c)
            return
        if isinstance(n, ast.Call):
            f = n.func
            owner = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else ""
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if "log" in owner.lower() or name in ("print", "getLogger", "add_argument", "compile", "ArgumentParser") \
                    or owner in ("re", "ctypes", "warnings"):
                return
        rest: list = []
        v = self.value(n, rest) if isinstance(n, ast.expr) else None
        if v is not None:
            self.out += [template(p) for p in v]
            for r in rest:
                self.walk(r)
            return
        for c in ast.iter_child_nodes(n):
            self.walk(c)

    def texts(self) -> List[str]:
        self.walk(self.tree)
        return self.out


# ---- all of it ---------------------------------------------------------------
def tracked(*globs: str) -> List[str]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", *globs], cwd=REPO, capture_output=True, text=True).stdout.split("\n")
    return [f for f in out if f and "/tests/" not in f and "/tools/" not in f and (REPO / f).exists()]


#: Python whose texts never reach the window: vendored models, native drivers.
NOT_SHOWN = re.compile(r"(^|/)(sam3|vendor|third_party|quest_display|quest_render|platform_win|taskbar_win"
                       r"|sr_display|hibit_display|child_procs|legacy|no_console|ui_watchdog|i18n)")


def collect() -> "OrderedDict[str, List[str]]":
    """text -> the files it comes from."""
    found: "OrderedDict[str, List[str]]" = OrderedDict()

    def add(text: str, where: str) -> None:
        text = text.strip()
        if is_text(text) and where not in found.setdefault(text, []):
            found[text].append(where)

    for f in tracked("studio/qml/*.qml", "studio/qml/*.js"):
        for t in Js((REPO / f).read_text(encoding="utf-8")).texts():
            add(t, f)
    for f in tracked("studio/*.py", "core/*.py"):
        if not NOT_SHOWN.search(f):
            for t in Py((REPO / f).read_text(encoding="utf-8")).texts():
                add(t, f)
    for f in HELP:
        def walk(x):
            if isinstance(x, str):
                add(x, f)
            elif isinstance(x, (dict, list)):
                for y in (x.values() if isinstance(x, dict) else x):
                    walk(y)
        walk(json.loads((REPO / f).read_text(encoding="utf-8")))
    return found


# ---- the console ---------------------------------------------------------------
#: Whose log lines reach Studio's console; vendored models keep their own English.
CONSOLE = ("studio/*.py", "core/*.py", "pipelines/*.py", "depthcrafter/*.py")
NOT_CONSOLE = re.compile(r"(^|/)(sam3|vendor|third_party)/|/i18n")
_LEVELS = {"info", "warning", "warn", "error", "exception", "critical", "log"}


class Console(Py):
    """The lines a file logs (INFO and up) or prints, and its progress bars' names."""

    def lines(self) -> List[str]:
        named: Dict[str, List[ast.AST]] = {}         # error_msg = f"..."; logger.error(error_msg)
        for n in ast.walk(self.tree):
            if isinstance(n, (ast.Assign, ast.AugAssign)):
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                    if isinstance(t, ast.Name):
                        named.setdefault(t.id, []).append(n.value)
        for n in ast.walk(self.tree):
            if not isinstance(n, ast.Call):
                continue
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            owner = ast.unparse(f.value).lower() if isinstance(f, ast.Attribute) else ""
            shown = []
            if name in _LEVELS and (re.search(r"log", owner) or owner == "out"):
                shown = n.args[1:2] if name == "log" else n.args[:1]
            elif name == "print" and not owner:
                shown = n.args[:1] if len(n.args) == 1 else []
            elif name == "draw_progress_bar":
                shown = [k.value for k in n.keywords if k.arg in ("prefix", "suffix")]
            elif name == "tqdm":
                shown = [k.value for k in n.keywords if k.arg == "desc"]
            if name in _LEVELS and shown:            # "%s", "offered" if on else "not offered"
                for a in n.args:
                    if a is not shown[0] and isinstance(a, ast.IfExp):
                        self._line(a, percent=False)
            for a in shown:
                for v in named.get(a.id, []) if isinstance(a, ast.Name) else [a]:
                    self._line(v, percent=name in _LEVELS and len(n.args) > 1)
        return self.out

    def _line(self, a: ast.AST, percent: bool) -> None:
        for parts in self.value(a, []) or []:
            if percent:                              # logger.info("%s of %d", a, b)
                parts = tuple(x for p in parts for x in (self._percent(p) if isinstance(p, str) else (p,)))
            row: list = []
            for p in parts + ("\n",):                # a line of its own each: so they reach the window
                if not isinstance(p, str):
                    row.append(p)
                    continue
                for i, bit in enumerate(p.split("\n")):
                    if i:
                        self.out.append(template(tuple(row)))
                        row = []
                    if bit:
                        row.append(bit)

    @staticmethod
    def _percent(s: str) -> Parts:
        bits = re.split(r"%[-+0 #]*[\d*]*(?:\.\d+)?[sdfgirx]", s.replace("%%", "\0"))
        return tuple(x for b in bits for x in (b.replace("\0", "%"), GAP))[:-1]


def collect_console() -> "OrderedDict[str, List[str]]":
    found: "OrderedDict[str, List[str]]" = OrderedDict()
    for f in tracked(*CONSOLE):
        if NOT_CONSOLE.search(f):
            continue
        for t in Console((REPO / f).read_text(encoding="utf-8-sig")).lines():
            t = t.strip()
            if re.search(r"[A-Za-z]{3}", re.sub(r"\{\d\}", "", t)) and f not in found.setdefault(t, []):
                found[t].append(f)
    return found


def translated(code: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for p in sorted((REPO / "studio" / "languages" / code).glob("*.json")):
        out.update(json.loads(p.read_text(encoding="utf-8")))
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    found = collect_console() if "--console" in sys.argv else collect()
    if "--missing" in sys.argv:
        have = translated(sys.argv[sys.argv.index("--missing") + 1])
        print(json.dumps({t: w for t, w in found.items() if t not in have}, ensure_ascii=False, indent=1))
        return 0
    per: Dict[str, List[int]] = {}
    for t, w in found.items():
        c = per.setdefault(w[0], [0, 0])
        c[0] += 1
        c[1] += len(t.split())
    for f, (n, words) in sorted(per.items(), key=lambda x: -x[1][1]):
        print(f"{n:5} {words:6}  {f}")
    print(f"{len(found)} texts, {sum(len(t.split()) for t in found)} words")
    return 0


if __name__ == "__main__":
    sys.exit(main())
