"""marker_sets.py -- DaVinci Resolve's clip-marker colours as entries in every stage's chapter dropdown (user,
2026-12-05: "import all color markers ... once they are imported they can be selected as a drop down option in
the chapter dropdown above the chapters so its easy to find").

Import Markers from DaVinci Resolve (Settings > Projects; user, 2026-12-05: "a button in studio settings nice and
simple ... which then will detect what is most recent") reads the timeline open in Resolve now (core.resolve.markers,
in a child process) and keeps what it found in the project folder -- in Studio's config folder with no project
open. Every colour then is an entry above the chapters, in Resolve's colour order: "Yellow markers · 54 clips". A
stage on one works on those clips in their own chapter folders (marker_mode, clip_queue, marker_run); a colour with
no clip in the project's chapters (no project, or the user's own folders) matches the clips by name in the folders
the stage has. Settings looks first (probe): whether Resolve is open, and what its timeline has for this project.

An entry's number is MARK_BASE less the colour's place in Resolve's list -- below every chapter key and every
other special entry (-1 Manual paths, -2 Whole Movie), so code that reads a negative chapter as "no chapter"
leaves the folder fields alone.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import Property, QObject, Signal, Slot

logger = logging.getLogger(__name__)

#: the first colour's entry number; the next colours count down from it
MARK_BASE = -1000


def is_marker(num) -> bool:
    try:
        return MARK_BASE - 99 <= int(num) <= MARK_BASE
    except (TypeError, ValueError):
        return False


def key_of(color: str) -> Optional[int]:
    from core.resolve.markers import color_key
    k = color_key(color)
    return None if k < 0 else MARK_BASE - k


def color_of(num: int) -> str:
    from core.resolve.markers import COLORS
    k = MARK_BASE - int(num)
    return COLORS[k] if 0 <= k < len(COLORS) else ""


class MarkerSets(QObject):
    """The open project's imported marker colours (Shell.markers; QML `Shell.markers`)."""

    changed = Signal()
    #: an import ended: (toast kind, title, text)
    imported = Signal(str, str, str)
    #: a colour's run is about to redo its clips: (title, text) for Main's prompt, answered with redoAnswer
    askRedo = Signal(str, str)
    #: Remove Markers asks first: (colour, title, text) for Main's prompt, answered with removeAnswer
    askRemove = Signal(str, str, str)
    _sig_done = Signal(object)
    _sig_probe = Signal(object)
    _sig_removed = Signal(object)

    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self._shell = shell
        self._redo_go = None                 # the run waiting on the redo question (marker_run)
        self._data: Dict = {}
        self._project = ""
        self._importing = False
        self._probe: Dict = {}
        self._removing = ""                  # the colour being removed in Resolve now
        self._sig_done.connect(self._on_done)
        self._sig_probe.connect(self._on_probe)
        self._sig_removed.connect(self._on_removed)

    # ---- what was imported ------------------------------------------------------------------

    def _store(self) -> str:
        """Where an import is kept: the project folder, else Studio's config folder."""
        if self._project:
            return self._project
        from studio import settings_store
        return str(settings_store.CONFIG_DIR)

    def reload(self) -> None:
        """Read the open project's last import (on a project switch, and after an import)."""
        from core.resolve import markers as M
        self._project = str(self._shell.projectFolder or "")
        self._data = M.load(self._store())
        self._probe = {}
        self.changed.emit()

    def _colors(self) -> Dict[str, list]:
        return dict(self._data.get("colors") or {})

    def _loose(self) -> Dict[str, list]:
        return dict(self._data.get("loose") or {})

    def loose(self, num: int) -> List[str]:
        """A colour's clip stems, for a stage matching by name: only when none of its clips is in this project's
        chapters ([] otherwise)."""
        color = color_of(num)
        if self.groups(num):
            return []
        return [str(x) for x in (self._loose().get(color) or [])]

    def entries(self) -> List[dict]:
        """One dropdown entry per colour with a clip in this project, in Resolve's colour order:
        {"num", "name", "marker": colour, "count", "chapters"}."""
        out = []
        colors, loose = self._colors(), self._loose()
        for color in set(colors) | set(loose):
            num = key_of(color)
            if num is None:
                continue
            placed = self.groups(num)
            n = sum(len(g[2]) for g in placed) if placed else len(loose.get(color) or [])
            if not n:
                continue
            out.append({"num": num, "marker": color, "count": n, "chapters": len(placed), "byName": not placed,
                        "name": f"{color} markers · {n} clip{'s' if n != 1 else ''}"})
        out.sort(key=lambda e: -e["num"])           # Resolve's colour order: Blue, Cyan, Green, Yellow, Red, ...
        return out

    def groups(self, num: int) -> List[Tuple[int, str, Dict[str, dict]]]:
        """A colour's clips by chapter, in chapter order: [(chapter key, chapter name, {stem: clip})]. A clip
        whose chapter isn't in the project any more is left out."""
        color = color_of(num)
        by: Dict[int, Tuple[str, Dict[str, dict]]] = {}
        for c in self._colors().get(color) or []:
            key = self._shell.chapterKey(str(c.get("unit", "")), int(c.get("chapter", -1)))
            if key is None:
                continue
            name = by.setdefault(key, (self._shell.chapterLabel(key) or str(c.get("chapter_name", "")), {}))
            name[1][str(c.get("stem", "")).lower()] = c
        return [(k, by[k][0], by[k][1]) for k in sorted(by)]

    def label(self, num: int) -> str:
        return next((e["name"] for e in self.entries() if e["num"] == num), "")

    def ask_redo(self, title: str, text: str, go) -> None:
        """Ask once before a colour's run redoes its clips (user, 2026-12-05: the older copies in finished/ go to the
        Recycle Bin); `go()` runs on Redo. Without anyone to ask (no window): it runs."""
        if self.receivers("2askRedo(QString,QString)") <= 0:
            go()
            return
        self._redo_go = go
        self.askRedo.emit(title, text)

    @Slot(bool)
    def redoAnswer(self, yes: bool) -> None:
        go, self._redo_go = self._redo_go, None
        if yes and go is not None:
            go()

    @Slot(QObject, str, result="QVariantMap")
    def box(self, owner, key: str) -> dict:
        """A stage's folder box while the stage is on a colour (user, 2026-12-05: "after importing markers, the
        inputs don't recognize all the different inputs from different clips" -- they showed the stage's own last
        folder): the folder each of the colour's chapters gives that box, with that chapter's marked stems --
        {"color", "folders": [path], "stems": [[stem]], "chapters": [name], "leaf"} -- {} off a colour. A box no
        chapter fills reads the stage's own folder for every chapter (one entry)."""
        from studio import marker_mode
        try:
            num = marker_mode.marker_of(owner)
            stage = getattr(owner, "_marker_path_stage", None)
            if num is None or not stage:
                return {}
            groups = marker_mode.groups(owner, stage) or []
            m = getattr(owner, "_map", None)
            own = str((m.value(key) if m is not None else "") or "").replace("\\", "/")
        except Exception:
            logger.debug("Marker box failed", exc_info=True)
            return {}
        folders: List[str] = []
        stems: List[List[str]] = []
        names: List[str] = []
        for g in groups:
            path = str((g.get("values") or {}).get(key) or own)
            k = os.path.normcase(os.path.normpath(path)) if path else ""
            have = next((i for i, f in enumerate(folders)
                         if (os.path.normcase(os.path.normpath(f)) if f else "") == k), None)
            if have is None:
                folders.append(path)
                stems.append([])
                have = len(folders) - 1
            stems[have].extend(s for s in g.get("stems") or {} if s not in stems[have])
            if g.get("name"):
                names.append(str(g["name"]))
        # the box's name: the one folder's, else the folders' common parent ("SM DepthMaps" over its chapters)
        set_ = [os.path.normpath(f) for f in folders if f]
        leaf = ""
        try:
            common = set_[0] if len(set_) == 1 else os.path.commonpath(set_) if set_ else ""
            leaf = os.path.basename(common.rstrip("/\\"))
        except ValueError:                   # different drives
            pass
        return {"color": color_of(num), "folders": folders, "stems": stems, "chapters": names, "leaf": leaf}

    any = Property(bool, lambda self: bool(self.entries()), notify=changed)
    timeline = Property(str, lambda self: str(self._data.get("timeline") or ""), notify=changed)
    importedAt = Property(str, lambda self: str(self._data.get("imported") or ""), notify=changed)
    importing = Property(bool, lambda self: self._importing, notify=changed)

    # ---- what Resolve has now (Settings looks when it opens) ------------------------------------

    #: "" (not looked), "looking", "closed" (Resolve isn't open), "error", "ready"
    resolveState = Property(str, lambda self: str(self._probe.get("state") or ""), notify=changed)
    #: one line for Settings: what an import would bring, or why it can't
    resolveText = Property(str, lambda self: self._probe_text(), notify=changed)

    def _probe_text(self) -> str:
        pr = self._probe
        state = pr.get("state") or ""
        if state == "looking":
            return "Looking at DaVinci Resolve…"
        if state == "closed":
            return "DaVinci Resolve isn't open."
        if state == "error":
            return str(pr.get("error") or "")
        if state == "ready":
            return self._found_text(pr, now=True)
        if self._data:
            return f"Last import: {self._data.get('timeline') or 'a timeline'}, {str(self._data.get('imported') or '')[:16].replace('T', ' ')}"
        return ""

    def _found_text(self, out: dict, now: bool = False) -> str:
        counts, loose = out.get("counts") or {}, out.get("loose") or {}
        parts = [f"{c} {n}" for c, n in counts.items() if n]
        if not parts:
            parts = [f"{c} {n}" for c, n in loose.items() if n]
            where = "by name" if parts else ""
        else:
            where = "in this project" if self._project else ""
        tl = out.get("timeline") or "the open timeline"
        if not parts:
            return f"{tl}: no clip markers." if now else f"No clip markers on {tl}."
        return f"{tl}: " + ", ".join(parts) + (" clips " + where if where else " clips")

    @Slot()
    def probe(self) -> None:
        """Look at Resolve without keeping anything (Settings opening): open? its timeline's markers here?"""
        if self._importing or self._probe.get("state") == "looking":
            return
        project = self._project
        self._probe = {"state": "looking"}
        self.changed.emit()

        def run():
            try:
                from core.resolve import markers as M
                out = M.probe(project)
            except Exception as e:
                logger.debug("Resolve probe failed", exc_info=True)
                out = {"running": True, "error": str(e)}
            self._sig_probe.emit((project, out))

        threading.Thread(target=run, name="resolve-probe", daemon=True).start()

    def _on_probe(self, got) -> None:
        project, out = got
        if project != self._project:
            self._probe = {}
        elif not out.get("running"):
            self._probe = {"state": "closed"}
        elif "error" in out:
            self._probe = {"state": "error", "error": out["error"]}
        else:
            self._probe = dict(out, state="ready")
        self.changed.emit()

    # ---- Remove Markers in DaVinci Resolve (user, 2026-12-10) ----------------------------------------
    # The one thing Studio writes to Resolve: a colour's clip markers off the open timeline, each kept first in a
    # backup beside the import (core.resolve.markers.remove_color); then the import is made again, so the colour
    # leaves every chapter list.

    def _removable(self) -> List[dict]:
        """The colours Resolve's timeline has now (Settings' look), each with its marked clips: [{"color", "count"}]."""
        from core.resolve.markers import color_key
        if self._probe.get("state") != "ready":
            return []
        loose = self._probe.get("loose") or {}
        return [{"color": c, "count": int(n)} for c, n in sorted(loose.items(), key=lambda kv: color_key(kv[0]))
                if n and color_key(c) >= 0]

    removable = Property("QVariantList", lambda self: self._removable(), notify=changed)
    removing = Property(str, lambda self: self._removing, notify=changed)

    @Slot(str)
    def askToRemove(self, color: str) -> None:
        """Ask before a colour's markers come off (Main's prompt answers with removeAnswer)."""
        n = next((e["count"] for e in self._removable() if e["color"] == color), 0)
        tl = str(self._probe.get("timeline") or "the open timeline")
        from core.resolve.markers import BACKUP_DIR
        where = os.path.join(self._store(), BACKUP_DIR)
        text = (f"Every {color} clip marker on {tl} comes off, in DaVinci Resolve itself"
                + (f" ({n} clip{'s' if n != 1 else ''})" if n else "") + f". A copy of each is kept first, in {where}.")
        if self.receivers("2askRemove(QString,QString,QString)") <= 0:
            self.removeAnswer(color, True)
            return
        self.askRemove.emit(color, f"Remove the {color} markers?", text)

    @Slot(str, bool)
    def removeAnswer(self, color: str, yes: bool) -> None:
        if not yes or self._removing or self._importing:
            return
        project, store = self._project, self._store()
        self._removing = color
        self.changed.emit()

        def run():
            try:
                from core.resolve import markers as M
                out = M.remove_color(color, store)
                if "error" not in out and out.get("removed"):
                    M.import_markers(project, store)         # the colour leaves the chapter lists
            except Exception as e:                           # never leave it hanging
                logger.debug("Resolve marker removal failed", exc_info=True)
                out = {"error": str(e)}
            self._sig_removed.emit((project, color, out))

        threading.Thread(target=run, name="resolve-remove-markers", daemon=True).start()

    def _on_removed(self, got) -> None:
        project, color, out = got
        self._removing = ""
        if project == str(self._shell.projectFolder or ""):
            self.reload()                                    # also clears the look: Settings looks again
        else:
            self.changed.emit()
        if "error" in out:
            self.imported.emit("error", "Markers not removed", out["error"])
            return
        n, clips = int(out.get("removed") or 0), int(out.get("clips") or 0)
        if not n:
            self.imported.emit("warning", "No markers removed",
                               f"{out.get('timeline') or 'The open timeline'} has no {color} clip markers.")
            return
        text = (f"{n} {color} marker{'s' if n != 1 else ''} removed from {clips} clip{'s' if clips != 1 else ''} on "
                f"{out.get('timeline') or 'the timeline'}. A copy is in {out.get('backup') or 'the backup folder'}.")
        if out.get("left"):
            text += f" {out['left']} couldn't be removed."
        self.imported.emit("warning" if out.get("left") else "success", "Markers removed", text)
        self.probe()                                         # Settings' row: what Resolve has now

    # ---- Import Markers from DaVinci Resolve -------------------------------------------------------

    @Slot()
    def importFromResolve(self) -> None:
        project = self._project
        store = self._store()
        if self._importing or self._removing:
            return
        self._importing = True
        self.changed.emit()

        def run():
            try:
                from core.resolve import markers as M
                out = M.import_markers(project, store)
            except Exception as e:                       # never leave the import hanging
                logger.debug("Resolve marker import failed", exc_info=True)
                out = {"error": str(e)}
            self._sig_done.emit((project, out))

        threading.Thread(target=run, name="resolve-markers", daemon=True).start()

    def _on_done(self, got) -> None:
        project, out = got
        self._importing = False
        if project == str(self._shell.projectFolder or ""):
            self.reload()
        else:
            self.changed.emit()
        if "error" in out:
            self.imported.emit("error", "Markers not imported", out["error"])
            return
        self._probe = dict(out, state="ready")
        self.changed.emit()
        if not any((out.get("counts") or {}).values()) and not any((out.get("loose") or {}).values()):
            self.imported.emit("warning", "No clip markers", f"{out.get('timeline') or 'The open timeline'} has no clip markers.")
            return
        text = self._found_text(out) + ". Pick a colour in a stage's chapter list to work on just those clips."
        outside = sum((out.get("outside") or {}).values())
        if outside and any((out.get("counts") or {}).values()):
            text += (f" {outside} marked clip{'s' if outside != 1 else ''} aren't in this project's chapters and "
                     "were left out.")
        self.imported.emit("success", "Markers imported", text)
