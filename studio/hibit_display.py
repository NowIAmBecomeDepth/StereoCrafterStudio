"""hibit_display.py -- the Splatting / Merging preview shown at 10 bits.

User, 2026-12-12: "make the preview read and show 10 bit like the render". The previews
read and process at 10 bits (fast_decode.render_reader); this is the last step, the
screen. Qt Quick's window is 8-bit in SDR -- Qt 6.11's swap chains are SDR (8-bit),
HDR10 or scRGB, the last two only with Windows HDR on -- so, as video players do, the
picture gets a Direct3D 11 swap chain of its own in DXGI_FORMAT_R10G10B10A2_UNORM: a
10-bit desktop shows all ten bits in a window, in SDR.

How (sr_display.py's Glasses-Free 3D view, without the weaver)
---
* A native child window sits over the visible part of the picture: click-through
  (HTTRANSPARENT), holes cut in it for popups, dialogs and toasts over it
  (SetWindowRgn). QML (HiBitView.qml) says where.
* The engines, while a view wants it (``wanted(stage)``), hand the finished picture
  here before their 8-bit cast (``offer``): float16 CHW, on the GPU when they ran
  there, tagged with an id that also rides on the 8-bit image (``info["hibit"]``).
  The glue passes that id on as the frame is shown (``shown``): the child shows only
  while the picture on the page is the one it holds -- anything else (a cached
  frame, a mode with no float picture, Frame Break's bars) hides it, and the page's
  own 8-bit picture underneath shows.
* One thread does every Direct3D call. A frame is cropped to the visible part,
  resized to the window's pixels (antialiased bilinear) and packed to 10:10:10:2 in
  torch, then copied straight into the back buffer: no shaders. It presents only
  when the frame or the placement changes -- nothing redraws on its own (a job
  running: Theme.calm, and a placement that changed then hides it instead).
"""

from __future__ import annotations

import ctypes
import itertools
import logging
import threading
from ctypes import wintypes
from typing import Dict, Optional, Tuple

from PySide6.QtCore import Property, QCoreApplication, QObject, QRect, QRectF, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication, QSurface, QWindow

from .sr_display import (_IID_TEX2D, _SWAP_DESC, _GUID, _HitThrough, _adapter_for, _com, _native_ok,
                         _release, _same_window)

logger = logging.getLogger("studio.hibit_display")

_R10G10B10A2 = 24
_OCCLUDED = 0x087A0001

_HUB: Optional["HiBitDisplay"] = None
_ids = itertools.count(1)
_lock = threading.Lock()
_frames: Dict[str, Tuple[int, object]] = {}     # stage -> (id, float16 CHW tensor): the latest offered
_wanting: set = set()                            # stages whose view wants 10-bit frames now


# ---- the engines' and the glue's side (any thread) ---------------------------------------

def wanted(stage: str) -> bool:
    """A view of `stage` wants 10-bit frames: the engine offers its picture (and skips its
    replay cache, whose frames carry none)."""
    return bool(stage) and stage in _wanting


def offer(stage: str, picture, brightness=1.0) -> int:
    """The engine's finished picture, before its 8-bit cast: float CHW in 0..1 (a torch
    tensor, any device), lifted by the view-only Preview Brightness as the 8-bit one is.
    Kept as float16 -- the latest one per stage. Returns its id."""
    import torch
    t = picture.detach()
    if t.dim() == 4:
        t = t[0]
    t = t[:3]
    try:
        b = float(brightness)
    except (TypeError, ValueError):
        b = 1.0
    if abs(b - 1.0) > 1e-6:
        t = t * b
    t = t.clamp(0, 1).to(torch.float16)
    n = next(_ids)
    with _lock:
        _frames[stage] = (n, t)
    return n


def shown(stage: str, frame_id: Optional[int]) -> None:
    """The page now shows the frame tagged `frame_id` (None: a frame with no 10-bit picture)."""
    hub = _HUB
    if hub is not None:
        hub._sig_shown.emit(stage, int(frame_id or 0))


def _frame(stage: str, frame_id: int):
    with _lock:
        f = _frames.get(stage)
    return f[1] if f is not None and f[0] == frame_id else None


def _frames_to_cpu() -> None:
    with _lock:
        for stage, (n, t) in list(_frames.items()):
            if getattr(t, "is_cuda", False):
                _frames[stage] = (n, t.cpu())


def _drop_frame(stage: str) -> None:
    with _lock:
        _frames.pop(stage, None)


# ---- the picture into a 10-bit buffer -------------------------------------------------------

def pack(picture, crop, size) -> "object":
    """`picture` (float CHW, 0..1) cropped to `crop` (fractions x0, y0, x1, y1), resized to
    `size` (w, h) and packed as DXGI R10G10B10A2_UNORM words: a uint32 numpy array (h, w)."""
    import numpy as np
    import torch
    import torch.nn.functional as F
    _, H, W = picture.shape
    x0, y0, x1, y1 = crop
    c0, r0 = max(0, min(W - 1, int(round(x0 * W)))), max(0, min(H - 1, int(round(y0 * H))))
    c1, r1 = max(c0 + 1, min(W, int(round(x1 * W)))), max(r0 + 1, min(H, int(round(y1 * H))))
    w, h = int(size[0]), int(size[1])
    t = picture[:, r0:r1, c0:c1].float().unsqueeze(0)
    if (t.shape[2], t.shape[3]) != (h, w):
        down = h < t.shape[2] or w < t.shape[3]
        t = F.interpolate(t, size=(h, w), mode="bilinear", align_corners=False, antialias=down)
    q = (t[0].clamp(0, 1) * 1023.0 + 0.5).to(torch.int32)
    # alpha 3 (opaque) in the top two bits: 0xC0000000 as an int32
    words = q[0] | (q[1] << 10) | (q[2] << 20) | torch.tensor(-(1 << 30), dtype=torch.int32, device=q.device)
    return np.ascontiguousarray(words.cpu().numpy()).view(np.uint32)


class _Surface:
    """The child window's device and 10-bit swap chain. Render thread only."""

    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        rect = wintypes.RECT()
        ctypes.windll.user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        self.w, self.h = max(1, rect.right), max(1, rect.bottom)
        desc = _SWAP_DESC()
        desc.mode.w, desc.mode.h, desc.mode.fmt = self.w, self.h, _R10G10B10A2
        desc.count, desc.usage, desc.buffers = 1, 0x20, 2          # RENDER_TARGET_OUTPUT
        desc.hwnd, desc.windowed, desc.effect = hwnd, 1, 4         # FLIP_DISCARD
        adapter = _adapter_for(hwnd)
        self.sc, self.dev, self.ctx = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
        hr = ctypes.windll.d3d11.D3D11CreateDeviceAndSwapChain(
            adapter, 0 if adapter else 1, None, 0, None, 0, 7, ctypes.byref(desc),
            ctypes.byref(self.sc), ctypes.byref(self.dev), None, ctypes.byref(self.ctx))
        _release(adapter)
        if hr != 0:
            raise OSError(f"D3D11CreateDeviceAndSwapChain (10-bit) failed: 0x{hr & 0xFFFFFFFF:08X}")

    def sync_size(self) -> bool:
        rect = wintypes.RECT()
        ctypes.windll.user32.GetClientRect(wintypes.HWND(self.hwnd), ctypes.byref(rect))
        w, h = max(1, rect.right), max(1, rect.bottom)
        if (w, h) == (self.w, self.h):
            return False
        _com(self.ctx, 111, None)(self.ctx)                          # Flush
        hr = _com(self.sc, 13, ctypes.c_long, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
                  ctypes.c_uint)(self.sc, 0, w, h, 0, 0)
        if hr != 0:
            raise OSError(f"ResizeBuffers failed (0x{hr & 0xFFFFFFFF:08X})")
        self.w, self.h = w, h
        return True

    def back_buffer(self):
        """The swap chain's current back buffer (an ID3D11Texture2D: release it)."""
        bb = ctypes.c_void_p()
        hr = _com(self.sc, 9, ctypes.c_long, ctypes.c_uint, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))(
            self.sc, 0, _IID_TEX2D, ctypes.byref(bb))
        if hr != 0:
            raise OSError(f"GetBuffer failed (0x{hr & 0xFFFFFFFF:08X})")
        return bb

    def upload(self, words) -> None:
        """`words` (h, w) uint32, R10G10B10A2 -- the window's size -- into the back buffer."""
        assert words.shape == (self.h, self.w) and words.flags["C_CONTIGUOUS"]
        bb = self.back_buffer()
        try:
            _com(self.ctx, 48, None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p,
                 ctypes.c_uint, ctypes.c_uint)(self.ctx, bb, 0, None, words.ctypes.data, self.w * 4, 0)
        finally:
            _release(bb)

    def present(self) -> int:
        return _com(self.sc, 8, ctypes.c_long, ctypes.c_uint, ctypes.c_uint)(self.sc, 1, 0) & 0xFFFFFFFF

    def close(self) -> None:
        if self.ctx:
            _com(self.ctx, 110, None)(self.ctx)                      # ClearState
        _release(self.sc)
        self.sc = None
        if self.ctx:
            _com(self.ctx, 111, None)(self.ctx)                      # Flush: D3D11 destroys lazily
        for name in ("ctx", "dev"):
            _release(getattr(self, name))
            setattr(self, name, None)


class _Renderer(threading.Thread):
    """Every Direct3D call, on one thread. The UI only sets wishes."""

    def __init__(self):
        super().__init__(name="hibit-display", daemon=True)
        self._cv = threading.Condition()
        self._stop = False
        self._dirty = False
        self._hwnd = 0
        self._stage = ""
        self._frame_id = 0
        self._crop = (0.0, 0.0, 1.0, 1.0)
        # a surface per window, kept while it lives: a new swap chain on a window that had one
        # can be refused until D3D11 destroys the old (sr_display.py)
        self._surfaces: Dict[int, _Surface] = {}
        self._drawn = None

    def draw(self, hwnd: int, stage: str, frame_id: int, crop) -> None:
        with self._cv:
            self._hwnd, self._stage, self._frame_id = int(hwnd), stage, int(frame_id)
            self._crop = tuple(float(c) for c in crop)
            self._dirty = True
            self._cv.notify()

    def stop(self) -> None:
        with self._cv:
            self._stop = True
            self._cv.notify()

    def run(self) -> None:
        while True:
            with self._cv:
                while not self._stop and not self._dirty:
                    self._cv.wait()
                if self._stop:
                    break
                self._dirty = False
                hwnd, stage, fid, crop = self._hwnd, self._stage, self._frame_id, self._crop
            try:
                self._step(hwnd, stage, fid, crop)
            except Exception:
                logger.warning("10-bit preview: draw failed; the 8-bit picture shows", exc_info=True)
                surf = self._surfaces.pop(hwnd, None)
                if surf is not None:
                    surf.close()
                self._drawn = None
        for surf in self._surfaces.values():
            surf.close()
        self._surfaces.clear()

    def _step(self, hwnd: int, stage: str, fid: int, crop) -> None:
        for h in [h for h in self._surfaces if h != hwnd and not ctypes.windll.user32.IsWindow(wintypes.HWND(h))]:
            self._surfaces.pop(h).close()                 # its window is gone
        if not hwnd or not fid:
            return
        picture = _frame(stage, fid)
        if picture is None:
            return
        surf = self._surfaces.get(hwnd)
        if surf is None:
            surf = self._surfaces[hwnd] = _Surface(hwnd)
        resized = surf.sync_size()
        key = (hwnd, stage, fid, crop, surf.w, surf.h)
        if key == self._drawn and not resized:
            return
        surf.upload(pack(picture, crop, (surf.w, surf.h)))
        hr = surf.present()
        if hr & 0x80000000:
            raise OSError(f"Present failed (0x{hr:08X})")
        self._drawn = key


# ---- what QML sees -----------------------------------------------------------------------------

class HiBitDisplay(QObject):
    """Context property ``HiBit``.

    ``available`` -- Windows: the 10-bit view can be offered.
    ``want(stage, on)`` -- a page's view wants 10-bit frames from its engine (or not).
    ``place(stage, window, rect, crop, holes)`` -- the visible picture in window
    coordinates, that part of the image as fractions, the popups over it.
    ``releaseFrom(stage, window)`` -- the stage's view in `window` is gone.
    ``calm`` -- a job runs (Theme.calm): nothing redrawn."""

    availableChanged = Signal()
    calmChanged = Signal()
    _sig_shown = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        global _HUB
        _HUB = self
        app = QCoreApplication.instance()
        self._available = isinstance(app, QGuiApplication) and app.platformName() == "windows"
        self._calm = False
        self._renderer: Optional[_Renderer] = None
        self._filter: Optional[_HitThrough] = None
        self._children: Dict[int, QWindow] = {}
        self._child: Optional[QWindow] = None
        self._owner = ""
        self._window = None
        self._geo: Optional[QRect] = None
        self._crop = (0.0, 0.0, 1.0, 1.0)
        self._holes: Optional[tuple] = None
        self._placed = False                   # QML has the view placed (and wants it shown)
        self._shown_id: Dict[str, int] = {}    # stage -> the frame id the page shows (0: none)
        self._visible = False
        self._sig_shown.connect(self._on_shown)
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)

    available = Property(bool, lambda self: self._available, notify=availableChanged)

    def _get_calm(self) -> bool:
        return self._calm

    def _set_calm(self, on: bool) -> None:
        if bool(on) != self._calm:
            self._calm = bool(on)
            if self._calm:
                _frames_to_cpu()               # a job starts: its GPU is its own (the window keeps what it shows)
            self.calmChanged.emit()

    calm = Property(bool, _get_calm, _set_calm, notify=calmChanged)

    @Slot(str, bool)
    def want(self, stage: str, on: bool) -> None:
        if on:
            _wanting.add(stage)
        else:
            _wanting.discard(stage)
            _drop_frame(stage)                 # the GPU copy let go
            if stage == self._owner:
                self._hide()

    @Slot(str, result=bool)
    def hasFrame(self, stage: str) -> bool:
        """The page shows a frame this view can draw (else QML asks the preview for one)."""
        fid = self._shown_id.get(stage, 0)
        return bool(fid) and _frame(stage, fid) is not None

    def _ensure_child(self, window) -> QWindow:
        import shiboken6
        key = shiboken6.getCppPointer(window)[0]
        child = self._children.get(key)
        if child is not None and child is self._child:
            return child
        if self._child is not None:
            self._child.hide()
            self._visible = False
        if child is None:
            child = QWindow()
            child.setSurfaceType(QSurface.SurfaceType.Direct3DSurface)
            child.setFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus)
            child.setParent(window)
            child.create()
            self._children[key] = child
        if self._filter is None:
            self._filter = _HitThrough()
            QCoreApplication.instance().installNativeEventFilter(self._filter)
        self._child = child
        self._holes = None
        return child

    @Slot(str, QObject, QRectF, "QVariantList", "QVariantList")
    def place(self, stage: str, window, rect: QRectF, crop, holes) -> None:
        if not self._available or window is None:
            self.release(stage)
            return
        geo = QRect(round(rect.x()), round(rect.y()), round(rect.width()), round(rect.height()))
        if geo.width() < 8 or geo.height() < 8:
            self.release(stage)
            return
        crop = tuple(float(c) for c in (crop or (0, 0, 1, 1)))
        child = self._ensure_child(window)
        if not _native_ok(child, window):
            child.hide()
            child.destroy()
            child.setParent(window)
            child.create()
            self._visible = False
            self._holes = None
        moved = (stage, geo, crop) != (self._owner, self._geo, self._crop)
        if self._calm and moved and self._visible:
            self._hide()                       # frozen: nothing redrawn -- the page's 8-bit picture shows
            return
        self._owner, self._window, self._placed = stage, window, True
        if moved:
            self._geo, self._crop = geo, crop
            child.setGeometry(geo)
        self._set_holes(window, holes or [])
        self._update()

    def _on_shown(self, stage: str, fid: int) -> None:
        self._shown_id[stage] = fid
        if stage == self._owner:
            self._update()

    def _update(self) -> None:
        """Shown while placed and the page's frame is one held here; drawn when it changes."""
        child, stage = self._child, self._owner
        fid = self._shown_id.get(stage, 0)
        ok = self._placed and child is not None and bool(fid) and _frame(stage, fid) is not None
        if not ok:
            self._hide(keep_placed=True)
            return
        if self._calm and not self._visible:
            return                             # a job runs: not shown anew
        if not self._visible:
            child.show()
            self._visible = True
        hwnd = int(child.winId())
        self._filter.hwnds.add(hwnd)           # click-through (a re-shown window: a new handle)
        if self._renderer is None:
            self._renderer = _Renderer()
            self._renderer.start()
        self._renderer.draw(hwnd, stage, fid, self._crop)

    @Slot(str)
    def release(self, stage: str) -> None:
        if stage == self._owner or not self._owner:
            self._hide()

    @Slot(str, QObject)
    def releaseFrom(self, stage: str, window) -> None:
        if self._child is not None and window is not None and not _same_window(self._child.parent(), window):
            return
        self.release(stage)

    def _hide(self, keep_placed: bool = False) -> None:
        if self._child is not None and self._visible:
            self._child.hide()
        self._visible = False
        if not keep_placed:
            self._placed = False
            self._geo = None

    def _set_holes(self, window, holes) -> None:
        dpr = window.devicePixelRatio() or 1.0
        g = self._geo
        local = []
        for h in holes:
            try:
                x, y, w, hh = (float(v) for v in (h["x"], h["y"], h["width"], h["height"])) if isinstance(h, dict) \
                    else (float(h.x()), float(h.y()), float(h.width()), float(h.height()))
            except Exception:
                continue
            r = (round((x - g.x()) * dpr), round((y - g.y()) * dpr), round((x - g.x() + w) * dpr),
                 round((y - g.y() + hh) * dpr))
            if r[2] > 0 and r[3] > 0 and r[0] < round(g.width() * dpr) and r[1] < round(g.height() * dpr):
                local.append(r)
        local = tuple(local)
        if local == self._holes or QGuiApplication.platformName() != "windows":
            return
        self._holes = local
        hwnd = wintypes.HWND(int(self._child.winId()))
        user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
        user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
        gdi32.CreateRectRgn.restype = wintypes.HRGN
        gdi32.CombineRgn.argtypes = [wintypes.HRGN, wintypes.HRGN, wintypes.HRGN, ctypes.c_int]
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        if not local:
            user32.SetWindowRgn(hwnd, None, True)
            return
        region = gdi32.CreateRectRgn(0, 0, round(g.width() * dpr) + 1, round(g.height() * dpr) + 1)
        for r in local:
            cut = gdi32.CreateRectRgn(*r)
            gdi32.CombineRgn(region, region, cut, 4)                 # RGN_DIFF
            gdi32.DeleteObject(cut)
        user32.SetWindowRgn(hwnd, region, True)                      # (Windows owns it now)

    @Slot()
    def shutdown(self) -> None:
        self._hide()
        _wanting.clear()
        with _lock:
            _frames.clear()
        if self._renderer is not None and self._renderer.is_alive():
            self._renderer.stop()
            self._renderer.join(3.0)
        for child in self._children.values():
            try:
                child.hide()
            except RuntimeError:
                pass
        if self._filter is not None:
            QCoreApplication.instance().removeNativeEventFilter(self._filter)
            self._filter = None
