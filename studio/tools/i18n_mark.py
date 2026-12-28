"""i18n_mark.py -- put Tr.t() round every text the QML draws.

    python studio/tools/i18n_mark.py            mark
    python studio/tools/i18n_mark.py --check    exit 1 if something is unmarked

Every ``text:`` of a Text item (or of a component made from one), the titles
of windows and file dialogs, placeholders and TextMetrics. Marked text is left
alone, so it can be run again after a merge.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

QML = Path(__file__).resolve().parents[1] / "qml" / "Studio"
SINKS = {"Text": {"text"}, "TextMetrics": {"text"}, "FileDialog": {"title"}, "FolderDialog": {"title"},
         "Window": {"title"}, "ApplicationWindow": {"title"}, "TextField": {"placeholderText"},
         "ToolTip": set()}
#: Expressions that are an icon, or a user's own name or path.
SKIP = re.compile(r"^(Theme\.icon\b.*|modelData\.glyph|glyph|[\w.]*\.glyph|root\.glyph)$")


def blank(src: str) -> str:
    """Same length, with comments and the insides of strings blanked."""
    out: List[str] = []
    i, n = 0, len(src)
    last = ""
    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
        elif src.startswith("/*", i):
            j = src.index("*/", i) + 2
            out.append(re.sub(r"[^\n]", " ", src[i:j]))
        elif c in "\"'`" or (c == "/" and last in "(,=:[!&|?{};"):
            j = i + 1
            klass = False
            while src[j] != c or klass:
                if c == "/" and src[j] in "[]":
                    klass = src[j] == "["
                j += 2 if src[j] == "\\" else 1
            j += 1
            out.append(c + "_" * (j - i - 2) + c)
            last = "_"
        else:
            out.append(c)
            j = i + 1
            if not c.isspace():
                last = c
        i = j
    return "".join(out)


def expression_end(b: str, start: int) -> int:
    """Where the binding's expression starting at ``start`` ends."""
    depth, i = 0, start
    while i < len(b):
        c = b[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif c == ";" and depth == 0:
            break
        elif c == "\n" and depth == 0 and b[start:i].strip():
            before, after = b[start:i].rstrip(), b[i:].lstrip()
            if not (re.search(r"(\+|\?|:|&&|\|\||=>|[=<>*/,-])$", before) or re.match(r"(\+|\?|:|&&|\|\||\.|[=<>*-])", after)):
                break
        i += 1
    return start + len(b[start:i].rstrip())


def bases(sources: Dict[Path, str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for path, b in sources.items():
        m = re.search(r"^\s*([A-Z][\w.]*)\s*\{", b, re.M)
        if m:
            out[path.stem] = m.group(1)
        for m in re.finditer(r"component\s+(\w+)\s*:\s*([\w.]+)", b):
            out[m.group(1)] = m.group(2)
    return out


def root_type(name: Optional[str], base: Dict[str, str]) -> str:
    seen = set()
    while name and name not in SINKS and name in base and name not in seen:
        seen.add(name)
        name = base[name]
    return name or ""


_SCAN = re.compile(r"(?:\b([A-Za-z_][\w.]*)[ \t]*(?:on[ \t]+[\w.]+[ \t]*)?)?\{|\}|(?<![\w.])(text|placeholderText|title)[ \t]*:", re.M)


def sites(src: str, base: Dict[str, str]) -> List[Tuple[int, int, str]]:
    b = blank(src)
    stack: List[Optional[str]] = []
    out = []
    for m in _SCAN.finditer(b):
        if m.group(0) == "}":
            if stack:
                stack.pop()
        elif m.group(2):
            line = b[b.rfind("\n", 0, m.start()) + 1:m.start()]
            if re.search(r"\bproperty\b", line) or not stack:
                continue
            if m.group(2) not in SINKS.get(root_type(stack[-1], base), ()):
                continue
            start = m.end() + len(b[m.end():]) - len(b[m.end():].lstrip())
            end = expression_end(b, start)
            out.append((start, end, src[start:end]))
        else:
            stack.append(m.group(1))
    return out


def mark(src: str, base: Dict[str, str]) -> Tuple[str, int]:
    n = 0
    for start, end, expr in reversed(sites(src, base)):
        if expr.startswith(("Tr.t(", "Tr.log(", "box.boxText(Tr.t(")) or SKIP.match(expr) or expr in ('""', "text"):
            continue
        if re.fullmatch(r'"(?:[^"\\A-Za-z]|\\u[0-9A-Fa-f]{4})*"', expr):
            continue
        new = f"Tr.t((() => {expr})())" if expr.startswith("{") else f"Tr.t({expr})"
        src = src[:start] + new + src[end:]
        n += 1
    return src, n


def main() -> int:
    check = "--check" in sys.argv
    files = sorted(QML.glob("**/*.qml"))
    text = {p: p.read_bytes().decode("utf-8") for p in files}
    base = bases({p: blank(t) for p, t in text.items()})
    total = 0
    for path, src in text.items():
        new, n = mark(src, base)
        if n:
            total += n
            print(f"{path.name}: {n}")
            if not check:
                path.write_bytes(new.encode("utf-8"))
    print(f"{total} {'unmarked' if check else 'marked'}")
    return 1 if check and total else 0


if __name__ == "__main__":
    sys.exit(main())
