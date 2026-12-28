"""folder_stats.py -- what a stage's path boxes say about their folders (user, 2026-12-03: "for the folders i feel
like there's too much empty space ... do clip count, progress, size on disk/free space on drive").

For a folder: how many clips it holds and their size on disk, how many sit in its finished/ folder (the stages'
Resume moves done inputs there), and the free space on its drive. For an output folder, also how many of its
input folder's clips it already has: "38 of 124 done", matched by name -- a clip's name less the stage's own
suffix (_depth, _splatted2, _inpainted_sbs, _merged ...) is the same at every stage.

The disk is read on one background thread, never in the window's: a folder is scanned when a box first asks for
it and again when a box pokes it after STALE_S, so a slow or sleeping drive never stalls Studio. `revision`
changes when a scan lands; boxes re-read `info()` then (a dictionary lookup).
"""

from __future__ import annotations

import os
import queue
import re
import shutil
import threading
import time

from PySide6.QtCore import Property, QObject, Signal, Slot

from .folder_browser import VIDEO, size_text

#: a scan older than this is redone when a box pokes it
STALE_S = 30.0
#: the drive is "low" under this much free space (the box says it in the warning colour)
LOW_FREE = 20 * 1024 ** 3
#: the stages' own suffixes: a clip's name up to the first of them is the same clip at every stage
_STAGE_SUFFIX = re.compile(r"_(?:depth|splatted\d*[a-z]*|inpainted|merged)(?=$|[_\-. ])", re.IGNORECASE)
_VIDEO = {"." + e for e in VIDEO}


def clip_base(name: str) -> str:
    """The clip a file is of: its name without the extension and without the stages' suffixes, lower case.
    "Shot 12_splatted2.mp4" and "Shot 12_inpainted_sbs.mp4" are both "shot 12"."""
    stem = os.path.splitext(os.path.basename(name))[0]
    m = _STAGE_SUFFIX.search(stem)
    return (stem[:m.start()] if m else stem).strip().lower()


def _clips_in(path: str):
    """[(name, bytes)] of the clips directly in `path` (hidden files skipped)."""
    out = []
    try:
        with os.scandir(path) as it:
            for e in it:
                if e.name.startswith(".") or os.path.splitext(e.name)[1].lower() not in _VIDEO:
                    continue
                try:
                    if e.is_file():
                        out.append((e.name, e.stat().st_size))
                except OSError:
                    pass
    except OSError:
        pass
    return out


def _subdirs(path: str):
    try:
        with os.scandir(path) as it:
            return [e.path for e in it if not e.name.startswith(".") and e.is_dir()]
    except OSError:
        return []


def scan(path: str) -> dict | None:
    """What the box shows for `path`, read from the disk: None if it is no folder.
    The clips are those directly in it -- or, with none there, those one folder down (Splatting's hires/ and
    lowres/), finished/ left out either way; finished/'s own clips are counted apart."""
    if not path or not os.path.isdir(path):
        return None
    clips = _clips_in(path)
    where = path
    if not clips:
        for d in _subdirs(path):
            if os.path.basename(d).lower() != "finished":
                got = _clips_in(d)
                if got and where == path:
                    where = d
                clips.extend(got)
    fin = _clips_in(os.path.join(path, "finished"))
    # one clip to show the folder by (the box's glass folder, user 2026-12-07): the middle one by name, from the
    # folder itself, else the first subfolder that has clips, else finished/
    sample = ""
    own = sorted(n for n, _ in _clips_in(where)) if clips else []
    if own:
        sample = os.path.join(where, own[len(own) // 2])
    elif fin:
        names = sorted(n for n, _ in fin)
        sample = os.path.join(path, "finished", names[len(names) // 2])
    try:
        free = shutil.disk_usage(path).free
    except OSError:
        free = -1
    return {"count": len(clips), "bytes": sum(b for _, b in clips), "finished": len(fin), "free": free,
            "names": [n for n, _ in clips] + [n for n, _ in fin], "sample": sample,
            "bases": {clip_base(n) for n, _ in clips}, "finishedBases": {clip_base(n) for n, _ in fin},
            "at": time.monotonic()}


def _key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path)) if path else ""


class FolderStats(QObject):
    """Studio's FolderStats: info(path, inputPath) for a PathBox, from a cache filled on a background thread."""

    changed = Signal()
    _landed = Signal(str, object)          # from the worker: into the window's thread (queued)

    def __init__(self, scan_fn=scan, parent=None):
        super().__init__(parent)
        self._scan = scan_fn
        self._cache: dict[str, dict | None] = {}
        self._pending: set[str] = set()
        self._rev = 0
        self._q: queue.Queue = queue.Queue()
        self._landed.connect(self._on_landed)
        threading.Thread(target=self._work, name="folder-stats", daemon=True).start()

    def _work(self):
        while True:
            key, path = self._q.get()
            try:
                res = self._scan(path)
            except Exception:                  # a drive gone mid-scan: nothing to show
                res = None
            self._landed.emit(key, res)

    @Slot(str, object)
    def _on_landed(self, key, res):
        self._pending.discard(key)
        self._cache[key] = res
        self._rev += 1
        self.changed.emit()

    def _ask(self, path: str, force_stale: bool = False):
        k = _key(path)
        if not k or k in self._pending:
            return
        have = self._cache.get(k, False)
        if have is False or (force_stale and (have is None or time.monotonic() - have["at"] > STALE_S)):
            self._pending.add(k)
            self._q.put((k, path))

    def _get_revision(self) -> int:
        return self._rev

    revision = Property(int, _get_revision, notify=changed)

    @Slot(str)
    def poke(self, path: str):
        """Read `path` again if its last scan is older than STALE_S (a box's timer, while no job runs)."""
        self._ask(path, force_stale=True)

    @Slot(str, str, result="QVariantMap")
    def info(self, path: str, input_path: str = "") -> dict:
        """{} until `path` has been read; then count, size, finished, free (+ freeLow), and with `input_path`
        (an output box's input folder) done / of: how many of the input's clips -- those waiting and those
        in its finished/ -- this folder already has."""
        self._ask(path)
        s = self._cache.get(_key(path))
        if not s:
            return {}
        out = {"count": s["count"], "size": size_text(s["bytes"]) if s["count"] else "",
               "finished": s["finished"],
               "free": size_text(s["free"]) if s["free"] >= 0 else "", "freeLow": 0 <= s["free"] < LOW_FREE,
               "sample": s.get("sample", "")}
        if input_path:
            self._ask(input_path)
            i = self._cache.get(_key(input_path))
            if i:
                every = i["bases"] | i["finishedBases"]
                out["of"] = len(every)
                out["done"] = len(every & (s["bases"] | s["finishedBases"]))
        return out

    @Slot("QVariantList", "QVariantList", result="QVariantMap")
    def marked(self, folders, stems) -> dict:
        """A box on a Resolve marker colour (marker_sets.box): of its marked clips -- `stems[i]` for `folders[i]`,
        one per chapter -- how many each folder has (waiting or in its finished/), matched by
        core.resolve.markers.clip_stem as the import named them: {"have", "of", "missing" (folders not there),
        "free", "freeLow"}; {} until every folder has been read. A file (a single clip) counts as itself."""
        from core.resolve.markers import clip_stem
        have = of = missing = 0
        free = -1
        waiting = False
        for path, want in zip(list(folders or []), list(stems or [])):
            want = {str(x).lower() for x in (want or [])}
            of += len(want)
            path = str(path or "")
            if path and os.path.isfile(path):
                have += clip_stem(path) in want
                continue
            self._ask(path)
            s = self._cache.get(_key(path), False)
            if s is False and _key(path):
                waiting = True
                continue
            if not s:
                missing += 1
                continue
            if free < 0:
                free = s["free"]
            have += len(want & {clip_stem(n) for n in s.get("names", ())})
        if waiting:
            return {}
        return {"have": have, "of": of, "missing": missing, "free": size_text(free) if free >= 0 else "",
                "freeLow": 0 <= free < LOW_FREE}
