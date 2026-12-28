"""plan.py -- what Auto Convert does, and in which order (Auto Convert, 2026-11-16).

Auto Convert takes one movie through every stage on its own, for days if it
has to:

    scenecut -> depthcrafter -> prepare -> splatting -> inpainting -> merging -> final

Scene Cut makes the clips; "prepare" writes each clip's 3D settings (Auto 3D
disparity + auto convergence) into its sidecar; "final" joins every merged
clip into one video. The five in between work clip by clip.

Two orders:

    per_stage   every clip through DepthCrafter, then every clip through prepare, ...
                (each model loaded once: the quickest way through)
    groups      the first 20 clips through all five, then the next 20, ...
                (finished 3D shows up early, and a long run can be watched as it goes)

Options are what the user picked on the page; steps() turns them and the clip
list into the run's steps. Nothing here touches a file, Qt or the GPU.
"""

from __future__ import annotations

import logging
import math
import os
import re
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger("studio.autoconvert.plan")

STAGES = ("scenecut", "depthcrafter", "prepare", "splatting", "inpainting", "merging", "final")
#: The stages that work clip by clip: everything between Scene Cut and the final join.
CLIP_STAGES = STAGES[1:-1]

STRENGTH_MODES = ("auto", "fixed")
CONVERGENCE_MODES = ("Average", "Peak", "Hybrid", "Fixed")
ORDERS = ("per_stage", "groups")
ON_FAIL = ("skip", "stop")
#: Auto Convert's simple Quality (user, 2026-11-16): "" keeps the pages' own sizes. DepthCrafter is always
#: DC_WIDTH wide (it never needs more), its height the multiple of 64 nearest the shape; Quality picks only
#: Inpainting's size (the low-res splat): a height in its band, in steps of 16, whichever width x height fits
#: the shape closest -- never over 768 high. A size picked in Advanced settings wins over these.
QUALITIES = ("", "quick", "balanced", "best")
DC_WIDTH = 768
INPAINT_BANDS = {"quick": (500, 559), "balanced": (600, 699), "best": (700, 768)}
#: ...but a scope picture (2.2:1 and wider) at set heights (user, 2026-11-16): Best 656, Balanced 528, Quick 480
WIDE_RATIO = 2.2
WIDE_INPAINT_HEIGHTS = {"quick": 480, "balanced": 528, "best": 656}
#: the Inpaint engine (user, 2026-12-14): V1, or V2 (Wan VACE) as the higher-quality one -- slower, so the time
#: left counts it (simple.py)
INPAINT_ENGINES = ("v1", "v2")
#: V2's steps (user, 2026-12-14): 4 by default, 6 as its High quality
V2_STEPS = (4, 6)
#: V2's offload (user, 2026-12-14): "auto" is MMGP streaming (int8), the default on every card; the others are the
#: V2 page's own, for cards big enough (v2_auto.py falls back to MMGP on a card too small for the one picked)
V2_OFFLOADS = ("auto", "None", "Transformer only", "Group offload", "Group offload (disk)", "FP8 resident",
               "MMGP streaming (int8)")
#: the splats a V2 run inpaints are dilated at least this much in X (user, 2026-12-14)
V2_MIN_DILATE_X = 4.0
#: Auto Convert's own Dilate X and Dilate Left, V1 and V2 alike, whatever the Splatting page holds (user,
#: 2026-12-20: "only want the defaults for auto mode"; Left -1 pulls subjects' left edges back in)
AUTO_DILATE_X = max(V2_MIN_DILATE_X, 4.0)
AUTO_DILATE_LEFT = -1.0


#: Inpainting V2's own heights (user, 2026-12-14: "for inpaint quality high should be 640 height not 768, and then 512
#: and then 480 as lower options all for v2"): one height a Quality, every shape
V2_INPAINT_HEIGHTS = {"quick": 480, "balanced": 512, "best": 640}


def inpaint_band(quality: str, ratio: float, v2: bool = False) -> Optional[Tuple[int, int]]:
    """The heights Inpainting's size may take for `quality` at the shape `ratio` (V2's own with `v2`); None for
    Quality ""."""
    if v2 and quality in V2_INPAINT_HEIGHTS:
        h = V2_INPAINT_HEIGHTS[quality]
        return (h, h)
    if quality in WIDE_INPAINT_HEIGHTS and ratio >= WIDE_RATIO:
        h = WIDE_INPAINT_HEIGHTS[quality]
        return (h, h)
    return INPAINT_BANDS.get(quality)


#: the depth (disparity) never goes past this in Auto Convert (user, 2026-11-16: "even that is extremely
#: high"): the page's sliders end here and a saved larger value comes back as it
MAX_DISPARITY = 50.0
#: the finished movie's 3D format (Merge All's layouts; user, 2026-11-16): the order of the page's cards.
#: "L and R files" is a left-eye and a right-eye file (Split L/R): for editing, e.g. in DaVinci Resolve
FINAL_LAYOUTS = ("Anaglyph Dubois", "Anaglyph Amber-Blue", "Full SBS", "Full TB", "Half SBS", "Half TB",
                 "Full SBS Cross-eye", "L and R files")
#: Auto 3D's gamma, from the same closeness as its disparity: far shots, over-the-shoulder dialogue, single
#: subject (user, 2026-11-16)
GAMMA_DEFAULTS = (1.40, 1.70, 1.95)
#: the gamma slider's ends (Splatting's own dial runs 0.1 to 3.0)
GAMMA_RANGE = (0.5, 2.5)


def inpaint_size(ratio: float, band: Tuple[int, int], step: int = 16) -> Tuple[int, int]:
    """The width x height (multiples of `step`) with its height in `band` whose shape is closest to `ratio`
    (the taller on a tie)."""
    best = None
    for h in range(-(-band[0] // step) * step, band[1] + 1, step):
        for w in {max(step, int(h * ratio // step) * step), max(step, -(-int(h * ratio) // step) * step)}:
            err = abs(w / h - ratio)
            if best is None or err < best[0] - 1e-9 or (abs(err - best[0]) <= 1e-9 and h > best[2]):
                best = (err, w, h)
    return best[1], best[2]
#: Encoding (user, 2026-11-16): DepthCrafter's maps 10-bit MP4 by default; the finished video H.265 in an MP4
#: (MKV an option) -- most people watch the conversion as it comes, so DNxHR is off unless asked for.
#: DepthCrafter's merge_output_format_var: 10-bit only (user, 2026-12-19: "8 is definitively worse and creates banding
#: even in 10 bit source videos"); a saved "mp4" falls back to it
DEPTH_FORMATS = ("main10_mp4",)
FINAL_CODECS = ("H.265", "H.264")                         # Merge All's, without DNxHR (the switch has it)
FINAL_CONTAINERS = ("MP4", "MKV")
FINAL_BIT_DEPTHS = ("Auto", "8-bit", "10-bit (Main10)")   # core.common.encoding_utils.BIT_DEPTH_OPTIONS
FINAL_ENCODERS = ("Auto", "NVENC", "Force CPU")
FINAL_PRESETS = ("Fastest", "Faster", "Fast", "Medium", "Slow", "Slower", "Slowest")
FINAL_AUDIO = ("Copy", "AAC")                             # merge_all.AUDIO_CODECS


#: Test scenes (user, 2026-11-17: "try 1 scene first to run 1-3 test scenes", then "i don't want scene cut to cut
#: the entire movie first"): a run of its own, in a folder beside the project, whose Scene Cut step cuts only that
#: many random scenes (trialcut.py) and which ends after Merging -- no movie joined.
TRIAL_MAX = 3
#: Depth continuity across cuts (user, 2026-11-17): how far the convergence may move from one scene to the next
#: when Smooth across cuts is on -- a bigger jump is held to this, so a cut never yanks the screen plane
MAX_CONVERGENCE_STEP = 0.15


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def parse_resolution(text: str, step: int = 16) -> Optional[Tuple[int, int]]:
    """Options.inpaint_resolution / dc_resolution as (width, height): "1920x1080" (x, X, * or the
    multiplication sign), or a height alone ("1080", "1080p") with the 16:9 width in steps of `step`
    (Splatting's own Low Res default is 16:9, studio/stages/splatting/settings.py "pre_res_width"/
    "pre_res_height"; DepthCrafter's sizes are multiples of 64). None for "". ValueError for anything else."""
    s = str(text or "").strip().lower()
    if not s:
        return None
    m = re.fullmatch(r"(\d{2,5})\s*[x*×]\s*(\d{2,5})", s)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
    else:
        m = re.fullmatch(r"(\d{2,5})\s*p?", s)
        if not m:
            raise ValueError(f"\"{text}\" isn't a size: give it as width x height, like 1920x1080.")
        h = int(m.group(1))
        w = max(step, int(round(h * 16 / 9 / step)) * step)
    if w < 16 or h < 16:
        raise ValueError(f"\"{text}\" is too small for a picture.")
    return w, h


def parse_time(text: Any) -> Optional[float]:
    """A start / end time as seconds: "1:23:45", "83:20", "95", "95s", "1h 20m 5s" (decimals allowed). None for "".
    ValueError for anything else."""
    s = str(text or "").strip().lower()
    if not s:
        return None
    m = re.fullmatch(r"(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)", s)
    if m:
        h, mi, se = int(m.group(1) or 0), int(m.group(2)), float(m.group(3))
        if mi >= 60 and m.group(1) or se >= 60:
            raise ValueError(f"\"{text}\" isn't a time: minutes and seconds go up to 59.")
        return h * 3600 + mi * 60 + se
    m = re.fullmatch(r"(?:(\d+(?:\.\d+)?)\s*h)?\s*(?:(\d+(?:\.\d+)?)\s*m(?:in)?)?\s*(?:(\d+(?:\.\d+)?)\s*s?)?", s)
    if m and any(m.groups()):
        return float(m.group(1) or 0) * 3600 + float(m.group(2) or 0) * 60 + float(m.group(3) or 0)
    raise ValueError(f"\"{text}\" isn't a time: give it as 1:23:45, 83:20 or 95.")


#: what the start / end boxes hold for "no limit": the movie's start, or its end
NO_TIME = "00:00:00"


def _open_time(text: Any) -> Optional[float]:
    """parse_time, with 00:00:00 (or 0) as no limit: None."""
    t = parse_time(text)
    return None if t is not None and t <= 0 else t


@dataclass
class Options:
    """What the user picked for one run. Every field has a default, so an empty
    Options() is a valid run once source and project_dir are filled in."""

    source: str = ""                    # the movie file
    project_dir: str = ""               # where the run's chapters and the run file go
    strength_mode: str = "auto"         # "auto": Auto 3D picks each clip's disparity; "fixed": `disparity` for all
    disparity: float = 30.0             # all four at most MAX_DISPARITY (user, 2026-11-16)
    auto_min: float = 10.0
    auto_mid: float = 30.0
    auto_max: float = 50.0
    convergence_mode: str = "Hybrid"    # Average | Peak | Hybrid | Fixed
    convergence: float = 0.5            # 0..1, used by "Fixed"
    inpaint_resolution: str = ""        # "" = keep the Inpainting page's own setting
    dc_resolution: str = ""             # "WxH" DepthCrafter works at; "" = keep DepthCrafter's own (user, 2026-11-16)
    quality: str = "balanced"           # one of QUALITIES ("" = the stages' own): sizes for every shape unless set by hand
    #: the Inpaint engine, one of INPAINT_ENGINES; V2's steps (V2_STEPS) and offload (V2_OFFLOADS) with it
    inpaint_engine: str = "v1"
    v2_steps: int = 4
    v2_offload: str = "auto"
    #: the aspect ratios the movie's clips will have, the main (most shots) first, as shapes.detect found
    #: them for `movie_shapes_for` (user, 2026-11-16); [] = not looked at (yet)
    movie_shapes: List[str] = field(default_factory=list)
    movie_shapes_for: str = ""
    #: the size for each OTHER shape: {"1.85:1": "1024x576"}; a shape left out runs at the stage's Auto
    #: Size pick for it. The main shape uses dc_resolution / inpaint_resolution.
    dc_shape_sizes: Dict[str, str] = field(default_factory=dict)
    inpaint_shape_sizes: Dict[str, str] = field(default_factory=dict)
    #: Merging's Output Format before 2026-11-16 -- no longer used: Merging makes Full SBS clips and the final
    #: join makes `final_layout` from them (kept so an old run file still reads)
    output_format: str = "Full SBS (Left-Right)"
    #: the finished movie's 3D format, one of FINAL_LAYOUTS (the page's 3D output cards)
    final_layout: str = "Full SBS"
    #: Auto 3D sets each scene's gamma too, from how close its shot is: far / dialogue / one subject
    auto_gamma: bool = True
    gamma_min: float = GAMMA_DEFAULTS[0]
    gamma_mid: float = GAMMA_DEFAULTS[1]
    gamma_max: float = GAMMA_DEFAULTS[2]
    #: every scene's gamma when Auto gamma isn't on (it's off, or one depth for every scene): Splatting's Gamma
    #: (user, 2026-11-19); 1.0 leaves the depth as it is, above 1 gives the back more of the range
    gamma: float = 1.0
    order: str = "per_stage"            # per_stage | groups
    group_size: int = 20                # clips per group, at least 1
    on_fail: str = "skip"               # skip the failed clip, or stop the run
    keep_intermediates: bool = True
    #: DepthCrafter's Process as Segments for this run (user, 2026-11-16): each window is saved as it
    #: finishes, so a Stop Now or a crash loses one window, not the clip. Off: one unbroken run a clip.
    dc_segments: bool = False
    #: encoding (user, 2026-11-16): the run's own, whatever the pages' last settings were
    depth_format: str = "main10_mp4"     # DepthCrafter's maps: 10-bit MP4 (the only choice since 2026-12-19)
    final_codec: str = "H.265"
    final_container: str = "MP4"
    final_bit_depth: str = "Auto"
    final_preset: str = "Medium"
    final_crf: int = 18
    final_encoder: str = "Auto"
    final_audio: str = "Copy"
    #: DNxHR for editing: every step's video and the finished one as DNxHR .mov -- many times larger
    dnxhr: bool = False
    #: the movie's year, title and a light description from Wikipedia (user, 2026-11-16): sends only its name
    look_up_movie: bool = True
    # ---- 2026-11-17 (user): more of the conversion done for you
    #: each scene's convergence held within MAX_CONVERGENCE_STEP of the scene before (Auto convergence only)
    smooth_cuts: bool = True
    #: an HDR-tagged movie: every step and the finished video tagged Rec.709 (testers graded HDR10 sources as
    #: Rec.709 pictures; the PQ label made them play oversaturated)
    hdr_retag: bool = True
    #: each merged scene checked (its length, and that its two eyes differ); one that fails stays in 2D
    check_scenes: bool = True
    #: the finished MKV says how its 3D is laid out (Matroska's stereo mode), so players pick it up themselves
    stereo_tags: bool = True
    #: black bars put back (user, 2026-12-19): each merged scene and the finished movie 16:9 in each eye --
    #: an Auto-Cropped scene at its own size in the middle, black above and below (or at the sides)
    pad_16_9: bool = False
    #: only part of the movie: the scenes from `start_time` to `end_time` ("" or 00:00:00 = its start / its
    #: end; the boxes show 00:00:00, user 2026-11-19)
    start_time: str = NO_TIME
    end_time: str = NO_TIME
    #: the end credits left in 2D (user, 2026-12-27): found before anything is cut (credits.py), their scenes not
    #: converted and joined as they are. `credits_found`: "start-end" in seconds, for the movie in `credits_for`
    credits_2d: bool = False
    credits_found: List[str] = field(default_factory=list)
    credits_for: str = ""
    #: this run does a few test scenes first and pauses for them (set by "Try a few scenes first")
    trial: bool = False
    trial_scenes: int = 3

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> "Options":
        """Options from a saved dict. Unknown keys are ignored and a value of
        the wrong kind (or outside its choices) falls back to its default, so
        an old or hand-edited run file never stops a resume. Never raises."""
        opts = cls()
        if not isinstance(data, dict):
            return opts
        choices = {
            "strength_mode": STRENGTH_MODES,
            "convergence_mode": CONVERGENCE_MODES,
            "order": ORDERS,
            "on_fail": ON_FAIL,
            "quality": QUALITIES,
            "inpaint_engine": INPAINT_ENGINES,
            "v2_offload": V2_OFFLOADS,
            "final_layout": FINAL_LAYOUTS,
            "depth_format": DEPTH_FORMATS,
            "final_codec": FINAL_CODECS,
            "final_container": FINAL_CONTAINERS,
            "final_bit_depth": FINAL_BIT_DEPTHS,
            "final_preset": FINAL_PRESETS,
            "final_encoder": FINAL_ENCODERS,
            "final_audio": FINAL_AUDIO,
        }
        for f in fields(cls):
            if f.name not in data:
                continue
            value = data[f.name]
            default = getattr(opts, f.name)
            if isinstance(default, list):
                ok = isinstance(value, list) and all(isinstance(v, str) for v in value)
                value = list(value) if ok else value
            elif isinstance(default, dict):
                ok = isinstance(value, dict) and all(isinstance(k, str) and isinstance(v, str)
                                                     for k, v in value.items())
                value = dict(value) if ok else value
            elif isinstance(default, bool):
                ok = isinstance(value, bool)
            elif isinstance(default, int):
                ok = _is_number(value) and float(value).is_integer() and value >= 1
                value = int(value) if ok else value
                if ok and f.name == "v2_steps":
                    ok = value in V2_STEPS
            elif isinstance(default, float):
                ok = _is_number(value)
                if ok and f.name == "convergence":
                    ok = 0.0 <= value <= 1.0
                value = float(value) if ok else value
                if ok and f.name in ("disparity", "auto_min", "auto_mid", "auto_max"):
                    value = min(value, MAX_DISPARITY)
            else:
                ok = isinstance(value, str) and (f.name not in choices or value in choices[f.name])
                if ok and f.name in ("start_time", "end_time") and not value.strip():
                    value = NO_TIME              # an empty box from before 2026-11-19: the same, shown as 00:00:00
            if ok:
                setattr(opts, f.name, value)
            else:
                logger.warning("Auto Convert option %s=%r is not usable: kept %r", f.name, value, default)
        return opts

    def problems(self) -> List[str]:
        """Each thing wrong with these options, in plain words; [] when they can run."""
        out: List[str] = []
        if not self.source.strip():
            out.append("Choose the movie to convert.")
        if not self.project_dir.strip():
            out.append("Choose a project folder for the conversion.")
        if self.strength_mode not in STRENGTH_MODES:
            out.append(f"Unknown 3D strength mode \"{self.strength_mode}\".")
        if self.strength_mode == "fixed" and not (_is_number(self.disparity) and self.disparity > 0):
            out.append("The fixed disparity must be more than 0.")
        if self.strength_mode == "auto":
            if not self.auto_min < self.auto_max:
                out.append("Auto 3D's lowest disparity must be below its highest.")
            elif not self.auto_min <= self.auto_mid <= self.auto_max:
                out.append("Auto 3D's middle disparity must lie between its lowest and highest.")
        if self.convergence_mode not in CONVERGENCE_MODES:
            out.append(f"Unknown convergence mode \"{self.convergence_mode}\".")
        if not (_is_number(self.convergence) and 0.0 <= self.convergence <= 1.0):
            out.append("Convergence must be between 0 and 1.")
        if self.order not in ORDERS:
            out.append(f"Unknown order \"{self.order}\".")
        if not (isinstance(self.group_size, int) and not isinstance(self.group_size, bool) and self.group_size >= 1):
            out.append("A group must hold at least 1 clip.")
        if self.on_fail not in ON_FAIL:
            out.append(f"Unknown failure policy \"{self.on_fail}\".")
        if not (isinstance(self.final_crf, int) and not isinstance(self.final_crf, bool) and 1 <= self.final_crf <= 51):
            out.append("The finished video's CRF must be between 1 and 51.")
        if not (GAMMA_RANGE[0] <= float(self.gamma) <= GAMMA_RANGE[1]):
            out.append(f"Gamma: from {GAMMA_RANGE[0]:g} to {GAMMA_RANGE[1]:g}.")
        if not (isinstance(self.trial_scenes, int) and 1 <= self.trial_scenes <= TRIAL_MAX):
            out.append(f"Test scenes: from 1 to {TRIAL_MAX}.")
        span: List[Optional[float]] = []
        for label, text in (("Start", self.start_time), ("End", self.end_time)):
            try:
                span.append(_open_time(text))
            except ValueError as e:
                out.append(f"{label} time: {e}")
                span.append(None)
        if span[0] is not None and span[1] is not None and span[1] <= span[0]:
            out.append("The end time must come after the start time.")
        return out

    def time_range(self) -> Tuple[Optional[float], Optional[float]]:
        """(start, end) in seconds, None for an open end (or one that won't parse: problems() says so)."""
        def one(text: str) -> Optional[float]:
            try:
                return _open_time(text)
            except ValueError:
                return None
        return one(self.start_time), one(self.end_time)

    def credits_known(self) -> bool:
        """The end credits were looked for in this movie (found or not)."""
        def key(p: str) -> str:
            return os.path.normcase(os.path.normpath(p)) if p else ""
        return bool(self.source) and key(self.credits_for) == key(self.source)

    def credit_spans(self) -> List[Tuple[float, float]]:
        """The end credits this run leaves in 2D, [(start s, end s)]; [] when it doesn't, or none were found."""
        if not self.credits_2d or not self.credits_for or not self.credits_known():
            return []
        from studio.autoconvert import credits
        return credits.unpack(self.credits_found)

    def converted_share(self, duration: float) -> float:
        """How much of the part to convert is left once the credits are out, 0..1."""
        spans = self.credit_spans()
        a, b = self.time_range()
        lo, hi = max(0.0, a or 0.0), min(duration, b if b is not None else duration)
        if not spans or hi <= lo:
            return 1.0
        from studio.autoconvert import credits
        return max(0.0, 1.0 - credits.covered(spans, lo, hi) / (hi - lo))

    def resolved(self, card_gb: Optional[float] = None) -> "Options":
        """These options as a run uses them: Quality's sizes filled in wherever no size was set by hand
        (the main shape's dc_resolution / inpaint_resolution, each other shape's entry). Unchanged with
        Quality "" or before the movie's shapes are known. `card_gb`: a small card's DepthCrafter sizes
        (dc_auto.py; user, 2026-12-28)."""
        if self.quality not in INPAINT_BANDS or not self.movie_shapes:
            return self
        from studio.autoconvert import dc_auto
        from studio.resolution_presets import nearest_height, ratio_value
        out = Options.from_dict(self.to_dict())

        def dc(shape: str) -> str:
            ratio = ratio_value(shape) or 16 / 9
            if dc_auto.small(card_gb):
                return "%dx%d" % dc_auto.size_for(ratio)
            return f"{DC_WIDTH}x{nearest_height(DC_WIDTH, ratio, 64)}"

        def inpaint(shape: str) -> str:
            ratio = ratio_value(shape) or 16 / 9
            w, h = inpaint_size(ratio, inpaint_band(self.quality, ratio, self.v2))
            return f"{w}x{h}"

        main, others = self.movie_shapes[0], self.movie_shapes[1:]
        if not out.dc_resolution:
            out.dc_resolution = dc(main)
        if not out.inpaint_resolution:
            out.inpaint_resolution = inpaint(main)
        for shape in others:
            out.dc_shape_sizes.setdefault(shape, dc(shape))
            out.inpaint_shape_sizes.setdefault(shape, inpaint(shape))
        return out

    @property
    def v2(self) -> bool:
        """Inpainting V2 inpaints this run."""
        return self.inpaint_engine == "v2"

    def fixed_gamma(self) -> Optional[float]:
        """Every scene's gamma when Auto gamma doesn't set it, None when it does."""
        return None if self.gamma_curve() is not None else float(self.gamma)

    def gamma_curve(self) -> Optional[Tuple[float, float, float]]:
        """(far, typical, close) for Auto 3D's gamma, None when it's off or Auto 3D is."""
        if not self.auto_gamma or self.strength_mode != "auto":
            return None
        return float(self.gamma_min), float(self.gamma_mid), float(self.gamma_max)

    def final_encoding(self) -> Dict[str, str]:
        """Merge All's encoding keys for the finished video (merge_all.options_from's names). DNxHR: a .mov,
        the profile left as Merge All has it."""
        if self.dnxhr:
            return {"codec": "DNxHR", "container": "MOV", "audio_codec": self.final_audio}
        return {"codec": self.final_codec, "container": self.final_container, "bit_depth": self.final_bit_depth,
                "quality": self.final_preset, "crf": str(self.final_crf), "encoder": self.final_encoder,
                "audio_codec": self.final_audio}

    def shape_sizes(self, which: str, step: int) -> Any:
        """For a stage's start: (main shape, {other shape: (w, h)}) when the movie has more than one shape,
        else None (one shape: the page's size, or the run's, covers every clip). `which` is "dc" or
        "inpaint". A size that won't parse is left out (the checklist says so before a start)."""
        if len(self.movie_shapes) < 2:
            return None
        given = self.dc_shape_sizes if which == "dc" else self.inpaint_shape_sizes
        sizes: Dict[str, Tuple[int, int]] = {}
        for shape in self.movie_shapes[1:]:
            try:
                wh = parse_resolution(given.get(shape, ""), step=step)
            except ValueError:
                wh = None
            if wh is not None:
                sizes[shape] = wh
        return self.movie_shapes[0], sizes


@dataclass(frozen=True)
class Step:
    """One stage run over some clips. `clips` is empty for scenecut and final;
    `group` is the 1-based group number in the "groups" order, else 0."""

    index: int
    stage: str
    clips: Tuple[str, ...] = field(default_factory=tuple)
    group: int = 0


def groups(clips: Sequence[str], size: int) -> List[List[str]]:
    """`clips` cut into runs of `size` (the last one may be shorter), order kept."""
    size = max(1, int(size))
    clips = list(clips)
    return [clips[i:i + size] for i in range(0, len(clips), size)]


def steps(options: Options, clips: Sequence[str]) -> List[Step]:
    """The run's steps in order. With no clips yet (Scene Cut hasn't run) only
    the scenecut step: the journal plans the rest once the clips are known."""
    clips = tuple(clips)
    out: List[Step] = [Step(0, "scenecut")]
    if not clips:
        return out
    if options.trial:
        # a test run: its few scenes through every step, nothing joined
        for stage in CLIP_STAGES:
            out.append(Step(len(out), stage, clips, 0))
        return out
    if options.order == "groups":
        for number, group in enumerate(groups(clips, options.group_size), start=1):
            for stage in CLIP_STAGES:
                out.append(Step(len(out), stage, tuple(group), number))
    else:
        for stage in CLIP_STAGES:
            out.append(Step(len(out), stage, clips, 0))
    out.append(Step(len(out), "final"))
    return out
