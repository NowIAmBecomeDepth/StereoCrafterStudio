"""The Depth Map Editor's side panel holds what is in it (user, 2026-12-24: "this area in depth map editor is cut off"): under
Liquid Glass (wider capitals, deeper margins) and without, on every tab, with the mask acting on depth each way, nothing drawn
in a card runs past the card's own margins. Offscreen, no clip, no GPU.

    python check_depthedit_fit.py [folder for pictures]

A process a look. "glass" is Liquid Glass's measures only: opening this editor on the real thing crashes a harness that drives it
(settled 2026-12-14: never Studio itself), so what it looks like is for the eye.
"""
import subprocess, sys
if "--look" not in sys.argv:
    runs = [subprocess.Popen([sys.executable, __file__, *sys.argv[1:], "--look", k]) for k in ("glass", "plain")]
    sys.exit(max(abs(r.wait()) for r in runs))
GLASS = sys.argv[sys.argv.index("--look") + 1] == "glass"
del sys.argv[sys.argv.index("--look"):]
import shutil as _sh
import tempfile as _tf
from pathlib import Path as _P

# Liquid Glass's measures on pages copied to a temp folder: its type, letter spacing, margins and titles, without the glass
_qml = _P(_tf.mkdtemp(prefix="de_fit_")) / "qml"
_sh.copytree(_P(__file__).resolve().parents[2] / "qml", _qml)
if GLASS:
    for _f, _pairs in {
            "Theme.qml": [("property bool appleType: liquid ", "property bool appleType: true "),
                          ("property bool liquidTitles: liquid\n", "property bool liquidTitles: true\n"),
                          ("property bool sectionTitleCaps: liquidTitles", "property bool sectionTitleCaps: true"),
                          ("property int sectionInset: liquid ? 24 : 14", "property int sectionInset: 24"),
                          ("property int gap: liquid ? 14 : 10", "property int gap: 14")],
            "AccentButton.qml": [("property bool glassCaps: liquidOn || faceOn", "property bool glassCaps: true")]}.items():
        _t = (_qml / "Studio" / _f).read_text(encoding="utf-8")
        for _a, _b in _pairs:
            assert _t.count(_a) == 1, (_f, _a)
            _t = _t.replace(_a, _b)
        (_qml / "Studio" / _f).write_text(_t, encoding="utf-8")
from PySide6.QtQml import QQmlEngine
_add = QQmlEngine.addImportPath
QQmlEngine.addImportPath = lambda e, p: _add(e, str(_qml) if _P(p).name == "qml" else p)

from _send_back_rig import *

SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
shell = objs["Shell"]
objs["DepthEdit"].ensureLoaded()
until(lambda: objs["DepthEdit"].property("state").get("ready"), 60)
show(4)
stage.property("pages").property(4).toQObject().setProperty("tool", 1); pump(1.0)
rail = one(win.contentItem(), "deRail")
de = objs["DepthEdit"]


def over():
    """(name, how far past the card's right margin) of every visible item in a card that has a margin to keep."""
    inset = 24 if GLASS else 14
    out = []
    for c in find_all(rail, lambda c: c.isVisible() and c.width() > 0):
        kind = c.metaObject().className()
        if not any(k in kind for k in ("Btn", "AccentButton", "DePathBox", "PathBox", "ProgressBar", "RowLayout", "Flow", "Dropdown")):
            continue
        right = c.mapToItem(rail, QPointF(c.width(), 0)).x()
        if right > rail.width() - inset + 1.0:
            out.append((c.objectName() or str(c.property("text") or kind)[:40], round(right - (rail.width() - inset), 1)))
    # their row stretches with them: name what stretched it
    return sorted(out, key=lambda o: -o[1])


def shoot(name):
    if SHOTS:
        win.setHeight(1500); pump(0.6)
        os.makedirs(SHOTS, exist_ok=True)
        win.grabWindow().save(os.path.join(SHOTS, name + ".png"))


if GLASS:       # the user's screenshot (2026-12-24, 150 %): Save Project 137 wide, Render Edited Depth 194
    de.setVar("page", "Output"); pump(0.5)
    wide = {str(b.property("text")): round(b.property("implicitWidth")) for b in find_all(rail, lambda c: c.property("op") is not None)}
    check("the buttons are as wide as Liquid Glass's", abs(wide["Save Project"] - 137) <= 3 and abs(wide["Render Edited Depth"] - 194) <= 3, str(wide))
check("the editor's panel is on screen", rail is not None
      and until(lambda: de.property("state").get("ready") and de.property("state").get("page"), 60))
look = "Liquid Glass" if GLASS else "Minimalist"
for tab in ("Segment", "Layer", "Gradient", "Global", "Output"):
    de.setVar("page", tab); pump(0.4)
    got = over()
    check(f"{look}, {tab}: all inside the card", not got, str(got[:6]))
    if tab == "Layer":
        keys = one(rail, "deKeyStatus")
        check(f"{look}: the keys' line reads whole", keys is not None and not keys.property("truncated"), str(keys and keys.property("text")))
    shoot(f"{look} {tab}".replace(" ", "_"))
de.setVar("page", "Layer")
for mode in [m for m in (de.property("choices").get("mode") or []) if m != "Alter"]:
    de.setControl("mode", mode); pump(0.4)
    got = over()
    check(f"{look}, Layer ({mode}): all inside the card", not got, str(got[:6]))
    shoot(f"{look} Layer {mode}".replace(" ", "_"))
_sh.rmtree(_qml.parent, ignore_errors=True)
finish()
