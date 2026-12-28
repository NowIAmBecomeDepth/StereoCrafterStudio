"""marker_run.py -- Start / Process Selected on a Resolve marker colour (marker_mode; user, 2026-12-05: "work in
place"): the colour's clips run one chapter at a time, each chapter as the stage's own Process Selected on that
chapter's folders, so every result lands where that chapter's results always go.

For each chapter: the stage's folder fields set to the chapter's (quietly: the stage stays on the colour), its
own "only these clips" start, then a wait until it is idle again, then the next. Stop (any of the stage's Stop
choices) ends the chain after the running batch; a batch that doesn't start ends it too. Afterwards the fields
are what they were and the list is read again.

Each controller calls `intercept` first in Start / Process Selected (with its own way to run a list of clips),
and `cancel` in its Stop slots.
"""

from __future__ import annotations

import logging
import os
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QTimer

from studio.marker_mode import fields_of, marker_of

logger = logging.getLogger(__name__)

#: how often the chain looks whether the running batch has ended (a property read; nothing redraws)
POLL_MS = 500

_chains: Dict[int, "_Chain"] = {}

#: set by stage_queue round a start whose redo question was already asked, when it was queued
CONFIRMED = False


def running(ctl) -> bool:
    return id(ctl) in _chains


def count_text(ctl, current: int, total: int) -> str:
    """A stage's Batch Progress, "n / total" (or "" for a lone clip): in a colour's run the whole run's count
    (user, 2026-12-10: "if a clip list of 10 clips has 3 clips in 1 chapter, it will only say batch 1/3"), the
    clips of the chapters before this one counted in."""
    q = getattr(ctl, "_marker_queue", None)
    chain = getattr(q, "_chain", None) if running(ctl) else None
    if chain and chain[0] and chain[2] > 0 and current > 0:
        return f"{min(chain[1] + current, chain[2])} / {chain[2]}"
    if total <= 1 or current <= 0:
        return ""
    return f"{min(current, total)} / {total}"


def later_paths(ctl) -> List[str]:
    """The clips of a colour's chapters still to come (none off a colour): the batch ETA counts them in."""
    ch = _chains.get(id(ctl))
    return [p for b in ch.batches if b[3] is not None for p in b[2]] if ch is not None else []


def cancel(ctl) -> None:
    """The stage's Stop: the batch running now is its last."""
    ch = _chains.get(id(ctl))
    if ch is not None:
        ch.cancelled = True


def _toast(ctl, kind: str, title: str, text: str) -> None:
    sig = getattr(ctl, "toast", None) or getattr(ctl, "message", None)
    if sig is not None:
        sig.emit(kind, title, text)


def _busy(ctl) -> bool:
    try:
        return bool(ctl.property("busy"))
    except Exception:
        return False


def route_clip(ctl, path: str, run_one: Callable[[List[str]], None], test: bool = False) -> bool:
    """Upcoming Jobs' Process This Clip Now / Test Render on a marker colour (user, 2026-12-07: "it cant find my blue
    markers clips even though theyre listed" -- they ran in the stage's own folders, a stale F: work folder, and found
    nothing): the clip with its own chapter's folders, as Process Selected runs one ticked clip. True when it took
    the clip. False off a colour, and inside a run (`run_one` calls the stage's own startClip again, which then
    starts the clip as before with the chapter's folders already set)."""
    if not path or running(ctl) or marker_of(ctl) is None:
        return False
    return intercept(ctl, [str(path)], run_one, test=test)


def intercept(ctl, picked: Optional[List[str]], run_one: Callable[[List[str]], None], test: bool = False) -> bool:
    """Start (`picked` None: every clip listed, Show Finished rows aside) or Process Selected (`picked`: the
    ticked clips) on a marker colour: run them chapter by chapter with `run_one(paths)` and say True; False when
    the stage isn't on a colour (the caller starts as before)."""
    num = marker_of(ctl)
    if num is None:
        return False
    if running(ctl) or _busy(ctl):
        return True
    q = getattr(ctl, "_marker_queue", None)
    if q is None:
        return False
    if picked is None:
        rows = [p for p in q._paths if q._key(p) not in q._archived]
    else:
        rows = [str(p) for p in picked]
    # each group with its own folders (a chapter split by finished level is two groups; 2026-12-05)
    batches = q.by_group(rows) if hasattr(q, "by_group") else         [(key, name, paths, q.chapter_values(key)) for key, name, paths in q.by_chapter(rows)]
    if not batches:
        _toast(ctl, "warning", "Nothing to run", "None of this colour's clips is waiting in its chapter's folders.")
        return True

    def go():
        if not running(ctl) and not _busy(ctl):
            _Chain(ctl, num, batches, run_one, test=test).next()

    if test or CONFIRMED:        # a Test Render replaces nothing: no question, nothing recycled
        go()
        return True

    # asked once (user, 2026-12-05: "it should just overwrite the old file with a confirmation box ... it can move to
    # recycle bin"): a colour's run is a redo -- each clip's older copy in finished/ goes to the Recycle Bin
    markers = getattr(getattr(ctl, "_shell", None), "markers", None)
    if markers is not None and hasattr(markers, "ask_redo"):
        from studio.marker_sets import color_of
        n = sum(len(b[2]) for b in batches)
        what = f"{n} {color_of(num) or 'marked'} clip{'s' if n != 1 else ''}"
        markers.ask_redo(f"Redo {what}?",
                         f"{what} in {len(batches)} chapter{'s' if len(batches) != 1 else ''}, each in its own "
                         "chapter's folders.\n\nThe old files will be moved to the Recycle Bin.", go)
    else:
        go()
    return True


class _Hush:
    """A stage's toast signal while a colour's run goes on (user, 2026-12-05: "i also get a toast notification saying
    job is completed after each chapter finishes"): its chapters' "finished" (success) held back -- the run says it
    once at its end -- warnings and errors through. An instance attribute over the class's signal; removed after."""
    def __init__(self, real):
        self.real = real
        self.cached = None

    def emit(self, kind, *args):
        if kind != "success":
            self.real.emit(kind, *args)

    def __getattr__(self, name):
        return getattr(self.real, name)


def _hush(ctl, on: bool) -> None:
    from studio import outcome
    d = getattr(ctl, "__dict__", {})
    if on:
        # (PySide keeps the bound signal in the instance's __dict__ once it has been used: the wrapper goes over it,
        # and that is put back after)
        if not isinstance(d.get("toast"), _Hush) and hasattr(ctl, "toast"):
            try:
                cached = d.get("toast")
                hush = _Hush(ctl.toast)
                hush.cached = cached
                ctl.toast = hush
            except Exception:
                logger.debug("Could not hush the stage's toasts", exc_info=True)
        outcome.HUSH.add(id(ctl))
    else:
        h = d.get("toast")
        if isinstance(h, _Hush):
            if getattr(h, "cached", None) is not None:
                d["toast"] = h.cached
            else:
                del d["toast"]
        outcome.HUSH.discard(id(ctl))


class _Chain(QObject):
    def __init__(self, ctl, num: int, batches: List[Tuple[int, str, List[str], dict]],
                 run_one: Callable[[List[str]], None], test: bool = False):
        super().__init__(ctl)
        self.ctl = ctl
        self.test = test                    # a Test Render: into Test Renders, nothing replaced or recycled
        self.num = num
        self.batches = list(batches)
        self.total = len(batches)
        self.clips = sum(len(b[2]) for b in batches)
        self.by_name = all(b[0] == -1 for b in batches)     # a colour matched by name: one batch, the stage's folders
        self.run_one = run_one
        self.cancelled = False
        self.done: List[str] = []
        self.current = ""
        self.saved = {k: ctl._map.value(k) for _r, k in fields_of(ctl)}
        self.started = 0                    # the clips of the chapters begun so far
        # a redo overtakes the old outputs (core.common.redo_supersede): each batch's output tree before it, and after
        self.batch = None                   # (output roots, snapshot, clip stems, start time)
        self.recycled: List[str] = []
        self.kept: List[str] = []
        _hush(ctl, True)
        # a redo: an older copy in finished/ goes to the Recycle Bin, the new one takes its name (file_organizer)
        from core.common.file_organizer import REPLACE_ENV
        if not test:
            os.environ[REPLACE_ENV] = "1"
        self.timer = QTimer(self)
        self.timer.setInterval(POLL_MS)
        self.timer.timeout.connect(self._poll)
        _chains[id(ctl)] = self

    def _set_fields(self, values: dict) -> None:
        ctl = self.ctl
        ctl._chapter_applying = True
        try:
            for k, v in values.items():
                if str(ctl._map.value(k) or "") == str(v or ""):
                    continue
                if hasattr(ctl, "_set"):
                    ctl._set(k, v)
                else:                               # DepthCrafter / DVD / VDA write their map as pickChapter does
                    v = os.path.normpath(v) if v else v
                    ctl._map.insert(k, v)
                    if isinstance(getattr(ctl, "_last_good", None), dict):
                        ctl._last_good[k] = v
        finally:
            ctl._chapter_applying = False

    def next(self) -> None:
        if self.cancelled or not self.batches or marker_of(self.ctl) != self.num:
            self._end()
            return
        key, name, paths, values = self.batches.pop(0)
        if values is None:
            logger.info("Marked clips: %s isn't one of the colour's chapters any more; skipped.", name)
            self.next()
            return
        self.current = name or "the stage's folders"
        logger.info("Marked clips: %s, %d clip(s) (%d of %d chapters).", self.current, len(paths),
                    self.total - len(self.batches), self.total)
        self._set_fields(values)
        self._before(paths)
        q = getattr(self.ctl, "_marker_queue", None)
        if q is not None and hasattr(q, "set_chain"):
            q.set_chain(True, self.started, self.clips)
        self.started += len(paths)
        try:
            self.run_one(list(paths))
        except Exception:
            logger.exception("Marked clips: %s did not start", name)
        if not _busy(self.ctl):
            _toast(self.ctl, "warning", "Marked clips stopped", f"{name} didn't start, so the chapters after it "
                   "weren't run either.")
            self.cancelled = True
            self._end(quiet=True)
            return
        self.done.append(name)
        self.timer.start()

    def _poll(self) -> None:
        if _busy(self.ctl):
            return
        self.timer.stop()
        self._after()
        self.next()

    def _outputs(self) -> List[str]:
        """The stage's output folders as the batch's fields have them (a chapter's, or the stage's own)."""
        return [str(self.ctl._map.value(k) or "") for r, k in fields_of(self.ctl) if r == "output"
                and self.ctl._map.value(k)]

    def _before(self, paths: List[str]) -> None:
        import time
        from core.common import redo_supersede
        from core.resolve.markers import clip_stem
        self.batch = None
        if self.test:
            return
        try:
            roots = self._outputs()
            if roots:
                self.batch = (roots, redo_supersede.snapshot(roots), {clip_stem(p) for p in paths}, time.time())
        except Exception:
            logger.debug("Marked clips: no snapshot of the output folders", exc_info=True)

    def _after(self) -> None:
        """The batch ended: its clips' older outputs to the Recycle Bin. Not after a Stop -- the clip it stopped in
        may have left a part-written file, and that must not overtake a whole one."""
        batch, self.batch = self.batch, None
        if batch is None or self.cancelled:
            return
        from core.common import redo_supersede
        try:
            roots, before, stems, since = batch
            old = redo_supersede.overtaken(roots, before, stems, since)
            if old:
                done, kept = redo_supersede.recycle(old)
                self.recycled += done
                self.kept += kept
        except Exception:
            logger.exception("Marked clips: the older outputs couldn't be cleared")

    def _end(self, quiet: bool = False) -> None:
        self.timer.stop()
        _chains.pop(id(self.ctl), None)
        _hush(self.ctl, False)
        # a stage that releases its models after a batch (V2) held them for the chapters after it: now they go
        release = getattr(self.ctl, "_release_after_batch", None)
        if callable(release):
            try:
                release()
            except Exception:
                logger.debug("Marked clips: the stage's models couldn't be released", exc_info=True)
        from core.common.file_organizer import REPLACE_ENV
        if not _chains:
            os.environ.pop(REPLACE_ENV, None)
        qc = getattr(self.ctl, "_marker_queue", None)
        if qc is not None and hasattr(qc, "set_chain"):
            qc.set_chain(False, getattr(qc, "_chain", (False, 0, 0))[1], self.clips)   # the last count stays up
        if not _busy(self.ctl):
            self._set_fields(self.saved)
        q = getattr(self.ctl, "_marker_queue", None)
        if q is not None:
            try:
                q.rescan()
            except Exception:
                logger.debug("Marker list rescan failed", exc_info=True)
        if not quiet:
            from studio.marker_sets import color_of
            what = f"{color_of(self.num) or 'Marked'} markers"
            if self.cancelled:
                left = len(self.batches)
                _toast(self.ctl, "info", f"{what}: stopped",
                       f"Stopped in {self.current or 'the first chapter'}"
                       + (f"; {left} chapter{'s' if left != 1 else ''} after it not run." if left else "."))
            else:
                clips = f"{self.clips} clip{'s' if self.clips != 1 else ''}"
                text = (f"{clips}." if self.by_name else
                        f"{clips} in {len(self.done)} chapter{'s' if len(self.done) != 1 else ''}, each in its own "
                        "chapter's folders.")
                if self.recycled:
                    n = len(self.recycled)
                    text += f" {n} older file{'s' if n != 1 else ''} of them went to the Recycle Bin."
                if self.kept:
                    n = len(self.kept)
                    text += (f" {n} older file{'s' if n != 1 else ''} couldn't be recycled and "
                             f"{'are' if n != 1 else 'is'} still beside the new ones (see the log).")
                _toast(self.ctl, "success", f"{what}: done", text)
                try:                                # the desktop's one "finished" for the whole run
                    from studio.outcome import announce
                    announce("success", f"{what}: done", text)
                except Exception:
                    logger.debug("No finish notification", exc_info=True)
        self.deleteLater()
