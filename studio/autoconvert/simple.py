"""simple.py -- what Auto Convert's Cinema mode shows of a run (user, 2026-11-16): the whole film as one
row of scenes, how far the run is in plain words, and the time left. Read from the run's Journal only --
nothing here writes it, starts anything or touches Qt, so the page can be worked out on every change.

A scene's state, for the strip:

    done      merged (it's in 3D)
    failed    a stage failed on it, or it was skipped after one did (the movie keeps the 2D picture there)
    now       the scene the current step is working on (its first one still pending)
    partial   some stages done, waiting for the rest (the "all scenes through each step" order)
    waiting   nothing done yet

and its `level`, the colour the strip gives it (user, 2026-11-16): the furthest stage done or running on it --
"" (nothing yet), "depth" (DepthCrafter, and Prepare after it), "splat", "inpaint", "merge".

`live` (Sequencer.live()): the step in hand's clips whose output is there already, before the run file says so
-- so the page follows the stage clip by clip.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from studio.autoconvert.plan import CLIP_STAGES

#: The stages in plain words, as the Cinema page says what is happening (user, 2026-11-16).
DOING = {
    "scenecut": "Finding the scenes...",
    "depthcrafter": "Creating depth map...",
    "prepare": "Choosing each scene's 3D...",
    "splatting": "Splatting...",
    "inpainting": "Inpainting...",
    "merging": "Merging...",
    "final": "Joining the movie...",
}
#: The strip's colour for a stage, done or running (Prepare keeps DepthCrafter's: it only writes settings).
LEVEL = {"depthcrafter": "depth", "prepare": "depth", "splatting": "splat", "inpainting": "inpaint",
         "merging": "merge"}
#: Each clip stage's share of a scene's time, for the stages a run hasn't timed yet. GUESSES, not measured
#: (DepthCrafter and Inpainting are the long ones); a stage that has finished a scene goes by its own time.
WEIGHTS = {"depthcrafter": 35.0, "prepare": 1.0, "splatting": 8.0, "inpainting": 50.0, "merging": 6.0}
#: Inpainting V2's time against V1's (user, 2026-12-14: V2 a higher-quality option the estimate counts), by its steps
#: and the Inpaint Quality: timing.py's models with this PC's page settings, V2 at its own heights (480 / 512 / 640)
#: against V1's (the 500s / 600s / 700s) -- only until the run has timed its own Inpainting scenes
V2_TIME = {4: {"quick": 1.3, "balanced": 1.03, "best": 1.16}, 6: {"quick": 1.85, "balanced": 1.46, "best": 1.65}}


def weights(options: Any = None) -> Dict[str, float]:
    """WEIGHTS for a run with these options: Inpainting's share by its engine (and V2's steps and Quality)."""
    out = dict(WEIGHTS)
    if getattr(options, "inpaint_engine", "v1") == "v2":
        steps = 6 if int(getattr(options, "v2_steps", 4) or 4) >= 6 else 4
        out["inpainting"] = WEIGHTS["inpainting"] * V2_TIME[steps].get(getattr(options, "quality", "balanced"), 1.2)
    return out
#: The final join, as a share of all the scenes' work (a guess too).
FINAL_SHARE = 0.02


def _done_in(journal: Any, live: Optional[Dict[str, Any]]):
    """status(stage, clip) -> the journal's status, "done" too for a clip the live look found finished."""
    stage = (live or {}).get("stage", "")
    early = set((live or {}).get("done") or ())

    def status(st: str, clip: str) -> str:
        got = journal.clip_status(st, clip)["status"]
        if got == "pending" and st == stage and clip in early:
            return "done"
        return got
    return status


def _now_clip(journal: Any, live: Optional[Dict[str, Any]], status) -> tuple:
    """(the clip being worked on, its stage), ("", "") when none."""
    nxt = journal.next_step()
    if not nxt or nxt["stage"] not in CLIP_STAGES or journal.state not in ("running", "pausing"):
        return "", ""
    stage = nxt["stage"]
    order = list((live or {}).get("clips") or []) if (live or {}).get("stage") == stage else []
    for c in order + [c for c in nxt["clips"] if c not in order]:
        if status(stage, c) == "pending":
            return c, stage
    return "", ""


def _parse(stamp: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(stamp))
    except (TypeError, ValueError):
        return None


def duration_text(seconds: float) -> str:
    """'3 h 12 min', '45 min', 'under a minute'."""
    seconds = max(0, int(seconds))
    h, m = divmod(seconds // 60, 60)
    if h:
        return f"{h} h {m} min" if m else f"{h} h"
    return f"{m} min" if m else "under a minute"


def scenes(journal: Any, live: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """One entry per clip, in order: {clip, state, level, stage (the furthest stage done or the one it failed
    in), error, done (0..1: the share of its steps done), base (the colour of the furthest step done: its whole
    bar on the strip; the step in hand fills over it in `level`'s, user 2026-11-19)}."""
    clips = journal.clips
    if not clips:
        return []
    status = _done_in(journal, live)
    now_clip, now_stage = _now_clip(journal, live, status)
    out = []
    for clip in clips:
        st = {s: status(s, clip) for s in CLIP_STAGES}
        bad = next((s for s in CLIP_STAGES if st[s] in ("failed", "skipped")), "")
        done = [s for s in CLIP_STAGES if st[s] == "done"]
        level = LEVEL.get(done[-1], "") if done else ""
        share = round(len(done) / len(CLIP_STAGES), 4)
        if bad:
            first_failed = next((s for s in CLIP_STAGES if st[s] == "failed"), bad)
            error = journal.clip_status(first_failed, clip)["error"]
            out.append({"clip": clip, "state": "failed", "level": "", "stage": first_failed,
                        "error": error or "Skipped after an earlier step failed.", "done": 0.0, "base": ""})
        elif st["merging"] == "done":
            out.append({"clip": clip, "state": "done", "level": "merge", "stage": "merging", "error": "", "done": 1.0,
                        "base": "merge"})
        elif clip == now_clip:
            out.append({"clip": clip, "state": "now", "level": LEVEL.get(now_stage, level), "stage": now_stage,
                        "error": "", "done": share, "base": level})
        else:
            out.append({"clip": clip, "state": "partial" if done else "waiting", "level": level,
                        "stage": done[-1] if done else "", "error": "", "done": share, "base": level})
    return out


def progress(journal: Any, live: Optional[Dict[str, Any]] = None) -> float:
    """0..1 over the whole run: each clip stage counts one, the final join one more; Scene Cut, before the
    clips are known, is 0."""
    clips = journal.clips
    if not clips:
        return 0.0
    status = _done_in(journal, live)
    final = next((x for x in journal.steps() if x["stage"] == "final"), None)
    units = len(clips) * len(CLIP_STAGES) + (1 if final is not None else 0)    # a test run joins nothing
    done = sum(1 for s in CLIP_STAGES for c in clips if status(s, c) in ("done", "failed", "skipped"))
    if final is not None and final["status"] == "done":
        done += 1
    return min(1.0, done / units)


def remaining(journal: Any, live: Optional[Dict[str, Any]] = None,
              parts: Optional[Dict[str, float]] = None,
              prior: Optional[Dict[str, Any]] = None) -> Optional[float]:
    """Seconds of work left, from the run's own working time (Journal.worked(): pauses and the hours
    Studio was closed don't count) -- each stage by what its scenes took so far, a stage not begun by
    `prior` (timing.estimate's {stages: {stage: seconds}} for this run: this PC's own speeds, user 2026-12-14
    "a live eta ... it should work with the 3 test scene option too") or, without one, by WEIGHTS beside the
    timed ones. With `prior` there is a time left from the start (Scene Cut, the first scene); without, None
    until a scene is through a stage. None too for a run file from before working time was kept."""
    clips = journal.clips
    w = journal.worked()
    if w["total"] is None:
        return None
    pri = {str(k): max(0.0, float(v or 0.0)) for k, v in ((prior or {}).get("stages") or {}).items()}
    if not clips:
        # the scenes not known yet (Scene Cut in hand): the estimate, less what Scene Cut has had
        if not pri:
            return None
        sc = max(0.0, pri.get("scenecut", 0.0) - float(w["stages"].get("scenecut") or 0.0))
        if parts is not None:
            parts["current"] = sc
        return sc + sum(v for k, v in pri.items() if k != "scenecut")
    status = _done_in(journal, live)
    table = {s: [status(s, c) for c in clips] for s in CLIP_STAGES}
    nxt = journal.next_step()
    current = nxt["stage"] if nxt else ""
    lost = [False] * len(clips)                     # failed or skipped in an earlier stage
    pending: Dict[str, int] = {}
    timed: Dict[str, tuple] = {}                    # stage -> (its seconds, the scenes they went on)
    opened = w.get("open") or {}
    in_hand = float(opened.get(current) or 0.0)
    for s in CLIP_STAGES:
        st = table[s]
        seen = sum(1 for x in st if x in ("done", "failed"))
        pending[s] = sum(1 for k, x in enumerate(st) if x == "pending" and not lost[k])
        # the stage's seconds on the clips it ENDED: without the time since its last one ended
        t = float(w["stages"].get(s) or 0.0) - float(opened.get(s) or 0.0)
        if seen >= 1 and t > 0:
            timed[s] = (t, seen)
        lost = [a or x in ("failed", "skipped") for a, x in zip(lost, st)]
    n_clips = len(clips)
    # the estimate's seconds for a scene of each stage: its whole stage over the scenes the run really has (the
    # estimate guessed their number before Scene Cut; the frames, which the work goes by, it knew)
    pri_per = {s: pri[s] / n_clips for s in CLIP_STAGES if s in pri}
    if not timed and not pri_per:
        return None
    if timed:
        wt = weights(getattr(journal, "options", None))
        unit = sum(t for t, _n in timed.values()) / sum(wt[s] * n for s, (_t, n) in timed.items())
    else:
        unit, wt = 0.0, weights(getattr(journal, "options", None))
    per = {s: (timed[s][0] / timed[s][1] if s in timed else pri_per[s] if s in pri_per else unit * wt[s])
           for s in CLIP_STAGES}
    left = sum(pending[s] * per[s] for s in CLIP_STAGES)
    cur = pending.get(current, 0) * per.get(current, 0.0)
    if current in per and pending.get(current):
        left -= min(in_hand, per[current])          # the scene in hand has had some of its time already
        cur -= min(in_hand, per[current])
    if parts is not None:
        # the step in hand's share of it: the page puts the stage's own live estimate in its place (DepthCrafter
        # and Inpainting's JobStats, user 2026-11-19: the time left wasn't live as Studio Mode's is)
        parts["current"] = max(0.0, cur)
    final = next((x for x in journal.steps() if x["stage"] == "final"), None)
    if final is not None and final["status"] != "done":      # a test run joins nothing (no final step)
        left += pri["final"] if "final" in pri else FINAL_SHARE * lost.count(False) * sum(per.values())
    return left


def pause_now_note(journal: Any, stage: str) -> str:
    """What Pause now costs right now, in one sentence (user, 2026-11-17): what is lost of the scene in hand,
    and how much work that is so far."""
    try:
        in_hand = float((journal.worked().get("open") or {}).get(stage) or 0.0)
        segments = bool(journal.options.dc_segments)
    except Exception:
        in_hand, segments = 0.0, False
    so_far = f" (about {duration_text(in_hand)} of work so far)" if in_hand >= 60 else ""
    if stage == "depthcrafter":
        if segments:
            return "Stops at once. Only the DepthCrafter window in progress is lost; Resume goes on from the next."
        return ("Stops at once. The depth map being made is lost and starts again on Resume" + so_far
                + ". Pause after this scene loses nothing.")
    if stage == "inpainting":
        return "Stops at once. Inpainting goes on from its last saved chunk on Resume."
    if stage == "final":
        return "Stops the movie being written; it is written again on Resume."
    if stage == "scenecut":
        return "Stops at once. Scene Cut starts again on Resume."
    if stage in ("splatting", "merging", "prepare"):
        return "Stops at once. The scene in hand starts again on Resume" + so_far + "."
    return "Stops at once. Everything finished so far is kept."


def facts(journal: Any, now: Optional[datetime] = None, live: Optional[Dict[str, Any]] = None,
          prior: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The words around the progress: {progress, doing, scene, scenes, elapsed, left, done_at}. `left` and
    `done_at` are "" until there is enough of the run to go by (2 % done)."""
    now = now or datetime.now()
    s = journal.summary()
    p = progress(journal, live)
    nxt = journal.next_step()
    stage = nxt["stage"] if nxt else ""
    total = s["clips_total"]
    scene = 0
    if nxt and stage in CLIP_STAGES and total:
        status = _done_in(journal, live)
        clip, _st = _now_clip(journal, live, status)
        if not clip:                               # paused: the first still to do
            clip = next((c for c in nxt["clips"] if status(stage, c) == "pending"), "")
        if clip:
            scene = journal.clips.index(clip) + 1
    started = _parse(s.get("created"))
    worked = journal.worked()["total"]
    # the time it WORKED (a pause, a night with Studio closed, is no work); an old run file kept none
    elapsed = worked if worked is not None else ((now - started).total_seconds() if started else 0.0)
    left = done_at = ""
    parts: Dict[str, float] = {}
    rem = remaining(journal, live, parts, prior) if p < 1 else None
    if rem is None and worked is None and p >= 0.02 and elapsed > 0 and p < 1:
        rem = elapsed * (1 - p) / p                # the old run file: by the clock, every stage alike
    if rem is not None:
        left = "less than a minute left" if rem < 60 else "about " + duration_text(rem) + " left"
        when = datetime.fromtimestamp(now.timestamp() + rem)
        day = "" if when.date() == now.date() else "tomorrow " if (when.date() - now.date()).days == 1 \
            else when.strftime("%a ")
        done_at = f"done {day}around {when.strftime('%H:%M')}"
    # `stage`: the step in hand (the page reads that stage's own progress through the scene from it)
    return {"progress": p, "stage": stage, "doing": DOING.get(stage, "") if s["state"] != "finished" else "Finished",
            "scene": scene, "scenes": total,
            "elapsed": duration_text(elapsed) if (started or worked is not None) else "",
            "pause_now": pause_now_note(journal, stage),
            "left": left, "done_at": done_at, "state": s["state"],
            # the same in seconds, and the step in hand's share of it (the page's live time left)
            "left_s": float(rem) if rem is not None else -1.0, "left_cur_s": float(parts.get("current", 0.0))}
