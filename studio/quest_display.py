"""quest_display.py -- Meta Quest: the Splatting / Merging preview on a movie screen in the headset.

Picking "Meta Quest" as a preview's view (user, 2026-11-07) shows that preview in a
Meta Quest headset, on a screen the controllers move and resize -- from a monitor
at arm's length to a cinema screen. Quest Link (cable), Air Link and Virtual
Desktop all work: Studio talks to whatever OpenXR runtime is active (Meta's, VDXR,
SteamVR). The page keeps showing the left eye.

How
---
* OpenXR through ctypes over the loader pyopenxr ships (``xr/library``) -- the calls
  themselves are this module's, as sr_display does for the SR runtime. Proven on a
  Quest 3 by the scratch prototype (2026-11-08) before it came here.
* Each eye is its own swapchain at full resolution, shown by a quad layer the
  compositor gives to that eye alone (eyeVisibility); both quads share one pose and
  size, so the headset draws the stereo screen itself -- no resampling of ours, no
  3D engine, and the picture stays steady as the head moves.
* The engines render the view as their Glasses-Free 3D (``_Var.get`` in the
  generated previews maps the name; ``RENDER_AS``): the same tagged full-resolution
  pair. The glue sends a tagged frame here when the stored view is ``SOURCE``
  (``is_quest``), to the SR display otherwise.
* One thread does every OpenXR and Direct3D call (``_XrThread``); the UI only says
  what is wanted.

When it runs
------------
Nothing touches OpenXR until a page shows "Meta Quest": the runtime's start can
launch SteamVR or the Link app, so Studio never probes for a headset on its own.
Wanted (a page showing it, no job running): the thread starts, waits for a headset,
then the session shows the screen while the headset is worn. Not wanted any more
(another view, another tab) for ``GRACE_S``: the session ends. A job running
(Theme.calm -- nothing may slow a job): the session ends at once and comes back
with the last frame when the job is done.

The controls
------------
As beside Full Preview (user, 2026-12-28: "treat the previewer like the full screen one where a separate window of the
controls is also in the environment"): while the headset is worn, the stage's StereoControlsWindow (its `headset` one)
shows on the desktop and floats below the screen in the headset: each redraw of the window is copied (grabWindow, nothing
while it doesn't change) with the mouse's arrow drawn in, and the mouse is kept inside the window (ClipCursor; Esc lets it
go until the headset comes off and on). While it is worn the window has no ground of its own, so its copy is see-through
between its sections and lies on a pane of glass (quest_render). The controllers point at the screen or the pane (its
edge lights), a grip carries it, both grips size it, a thumbstick on the pane resizes the real window (its controls lay
themselves out again), and its trigger on the film sets Convergence there (user, 2026-12-28; a dot shows where) -- never the controls
themselves.

The screen's size and distance, and the pane's size, are kept in ``config/quest.json``.

What is around the screen
-------------------------
Black, the room through the headset's cameras, or a 360 background of dark light streaks (quest_render.SKIES): one
projection layer over the film, clear where the film shows. (Until 2026-12-28 there were 3D rooms with seats, lights and
walking: the user wanted a simple background instead.)
"""

from __future__ import annotations

import ctypes
import logging
import math
import os
import sys
import threading
import time
from ctypes import POINTER, Structure, byref, c_char, c_char_p, c_float, c_int32, c_int64, c_size_t, c_ubyte, \
    c_uint32, c_uint64, c_void_p, c_wchar
from typing import Callable, Dict, Optional, Tuple

import numpy as np
from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication

from . import quest_render

logger = logging.getLogger("studio.quest_display")

#: The view's name in the Front / Back boxes (both previews).
SOURCE = "Meta Quest"
#: What the engines render it as (the generated previews' _Var.get).
RENDER_AS = "Glasses-Free 3D"
#: Not wanted this long before the session ends (turning the card over does not cycle it).
GRACE_S = 1.5
#: The stages whose Convergence the trigger sets (Merging's eyes are made already)
PICK_STAGES = ("splatting",)
#: Kept in config/<OWNER>.json.
OWNER = "quest"
DEFAULT_SCREEN = {"width": 1.44, "distance": 2.5}       # a 65 in TV at 2.5 m
#: The screen size presets (the Headset Controls' buttons): name -> width m, distance m
PRESETS = {"monitor": (0.598, 0.70), "tv": (1.44, 2.50), "theater": (12.0, 15.0)}
#: The pane's colour until the window says (linear light)
TINT_DEFAULT = (0.008, 0.008, 0.012)
#: What is around the screen: nothing, the room through the headset's cameras (XR_FB_passthrough), or a background
SURROUNDS = ("black", "passthrough", *quest_render.SKIES)
SURROUND_DEFAULT = "midnight-blue"
#: Until the headset says (its two eyes' positions): the adult average, 63 mm
IPD_DEFAULT = 0.063
#: The far background up to this share of the divergence limit is called fine; past it, close
NEAR_LIMIT = 0.8
#: Said when the runtime refuses passthrough (Quest Link has it behind two switches)
PASSTHROUGH_HELP = ("Passthrough over Quest Link needs Developer Runtime Features and Passthrough over "
                    "Meta Quest Link turned on in the Meta Horizon Link app (Settings > Beta)")


def divergence(width_m: float, distance_m: float, ipd_m: float, frame_px: int,
               far_pct: Optional[float] = None) -> Dict[str, object]:
    """A stereographer's numbers for a screen `width_m` wide at `distance_m` showing frames
    `frame_px` wide (each eye). Behind the screen, the eyes turn outward -- diverge -- once the
    two pictures of a point are further apart on the screen than the eyes are: the limit is the
    IPD as a share of the screen's width, so it shrinks as the screen grows (4.4% on a 65 in TV,
    0.5% on a 12 m cinema screen). `far_pct`: the clip's farthest background, as Splatting's
    disparity (% of the width); its verdict -- fine (to NEAR_LIMIT of the limit), close, diverges."""
    width_m = max(1e-3, float(width_m))
    distance_m = max(1e-3, float(distance_m))
    ipd_m = float(ipd_m) if ipd_m and ipd_m > 0 else IPD_DEFAULT
    frame_px = int(frame_px or 0)
    limit = ipd_m / width_m * 100.0
    out: Dict[str, object] = {
        "limit_pct": limit,
        "limit_px": ipd_m / width_m * frame_px if frame_px else 0.0,
        "mm_per_px": width_m * 1000.0 / frame_px if frame_px else 0.0,
        "angle": math.degrees(2 * math.atan(width_m / 2 / distance_m)),
        "far_pct": None, "ratio": None, "verdict": "",
    }
    if far_pct is not None and far_pct >= 0:
        ratio = far_pct / limit if limit > 0 else 0.0
        out.update(far_pct=float(far_pct), ratio=ratio,
                   verdict="fine" if ratio <= NEAR_LIMIT else "close" if ratio <= 1.0 else "diverges")
    return out


def _metres(m: float) -> str:
    return f"{m:.2f} m" if m < 10 else f"{m:.1f} m"


def readout_text(numbers: Dict[str, object], ipd_m: float, measured: bool) -> Tuple[str, str]:
    """`divergence`'s numbers in words: the screen line, and the clip's (empty without a clip's)."""
    n = numbers
    parts = [f"Eyes diverge past {n['limit_pct']:.2f}% of the width behind the screen"
             + (f" ({n['limit_px']:.0f} px)" if n["limit_px"] else "")]
    if n["mm_per_px"]:
        parts.append(f"1 px = {n['mm_per_px']:.2f} mm")
    parts.append(f"IPD {ipd_m * 1000:.1f} mm" + ("" if measured else " (assumed)"))
    screen = " \u00b7 ".join(parts)
    clip = ""
    if n["verdict"]:
        clip = f"This clip's farthest background: {n['far_pct']:.2f}% -- " + {
            "fine": "comfortable at this size",
            "close": f"close to the limit ({n['ratio'] * 100:.0f}% of it)",
            "diverges": f"eyes diverge ({n['ratio']:.1f}x the limit) -- lower Disparity or Convergence, or a smaller screen",
        }[str(n["verdict"])]
    return screen, clip
MIN_W, MAX_W = 0.2, 40.0

_HUB: Optional["QuestHub"] = None


# ---- what is installed (no runtime is started for this) --------------------------------

def loader_path() -> Optional[str]:
    """pyopenxr's OpenXR loader, or None."""
    try:
        import importlib.util
        spec = importlib.util.find_spec("xr")
    except Exception:
        return None
    if spec is None or not spec.origin:
        return None
    base = os.path.dirname(spec.origin)
    for rel in (("library", "windows_x86_64"), ("library",)):
        path = os.path.join(base, *rel, "openxr_loader.dll")
        if os.path.isfile(path):
            return path
    return None


def active_runtime() -> Optional[str]:
    """The active OpenXR runtime's manifest (XR_RUNTIME_JSON, else the registry), or None."""
    env = os.environ.get("XR_RUNTIME_JSON")
    if env:
        return env
    if sys.platform != "win32":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Khronos\OpenXR\1") as key:
            value, _ = winreg.QueryValueEx(key, "ActiveRuntime")
            return str(value) or None
    except OSError:
        return None


def runtime_label(manifest: Optional[str]) -> str:
    """'Meta Quest Link', 'SteamVR', 'Virtual Desktop' or the manifest's file name."""
    if not manifest:
        return ""
    low = manifest.lower().replace("\\", "/")
    if "oculus" in low or "meta" in low:
        return "Meta Quest Link"
    if "steamvr" in low or "steamxr" in low:
        return "SteamVR"
    if "virtualdesktop" in low or "vdxr" in low:
        return "Virtual Desktop"
    return os.path.splitext(os.path.basename(low))[0]


def why_not() -> str:
    """Why "Meta Quest" can't be picked, or ""."""
    if loader_path() is None:
        return "Meta Quest needs the pyopenxr package (in pyproject.toml): run uv sync."
    if active_runtime() is None:
        return ("Meta Quest needs a PC VR app set as the OpenXR runtime: Meta Quest Link (cable or Air Link), "
                "Virtual Desktop or SteamVR.")
    return ""


def is_quest(engine) -> bool:
    """The preview engine's stored view is "Meta Quest" (its _Var shows it as RENDER_AS)."""
    try:
        var = engine.preview_source_var
        return var._store.get(var._key) == SOURCE
    except Exception:
        return False


def offer_frame(stage: str, image) -> None:
    """A Meta Quest frame from a stage's preview worker: the side-by-side as an
    H x 2W x 3 uint8 RGB array (kept, never written to), or a PIL image."""
    hub = _HUB
    if hub is None or image is None:
        return
    try:
        arr = image if isinstance(image, np.ndarray) else np.asarray(
            image if image.mode == "RGB" else image.convert("RGB"))
    except Exception:
        logger.warning("Meta Quest: frame not readable", exc_info=True)
        return
    hub._offer(stage, arr)


# ---- OpenXR types (checked against pyopenxr's: size, field offsets, type numbers) --------

H = c_uint64                     # handles (pointers on 64-bit)
XR_INFINITE = 0x7FFFFFFFFFFFFFFF


class XrError(RuntimeError):
    def __init__(self, fn, code, text=""):
        super().__init__(f"{fn} failed: {text or code}")
        self.code = code


class Quat(Structure):
    _fields_ = [("x", c_float), ("y", c_float), ("z", c_float), ("w", c_float)]


class Vec3(Structure):
    _fields_ = [("x", c_float), ("y", c_float), ("z", c_float)]


class Vec2(Structure):
    _fields_ = [("x", c_float), ("y", c_float)]


class Pose(Structure):
    _fields_ = [("orientation", Quat), ("position", Vec3)]


class Extent2Df(Structure):
    _fields_ = [("width", c_float), ("height", c_float)]


class Offset2Di(Structure):
    _fields_ = [("x", c_int32), ("y", c_int32)]


class Extent2Di(Structure):
    _fields_ = [("width", c_int32), ("height", c_int32)]


class Rect2Di(Structure):
    _fields_ = [("offset", Offset2Di), ("extent", Extent2Di)]


class Fovf(Structure):
    _fields_ = [("angleLeft", c_float), ("angleRight", c_float), ("angleUp", c_float), ("angleDown", c_float)]


class LUID(Structure):
    _fields_ = [("LowPart", c_uint32), ("HighPart", c_int32)]


class _XrStruct(Structure):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.type = self._stype


def _xs(name, stype, fields):
    return type(name, (_XrStruct,), {"_fields_": [("type", c_int32), ("next", c_void_p)] + fields,
                                      "_stype": stype})


class ApplicationInfo(Structure):
    _fields_ = [("applicationName", c_char * 128), ("applicationVersion", c_uint32),
                ("engineName", c_char * 128), ("engineVersion", c_uint32), ("apiVersion", c_uint64)]


class SystemGraphicsProperties(Structure):
    _fields_ = [("maxSwapchainImageHeight", c_uint32), ("maxSwapchainImageWidth", c_uint32),
                ("maxLayerCount", c_uint32)]


class SystemTrackingProperties(Structure):
    _fields_ = [("orientationTracking", c_uint32), ("positionTracking", c_uint32)]


class SwapchainSubImage(Structure):
    _fields_ = [("swapchain", H), ("imageRect", Rect2Di), ("imageArrayIndex", c_uint32)]


class ActionSuggestedBinding(Structure):
    _fields_ = [("action", H), ("binding", c_uint64)]


class ActiveActionSet(Structure):
    _fields_ = [("actionSet", H), ("subactionPath", c_uint64)]


ExtensionProperties = _xs("ExtensionProperties", 2, [("extensionName", c_char * 128), ("extensionVersion", c_uint32)])
InstanceCreateInfo = _xs("InstanceCreateInfo", 3, [
    ("createFlags", c_uint64), ("applicationInfo", ApplicationInfo),
    ("enabledApiLayerCount", c_uint32), ("enabledApiLayerNames", POINTER(c_char_p)),
    ("enabledExtensionCount", c_uint32), ("enabledExtensionNames", POINTER(c_char_p))])
SystemGetInfo = _xs("SystemGetInfo", 4, [("formFactor", c_int32)])
SystemProperties = _xs("SystemProperties", 5, [
    ("systemId", c_uint64), ("vendorId", c_uint32), ("systemName", c_char * 256),
    ("graphicsProperties", SystemGraphicsProperties), ("trackingProperties", SystemTrackingProperties)])
ViewLocateInfo = _xs("ViewLocateInfo", 6, [("viewConfigurationType", c_int32), ("displayTime", c_int64),
                                           ("space", H)])
View = _xs("View", 7, [("pose", Pose), ("fov", Fovf)])
SessionCreateInfo = _xs("SessionCreateInfo", 8, [("createFlags", c_uint64), ("systemId", c_uint64)])
SwapchainCreateInfo = _xs("SwapchainCreateInfo", 9, [
    ("createFlags", c_uint64), ("usageFlags", c_uint64), ("format", c_int64), ("sampleCount", c_uint32),
    ("width", c_uint32), ("height", c_uint32), ("faceCount", c_uint32), ("arraySize", c_uint32),
    ("mipCount", c_uint32)])
SessionBeginInfo = _xs("SessionBeginInfo", 10, [("primaryViewConfigurationType", c_int32)])
ViewState = _xs("ViewState", 11, [("viewStateFlags", c_uint64)])
FrameEndInfo = _xs("FrameEndInfo", 12, [("displayTime", c_int64), ("environmentBlendMode", c_int32),
                                       ("layerCount", c_uint32), ("layers", c_void_p)])
EventDataBuffer = _xs("EventDataBuffer", 16, [("varying", c_ubyte * 4000)])
EventDataSessionStateChanged = _xs("EventDataSessionStateChanged", 18, [("session", H), ("state", c_int32),
                                                                       ("time", c_int64)])
ActionStateBoolean = _xs("ActionStateBoolean", 23, [("currentState", c_uint32), ("changedSinceLastSync", c_uint32),
                                                   ("lastChangeTime", c_int64), ("isActive", c_uint32)])
ActionStateFloat = _xs("ActionStateFloat", 24, [("currentState", c_float), ("changedSinceLastSync", c_uint32),
                                               ("lastChangeTime", c_int64), ("isActive", c_uint32)])
ActionStateVector2f = _xs("ActionStateVector2f", 25, [("currentState", Vec2), ("changedSinceLastSync", c_uint32),
                                                     ("lastChangeTime", c_int64), ("isActive", c_uint32)])
ActionSetCreateInfo = _xs("ActionSetCreateInfo", 28, [("actionSetName", c_char * 64),
                                                     ("localizedActionSetName", c_char * 128),
                                                     ("priority", c_uint32)])
ActionCreateInfo = _xs("ActionCreateInfo", 29, [("actionName", c_char * 64), ("actionType", c_int32),
                                               ("countSubactionPaths", c_uint32),
                                               ("subactionPaths", POINTER(c_uint64)),
                                               ("localizedActionName", c_char * 128)])
InstanceProperties = _xs("InstanceProperties", 32, [("runtimeVersion", c_uint64), ("runtimeName", c_char * 128)])
FrameWaitInfo = _xs("FrameWaitInfo", 33, [])
CompositionLayerQuad = _xs("CompositionLayerQuad", 36, [
    ("layerFlags", c_uint64), ("space", H), ("eyeVisibility", c_int32), ("subImage", SwapchainSubImage),
    ("pose", Pose), ("size", Extent2Df)])
ReferenceSpaceCreateInfo = _xs("ReferenceSpaceCreateInfo", 37, [("referenceSpaceType", c_int32),
                                                               ("poseInReferenceSpace", Pose)])
ActionSpaceCreateInfo = _xs("ActionSpaceCreateInfo", 38, [("action", H), ("subactionPath", c_uint64),
                                                         ("poseInActionSpace", Pose)])
SpaceLocation = _xs("SpaceLocation", 42, [("locationFlags", c_uint64), ("pose", Pose)])
FrameState = _xs("FrameState", 44, [("predictedDisplayTime", c_int64), ("predictedDisplayPeriod", c_int64),
                                   ("shouldRender", c_uint32)])
FrameBeginInfo = _xs("FrameBeginInfo", 46, [])
InteractionProfileSuggestedBinding = _xs("InteractionProfileSuggestedBinding", 51, [
    ("interactionProfile", c_uint64), ("countSuggestedBindings", c_uint32),
    ("suggestedBindings", POINTER(ActionSuggestedBinding))])
SwapchainImageAcquireInfo = _xs("SwapchainImageAcquireInfo", 55, [])
SwapchainImageWaitInfo = _xs("SwapchainImageWaitInfo", 56, [("timeout", c_int64)])
SwapchainImageReleaseInfo = _xs("SwapchainImageReleaseInfo", 57, [])
ActionStateGetInfo = _xs("ActionStateGetInfo", 58, [("action", H), ("subactionPath", c_uint64)])
SessionActionSetsAttachInfo = _xs("SessionActionSetsAttachInfo", 60, [("countActionSets", c_uint32),
                                                                     ("actionSets", POINTER(H))])
ActionsSyncInfo = _xs("ActionsSyncInfo", 61, [("countActiveActionSets", c_uint32),
                                             ("activeActionSets", POINTER(ActiveActionSet))])
GraphicsBindingD3D11KHR = _xs("GraphicsBindingD3D11KHR", 1000027000, [("device", c_void_p)])
SwapchainImageD3D11KHR = _xs("SwapchainImageD3D11KHR", 1000027001, [("texture", c_void_p)])
GraphicsRequirementsD3D11KHR = _xs("GraphicsRequirementsD3D11KHR", 1000027002, [("adapterLuid", LUID),
                                                                               ("minFeatureLevel", c_int32)])
PassthroughCreateInfoFB = _xs("PassthroughCreateInfoFB", 1000118001, [("flags", c_uint64)])
PassthroughLayerCreateInfoFB = _xs("PassthroughLayerCreateInfoFB", 1000118002, [
    ("passthrough", H), ("flags", c_uint64), ("purpose", c_int32)])
CompositionLayerPassthroughFB = _xs("CompositionLayerPassthroughFB", 1000118003, [
    ("flags", c_uint64), ("space", H), ("layerHandle", H)])
CompositionLayerProjectionView = _xs("CompositionLayerProjectionView", 48, [
    ("pose", Pose), ("fov", Fovf), ("subImage", SwapchainSubImage)])
CompositionLayerProjection = _xs("CompositionLayerProjection", 35, [
    ("layerFlags", c_uint64), ("space", H), ("viewCount", c_uint32), ("views", c_void_p)])
ViewConfigurationView = _xs("ViewConfigurationView", 41, [
    ("recommendedImageRectWidth", c_uint32), ("maxImageRectWidth", c_uint32),
    ("recommendedImageRectHeight", c_uint32), ("maxImageRectHeight", c_uint32),
    ("recommendedSwapchainSampleCount", c_uint32), ("maxSwapchainSampleCount", c_uint32)])
EventDataPassthroughStateChangedFB = _xs("EventDataPassthroughStateChangedFB", 1000118030, [("flags", c_uint64)])
EventDataUserPresenceChangedEXT = _xs("EventDataUserPresenceChangedEXT", 1000470000, [("session", H),
                                                                                     ("isUserPresent", c_uint32)])

ST_READY, ST_FOCUSED, ST_STOPPING, ST_LOSS, ST_EXITING = 2, 5, 6, 7, 8
EVENT_UNAVAILABLE = 4
PRIMARY_STEREO = 2
SPACE_VIEW, SPACE_LOCAL = 1, 2
EYE_LEFT, EYE_RIGHT = 1, 2
ACTION_BOOL, ACTION_FLOAT, ACTION_VEC2, ACTION_POSE = 1, 2, 3, 4
POS_VALID = 0x2
ORIENT_VALID = 0x1
PT_RUNNING_AT_CREATION = 0x1         # XR_PASSTHROUGH_IS_RUNNING_AT_CREATION_BIT_FB
PT_NON_RECOVERABLE = 0x2             # XR_PASSTHROUGH_STATE_CHANGED_NON_RECOVERABLE_ERROR_BIT_FB
LAYER_BLEND_ALPHA = 0x2              # XR_COMPOSITION_LAYER_BLEND_TEXTURE_SOURCE_ALPHA_BIT
#: DXGI formats, best first: the sRGB ones (the compositor then reads our 8-bit sRGB values right)
FORMATS = {29: ("RGBA", True), 91: ("BGRA", True), 28: ("RGBA", False), 87: ("BGRA", False)}


class OpenXR:
    """The loader's exports, typed, each call checked."""

    def __init__(self, path: str):
        self.dll = ctypes.CDLL(path)
        self.instance = H(0)
        P = POINTER
        sig = {
            "xrEnumerateInstanceExtensionProperties": (c_char_p, c_uint32, P(c_uint32), c_void_p),
            "xrCreateInstance": (P(InstanceCreateInfo), P(H)),
            "xrDestroyInstance": (H,),
            "xrGetInstanceProperties": (H, P(InstanceProperties)),
            "xrResultToString": (H, c_int32, c_char_p),
            "xrGetInstanceProcAddr": (H, c_char_p, P(c_void_p)),
            "xrGetSystem": (H, P(SystemGetInfo), P(c_uint64)),
            "xrGetSystemProperties": (H, c_uint64, P(SystemProperties)),
            "xrCreateSession": (H, P(SessionCreateInfo), P(H)),
            "xrDestroySession": (H,),
            "xrBeginSession": (H, P(SessionBeginInfo)),
            "xrEndSession": (H,),
            "xrRequestExitSession": (H,),
            "xrPollEvent": (H, P(EventDataBuffer)),
            "xrCreateReferenceSpace": (H, P(ReferenceSpaceCreateInfo), P(H)),
            "xrDestroySpace": (H,),
            "xrEnumerateSwapchainFormats": (H, c_uint32, P(c_uint32), P(c_int64)),
            "xrCreateSwapchain": (H, P(SwapchainCreateInfo), P(H)),
            "xrDestroySwapchain": (H,),
            "xrEnumerateSwapchainImages": (H, c_uint32, P(c_uint32), c_void_p),
            "xrAcquireSwapchainImage": (H, P(SwapchainImageAcquireInfo), P(c_uint32)),
            "xrWaitSwapchainImage": (H, P(SwapchainImageWaitInfo)),
            "xrReleaseSwapchainImage": (H, P(SwapchainImageReleaseInfo)),
            "xrWaitFrame": (H, P(FrameWaitInfo), P(FrameState)),
            "xrBeginFrame": (H, P(FrameBeginInfo)),
            "xrEndFrame": (H, P(FrameEndInfo)),
            "xrLocateViews": (H, P(ViewLocateInfo), P(ViewState), c_uint32, P(c_uint32), P(View)),
            "xrEnumerateViewConfigurationViews": (H, c_uint64, c_int32, c_uint32, P(c_uint32),
                                                  P(ViewConfigurationView)),
            "xrLocateSpace": (H, H, c_int64, P(SpaceLocation)),
            "xrStringToPath": (H, c_char_p, P(c_uint64)),
            "xrCreateActionSet": (H, P(ActionSetCreateInfo), P(H)),
            "xrDestroyActionSet": (H,),
            "xrCreateAction": (H, P(ActionCreateInfo), P(H)),
            "xrSuggestInteractionProfileBindings": (H, P(InteractionProfileSuggestedBinding)),
            "xrAttachSessionActionSets": (H, P(SessionActionSetsAttachInfo)),
            "xrSyncActions": (H, P(ActionsSyncInfo)),
            "xrGetActionStateBoolean": (H, P(ActionStateGetInfo), P(ActionStateBoolean)),
            "xrGetActionStateFloat": (H, P(ActionStateGetInfo), P(ActionStateFloat)),
            "xrGetActionStateVector2f": (H, P(ActionStateGetInfo), P(ActionStateVector2f)),
            "xrCreateActionSpace": (H, P(ActionSpaceCreateInfo), P(H)),
        }
        for name, args in sig.items():
            f = getattr(self.dll, name)
            f.restype, f.argtypes = c_int32, list(args)

    def text(self, code: int) -> str:
        if self.instance.value:
            buf = ctypes.create_string_buffer(64)
            if self.dll.xrResultToString(self.instance, code, buf) >= 0:
                return f"{buf.value.decode(errors='replace')} ({code})"
        return str(code)

    def __call__(self, name, *args):
        r = getattr(self.dll, name)(*args)
        if r < 0:
            raise XrError(name, r, self.text(r))
        return r

    def path(self, s: str) -> int:
        p = c_uint64()
        self("xrStringToPath", self.instance, s.encode(), byref(p))
        return p.value


# ---- Direct3D 11 -------------------------------------------------------------------------

from .sr_display import _GUID, _com, _release   # noqa: E402  (the COM helpers sr_display proved)


class _ADAPTER_DESC1(Structure):
    _fields_ = [("Description", c_wchar * 128), ("VendorId", c_uint32), ("DeviceId", c_uint32),
                ("SubSysId", c_uint32), ("Revision", c_uint32), ("DedicatedVideoMemory", c_size_t),
                ("DedicatedSystemMemory", c_size_t), ("SharedSystemMemory", c_size_t), ("AdapterLuid", LUID),
                ("Flags", c_uint32)]


def _d3d11_device(luid: LUID, min_level: int):
    """A device on the adapter the runtime asked for (its LUID): (device, context, name)."""
    factory = c_void_p()
    hr = ctypes.windll.dxgi.CreateDXGIFactory1(byref(_GUID.of("770aae78-f26f-4dba-a829-253c83d1b387")),
                                                byref(factory))
    if hr != 0:
        raise OSError(f"CreateDXGIFactory1 0x{hr & 0xFFFFFFFF:08X}")
    adapter, name = None, "?"
    try:
        i = 0
        while True:
            a = c_void_p()
            if _com(factory, 12, ctypes.c_long, c_uint32, POINTER(c_void_p))(factory, i, byref(a)) != 0:
                break
            desc = _ADAPTER_DESC1()
            _com(a, 10, ctypes.c_long, POINTER(_ADAPTER_DESC1))(a, byref(desc))
            if (desc.AdapterLuid.LowPart, desc.AdapterLuid.HighPart) == (luid.LowPart, luid.HighPart):
                adapter, name = a, desc.Description
                break
            _release(a)
            i += 1
    finally:
        _release(factory)
    if adapter is None:
        raise OSError("the headset's graphics card (the runtime's adapter) was not found")
    dev, ctx, got = c_void_p(), c_void_p(), c_int32()
    hr = -1
    for levels in ((0xB100, 0xB000), (0xB000,)):
        if levels[0] < min_level:
            continue
        arr = (c_int32 * len(levels))(*levels)
        hr = ctypes.windll.d3d11.D3D11CreateDevice(adapter, 0, None, 0, arr, len(levels), 7,
                                                   byref(dev), byref(got), byref(ctx))
        if hr == 0:
            break
    _release(adapter)
    if hr != 0:
        raise OSError(f"D3D11CreateDevice 0x{hr & 0xFFFFFFFF:08X}")
    return dev, ctx, name


# ---- pose maths (poses as (quaternion xyzw, position xyz)) -----------------------------

def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def qrot(q, v):
    x, y, z, w = q
    tx, ty, tz = 2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])
    return (v[0] + w * tx + (y * tz - z * ty), v[1] + w * ty + (z * tx - x * tz), v[2] + w * tz + (x * ty - y * tx))


def compose(a, b):
    p = qrot(a[0], b[1])
    return qmul(a[0], b[0]), (a[1][0] + p[0], a[1][1] + p[1], a[1][2] + p[2])


def inverse(a):
    qi = (-a[0][0], -a[0][1], -a[0][2], a[0][3])
    p = qrot(qi, a[1])
    return qi, (-p[0], -p[1], -p[2])


def dist(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def facing(head, distance):
    """The screen's pose `distance` in front of `head`, level, turned to face it."""
    fwd = qrot(head[0], (0.0, 0.0, -1.0))
    yaw = math.atan2(-fwd[0], -fwd[2])
    q = (0.0, math.sin(yaw / 2), 0.0, math.cos(yaw / 2))
    f = qrot(q, (0.0, 0.0, -1.0))
    return q, (head[1][0] + f[0] * distance, head[1][1], head[1][2] + f[2] * distance)


def _to_pose(a) -> Pose:
    return Pose(Quat(*a[0]), Vec3(*a[1]))


def _from_pose(p: Pose):
    o, v = p.orientation, p.position
    return (o.x, o.y, o.z, o.w), (v.x, v.y, v.z)


# ---- the screen, the panel and the controllers (pure: the checks drive it without a headset) --

PANEL_FORWARD, PANEL_DROP, PANEL_PITCH = 0.9, 0.35, -20.0      # below the eyes, tipped up to them
PANEL_WIDTH = 1.1                     # m, at first (the window's text ~0.6 deg tall)
PANEL_MIN_W, PANEL_MAX_W = 0.15, 3.0
PANEL_NEAR, PANEL_FAR = 0.3, 6.0       # m from the head, pushed and pulled with the stick
# The trigger on the film (Convergence, user 2026-12-28): pressed / let go past these; where it pointed as the squeeze
# began counts for this long, since the squeeze itself tips the hand
TRIGGER_ON, TRIGGER_OFF, TRIGGER_REST, STEADY_S = 0.6, 0.35, 0.08, 0.35
#: The aiming dot goes when the hand has been still (within this share of the film's width) this long
DOT_STILL, DOT_S, FLASH_S = 0.015, 3.0, 0.3
SHAPE_RATE = (700.0, 450.0)          # panel px a second at full stick (width, height)


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


class Board:
    """A flat thing in the room -- the movie screen or the controls panel: a pose (its
    centre, facing +Z) and a width; its height from the picture's aspect."""

    def __init__(self, width: float, aspect: float = 9 / 16):
        self.width = float(width)
        self.aspect = float(aspect)
        self.pose = None

    @property
    def height(self) -> float:
        return self.width * self.aspect

    def hit(self, origin, direction) -> Optional[float]:
        """How far along the ray it is hit, or None."""
        if self.pose is None:
            return None
        q, p = self.pose
        qi = (-q[0], -q[1], -q[2], q[3])
        o = qrot(qi, _sub(origin, p))
        d = qrot(qi, direction)
        if abs(d[2]) < 1e-6:
            return None
        t = -o[2] / d[2]
        if t <= 0:
            return None
        x, y = o[0] + t * d[0], o[1] + t * d[1]
        return t if abs(x) <= self.width / 2 and abs(y) <= self.height / 2 else None

    def uv(self, origin, direction, outside: bool = False) -> Optional[Tuple[float, float]]:
        """Where the ray meets it as (u, v), 0..1 across from its left, 0..1 down from its top; None when it
        misses (`outside`: still where it meets the board's plane -- a drag that slid off the edge)."""
        if self.pose is None:
            return None
        q, p = self.pose
        qi = (-q[0], -q[1], -q[2], q[3])
        o = qrot(qi, _sub(origin, p))
        d = qrot(qi, direction)
        if abs(d[2]) < 1e-6:
            return None
        t = -o[2] / d[2]
        if t <= 0:
            return None
        u = (o[0] + t * d[0]) / self.width + 0.5
        v = 0.5 - (o[1] + t * d[1]) / self.height
        if not outside and not (0.0 <= u <= 1.0 and 0.0 <= v <= 1.0):
            return None
        return u, v


class Scene:
    """The movie screen and the controls panel, and what the controllers do to them:
    point at one (its outline lights up) and hold a grip to carry it; hold both grips on
    the same one and pull apart / together to size it; a thumbstick pointed at the panel
    reshapes it (the real window resizes: `take_shape`), at the screen (or at nothing)
    pushes it away / pulls it closer (y) and sizes it (x). Holding the panel by one grip, the
    stick does the same to the panel (user, 2026-12-28). A trigger on the film picks what
    Convergence puts on the screen (`point`). Only these -- the Studio
    controls on the panel are the mouse's."""

    def __init__(self, width: float, distance: float, panel_scale: float = 0.0):
        self.screen = Board(min(MAX_W, max(MIN_W, float(width))))
        self.distance = max(0.3, float(distance))
        self.panel = Board(PANEL_WIDTH)
        self.panel_scale = float(panel_scale) if panel_scale and panel_scale > 0 else 0.0   # m per panel px
        self.panel_px: Optional[Tuple[int, int]] = None
        self.held = [False, False]
        self.grab: list = [None, None]               # per hand: (board, offset from the hand)
        self.aimed: list = [None, None]
        self._two = None
        self._shape = [0.0, 0.0]
        self.picks = False                           # the film's stage takes Convergence from the trigger
        self._pulled = [False, False]
        self._rest: list = [None, None]              # per hand: (where on the film, how long ago) the squeeze began
        self._dot: list = [None, None]               # per hand: (where it last moved to, still for, now)
        self._flash = [0.0, 0.0]
        self._picked: list = []

    # -- the trigger on the film --
    def point(self, aims, triggers, dt: float) -> None:
        """After `update`: a trigger pressed while pointing at the film (not carrying anything) picks that spot
        (`take_picks`), and a dot shows where the hand points."""
        for i in (0, 1):
            self._flash[i] = max(0.0, self._flash[i] - dt)
            g, was = triggers[i], self._pulled[i]
            self._pulled[i] = g > TRIGGER_ON or (was and g > TRIGGER_OFF)
            at = None
            if self.picks and self.aimed[i] is self.screen and aims[i] is not None and not self.held[i]:
                at = self.screen.uv(aims[i][1], qrot(aims[i][0], (0.0, 0.0, -1.0)))
            if at is None:
                self._rest[i] = self._dot[i] = None
                continue
            if g <= TRIGGER_REST or self._rest[i] is None:
                self._rest[i] = (at, 0.0)
            else:
                self._rest[i] = (self._rest[i][0], self._rest[i][1] + dt)
            d = self._dot[i]
            moved = d is None or g > TRIGGER_REST or math.hypot(at[0] - d[0][0], (at[1] - d[0][1]) * self.screen.aspect) > DOT_STILL
            self._dot[i] = (at, 0.0, at) if moved else (d[0], d[1] + dt, at)
            if self._pulled[i] and not was:
                self._picked.append(self._rest[i][0] if self._rest[i][1] <= STEADY_S else at)
                self._flash[i] = FLASH_S

    def dots(self) -> list:
        """The aiming dots: (across, up) from the film's middle in metres, how much it shows, how much it flashes."""
        return [((d[2][0] - 0.5) * self.screen.width, (0.5 - d[2][1]) * self.screen.height,
                 min(1.0, max(0.0, (DOT_S - d[1]) / 0.4)), self._flash[i] / FLASH_S)
                for i, d in enumerate(self._dot) if d is not None and d[1] < DOT_S]

    def take_picks(self) -> list:
        out, self._picked = self._picked, []
        return out

    # -- the panel's picture --
    def set_panel_px(self, size: Optional[Tuple[int, int]]) -> None:
        self.panel_px = size
        if size is None:
            return
        w, h = max(1, size[0]), max(1, size[1])
        if self.panel_scale <= 0:
            self.panel_scale = PANEL_WIDTH / w
        self.panel.aspect = h / w
        self.panel.width = w * self.panel_scale

    def boards(self):
        return [self.screen] + ([self.panel] if self.panel_px else [])

    # -- placing --
    def place_screen(self, head) -> None:
        self.screen.pose = facing(head, self.distance)

    def place_panel(self, head) -> None:
        q, p = facing(head, PANEL_FORWARD)
        a = math.radians(PANEL_PITCH)
        pitch = (math.sin(a / 2), 0.0, 0.0, math.cos(a / 2))
        self.panel.pose = (qmul(q, pitch), (p[0], p[1] - PANEL_DROP, p[2]))

    def place(self, head) -> None:
        self.place_screen(head)
        self.place_panel(head)

    def preset(self, name: str, head) -> None:
        w, d = PRESETS[name]
        self.screen.width, self.distance = w, d
        if head is not None:
            self.place_screen(head)

    # -- a frame --
    def update(self, head, hands, aims, grips, sticks, dt: float) -> None:
        """`hands` / `aims` [left, right] grip and aim poses or None, `grips` 0..1,
        `sticks` [left, right] (x, y) or None."""
        if self.screen.pose is None:
            if head is None:
                return
            self.place_screen(head)
        if self.panel_px and self.panel.pose is None and head is not None:
            self.place_panel(head)
        boards = self.boards()
        for i in (0, 1):
            best = None
            if aims[i] is not None:
                direction = qrot(aims[i][0], (0.0, 0.0, -1.0))
                for b in boards:
                    t = b.hit(aims[i][1], direction)
                    if t is not None and (best is None or t < best[0]):
                        best = (t, b)
            self.aimed[i] = best[1] if best else None
        for i in (0, 1):
            g = grips[i]
            self.held[i] = g > 0.7 or (self.held[i] and g > 0.4)
            if not self.held[i]:
                self.grab[i] = None
                continue
            if self.grab[i] is None and hands[i] is not None:
                board = self.aimed[i] or self.screen
                if board.pose is not None:
                    self.grab[i] = (board, compose(inverse(hands[i]), board.pose))
        both = (self.grab[0] is not None and self.grab[1] is not None and self.grab[0][0] is self.grab[1][0]
                and hands[0] is not None and hands[1] is not None)
        if both:
            board = self.grab[0][0]
            d = dist(hands[0][1], hands[1][1])
            if self._two is None or self._two[0] is not board:
                self._two = (board, max(d, 0.02), board.width)
            _, d0, w0 = self._two
            lo, hi = (PANEL_MIN_W, PANEL_MAX_W) if board is self.panel else (MIN_W, MAX_W)
            board.width = min(hi, max(lo, w0 * d / d0))
            if board is self.panel and self.panel_px:
                self.panel_scale = board.width / max(1, self.panel_px[0])
        else:
            self._two = None
        for board in boards:
            for i in (0, 1):
                if self.grab[i] is not None and self.grab[i][0] is board and hands[i] is not None:
                    board.pose = compose(hands[i], self.grab[i][1])
                    break
        for i in (0, 1):
            if sticks[i] is None:
                continue
            x, y = sticks[i]
            holds = [g is not None and g[0] is self.panel for g in self.grab]
            if holds[i] or (holds[1 - i] and self.aimed[i] is self.panel):
                if not all(holds):             # (both: the hands size it)
                    self._stick_panel(head, hands, x, y, dt)
                continue
            if self.aimed[i] is self.panel and self.panel_px:
                if abs(x) > 0.15:
                    self._shape[0] += x * dt * SHAPE_RATE[0]
                if abs(y) > 0.15:
                    self._shape[1] -= y * dt * SHAPE_RATE[1]       # up: shorter (the top comes down)
                continue
            screen_held = any(g is not None and g[0] is self.screen for g in self.grab)
            if abs(y) > 0.15 and not screen_held and head is not None:
                p = self.screen.pose[1]
                k = 1.0 + y * dt * 0.8
                moved = tuple(head[1][j] + (p[j] - head[1][j]) * k for j in range(3))
                if dist(head[1], moved) > 0.3:
                    self.screen.pose = (self.screen.pose[0], moved)
            if abs(x) > 0.15:
                self.screen.width = min(MAX_W, max(MIN_W, self.screen.width * (1.0 + x * dt * 0.8)))
        if head is not None:
            self.distance = max(0.3, dist(head[1], self.screen.pose[1]))

    def _stick_panel(self, head, hands, x: float, y: float, dt: float) -> None:
        """The held panel: left / right smaller / bigger, forward / back further / closer. The hand's hold is
        taken anew, so it goes on being carried from where the stick put it."""
        if abs(x) > 0.15:
            self.panel.width = min(PANEL_MAX_W, max(PANEL_MIN_W, self.panel.width * (1.0 + x * dt * 0.8)))
            if self.panel_px:
                self.panel_scale = self.panel.width / max(1, self.panel_px[0])
        if abs(y) > 0.15 and head is not None:
            q, p = self.panel.pose
            d = dist(head[1], p)
            k = min(PANEL_FAR, max(PANEL_NEAR, d * (1.0 + y * dt * 0.8))) / max(1e-6, d)
            self.panel.pose = (q, tuple(head[1][j] + (p[j] - head[1][j]) * k for j in range(3)))
            for i in (0, 1):
                if self.grab[i] is not None and self.grab[i][0] is self.panel and hands[i] is not None:
                    self.grab[i] = (self.panel, compose(inverse(hands[i]), self.panel.pose))

    def take_shape(self) -> Tuple[int, int]:
        """The panel resizing the sticks asked for since last time, in whole panel px."""
        dx, dy = int(self._shape[0]), int(self._shape[1])
        self._shape[0] -= dx
        self._shape[1] -= dy
        return dx, dy

    def lit(self) -> set:
        """The boards a hand points at or holds (their outline shows)."""
        out = {id(b) for b in self.aimed if b is not None}
        out |= {id(g[0]) for g in self.grab if g is not None}
        return out

    def busy(self) -> bool:
        return any(self.held)


# ---- the render thread ---------------------------------------------------------------

class _Chain:
    """One swapchain a picture is uploaded to: an eye of the screen."""

    def __init__(self, xr: OpenXR, session, ctx, fmt: int, w: int, h: int):
        self.xr, self.ctx, self.w, self.h = xr, ctx, w, h
        self.order = FORMATS[fmt][0]
        info = SwapchainCreateInfo(usageFlags=0x31, format=fmt, sampleCount=1, width=w, height=h,
                                   faceCount=1, arraySize=1, mipCount=1)      # COLOR | TRANSFER_DST | SAMPLED
        self.handle = H()
        xr("xrCreateSwapchain", session, byref(info), byref(self.handle))
        n = c_uint32()
        xr("xrEnumerateSwapchainImages", self.handle, 0, byref(n), None)
        self.images = (SwapchainImageD3D11KHR * n.value)(*[SwapchainImageD3D11KHR() for _ in range(n.value)])
        xr("xrEnumerateSwapchainImages", self.handle, n, byref(n), self.images)
        self._px = np.empty((h, w, 4), np.uint8)
        self._px[..., 3] = 255

    def upload(self, img: np.ndarray) -> None:
        """RGB (H x W x 3) or RGBA (H x W x 4), resized to the chain if it differs."""
        import cv2
        if img.shape[:2] != (self.h, self.w):
            img = cv2.resize(img, (self.w, self.h), interpolation=cv2.INTER_AREA)
        if img.shape[2] == 4:
            if self.order == "RGBA":
                np.copyto(self._px, img)
            else:
                cv2.cvtColor(img, cv2.COLOR_RGBA2BGRA, dst=self._px)
        else:
            cv2.cvtColor(img, cv2.COLOR_RGB2RGBA if self.order == "RGBA" else cv2.COLOR_RGB2BGRA, dst=self._px)
        idx = c_uint32()
        self.xr("xrAcquireSwapchainImage", self.handle, byref(SwapchainImageAcquireInfo()), byref(idx))
        self.xr("xrWaitSwapchainImage", self.handle, byref(SwapchainImageWaitInfo(timeout=XR_INFINITE)))
        _com(self.ctx, 48, None, c_void_p, c_uint32, c_void_p, c_void_p, c_uint32, c_uint32)(
            self.ctx, self.images[idx.value].texture, 0, None, self._px.ctypes.data, self.w * 4, 0)  # UpdateSubresource
        _com(self.ctx, 111, None)(self.ctx)                                                         # Flush
        self.xr("xrReleaseSwapchainImage", self.handle, byref(SwapchainImageReleaseInfo()))

    def sub_image(self) -> SwapchainSubImage:
        return SwapchainSubImage(self.handle, Rect2Di(Offset2Di(0, 0), Extent2Di(self.w, self.h)), 0)

    def close(self) -> None:
        if self.handle.value:
            self.xr.dll.xrDestroySwapchain(self.handle)
            self.handle = H(0)


class _EyeChain:
    """A swapchain quest_render draws into: an eye's view, or the controls' picture."""

    def __init__(self, xr: OpenXR, session, fmt: int, w: int, h: int):
        self.xr, self.w, self.h = xr, w, h
        info = SwapchainCreateInfo(usageFlags=0x31, format=fmt, sampleCount=1, width=w, height=h,
                                   faceCount=1, arraySize=1, mipCount=1)      # COLOR | TRANSFER_DST | SAMPLED
        self.handle = H()
        xr("xrCreateSwapchain", session, byref(info), byref(self.handle))
        k = c_uint32()
        xr("xrEnumerateSwapchainImages", self.handle, 0, byref(k), None)
        self.images = (SwapchainImageD3D11KHR * k.value)(*[SwapchainImageD3D11KHR() for _ in range(k.value)])
        xr("xrEnumerateSwapchainImages", self.handle, k, byref(k), self.images)

    def draw(self, paint: Callable[[int], None]) -> None:
        """`paint(texture)` into the next image."""
        idx = c_uint32()
        self.xr("xrAcquireSwapchainImage", self.handle, byref(SwapchainImageAcquireInfo()), byref(idx))
        try:
            self.xr("xrWaitSwapchainImage", self.handle, byref(SwapchainImageWaitInfo(timeout=XR_INFINITE)))
            paint(self.images[idx.value].texture)
        finally:
            self.xr("xrReleaseSwapchainImage", self.handle, byref(SwapchainImageReleaseInfo()))

    def sub_image(self) -> SwapchainSubImage:
        return SwapchainSubImage(self.handle, Rect2Di(Offset2Di(0, 0), Extent2Di(self.w, self.h)), 0)

    def close(self) -> None:
        if self.handle.value:
            self.xr.dll.xrDestroySwapchain(self.handle)
            self.handle = H(0)


def _quad(space, eye, chain, board: Board, flags: int = 0) -> CompositionLayerQuad:
    return CompositionLayerQuad(layerFlags=flags, space=space, eyeVisibility=eye, subImage=chain.sub_image(),
                                pose=_to_pose(board.pose), size=Extent2Df(board.width, board.height))


def _seen(board: Board) -> tuple:
    """A board as quest_render takes it: (middle, right, up, width, height)."""
    q, p = board.pose
    return p, qrot(q, (1.0, 0.0, 0.0)), qrot(q, (0.0, 1.0, 0.0)), board.width, board.height


def heading(head) -> float:
    """Which way the head faces, about up (radians, 0 along -z): the background turns to it at Recenter."""
    x, _, z = qrot(head[0], (0.0, 0.0, -1.0))
    return math.atan2(x, -z)


def _eyes_apart(xr: OpenXR, session, space, t: int, views) -> Optional[float]:
    """The distance between the two eyes' views (m): the headset's IPD. None when not tracked
    or not a believable IPD (45-85 mm)."""
    vs, n = ViewState(), c_uint32()
    for v in views:
        v.type, v.next = View._stype, None
    r = xr.dll.xrLocateViews(session, byref(ViewLocateInfo(viewConfigurationType=PRIMARY_STEREO, displayTime=t,
                                                          space=space.value)), byref(vs), 2, byref(n), views)
    if r < 0 or n.value != 2 or not vs.viewStateFlags & POS_VALID:
        return None
    a, b = views[0].pose.position, views[1].pose.position
    d = math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)
    return d if 0.045 <= d <= 0.085 else None


class _XrThread(threading.Thread):
    """Every OpenXR and Direct3D call. ``report(kind, value)`` (from this thread):
    ("state", "starting" | "no_headset" | "put_on" | "on"), ("runtime", name),
    ("headset", name), ("screen", (width, distance)), ("panel_scale", m per px),
    ("shape", (dx, dy) panel px), ("pick", (u, v) on the film), ("ipd", m: the eyes' distance), ("surround_note", why
    passthrough or the background isn't showing, "" when it is), ("error", text), ("ended", None)."""

    def __init__(self, loader: str, report: Callable[[str, object], None], screen: Dict[str, float]):
        super().__init__(name="quest-xr", daemon=True)
        self._loader = loader
        self._report = report
        self._scene = Scene(screen.get("width", DEFAULT_SCREEN["width"]),
                            screen.get("distance", DEFAULT_SCREEN["distance"]),
                            screen.get("panel_scale", 0.0))
        self._lock = threading.Lock()
        self._pair: Optional[np.ndarray] = None
        self._serial = 0
        self._panel: Optional[np.ndarray] = None
        self._panel_serial = 0
        self._stop_evt = threading.Event()
        self._preset: Optional[str] = None
        self._recenter = False
        self._surround = "black"
        self._surround_serial = 0
        self._tint: Tuple[float, float, float] = TINT_DEFAULT

    # -- from the UI thread --
    def set_pair(self, arr: Optional[np.ndarray]) -> None:
        """Both eyes side by side (H x 2W x 3)."""
        with self._lock:
            self._pair = arr
            self._serial += 1

    def set_tint(self, rgb: Tuple[float, float, float]) -> None:
        """The pane's colour, linear."""
        self._tint = tuple(float(v) for v in rgb)

    def set_panel(self, rgba: Optional[np.ndarray]) -> None:
        """The controls window's picture (H x W x 4 RGBA, premultiplied, the cursor drawn in), or None: no panel."""
        with self._lock:
            self._panel = rgba
            self._panel_serial += 1

    def preset(self, name: str) -> None:
        if name in PRESETS:
            self._preset = name

    def recenter(self) -> None:
        self._recenter = True

    def set_surround(self, name: str) -> None:
        """What is around the screen (SURROUNDS); picked again, passthrough is tried again."""
        if name in SURROUNDS:
            self._surround = name
            self._surround_serial += 1

    def set_picks(self, on: bool) -> None:
        """The film's stage has a Convergence for the trigger to set."""
        self._scene.picks = bool(on)

    def stop(self) -> None:
        self._stop_evt.set()

    # -- the thread --
    def run(self) -> None:
        try:
            self._run()
        except Exception as e:
            logger.warning("Meta Quest: the headset session failed", exc_info=True)
            self._report("error", str(e))
        finally:
            self._report("ended", None)

    def _sleep(self, s: float) -> bool:
        """Sleep `s`; True when asked to stop."""
        return self._stop_evt.wait(s)

    def _run(self) -> None:
        self._report("state", "starting")
        xr = OpenXR(self._loader)
        n = c_uint32()
        xr("xrEnumerateInstanceExtensionProperties", None, 0, byref(n), None)
        props = (ExtensionProperties * n.value)(*[ExtensionProperties() for _ in range(n.value)])
        xr("xrEnumerateInstanceExtensionProperties", None, n, byref(n), props)
        have = {p.extensionName.decode() for p in props}
        if "XR_KHR_D3D11_enable" not in have:
            raise RuntimeError("the active OpenXR runtime has no Direct3D 11 support")
        want = ["XR_KHR_D3D11_enable"] + [e for e in ("XR_EXT_user_presence", "XR_FB_passthrough") if e in have]
        names = (c_char_p * len(want))(*[w.encode() for w in want])
        app = ApplicationInfo(b"StereoCrafter Studio", 1, b"StereoCrafter", 1, 1 << 48)   # OpenXR 1.0
        xr("xrCreateInstance", byref(InstanceCreateInfo(applicationInfo=app, enabledExtensionCount=len(want),
                                                        enabledExtensionNames=names)), byref(xr.instance))
        inst = xr.instance
        held: list = []                       # (destroy function name, handle), destroyed in reverse
        dev = ctx = None
        chains: list = []
        panel_chain: Optional[_EyeChain] = None
        eyes: list = []                       # each eye's view, over the film
        art: Optional[quest_render.SkyRenderer] = None
        session = H()
        pt: list = []                         # passthrough: [its handle, its layer's] while it shows
        pt_fns: Dict[str, Callable] = {}
        try:
            ip = InstanceProperties()
            xr("xrGetInstanceProperties", inst, byref(ip))
            self._report("runtime", ip.runtimeName.decode(errors="replace"))
            logger.info("Meta Quest: OpenXR runtime %s, extensions %s", ip.runtimeName.decode(errors="replace"), want)

            sys_id = c_uint64()
            told = False
            while True:
                r = xr.dll.xrGetSystem(inst, byref(SystemGetInfo(formFactor=1)), byref(sys_id))
                if r >= 0:
                    break
                if not told:
                    logger.info("Meta Quest: no headset yet (%s)", xr.text(r))
                    self._report("state", "no_headset")
                    told = True
                if self._sleep(1.0):
                    return
            sp = SystemProperties()
            xr("xrGetSystemProperties", inst, sys_id, byref(sp))
            gp = sp.graphicsProperties
            self._report("headset", sp.systemName.decode(errors="replace"))

            fp = c_void_p()
            xr("xrGetInstanceProcAddr", inst, b"xrGetD3D11GraphicsRequirementsKHR", byref(fp))
            req = GraphicsRequirementsD3D11KHR()
            r = ctypes.CFUNCTYPE(c_int32, H, c_uint64, POINTER(GraphicsRequirementsD3D11KHR))(fp.value)(
                inst, sys_id, byref(req))
            if r < 0:
                raise XrError("xrGetD3D11GraphicsRequirementsKHR", r, xr.text(r))
            dev, ctx, gpu = _d3d11_device(req.adapterLuid, req.minFeatureLevel)
            logger.info("Meta Quest: %s on %s", sp.systemName.decode(errors="replace"), gpu)

            binding = GraphicsBindingD3D11KHR(device=dev.value)
            xr("xrCreateSession", inst, byref(SessionCreateInfo(next=ctypes.addressof(binding), systemId=sys_id)),
               byref(session))
            ident = Pose(Quat(0, 0, 0, 1), Vec3(0, 0, 0))
            local, view = H(), H()
            for space, kind in ((local, SPACE_LOCAL), (view, SPACE_VIEW)):
                xr("xrCreateReferenceSpace", session, byref(ReferenceSpaceCreateInfo(
                    referenceSpaceType=kind, poseInReferenceSpace=ident)), byref(space))
                held.append(("xrDestroySpace", space))

            # the controllers: Touch (Quest Link, Virtual Desktop and SteamVR all offer its profile)
            hands = [xr.path("/user/hand/left"), xr.path("/user/hand/right")]
            sub = (c_uint64 * 2)(*hands)
            aset = H()
            xr("xrCreateActionSet", inst, byref(ActionSetCreateInfo(
                actionSetName=b"screen", localizedActionSetName=b"Movie screen", priority=0)), byref(aset))
            held.insert(0, ("xrDestroyActionSet", aset))

            def action(name, kind, label):
                a = H()
                xr("xrCreateAction", aset, byref(ActionCreateInfo(
                    actionName=name.encode(), actionType=kind, countSubactionPaths=2, subactionPaths=sub,
                    localizedActionName=label.encode())), byref(a))
                return a

            a_grip = action("grip", ACTION_FLOAT, "Grab the screen or panel")
            a_pose = action("hand_pose", ACTION_POSE, "Hand")
            a_aim = action("aim_pose", ACTION_POSE, "Pointing")
            a_stick = action("stick", ACTION_VEC2, "Screen distance and size, panel shape")
            a_trigger = action("pick", ACTION_FLOAT, "Set Convergence where you point")
            a_center = action("recenter", ACTION_BOOL, "Recenter")
            bindings = []
            for side, button in (("left", "x"), ("right", "a")):
                p = f"/user/hand/{side}/input/"
                bindings += [(a_grip, p + "squeeze/value"), (a_pose, p + "grip/pose"), (a_aim, p + "aim/pose"),
                             (a_stick, p + "thumbstick"), (a_center, p + f"{button}/click"),
                             (a_trigger, p + "trigger/value")]
            sb = (ActionSuggestedBinding * len(bindings))(
                *[ActionSuggestedBinding(a, xr.path(s)) for a, s in bindings])
            xr("xrSuggestInteractionProfileBindings", inst, byref(InteractionProfileSuggestedBinding(
                interactionProfile=xr.path("/interaction_profiles/oculus/touch_controller"),
                countSuggestedBindings=len(bindings), suggestedBindings=sb)))
            sets = (H * 1)(aset)
            xr("xrAttachSessionActionSets", session, byref(SessionActionSetsAttachInfo(countActionSets=1,
                                                                                      actionSets=sets)))
            hand_space, aim_space = [], []
            for act, out in ((a_pose, hand_space), (a_aim, aim_space)):
                for hp in hands:
                    s = H()
                    xr("xrCreateActionSpace", session, byref(ActionSpaceCreateInfo(
                        action=act, subactionPath=hp, poseInActionSpace=ident)), byref(s))
                    out.append(s)
                    held.append(("xrDestroySpace", s))
            active = (ActiveActionSet * 1)(ActiveActionSet(aset, 0))

            # passthrough (the room through the cameras), when the runtime has it
            if "XR_FB_passthrough" in want:
                def proc(name, *argtypes):
                    fp = c_void_p()
                    xr("xrGetInstanceProcAddr", inst, name.encode(), byref(fp))
                    return ctypes.CFUNCTYPE(c_int32, *argtypes)(fp.value)
                pt_fns = {
                    "create": proc("xrCreatePassthroughFB", H, POINTER(PassthroughCreateInfoFB), POINTER(H)),
                    "destroy": proc("xrDestroyPassthroughFB", H),
                    "layer": proc("xrCreatePassthroughLayerFB", H, POINTER(PassthroughLayerCreateInfoFB), POINTER(H)),
                    "destroy_layer": proc("xrDestroyPassthroughLayerFB", H),
                }

            def open_passthrough() -> str:
                """Start passthrough; why not ("" when it runs)."""
                if not pt_fns:
                    return "This OpenXR runtime has no passthrough"
                p, layer = H(), H()
                r = pt_fns["create"](session, byref(PassthroughCreateInfoFB(flags=PT_RUNNING_AT_CREATION)), byref(p))
                if r < 0:
                    logger.info("Meta Quest: no passthrough (%s)", xr.text(r))
                    return PASSTHROUGH_HELP
                r = pt_fns["layer"](session, byref(PassthroughLayerCreateInfoFB(
                    passthrough=p.value, flags=PT_RUNNING_AT_CREATION, purpose=0)), byref(layer))
                if r < 0:
                    pt_fns["destroy"](p)
                    logger.info("Meta Quest: no passthrough layer (%s)", xr.text(r))
                    return PASSTHROUGH_HELP
                pt[:] = [p, layer]
                logger.info("Meta Quest: passthrough on")
                return ""

            def close_passthrough() -> None:
                if pt:
                    pt_fns["destroy_layer"](pt[1])
                    pt_fns["destroy"](pt[0])
                    pt.clear()

            nf = c_uint32()
            xr("xrEnumerateSwapchainFormats", session, 0, byref(nf), None)
            fmts = (c_int64 * nf.value)()
            xr("xrEnumerateSwapchainFormats", session, nf, byref(nf), fmts)
            fmt = next((f for f in FORMATS if f in list(fmts)), None)
            if fmt is None:
                raise RuntimeError(f"the runtime offers no 8-bit colour swapchain ({list(fmts)})")
            lim = (gp.maxSwapchainImageWidth or 16384, gp.maxSwapchainImageHeight or 16384)

            def locate(space, t):
                loc = SpaceLocation()
                xr("xrLocateSpace", space, local, t, byref(loc))
                return _from_pose(loc.pose) if loc.locationFlags & POS_VALID else None

            def fit(w, h):
                scale = min(1.0, lim[0] / w, lim[1] / h)
                return max(1, int(w * scale)), max(1, int(h * scale))

            def eye_sizes():
                """Each eye's image size the runtime recommends."""
                k = c_uint32()
                xr("xrEnumerateViewConfigurationViews", inst, sys_id, PRIMARY_STEREO, 0, byref(k), None)
                vcv = (ViewConfigurationView * k.value)(*[ViewConfigurationView() for _ in range(k.value)])
                xr("xrEnumerateViewConfigurationViews", inst, sys_id, PRIMARY_STEREO, k, byref(k), vcv)
                out = []
                for v in vcv[:2]:
                    out.append(fit(v.recommendedImageRectWidth or 1920, v.recommendedImageRectHeight or 1920))
                return out

            state = 0
            present = True
            running = False
            exiting_since = None
            shown_serial = panel_serial = -1
            last_t = time.perf_counter()
            last_screen = last_scale = last_ipd = None
            pt_tried = sky_tried = -1
            frame_no = 0
            views = (View * 2)(View(), View())
            eye_views = (View * 2)(View(), View())
            ev = EventDataBuffer()
            scene = self._scene
            turn = [0.0]                      # the background's heading: the way the head faced at Recenter
            faced = False

            def say():
                self._report("state", "on" if state == ST_FOCUSED and present else "put_on")

            while True:
                while True:
                    ev.type, ev.next = 16, None
                    if xr("xrPollEvent", inst, byref(ev)) == EVENT_UNAVAILABLE:
                        break
                    if ev.type == 18:
                        sc = ctypes.cast(byref(ev), POINTER(EventDataSessionStateChanged)).contents
                        state = sc.state
                        if state == ST_READY:
                            xr("xrBeginSession", session, byref(SessionBeginInfo(
                                primaryViewConfigurationType=PRIMARY_STEREO)))
                            running = True
                        elif state == ST_STOPPING:
                            xr("xrEndSession", session)
                            running = False
                        elif state in (ST_LOSS, ST_EXITING):
                            return
                        say()
                    elif ev.type == 1000470000:
                        up = ctypes.cast(byref(ev), POINTER(EventDataUserPresenceChangedEXT)).contents
                        present = bool(up.isUserPresent)
                        logger.info("Meta Quest: headset %s", "on" if present else "off")
                        say()
                    elif ev.type == 1000118030:                         # passthrough's state
                        ps = ctypes.cast(byref(ev), POINTER(EventDataPassthroughStateChangedFB)).contents
                        if ps.flags & PT_NON_RECOVERABLE and pt:
                            close_passthrough()
                            self._report("surround_note", "Passthrough stopped with an error")
                    elif ev.type == 17:                                 # instance loss pending
                        return
                if self._stop_evt.is_set():
                    if not running:
                        return
                    if exiting_since is None:
                        exiting_since = time.monotonic()
                        xr("xrRequestExitSession", session)
                    elif time.monotonic() - exiting_since > 3.0:
                        return
                if not running:
                    self._sleep(0.05)
                    continue

                fs = FrameState()
                xr("xrWaitFrame", session, byref(FrameWaitInfo()), byref(fs))
                xr("xrBeginFrame", session, byref(FrameBeginInfo()))
                t = fs.predictedDisplayTime
                now = time.perf_counter()
                dt, last_t = min(0.1, now - last_t), now

                with self._lock:
                    pair, serial = self._pair, self._serial
                    panel, pserial = self._panel, self._panel_serial
                if serial != shown_serial and pair is not None:
                    shown_serial = serial
                    h, w = pair.shape[0], pair.shape[1] // 2
                    scene.screen.aspect = h / max(1, w)
                    cw, ch = fit(w, h)
                    if not chains or (chains[0].w, chains[0].h) != (cw, ch):
                        for c in chains:
                            c.close()
                        chains = [_Chain(xr, session, ctx, fmt, cw, ch), _Chain(xr, session, ctx, fmt, cw, ch)]
                    chains[0].upload(pair[:, :w])
                    chains[1].upload(pair[:, w:2 * w])
                if art is None:
                    art = quest_render.SkyRenderer(dev, ctx, fmt)
                    eyes = [_EyeChain(xr, session, fmt, w_, h_) for w_, h_ in eye_sizes()]
                    logger.info("Meta Quest: eyes %s", [(c.w, c.h) for c in eyes])
                if pserial != panel_serial:
                    panel_serial = pserial
                    if panel is None:
                        scene.set_panel_px(None)
                    else:
                        ph, pw = panel.shape[:2]
                        scene.set_panel_px((pw, ph))
                        cw, ch = fit(pw, ph)
                        if panel_chain is None or (panel_chain.w, panel_chain.h) != (cw, ch):
                            art.forget_targets()             # before its pictures go
                            if panel_chain is not None:
                                panel_chain.close()
                            panel_chain = _EyeChain(xr, session, fmt, cw, ch)
                        panel_chain.draw(lambda tex: art.picture(c_void_p(tex), panel_chain.w, panel_chain.h, panel))

                # what is around the screen
                want_pt = self._surround == "passthrough"
                if want_pt and not pt and pt_tried != self._surround_serial:
                    pt_tried = self._surround_serial
                    self._report("surround_note", open_passthrough())
                elif not want_pt and pt:
                    close_passthrough()
                    self._report("surround_note", "")
                # ... or a background, painted once when it is picked
                want_sky = self._surround if self._surround in quest_render.SKIES else None
                if want_sky != art.sky and sky_tried != self._surround_serial:
                    sky_tried = self._surround_serial
                    try:
                        art.set_sky(want_sky)
                    except OSError as e:
                        logger.warning("Meta Quest: the background could not be made", exc_info=True)
                        art.set_sky(None)
                        self._report("surround_note", f"The background could not be shown: {e}")

                layers = []
                if pt:
                    layers.append(CompositionLayerPassthroughFB(flags=LAYER_BLEND_ALPHA, space=0,
                                                                layerHandle=pt[1].value))
                frame_no += 1
                if fs.shouldRender:
                    head = locate(view, t)
                    # the eyes' distance (the headset's IPD), now and then
                    if frame_no % 45 == 1:
                        ipd = _eyes_apart(xr, session, local, t, views)
                        if ipd is not None and (last_ipd is None or abs(ipd - last_ipd) > 0.0005):
                            last_ipd = ipd
                            self._report("ipd", round(ipd, 4))
                    if self._preset:
                        scene.preset(self._preset, head)
                        self._preset = None
                    if not faced and head is not None:
                        faced, turn[0] = True, heading(head)
                    if self._recenter and head is not None:
                        scene.place(head)
                        turn[0] = heading(head)
                        self._recenter = False
                    grips, sticks, triggers = [0.0, 0.0], [None, None], [0.0, 0.0]
                    hand_poses, aim_poses = [None, None], [None, None]
                    if state == ST_FOCUSED and xr("xrSyncActions", session, byref(ActionsSyncInfo(
                            countActiveActionSets=1, activeActionSets=active))) == 0:
                        for i in (0, 1):
                            g = ActionStateFloat()
                            xr("xrGetActionStateFloat", session, byref(ActionStateGetInfo(
                                action=a_grip, subactionPath=hands[i])), byref(g))
                            grips[i] = g.currentState if g.isActive else 0.0
                            tr = ActionStateFloat()
                            xr("xrGetActionStateFloat", session, byref(ActionStateGetInfo(
                                action=a_trigger, subactionPath=hands[i])), byref(tr))
                            triggers[i] = tr.currentState if tr.isActive else 0.0
                            hand_poses[i] = locate(hand_space[i], t)
                            aim_poses[i] = locate(aim_space[i], t)
                            c = ActionStateBoolean()
                            xr("xrGetActionStateBoolean", session, byref(ActionStateGetInfo(
                                action=a_center, subactionPath=hands[i])), byref(c))
                            if c.isActive and c.currentState and c.changedSinceLastSync and head is not None:
                                scene.place(head)
                                turn[0] = heading(head)
                            s = ActionStateVector2f()
                            xr("xrGetActionStateVector2f", session, byref(ActionStateGetInfo(
                                action=a_stick, subactionPath=hands[i])), byref(s))
                            if s.isActive:
                                sticks[i] = (s.currentState.x, s.currentState.y)
                    scene.update(head, hand_poses, aim_poses, grips, sticks, dt)
                    scene.point(aim_poses, triggers, dt)
                    for at in scene.take_picks():
                        self._report("pick", at)
                    lit = scene.lit()
                    sp_ = local.value
                    film = scene.screen.pose is not None and bool(chains)
                    pane = bool(scene.panel_px) and scene.panel.pose is not None and panel_chain is not None
                    if film:
                        layers.append(_quad(sp_, EYE_LEFT, chains[0], scene.screen))
                        layers.append(_quad(sp_, EYE_RIGHT, chains[1], scene.screen))
                    # over the film: the background (clear where the film shows) and the controls' pane, drawn for
                    # each eye where that eye is
                    vs_, nv_ = ViewState(), c_uint32()
                    for v in eye_views:
                        v.type, v.next = View._stype, None
                    r = xr.dll.xrLocateViews(session, byref(ViewLocateInfo(
                        viewConfigurationType=PRIMARY_STEREO, displayTime=t, space=local.value)),
                        byref(vs_), 2, byref(nv_), eye_views)
                    if r >= 0 and nv_.value == 2 and vs_.viewStateFlags & ORIENT_VALID \
                            and vs_.viewStateFlags & POS_VALID:
                        proj_views = (CompositionLayerProjectionView * 2)()
                        for e, chain in enumerate(eyes):
                            q_, at_ = _from_pose(eye_views[e].pose)
                            f = eye_views[e].fov
                            view_ = dict(fov=(f.angleLeft, f.angleRight, f.angleUp, f.angleDown), eye=at_,
                                         axes=[qrot(q_, a) for a in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))],
                                         turn=turn[0], film=_seen(scene.screen) if film else None,
                                         pane=_seen(scene.panel) if pane else None,
                                         film_lit=id(scene.screen) in lit, pane_lit=id(scene.panel) in lit,
                                         tint=self._tint, dots=scene.dots())
                            chain.draw(lambda tex, c=chain, k=view_: art.draw(c_void_p(tex), c.w, c.h, **k))
                            proj_views[e] = CompositionLayerProjectionView(
                                pose=eye_views[e].pose, fov=eye_views[e].fov, subImage=chain.sub_image())
                        layers.append(CompositionLayerProjection(layerFlags=LAYER_BLEND_ALPHA, space=sp_, viewCount=2,
                                                                 views=ctypes.addressof(proj_views)))
                    if pane:
                        layers.append(_quad(sp_, 0, panel_chain, scene.panel, LAYER_BLEND_ALPHA))
                    dx, dy = scene.take_shape()
                    if dx or dy:
                        self._report("shape", (dx, dy))
                    if not scene.busy():
                        now_screen = (round(scene.screen.width, 2), round(scene.distance, 2))
                        if now_screen != last_screen:
                            last_screen = now_screen
                            self._report("screen", now_screen)
                        if scene.panel_scale and scene.panel_scale != last_scale:
                            last_scale = scene.panel_scale
                            self._report("panel_scale", scene.panel_scale)
                ptrs = (c_void_p * max(1, len(layers)))(*[ctypes.addressof(x) for x in layers])
                xr("xrEndFrame", session, byref(FrameEndInfo(displayTime=t, environmentBlendMode=1,
                                                             layerCount=len(layers), layers=ctypes.addressof(ptrs))))
        finally:
            if art is not None:
                art.close()
            if pt:
                close_passthrough()
            for c in chains + eyes + [panel_chain]:
                if c is not None:
                    c.close()
            for fn, handle in reversed(held):
                getattr(xr.dll, fn)(handle)
            if session.value:
                xr.dll.xrDestroySession(session)
            xr.dll.xrDestroyInstance(inst)
            if ctx:
                _com(ctx, 110, None)(ctx)            # ClearState
                _com(ctx, 111, None)(ctx)            # Flush: D3D11 destroys lazily
            _release(ctx)
            _release(dev)


# ---- the hub QML talks to --------------------------------------------------------------

#: The page's words for each state (QuestView shows them over the picture).
MESSAGES = {
    "idle": "",
    "starting": "Starting the headset link...",
    "no_headset": "Connect your Quest: Quest Link, Air Link or Virtual Desktop.",
    "put_on": "Put on your headset.",
    "on": "Showing in your headset.",
    "paused": "Paused while the job runs -- back in the headset when it's done.",
}
#: The arrow drawn on the panel where the mouse is (logical px, its tip at 0, 0)
CURSOR = ((0, 0), (0, 17), (4.5, 13), (7.5, 20), (10.5, 18.8), (7.5, 12), (12.5, 12))
GRAB_MS = 30            # a redraw of the controls window is copied to the panel this soon after
CURSOR_MS = 16          # the mouse looked at this often while the panel shows
CLIP_MS = 300           # the mouse's confinement re-applied this often (Windows drops it on some focus changes)


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def _client_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    """A window's client area on the desktop, in physical pixels."""
    if sys.platform != "win32" or not hwnd:
        return None
    from ctypes import wintypes
    r = _RECT()
    if not ctypes.windll.user32.GetClientRect(wintypes.HWND(hwnd), byref(r)):
        return None
    pt = wintypes.POINT(0, 0)
    ctypes.windll.user32.ClientToScreen(wintypes.HWND(hwnd), byref(pt))
    return pt.x, pt.y, pt.x + r.right, pt.y + r.bottom


class QuestHub(QObject):
    """Context property ``Quest``.

    ``available`` / ``whyNot`` -- an OpenXR runtime and the loader are installed (nothing
    is started to know it). ``want(stage, on)`` -- a page shows "Meta Quest" face up, or
    not. ``calm`` -- a job runs (Theme.calm): the session ends until it's done.
    ``state`` / ``message`` -- where it stands, in the page's words.

    The Headset Controls window (user, 2026-11-07; StereoControlsWindow.qml, `headset`): ``controlsShown``
    while the headset is worn (and after, until the session ends), for ``activeStage``'s
    window (``attachControls``). Each of its redraws is copied to the panel in the headset,
    the mouse's arrow drawn in; while the headset is on the mouse is kept inside it
    (``freeMouse`` lets it go until the headset comes off). The thumbsticks pointed at the
    panel resize the real window. ``preset(name)`` / ``recenter()`` -- the screen."""

    changed = Signal()
    calmChanged = Signal()
    # End VR Preview: the pages turn from the headset's view (QuestView.qml)
    endAsked = Signal()
    # the trigger pressed on the film: the stage, and where on its picture (0..1 across and down)
    picked = Signal(str, float, float)
    # the screen's numbers, the IPD, the frame's width, the surround (the readout's; apart from
    # `changed`, which moves the window, the mouse and the panel)
    numbersChanged = Signal()
    _sig_report = Signal(str, object)

    def __init__(self, shell=None, parent=None):
        super().__init__(parent)
        global _HUB
        _HUB = self
        self._shell = shell
        self._calm = False
        self._state = "idle"
        self._error = ""
        self._runtime = ""
        self._headset = ""
        self._wanting: Dict[str, bool] = {}
        self._active = ""                     # the stage whose frames go to the headset
        self._last: Dict[str, np.ndarray] = {}
        self._thread: Optional[_XrThread] = None
        self._gen = 0                         # the running thread's number: a stopped one's reports are dropped
        self._ended = False                   # End VR Preview: no session until the view is picked again
        self._freeing = False                 # ...and its card memory is let go once the thread is done
        self._seen_on = False                 # this session's headset has been worn: the controls stay up
        self._controls: Dict[str, object] = {}
        self._panel_img = None                # the controls window's last copy (QImage, RGBA8888)
        self._panel_sent = False
        self._cursor_at = None
        self._freed = False                   # Esc: the mouse let go until the headset comes off
        self._was_pressed = False
        self._drift_logged = 0.0
        self._last_grab_t = 0.0
        self._confined: Optional[Tuple[int, int, int, int]] = None
        self.grabs = 0                        # copies made (the checks count them)
        self._screen = {**DEFAULT_SCREEN, "panel_scale": 0.0}
        self._ipd: Optional[float] = None     # measured by the headset (kept for when it's off)
        self._surround = SURROUND_DEFAULT
        self._surround_note = ""
        self._frame_w = 0                     # the active stage's frame width (each eye)
        try:
            from . import settings_store
            saved = settings_store.load(OWNER) or {}
            for k in self._screen:
                if isinstance(saved.get(k), (int, float)):
                    self._screen[k] = float(saved[k])
            if isinstance(saved.get("ipd"), (int, float)) and 0.045 <= saved["ipd"] <= 0.085:
                self._ipd = float(saved["ipd"])
            if saved.get("surround") in SURROUNDS:
                self._surround = saved["surround"]
        except Exception:
            logger.warning("Meta Quest: settings not read", exc_info=True)
        app = QCoreApplication.instance()
        self._platform_offscreen = isinstance(app, QGuiApplication) and app.platformName() == "offscreen"
        # the offscreen checks never start a runtime (STUDIO_XR_CHECKS=1 lets one, with a stand-in thread)
        self._offscreen = self._platform_offscreen and os.environ.get("STUDIO_XR_CHECKS") != "1"
        self._why = "Meta Quest is not offered in the offscreen checks." if self._offscreen else why_not()
        self._stop_timer = QTimer(self)
        self._stop_timer.setSingleShot(True)
        self._stop_timer.setInterval(int(GRACE_S * 1000))
        self._stop_timer.timeout.connect(self._stop)
        self._grab_timer = QTimer(self)
        self._grab_timer.setSingleShot(True)
        self._grab_timer.setInterval(GRAB_MS)
        self._grab_timer.timeout.connect(self._grab)
        self._cursor_timer = QTimer(self)
        self._cursor_timer.setInterval(CURSOR_MS)
        self._cursor_timer.timeout.connect(self._watch_cursor)
        self._clip_timer = QTimer(self)
        self._clip_timer.setInterval(CLIP_MS)
        self._clip_timer.timeout.connect(self._apply_clip)
        self._sig_report.connect(self._on_report)
        self.changed.connect(self._follow)
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)

    # -- properties --
    available = Property(bool, lambda self: not self._why, notify=changed)
    whyNot = Property(str, lambda self: self._why, notify=changed)
    sourceName = Property(str, lambda self: SOURCE, constant=True)
    state = Property(str, lambda self: self._state, notify=changed)
    runtimeName = Property(str, lambda self: self._runtime, notify=changed)
    headsetName = Property(str, lambda self: self._headset, notify=changed)
    activeStage = Property(str, lambda self: self._active, notify=changed)
    mouseFree = Property(bool, lambda self: self._freed, notify=changed)

    screenWidth = Property(float, lambda self: self._screen["width"], notify=numbersChanged)
    screenDistance = Property(float, lambda self: self._screen["distance"], notify=numbersChanged)
    ipd = Property(float, lambda self: self._ipd or IPD_DEFAULT, notify=numbersChanged)
    ipdMeasured = Property(bool, lambda self: self._ipd is not None, notify=numbersChanged)
    frameWidth = Property(int, lambda self: self._frame_w, notify=numbersChanged)
    surround = Property(str, lambda self: self._surround, notify=numbersChanged)
    surroundNote = Property(str, lambda self: self._surround_note, notify=numbersChanged)

    @Slot(float, float, float, float, int, bool, result="QVariantMap")
    def readout(self, far_pct: float, width: float, distance: float, ipd: float, frame_px: int,
                measured: bool) -> dict:
        """The divergence readout's words (QML passes the properties in, so it follows them):
        {"screen", "clip", "verdict", "limit_pct"}. `far_pct` < 0: no clip's."""
        n = divergence(width, distance, ipd, frame_px, far_pct if far_pct >= 0 else None)
        screen, clip = readout_text(n, ipd, measured)
        return {"screen": screen, "clip": clip, "verdict": n["verdict"], "limit_pct": n["limit_pct"],
                "size": f"{_metres(width)} wide at {_metres(distance)} ({n['angle']:.0f}\u00b0 of view)"}

    @Slot(str)
    def setSurround(self, name: str) -> None:
        """What is around the screen (SURROUNDS), kept; picked again, passthrough is tried again."""
        if name not in SURROUNDS:
            return
        if name != self._surround or self._surround_note:
            self._surround = name
            self._surround_note = ""
            self._save()
            self.numbersChanged.emit()
        if self._thread is not None:
            self._thread.set_surround(name)

    def _note_frame(self) -> None:
        arr = self._last.get(self._active)
        w = int(arr.shape[1] // 2) if arr is not None and arr.ndim >= 2 else 0
        if w != self._frame_w:
            self._frame_w = w
            self.numbersChanged.emit()

    def _controls_shown(self) -> bool:
        return self._thread is not None and (self._state == "on" or (self._state == "put_on" and self._seen_on))

    controlsShown = Property(bool, _controls_shown, notify=changed)

    def _message(self) -> str:
        if self._state == "error":
            return "Meta Quest: " + (self._error or "the headset link failed") + ". Pick the view again to retry."
        return MESSAGES.get(self._state, "")

    message = Property(str, _message, notify=changed)

    def _get_calm(self) -> bool:
        return self._calm

    def _set_calm(self, on: bool) -> None:
        on = bool(on)
        if on == self._calm:
            return
        self._calm = on
        self.calmChanged.emit()
        self._update()

    calm = Property(bool, _get_calm, _set_calm, notify=calmChanged)

    @Slot()
    def recheck(self) -> None:
        """Look for the loader and runtime again (installed while Studio runs)."""
        if self._offscreen:
            return
        why = why_not()
        if why != self._why:
            self._why = why
            self.changed.emit()

    # -- what is wanted --
    @Slot(str, bool)
    def want(self, stage: str, on: bool) -> None:
        was = self._wanting.get(stage, False)
        self._wanting[stage] = bool(on)
        if on and not was:
            self._ended = False
        if on and not was:
            if stage != self._active:
                self._active = stage
                self._panel_img = None
                self.changed.emit()
                self._note_frame()
            if self._state == "error":
                self._set_state("idle")              # picked again: try again
        elif not on and stage == self._active:
            others = [s for s, w in self._wanting.items() if w]
            if others and others[-1] != self._active:
                self._active = others[-1]
                self._panel_img = None
                self.changed.emit()
                self._note_frame()
        if self._thread is not None and on and stage == self._active:
            self._thread.set_pair(self._last.get(stage))
        if self._thread is not None:
            self._thread.set_picks(self._active in PICK_STAGES)
        self._update()

    def _wanted(self) -> bool:
        return any(self._wanting.values())

    def _update(self) -> None:
        need = (self._wanted() and not self._ended and not self._why and not self._calm
                and self._state != "error")
        if need:
            self._stop_timer.stop()
            if self._thread is None:
                self._start()
        elif self._thread is not None:
            if self._calm:
                self._stop()                       # nothing may slow a job: at once
            elif not self._stop_timer.isActive():
                self._stop_timer.start()
        if self._calm and self._wanted() and not self._ended and not self._why and self._state not in ("error",):
            self._set_state("paused")
        elif not self._wanted() and self._thread is None and self._state != "idle":
            self._set_state("idle")

    def _start(self) -> None:
        loader = loader_path()
        if loader is None:
            return
        self._error = ""
        self._seen_on = False
        self._panel_sent = False
        self._gen += 1
        gen = self._gen
        self._thread = _XrThread(loader, lambda kind, value: self._sig_report.emit(kind, (gen, value)),
                                 dict(self._screen))
        self._thread.set_picks(self._active in PICK_STAGES)
        self._thread.set_surround(self._surround)
        self._thread.set_tint(self._tint())
        if self._surround_note:
            self._surround_note = ""
            self.numbersChanged.emit()
        self._thread.set_pair(self._last.get(self._active))
        self._set_state("starting")
        self._thread.start()

    @Slot()
    def end(self) -> None:
        """End VR Preview (user, 2026-12-28: "so it releases gpu memory correctly"): the session closes at once,
        the pages go back to the view they had, and what the headset kept on the card is let go. The controls
        window's own drawing memory goes as it hides (attachControls)."""
        self._ended = True
        self._stop_timer.stop()
        self._freeing = True
        running = self._thread is not None
        self._stop()
        if self._state == "error":
            self._set_state("idle")
        self._last.clear()
        self._panel_img = None
        self.endAsked.emit()
        if not running:
            self._free()

    def _free(self) -> None:
        """The headset's thread is done (its textures and device with it): the preview's unused CUDA memory too."""
        self._freeing = False
        if self._thread is not None or self._calm or "torch" not in sys.modules:
            return                            # picked again, or a job runs: the memory is in use
        from .gpu_jobs import release_cuda_memory
        release_cuda_memory()
        logger.info("Meta Quest: ended, its graphics memory released")

    def _stop(self) -> None:
        t, self._thread = self._thread, None
        if t is not None:
            t.stop()                  # it ends its session and reports "ended"
        if self._calm and self._wanted() and not self._ended:
            self._set_state("paused")
        elif self._state != "error":
            self._set_state("idle")
        self.changed.emit()           # controlsShown

    def _set_state(self, state: str) -> None:
        if state == "on":
            self._seen_on = True
        if state != self._state:
            if self._state == "on" and self._freed:
                self._freed = False   # off and on again: the mouse is kept again
            self._state = state
            self.changed.emit()

    def _on_report(self, kind: str, tagged) -> None:
        gen, value = tagged
        if kind == "screen":                  # where the user left it, whichever session said so
            w, d = value
            self._screen.update(width=float(w), distance=float(d))
            self._save()
            self.numbersChanged.emit()
            return
        if kind == "ipd":                     # the headset's, kept for when it's off
            if 0.045 <= float(value) <= 0.085:
                self._ipd = float(value)
                self._save()
                self.numbersChanged.emit()
            return
        if kind == "panel_scale":
            self._screen["panel_scale"] = float(value)
            self._save()
            return
        if kind == "ended" and self._freeing and gen == self._gen:
            self._free()
            return
        if gen != self._gen or self._thread is None:
            return                            # a stopped session's last words
        if kind == "state":
            self._set_state(str(value))
        elif kind == "runtime":
            self._runtime = str(value)
            self.changed.emit()
        elif kind == "headset":
            self._headset = str(value)
            self.changed.emit()
        elif kind == "shape":
            self._reshape(*value)
        elif kind == "pick":
            if self._active in PICK_STAGES and self._last.get(self._active) is not None:
                self.picked.emit(self._active, float(value[0]), float(value[1]))
        elif kind == "surround_note":
            if str(value) != self._surround_note:
                self._surround_note = str(value)
                self.numbersChanged.emit()
        elif kind == "error":
            self._error = str(value)
            self._thread = None
            self._set_state("error")
            self.changed.emit()
        elif kind == "ended":
            pass

    def _save(self) -> None:
        try:
            from . import settings_store
            settings_store.save(OWNER, {**self._screen, "surround": self._surround,
                                        **({"ipd": self._ipd} if self._ipd else {})})
        except Exception:
            logger.warning("Meta Quest: settings not saved", exc_info=True)

    # -- frames (from the preview workers) --
    def _offer(self, stage: str, arr: np.ndarray) -> None:
        self._last[stage] = arr
        if stage == self._active and arr.shape[1] // 2 != self._frame_w:
            self._note_frame()
        t = self._thread
        if t is not None and stage == self._active:
            t.set_pair(arr)

    # -- the screen --
    @Slot(str)
    def preset(self, name: str) -> None:
        if self._thread is not None:
            self._thread.preset(name)
        elif name in PRESETS:
            w, d = PRESETS[name]
            self._screen.update(width=w, distance=d)
            self._save()
            self.numbersChanged.emit()

    @Slot()
    def recenter(self) -> None:
        if self._thread is not None:
            self._thread.recenter()

    # -- the Headset Controls window --
    @Slot(str, QObject)
    def attachControls(self, stage: str, window) -> None:
        """`stage`'s Headset Controls window (a QQuickWindow): its redraws go to the panel."""
        self._controls[stage] = window
        try:
            window.frameSwapped.connect(lambda s=stage: self._redrawn(s))
            # hidden, it keeps nothing on the card (Qt keeps a hidden window's textures otherwise)
            window.setPersistentSceneGraph(False)
            window.setPersistentGraphics(False)
        except Exception:
            logger.warning("Meta Quest: the controls window can't be followed", exc_info=True)

    def _window(self):
        return self._controls.get(self._active)

    def _mirroring(self) -> bool:
        w = self._window()
        return bool(self._controls_shown() and w is not None and w.isVisible() and not self._calm)

    def _redrawn(self, stage: str) -> None:
        if stage == self._active and self._mirroring() and not self._grab_timer.isActive():
            self._grab_timer.start()

    def _follow(self) -> None:
        """The panel, the mouse watch and the confinement follow the state."""
        on = self._mirroring()
        if on:
            if not self._cursor_timer.isActive():
                self._cursor_timer.start()
            if not self._clip_timer.isActive():
                self._clip_timer.start()
            if self._panel_img is None and not self._grab_timer.isActive():
                self._grab_timer.start()
        else:
            self._cursor_timer.stop()
            self._grab_timer.stop()
            if self._panel_sent and self._thread is not None:
                self._thread.set_panel(None)
            self._panel_sent = False
        self._apply_clip()
        if not on:
            self._clip_timer.stop()

    @Slot()
    def controlsVisibilityChanged(self) -> None:
        """The window was shown or hidden (QML says so: it has no signal of ours)."""
        self._follow()

    def _grab(self) -> None:
        w = self._window()
        if not self._mirroring() or w is None:
            return
        try:
            from PySide6.QtGui import QImage
            img = w.grabWindow()
            if img is None or img.isNull():
                return
            self._panel_img = img.convertToFormat(QImage.Format.Format_RGBA8888_Premultiplied)
            self.grabs += 1
            self._last_grab_t = time.monotonic()
        except Exception:
            logger.warning("Meta Quest: the controls window couldn't be copied", exc_info=True)
            return
        self._cursor_at = self._cursor_pos()
        self._send_panel()

    def _cursor_pos(self):
        """The mouse in the controls window's picture (device px), or None when outside it."""
        w = self._window()
        if w is None or self._panel_img is None:
            return None
        from PySide6.QtGui import QCursor
        iw, ih = self._panel_img.width(), self._panel_img.height()
        dpr = iw / max(1, w.width())
        p = w.mapFromGlobal(QCursor.pos())
        x, y = p.x() * dpr, p.y() * dpr
        # Windows: the mouse and the window's client area both in physical pixels, straight from the
        # system (the same rect the mouse is kept in) -- Qt's logical desktop drifts across screens of
        # different scaling (user, 2026-11-08: the arrow off from where the clicks went)
        phys = self._cursor_physical(w)
        if phys is not None:
            fx, fy = phys
            px, py = fx * iw, fy * ih
            if abs(px - x) > 4 or abs(py - y) > 4:
                now = time.monotonic()
                if now - self._drift_logged > 5.0:
                    self._drift_logged = now
                    logger.debug("Meta Quest: Qt put the mouse at %.0f,%.0f, Windows at %.0f,%.0f (panel %dx%d)",
                                x, y, px, py, iw, ih)
            x, y = px, py
        if not (0 <= x < iw and 0 <= y < ih):
            return None
        return (round(x, 1), round(y, 1), dpr)

    def _cursor_physical(self, w) -> Optional[Tuple[float, float]]:
        """Where the mouse is across the window's client area (0..1 each way), from Windows; None
        off Windows or offscreen."""
        if self._platform_offscreen or sys.platform != "win32":
            return None
        try:
            from ctypes import wintypes
            rect = _client_rect(int(w.winId()))
            if rect is None or rect[2] <= rect[0] or rect[3] <= rect[1]:
                return None
            pt = wintypes.POINT()
            if not ctypes.windll.user32.GetCursorPos(byref(pt)):
                return None
            return (pt.x - rect[0]) / (rect[2] - rect[0]), (pt.y - rect[1]) / (rect[3] - rect[1])
        except Exception:
            return None

    def _watch_cursor(self) -> None:
        if self._panel_img is None:
            return
        at = self._cursor_pos()
        if at != self._cursor_at:
            self._cursor_at = at
            self._send_panel()
            # the mouse moving changes what the window shows (hover, tips): copied again at least
            # every 100 ms while it moves, whether or not the window said it redrew (user, 2026-11-08:
            # the panel still showed Hole Shift's tip with the mouse on a clip)
            if time.monotonic() - self._last_grab_t > 0.1 and not self._grab_timer.isActive():
                self._grab_timer.start()
        self._keep_on_top()

    def _keep_on_top(self) -> None:
        """The clicks must land on the controls: if another window covers them where the mouse
        is (user, 2026-11-08: "mouse shows up but doesnt select the controls"), raise ours, and
        say on a click what the click landed on."""
        if self._platform_offscreen or sys.platform != "win32" or self._cursor_at is None:
            return
        w = self._window()
        if w is None:
            return
        try:
            from ctypes import wintypes
            u = ctypes.windll.user32
            pt = wintypes.POINT()
            u.GetCursorPos(byref(pt))
            u.WindowFromPoint.restype = wintypes.HWND
            u.WindowFromPoint.argtypes = [wintypes.POINT]
            u.GetAncestor.restype = wintypes.HWND
            u.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
            hit = u.GetAncestor(u.WindowFromPoint(pt), 2) or 0          # GA_ROOT
            ours = int(w.winId())
            pressed = bool(u.GetAsyncKeyState(0x01) & 0x8000)          # VK_LBUTTON
            if pressed and not self._was_pressed:
                self._log_click(w)
            if pressed != self._was_pressed and not self._grab_timer.isActive():
                self._grab_timer.start()          # a press or release changes what shows: copy it
            if hit and int(hit) != ours:
                if pressed and not self._was_pressed:
                    buf = ctypes.create_unicode_buffer(256)
                    u.GetWindowTextW(wintypes.HWND(hit), buf, 256)
                    logger.info("Meta Quest: a click over the controls landed on %r -- raising the controls", buf.value)
                w.raise_()
            self._was_pressed = pressed
        except Exception:
            logger.debug("Meta Quest: z-order look failed", exc_info=True)

    def _log_click(self, w) -> None:
        """A click while the panel shows: where, what Qt has under it, and how old the panel's copy
        is -- tells a stale panel from input landing elsewhere."""
        try:
            from PySide6.QtCore import QPointF
            phys = self._cursor_physical(w)
            if phys is None:
                return
            lx, ly = phys[0] * w.width(), phys[1] * w.height()
            item, name = w.contentItem(), []
            while item is not None:
                at = item.mapFromScene(QPointF(lx, ly))
                child = item.childAt(at.x(), at.y())
                if child is None:
                    break
                label = child.objectName() or child.metaObject().className()
                text = child.property("text") if child.metaObject().indexOfProperty("text") >= 0 else None
                name.append(f"{label}{'(' + str(text)[:24] + ')' if text else ''}")
                item = child
            img = self._panel_img
            scr = w.screen()
            logger.debug("Meta Quest: click at %.0f,%.0f of %dx%d; under it: %s; panel copied %.0f ms ago (%d copies); "
                        "window dpr %.2f on %s (dpr %.2f), copy %dx%d dpr %.2f, client %s",
                        lx, ly, w.width(), w.height(), " > ".join(name[-3:]) or "nothing",
                        (time.monotonic() - self._last_grab_t) * 1000, self.grabs,
                        w.devicePixelRatio(), scr.name() if scr else "?", scr.devicePixelRatio() if scr else 0,
                        img.width() if img else 0, img.height() if img else 0, img.devicePixelRatio() if img else 0,
                        _client_rect(int(w.winId())))
        except Exception:
            logger.debug("Meta Quest: click log failed", exc_info=True)

    def _save_click_debug(self, w, item, lx, ly) -> None:
        """While the arrow and the clicks disagree (user, 2026-11-08): the panel's picture as sent, with a
        red box round the item Qt has under the click and a green cross where the click was -- our own
        window's copy, nothing else -- saved in F:/StereoCrafter Work/quest_debug (or the temp folder)."""
        try:
            from PySide6.QtCore import QRectF
            from PySide6.QtGui import QColor, QImage, QPainter, QPen
            arr = self.panel_picture()
            if arr is None:
                return
            h, wd = arr.shape[:2]
            img = QImage(arr.data, wd, h, wd * 4, QImage.Format.Format_RGBA8888).copy()
            k = wd / max(1, w.width())
            p = QPainter(img)
            if item is not None and item is not w.contentItem():
                r = item.mapRectToScene(item.boundingRect())
                p.setPen(QPen(QColor(255, 0, 0), 4))
                p.drawRect(QRectF(r.x() * k, r.y() * k, r.width() * k, r.height() * k))
            p.setPen(QPen(QColor(0, 255, 0), 3))
            cx, cy = lx * k, ly * k
            p.drawLine(int(cx - 20), int(cy), int(cx + 20), int(cy))
            p.drawLine(int(cx), int(cy - 20), int(cx), int(cy + 20))
            p.end()
            folder = r"F:\StereoCrafter Work\quest_debug" if os.path.isdir("F:\\") else os.path.join(
                os.environ.get("TEMP", "."), "quest_debug")
            os.makedirs(folder, exist_ok=True)
            self._click_n = getattr(self, "_click_n", 0) + 1
            path = os.path.join(folder, f"click_{self._click_n:02d}.png")
            img.save(path)
            logger.info("Meta Quest: click picture %s", path)
        except Exception:
            logger.debug("Meta Quest: click picture failed", exc_info=True)

    def panel_picture(self) -> Optional[np.ndarray]:
        """The panel as sent: the window's copy with the arrow drawn in (H x W x 4 RGBA, premultiplied)."""
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
        img = self._panel_img
        if img is None:
            return None
        at = self._cursor_at
        if at is not None:
            img = img.copy()
            # drawn in the copy's own pixels: the copy carries the screen's scale (1.5 on the 4K screen),
            # and QPainter would multiply the arrow's place by it again (user, 2026-11-08: the arrow
            # at 1.5x the mouse's place -- the hover at 2/3 of where it showed)
            img.setDevicePixelRatio(1.0)
            x, y, dpr = at
            k = dpr * 1.25
            poly = QPolygonF([QPointF(x + px * k, y + py * k) for px, py in CURSOR])
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(0, 0, 0), max(1.0, 1.2 * dpr)))
            p.setBrush(QColor(255, 255, 255))
            p.drawPolygon(poly)
            p.end()
        h, w = img.height(), img.width()
        arr = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes()).reshape(h, img.bytesPerLine())
        return arr[:, :w * 4].reshape(h, w, 4).copy()

    def _tint(self) -> Tuple[float, float, float]:
        """The pane's colour: the controls window's `paneTint` (the theme's ground), in linear light."""
        w = self._window()
        c = w.property("paneTint") if w is not None else None
        if c is None or not hasattr(c, "redF"):
            return TINT_DEFAULT
        return tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF()))

    def _send_panel(self) -> None:
        if self._thread is None or not self._mirroring():
            return
        self._thread.set_tint(self._tint())
        arr = self.panel_picture()
        if arr is not None:
            self._thread.set_panel(arr)
            self._panel_sent = True

    # -- the mouse kept in the window while the headset is on --
    def _apply_clip(self) -> None:
        w = self._window()
        want = (self._mirroring() and self._state == "on" and not self._freed and w is not None)
        rect = None
        if want:
            if self._platform_offscreen:
                g = w.geometry()
                rect = (g.x(), g.y(), g.x() + g.width(), g.y() + g.height())
            else:
                try:
                    rect = _client_rect(int(w.winId()))
                except Exception:
                    rect = None
        if rect == self._confined:
            if rect is None or self._platform_offscreen:
                return
        self._confined = rect
        if self._platform_offscreen or sys.platform != "win32":
            return
        try:
            if rect is None:
                ctypes.windll.user32.ClipCursor(None)
            else:
                ctypes.windll.user32.ClipCursor(byref(_RECT(*rect)))
        except Exception:
            logger.warning("Meta Quest: the mouse couldn't be kept in the controls", exc_info=True)

    @Slot()
    def freeMouse(self) -> None:
        """Esc in the controls: the mouse goes free until the headset comes off and on again."""
        if not self._freed:
            self._freed = True
            self.changed.emit()

    # -- the panel's shape from the thumbsticks --
    def _reshape(self, dx: int, dy: int) -> None:
        w = self._window()
        if w is None or not w.isVisible():
            return
        dpr = (self._panel_img.width() / max(1, w.width())) if self._panel_img is not None else 1.0
        scr = w.screen()
        avail = scr.availableGeometry() if scr is not None else None
        max_w = int(avail.width() * 0.95) if avail is not None else 4000
        max_h = int(avail.height() * 0.9) if avail is not None else 3000
        nw = max(w.minimumWidth(), min(max_w, int(round(w.width() + dx / dpr))))
        nh = max(w.minimumHeight(), min(max_h, int(round(w.height() + dy / dpr))))
        if (nw, nh) != (w.width(), w.height()):
            w.resize(nw, nh)

    def shutdown(self) -> None:
        self._stop_timer.stop()
        self._cursor_timer.stop()
        self._clip_timer.stop()
        if self._confined is not None and not self._platform_offscreen and sys.platform == "win32":
            try:
                ctypes.windll.user32.ClipCursor(None)
            except Exception:
                pass
        self._confined = None
        t, self._thread = self._thread, None
        if t is not None and t.is_alive():
            t.stop()
            t.join(4.0)
