"""editors.py -- Fill Reach's editor. (Hole Shift, v1's region editor, lived here too until the user removed it,
2026-12-03: "not as useful as i thought". Its sibling, Vertical Warp Fix, went 2026-09-28: the Depth Map Editor
fixes vertical warp at the source.)

v1 builds it as a Tk Toplevel whose logic lives in closures inside one long
method (splatting_gui._dilreg_open), so unlike the rest of the
preview they cannot be generated. This is that logic, rule for rule, over the
generated engine's own state -- ``dilate_regions``, the
caches every preview render leaves (``_dilreg_last_splat``,
``_dilreg_last_occ``, ``_warp_last_disp``) and v1's sidecar save. The
window is QML (FillReachWindow.qml); every call here
runs on the preview's worker thread, like everything else that touches the
engine.

Coordinates arrive normalised (0..1 of the frame): QML knows where the
picture is drawn, this file knows the frame's pixel size.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import cv2
import numpy as np
from PIL import Image

from core.common import dilate_regions
from core.common import fill_reach as _fr

logger = logging.getLogger("splatting.v2.preview")

NO_SPLAT = ("No splat available yet.\n\nLoad a frame in a mode that warps (Splat Result, an anaglyph, "
            "or SBS), then reopen this window.")

def _apply(eng) -> None:
    """v1 _dilreg_apply: re-render the preview, then persist."""
    try:
        if eng.previewer.source_readers:
            eng.previewer.update_preview()
    except Exception:
        logger.debug("Editor: preview re-render failed", exc_info=True)
    try:
        if eng.auto_save_sidecar_var.get():
            eng._save_current_sidecar_data(is_auto_save=True)
    except Exception:
        logger.debug("Editor: sidecar auto-save failed", exc_info=True)


# =============================================================================
# Fill Reach (user, 2026-11-23; core/common/fill_reach.py)
# =============================================================================


class FillReach:
    """Boxes over the holes whose masks should reach further on their background side, kept in the clip's
    sidecar ("fill_reach") as they're edited. The window shows the splat of the frame on screen: holes red, what
    Fill Reach adds green, the boxes outlined (the selected one yellow). A click puts a box there; a
    click in a box selects it; a drag moves the selected box, a drag from its bottom-right corner resizes it (on
    this frame's keyframe). The render reads the same sidecar key (core/splatting/batch_processing).

    A new box is a set size centred on the click: a splat's holes all join up across the frame (deliverus00130927:
    one component 1184 px wide, closed or not), so "the hole under the click" can't size it."""

    #: a new box's size, of the frame
    NEW_W, NEW_H = 0.08, 0.35

    def __init__(self, eng):
        self.eng = eng
        self.frame = 0
        self.occ = None
        self.reach = _fr.FillReach()
        self.sel: Optional[int] = None
        self.path: Optional[str] = None
        self.open = False
        #: what a click on the picture makes: "reach" (a box), "depth" (a pick by the hole's occluder), "block"
        self.tool = "reach"
        self.note = ""                  # why the last click made nothing, shown in the window (else only the status bar)

    # ---- the clip's sidecar ----------------------------------------------------------------------

    def _sidecar_path(self) -> Optional[str]:
        try:
            found = self.eng._get_current_sidecar_paths_and_data()
        except Exception:
            return None
        return found[0] if found else None

    def _load(self) -> None:
        import os
        from core.common.atomic_json import read_json
        self.path = self._sidecar_path()
        data = {}
        if self.path and os.path.isfile(self.path):
            try:
                data = read_json(self.path) or {}
            except Exception:
                logger.warning("Fill Reach: %s can't be read", self.path, exc_info=True)
        self.reach = _fr.FillReach.from_dict(data.get(_fr.SIDECAR_KEY) if isinstance(data, dict) else None)
        self._attach_subjects()
        self.sel = None

    def _attach_subjects(self) -> None:
        """The subject boxes' tracked masks, read again from their file (after a track)."""
        self.reach.attach_subjects(_fr.subjects_path(self.path) if self.path else None)

    def _save(self) -> None:
        """The key into the clip's sidecar, the rest of the file as it was; a clip without one gets one
        built the way every sidecar save builds it (the engine's own, with this key added)."""
        import os
        from core.common.atomic_json import read_json
        # the preview's buffered frames were drawn with the old boxes: Fill Reach isn't among the settings its
        # buffer is keyed by, so a frame drawn again came back from it unchanged (user, 2026-11-23)
        buf = getattr(getattr(self.eng, "previewer", None), "_frame_buffer", None)
        if buf is not None:
            try:
                buf.clear()
            except Exception:
                logger.debug("Fill Reach: preview buffer not cleared", exc_info=True)
        path = self._sidecar_path()
        if not path:
            return
        d = self.reach.to_dict()
        if not os.path.isfile(path):
            if d is not None:
                self.eng._save_current_sidecar_data(is_auto_save=True, extra_data={_fr.SIDECAR_KEY: d})
            return
        try:
            data = read_json(path)
        except Exception:
            logger.warning("Fill Reach: not saved -- %s can't be read", path, exc_info=True)
            return
        if not isinstance(data, dict):
            return
        _fr.inject_into_sidecar_dict(data, self.reach)
        if not self.eng.sidecar_manager.save_sidecar_data(path, data):
            logger.warning("Fill Reach: not saved to %s", path)

    # ---- opening -----------------------------------------------------------------------------------

    def start(self) -> Optional[str]:
        e = self.eng
        if e._dilreg_last_occ is None or e._dilreg_last_splat is None:
            return NO_SPLAT
        self.frame = int(getattr(e.previewer, "last_loaded_frame_index", 0) or 0)
        self.occ = e._dilreg_last_occ
        self._load()
        self.open = True
        return None

    def close(self) -> None:
        """Closed (the preview queues a render of the main preview after it: preview.closeEditor)."""
        self.open = False

    # ---- helpers -------------------------------------------------------------------------------------

    def _boxes(self) -> list:
        return self.reach.boxes_at(self.frame)

    def _selected_box(self):
        return next((b for b in self._boxes() if b.id == self.sel), None)

    def _depth_disp(self):
        """The shown frame's source depth and the warp's disparity (preview_engine caches both), at the hole mask's
        size; (None, None) when the preview hasn't made them."""
        e, occ = self.eng, self.occ
        depth, disp = getattr(e, "_fr_last_depth", None), getattr(e, "_warp_last_disp", None)
        if depth is None or disp is None or occ is None:
            return None, None
        h, w = occ.shape[:2]
        if depth.shape[:2] != (h, w):
            depth = cv2.resize(depth.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
        if disp.shape[:2] != (h, w):
            disp = cv2.resize(disp.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR) * (w / disp.shape[1])
        return depth, disp

    PICK_NEAR = 6       # px at the hole mask's size: a click this close to a hole picks it

    def _hole_near(self, nx: float, ny: float):
        """(the row-closed hole, the hole pixel nearest the click within PICK_NEAR) or (hole, None). Closed as the
        render reads it: a striped hole (splat threads between its lines -- user, 2026-11-24, school powers00031873
        beside MJ's hair) put most clicks on a thread, which is no hole, so Pick by Depth picked nothing."""
        h, w = self.occ.shape[:2]
        hole = _fr._close_rows(self.occ > 0.5, w, np)
        mx, my = min(w - 1, max(0, int(nx * w))), min(h - 1, max(0, int(ny * h)))
        r = self.PICK_NEAR
        y0, x0 = max(0, my - r), max(0, mx - r)
        win = hole[y0:my + r + 1, x0:mx + r + 1]
        ys, xs = np.nonzero(win)
        if len(ys) == 0:
            return hole, None
        k = int(np.argmin((ys + y0 - my) ** 2 + (xs + x0 - mx) ** 2))
        return hole, (int(ys[k] + y0), int(xs[k] + x0))

    def _occluder_at(self, nx: float, ny: float) -> Optional[float]:
        """The depth of what made the hole under (or right beside) the click -- its left edge's -- or None off the
        holes."""
        depth, disp = self._depth_disp()
        if depth is None:
            return None
        hole, at = self._hole_near(nx, ny)
        if at is None:
            return None
        occ = _fr.occluder_depth(hole, depth, disp, "right")   # as the render reads it
        v = float(occ[at])
        return v if v >= 0 else None

    def _to_source(self, nx: float, ny: float):
        """A click on the warped picture (the right eye) as a point in the SOURCE frame's 0..1: the source pixel of
        that row whose warp lands nearest the click, the nearest one winning (what's seen there). The click as it
        is when the preview has no depth yet."""
        depth, disp = self._depth_disp()
        if depth is None:
            return float(nx), float(ny)
        h, w = depth.shape[:2]
        y = min(h - 1, max(0, int(ny * h)))
        mx = nx * w
        xs = np.arange(w, dtype=np.float32)
        xt = xs - disp[y].astype(np.float32)
        near = np.abs(xt - mx) <= 1.0
        if not near.any():
            near = np.abs(xt - mx) <= max(2.0, w / 200.0)
        if not near.any():
            return float(nx), float(ny)
        cand = np.nonzero(near)[0]
        x = int(cand[int(np.argmax(depth[y, cand]))])
        return (x + 0.5) / w, float(ny)

    def _to_warped(self, sx: float, sy: float):
        """A source-frame point (0..1) where the warp puts it in the picture (0..1)."""
        depth, disp = self._depth_disp()
        if depth is None:
            return sx, sy
        h, w = depth.shape[:2]
        x = min(w - 1, max(0, int(sx * w)))
        y = min(h - 1, max(0, int(sy * h)))
        return (x + 0.5 - float(disp[y, x])) / w, sy

    def _subject_mask_warped(self, box_id: int):
        """The subject's tracked mask on this frame, warped into the picture (the nearest thing winning), at the
        hole mask's size; None when it isn't tracked here."""
        depth, disp = self._depth_disp()
        subj = self.reach.subjects
        if depth is None or subj is None or self.occ is None:
            return None
        h, w = self.occ.shape[:2]
        m = subj.mask(box_id, self.frame, h, w)
        if m is None:
            return None
        xs = np.arange(w)[None, :].repeat(h, 0)
        xt = np.rint(xs - disp).astype(np.int64)
        ok = (xt >= 0) & (xt < w)
        rows = np.arange(h)[:, None].repeat(w, 1)
        dep = depth.astype(np.float32)
        warped = np.full((h, w), -1.0, np.float32)
        np.maximum.at(warped, (rows[ok], xt[ok]), dep[ok])
        mine = ok & m
        wm = np.full((h, w), -1.0, np.float32)
        np.maximum.at(wm, (rows[mine], xt[mine]), dep[mine])
        return (wm >= 0) & (wm >= warped - 1e-6)

    def _subjects(self) -> list:
        return [b for b in self._boxes() if b.kind == "subject"]

    def _edit_box(self, box_id: int, **changes) -> bool:
        kf = self.reach.ensure_keyframe(self.frame)
        for i, b in enumerate(kf.boxes):
            if b.id == box_id:
                kf.boxes[i] = _fr.Box(**{**b.to_dict(), **changes}).clean()
                return True
        return False

    # ---- the picture ---------------------------------------------------------------------------------

    def render(self) -> Optional[Image.Image]:
        e = self.eng
        occ, splat = e._dilreg_last_occ, e._dilreg_last_splat
        if occ is None or splat is None:
            return None
        if self._sidecar_path() != self.path:          # another clip loaded meanwhile: its own boxes
            self._load()
        self.frame = int(getattr(e.previewer, "last_loaded_frame_index", self.frame) or 0)
        self.occ = occ
        h, w = occ.shape[:2]
        if splat.shape[:2] != (h, w):
            splat = cv2.resize(splat, (w, h), interpolation=cv2.INTER_AREA)
        if splat.ndim == 2:
            splat = np.repeat(splat[..., None], 3, axis=2)
        out = np.ascontiguousarray(np.clip(splat, 0, 255).astype(np.uint8))
        hole = occ > 0.5
        depth, disp = self._depth_disp()
        grown = _fr.apply(occ.astype(np.float32)[None, None], [self.frame], self.reach, "right",
                          None if depth is None else depth[None, None],
                          None if disp is None else disp[None, None])[0, 0] > 0.5
        added = grown & ~hole
        for m, colour, alpha in ((hole, (235, 90, 60), 0.40), (added, (60, 235, 110), 0.62)):
            if m.any():
                out[m] = np.clip(out[m].astype(np.float32) * (1 - alpha) + np.array(colour, np.float32) * alpha,
                                 0, 255).astype(np.uint8)
        t = max(1, w // 640)
        for b in self._subjects():
            sel = b.id == self.sel
            if sel:
                wm = self._subject_mask_warped(b.id)
                if wm is not None and wm.any():
                    cs, _ = cv2.findContours(wm.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    cv2.drawContours(out, cs, -1, (255, 220, 40), t * 2)
            if b.pframe == self.frame or sel:
                for x, y, lab in b.points:
                    wx, wy = self._to_warped(x, y)
                    c = (int(wx * w), int(wy * h))
                    r = max(4, 5 * t)
                    if lab:
                        cv2.circle(out, c, r, (60, 235, 110), -1)
                        cv2.circle(out, c, r, (0, 0, 0), 1)
                    else:
                        cv2.line(out, (c[0] - r, c[1] - r), (c[0] + r, c[1] + r), (235, 60, 60), 2 * t)
                        cv2.line(out, (c[0] - r, c[1] + r), (c[0] + r, c[1] - r), (235, 60, 60), 2 * t)
        for b in self._boxes():
            if b.kind == "subject":
                continue                                   # the whole frame: its clicks and outline say it
            p0 = (int(b.x * w), int(b.y * h))
            p1 = (int((b.x + b.w) * w) - 1, int((b.y + b.h) * h) - 1)
            sel = b.id == self.sel
            if b.kind == "depth" and not sel and b.w > 0.99 and b.h > 0.99:
                continue                                   # a pick over the whole frame: its green says it all
            colour = (255, 220, 40) if sel else {"block": (70, 150, 255), "depth": (90, 230, 230)}.get(b.kind, (235, 235, 235))
            cv2.rectangle(out, p0, p1, colour, t * (2 if sel else 1))
            if b.kind == "block":                          # hatched: no reach goes in here
                sub = out[p0[1]:p1[1] + 1, p0[0]:p1[0] + 1]   # a view: lines drawn on it are clipped to the box
                bh = sub.shape[0]
                for k in range(-bh, sub.shape[1], max(8, 12 * t)):
                    cv2.line(sub, (k, 0), (k + bh, bh), (70, 150, 255), 1)
        return Image.fromarray(out)

    def state(self) -> Dict[str, Any]:
        b = self._selected_box()
        kf = self.reach.keyframe_on(self.frame) if self.reach.keyed else None
        n = len(self._boxes())
        return {
            "frame": self.frame,
            "selected": b is not None,
            "px": float(b.px) if b is not None else float(_fr.DEFAULT_PX),
            "box": [b.x, b.y, b.w, b.h] if b is not None else [],
            "kind": b.kind if b is not None else "",
            "depth": float(b.depth) if b is not None and b.kind == "depth" else -1.0,
            "tol": float(b.tol) if b is not None else float(_fr.DEFAULT_TOL),
            "front": float(b.front) if b is not None else 0.0,
            "tool": self.tool,
            "hasDepth": self._depth_disp()[0] is not None,
            "boxes": n,
            "keyed": bool(self.reach.keyed),
            "keys": len(self.reach.keyframes) if self.reach.keyed else 0,
            "onKey": kf is not None,
            "glide": bool(kf is not None and kf.kind == "dynamic"),
            "note": self.note,
            "info": (f"{n} box(es) · {len(self.reach.keyframes)} keyframe(s)" if self.reach.keyed
                     else f"{n} box(es) · the whole clip"),
            "subject": self._subject_state(b),
        }

    def _source_path(self) -> str:
        pv = getattr(self.eng, "previewer", None)
        try:
            return str(pv.video_list[pv.current_video_index].get("source_video") or "")
        except Exception:
            return ""

    def _subject_state(self, b) -> Dict[str, Any]:
        """The selected subject box: its clicks, how far it's tracked, and the Track job's arguments
        (subject_track.SubjectTracker.track) -- {} when no subject box is selected."""
        if b is None or b.kind != "subject":
            return {}
        subj = self.reach.subjects
        frames = subj.frames(b.id) if subj is not None else []
        done = subj.tracked_points(b.id) if subj is not None else None
        now = [[round(float(x), 5), round(float(y), 5), int(l)] for x, y, l in b.points]
        stale = done is not None and [[round(float(p[0]), 5), round(float(p[1]), 5), int(p[2])] for p in done] != now
        return {
            "id": b.id,
            "clicks": len(b.points),
            "pframe": int(b.pframe),
            "tracked": len(frames),
            "trackedEver": done is not None,
            "stale": bool(stale),
            "track": {"source": self._source_path(), "sidecar": self.path or "", "box": int(b.id),
                      "frame": int(b.pframe), "points": now},
        }

    # ---- actions ---------------------------------------------------------------------------------------

    def click(self, nx: float, ny: float, label: int = 1) -> Optional[str]:
        """_click, its message kept for the window too. `label` 0: a right-click (Track Person: "not this")."""
        self.note = (self._subject_click(nx, ny, int(label)) if self.tool == "subject"
                     else self._click(nx, ny)) or ""
        return self.note or None

    def _subject_click(self, nx: float, ny: float, label: int) -> Optional[str]:
        """Track Person (user, 2026-11-25): a click on the person adds a point to the selected subject (a right-click
        one that isn't them); with none selected, a new subject starts there. Points sit on the frame they were made
        on -- clicks on another frame start over there (SAM 3 is prompted on one frame). Track runs SAM 3."""
        sx, sy = self._to_source(nx, ny)
        b = self._selected_box()
        if b is None or b.kind != "subject":
            if not label:
                return "Fill Reach: left-click the person first; a right-click marks what isn't them."
            box = _fr.Box(self.reach.next_id(), 0.0, 0.0, 1.0, 1.0, px=_fr.DEFAULT_PX, kind="subject",
                          points=((sx, sy, 1),), pframe=self.frame).clean()
            kf = self.reach.ensure_keyframe(self.frame)
            kf.boxes.append(box)
            if self.reach.keyed:
                for k in self.reach.keyframes:
                    if k.frame > kf.frame:
                        k.boxes.append(_fr.Box(**box.to_dict()))
            self.sel = box.id
            self._save()
            return None
        pts = list(b.points) if b.pframe == self.frame else []
        pts.append((sx, sy, 1 if label else 0))
        self._edit_all(b.id, points=tuple(pts), pframe=self.frame)
        self._save()
        return None

    def _edit_all(self, box_id: int, **changes) -> None:
        """A change on every keyframe holding the box (a subject's clicks are the clip's, not one keyframe's)."""
        for k in self.reach.keyframes:
            for i, x in enumerate(k.boxes):
                if x.id == box_id:
                    k.boxes[i] = _fr.Box(**{**x.to_dict(), **changes}).clean()

    def new_subject(self) -> None:
        """The next Track Person click starts another subject."""
        if self._selected_box() is not None and self._selected_box().kind == "subject":
            self.sel = None
        self.tool = "subject"

    def clear_points(self) -> Optional[str]:
        """The selected subject's clicks taken away (its tracked masks stay until it's tracked again)."""
        b = self._selected_box()
        if b is None or b.kind != "subject":
            return None
        self._edit_all(b.id, points=())
        self._save()
        return None

    def reload_subjects(self) -> None:
        """A Track finished: its masks read again (and the preview's buffered frames, drawn without them, dropped)."""
        self._attach_subjects()
        buf = getattr(getattr(self.eng, "previewer", None), "_frame_buffer", None)
        if buf is not None:
            try:
                buf.clear()
            except Exception:
                logger.debug("Fill Reach: preview buffer not cleared", exc_info=True)

    def select_subject(self, box_id: int) -> None:
        if any(b.id == int(box_id) and b.kind == "subject" for b in self._boxes()):
            self.sel = int(box_id)

    def _click(self, nx: float, ny: float) -> Optional[str]:
        """In a box (reach or block): select it; on a hole a depth pick takes: select that pick. Otherwise: with
        something selected, nothing selected; with nothing, what the tool makes -- a reach or block box centred
        there, or a depth pick of the hole under the click (the whole frame, its occluder's depth) -- selected
        (keyed: on this frame's keyframe and every later one, where it stays put)."""
        inside = [b for b in self._boxes() if b.kind not in ("depth", "subject") and b.contains(nx, ny)]
        if inside:
            self.sel = inside[-1].id
            return None
        for s in reversed(self._subjects()):              # on a tracked subject (its outline): select it
            wm = self._subject_mask_warped(s.id)
            if wm is not None:
                hh, ww = wm.shape
                if wm[min(hh - 1, max(0, int(ny * hh))), min(ww - 1, max(0, int(nx * ww)))]:
                    self.sel = s.id
                    return None
        occ = None
        picks = [b for b in self._boxes() if b.kind == "depth" and b.contains(nx, ny)]
        if picks:
            occ = self._occluder_at(nx, ny)
            hit = [b for b in picks if occ is not None and abs(occ - b.depth) <= b.tol]
            if hit:
                self.sel = hit[-1].id
                return None
        if self.sel is not None:
            self.sel = None
            return None
        if self.tool == "depth":
            occ = occ if occ is not None else self._occluder_at(nx, ny)
            if occ is None:
                if self._depth_disp()[0] is None:
                    return "Fill Reach: the preview has no depth for this frame yet -- show the splat once."
                if self._hole_near(nx, ny)[1] is not None:
                    return ("Fill Reach: nothing is in front of that hole (it runs to the frame's edge), so there "
                            "is no depth to pick -- use a box for it.")
                return "Fill Reach: click on a hole (red) to pick by depth."
            box = _fr.Box(self.reach.next_id(), 0.0, 0.0, 1.0, 1.0, px=_fr.DEFAULT_PX, kind="depth",
                          depth=occ, tol=_fr.DEFAULT_TOL).clean()
        else:
            box = _fr.Box(self.reach.next_id(), float(nx) - self.NEW_W / 2, float(ny) - self.NEW_H / 2,
                          self.NEW_W, self.NEW_H, px=_fr.DEFAULT_PX,
                          kind="block" if self.tool == "block" else "reach").clean()
        kf = self.reach.ensure_keyframe(self.frame)
        kf.boxes.append(box)
        if self.reach.keyed:
            for k in self.reach.keyframes:
                if k.frame > kf.frame:
                    k.boxes.append(_fr.Box(**box.to_dict()))
        self.sel = box.id
        self._save()
        return None

    def resize(self, dw: float, dh: float) -> Optional[str]:
        """The selected box's bottom-right corner dragged by (dw, dh) of the frame (this frame's keyframe)."""
        b = self._selected_box()
        if b is None:
            return None
        if self._edit_box(b.id, w=b.w + float(dw), h=b.h + float(dh)):
            self._save()
        return None

    def move(self, dx: float, dy: float) -> Optional[str]:
        """The selected box dragged by (dx, dy) of the frame (this frame's keyframe)."""
        b = self._selected_box()
        if b is None:
            return None
        if self._edit_box(b.id, x=b.x + float(dx), y=b.y + float(dy)):
            self._save()
        return None

    def set_tool(self, tool: str) -> None:
        """What a click makes next: "reach", "depth", "block" or "subject" (Track Person: its clicks)."""
        self.tool = tool if tool in _fr.BOX_KINDS else "reach"
        if self.tool == "subject":                        # the newest subject, ready for more clicks
            subs = self._subjects()
            b = self._selected_box()
            if (b is None or b.kind != "subject") and subs:
                self.sel = subs[-1].id

    def set_tol(self, value: float) -> Optional[str]:
        """The selected box's depth tolerance: a depth pick's, how close in depth counts as the same object; a reach
        box's ("front"), how far behind the box's main subject a hole may be made and still reach -- 0 off."""
        b = self._selected_box()
        if b is None or b.kind == "block":
            return "Fill Reach: select a box or a depth pick first."
        if self._edit_box(b.id, **({"tol": float(value)} if b.kind == "depth" else {"front": float(value)})):
            self._save()
        return None

    def set_px(self, value: float) -> Optional[str]:
        b = self._selected_box()
        if b is None:
            return "Fill Reach: select a box first."
        if self._edit_box(b.id, px=float(value)):
            self._save()
        return None

    def delete_box(self) -> Optional[str]:
        """The selected box, from every keyframe."""
        if self.sel is None:
            return None
        gone = self._selected_box()
        if gone is not None and gone.kind == "subject" and self.path:
            try:
                _fr.drop_subject(_fr.subjects_path(self.path), gone.id)    # its tracked masks with it
                self._attach_subjects()
            except Exception:
                logger.warning("Fill Reach: the subject's masks weren't removed", exc_info=True)
        for k in self.reach.keyframes:
            k.boxes = [b for b in k.boxes if b.id != self.sel]
        if not self.reach.keyed:
            self.reach.keyframes = [k for k in self.reach.keyframes if k.boxes]
        self.sel = None
        self._save()
        return None

    def set_keyed(self, on: bool) -> None:
        self.reach.set_keyed(bool(on), self.frame)
        self._save()

    def add_key(self) -> None:
        if self.reach.keyed:
            self.reach.ensure_keyframe(self.frame)
            self._save()

    def set_glide(self, on: bool) -> None:
        """This frame's keyframe glides in from the one before it (dynamic), or jumps on its frame (static)."""
        if not self.reach.keyed:
            return
        kf = self.reach.ensure_keyframe(self.frame)
        kf.kind = "dynamic" if on else "static"
        self._save()

    def del_key(self) -> None:
        if self.reach.delete_keyframe(self.frame):
            self._save()

    def clear_all(self) -> None:
        if self.path:                                      # the subjects' tracked masks go too
            import os
            try:
                os.remove(_fr.subjects_path(self.path))
            except OSError:
                pass
        self.reach = _fr.FillReach(keyed=self.reach.keyed)
        self.sel = None
        self._save()
