"""controller.py -- Merging as QML sees it.

The batch is v1's own: ``MergingEngine`` in the generated engine.py carries
``run_batch_process`` and everything it calls (mask / blend / shadow, Frame
Break, the L/R split, the grain auto-match, the finished-folder cleanup
thread), plus v1's ``start_processing`` / ``processing_done`` /
``restore_finished_files``. This file is the glue
v1's Tk loop and shell were:

* settings in a QQmlPropertyMap under v1's config keys, handed to the engine
  as the dict its ``*_var`` stand-ins read;
* the engine imports torch, so the first Start loads it on a thread;
* v1's ``process_single_file`` is not ported: nothing in v1 calls it (the
  Inpainted row's Select File does that job -- the batch takes a file);
* v1 marshals UI work with ``after`` / ``_post_ui``; here those post to the
  UI thread (``_sigPost`` -> QTimer), and its display vars (progress, clip
  info, status) arrive through ``hooks.var``;
* v1's messagebox calls become prompts in the page;
* the preview (phase 3) is v1's too, generated -- see preview.py. Start
  gives its readers and GPU memory back before the batch (v1 does the same
  in start_processing) and reloads it afterwards.
"""

from __future__ import annotations

import json
import logging
import os
import re
from studio import chapter_paths, project_memory
import threading
from typing import Any, Dict

from PySide6.QtCore import Property, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtQml import QQmlPropertyMap

from ... import settings_store
from ...legacy import REPO
from . import settings as S
from .preview import MergingPreview

from ...batch_eta import keep_pace, load_pace

logger = logging.getLogger("merging.v2")

HELP_FILE = REPO / "dependency" / "merge_help.json"

#: String settings that must parse as numbers (v1 found out at Start, with a
#: dialog); a box refuses a bad value when you leave it.
def _positive_int(text: str) -> int:
    """A chunk of 0 frames crashed the merge; a negative one wrote an empty
    clip (audit 2026-09-28, minor)."""
    n = int(text)
    if n < 1:
        raise ValueError(f"{n} is below 1")
    return n


_NUMERIC = {"batch_chunk_size": _positive_int, "output_crf": int, "grain_seed": float, "mergeall_crf": int}

#: v1 MergingGUI.__init__ help fallbacks (setdefault: a JSON entry wins).
_HELP_FALLBACKS = {
    "preview_brightness": (
        "View-only exposure lift for judging dark scenes on screen. 1.00 = unchanged. Multiplies the "
        "finished PREVIEW image right before it's shown — it does not touch the blend, grain, color "
        "grade, or anything written to the export; the actual merged output is completely unaffected."),
    "current_video_count": (
        "How many clips are loaded in the current list, and which one is showing (e.g. 3 / 12). "
        "Use Load/Refresh List to rebuild it."),
    # Merge All to One Video (user, 2026-10-11)
    "merge_all": (
        "Puts the whole movie back together: every chapter's merged scenes, in chapter and scene order, as one "
        "video (the layout, codec and soundtrack are in Settings > Encoding Options > Merge All). It first checks "
        "that every scene Scene Cut made has a merged output; any that don't are listed, to send on to the stage "
        "each still needs, to play, or to merge anyway with black in their place. For a TV show: the episode "
        "Merging is on. With no project open: the merged clips in the Output Folder, in scene-number order."),
    "mergeall_layout": (
        "The movie is joined in Merging's Output Format: Full SBS, Cross-eye, Double SBS, Half SBS, an anaglyph or "
        "the right eye alone, and Split L/R Output as a whole-movie file for each eye. Change it there."),
    "mergeall_codec": "H.265 / H.264 use the Encoder, Quality Preset and CRF below; DNxHR uses its profile.",
    "mergeall_crf": "Quality for H.265 / H.264: lower is better and bigger. 18 is near-transparent.",
    "mergeall_audio_file": (
        "The movie file whose soundtrack goes in, all its audio tracks (e.g. the original Blu-ray rip). It lines "
        "up when every scene is there -- a missing scene merged anyway is black for its own length, so it still "
        "does. Empty: no audio."),
    "mergeall_audio_codec": "Copy keeps the tracks as they are (TrueHD / Atmos too: use MKV). AAC re-encodes at 320 kbps.",
    "mergeall_container": "MKV holds every codec and audio track. DNxHR goes in MOV when MP4 is picked.",
    "mergeall_output_folder": "Where the movie is written. Empty: the project's folder (for a show, the episode's).",
    # Fill Edges: opens Extra > Edge Fill on this stage's folders (user, 2026-10-14)
    "fill_edges": (
        "Opens Extra > Edge Fill on the Output and Mask folders: the merged clips as a grid of stills, the strip "
        "a deep 3D shift leaves at the frame's edge measured on each, and ROSE to refill it."),
}

#: The encoding fields a preset owns (v1 _current_encoding_config): CRF is not one.
ENCODING_KEYS = ("codec", "encoding_encoder", "encoding_quality", "encoding_tune", "bit_depth", "pix_fmt",
                 "color_tags", "nvenc_lookahead_enabled", "nvenc_lookahead", "nvenc_spatial_aq",
                 "nvenc_temporal_aq", "nvenc_aq_strength", "dnxhr_fullres_split", "dnxhr_profile")


def _load_help() -> Dict[str, str]:
    texts: Dict[str, str] = {}
    try:
        with open(HELP_FILE, "r", encoding="utf-8") as f:
            for key, value in json.load(f).items():
                if isinstance(value, str):
                    texts[key] = value
                elif isinstance(value, dict) and "text" in value:
                    texts[key] = value["text"]
    except Exception:
        logger.warning("Could not load %s; tooltips will be limited.", HELP_FILE, exc_info=True)
    for key, text in _HELP_FALLBACKS.items():
        texts.setdefault(key, text)
    texts["output_format"] = (texts.get("output_format", "").rstrip() + "\n\n" if texts.get("output_format") else "") + (
        S.SPLIT_LR_FORMAT + ": merges a Full SBS (Left-Right) video, splits it into separate left (_L) and "
        "right (_R) eye files, then moves the SBS to the Recycle Bin, so only the two eye files are left -- "
        "the same as Full SBS with Split L/R and Delete SBS Videos ticked. If either eye fails to split, the "
        "SBS is kept.")
    return texts


#: v1's Preview Source list (create_widgets set_source_values) and
#: VideoPreviewer's PERCENTAGE_VALUES.
PREVIEW_SOURCES = ["Blended Image", "Original (Left Eye)", "Warped (Right BG)", "Inpainted Right Eye",
                   "Processed Mask", "Anaglyph 3D", "Dubois Anaglyph", "Optimized Anaglyph", "Side-by-Side",
                   "Wigglegram", "Depth Map", "Mesh Warp"]
PREVIEW_SIZES = [f"{p}%" for p in (250, 240, 230, 220, 210, 200, 190, 180, 170, 160, 150, 145, 140, 135, 130,
                                    125, 120, 115, 110, 105, 100, 95, 90, 85, 80, 75, 70, 65, 60, 55, 50, 25)]


def _choices() -> Dict[str, list]:
    out: Dict[str, list] = {"output_format": list(S.OUTPUT_FORMATS), "preview_source": list(PREVIEW_SOURCES),
                            "preview_size": list(PREVIEW_SIZES)}
    try:
        from core.common import encoding_utils as eu
        out.update({"codec": list(eu.CODEC_OPTIONS), "encoding_encoder": list(eu.ENCODER_OPTIONS),
                    "encoding_quality": list(eu.QUALITY_PRESETS), "encoding_tune": list(eu.CPU_TUNE_OPTIONS),
                    "bit_depth": list(eu.BIT_DEPTH_OPTIONS), "pix_fmt": list(eu.PIX_FMT_OPTIONS),
                    "dnxhr_profile": list(eu.DNXHR_PROFILE_OPTIONS),
                    "output_container": list(eu.OUTPUT_CONTAINERS)})
        # Encoding Settings' Color Tags: never listed here, so Merging's dropdown was empty (2026-11-09)
        out["color_tags"] = ["Off", "Auto", "BT.709 L", "BT.709 F", "BT.2020 PQ", "BT.2020 HLG"]
    except Exception:
        logger.debug("encoding lists unavailable", exc_info=True)
    from studio import merge_all
    out.update({"mergeall_layout": list(merge_all.LAYOUTS), "mergeall_layout_of": dict(merge_all.LAYOUT_OF), "mergeall_codec": list(merge_all.CODECS),
                "mergeall_container": list(merge_all.CONTAINERS), "mergeall_audio_codec": list(merge_all.AUDIO_CODECS)})
    if "encoding_tune" in out and "Auto" not in out["encoding_tune"]:
        out["encoding_tune"] = ["Auto"] + out["encoding_tune"]
    return out


class _EngineHooks:
    """What the generated engine calls. var / message / post may come from
    the worker; everything else runs on the UI thread."""

    def __init__(self, ctl: "MergingController"):
        self.ctl = ctl

    def var(self, key, value):
        self.ctl._sigVar.emit(str(key), value)

    def message(self, kind, title, text):
        self.ctl._sigMessage.emit(str(kind), str(title), str(text))

    def wait_gpu(self):
        """The batch thread, before it loads anything (audit #14)."""
        from studio.gpu_jobs import wait_for_gpu
        wait_for_gpu(self.ctl)

    def toast(self, kind, title, text):
        """How a batch ended (outcome.verdict), from processing_done."""
        self.ctl._sigToast.emit(str(kind), str(title), str(text))

    def post(self, delay_ms, fn):
        self.ctl._sigPost.emit(int(delay_ms), fn)

    def running(self, on):
        self.ctl._engine_running(bool(on))

    def claim(self):
        jobs = getattr(self.ctl, "jobs", None)       # v1 _claim_job -> the shell's request_job
        return jobs is None or jobs.claim("merging", self.ctl)

    def release(self):
        pass

    def release_preview(self):
        pass                       # Start already had the preview release (release_for_job)

    def ask_missing_originals(self, missing, original_folder):
        """The batch thread: clips with no original. The page asks; Continue starts again."""
        self.ctl._sigMissing.emit(list(missing), str(original_folder))

    def info_from_preview(self):
        self.ctl._clip_from_preview()


class Phase:
    """Merging's run, one state at a time (user, 2026-11-07). It was four flags
    (_busy, _loading, _releasing, _merging_all), and the release step counted as
    idle: Start looked free and did nothing, Stop was ignored and the batch ran,
    and the GPU hand-over saw no job (check_merging_run_state)."""
    IDLE = "idle"
    RELEASING = "releasing"        # Start pressed: the preview lets go of the GPU first
    STARTING = "starting"          # the preview let go: the engine loads (first run) and starts
    RUNNING = "running"            # the batch runs (the engine said so)
    MERGING_ALL = "merging_all"    # Merge All to One Video

    #: where each state may go; anything else is logged
    NEXT = {IDLE: (RELEASING, MERGING_ALL), RELEASING: (STARTING, IDLE),
            STARTING: (RUNNING, IDLE), RUNNING: (IDLE,), MERGING_ALL: (IDLE,)}


class MergingController(QObject):
    stateChanged = Signal()
    infoChanged = Signal()
    #: the clip on screen's put-back (core.removal.putback) changed, or another clip is on screen
    putBackChanged = Signal()
    #: the clip on screen has another sidecar of Mask Processing values (or none), or another clip is on screen
    sidecarChanged = Signal()
    importChanged = Signal()
    chapterChanged = Signal()
    encodingChanged = Signal()
    toast = Signal(str, str, str)
    #: v1's modal dialogs: the page asks.
    message = Signal(str, str, str)
    #: clips with no original (title, message): the page asks; Continue -> continueWithoutOriginals
    missingOriginals = Signal(str, str)
    fieldRejected = Signal(str)

    _sigVar = Signal(str, object)
    _sigMessage = Signal(str, str, str)
    _sigToast = Signal(str, str, str)
    _sigPost = Signal(int, object)
    _sigLoaded = Signal(object)
    _sigMissing = Signal(list, str)

    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self._shell = shell
        self._help = _load_help()
        self._choices = _choices()
        stored = settings_store.load("merging", REPO / "config_merging.mergecfg", S.seed_from_v1)
        self._map = QQmlPropertyMap(self)
        for key, value in S.at_session_start(S.normalise(stored)).items():
            self._map.insert(key, value)
        self._last_good: Dict[str, Any] = self._values()
        self._map.valueChanged.connect(self._on_value_changed)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(600)
        self._save_timer.timeout.connect(self.save)

        self._engine = None
        self._restart = None                  # how the last batch was started (Continue repeats it)
        self._accept_next = frozenset()       # clips to merge without an original, next start only
        self._asked_missing = []
        self._stop_after = threading.Event()    # Stop After Clip
        self._engine_values: Dict[str, Any] = {}
        self._module = None
        self._loading = False             # engine.py's import in flight
        self._then = []                   # what runs once the engine has loaded, in order
        self._phase = Phase.IDLE
        self._run = 0                     # which Start the phase belongs to (a stopped one's callbacks drop)
        # v1's display vars
        self._disp = {"status_label": "Ready.", "progress": 0.0, "progress_maximum": 1,
                      "processing_clip_count": "—", "current_filename": "No video loaded",
                      "current_resolution": "N/A", "current_total_frames": "N/A",
                      "current_flip_status": "N/A", "border_info": "Borders: N/A"}
        # the whole batch's ETA, when it has more than one clip (user, 2026-12-12; studio/batch_eta.py):
        # fed from the engine's own vars while a Start's batch runs (not Merge All's)
        from studio.batch_eta import BatchEta
        self._eta = BatchEta(by_clip=True)
        self._eta_on = False
        self._eta_job = ""                # the settings its pace is kept under, once its size is known
        self._batch_eta = -1.0

        self._chapters: list = []
        self._chapter_num = -1
        self._chapter_expected: Dict[str, str] = {}
        self._chapter_applying = False
        self._import_desc = ""
        self._import_v2_desc = ""
        # Merge All to One Video (user, 2026-10-11): the last scan, the run
        self._merge_info = None
        self._merge_build = None
        self._merge_stop = threading.Event()
        self._merge_shown = 0.0

        # The preview (phase 3): v1's own, generated -- see preview.py.
        self._applying_preview = False
        self._preview_info: Dict[str, Any] = {}
        self.preview = MergingPreview(self._values, self)
        from studio import marker_mode
        marker_mode.attach(self, "merging", self.preview.queue)      # Resolve marker colours (2026-12-05)
        self.preview.depth_folders_fn = self._depth_map_folders   # its Depth Map view: every Multi-Map folder too
        # Upcoming Jobs keeps the job's clips (and their bars) while it runs
        self.stateChanged.connect(lambda: self.preview.queue.hold(self._busy))
        self.preview.settingsWritten.connect(self._take_preview_writes)
        self.preview.infoWritten.connect(self._take_preview_info)
        # v1's messagebox calls from the preview are modal there: the page's prompt.
        self.preview.toast.connect(self.message)
        self.preview.saveRequested.connect(self.save)
        # Put Back's controls follow the clip on screen (user, 2026-10-15)
        self._pb_key = None
        self._pb_state: Dict[str, Any] = {}
        # the page's fields read and write this, as they do the stage's settings
        self._pb_map = QQmlPropertyMap(self)
        self._pb_filling = False
        for k, v in (("enabled", False), ("mode", "Over"), ("depth", "Original Depth"), ("conv", 0.0), ("grow", 0.0),
                     ("blur", 0.0), ("opacity", 100), ("parallax", 0.0), ("disp", 100.0)):
            self._pb_map.insert(k, v)
        self._pb_map.valueChanged.connect(lambda k, v: None if self._pb_filling else self.setPutBack(k, v))
        self.preview.changed.connect(self._putback_follow)
        # A clip's own settings follow the clip on screen (user, 2026-11-19): Grain Match's fill corrections back
        # to neutral on another clip, Mask Processing from its sidecar -- else the page's own values
        self._fill_clip = self._saved_fill_clip()
        self._page_mask: Dict[str, Any] = {k: self._map.value(k) for k in self.MASK_KEYS}
        self._own_mask: Dict[str, Any] = {}
        self._page_at_show: Dict[str, Any] = dict(self._page_mask)   # the page's, as the clip on screen came
        self._own_clip = ""               # the clip whose sidecar the sliders show (normcase'd path)
        self._own_name = ""
        self._own_loading = False
        self.preview.changed.connect(self._fill_follow)

        q = Qt.ConnectionType.QueuedConnection
        self._sigVar.connect(self._on_var, q)
        self._sigMessage.connect(self.message, q)
        self._sigToast.connect(self.toast, q)
        self._sigPost.connect(self._on_post, q)
        self._sigLoaded.connect(self._on_loaded, q)
        self._sigMissing.connect(self._on_missing_originals, q)
        self._sigMergeScanned.connect(self._on_merge_scanned, q)
        self._sigMergeDone.connect(self._on_merge_done, q)

        shell.projectChanged.connect(self.refreshChapters)
        shell.projectChanged.connect(self.refreshImport)       # the project's own jobs only
        # the folders / chapter this stage last used in each project (user, 2026-10-02)
        from studio import project_memory
        project_memory.attach(self, "merging", shell, [k for _r, k in self._CHAPTER_FIELDS])
        self.refreshChapters()
        self.refreshImport()

    # ---- settings --------------------------------------------------------------------

    settings = Property(QObject, lambda self: self._map, constant=True)
    previewer = Property(QObject, lambda self: self.preview, constant=True)
    choices = Property("QVariantMap", lambda self: self._choices, constant=True)
    help = Property("QVariantMap", lambda self: self._help, constant=True)
    maskSliders = Property("QVariantList", lambda self: [
        {"key": k, "label": lbl, "from": lo, "to": hi, "decimals": d, "step": st,
         "defaultValue": S.RESET_VALUES.get(k, S.DEFAULTS[k])}
        for k, lbl, lo, hi, d, st in S.MASK_SLIDERS], constant=True)

    def _values(self) -> Dict[str, Any]:
        return {k: self._map.value(k) for k in self._map.keys()}

    def _on_value_changed(self, key: str, value: Any) -> None:
        if key in _NUMERIC:
            try:
                _NUMERIC[key](str(value).strip())
            except (TypeError, ValueError):
                self._map.insert(key, self._last_good.get(key, S.DEFAULTS.get(key)))
                self.fieldRejected.emit(key)
                return
        coerced = S.coerce(key, value) if key in S.DEFAULTS else value
        if coerced != value or type(coerced) is not type(value):
            self._map.insert(key, coerced)
        self._last_good[key] = coerced
        if key in ("inpainted_folder", "original_folder", "mask_folder", "output_folder") \
                and not self._chapter_applying:
            self._maybe_leave_chapter()
        if key in ENCODING_KEYS:
            self.encodingChanged.emit()
        if key == "debug_logging_enabled":
            self._apply_debug_logging()
        self._note_page_value(key, coerced)
        self.preview.note_change(key, coerced)
        self._save_timer.start()

    def _set(self, key: str, value: Any) -> None:
        """Programmatic write (not from QML): no valueChanged, so record it here."""
        value = S.coerce(key, value) if key in S.DEFAULTS else value
        self._map.insert(key, value)
        self._last_good[key] = value
        self._note_page_value(key, value)
        if not self._applying_preview:
            self.preview.note_change(key, value)

    def _take_preview_writes(self, writes: Dict[str, Any]) -> None:
        """What the preview's v1 code set (the Preview Source kept valid).
        Applied without sending it back -- the engine already has it."""
        self._applying_preview = True
        try:
            for key, value in writes.items():
                if key in S.DEFAULTS:
                    self._set(key, value)
        finally:
            self._applying_preview = False
        self._save_timer.start()

    def _take_preview_info(self, info: Dict[str, Any]) -> None:
        """v1 _update_info_display / the border scan, for the clip on screen.
        While a batch runs the panel follows the batch instead (v1
        set_live_clip_info), so it is only remembered."""
        self._preview_info.update(info)
        if self._job_on():
            return
        for key, value in info.items():
            if key in self._disp:
                self._disp[key] = value
        self.infoChanged.emit()

    @Slot()
    def save(self) -> None:
        settings_store.save("merging", S.normalise(self._page_values()))

    @Slot("QVariantMap")
    def loadSent(self, plan) -> None:
        """Upcoming Jobs' "Send to Merging" (user, 2026-10-11; studio.send_on): a clip
        the stage before finished, as this stage's input -- one file, so Start runs
        just it -- with the chapter's output folder. The settings are left as they are."""
        if self._busy or self.is_busy():
            self.toast.emit("warning", "Merging is busy", "Wait for its job to finish, then try again.")
            return
        fields = dict(plan.get("fields") or {})
        for key, value in fields.items():
            self._set(key, os.path.normpath(str(value)))
        self._maybe_leave_chapter()           # a single clip isn't a chapter's paths
        self.save()
        out = fields.get("output_folder")
        self.toast.emit("info", "Ready in Merging",
                        f"{plan.get('clip', '')}\nInput: {os.path.basename(str(plan.get('input', '')))}\n"
                        f"Output: {os.path.normpath(out) if out else '(unchanged)'}\n"
                        "Check the settings, then press Start.")

    @Slot()
    def resetDefaults(self) -> None:
        """v1 reset_to_defaults: _apply_settings(APP_DEFAULTS), after the page asked."""
        for key, value in S.RESET_VALUES.items():
            self._set(key, value)
        self._page_mask.update({k: self._map.value(k) for k in self.MASK_KEYS})   # the page's too, a sidecar on screen
        self.save()
        self.encodingChanged.emit()
        logger.info("GUI settings reset to defaults.")

    @Slot()
    def resetMaskParameters(self) -> None:
        """v1 _reset_mask_parameters: the eight Mask Processing sliders."""
        keys = [k for k, *_ in S.MASK_SLIDERS]
        for key in keys:
            self._set(key, S.RESET_VALUES[key])
        self._save_timer.start()
        self._on_var("status_label", f"Mask processing parameters reset to defaults ({len(keys)} values).")

    @Slot(str)
    def loadSettingsFrom(self, path: str) -> None:
        """v1 load_settings_dialog: every key that has a var."""
        try:
            with open(path, "r") as f:
                data = S.from_settings_file(json.load(f))
            for key, value in data.items():
                if key in S.DEFAULTS:
                    self._set(key, value)
            self.save()
            self.encodingChanged.emit()
            logger.info(f"Settings loaded from {path}")
        except Exception as e:
            self.message.emit("error", "Load Error", f"Failed to load settings from {path}:\n{e}")

    @Slot(str)
    def saveSettingsTo(self, path: str) -> None:
        """v1 save_settings_dialog: get_current_settings(), as v1 converts it."""
        try:
            data = S.settings_file_data(S.normalise(self._page_values()))
        except (ValueError, TypeError) as e:
            self.message.emit("error", "Invalid Settings",
                              f"Please check your parameter values. They must be valid numbers.\n\nError: {e}")
            return
        try:
            with open(path, "w") as f:
                json.dump(data, f, indent=4)
            logger.info(f"Settings saved to {path}")
        except Exception as e:
            self.message.emit("error", "Save Error", f"Failed to save settings to {path}:\n{e}")

    def _apply_debug_logging(self) -> None:
        """v1 _toggle_debug_logging / _configure_logging."""
        level = logging.DEBUG if self._map.value("debug_logging_enabled") else logging.INFO
        if self._module is not None:
            try:
                self._module.set_logger_level(self._module.logger, level)
            except Exception:
                self._module.logger.setLevel(level)

    # ---- encoding presets (v1's 8-bit / 10-bit quick-pick) ---------------------------

    @Property(str, notify=encodingChanged)
    def encodingPreset(self) -> str:
        try:
            from core.ui.encoding_settings import detect_encoding_preset
            return detect_encoding_preset({k: self._map.value(k) for k in ENCODING_KEYS})
        except Exception:
            return "Custom"

    @Property("QVariantList", constant=True)
    def presetNames(self):
        try:
            from core.ui.encoding_settings import PRESET_8BIT, PRESET_10BIT
            return [PRESET_8BIT, PRESET_10BIT]
        except Exception:
            return ["8-bit", "10-bit"]

    @Property(str, constant=True)
    def presetTooltip(self) -> str:
        try:
            from core.ui.encoding_settings import preset_tooltip
            return preset_tooltip()             # Splatting's page shows the same (user, 2026-10-25)
        except Exception:
            return ""

    @Slot(str)
    def applyEncodingPreset(self, name: str) -> None:
        """v1 _apply_encoding_preset: every preset field, CRF left alone."""
        try:
            from core.ui.encoding_settings import get_encoding_preset
            preset = get_encoding_preset(name) or {}
        except Exception:
            preset = {}
        if not preset:
            return
        for key in ENCODING_KEYS:
            if key in preset:
                self._set(key, preset[key])
        self._save_timer.start()
        self.encodingChanged.emit()
        self._on_var("status_label", f"Encoding preset applied: {name}")

    # ---- run state -------------------------------------------------------------------

    busy = Property(bool, lambda self: self._phase != Phase.IDLE, notify=stateChanged)
    mergingAll = Property(bool, lambda self: self._phase == Phase.MERGING_ALL, notify=stateChanged)

    @property
    def _busy(self) -> bool:
        """Not idle: a Start on its way in, a batch, or Merge All."""
        return self._phase != Phase.IDLE

    @_busy.setter
    def _busy(self, on: bool) -> None:
        # the checks' fake_busy only: a job that looks like it runs, no side effects
        self._phase = Phase.RUNNING if on else Phase.IDLE

    @property
    def _merging_all(self) -> bool:
        return self._phase == Phase.MERGING_ALL

    def _job_on(self) -> bool:
        """A batch or Merge All is running (not just on its way in)."""
        return self._phase in (Phase.RUNNING, Phase.MERGING_ALL)

    def _go(self, to: str) -> None:
        """The one place the run's state changes. Back to idle, the run's ends are
        tied up here: Stop After Clip cleared, settings saved, the import button
        and the preview back (and the clip list let go, through stateChanged)."""
        was = self._phase
        if to == was:
            return
        if to not in Phase.NEXT[was]:
            logger.warning("Merging: %s -> %s was not expected", was, to)
        logger.debug("Merging: %s -> %s", was, to)
        self._phase = to
        if to == Phase.IDLE:
            self._stop_after.clear()
            self._eta_learn()
            self._eta_on = False
            self.stopAfterClipChanged.emit()
        self.stateChanged.emit()
        self.infoChanged.emit()
        if to == Phase.IDLE:
            self.save()
            self.refreshImport()
            self.preview.restore_after_job()

    def _engine_running(self, on: bool) -> None:
        """The engine's running(on): v1's _set_ui_processing_state."""
        if on:
            self._go(Phase.RUNNING)
        elif self._phase == Phase.RUNNING:
            self._go(Phase.IDLE)

    # ---- Stop After Clip: finish the clip being merged, then end the batch ----------

    stopAfterClipChanged = Signal()
    stopAfterClip = Property(bool, lambda self: self._stop_after.is_set(), notify=stopAfterClipChanged)
    #: the running batch has more than one clip (the button's only use)
    multiClip = Property(bool, lambda self: self._phase == Phase.RUNNING
                         and float(self._disp["progress_maximum"] or 1) > 1, notify=infoChanged)
    #: the whole batch's ETA (user, 2026-12-12): shown while a batch of more than one clip runs;
    #: the seconds left, -1 until the first clip has finished (studio/batch_eta.py)
    batchEtaShown = Property(bool, lambda self: self._phase == Phase.RUNNING and self._eta_on and self._eta.multi,
                             notify=infoChanged)
    batchEta = Property(float, lambda self: self._batch_eta, notify=infoChanged)

    @Slot()
    def toggleStopAfterClip(self) -> None:
        if not self._job_on():
            return
        if self._stop_after.is_set():
            self._stop_after.clear()
            logger.info("Stop After Clip cancelled: the batch carries on.")
        else:
            self._stop_after.set()
            logger.info("Stop After Clip: the batch ends once this clip has finished.")
        self.stopAfterClipChanged.emit()
    loading = Property(bool, lambda self: self._loading, notify=stateChanged)
    status = Property(str, lambda self: str(self._disp["status_label"]), notify=infoChanged)
    progressValue = Property(float, lambda self: float(self._disp["progress"] or 0), notify=infoChanged)
    progressMaximum = Property(float, lambda self: float(self._disp["progress_maximum"] or 1), notify=infoChanged)
    clipCount = Property(str, lambda self: str(self._disp["processing_clip_count"]), notify=infoChanged)
    clipName = Property(str, lambda self: str(self._disp["current_filename"]), notify=infoChanged)
    clipResolution = Property(str, lambda self: str(self._disp["current_resolution"]), notify=infoChanged)
    clipFrames = Property(str, lambda self: str(self._disp["current_total_frames"]), notify=infoChanged)
    clipFlip = Property(str, lambda self: str(self._disp["current_flip_status"]), notify=infoChanged)
    # v1's label reads "Borders: L=..%, R=..%"; the panel's row is already
    # labelled Borders, as v1's is.
    clipBorders = Property(str, lambda self: str(self._disp["border_info"]).replace("Borders: ", "", 1),
                           notify=infoChanged)

    @Slot(str, object)
    def _on_var(self, key: str, value: Any) -> None:
        if key in self._disp:
            self._disp[key] = value
            if self._eta_on:
                self._eta_var(key, value)
            self.infoChanged.emit()

    def _eta_begin(self, only) -> None:
        """A Start's batch: its clips and their frames -- Process Selected's, else Upcoming Jobs'
        whole list; the engine's own count (progress_maximum) settles how many."""
        self._batch_eta = -1.0
        clips = []
        try:
            q = getattr(getattr(self, "preview", None), "queue", None)
            if q is not None:
                clips = q.frames_of(list(only) if only else list(q.clipPaths))
        except Exception:
            logger.debug("No batch ETA for this run", exc_info=True)
        self._eta.begin(clips, total=0)
        self._eta_job = ""
        self._eta_on = True

    _ETA_OWNER = "merging_eta"

    def _eta_key(self, size: str) -> str:
        """What sets a merge's pace: the output's size, its codec and the passes after or before it."""
        v = getattr(self, "_engine_values", None) or {}
        dnxhr = bool(v.get("dnxhr_fullres_split"))                 # Enable DNxHR
        parts = [size] + (["DNxHR", str(v.get("dnxhr_profile", ""))] if dnxhr else [
            str(v.get("codec", "")), str(v.get("encoding_encoder", "")), str(v.get("encoding_quality", ""))])
        parts += [name for key, name in (("split_lr", "split"), ("grain_automatch", "grain match")) if v.get(key)]
        if v.get("split_lr") and v.get("split_lr_copy_left") and not dnxhr:    # DNxHR always encodes it
            parts.append("left copied")
        return "|".join(parts)

    def _eta_prior(self, size: str) -> None:
        """The first clip's size is known: the pace earlier jobs had at it and these settings."""
        if self._eta_job or "x" not in size:
            return
        self._eta_job = self._eta_key(size)
        self._eta.set_prior(load_pace(self._ETA_OWNER, self._eta_job))

    def _eta_learn(self) -> None:
        """The job is over: its pace, for the next one like it."""
        key, self._eta_job = self._eta_job, ""
        if self._eta_on:
            keep_pace(self._ETA_OWNER, key, self._eta.learned())

    def _eta_var(self, key: str, value: Any) -> None:
        """The engine's vars as the batch moves: a clip starts (its name, then its frames), a clip is
        done (progress = clips behind it). The estimate is worked out only then -- never on a timer."""
        try:
            if key == "progress_maximum":
                self._eta.set_total(int(float(value or 0)))
            elif key == "current_filename" and value:
                self._eta.clip(str(value))
            elif key == "current_resolution":
                self._eta_prior(str(value))
            elif key == "current_total_frames":
                self._eta.set_frames(None, int(float(value or 0)))
            elif key == "progress":
                n = int(float(value or 0))
                if n > 0:
                    self._eta.finish()
                    self._eta.set_done(n)
            else:
                return
        except (TypeError, ValueError):
            return
        self._batch_eta = self._eta.eta()

    @Slot(int, object)
    def _on_post(self, delay_ms: int, fn) -> None:
        def run():
            try:
                fn()
            except Exception:
                logger.exception("Queued UI update failed")
        if delay_ms > 0:
            QTimer.singleShot(delay_ms, run)
        else:
            run()

    def _clip_from_preview(self) -> None:
        """v1 _update_info_display at the end of a batch: the previewer's clip.
        The batch had the preview released, so this is "No video loaded"
        until restore_after_job has reloaded it (its info follows)."""
        loaded = self.preview.loaded
        for key, value in (("current_filename", "No video loaded"), ("current_resolution", "N/A"),
                           ("current_total_frames", "N/A"), ("current_flip_status", "N/A")):
            self._disp[key] = self._preview_info.get(key, value) if loaded else value
        self.infoChanged.emit()

    def is_busy(self) -> bool:
        return (self._phase != Phase.IDLE or self._loading
                or bool(self._engine is not None and self._engine.is_busy()))

    # ---- Start / Stop / Single File ------------------------------------------------------

    def _with_engine(self, then) -> None:
        """Run ``then(engine)`` on the UI thread, loading engine.py first if needed."""
        if self._module is not None:
            then(self._ensure_engine())
            return
        self._then.append(then)           # a list: a second ask while it loads used to drop the first
        if self._loading:
            return
        self._loading = True
        self.stateChanged.emit()
        self._on_var("status_label", "Loading the merging engine...")

        def load():
            try:
                from . import engine
                self._sigLoaded.emit(engine)
            except Exception as e:
                logger.exception("Merging engine could not load")
                self._sigLoaded.emit(e)

        threading.Thread(target=load, name="merging-import", daemon=True).start()

    @Slot(object)
    def _on_loaded(self, result) -> None:
        self._loading = False
        self.stateChanged.emit()
        thens, self._then = self._then, []
        if isinstance(result, Exception):
            if self._phase == Phase.STARTING:     # the Start waiting on it ends (the list was left held)
                self._go(Phase.IDLE)
            self._on_var("status_label", "The merging engine could not be loaded.")
            self.message.emit("error", "Merging", f"The merging engine could not be loaded:\n\n"
                                                  f"{type(result).__name__}: {result}")
            return
        self._module = result
        self._apply_debug_logging()
        for then in thens:
            try:
                then(self._ensure_engine())
            except Exception:
                logger.exception("Merging: what waited on the engine failed")

    def _ensure_engine(self):
        if self._engine is None:
            self._engine = self._module.MergingEngine(self._engine_values, _EngineHooks(self))
            self._engine.stop_after_clip = self._stop_after
        # Every *_var the engine reads sees the settings as they are now.
        # (Split L/R Output is handed over as Full SBS + Split L/R + Delete SBS)
        # the page's own Mask Processing: a clip's sidecar values on screen are that clip's, the batch reads them
        self._engine_values.update(S.for_engine(S.normalise(self._page_values())))
        # every Multi-Map folder too: a Multi-Map splat moves the clip's depth sidecar (its Frame Break) into
        # <its map's subfolder>/finished (tester carlobs, 2026-11-24: merged without Frame Break)
        self._engine.depth_sidecar_folders = self._depth_map_folders()
        return self._engine

    def _depth_folders(self) -> list:
        """Where each clip's depth map sidecar is, for its Frame Break (user, 2026-11-03: Splatting saves it
        there and Merging never looked, so goblinbridgeattack00149667 merged without bars): Splatting's
        Depth Maps for Merging's chapter, then Splatting's own Depth Maps folder (and Multi-Map's sidecars/).
        read_clip_sidecar also looks in their finished/."""
        out = []
        if self._chapter_num >= 0:
            try:
                out.append(str((self._shell.stagePaths("splatting", self._chapter_num, "") or {}).get("depth") or ""))
            except Exception:
                logger.debug("No chapter depth folder for Frame Break", exc_info=True)
        splatting = getattr(self, "splatting", None)
        if splatting is not None:
            try:
                from studio.stages.splatting import settings as SS
                v = splatting._values()
                out += [SS.effective_depth_folder(v), SS.sidecar_folder(v, create=False)]
            except Exception:
                logger.debug("No Splatting depth folder for Frame Break", exc_info=True)
        return [f for f in dict.fromkeys(out) if f]

    def _depth_map_folders(self) -> list:
        """Where the Depth Map preview looks for a clip's <clip>_depth map, and the job for its depth sidecar (its
        Frame Break): _depth_folders, then -- with Multi-Map
        -- the Depth Maps folder itself and every map subfolder (tester carlobs, 2026-11-24: it looked only in the
        subfolder Splatting has picked now, so a clip splatted from another map -- or the newest, in the folder
        itself -- showed none)."""
        out = self._depth_folders()
        splatting = getattr(self, "splatting", None)
        if splatting is not None:
            try:
                from studio.stages.splatting import settings as SS
                v = splatting._values()
                if v.get("multi_map"):
                    base = str(v.get("input_depth_maps") or "")
                    if base and os.path.isfile(base):
                        base = os.path.dirname(base)
                    if os.path.isdir(base):
                        out += [base] + [os.path.join(base, d) for d in os.listdir(base)
                                         if d.lower() not in ("sidecars", "finished", "edit_history")
                                         and os.path.isdir(os.path.join(base, d))]
            except Exception:
                logger.debug("No Multi-Map folders for the Depth Map preview", exc_info=True)
        return [f for f in dict.fromkeys(out) if f]

    @Slot()
    def start(self, only=None, test: bool = False) -> None:
        if self.is_busy() or project_memory.refuse_start(self):
            return
        if only is None and not test:
            from studio import marker_run
            if marker_run.intercept(self, None, lambda p: self.start(p)):      # a marker colour: chapter by chapter (2026-12-05)
                return
        self.save()
        from studio.clip_queue import move_pending
        if move_pending(getattr(getattr(self, "preview", None), "queue", None), self.toast):
            return
        only_keys = {os.path.normcase(os.path.abspath(p)) for p in only} if only else None
        self._restart = lambda: self.start(only, test)
        accept, self._accept_next = self._accept_next, frozenset()

        def run(eng):
            eng.only_clips = only_keys          # Process Selected, or None: every clip
            self._eta_begin(only)
            eng.accept_missing_originals = accept
            if test:
                # a Test Render: into <Output Folder>/Test Renders, nothing moved to finished/
                # (Resume's move); the next start takes the page's values again (_ensure_engine)
                from studio import test_renders
                self._engine_values["output_folder"] = test_renders.folder(self._engine_values["output_folder"])
                self._engine_values["resume"] = False
                logger.info("Test render into %s", self._engine_values["output_folder"])
            eng.start_processing()
        self._begin(run)

    def _begin(self, run) -> None:
        """Start's way in. v1 start_processing clears the preview's resources
        first; here that happens on the preview's own thread (RELEASING), then
        the engine loads if it hasn't and `run(eng)` starts it (STARTING); the
        engine's own running(True) makes it RUNNING. A start the engine refuses
        (v1's validation, or another stage runs) comes back to IDLE, and so does
        Stop on the way in -- this Start's callbacks then do nothing. The clip
        list is held from RELEASING on, not from the run's start: while the
        preview let go, Move to Finished could take clips the batch was about to
        read (bug sweep 2026-10-14c)."""
        self._run += 1
        me = self._run
        self._go(Phase.RELEASING)

        def released():
            if self._run != me or self._phase != Phase.RELEASING:
                return                            # stopped while the preview let go
            self._go(Phase.STARTING)
            self._with_engine(started)

        def started(eng):
            if self._run != me or self._phase != Phase.STARTING:
                return                            # stopped while the engine loaded
            try:
                run(eng)
            finally:
                if self._phase == Phase.STARTING:     # refused: nothing runs
                    self._go(Phase.IDLE)
        self.preview.release_for_job(released)

    @Slot()
    def startSelected(self) -> None:
        """Process Selected (user, 2026-09-30): the batch, on the clips ticked
        in Upcoming Jobs only."""
        if self.is_busy():
            return
        # Show Finished's ticked rows too: back out of finished/ first (user, 2026-11-25; clip_queue.bring_back)
        picked = self.preview.queue.checked_paths(finished_too=True)
        if not picked:
            self.toast.emit("warning", "Process Selected", "Tick the clips to process in Upcoming Jobs first.")
            return
        from studio.clip_queue import bring_back
        picked = bring_back(self.preview.queue, picked, self.toast)
        if not picked:
            return
        from studio import marker_run
        if marker_run.intercept(self, picked, lambda p: self.start(p)):      # a marker colour: chapter by chapter (2026-12-05)
            return
        logger.info("Process Selected: %d clip(s).", len(picked))
        self.start(picked)

    @Slot(str)
    def startClip(self, path: str) -> None:
        """Upcoming Jobs' "Merge This Clip Now" (user, 2026-10-10): the batch,
        on that one clip -- Process Selected with just it."""
        from studio import marker_run          # on a marker colour: with its chapter's folders (2026-12-07)
        if marker_run.route_clip(self, path, lambda p: self.startClip(p[0])):
            return
        if path and not self.is_busy():
            from studio.clip_queue import bring_back           # a Show Finished row: out of finished/ first
            back = bring_back(self.preview.queue, [path], self.toast)
            if back:
                logger.info("Merge This Clip Now: %s", os.path.basename(back[0]))
                self.start(back)

    @Slot(str)
    def testClip(self, path: str) -> None:
        """Upcoming Jobs' "Test Render" (user, 2026-10-15; studio.test_renders): Merge This Clip Now
        into <Output Folder>/Test Renders, nothing moved to finished/."""
        from studio import marker_run          # on a marker colour: with its chapter's folders (2026-12-07)
        if marker_run.route_clip(self, path, lambda p: self.testClip(p[0]), test=True):
            return
        if path:
            logger.info("Test render: %s", os.path.basename(path))
            self.start([path], test=True)

    @Slot()
    def processCurrentClip(self) -> None:
        """v1 process_current_clip: the batch, on the clip the preview shows.
        The preview's clip list is handed to the engine as it stood (it lives
        on the preview's thread), then the preview lets go, then v1 runs."""
        if self.is_busy():
            return
        self.save()
        entries, index = self.preview.current_entries()
        self._restart = self.processCurrentClip
        accept, self._accept_next = self._accept_next, frozenset()

        def run(eng):
            eng.previewer = self._module._Previewed(entries, index)
            eng.accept_missing_originals = accept
            eng.process_current_clip()
        self._begin(run)

    @Slot()
    def stop(self) -> None:
        from studio import marker_run
        marker_run.cancel(self)                 # a marker colour's chain ends here (2026-12-05)
        if self._phase in (Phase.RELEASING, Phase.STARTING):
            # on its way in: nothing has started, so nothing runs (Stop was ignored here, and the
            # batch ran once the preview had let go)
            logger.info("Merging: stopped before the batch started (%s).", self._phase)
            self._go(Phase.IDLE)
            self._on_var("status_label", "Stopped before the batch started.")
            return
        if self._merging_all:                 # Merge All: the movie being written is discarded
            self._merge_stop.set()
            build = self._merge_build
            if build is not None:
                build.stop()
            return
        if self._engine is not None:
            self._engine.stop_processing()

    # ---- no original for some clips (user, 2026-10-09: ask, don't refuse) ---------
    @Slot(list, str)
    def _on_missing_originals(self, missing, original_folder) -> None:
        from core.common.merge_preflight import question
        self._asked_missing = list(missing)
        self.preview.restore_after_job()
        self.missingOriginals.emit("No original for some clips", question(missing, original_folder))

    @Slot()
    def continueWithoutOriginals(self) -> None:
        """Continue: the same start again, those clips merged as the right eye only."""
        if self.is_busy() or not self._asked_missing or self._restart is None:
            return
        logger.info("Continuing without originals for: %s", ", ".join(self._asked_missing))
        self._accept_next, self._asked_missing = frozenset(self._asked_missing), []
        self._restart()

    @Slot()
    def cancelWithoutOriginals(self) -> None:
        from studio import marker_run
        marker_run.cancel(self)                 # a marker colour's chain ends here (2026-12-05)
        self._asked_missing = []
        self._on_var("status_label", "Cancelled: fix the Original folder and start again.")

    # ---- File actions --------------------------------------------------------------------

    @Slot()
    def restoreFinished(self) -> None:
        """v1 restore_finished_files, after the page asked v1's question."""
        def go(eng):
            from . import engine as E
            E.messagebox.answer = True
            try:
                eng.restore_finished_files()
            finally:
                E.messagebox.answer = False
            # v1 then reloads its previewer's list (load_video_list), which
            # now has the restored clips in it.
            self.preview.load()
        self._with_engine(go)

    @Property(str, constant=True)
    def aboutText(self) -> str:
        """Help > About for Merging (v1's show_about_dialog read the Prototype's GUI_VERSION; it doesn't ship)."""
        return ("Merging -- StereoCrafter Studio\n\n"
                "Blends each inpainted right eye with its full-resolution source clip to make the finished "
                "stereo video, with mask processing, colour matching and film grain.")

    @Slot()
    def openOutputFolder(self) -> None:
        err = self._shell.openFolder(self._map.value("output_folder"))
        if err:
            self.message.emit("warning", "Open Output Folder", err)

    # ---- Merge All to One Video (user, 2026-10-11; studio/merge_all.py) -----------------

    mergeAllScanned = Signal("QVariantMap")
    _sigMergeScanned = Signal(object)
    _sigMergeDone = Signal(object)

    def _merge_base(self) -> str:
        """The project's folder, or for a show the episode of Merging's chapter."""
        fn = getattr(self._shell, "chapterBase", None)
        return fn(self._chapter_num) if fn is not None else ""

    @Slot()
    def mergeAllScan(self) -> None:
        """The button: every scene looked up on a thread; mergeAllScanned brings
        what was found ({"error"} when it can't be looked through)."""
        if self._busy or self.is_busy():
            self.toast.emit("warning", "Merging is busy", "Wait for its job to finish, then try again.")
            return
        base = self._merge_base()
        # no project (a tester, 2026-11-03): the merged clips in the Output folder
        plain = "" if base or self._shell.projectFolder else os.path.abspath(str(self._values().get("output_folder") or ""))
        if not base and not plain:
            self.mergeAllScanned.emit({"error": "Which episode? Pick one of its chapters in Merging's chapter "
                                                "list first: Merge All puts that episode together."})
            return
        from studio import merge_all
        opts = merge_all.options_from(self._values())

        def run():
            try:
                info = merge_all.scan(base) if base else merge_all.scan_folder(plain)
                if "error" not in info:
                    info["outputs"] = [p.replace("\\", "/") for p in merge_all.output_paths(info, opts)]
                    info["layout"] = opts["layout"]
                    info["audio"] = opts["audio_file"]
            except Exception as e:
                logger.exception("Merge All: could not look through %s", base)
                info = {"error": f"Could not look through the project:\n\n{e}"}
            self._sigMergeScanned.emit(info)
        threading.Thread(target=run, name="merge-all-scan", daemon=True).start()

    @Slot(object)
    def _on_merge_scanned(self, info) -> None:
        self._merge_info = info if "error" not in info else None
        self.mergeAllScanned.emit(info)

    @Slot(int, result="QVariantMap")
    def mergeAllSendPlan(self, index: int) -> dict:
        """What loads the scan's missing scene `index` into the stage it still needs."""
        from studio import merge_all
        missing = (self._merge_info or {}).get("missing") or []
        if not 0 <= index < len(missing):
            return {"error": "That scene isn't in the list any more: run Merge All again."}
        return merge_all.send_plan(missing[index])

    @Slot(bool)
    def mergeAllStart(self, override: bool) -> None:
        """Merge the last scan's scenes into the movie; `override`: a missing scene
        is black for its own length."""
        info = self._merge_info
        if info is None or self._busy or self.is_busy():
            return
        if info.get("missing") and not override:
            return
        jobs = getattr(self, "jobs", None)
        if jobs is not None and not jobs.claim("merging", self):
            return
        from studio import merge_all
        opts = merge_all.options_from(self._values())
        self._merge_stop.clear()
        self._disp.update({"status_label": "Merge All: checking the clips...", "progress": 0.0,
                           "progress_maximum": 1, "processing_clip_count": f"{info['total']} scenes",
                           "current_filename": os.path.basename(info["outputs"][0]) if info.get("outputs") else ""})
        self._go(Phase.MERGING_ALL)

        def status(text):
            self._sigVar.emit("status_label", "Merge All: " + text)

        def progress(done, total):
            import time
            now = time.monotonic()
            if done < total and now - self._merge_shown < 0.5:        # twice a second: no redraw storm
                return
            self._merge_shown = now
            self._sigVar.emit("progress_maximum", max(1, int(total)))
            self._sigVar.emit("progress", float(done))

        def run():
            try:
                from studio.gpu_jobs import wait_for_gpu
                wait_for_gpu(self)
                paths = [f for sc in info["scenes"] for f in sc["files"]]
                if override:
                    paths += [sc["source"] for sc in info["scenes"] if not sc["kind"]]
                probes = merge_all.probe_all(
                    paths, progress=lambda d, t: status(f"checking the clips {d} / {t}...") if d % 25 == 0 or d == t else None,
                    stop=self._merge_stop)
                if self._merge_stop.is_set():
                    result = {"stopped": True}
                else:
                    plan = merge_all.plan_build(info, probes, override)
                    if "error" in plan:
                        result = plan
                    else:
                        build = merge_all.Build(info, plan, opts, status=status, progress=progress)
                        self._merge_build = build
                        if self._merge_stop.is_set():
                            build.stop()
                        logger.info("Merge All: %d scenes, %d frames, %d black, the %s way, into %s",
                                    len(plan["pieces"]), plan["frames"], plan["black"], plan["way"],
                                    ", ".join(merge_all.output_paths(info, opts)))
                        result = build.run()
            except Exception as e:
                logger.exception("Merge All failed")
                result = {"error": str(e)}
            self._sigMergeDone.emit(result)
        self._merge_thread = threading.Thread(target=run, name="merge-all", daemon=True)
        self._merge_thread.start()

    @Slot(object)
    def _on_merge_done(self, result) -> None:
        self._merge_build = None
        if result.get("stopped"):
            self._disp["status_label"] = "Merge All stopped; nothing was written."
            self.toast.emit("info", "Merge All stopped", "The unfinished movie was discarded.")
        elif result.get("error"):
            self._disp["status_label"] = "Merge All failed."
            self.message.emit("error", "Merge All", str(result["error"]))
        else:
            outs = result.get("outputs") or []
            black = int(result.get("black") or 0)
            short = result.get("short") or []
            self._disp.update({"status_label": "Merge All done.", "progress": self._disp.get("progress_maximum") or 1})
            logger.info("Merge All: wrote %s", ", ".join(outs))
            # a scene that decoded short is black-filled to keep the sound in step: said, not only
            # logged (bug sweep 2026-10-14c)
            self.toast.emit("warning" if short else "success", "The movie is merged",
                            "\n".join(os.path.normpath(p) for p in outs)
                            + (f"\n{black} missing scene(s) are black." if black else "")
                            + (f"\nCame up short, the rest black: {', '.join(short)}" if short else ""))
        self._go(Phase.IDLE)

    @Slot()
    def openMergeAllFolder(self) -> None:
        from studio import merge_all
        folder = merge_all.options_from(self._values())["output_folder"] or self._merge_base()
        err = self._shell.openFolder(folder)
        if err:
            self.message.emit("warning", "Open Folder", err)

    @Slot()
    def releaseGpu(self) -> None:
        if self._engine is not None:
            self._engine.release_gpu()

    # -- GPU hand-over (gpu_jobs; v1 MergingGUI.holds_gpu / release_gpu) --
    def holds_gpu(self) -> bool:
        grain = getattr(self.preview, "_grain", None)
        # a preview job still queued or running counts: a load in flight
        # fills the GPU the moment it lands (audit #14)
        return bool((self._engine is not None and self._engine.holds_gpu()) or self.preview.property("loaded")
                    or not self.preview._worker_idle()
                    or (grain is not None and getattr(grain, "_before", None) is not None))

    def release_gpu(self):
        """The engine's cache now; the preview on its worker, behind any
        render in flight -- the Event says when (gpu_jobs.wait_for_releases)."""
        self.releaseGpu()
        done = threading.Event()
        self.preview.release_for_job(done.set)
        return done

    def restore_gpu(self) -> None:
        self.preview.restore_after_job()

    def shutdown(self) -> None:
        self._save_timer.stop()
        self.save()
        if self._merging_all:
            self.stop()
            # waited for, so its own cleanup runs: a quit left the .part and the black-clip
            # folder (GBs) behind (bug sweep 2026-10-14c)
            t = getattr(self, "_merge_thread", None)
            if t is not None and t.is_alive():
                t.join(timeout=15)
        self.preview.shutdown()
        eng = self._engine
        if eng is not None and eng.is_busy():
            logger.info("Stopping merging before exit...")
            eng.stop_event.set()
            for t in (eng.processing_thread, eng.cleanup_thread):
                if t is not None:
                    t.join(timeout=10)

    # ---- Import from Inpainting (v1 _refresh_import_button / _import_from_previous_stage) --

    importDescription = Property(str, lambda self: self._import_desc, notify=importChanged)
    #: Inpainting V2's last job (job_handoff.SIDE_STAGES), for its own button.
    importV2Description = Property(str, lambda self: self._import_v2_desc, notify=importChanged)

    def _import_plan(self, v2: bool = False):
        """With a project open: the chapter an Import fills every folder from (2026-11-12).
        Inpainting V2's only by its own record: its output is its own."""
        from core.ui.job_handoff import get_record, get_source_record
        record = get_record("inpainting_v2") if v2 else get_source_record("merging")
        plan = project_memory.import_plan(self, self._shell, "merging", record, ("inpainted_out",),
                                          () if v2 else ("inpainting",))
        if plan and v2 and not plan["fromRecord"]:
            return None
        if plan:
            plan["record"] = record or {}
        return plan

    @Slot()
    def refreshImport(self) -> None:
        self._import_desc = self._import_v2_desc = ""
        try:
            from core.ui.job_handoff import describe, get_record, get_source_record, in_project
            project = self._shell.projectFolder
            record = get_source_record("merging")
            plan = self._import_plan()
            if plan:
                self._import_desc = plan["description"]
            elif record and record.get("inpainted_out") and in_project(record, project, ("inpainted_out",)):
                self._import_desc = describe(record) or "Inpainting job"
            v2 = get_record("inpainting_v2")
            plan2 = self._import_plan(v2=True)
            if plan2:
                self._import_v2_desc = plan2["description"]
            elif v2 and v2.get("inpainted_out") and in_project(v2, project, ("inpainted_out",)):
                self._import_v2_desc = describe(v2) or "Inpainting V2 job"
        except Exception:
            logger.debug("Could not read the Inpainting handoff", exc_info=True)
        self.importChanged.emit()

    @Slot()
    def importFromInpainting(self) -> None:
        from core.ui.job_handoff import get_source_record
        if not self._import_from_plan(self._import_plan(), "Inpainting"):
            self._import_record(get_source_record("merging") or {}, "Inpainting")

    @Slot()
    def importFromInpaintingV2(self) -> None:
        from core.ui.job_handoff import get_record
        if not self._import_from_plan(self._import_plan(v2=True), "Inpainting V2"):
            self._import_record(get_record("inpainting_v2") or {}, "Inpainting V2")

    def _import_from_plan(self, plan, label: str) -> bool:
        """The whole stage from one chapter of the open project; the record's own
        inpainted folder when it is somewhere else in that chapter (V2's)."""
        if not plan:
            return False
        try:
            filled = project_memory.apply_import(self, plan)
            own = str(plan.get("record", {}).get("inpainted_out") or "")
            if plan["fromRecord"] and own and os.path.isdir(own) \
                    and not chapter_paths.same_place(own, plan["paths"].get("inpainted")):
                self._set("inpainted_folder", own.replace("\\", "/"))
                self._maybe_leave_chapter()
                self._save_timer.start()
            self._on_var("status_label", f"Imported {filled} from {label} ({plan['name']}).")
        except Exception:
            logger.exception("Import from %s failed", label)
        return True

    def _import_record(self, record, label: str) -> None:
        try:
            from core.ui.job_handoff import in_project
            if not in_project(record, self._shell.projectFolder, ("inpainted_out",)):
                return                     # another project's job (the button is hidden then)
            from core.ui.job_handoff import resolve_subfolder
            fwd = lambda p: str(p).replace("\\", "/")  # noqa: E731 - match the Browse dialogs
            filled = []
            # Inside a project (user, 2026-10-02): every folder from the
            # inpainted folder's own chapter, as the chapter list fills them --
            # output too -- whatever else the record carries (it can hold an
            # earlier job's source: core.ui.job_handoff._rebase).
            from core.ui import chapters
            at = chapters.locate_chapter(record.get("inpainted_out") or "")
            if at:
                paths = chapters.stage_paths("merging", *at)
                self._set("inpainted_folder", fwd(record["inpainted_out"]))
                filled.append("inpainted")
                for role, key in (("original", "original_folder"), ("mask", "mask_folder"), ("output", "output_folder")):
                    if paths.get(role):
                        self._set(key, fwd(paths[role]))
                        filled.append(role)
                record = {}
            if record.get("inpainted_out"):
                self._set("inpainted_folder", fwd(record["inpainted_out"]))
                filled.append("inpainted")
            # the inpainted folder lies in no project: an original or mask that lies in
            # one is another project's (2026-11-12) -- left alone
            if record.get("source") and not chapters.locate_chapter(record["source"]):
                self._set("original_folder", fwd(resolve_subfolder(record["source"], "finished")))
                filled.append("original")
            if record.get("hires") and not chapters.locate_chapter(record["hires"]):
                self._set("mask_folder", fwd(resolve_subfolder(record["hires"], "finished")))
                filled.append("mask")
            if filled:
                self._maybe_leave_chapter()
                self._save_timer.start()
                # its own chapter's Output when the inpainted folder lies in one; else flagged
                unsure = not at and project_memory.check_output(self)
                self._on_var("status_label", "Imported " + ", ".join(filled) + f" folders from {label}."
                             + (" Pick its Output folder: the one set is a chapter's, or none." if unsure else ""))
        except Exception:
            logger.exception("Import from %s failed", label)

    # ---- Put Back (user, 2026-10-15; core.removal.putback) ---------------------------------
    # A clip erased in the Depth Map Editor (Erase from Clip) keeps its object to lay back over both
    # eyes. When the clip on screen has one, the page shows its controls: on / off, the depth (the
    # original clip's depth map, or one parallax), Convergence, Grow (+ dilate / - erode), Blur and
    # Opacity -- saved beside the clip, where Merging's render and preview read them.

    # ---- a clip's own settings (user, 2026-11-19) -------------------------------------------------------------
    # Grain Match's fill corrections belong to one clip: "ALWAYS reset it to 0 after a clip is changed". Mask
    # Processing and the shadow dials can belong to one too ("sidecar saving for the merging stage for the mask
    # processing parameters and shadow settings ... a create sidecar / update sidecar button"): Create / Update
    # Sidecar saves the eight dials into the clip's sidecar, where the batch reads them for that clip
    # (engine.resolve_mask_params). The dials show the clip on screen's own values; a clip without them shows the
    # page's own -- which are what config/merging.json and the batch keep, so one clip's values never leak into
    # the next clip, nor into the batch's other clips.

    #: Red Reduce, Brightness and Contrast with nothing done (S.DEFAULTS' values)
    FILL_NEUTRAL = (("fill_red_reduce", 0.0), ("fill_brightness", 0.0), ("fill_contrast", 1.0))
    #: Mask Processing's three dials, the five shadow ones and Fill Sharpen's two (user, 2026-12-03: "make sure they
    #: work with the merging sidecars too so they can change per clip"; engine.MASK_SIDECAR_KEYS reads them back)
    MASK_KEYS = tuple(k for k, *_ in S.MASK_SLIDERS) + ("fill_sharpen", "fill_sharpen_radius")

    @staticmethod
    def _saved_fill_clip() -> str:
        """The clip the fill corrections were last set beside (config/merging_fill.json); "" when none."""
        try:
            return str(settings_store.load("merging_fill").get("clip") or "")
        except Exception:
            return ""

    def _note_page_value(self, key: str, value: Any) -> None:
        """A dial changed: the page's own value, unless the clip on screen has its own for it (then it is an edit of
        the clip's, saved by Update Sidecar) or the sidecar is being loaded onto the dials."""
        page = getattr(self, "_page_mask", None)          # None: before __init__ has made it
        if page is not None and key in self.MASK_KEYS and not self._own_loading and key not in self._own_mask:
            page[key] = value

    def _page_values(self) -> Dict[str, Any]:
        """The settings with the page's own Mask Processing (what is saved, and what the batch gets)."""
        return {**self._values(), **self._page_mask}

    def _sidecar_folders(self) -> list:
        """Where the batch looks for a clip's sidecar first (engine _read_clip_sidecar): the Inpainted and Original
        fields, a file's folder."""
        v = self._values()
        out = []
        for field in (v.get("inpainted_folder"), v.get("original_folder")):
            field = str(field or "")
            if field:
                out.append(os.path.dirname(field) if os.path.isfile(field) else field)
        return out

    def _read_own(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        """The clip's sidecar, as the batch reads it: the keys this page has (Mask Processing, the fill
        corrections) that it sets."""
        from core.common.sidecar_manager import SidecarConfigManager, read_clip_sidecar
        inp, core = str(entry.get("inpainted") or ""), str(entry.get("core_name") or "")
        if not inp or not core:
            return {}
        try:
            data = read_clip_sidecar(SidecarConfigManager(), inp, core, self._sidecar_folders())
        except Exception:
            logger.exception("Merging: %s's sidecar couldn't be read", core)
            return {}
        own = {}
        for k in self.MASK_KEYS + tuple(k for k, _ in self.FILL_NEUTRAL):
            if k in data:
                try:
                    own[k] = S.coerce(k, data[k])
                except (TypeError, ValueError):
                    pass
        return own

    def _fill_follow(self) -> None:
        """The clip on screen's own settings onto the page. Red Reduce, Brightness and Contrast: its sidecar's, else
        back to 0 / 0 / 1 whenever the preview shows ANOTHER clip than the one they were last set beside -- across a
        restart too (user, 2026-11-19: a brightness set on the last clip before closing Studio came back on a new
        clip after reopening). Mask Processing: its sidecar's, else the page's own. Nothing loaded (a batch has the
        preview released) is no change, nor is the same clip loaded again."""
        if not self.preview.loaded:
            return
        entries, index = self.preview.current_entries()
        if not (0 <= index < len(entries)):
            return
        entry = entries[index] or {}
        clip = str(entry.get("inpainted") or "")
        if not clip:
            return
        key = os.path.normcase(os.path.abspath(clip))
        if key == self._own_clip:
            return
        self._own_clip = key
        self._own_name = str(entry.get("core_name") or os.path.splitext(os.path.basename(clip))[0])
        own = self._read_own(entry)
        another = key != self._fill_clip
        if another:
            self._fill_clip = key
            try:
                settings_store.save("merging_fill", {"clip": key})
            except Exception:
                logger.exception("Merging: the clip the fill corrections belong to couldn't be saved")
        wanted = {k: own.get(k, self._page_mask[k]) for k in self.MASK_KEYS}
        for k, neutral in self.FILL_NEUTRAL:
            if k in own:
                wanted[k] = own[k]
            elif another:
                wanted[k] = neutral
        self._own_mask = {k: own[k] for k in self.MASK_KEYS if k in own}
        self._page_at_show = dict(self._page_mask)
        changed = []
        self._own_loading = True
        try:
            for k, v in wanted.items():
                if self._map.value(k) != v:
                    self._set(k, v)
                    changed.append(k)
        finally:
            self._own_loading = False
        self.sidecarChanged.emit()
        if changed:
            self._save_timer.start()
            logger.info("Merging: %s -- %s", os.path.basename(clip),
                        f"its sidecar's {', '.join(sorted(own))}" if own else "the page's settings (no sidecar values)")

    sidecarClip = Property(str, lambda self: self._own_name if self._own_clip else "", notify=sidecarChanged)
    #: the clip on screen's sidecar holds Mask Processing values ("Update Sidecar", else "Create Sidecar")
    sidecarOwn = Property(bool, lambda self: bool(self._own_mask), notify=sidecarChanged)

    def _sidecar_path(self, entry: Dict[str, Any]) -> str:
        """Where Grain Match writes (engine _write_grain_sidecar): an existing sidecar beside the clip's inpaint or
        original, else the one beside the inpaint's file name, else a new <core>.fssidecar beside the inpaint."""
        from core.common.sidecar_manager import find_sidecar_file, find_sidecar_in_folder
        inp, core, orig = (str(entry.get(k) or "") for k in ("inpainted", "core_name", "original"))
        for folder in (os.path.dirname(inp), os.path.dirname(orig) if orig else ""):
            hit = find_sidecar_in_folder(folder, core) if folder else None
            if hit:
                return hit
        return find_sidecar_file(inp) or os.path.join(os.path.dirname(inp), f"{core}.fssidecar")

    @Slot()
    def saveSidecar(self) -> None:
        """Create / Update Sidecar: the eight Mask Processing and shadow dials as they are, saved into the sidecar of
        the clip on screen; its other keys (Splatting's, Grain Match's) are kept."""
        if self._busy or self.is_busy():
            self.toast.emit("info", "Merging is busy", "Save the sidecar once the job has finished.")
            return
        entries, index = self.preview.current_entries()
        entry = (entries[index] or {}) if 0 <= index < len(entries) else {}
        if not entry.get("inpainted") or not entry.get("core_name"):
            self.toast.emit("info", "No clip on screen", "Load a clip in the preview, then save its sidecar.")
            return
        try:
            vals = S.current_settings(self._values())
        except (TypeError, ValueError) as e:
            self.toast.emit("warning", "Sidecar not saved", f"A setting isn't a number: {e}")
            return
        keys = {k: vals[k] for k in self.MASK_KEYS}
        path = self._sidecar_path(entry)
        try:
            from core.common.atomic_json import read_json, write_json_atomic
            data = (read_json(path) or {}) if os.path.exists(path) else {}
            existed = any(k in data for k in self.MASK_KEYS)
            data.update(keys)
            write_json_atomic(path, data, indent=4)
        except Exception as e:
            logger.exception("Merging: the sidecar %s couldn't be written", path)
            self.toast.emit("warning", "Sidecar not saved", f"Couldn't write {path}:\n{e}")
            return
        own = self._read_own(entry)
        # what was changed on this clip before its sidecar was made is the clip's: the page's own back as they
        # were when it came on screen, or Create Sidecar would hand the clip's values to every other clip too
        for k in self.MASK_KEYS:
            if k in own and k not in self._own_mask:
                self._page_mask[k] = self._page_at_show.get(k, self._page_mask[k])
        self._own_mask = {k: own[k] for k in self.MASK_KEYS if k in own}
        self._save_timer.start()
        self.sidecarChanged.emit()
        try:
            self.preview.queue.refreshFx()          # Upcoming Jobs' sidecar badge
        except Exception:
            pass
        name = str(entry.get("core_name"))
        if all(k in own for k in self.MASK_KEYS):
            self.toast.emit("success", "Sidecar updated" if existed else "Sidecar created",
                            f"{name}: its Mask Processing, shadow and Fill Sharpen settings are saved to "
                            f"{os.path.basename(path)}; the merge uses them for this clip.")
        else:
            self.toast.emit("warning", "Sidecar written, but not found again",
                            f"Wrote {path}, but the merge looks for {name}'s sidecar elsewhere (the Inpainted or "
                            "Original folder holds another one), so it will use the page's settings.")
        logger.info("Merging: %s's Mask Processing saved to %s: %s", name, path, keys)

    def _putback_clip(self) -> str:
        """The erased clip on screen (in the Original folder), or ""."""
        entries, index = self.preview.current_entries()
        if not (0 <= index < len(entries)):
            return ""
        core = str((entries[index] or {}).get("core_name") or "")
        folder = str(self._values().get("original_folder") or "")
        if not core or not folder:
            return ""
        if os.path.isfile(folder):
            return folder if os.path.splitext(os.path.basename(folder))[0] == core else ""
        from core.common.sidecar_manager import find_video_by_core_name
        try:
            return find_video_by_core_name(folder, core) or ""
        except Exception:
            return ""

    def _putback_follow(self) -> None:
        clip = self._putback_clip()
        key = clip
        if clip:
            from core.removal import putback as P
            try:
                key = (clip, os.path.getmtime(P.settings_path(clip)) if os.path.isfile(P.settings_path(clip)) else 0)
            except OSError:
                pass
        if key == self._pb_key:
            return
        self._pb_key = key
        self._pb_state = self._putback_read(clip)
        self._pb_filling = True
        try:
            for k in ("enabled", "mode", "depth", "conv", "grow", "blur", "opacity", "parallax"):
                if k in self._pb_state:
                    self._pb_map.insert(k, self._pb_state[k])
        finally:
            self._pb_filling = False
        self.putBackChanged.emit()

    def _putback_read(self, clip: str) -> Dict[str, Any]:
        from core.removal import putback as P
        if not clip:
            return {}
        rec = P.erased(clip)
        if rec is None:
            return {}
        s = P.load_settings(clip)
        modes = list(P.modes_for(rec))
        mode = s["mode"] if s["mode"] in modes else modes[0]
        # each mode's depths (Add: Glass Plane or one Parallax -- 2026-10-17); a depth the mode hasn't shows its first
        depths = list(P.ADD_DEPTHS if mode == "Add" else P.OVER_DEPTHS)
        if s["depth"] not in depths:
            s["depth"] = "Parallax" if "Parallax" in depths else depths[0]
        has_map = bool(s["original_depth"]) and os.path.isfile(s["original_depth"])
        # why Depth Map can't run, said where its dials are (2026-10-16: it fell back to Parallax in silence,
        # and Convergence and Disparity did nothing)
        problem = ""
        stem = os.path.splitext(os.path.basename(clip))[0]
        eyes_found = None
        if s["depth"] == "Original Eyes":
            from core.putback.engine import find_eyes
            eyes_found = find_eyes(s["eyes"], stem)
        if s["depth"] == "Original Eyes" and s["mode"] == "Over" and eyes_found is None:
            problem = (f"Original Eyes: no merge of {stem} found" + (f" in {os.path.basename(s['eyes'].rstrip('/'))}"
                       if s["eyes"] else " -- choose the folder the original clip was merged into") +
                       ". Until then it uses Original Depth.")
        elif ((s["depth"] in P.MAP_DEPTHS and s["mode"] == "Over" and has_map)
              or (s["depth"] == "Glass Plane" and mode == "Add")):
            try:
                found = P.GEOMETRY(stem) if P.GEOMETRY is not None else None
            except Exception:
                found = None
            if not found:
                problem = (f"{s['depth']} can't run: Splatting's Depth Maps input has no {stem}_depth for this clip "
                           "(its clean depth map). Point Splatting's Depth Maps at it -- until then the object "
                           "uses Parallax, and Convergence and Disparity do nothing.")
        return {"available": True, "clip": os.path.basename(clip), "enabled": s["enabled"],
                "mode": mode, "modes": modes,
                "depth": s["depth"], "depths": depths,
                "hasDepthMap": has_map, "depthMapProblem": problem, "eyes": s["eyes"],
                "eyesFound": os.path.basename(eyes_found[0]) if eyes_found else "",
                "conv": s["conv"], "grow": s["grow"], "blur": s["blur"], "disp": s["disp"],
                "opacity": round(s["opacity"] * 100), "parallax": s["parallax"], "tracked": bool(s["track"])}

    putBack = Property("QVariantMap", lambda self: self._pb_state, notify=putBackChanged)
    putBackStore = Property(QObject, lambda self: self._pb_map, constant=True)

    @Slot(str, "QVariant")
    def setPutBack(self, name: str, value) -> None:
        """One of the clip on screen's put-back settings, saved; the preview renders it again."""
        from core.removal import putback as P
        clip = self._putback_clip()
        if not clip or P.erased(clip) is None:
            return
        s = P.load_settings(clip)
        try:
            if name == "enabled":
                s["enabled"] = bool(value)
            elif name == "mode":
                if value not in P.modes_for(P.erased(clip)):
                    raise ValueError(value)
                s["mode"] = str(value)
            elif name == "depth":
                if value not in P.DEPTHS:
                    raise ValueError(value)
                s["depth"] = str(value)
            elif name == "eyes":
                s["eyes"] = str(value or "").replace("\\", "/")
            elif name in ("conv", "grow", "blur", "disp"):
                lo, hi = {"conv": P.CONV_RANGE, "grow": P.GROW_RANGE, "blur": P.BLUR_RANGE, "disp": P.DISP_RANGE}[name]
                s[name] = max(lo, min(hi, float(value)))
            elif name == "parallax":
                s["parallax"] = max(-10.0, min(10.0, float(value)))
                s["track"] = []
            elif name == "opacity":
                s["opacity"] = max(0.0, min(1.0, float(value) / 100.0))
            else:
                return
        except (TypeError, ValueError):
            self.putBackChanged.emit()
            return
        P.save_settings(clip, s)
        self._pb_key = None
        self._putback_follow()
        self.preview.refresh()

    # ---- chapters -----------------------------------------------------------------------

    chapters = Property("QVariantList", lambda self: self._chapters, notify=chapterChanged)
    chapterNum = Property(int, lambda self: self._chapter_num, notify=chapterChanged)
    hasProject = Property(bool, lambda self: bool(self._shell.projectFolder), notify=chapterChanged)
    # on the project with no chapter and no folders yet: Start is refused (project_memory)
    needsChapter = Property(bool, lambda self: project_memory.needs_chapter(self), notify=chapterChanged)

    @Slot()
    def useProjectFolders(self) -> None:
        """A folder's "Use <project>'s folder": this stage back on the open project."""
        project_memory.reland(self)

    #: v1 _install_chapter_picker("merging", ...): the roles and the fields they fill.
    _CHAPTER_FIELDS = (("inpainted", "inpainted_folder"), ("original", "original_folder"),
                       ("mask", "mask_folder"), ("output", "output_folder"))

    @Slot()
    def refreshChapters(self) -> None:
        from studio import marker_mode
        self._chapters = marker_mode.stage_entries(self._shell)      # Resolve's marker colours first (2026-12-05)
        saved = self._shell.stageChapter("merging")
        nums = {c["num"] for c in self._chapters}
        self._chapter_num = saved.get("num", -1) if saved.get("num") in nums else -1
        if self._chapter_num >= 0:
            self._chapter_expected = self._shell.stagePaths("merging", self._chapter_num, saved.get("name", ""))
        self.chapterChanged.emit()

    @Slot(int)
    def pickChapter(self, num: int) -> None:
        from studio import marker_mode
        if marker_mode.pick(self, "merging", num):      # a Resolve marker colour (2026-12-05)
            return
        if num < 0:
            self._chapter_num = -1
            self._chapter_expected = {}
            self._shell.setStageChapter("merging", {})
            self.chapterChanged.emit()
            return
        name = next((c["name"] for c in self._chapters if c["num"] == num), "")
        paths = self._shell.stagePaths("merging", num, name)
        self._chapter_applying = True
        try:
            for role, key in self._CHAPTER_FIELDS:
                if paths.get(role):
                    self._set(key, paths[role].replace("\\", "/"))
        finally:
            self._chapter_applying = False
        self._chapter_num = num
        self._chapter_expected = paths
        self._shell.setStageChapter("merging", {"num": num, "name": name})
        self._save_timer.start()
        self.chapterChanged.emit()
        if not getattr(self, "_restoring", False):        # a project switch restores quietly
            self.toast.emit("info", "Chapter selected",
                            f"{name}\nInpainted, original, mask and output now point at this chapter.")

    def _maybe_leave_chapter(self) -> None:
        if self._chapter_num < 0:
            return
        for role, key in self._CHAPTER_FIELDS:
            exp = self._chapter_expected.get(role)
            # a job moving the clips a finished level down is not a hand edit
            if exp and not chapter_paths.same_place(exp, self._map.value(key)):
                self._chapter_num = -1
                self._shell.setStageChapter("merging", {})
                self.chapterChanged.emit()
                return
