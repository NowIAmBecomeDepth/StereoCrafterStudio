"""The stages' settings a run borrows (user, 2026-12-21: "do not let auto modes settings permanently change studios" --
a run's Full SBS stayed on Merging's page, which was on Split L/R Output).

A run works the real stage pages, so its settings go onto them (adapters.apply_setting). Each one changed is noted here
first: the page's own value and the run's. When the run isn't going any more -- finished, paused, stopped, needing
attention -- give_back() puts the page's own back; a resumed run sets its own again as each stage starts. A setting
changed by hand meanwhile (no longer the run's value) keeps what it was changed to.

The notes are kept in config/autoconvert_borrowed.json while there are any: Studio closed or crashed mid-run has the
run's values in the stages' settings files, and open() puts the page's own back at the next start."""
from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

OWNER = "autoconvert_borrowed"
#: folders go with the project and its chapters (project_memory), not with the run
FOLDER_KEYS = {"output_dir"}


class Borrowed:
    def __init__(self) -> None:
        self._ctls: Dict[str, Any] = {}                    # stage id -> its controller
        self._held: Dict[str, Dict[str, List[Any]]] = {}   # stage id -> {key: [the page's own, the run's]}
        self._keep = False                                 # written to config/ (the app; not a unit test's stand-ins)

    def stages(self, controllers: Dict[str, Any]) -> None:
        """The stage controllers of this session, by stage id."""
        self._ctls = {k: c for k, c in controllers.items() if c is not None}
        self._held = {}

    def open(self) -> None:
        """The app's start: from here on the notes are kept on disk; a run cut off last time is put right."""
        from studio import settings_store
        self._keep = True
        for stage, rows in settings_store.load(OWNER).items():
            if stage in self._ctls and isinstance(rows, dict):
                good = {k: list(v) for k, v in rows.items() if isinstance(v, list) and len(v) == 2}
                if good:
                    self._held[stage] = good
        if self._held:
            logger.info("Auto Convert: the last run was cut off; the pages' own settings are put back.")
            self.give_back()

    def note(self, ctl: Any, before: Dict[str, Any]) -> None:
        """After a write of the run's: every setting it changed (the stage may change others with it)."""
        stage = next((k for k, c in self._ctls.items() if c is ctl), None)
        if stage is None:
            return
        held = self._held.setdefault(stage, {})
        for key, own in before.items():
            now = ctl._map.value(key)
            if key in FOLDER_KEYS or now == own:
                continue
            was = held.get(key)
            # still the run's from an earlier write: the page's own is the one noted then
            held[key] = [was[0] if was is not None and was[1] == own else own, now]
        self._save()

    def give_back(self) -> None:
        """The page's own settings back, where the run's are still there."""
        if not any(self._held.values()):
            return
        held, self._held = self._held, {}
        for stage, rows in held.items():
            ctl = self._ctls.get(stage)
            if ctl is None:
                continue
            mine = {k: own for k, (own, run) in rows.items() if ctl._map.value(k) == run and own != run}
            for _ in range(2):                # a write may move another of them along: once more, only what differs
                for key, own in mine.items():
                    if ctl._map.value(key) != own:
                        ctl._map.insert(key, own)
                        handler = getattr(ctl, "_on_value_changed", None)
                        if callable(handler):
                            handler(key, own)
            if mine:
                logger.info("Auto Convert: %s has its own settings back: %s", stage, ", ".join(sorted(mine)))
        self._save()

    def _save(self) -> None:
        if self._keep:
            from studio import settings_store
            settings_store.save(OWNER, self._held)


#: the session's one
borrowed = Borrowed()
