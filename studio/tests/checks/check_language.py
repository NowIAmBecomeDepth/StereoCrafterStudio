"""Settings > Appearance > Language: the whole window in another language, switched live and back.
Every page is walked in each language: nothing drawn is left in English (but names: codecs, models, keys), no text runs
out of its button, saved settings stay English, and English comes back exactly as it was. No GPU: Qt draws on the CPU.

`check_language.py ru views` the second half: every sub-tab, Settings section, dialog and all hover help.
`check_language.py ru modes` the third: Beginner Mode (its own names and hover help) and Auto Mode.
`check_language.py ru` one language; `STUDIO_UI_GRABS=<dir>` saves a picture of every page; `--list` prints what was
left in English."""
import hashlib, json, os, re, sys, tempfile, time
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
os.environ["QSG_RHI_PREFER_SOFTWARE_RENDERER"] = "1"
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); os.chdir(REPO)
sys.path.insert(0, str(Path(__file__).parent))
rec = REPO / "last_jobs.json"; h0 = (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None)
tmp = Path(tempfile.mkdtemp())
from studio.legacy import install; install()
import studio.settings_store as ss; ss.CONFIG_DIR = tmp / "config"
import core.ui.job_handoff as jh; jh._RECORD_PATH = str(tmp / "last_jobs.json")
import _fixtures
from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, QObject, QPointF, Q_ARG
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlProperty
from studio import app as A, i18n

GRABS = os.environ.get("STUDIO_UI_GRABS")
wanted = [a for a in sys.argv[1:] if a in i18n.LANGUAGES] or [c for c in i18n.LANGUAGES if c != "en"]
qapp = QGuiApplication(sys.argv)
engine, objs = A.build(qapp)
win = engine.rootObjects()[0]
win.show()
fails = []
def check(label, ok, extra=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label} {extra}", flush=True)
    if not ok: fails.append(label)
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 20); time.sleep(0.005)
def walk(it, out):
    for c in it.childItems(): out.append(c); walk(c, out)
    return out
def texts(root):
    """(item, text) of every Text drawn under root (not what is typed in a field)."""
    return [(c, c.property("text")) for c in walk(root, []) if c.inherits("QQuickText")
            and isinstance(c.property("text"), str) and c.property("text").strip()]

STAGES = ["DepthCrafter", "Splatting", "Inpainting", "Merging", "Extra"]
stage = [c for c in walk(win.contentItem(), []) if c.objectName() == "stage"][0]
def show(i):
    QMetaObject.invokeMethod(stage, "show", Q_ARG("QVariant", i), Q_ARG("QVariant", True)); pump(1.0)
def page(i): return stage.property("pages").property(i).toQObject()
def strings(v):
    if isinstance(v, str): return [v]
    return [t for x in (v.values() if isinstance(v, dict) else v) for t in strings(x)] if isinstance(v, (dict, list)) else []
def config():
    return {p.name: p.read_text(encoding="utf-8") for p in sorted((tmp / "config").glob("*.json"))}

#: Drawn the same in every language: names, units, keys, formats, codecs.
SAME = re.compile(r"^(?:[\W\d_]|[A-Z]:\\.*|Video Depth Anything (?:Small|Base|Large)|v(?=\d)|(?:Full|Half) (?:SBS|TB)|StereoCrafter|Studio|Depth ?Crafter|Video Depth Anything|DVD|SAM 3|DINOv3|ROSE|MiniMax(?:-Remover)?"
                  r"|Wan VACE|SVD|V[12]|VACE|(?:NVIDIA )?TensorRT|MMGP|HEVC|H\.26[45]|DNxHR|ProRes|NVENC|AV1|FFmpeg|CRF|SBS|TB|HDR|RGB|VRAM|GPU|CPU"
                  r"|RAM|GB|MB|fps|px|bit|Rec|PQ|FP8|FP16|INT8|Ctrl|Alt|Shift|Esc|Enter|Home|End|Space|Tab|F\d+|N/A|DaVinci Resolve"
                  r"|STEREOCRAFTER STUDIO|DEPTHCRAFTER|VDA|Seed|Torch Compile|ffmpeg|AutoShot|TransNetV2|OmniShotCut|model|sequential|main10_mp4|veryslow|auto|hires|lowres|hybrid|p7"
                  r"|[a-z]+(?:_[a-z]+)+"
                  r"|LightVAE(?: Pro| Lite)?|Hugging Face|Apache-2\.0\.|VIDEO DEPTH ANYTHING|Stable Video Diffusion|Wan|LCM|DNXHR|FP8 Math|RTX|StereoCrafter2|TB|YouTube|Italiano|Español|Quest|Meta|LoRA|AllTracker|SEA-RAFT|WAFT|\.?mp4|\.?mkv|x|s|h|m|ms|it|L|R|K|(?<![A-Za-z])[A-Z](?![A-Za-z])|[A-Z]:/\S*)+$")
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
SHAPES = {}
OURS = {}                 # code -> the texts only that language has
_set_language = i18n.set_language

def _collecting(code):
    """The catalogue loaded as always, and told to collect what it has no translation for."""
    _set_language(code)
    if i18n._current is not None: i18n._current.misses = set()
i18n.set_language = _collecting

def plain(t):
    """A text without its capitals, doubled spaces, closing dots and number: how a button or a legend redraws it."""
    return re.sub(r"[\s\d.,…:]+$", "", re.sub(r"\s+", " ", t.strip())).upper()

def drawn_ours(t, code):
    """Already in the language: one of its texts as it is, in capitals, with its blanks filled, or several in a row."""
    if code not in SHAPES:
        entries = {}
        for f in (i18n.LANGUAGES_DIR / code).glob("*.json"): entries.update(json.loads(f.read_text(encoding="utf-8")))
        known = {plain(v) for v in entries.values()}
        shapes = [re.sub(r"\\\{\d(?:\\\|.*?)?\\\}", ".+", re.escape(plain(v))) for v in entries.values()
                  if "{" in v and len(re.findall(r"[^\W\d_]", re.sub(r"\{.*?\}", "", v))) > 5]
        SHAPES[code] = known, re.compile("|".join(shapes))
    known, shapes = SHAPES[code]
    return plain(t) in known or bool(shapes.fullmatch(plain(t))) or all(
        plain(p) in known or not re.search(r"[^\W\d_]{3}", p) or SAME.match(p) for p in re.split(r"[:(),]", t))

def ours(code):
    if code not in OURS:
        entries = {}
        for f in (i18n.LANGUAGES_DIR / code).glob("*.json"): entries.update(json.loads(f.read_text(encoding="utf-8")))
        words = {x.strip() for x in entries}
        OURS[code] = {v.strip() for v in entries.values() if "{" not in v and re.search(r"[^\W\d_]{3}", v)} - words
    return OURS[code]

def foreign(t, codes=None):
    """Is this text in another language than English?"""
    return bool(CYRILLIC.search(t)) or any(t.strip() in ours(c) for c in codes or wanted)

def untranslated(t, shown=None):
    """Is this text still English? Russian: no Cyrillic in it. A language in Latin letters: the catalogue was asked for
    it, or for a sentence of it, and had nothing (a text never handed to the catalogue is the Russian run's to catch)."""
    shown = t if shown is None else shown
    if not re.search(r"[A-Za-z]{3}", t) or SAME.match(t): return False
    now = i18n._current
    if now is None: return False
    if now.code == "ru": return not CYRILLIC.search(shown)
    if drawn_ours(t, now.code): return False
    return t.strip() in now.misses or any(
        m in shown for m in now.misses if m.count(" ") > 1 and not SAME.match(m) and not re.search(r"[A-Z]:/", m) and not drawn_ours(m, now.code))

english = {}
for i, name in enumerate(STAGES):
    show(i); english[i] = [t for _c, t in texts(page(i))]
show(0); saved = config()

def spills(root):
    """Texts drawn past the right edge of the card they sit in."""
    out = {}
    for c, t in texts(root):
        if not c.isVisible() or c.property("opacity") == 0: continue
        card = c.parentItem()
        while card is not None and not re.match(r"(Fold)?Section_|GroupCard", card.metaObject().className()): card = card.parentItem()
        if card is None or c.property("paintedWidth") is None: continue
        w = c.property("paintedWidth"); x = c.mapToItem(card, QPointF(0, 0)).x()
        if x + w > card.width() + 1 or x < -1: out[t] = round(x + w - card.width())
    return out

def look(where, left, cut):
    for t, by in spills(win.contentItem()).items(): cut.setdefault(f"{t} (past its card by {by})", where)
    for c, t in texts(win.contentItem()):
        if not c.isVisible(): continue
        if untranslated(t): left.setdefault(t, where)
        if c.property("truncated") and not re.match(r"[A-Z]:\\", t): cut.setdefault(t, where)

from studio import hf_account  # noqa: E402
hf_account.whoami = lambda *a, **k: None          # nobody's account name in the pictures, and no network


def solid():
    """Drawn offscreen, a dialog's shadowed background (a layer) is left out and the page shows through its text: for the
    pictures, draw the background without its shadow."""
    for o in win.findChildren(QObject):
        if o.metaObject().className().startswith(("SettingsDialog", "EncodingDialog", "ModelsDialog")) and o.property("background") is not None:
            QQmlProperty(o.property("background"), "layer.enabled").write(False)

def views(code):
    """What the stage tabs alone don't show."""
    left, cut, tips = {}, {}, {}
    def tips_of(where):
        for c in [win, *win.findChildren(QObject)]:
            t = c.property("tip")
            if isinstance(t, str) and t.strip() and not t.rstrip().endswith(":"):      # a list still empty
                out = i18n.tr(t)
                if untranslated(t, out): tips.setdefault(t, where)
    def seen(where):
        if GRABS: solid()
        pump(0.5); look(where, left, cut)
        if GRABS: Path(GRABS).mkdir(parents=True, exist_ok=True); win.grabWindow().save(f"{GRABS}/{code}_view_{where.replace(' ', '_')}.png")
        if GRABS and where.startswith(("Settings", "Encoding", "Models")):          # and what lies below the fold
            open_ = [o.property("contentItem") for o in win.findChildren(QObject) if o.property("opened") is True
                     and o.metaObject().className().startswith(("SettingsDialog", "EncodingDialog", "ModelsDialog"))]
            tall = [c for o in open_ for c in [o, *walk(o, [])] if c.isVisible() and c.inherits("QQuickFlickable") and c.height() > 200
                    and c.property("contentHeight") > c.height() + 8]
            for f in tall[:1]:
                end, y, n = f.property("contentHeight") - f.height(), 0, 2
                while y < end - 1:
                    y = min(end, y + f.height() - 60); f.setProperty("contentY", y); pump(0.4)
                    win.grabWindow().save(f"{GRABS}/{code}_view_{where.replace(' ', '_')}_part{n}.png"); n += 1
                f.setProperty("contentY", 0)
    if "modes" in sys.argv:
        objs["Beginner"].setEnabled(True); pump(0.6)
        for i, name in enumerate(STAGES):
            show(i); QMetaObject.invokeMethod(win, "fitToContent"); seen(f"Beginner {name}"); tips_of(f"Beginner {name}")
        objs["Beginner"].setEnabled(False); pump(0.4)
        objs["AutoConvert"].setSimpleMode(True); pump(1.0); seen("Auto Mode"); tips_of("Auto Mode")
        flicks = [c for c in walk(win.contentItem(), []) if c.objectName() == "simplePanelScroll"]
        if flicks:
            flicks[0].setProperty("contentY", max(0.0, flicks[0].property("contentHeight") - flicks[0].height())); seen("Auto Mode end")
        objs["AutoConvert"].setSimpleMode(False); pump(0.6)
        return left, cut, tips
    for i, prop, names in ((0, "engine", {1: "VDA", 2: "DVD", 3: "Blend"}), (2, "engine", {1: "V2"}), (4, "tool", {1: "Depth editor", 2: "Edge Fill"})):
        show(i)
        for n, name in names.items():
            page(i).setProperty(prop, n); pump(0.4); QMetaObject.invokeMethod(win, "fitToContent"); seen(name)
        tips_of(STAGES[i])
        page(i).setProperty(prop, 0)
    dlg = next(o for o in win.findChildren(QObject) if o.metaObject().className().startswith("SettingsDialog"))
    for i in range(5):
        show(i); QMetaObject.invokeMethod(dlg, "openAt", Q_ARG("QVariant", 0)); seen(f"Settings {STAGES[i]}"); tips_of(f"Settings {STAGES[i]}")
        if i == 0:
            for n in range(1, 5): dlg.setProperty("current", n); seen(f"Settings page {n}")
        QMetaObject.invokeMethod(dlg, "close"); pump(0.2)
    for i, name in enumerate(STAGES[1:4], 1):
        show(i)
        for d in page(i).findChildren(QObject):
            if d.metaObject().className().startswith("EncodingDialog"):
                QMetaObject.invokeMethod(d, "open"); seen(f"Encoding {name}"); QMetaObject.invokeMethod(d, "close"); pump(0.2); break
    models = next((o for o in win.findChildren(QObject) if o.metaObject().className().startswith("ModelsDialog")), None)
    if models is not None: QMetaObject.invokeMethod(models, "open"); seen("Models"); QMetaObject.invokeMethod(models, "close"); pump(0.2)
    return left, cut, tips

if "views" in sys.argv or "modes" in sys.argv:
    for code in wanted:
        objs["Shell"].setProperty("language", code); pump(0.6)
        for label, found in zip(("nothing drawn is left in English", "no text is cut off", "all hover help is translated"), views(code)):
            check(f"{code} views: {label}", not found, f"{len(found)}")
            if "--list" in sys.argv:
                for t, w in found.items(): print(f"    {w}: {t[:150]!r}")
    print("FAILS", len(fails), fails, flush=True)
    _fixtures.exit_now(0 if not fails else 1)

for code in wanted:
    objs["Shell"].setProperty("language", code); pump(1.0)
    left, cut = {}, {}
    for i, name in enumerate(STAGES):
        show(i); QMetaObject.invokeMethod(win, "fitToContent"); pump(0.8)
        for t, by in spills(win.contentItem()).items(): cut.setdefault(f"{t} (past its card by {by})", name)
        for c, t in texts(win.contentItem()):
            if not c.isVisible(): continue
            if untranslated(t):
                left.setdefault(t, name)
            if c.property("truncated") and not re.match(r"[A-Z]:\\", t):
                cut.setdefault(t, name)
        if GRABS:
            Path(GRABS).mkdir(parents=True, exist_ok=True); win.grabWindow().save(f"{GRABS}/{code}_{i}_{name}.png")
    check(f"{code}: nothing drawn is left in English", not left, f"{len(left)} left")
    check(f"{code}: no text is cut off", not cut, f"{len(cut)} cut")
    if "--list" in sys.argv:
        for k, n in (("left", left), ("cut", cut)):
            for t, s in n.items(): print(f"    {k} {s}: {t[:120]!r}")
    now = config()
    a, b = (dict(json.loads(x["studio.json"])) if "studio.json" in x else {} for x in (saved, now))
    check(f"{code}: saved as the language's code", b.pop("language", None) == code)
    others = {k for k in saved if k != "studio.json" and saved[k] != now.get(k)}
    check(f"{code}: no stage setting changed with the language", not others, str(others))
    check(f"{code}: no translated text in the settings", not [t for t in strings([json.loads(v) for v in now.values()]) if foreign(t, [code])])

objs["Shell"].setProperty("language", "en"); pump(1.0)
back = 0
for i, name in enumerate(STAGES):
    show(i)
    back += sum(1 for _c, t in texts(page(i)) if foreign(t))
check("back in English: no other language left on any page", back == 0, f"{back}")

_lj = h0 == (hashlib.sha256(rec.read_bytes()).hexdigest() if rec.exists() else None); print("last_jobs unchanged:", _lj)
print("FAILS", len(fails), fails, flush=True)
_fixtures.exit_now(0 if not fails and _lj else 1)
