"""batch_eta.py -- the whole job's ETA on Splatting and Merging (user, 2026-12-12: "an overall eta
to splat and merge? clips are fast so ... only an eta for more than 1 clip in a job").

Worked out from the job's own pace: the seconds it has taken per frame so far (from the first clip's
start, over the finished clips' frames plus the running clips' share) x the frames still to do -- the
running clips' rest and the clips after them, their frame counts from Upcoming Jobs (ClipQueue).
A clip's own overhead (opening its readers, the encode) is in that pace only once a clip has finished,
so nothing is said (-1: "Batch N/A") until the first one has; it settles from there.

The stages' own (`by_clip`, 2026-12-28; Merging: "it originally said an hour and took 30 mins") charges a clip its own set-up
apart from its frames, lets the newest clips count most, and starts from the pace earlier jobs with the same
settings had (`set_prior`, kept by the controller) -- so one slow opening clip no longer sets the whole estimate,
and there is an ETA from the first clip on once such a job has been done. A running clip counts as far as it is
(Splatting reports that). High VRAM Mode (`set_jobs`): a clip's time is its own, start to finish, and the clips
left share the jobs -- never less than the longest one still running.

Toolkit-neutral and fed by the controllers only when their job reports progress -- never on a timer,
so the bar's line changes only as the job moves (Theme.calm: nothing redraws on its own in a job).

Clips are matched by name (`clip_key`): the stage's own reports ("filename", a High VRAM job's name)
against Upcoming Jobs' paths. When the stage's count of clips (`set_total`) and the clips still unseen
in the plan disagree, the clips left are taken at the mean frames of the ones known.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Callable, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".avi")


def clip_key(name: str) -> str:
    """A clip's name as the plan and the stage's reports both give it: the file name, case-folded,
    without a video extension ("clip_12.mp4", "C:/x/clip_12.MP4" and "clip_12" are one clip)."""
    base = os.path.basename(str(name or "").replace("\\", "/")).strip()
    stem, ext = os.path.splitext(base)
    return (stem if ext.lower() in _VIDEO_EXTS else base).casefold()


PRIOR_CLIPS = 4.0       # how many clips of this job an earlier job's pace weighs as much as
HALF_LIFE = 16.0        # clips back at which a finished clip counts half
LEARN_CLIPS = 3         # fewer finished clips than this teach nothing


def fit_pace(clips: Iterable[Tuple[float, float, float]]) -> Optional[Tuple[float, float]]:
    """(seconds a clip, seconds a frame) that best fit [(frames, seconds, weight)], or None. Errors count by
    their share of the clip's time, so the longest clips don't rule; neither figure is ever negative."""
    s0 = s1 = s2 = d0 = d1 = 0.0
    for f, d, w in clips:
        if f > 0 and d > 0 and w > 0:
            w = w / d
            s0, s1, s2, d0, d1 = s0 + w, s1 + w * f, s2 + w * f * f, d0 + w * d, d1 + w * f * d
    if s0 <= 0:
        return None
    det = s0 * s2 - s1 * s1
    if det > 1e-9 * s0 * s2:
        a, b = (s2 * d0 - s1 * d1) / det, (s0 * d1 - s1 * d0) / det
        if a >= 0 and b >= 0:
            return a, b
        if b < 0:
            return d0 / s0, 0.0
    return 0.0, d1 / s2


CHUNK_AS_FRAMES = 19.0   # a chunk's fixed cost in frames' worth, until the job's own clips say (V2, 2026-12-31)


def fit_chunks(clips: Iterable[Tuple[float, float, float]]) -> Optional[Tuple[float, float]]:
    """(seconds a chunk, seconds a processed frame) from the finished clips, oldest first: [(chunks, frames its
    chunks process, seconds)], or None. The newest count most (HALF_LIFE). CHUNK_AS_FRAMES weighs in as ten
    clips: ones of like length can't tell the two costs apart (ten did best over eleven of the user's jobs)."""
    clips = [c for c in clips if c[0] > 0 and c[1] > 0 and c[2] > 0]
    if not clips:
        return None
    nn = nf = ff = nt = ft = weight = 0.0
    for age, (n, f, t) in enumerate(reversed(clips)):
        w = 0.5 ** (age / HALF_LIFE) / t
        nn, nf, ff, nt, ft, weight = nn + w * n * n, nf + w * n * f, ff + w * f * f, nt + w * n * t, ft + w * f * t, weight + w
    k, r = 10 * weight / len(clips), CHUNK_AS_FRAMES
    nn, nf, ff = nn + k, nf - k * r, ff + k * r * r
    det = nn * ff - nf * nf
    if det <= 0:
        return None
    a, b = (ff * nt - nf * ft) / det, (nn * ft - nf * nt) / det
    if a >= 0 and b >= 0:
        return a, b
    n, f, t = (sum(c[i] for c in clips) for i in range(3))
    return (0.0, t / f) if a < 0 else (t / n, 0.0)


def load_pace(owner: str, key: str) -> Optional[Tuple[float, float]]:
    """The pace earlier jobs had at these settings (config/<owner>.json), or None."""
    from . import settings_store
    try:
        a, b = settings_store.load(owner).get("pace", {})[key]
        return max(0.0, float(a)), max(0.0, float(b))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def keep_pace(owner: str, key: str, new: Optional[Tuple[float, float]]) -> None:
    """A finished job's pace, meaned with what was known, for the next one like it."""
    if new is None or not key:
        return
    from . import settings_store
    old = load_pace(owner, key)
    if old is not None:
        new = tuple((o + n) / 2 for o, n in zip(old, new))
    try:
        pace = dict(settings_store.load(owner).get("pace") or {})
        pace[key] = [round(x, 4) for x in new]
        settings_store.save(owner, {"pace": pace})
    except Exception:
        logger.debug("The job's pace wasn't kept", exc_info=True)


class BatchEta:
    """One job's estimate. `begin` with the job's clips, then as the stage reports: `clip` (a clip
    starts; the one before it is done -- one clip at a time), or `start` / `finish` (High VRAM Mode's
    clips side by side), `progress` (how far a running clip is, 0..1) and `set_total` (the stage's own
    clip count). `eta()` is the seconds left, or -1 when there is nothing to say."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, by_clip: bool = False):
        self._clock = clock
        self._by_clip = by_clip
        self.begin([])

    def begin(self, clips: Iterable[Tuple[str, int]], total: int = -1) -> None:
        """The job's clips, [(path or name, frames)]; frames 0 = not counted. `total`: the job's clip
        count, when known apart from the list; 0 = not yet (no ETA until the stage says, `set_total`)."""
        self._plan: Dict[str, int] = {}
        for name, frames in clips or []:
            key = clip_key(name)
            if key:
                self._plan[key] = max(0, int(frames or 0))
        self._known: Dict[str, float] = {k: float(f) for k, f in self._plan.items() if f > 0}  # every count seen
        self._total = len(self._plan) if total is None or total < 0 else int(total)
        self._seen: set = set()
        self._running: Dict[str, List[float]] = {}     # key -> [frames, fraction]
        self._done_n = 0
        self._stage_done = 0        # the stage's own count of clips behind it (skipped ones too)
        self._done_frames = 0.0
        self._t0: Optional[float] = None
        self._last = 0.0                               # when the clip before was done
        self._times: List[Tuple[float, float]] = []    # by_clip: each finished clip's (frames, seconds)
        self._prior: Optional[Tuple[float, float]] = None
        self._jobs = 1
        self._most = 0                                 # the most clips seen running at once
        self._started: Dict[str, float] = {}           # by_clip: when each running clip started

    def set_jobs(self, n: int) -> None:
        """by_clip: how many clips run side by side (High VRAM Mode), after `begin`."""
        self._jobs = max(1, int(n or 1))

    def set_prior(self, pace: Optional[Tuple[float, float]]) -> None:
        """by_clip: earlier jobs' (seconds a clip, seconds a frame) at these settings, or None."""
        self._prior = pace

    def learned(self) -> Optional[Tuple[float, float]]:
        """by_clip: this job's own pace, for `set_prior` later; None when too few clips finished."""
        return fit_pace((f, d, 1.0) for f, d in self._times) if len(self._times) >= LEARN_CLIPS else None

    def _pace(self) -> Optional[Tuple[float, float]]:
        n = len(self._times)
        rows = [(f, d, 0.5 ** ((n - 1 - i) / HALF_LIFE)) for i, (f, d) in enumerate(self._times)]
        for key, (frames, part) in self._running.items():         # a clip under way: what it has done so far
            spent = self._clock() - (self._started.get(key, self._last) if self._jobs > 1 else self._last)
            if part >= 0.1 and frames > 0 and spent >= 1.0:
                rows.append((frames * part, spent, part))
        if self._prior is not None:
            a, b = self._prior
            mean = (sum(f for f, _d in self._times) / n if n else self._mean()) or 1.0
            rows += [(f, a + b * f, PRIOR_CLIPS / 2) for f in (0.5 * mean, 1.5 * mean)]
        elif n < 2 and rows:                                      # one clip can't tell set-up from frames
            return 0.0, sum(d for _f, d, _w in rows) / sum(f for f, _d, _w in rows)
        return fit_pace(rows)

    @property
    def total(self) -> int:
        """The job's clip count: the stage's own, once it has said."""
        return self._total

    @property
    def multi(self) -> bool:
        """More than one clip in the job: only then is there an ETA (a single clip is quick)."""
        return self._total > 1

    def set_total(self, n: int) -> None:
        try:
            n = int(n)
        except (TypeError, ValueError):
            return
        if n > 0:
            self._total = n

    def set_done(self, n: int) -> None:
        """The stage's own count of clips behind it -- a skipped clip never runs here, but is not to come."""
        try:
            self._stage_done = max(self._stage_done, int(n))
        except (TypeError, ValueError):
            pass

    def _frames_for(self, key: str, frames: int = 0) -> float:
        frames = int(frames or 0)
        if frames > 0:
            return float(frames)
        return float(self._plan.get(key, 0))

    def start(self, name: str, frames: int = 0) -> None:
        """A clip starts, the others running carry on (High VRAM Mode)."""
        key = clip_key(name)
        if not key:
            return
        if self._t0 is None:
            self._t0 = self._last = self._clock()
        self._seen.add(key)
        if key in self._running:
            if frames:
                self._running[key][0] = float(frames)
                self._known[key] = float(frames)
            return
        self._running[key] = [self._frames_for(key, frames), 0.0]
        self._started[key] = self._clock()
        self._most = max(self._most, len(self._running))
        if self._running[key][0] > 0:
            self._known[key] = self._running[key][0]

    def clip(self, name: str, frames: int = 0) -> None:
        """One clip at a time: `name` starts, the clip before it is done."""
        key = clip_key(name)
        if not key or key in self._running:
            if key and frames:
                self._running[key][0] = float(frames)
                self._known[key] = float(frames)
            return
        for other in list(self._running):
            self.finish(other)
        self.start(name, frames)

    def running(self) -> List[str]:
        """The running clips' keys."""
        return list(self._running)

    def frames(self, name: str) -> float:
        """A running clip's frame count (0: not known)."""
        return self._running.get(clip_key(name), [0.0])[0]

    def set_frames(self, name: Optional[str], frames: int) -> None:
        """The running clip's frame count, once the stage has read it (None: the only one running)."""
        key = clip_key(name) if name else (next(iter(self._running)) if len(self._running) == 1 else "")
        if key in self._running and int(frames or 0) > 0:
            self._running[key][0] = float(frames)
            self._known[key] = float(frames)

    def progress(self, name: Optional[str], fraction: float) -> None:
        """How far a running clip is, 0..1 (None: the only one running)."""
        key = clip_key(name) if name else (next(iter(self._running)) if len(self._running) == 1 else "")
        if key in self._running:
            self._running[key][1] = max(0.0, min(1.0, float(fraction or 0.0)))

    def finish(self, name: Optional[str] = None) -> None:
        """A clip is done (None: every one running)."""
        keys = [clip_key(name)] if name else list(self._running)
        for key in keys:
            run = self._running.pop(key, None)
            if run is None:
                continue
            self._done_n += 1
            frames = run[0] if run[0] > 0 else self._mean()
            self._done_frames += frames
            now = self._clock()
            spent = now - (self._started.get(key, self._last) if self._jobs > 1 else self._last)
            if frames > 0 and spent >= 1.0:       # quicker: it failed or had nothing to do
                self._times.append((frames, spent))
            self._last = now

    def _mean(self) -> float:
        """The mean frames of every clip counted -- planned, running or done -- each once."""
        known = list(self._known.values())
        return sum(known) / len(known) if known else 0.0

    def eta(self) -> float:
        """Seconds left for the whole job, or -1: one clip only, no clip finished yet (by_clip: and no earlier
        job's pace either), or no frames known."""
        if not self.multi or self._t0 is None or (self._done_n < 1 and self._prior is None):
            return -1.0
        mean = self._mean()
        running_done = sum((r[0] if r[0] > 0 else mean) * r[1] for r in self._running.values())
        done = self._done_frames + running_done
        if self._by_clip:
            per = self._pace()
            if per is None or mean <= 0:
                return -1.0
        elif done <= 0:
            return -1.0
        left = sum((r[0] if r[0] > 0 else mean) * (1.0 - r[1]) for r in self._running.values())
        to_come = max(0, self._total - max(self._done_n, self._stage_done) - len(self._running))
        unseen = [f for k, f in self._plan.items() if k not in self._seen]
        if len(unseen) == to_come:
            left += sum(f if f > 0 else mean for f in unseen)
        else:
            left += to_come * mean
        if self._by_clip:
            secs = max(0.0, per[0] * (to_come + sum(1.0 - r[1] for r in self._running.values())) + per[1] * left)
            if self._jobs < 2:
                return secs
            longest = max(((per[0] + per[1] * (r[0] if r[0] > 0 else mean)) * (1.0 - r[1])
                           for r in self._running.values()), default=0.0)
            # the jobs asked for, until as many clips have finished: then as many as the card had room for
            at_once = self._jobs if self._done_n < self._jobs else min(self._jobs, max(1, self._most))
            return max(longest, secs / at_once)
        return max(0.0, max(0.0, self._clock() - self._t0) / done * left)
