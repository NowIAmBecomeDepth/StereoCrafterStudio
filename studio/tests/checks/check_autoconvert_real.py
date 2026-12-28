"""Auto Convert through the REAL stages, on the GPU, over a tiny generated test movie (a harness for a tester).

What it does (all offscreen, never a visible window):

  1. builds a test movie in a fresh work folder with ffmpeg's lavfi sources -- 3 to 5 hard-cut scenes of
     ~1.75 s at 24 fps, 640x360, with a 440 Hz tone as its soundtrack -- and prints its ffprobe facts;
  2. builds the app as check_autoconvert.py does (configs and the job record in a temp folder BEFORE anything is
     built; the real stage adapters stay in place), sets Auto Convert's options through setOption, and the
     stages' fastest valid settings through each controller's own setter path (as adapters.py does);
  3. runs the real checklist (runChecks) and prints every row -- with --dry it stops there;
  4. startRun(), then pumps the Qt event loop (a QEventLoop ticked by a 250 ms QTimer, always bounded) until the
     run is finished / needs attention / is stopped (or paused, in the pause scenarios), logging every change of
     state, stage and reason, every DepthCrafter prompt and its answer, the window's PromptDialog opening and
     closing, every warning / error a stage says, and each step's duration;
  5. after every step that finishes, lists the project tree (each stage folder and its finished / failed chain);
  6. scenarios: full | pause-soft | pause-now | restart (+ --resume), see --help;
  7. ends with RESULT, the journal summary, every adapter start call, every clip's expected outputs, the final
     video's facts, DISK CALIBRATION, ASSUMPTIONS (CONFIRMED / CONTRADICTED / NOT OBSERVED) and whether the real
     last_jobs.json is unchanged.

Everything printed also goes to <work>/run.log, flushed line by line.

Never touches the user's data: the configs and the job record are redirected to a temp folder before anything is
built, and the real last_jobs.json is compared byte for byte at the end; the models folder is only read (never
redirected, moved or deleted); nothing outside the run's own work folder is ever deleted; the movie is generated.

Exit codes: 0 finished, every clip merged, a final video | 1 finished but something failed or is missing |
2 checklist failed | 3 timeout | 4 attention | 5 harness error | 10 paused for the restart scenario.

Typical use (from the repo root):
    .venv/Scripts/python.exe studio/tests/checks/check_autoconvert_real.py --dry
    .venv/Scripts/python.exe studio/tests/checks/check_autoconvert_real.py --scenario full
    .venv/Scripts/python.exe studio/tests/checks/check_autoconvert_real.py --scenario full --order groups --group-size 2
    .venv/Scripts/python.exe studio/tests/checks/check_autoconvert_real.py --scenario pause-soft --pause-stage splatting
    .venv/Scripts/python.exe studio/tests/checks/check_autoconvert_real.py --scenario restart --pause-stage inpainting
    .venv/Scripts/python.exe studio/tests/checks/check_autoconvert_real.py --resume "<the work folder it printed>"
"""
import argparse
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(__file__).resolve().parents[3]

STAGE_IDS = ("depthcrafter", "prepare", "splatting", "inpainting", "merging")
DEFAULT_BASE = r"F:\StereoCrafter Work\autoconvert_test"
MARKER = ".autoconvert_harness"          # written into each work folder this harness makes; only those are deleted
MOVIE_NAME = "AutoConvertTest.mp4"
W, H, FPS = 640, 360, 24
TICK_MS = 250

EXIT_MEANING = {
    0: "finished: every clip merged and a final video",
    1: "finished, but something failed or is missing (see above)",
    2: "the checklist has a failed row (nothing was started)",
    3: "timeout (the run was stopped)",
    4: "the run stopped for attention (see the reason)",
    5: "harness error (see the traceback)",
    10: "paused for the restart scenario: run the RESUME WITH line next",
}


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Auto Convert through the real stages on a tiny test movie (GPU).",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=EPILOG)
    p.add_argument("--order", choices=("per_stage", "groups"), default="per_stage")
    p.add_argument("--group-size", type=int, default=2)
    p.add_argument("--scenario", choices=("full", "pause-soft", "pause-now", "restart"), default="full")
    p.add_argument("--pause-stage", choices=STAGE_IDS, default="depthcrafter")
    p.add_argument("--pause-after", type=float, default=10.0,
                   help="seconds the pause stage must have been running before the pause (default 10; "
                        "0 = at once -- use it for Prepare, which is over in seconds)")
    p.add_argument("--resume", metavar="WORK_FOLDER", default="",
                   help="the second half of the restart scenario: a fresh app on that work folder's project")
    p.add_argument("--on-fail", choices=("skip", "stop"), default="stop")
    p.add_argument("--timeout", type=float, default=90.0, help="overall minutes (default 90)")
    p.add_argument("--dry", action="store_true",
                   help="make the movie, build the app, set the options, run the checklist; start nothing")
    p.add_argument("--keep", action="store_true", help="keep the work folder even on full success")
    p.add_argument("--work", default="", help=f"the base folder for work folders (default {DEFAULT_BASE})")
    p.add_argument("--scenes", type=int, default=4, choices=(3, 4, 5), help="scenes in the test movie (default 4)")
    p.add_argument("--scene-seconds", type=float, default=1.75, help="length of each scene (default 1.75)")
    p.add_argument("--dc-segments", action="store_true",
                   help="tick Auto Convert's DepthCrafter: Process as Segments for the run")
    p.add_argument("--dc-steps", type=int, default=0,
                   help="DepthCrafter inference steps instead of the speed setting's 2 (e.g. 25: slow enough for a "
                        "Pause Now to land after a window's latent checkpoint, so the Resume prompt comes)")
    p.add_argument("--allow-busy-gpu", action="store_true",
                   help="start even when the GPU looks busy (more than 4000 MiB of its memory in use, or "
                        "another Studio / harness python process running)")
    a = p.parse_args(argv)
    if a.group_size < 1:
        p.error("--group-size must be at least 1")
    if not 1.0 <= a.scene_seconds <= 4.0:
        p.error("--scene-seconds must be between 1 and 4")
    if a.timeout <= 0:
        p.error("--timeout must be more than 0")
    return a


EPILOG = """scenarios:
  full        run to "finished".
  pause-soft  once --pause-stage has been running --pause-after seconds: pause() (finish the clip in hand);
              wait for "paused", print the state, resume(), run to "finished". A step over before the pause
              came is reported and the next occurrence of that stage (groups order) is paused at once.
  pause-now   the same with pauseNow() (cut the clip in hand off).
  restart     as pause-soft, then exit 10 without resuming; run the printed RESUME WITH line next
              (--resume <work folder>), which builds a fresh app on the same project and runs to "finished".
"""

ARGS = parse_args()

# ---- before anything is imported or built: offscreen, the repo on the path, the user's data out of reach --------
_QPA_WAS = os.environ.get("QT_QPA_PLATFORM", "")
os.environ["QT_QPA_PLATFORM"] = "offscreen"          # offscreen only: never a visible window
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))
os.chdir(REPO)


def _sha(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


RECORD = REPO / "last_jobs.json"
RECORD_H0 = _sha(RECORD)
TMP = Path(tempfile.mkdtemp(prefix="tmp_autoconvert_real_"))     # configs + job record; removed by exit_now
from studio.legacy import install                      # noqa: E402
install()
import studio.settings_store as ss                     # noqa: E402
ss.CONFIG_DIR = TMP / "config"
import core.ui.job_handoff as jh                       # noqa: E402
jh._RECORD_PATH = str(TMP / "last_jobs.json")
import _fixtures                                       # noqa: E402

from PySide6.QtCore import QEventLoop, QObject, QTimer, qInstallMessageHandler   # noqa: E402
from PySide6.QtGui import QGuiApplication                                       # noqa: E402

from studio.autoconvert import disk as D               # noqa: E402
from studio.autoconvert import journal as J            # noqa: E402
from studio.autoconvert import plan as PL              # noqa: E402
from studio.autoconvert import preflight as PF         # noqa: E402
from studio.autoconvert import project as P            # noqa: E402
from studio.autoconvert.adapters import DC_ANSWERS     # noqa: E402
from studio.autoconvert.sequencer import STAGE_NAMES   # noqa: E402


class HarnessTimeout(Exception):
    pass


# ---- output: the console and <work>/run.log, line by line --------------------------------------------------------

class Out:
    def __init__(self):
        self._f = None
        self._pending = []
        self._lock = threading.Lock()

    def open(self, path: Path, append: bool):
        with self._lock:
            self._f = open(path, "a" if append else "w", encoding="utf-8")
            for line in self._pending:
                self._f.write(line + "\n")
            self._f.flush()
            self._pending = []

    def __call__(self, text="", stamp=False):
        prefix = time.strftime("[%H:%M:%S] ") if stamp else ""
        with self._lock:
            for line in str(text).split("\n"):
                s = prefix + line
                try:
                    con = sys.__stdout__
                    if con is not None:
                        enc = getattr(con, "encoding", None) or "utf-8"
                        con.write(s.encode(enc, "replace").decode(enc, "replace") + "\n")
                        con.flush()
                except Exception:
                    pass
                if self._f is not None:
                    try:
                        self._f.write(s + "\n")
                        self._f.flush()
                    except Exception:
                        pass
                else:
                    self._pending.append(s)

    def heading(self, title):
        self("")
        self("=" * 100)
        self(title)
        self("=" * 100)


out = Out()


class _LogTee(logging.Handler):
    """Auto Convert's own log lines (sequencer, adapters, journal) into the harness output."""

    def __init__(self, sink):
        super().__init__(logging.INFO)
        self.sink = sink

    def emit(self, record):
        try:
            self.sink(record)
        except Exception:
            pass


def human(n):
    if n is None:
        return "-"
    n = float(n)
    if n >= 1e9:
        return f"{n / 1e9:.2f} GB"
    if n >= 1e6:
        return f"{n / 1e6:.2f} MB"
    if n >= 1e3:
        return f"{n / 1e3:.1f} kB"
    return f"{int(n)} B"


def fwd(p) -> str:
    return str(p or "").replace("\\", "/").rstrip("/")


def key(p) -> str:
    return os.path.normcase(os.path.normpath(str(p or ""))) if p else ""


def read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def size_of(path):
    try:
        return os.path.getsize(path) if path and os.path.isfile(path) else None
    except OSError:
        return None


# ---- the test movie ------------------------------------------------------------------------------------------

def _sources():
    w2 = W + 160
    return [
        f"testsrc2=size={W}x{H}:rate={FPS}",
        f"mandelbrot=size={W}x{H}:rate={FPS}",
        f"life=size={W}x{H}:rate={FPS}:mold=10:ratio=0.3:life_color=#33dd33:death_color=#aa2222",
        f"smptebars=size={w2}x{H}:rate={FPS},crop=w={W}:h={H}:x='80*(1+sin(t*3))':y=0",
        f"cellauto=size={W}x{H}:rate={FPS}:rule=30",
    ]


def make_movie(path: Path, scenes: int, seconds: float) -> int:
    """`scenes` very different lavfi sources cut hard one after another, with a tone. Returns the frame count."""
    per = int(round(seconds * FPS))
    total = per * scenes
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for src in _sources()[:scenes]:
        args += ["-f", "lavfi", "-t", f"{per / FPS + 0.5:.3f}", "-i", src]
    args += ["-f", "lavfi", "-t", f"{total / FPS:.3f}", "-i", "sine=frequency=440:sample_rate=48000"]
    chains = [f"[{i}:v]trim=end_frame={per},setpts=PTS-STARTPTS,setsar=1,format=yuv420p[v{i}]"
              for i in range(scenes)]
    graph = ";".join(chains) + ";" + "".join(f"[v{i}]" for i in range(scenes)) + f"concat=n={scenes}:v=1:a=0[v]"
    args += ["-filter_complex", graph, "-map", "[v]", "-map", f"{scenes}:a",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", "-r", str(FPS),
             "-c:a", "aac", "-b:a", "160k", "-frames:v", str(total), "-movflags", "+faststart", str(path)]
    out("ffmpeg " + " ".join(f'"{a}"' if (" " in a or ";" in a) else a for a in args[1:]))
    subprocess.run(args, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return total


def gpu_processes():
    """[(pid, name, memory)] nvidia-smi lists as computing; None when nvidia-smi can't be asked."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory",
                            "--format=csv,noheader"], capture_output=True, text=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        return None
    if r.returncode != 0:
        return None
    rows = []
    for line in r.stdout.splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) >= 3 and parts[0].isdigit():
            rows.append((int(parts[0]), parts[1], parts[2]))
    return rows


#: GPU memory in use above this (MiB) is taken as another GPU job; the desktop's own apps (Explorer, a browser,
#: Steam...) are always listed by nvidia-smi and stay below it
BUSY_GPU_MIB = 4000
#: another python process whose command line holds one of these is a Studio, or another run of this harness
BUSY_CMDLINES = ("studio.app", "check_autoconvert_real")


def gpu_memory_used():
    """MiB of GPU memory in use (the most on any one GPU); None when nvidia-smi can't be asked."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        return None
    if r.returncode != 0:
        return None
    used = []
    for line in r.stdout.splitlines():
        try:
            used.append(int(float(line.strip())))
        except ValueError:
            pass
    return max(used) if used else None


def studio_pythons():
    """[(pid, command line)] of OTHER python processes running Studio or this harness -- never this process or
    the launchers above it (a venv's python.exe starts the real interpreter as its child, with the same command
    line); None when the processes can't be listed."""
    ps = ("Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
          "Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, text=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        return None
    if r.returncode != 0:
        return None
    text = r.stdout.strip()
    if not text:
        return []
    try:
        rows = json.loads(text)
    except ValueError:
        return None
    if isinstance(rows, dict):
        rows = [rows]
    parent = {int(x.get("ProcessId") or 0): int(x.get("ParentProcessId") or 0) for x in rows}
    mine, pid = {os.getppid()}, os.getpid()
    while pid and pid not in mine:                  # up through the python launchers of this process
        mine.add(pid)
        pid = parent.get(pid, 0)
    mine.add(os.getpid())
    hits = []
    for x in rows:
        p, cmd = int(x.get("ProcessId") or 0), " ".join(str(x.get("CommandLine") or "").split())
        if p not in mine and any(k in cmd for k in BUSY_CMDLINES):
            hits.append((p, cmd[:200]))
    return hits


def count_frames(path):
    """The video's frames as ffprobe counts them by decoding every one (-count_frames): the container's own
    count can be one off. None when ffprobe can't."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
                            "-show_entries", "stream=nb_read_frames", "-of", "default=nokey=1:noprint_wrappers=1",
                            str(path)], capture_output=True, text=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        return None
    if r.returncode != 0:
        return None
    for tok in r.stdout.split():
        if tok.isdigit():
            return int(tok)
    return None


# ---- speed settings ------------------------------------------------------------------------------------------
# SPEED SETTINGS ONLY: they make a tiny synthetic movie go through every stage's real code path quickly. They say
# nothing about quality, and nothing measured with them (time, disk) stands for a real film's.
# (stage object, key, value, why it is legal)
SPEED = [
    ("DepthCrafter", "auto_resolution_var", False,
     "Auto size off, so Target Width / Height below are what runs (a plain bool)"),
    ("DepthCrafter", "target_width", 320,
     "a multiple of 64 (the DepthCrafter VAE / UNet requirement, settings.py PRESET note); 1/2 of the default 640"),
    ("DepthCrafter", "target_height", 192, "a multiple of 64; 1/2 of the default 384"),
    ("DepthCrafter", "inference_steps", 2,
     "a whole number >= 1 for the scheduler (free text box, no range); default 5"),
    ("DepthCrafter", "window_size", 24,
     "full-video run: settings.window_overlap_problem wants Window >= 2 and 1 <= Overlap < Window; a ~42-frame "
     "clip still takes 3 windows, so the stitching and the latent checkpoint are exercised"),
    ("DepthCrafter", "overlap", 8, "1 <= 8 < 24 (window_overlap_problem)"),
    ("DepthCrafter", "process_as_segments_var", False, "full-video run (the default)"),
    ("DepthCrafter", "output_preset_var", "fast", "one of CHOICES['output_preset_var']; default veryslow"),
    ("DepthCrafter", "use_tensorrt_var", False, "no TensorRT engine build (minutes per size)"),
    ("Inpainting", "num_inference_steps", "2", "settings.validate: steps >= 1 (a string, as v1's); default 10"),
    ("Inpainting", "tile_num", "1", "settings.validate: tile >= 1; one tile at this size"),
    ("Inpainting", "use_compile", False, "no torch.compile warm-up (minutes)"),
    ("Inpainting", "use_tensorrt", False, "no TensorRT engine build"),
    # safety, not speed: an empty Merge All output folder writes the final movie into the project folder
    # (merge_all.output_paths: output_folder or info['base']), never into a folder from the user's own settings
    ("Merging", "mergeall_output_folder", "",
     "SAFETY: '' = the project folder, so the final movie can't land in a folder from the user's settings"),
]
#: Auto Convert's own option set for speed: the low-res splat Inpainting works on (SplattingAdapter sets
#: Splatting's Low Res Width / Height from it; parse_resolution accepts WxH >= 16). Smaller than the source, so
#: Inpainting's hi-res blend is exercised.
INPAINT_RESOLUTION = "512x288"
INPAINT_HEIGHT = 288


def apply_setting(ctl, k, value):
    """ControllerAdapter._apply's path: into the settings map, then the controller's own _on_value_changed.
    Returns (changed, before, after)."""
    m = ctl._map
    if k not in set(m.keys()):
        return False, "<no such setting>", None
    before = m.value(k)
    if before == value:
        return False, before, before
    m.insert(k, value)
    handler = getattr(ctl, "_on_value_changed", None)
    if callable(handler):
        handler(k, value)
    else:
        setter = getattr(ctl, "_set", None)
        if callable(setter):
            setter(k, value)
    return True, before, m.value(k)


# ---- the harness ---------------------------------------------------------------------------------------------

class Harness:
    def __init__(self, args):
        self.a = args
        self.t0 = time.time()
        self.deadline = self.t0 + args.timeout * 60.0
        self.resuming = bool(args.resume)
        self.scenario = "resume" if self.resuming else args.scenario
        self.work = None
        self.base = None
        self.project = ""
        self.movie = ""
        self.movie_facts = None
        self.movie_frames = 0
        self.qapp = None
        self.engine = None
        self.objs = {}
        self.win = None
        self.ac = None
        self.adapters = {}
        self.prompt = None
        self.result = "error"
        self.reason = ""
        self.qml_warnings = []
        # evidence
        self.calls = []              # every adapter start: {stage, clips, t, launched, problem, busy_after}
        self.snaps = []              # what was on disk after each step finished
        self.prompts = []            # (t, title, allow_cancel) as DepthCrafter asked
        self.answered_seen = 0
        self.dialog_opens = []       # titles the PromptDialog opened with
        self.dialog_last = None
        self.notes = []              # (t, stage, signal, kind, title, text)
        self.missing_originals = []
        self.seq_logs = []           # Auto Convert's log lines (level, logger, text)
        self.step_status = {}
        self.step_times = {}         # index -> {"running": t, "done": t}
        self.clip_status = {}
        self.last_state = None
        self.last_beat = time.time()
        self.pause = {}              # the pause scenario's facts
        self.done_before = {}        # stage -> clips done before this process's run (resume) or at the pause
        self.redone = []
        self.speed_changes = []
        self.option_changes = []
        self.checks = []
        self.final_path = ""
        self.final_facts = None

    # -- plumbing ----------------------------------------------------------------------------------------------

    def elapsed(self):
        return time.time() - self.t0

    def journal(self):
        return self.ac.sequencer.journal if self.ac is not None else None

    def loop_until(self, cond, label, own_timeout=None, use_deadline=True):
        """Pumps Qt until cond() (True) or own_timeout (False); past the overall deadline: HarnessTimeout.
        A QEventLoop ticked by a QTimer: never a busy spin, never unbounded."""
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(TICK_MS)
        box = {}
        started = time.time()

        def tick():
            if box:
                return
            try:
                self.observe()
                if cond():
                    box["why"] = "ok"
                elif use_deadline and time.time() > self.deadline:
                    box["why"] = "timeout"
                elif own_timeout is not None and time.time() - started > own_timeout:
                    box["why"] = "own"
            except BaseException as e:          # an exception in a Qt slot would be swallowed: carried out here
                box["why"] = "exc"
                box["exc"] = e
            if box:
                loop.quit()

        timer.timeout.connect(tick)
        timer.start()
        QTimer.singleShot(0, tick)
        loop.exec()
        timer.stop()
        if box.get("why") == "exc":
            raise box["exc"]
        if box.get("why") == "timeout":
            raise HarnessTimeout(label)
        return box.get("why") == "ok"

    def pump(self, seconds):
        end = time.time() + seconds
        self.loop_until(lambda: time.time() >= end, "pump", use_deadline=False)

    # -- 1. the work folder and the movie --------------------------------------------------------------------

    def setup_work(self):
        a = self.a
        if self.resuming:
            self.work = Path(a.resume).expanduser().resolve()
            if not (self.work / MARKER).is_file():
                raise RuntimeError(f"{self.work} isn't a work folder this harness made (no {MARKER} in it).")
            self.base = self.work.parent
            self.project = fwd(self.work / "project")
            out.open(self.work / "run.log", append=True)
            out("")
            out("#" * 100)
            out(f"# RESUME in a fresh process, {time.strftime('%Y-%m-%d %H:%M:%S')}")
            out("#" * 100)
            return
        self.base = Path(a.work or DEFAULT_BASE).expanduser()
        drive = self.base.drive or self.base.anchor
        if drive and not Path(drive + "\\").exists():
            raise RuntimeError(f"The drive {drive} isn't there; pass --work <a folder on a big drive> (never C:).")
        name = time.strftime("%Y%m%d-%H%M%S") + "_" + a.scenario + "_" + a.order
        if a.order == "groups":
            name += f"{a.group_size}"
        if a.scenario != "full":
            name += "_" + a.pause_stage
        if a.dry:
            name += "_dry"
        self.work = self.base / name
        n = 1
        while self.work.exists():
            n += 1
            self.work = self.base / f"{name}-{n}"
        self.work.mkdir(parents=True)
        (self.work / MARKER).write_text(f"made by check_autoconvert_real.py {time.strftime('%Y-%m-%d %H:%M:%S')}\n",
                                        encoding="utf-8")
        self.project = fwd(self.work / "project")
        out.open(self.work / "run.log", append=False)

    def header(self):
        a = self.a
        out.heading("Auto Convert, real stages: " + ("DRY (checklist only)" if a.dry else self.scenario))
        out(f"started        {time.strftime('%Y-%m-%d %H:%M:%S')}")
        out(f"command        {' '.join(sys.argv)}")
        out(f"python         {sys.executable}")
        out(f"work folder    {self.work}")
        out(f"project        {self.project}")
        out(f"order          {a.order}" + (f", groups of {a.group_size}" if a.order == "groups" else ""))
        if self.scenario in ("pause-soft", "pause-now", "restart"):
            out(f"pause          {a.pause_stage} after {a.pause_after:g} s running")
        out(f"on fail        {a.on_fail}")
        out(f"timeout        {a.timeout:g} min")
        out(f"temp config    {ss.CONFIG_DIR}   (job record {jh._RECORD_PATH})")
        out(f"CUDA_VISIBLE_DEVICES = {os.environ.get('CUDA_VISIBLE_DEVICES', '<not set>')}")
        out(f"QT_QPA_PLATFORM = offscreen" + (f" (was {_QPA_WAS!r}, overridden)" if _QPA_WAS not in ("", "offscreen")
                                              else ""))
        out(f"STEREOCRAFTER_WEIGHTS = {os.environ.get('STEREOCRAFTER_WEIGHTS', '<not set>')}")

    def make_or_find_movie(self):
        out.heading("1. TEST MOVIE")
        if self.resuming:
            j = J.Journal.load(self.project)
            if j is None:
                raise RuntimeError(f"No readable run file in {self.project}.")
            self.movie = fwd(j.options.source)
            out(f"the run's movie: {self.movie}")
        else:
            path = self.work / MOVIE_NAME
            self.movie_frames = make_movie(path, self.a.scenes, self.a.scene_seconds)
            self.movie = fwd(path)
            out(f"made {self.movie}: {self.a.scenes} scenes x {int(round(self.a.scene_seconds * FPS))} frames")
        facts = PF.probe_source(self.movie)
        self.movie_facts = facts
        if not facts:
            raise RuntimeError(f"ffprobe can't read {self.movie}")
        self.movie_frames = int(facts.get("frames") or self.movie_frames)
        out(f"ffprobe: {facts['width']}x{facts['height']}, {facts['fps']:.3f} fps, {facts['frames']} frames, "
            f"{facts['duration']:.3f} s, {facts['bit_depth']}-bit, audio {'yes' if facts['has_audio'] else 'NO'}, "
            f"transfer {facts['color_transfer'] or '-'}, {human(size_of(self.movie))}")

    # -- 2. the app ----------------------------------------------------------------------------------------------

    def build_app(self):
        out.heading("2. THE APP")

        def on_qt(t, ctx, m):
            if ".qml" in m or "qml" in m.lower():
                self.qml_warnings.append(m)
                if len(self.qml_warnings) <= 30:
                    out(f"QML: {m}", stamp=True)
        qInstallMessageHandler(on_qt)
        self.qapp = QGuiApplication(sys.argv[:1])
        from studio import app as A
        self.engine, self.objs = A.build(self.qapp)
        self.win = self.engine.rootObjects()[0]
        self.win.show()                     # offscreen: nothing appears; the pages load as in the real app
        self.pump(0.7)
        from core import weights_paths
        out(f"models folder  {weights_paths.root()}  (looked in: {', '.join(str(r) for r in weights_paths.roots())})")
        real = read_json(REPO / "config" / "studio.json") or {}
        saved = str(real.get("weights_dir") or "")
        if saved and key(saved) != key(weights_paths.root()) and not os.environ.get("STEREOCRAFTER_WEIGHTS"):
            # the temp config has no weights_dir: point the app at the user's own models folder (read only)
            weights_paths.set_root(saved)
            out(f"models folder  {weights_paths.root()}  (the user's own, read from config/studio.json)")
        self.ac = self.objs["AutoConvert"]
        self.adapters = dict(self.ac.sequencer._adapters)
        missing = [s for s in PL.STAGES if s not in self.adapters]
        if missing:
            raise RuntimeError(f"Auto Convert has no adapter for {missing}: this harness needs the real ones.")
        out(f"adapters       {', '.join(f'{s}={type(a).__name__}' for s, a in self.adapters.items())}")
        self.prompt = self.win.findChild(QObject, "prompt")
        out(f"PromptDialog   {'found (objectName prompt)' if self.prompt is not None else 'NOT FOUND'}")
        self._observe_signals()
        self._wrap_adapters()

    def _observe_signals(self):
        for name in ("SceneCut", "DepthCrafter", "Splatting", "Inpainting", "Merging"):
            ctl = self.objs.get(name)
            if ctl is None:
                continue
            for sig in ("toast", "message"):
                s = getattr(ctl, sig, None)
                if s is not None and hasattr(s, "connect"):
                    s.connect(lambda kind, title="", text="", n=name, g=sig: self._on_note(n, g, kind, title, text))
        self.ac.message.connect(lambda kind, title, text: self._on_note("AutoConvert", "message", kind, title, text))
        self.ac.attention.connect(lambda reason: out(f"ATTENTION signal: {reason}", stamp=True))
        dc = self.objs["DepthCrafter"]
        dc.promptRequested.connect(self._on_prompt)
        mg = self.objs["Merging"]
        if hasattr(mg, "missingOriginals"):
            mg.missingOriginals.connect(lambda title, text: self._on_missing(title, text))
        lg = logging.getLogger("studio.autoconvert")
        lg.setLevel(logging.INFO)
        lg.addHandler(_LogTee(self._on_log))

    def _on_note(self, stage, sig, kind, title, text):
        kind = str(kind or "").lower()
        said = " ".join(str(text or "").split())
        self.notes.append((time.time(), stage, sig, kind, str(title or ""), said))
        if sig == "message" or kind in ("warning", "error"):
            where = "dialog" if sig == "message" else "toast"
            out(f"{stage} {where} [{kind}] {title}: {said}", stamp=True)

    def _on_prompt(self, title, message, allow_cancel):
        self.prompts.append((time.time(), str(title), bool(allow_cancel)))
        out(f"DepthCrafter ASKS: {title!r} (cancel offered: {bool(allow_cancel)}) -- "
            f"{' '.join(str(message or '').split())[:200]}", stamp=True)

    def _on_missing(self, title, text):
        self.missing_originals.append((time.time(), str(title), str(text)))
        out(f"Merging missingOriginals: {title}: {' '.join(str(text).split())[:200]}", stamp=True)

    def _on_log(self, record):
        msg = record.getMessage()
        self.seq_logs.append((record.levelname, record.name, msg))
        if record.name.endswith(".journal"):
            return                                   # the journal's lines are the step / clip events below
        out(f"log {record.levelname.lower()} {record.name.rsplit('.', 1)[-1]}: {msg}", stamp=True)

    def _wrap_adapters(self):
        """Every adapter's start (what the sequencer asked) and _launch (what the stage was given), recorded."""
        for stage, ad in self.adapters.items():
            orig_start, orig_launch = ad.start, ad._launch

            def start(clips, _s=stage, _ad=ad, _orig=orig_start):
                rec = {"stage": _s, "clips": [str(c) for c in clips], "t": time.time(), "launched": None,
                       "problem": "", "busy_after": None}
                self.calls.append(rec)
                out(f"START {STAGE_NAMES.get(_s, _s)}: {len(rec['clips'])} clip(s) {rec['clips']}", stamp=True)
                try:
                    return _orig(clips)
                finally:
                    try:
                        rec["problem"] = str(_ad.problem() or "")
                    except Exception:
                        pass
                    got = rec["launched"]
                    out(f"      -> launched {'nothing' if got is None else f'{len(got)} clip(s)'}"
                        + (f"; problem: {rec['problem']}" if rec["problem"] else ""), stamp=True)

            def launch(todo, _s=stage, _orig=orig_launch):
                for rec in reversed(self.calls):
                    if rec["stage"] == _s:
                        rec["launched"] = [str(c) for c in todo]
                        break
                return _orig(todo)

            ad.start = start
            ad._launch = launch

    # -- options, speed settings, checklist -----------------------------------------------------------------------

    def set_options(self):
        out.heading("OPTIONS (Auto Convert, through setOption)")
        a = self.a
        if self.resuming:
            j = J.Journal.load(self.project)
            want = j.options.to_dict()
        else:
            want = {"source": self.movie, "project_dir": self.project, "order": a.order, "group_size": a.group_size,
                    "on_fail": a.on_fail, "strength_mode": "auto", "convergence_mode": "Hybrid",
                    "keep_intermediates": True, "inpaint_resolution": INPAINT_RESOLUTION, "output_format": "",
                    "dc_segments": bool(a.dc_segments)}
        for k, v in want.items():
            before = dict(self.ac.property("options")).get(k)
            self.ac.setOption(k, v)
            self.option_changes.append((k, before, v))
        self.pump(0.3)
        now = dict(self.ac.property("options"))
        bad = []
        for k, before, v in self.option_changes:
            stuck = now.get(k) == v
            out(f"  {k:20} {before!r} -> {now.get(k)!r}" + ("" if stuck else f"   DID NOT STICK (wanted {v!r})")
                + ("   [speed: the low-res splat Inpainting works on]" if k == "inpaint_resolution" else ""))
            if not stuck:
                bad.append(k)
        # Convert waits for this in the app: an answer that comes mid-checklist drops the checklist's
        self.loop_until(lambda: not any("Looking for" in p for p in self.ac.property("optionProblems")),
                        "the movie's aspect ratios", own_timeout=120)
        problems = list(self.ac.property("optionProblems"))
        out(f"  optionProblems: {problems or 'none'}")
        if bad:
            raise RuntimeError(f"Options didn't stick: {bad}")

    def speed_settings(self):
        out.heading("SPEED SETTINGS (each stage's own setter path; speed only -- they say nothing about quality)")
        speed = [(o, k, (self.a.dc_steps if (o, k) == ("DepthCrafter", "inference_steps") and self.a.dc_steps > 0
                         else v), w) for o, k, v, w in SPEED]
        for obj, k, v, why in speed:
            ctl = self.objs.get(obj)
            if ctl is None:
                out(f"  {obj}.{k}: no such stage object; skipped")
                continue
            changed, before, after = apply_setting(ctl, k, v)
            self.speed_changes.append((obj, k, before, after, changed))
            state = "changed" if changed else ("no such setting" if before == "<no such setting>" else "already so")
            out(f"  {obj}.{k}: {before!r} -> {after!r} [{state}]  {why}")
            if changed and after != v:
                out(f"    NOTE: the controller kept {after!r}, not {v!r}")
        # what else bears on the run, unchanged (for the reader)
        info = [("SceneCut", "detector_type"), ("DepthCrafter", "merge_output_format_var"),
                ("DepthCrafter", "latent_checkpoint_var"), ("DepthCrafter", "move_to_finished"),
                ("DepthCrafter", "cpu_offload"), ("Splatting", "dual_output"), ("Splatting", "splat_backend"),
                ("Splatting", "move_to_finished"), ("Inpainting", "frames_chunk"), ("Inpainting", "frame_overlap"),
                ("Inpainting", "move_to_finished"), ("Merging", "output_format"), ("Merging", "mergeall_container")]
        out("  unchanged, for the record:")
        for obj, k in info:
            ctl = self.objs.get(obj)
            try:
                v = ctl._map.value(k) if ctl is not None and k in set(ctl._map.keys()) else "<n/a>"
            except Exception:
                v = "<n/a>"
            out(f"    {obj}.{k} = {v!r}")
        sc = self.objs.get("SceneCut")
        try:
            det = str(sc._map.value("detector_type"))
            out(f"    SceneCut detector params ({det}) = {dict(getattr(sc, '_params', {}).get(det, {})) or 'defaults'}")
        except Exception:
            pass
        self.pump(0.8)                      # the save timers write the TEMP config

    def resume_facts(self):
        out.heading("RESUME: the run file in the project")
        can = bool(self.ac.property("canResume"))
        out(f"  canResume: {can}")
        out(f"  resumeSummary: {json.dumps(dict(self.ac.property('resumeSummary')), default=str)}")
        if not can:
            raise RuntimeError("canResume is False for the project of a paused run.")
        j = J.Journal.load(self.project)
        if j is not None and j.clips_known:
            for stage in PL.CLIP_STAGES:
                self.done_before[stage] = {c for c in j.clips if j.clip_status(stage, c)["status"] == "done"}
            out("  done before this process: " + "; ".join(f"{s} {sorted(v)}" for s, v in self.done_before.items()))

    def run_checklist(self):
        out.heading("3. CHECKLIST (runChecks, the real preflight)")
        self.ac.runChecks()
        ok = self.loop_until(lambda: not self.ac.property("checking") and len(self.ac.property("checks")) > 0,
                             "checklist", own_timeout=240)
        rows = [dict(r) for r in self.ac.property("checks")]
        self.checks = rows
        if not ok:
            out("  the checklist didn't come back within 240 s")
        for r in rows:
            out(f"  [{r['state'].upper():4}] {r['id']:24} {r['title']}")
            out(f"         {r['detail']}")
            if r.get("fix"):
                out(f"         fix: {r['fix']}")
        out(f"  ready: {bool(self.ac.property('ready'))}   disk: {self.ac.property('diskText') or '-'}")
        fails = [r for r in rows if r["state"] == "fail"]
        return ok and not fails

    def gpu_check(self):
        """Busy = more than BUSY_GPU_MIB of GPU memory in use, or another Studio / harness python process. What
        nvidia-smi lists is printed for information only: the desktop's own apps are always on it."""
        rows = gpu_processes()
        others = [r for r in rows or [] if r[0] != os.getpid()]
        if others:
            out("nvidia-smi lists (for information): " + "; ".join(f"pid {p} {n} {m}" for p, n, m in others))
        busy = []
        mib = gpu_memory_used()
        if mib is None:
            out("nvidia-smi couldn't be asked for the memory in use; going on.")
        elif mib > BUSY_GPU_MIB:
            busy.append(f"{mib} MiB of GPU memory in use (more than {BUSY_GPU_MIB} MiB)")
        else:
            out(f"GPU memory in use: {mib} MiB (up to {BUSY_GPU_MIB} MiB counts as free).")
        pys = studio_pythons()
        if pys is None:
            out("The python processes couldn't be listed; going on.")
        elif pys:
            busy.append("another Studio / harness is running: " + "; ".join(f"pid {p} {c}" for p, c in pys))
        else:
            out("No other Studio or Auto Convert harness process.")
        if busy:
            out("GPU busy: " + "; ".join(busy))
            if not self.a.allow_busy_gpu:
                out("Not starting: a run beside another GPU job slows that job and makes these timings meaningless. "
                    "Wait for it, or pass --allow-busy-gpu.")
                return False
            out("--allow-busy-gpu: going on anyway.")
        return True

    # -- 4. watching the run ----------------------------------------------------------------------------------------

    def dialog_state(self):
        p = self.prompt
        if p is None:
            return (False, "", 0)
        opened = bool(p.property("opened"))
        title = str(p.property("title") or "")
        waiting = p.property("waiting")
        n = 0
        try:
            if hasattr(waiting, "property") and hasattr(waiting, "isArray"):
                n = int(waiting.property("length").toInt())
            elif waiting is not None:
                n = len(waiting)
        except Exception:
            n = 0
        return (opened, title, n)

    def observe(self):
        if self.ac is None:
            return
        now = time.time()
        st = (str(self.ac.property("state")), str(self.ac.property("stage")), str(self.ac.property("reason")))
        if st != self.last_state:
            was = self.last_state or ("", "", "")
            parts = []
            for label, a, b in zip(("state", "stage", "reason"), was, st):
                if a != b:
                    parts.append(f"{label} {a!r} -> {b!r}")
            out("RUN " + ", ".join(parts), stamp=True)
            if st[0] == "running" and was[0] != "running":
                for rec in reversed(self.calls):
                    if rec["busy_after"] is None:
                        rec["busy_after"] = now - rec["t"]
                        break
            self.last_state = st
        d = self.dialog_state()
        if d != self.dialog_last:
            if d[0] and not (self.dialog_last or (False,))[0]:
                self.dialog_opens.append(d[1])
            out(f"DIALOG PromptDialog {'OPEN' if d[0] else 'closed'}" + (f": {d[1]!r}" if d[0] else "")
                + (f" ({d[2]} more waiting)" if d[2] else ""), stamp=True)
            self.dialog_last = d
        dca = self.adapters.get("depthcrafter")
        answered = list(getattr(dca, "answered", []) or [])
        for title, code in answered[self.answered_seen:]:
            out(f"DepthCrafter ANSWERED by the adapter: {title!r} -> "
                f"{ {1: 'Yes', 0: 'No', -1: 'Cancel'}.get(code, code)}", stamp=True)
        self.answered_seen = len(answered)
        j = self.journal()
        if j is not None:
            # first sight (a resumed run's file): what was done before is the past, not an event of this run
            first = not self.step_status
            for s in j.steps():
                old = self.step_status.get(s["index"])
                if old != s["status"]:
                    self.step_status[s["index"]] = s["status"]
                    if (first and s["status"] == "running") or (not first and (old is not None
                                                                                or s["status"] != "pending")):
                        self._on_step(s, old)
            if j.clips_known:
                first_clips = not self.clip_status
                for stage in PL.CLIP_STAGES:
                    for c in j.clips:
                        e = j.clip_status(stage, c)
                        k = (stage, c)
                        if self.clip_status.get(k) != e["status"]:
                            if not first_clips and (self.clip_status.get(k) is not None or e["status"] != "pending"):
                                out(f"CLIP {c} in {stage}: {e['status']}" + (f" ({e['error']})" if e["error"] else ""),
                                    stamp=True)
                            self.clip_status[k] = e["status"]
        if now - self.last_beat >= 60:
            self.last_beat = now
            out(f"... {st[0]} {st[1]} -- {self.elapsed() / 60:.1f} min in", stamp=True)

    def _step_name(self, s):
        return f"step {s['index']} {s['stage']}" + (f" (group {s['group']})" if s.get("group") else "")

    def _on_step(self, s, old):
        t = self.step_times.setdefault(s["index"], {})
        now = time.time()
        out(f"STEP {self._step_name(s)}: {old or 'new'} -> {s['status']}"
            + (f" ({len(s['clips'])} clip(s))" if s["clips"] else ""), stamp=True)
        if s["status"] == "running":
            t.setdefault("running", now)
        if s["status"] == "done":
            t["done"] = now
            if "running" in t:
                out(f"     took {now - t['running']:.1f} s", stamp=True)
            self._snapshot(s)
            self.tree(f"after {self._step_name(s)}")
            d = self.dialog_state()
            out(f"     dialogs open now: " + (f"PromptDialog {d[1]!r} (+{d[2]} waiting)" if d[0] else "none")
                + "  -- an open one may be a stale dialog for a prompt the adapter answered")

    def _snapshot(self, s):
        j = self.journal()
        clips = j.clips if j is not None and j.clips_known else []
        ix = P.ClipIndex(self.project)
        snap = {"index": s["index"], "stage": s["stage"], "group": s.get("group", 0), "clips": list(s["clips"]),
                "t": time.time(), "outs": {c: P.clip_outputs(self.project, c, ix) for c in clips},
                "dialog": self.dialog_state(),
                "status": {c: j.clip_status(s["stage"], c)["status"] for c in s["clips"]}
                if s["stage"] in PL.CLIP_STAGES else {}}
        if s["stage"] == "scenecut":
            snap["scene"] = P.scene_clips(self.project, self.movie)
            snap["src_dirs"] = sorted(e.name for e in os.scandir(P.wanted_dirs(self.project)["source"]) if e.is_dir()) \
                if os.path.isdir(P.wanted_dirs(self.project)["source"]) else []
            snap["sc_record"] = read_json(os.path.join(self.project, ".autoconvert_scenecut.json"))
        if s["stage"] in ("prepare", "splatting", "inpainting", "merging"):
            snap["prepared"] = (read_json(self.adapters["prepare"].record_path) or {}).get("clips") or {}
            snap["sidecars"] = {c: read_json(snap["outs"][c]["sidecar"]) if snap["outs"][c]["sidecar"] else None
                                for c in clips}
            found = []
            for root, _d, files in os.walk(self.project):
                found += [fwd(os.path.join(root, f)) for f in files if f.lower().endswith(P.SIDECAR_EXT)]
            snap["all_sidecars"] = sorted(found)
        self.snaps.append(snap)

    def tree(self, title):
        out(f"----- project tree, {title} -----")
        if not os.path.isdir(self.project):
            out("  (no project folder yet)")
            return
        total = 0
        for root, dirs, files in os.walk(self.project):
            dirs.sort(key=str.lower)
            rel = os.path.relpath(root, self.project)
            for f in sorted(files, key=str.lower):
                p = os.path.join(root, f)
                n = size_of(p) or 0
                total += n
                out(f"  {fwd(os.path.join(rel, f)) if rel != '.' else f:78} {human(n):>10}")
        out(f"  total {human(total)}")

    def print_summary(self, title="journal summary"):
        j = self.journal() or (J.Journal.load(self.project) if J.Journal.exists(self.project) else None)
        out(f"----- {title} -----")
        if j is None:
            out("  (no run file)")
            return
        s = j.summary()
        out(f"  state {s['state']}, steps {s['steps_done']}/{s['steps_total']}, next {s['stage'] or '-'}"
            + (f" group {s['group']}/{s['group_count']}" if s["group_count"] else "")
            + f", clips merged {s['clips_finished']}/{s['clips_total']}")
        for stage in PL.CLIP_STAGES:
            c = s["stages"].get(stage, {})
            out(f"  {stage:13} done {c.get('done', 0)}  failed {c.get('failed', 0)}  skipped {c.get('skipped', 0)}"
                f"  pending {c.get('pending', 0)}")
        for st in j.steps():
            if st["stage"] in ("scenecut", "final"):
                out(f"  {st['stage']:13} step {st['index']}: {st['status']}")
        for f in s["failed"]:
            out(f"  FAILED {f['clip']} in {f['stage']}: {f['error']}")

    # -- 6. scenarios ---------------------------------------------------------------------------------------------

    END = ("finished", "attention", "stopped")

    def state(self):
        return str(self.ac.property("state"))

    def start(self):
        out.heading("4. RUN")
        # Convert waits for the look for other aspect ratios (controller._problems), so does this
        end = time.monotonic() + 60
        while self.ac.property("shapesState") == "looking" and time.monotonic() < end:
            self.pump(0.1)
        ok = self.ac.startRun()
        out(f"startRun() -> {ok}", stamp=True)
        if not ok:
            raise RuntimeError("startRun() refused (see the Auto Convert message above).")

    def run_to_end(self):
        self.loop_until(lambda: self.state() in self.END, "run to the end")

    def run_pause(self):
        """Pause the pause stage once it has run --pause-after seconds; a step over sooner: the next occurrence
        of that stage is paused at once. Returns True once "paused" was reached."""
        a = self.a
        want = a.pause_stage
        kind = "now" if self.scenario == "pause-now" else "soft"
        watch = {"index": None, "since": None, "immediate": a.pause_after <= 0, "late": []}

        def running_step():
            j = self.journal()
            if j is None:
                return None
            return next((s for s in j.steps() if s["status"] == "running"), None)

        def trigger():
            if self.state() in self.END:
                return True
            s = running_step()
            idx = watch["index"]
            if idx is not None and self.step_status.get(idx) == "done":
                watch["late"].append(idx)
                out(f"PAUSE CAME TOO LATE: step {idx} ({want}) was over before {a.pause_after:g} s; "
                    "the next occurrence of that stage is paused at once.", stamp=True)
                watch["index"] = watch["since"] = None
                watch["immediate"] = True
            if s is None or s["stage"] != want or self.state() != "running":
                return False
            if watch["index"] != s["index"]:
                watch["index"], watch["since"] = s["index"], time.time()
            return watch["immediate"] or time.time() - watch["since"] >= a.pause_after

        self.loop_until(trigger, f"waiting for {want} to run")
        self.pause["late"] = watch["late"]
        if self.state() in self.END:
            out(f"PAUSE NOT EXERCISED: the run reached {self.state()!r} before {want} could be paused.", stamp=True)
            self.pause["exercised"] = False
            return False
        s = running_step()
        self.pause.update({"exercised": True, "kind": kind, "index": s["index"], "stage": want,
                           "clips": list(s["clips"]), "t": time.time(),
                           "ran_for": time.time() - (watch["since"] or time.time()), "calls_before": len(self.calls)})
        out(f"PAUSE {'NOW' if kind == 'now' else '(soft)'} at {self._step_name(s)}, after "
            f"{self.pause['ran_for']:.1f} s running", stamp=True)
        (self.ac.pauseNow if kind == "now" else self.ac.pause)()
        self.loop_until(lambda: self.state() in ("paused",) + self.END, "waiting for paused")
        took = time.time() - self.pause["t"]
        self.pause["took"] = took
        self.pause["reached"] = self.state()
        out(f"PAUSE -> {self.state()!r} after {took:.1f} s", stamp=True)
        if self.state() != "paused":
            return False
        j = self.journal()
        done = [c for c in s["clips"] if j.clip_status(want, c)["status"] == "done"]
        pend = [c for c in s["clips"] if j.clip_status(want, c)["status"] == "pending"]
        other = [f"{c}={j.clip_status(want, c)['status']}" for c in s["clips"] if c not in done and c not in pend]
        self.pause.update({"done": done, "pending": pend})
        for stage in PL.CLIP_STAGES:
            self.done_before[stage] = {c for c in j.clips if j.clip_status(stage, c)["status"] == "done"}
        self.print_summary("journal summary at the pause")
        out(f"  {want} in this step: done {done}, pending {pend}" + (f", other {other}" if other else ""))
        busy = {st: self._real_busy(st) for st in self.adapters}
        out(f"  stages busy now: {[st for st, b in busy.items() if b] or 'none'}")
        self.tree("at the pause")
        d = self.dialog_state()
        out(f"  dialogs open now: " + (f"PromptDialog {d[1]!r}" if d[0] else "none"))
        return True

    def _real_busy(self, stage):
        ad = self.adapters.get(stage)
        try:
            return bool(ad._real_busy()) if ad is not None else False     # never is_busy(): it eats the first read
        except Exception:
            return False

    def check_redone(self, from_call=0):
        for rec in self.calls[from_call:]:
            done = self.done_before.get(rec["stage"], set())
            again = [c for c in rec["clips"] if c in done]
            launched_again = [c for c in (rec["launched"] or []) if c in done]
            if again or launched_again:
                self.redone.append((rec["stage"], again, launched_again))

    def run(self):
        self.setup_work()
        self.header()
        self.make_or_find_movie()
        self.build_app()
        self.set_options()
        self.speed_settings()
        if self.resuming:
            self.resume_facts()
        ready = self.run_checklist()
        if self.a.dry:
            self.result = "dry: checklist " + ("ready" if ready else "has failed rows")
            return 0 if ready else 2
        if not ready:
            self.result = "checklist failed"
            return 2
        out.heading("GPU")
        if not self.gpu_check():
            self.result = "error"
            self.reason = "the GPU is busy with another process"
            return 5
        self.start()
        sc = self.scenario
        if sc in ("pause-soft", "pause-now", "restart"):
            paused = self.run_pause()
            if paused and sc == "restart":
                self.result = "paused for restart"
                out("")
                out(f'RESUME WITH: --resume "{self.work}"')
                out(f'   i.e. {Path(sys.executable).name} {fwd(Path(__file__).relative_to(REPO))} '
                    f'--resume "{self.work}" --timeout {self.a.timeout:g}')
                return 10
            if paused:
                from_call = len(self.calls)
                out("RESUME", stamp=True)
                self.ac.resume()
                self.run_to_end()
                self.check_redone(from_call)
            elif self.state() not in self.END:
                self.run_to_end()
        else:
            self.run_to_end()
            if self.resuming:
                self.check_redone(0)
        st = self.state()
        self.reason = str(self.ac.property("reason"))
        if st == "attention":
            self.result = f"attention: {self.reason}"
            return 4
        if st == "finished":
            self.result = "finished"
            return 0 if self.complete() else 1
        self.result = st
        return 1

    def complete(self):
        j = self.journal()
        if j is None or not j.clips_known or not j.clips:
            return False
        merged = all(j.clip_status("merging", c)["status"] == "done" for c in j.clips)
        self.find_final()
        final_ok = bool(self.final_path) and P.is_complete(self.final_path)
        pause_ok = self.scenario not in ("pause-soft", "pause-now") or self.pause.get("exercised", False)
        return merged and final_ok and not self.redone and pause_ok

    # -- stopping well --------------------------------------------------------------------------------------------

    def dump_state(self, why):
        out.heading(f"STATE DUMP ({why})")
        try:
            out(f"  controller: state {self.ac.property('state')!r}, stage {self.ac.property('stage')!r}, "
                f"reason {self.ac.property('reason')!r}, busy {self.ac.property('busy')}")
            seq = self.ac.sequencer
            out(f"  sequencer: phase {getattr(seq, '_phase', '?')!r}, step {getattr(seq, '_index', '?')} "
                f"{getattr(seq, '_stage_id', '?')!r}, in hand {getattr(seq, '_in_hand', '?')}, "
                f"pause {getattr(seq, '_pause_kind', '?')!r}")
            for st, ad in self.adapters.items():
                try:
                    prob = ad.problem()
                except Exception as e:
                    prob = f"<{e}>"
                out(f"  {st:13} busy {self._real_busy(st)}  problem {prob!r}")
            d = self.dialog_state()
            out(f"  PromptDialog: {'OPEN ' + repr(d[1]) if d[0] else 'closed'} ({d[2]} waiting)")
        except Exception:
            out(traceback.format_exc())
        try:
            self.print_summary()
            self.tree(why)
        except Exception:
            out(traceback.format_exc())

    def stop_and_wait(self):
        if self.ac is None:
            return
        try:
            if self.ac.property("busy") or any(self._real_busy(s) for s in self.adapters):
                out("stop() and waiting up to 60 s for every stage to go idle", stamp=True)
                self.ac.stop()
                idle = self.loop_until(lambda: not any(self._real_busy(s) for s in self.adapters), "stop",
                                       own_timeout=60, use_deadline=False)
                out(f"stages idle: {idle}" + ("" if idle else " -- a job may still be on the GPU: "
                                              + str([s for s in self.adapters if self._real_busy(s)])), stamp=True)
        except Exception:
            out(traceback.format_exc())

    # -- 7. the report ------------------------------------------------------------------------------------------

    def find_final(self):
        if self.final_path:
            return self.final_path
        fa = self.adapters.get("final")
        res = getattr(fa, "result", {}) or {}
        outs = [o for o in res.get("outputs") or [] if o]
        if not outs and os.path.isdir(self.project):
            outs = [os.path.join(self.project, f) for f in os.listdir(self.project)
                    if " - 3D " in f and os.path.splitext(f)[1].lower() in (".mkv", ".mp4", ".mov")]
        self.final_path = fwd(outs[0]) if outs else ""
        return self.final_path

    def report(self, code):
        sections = [self.r_result, self.r_summary, self.r_calls, self.r_outputs, self.r_final, self.r_disk,
                    self.r_assumptions]
        for fn in sections:
            try:
                fn(code)
            except Exception:
                out(f"(this section failed: {traceback.format_exc()})")

    def r_result(self, code):
        out.heading("RESULT")
        out(f"RESULT: {self.result}")
        out(f"exit code {code}: {EXIT_MEANING.get(code, '?')}")
        out(f"elapsed {self.elapsed() / 60:.1f} min")
        if self.pause:
            p = self.pause
            if p.get("exercised"):
                out(f"pause: {p['kind']} at step {p['index']} ({p['stage']}) after {p['ran_for']:.1f} s running; "
                    f"-> {p.get('reached')!r} in {p.get('took', 0):.1f} s; done then {p.get('done')}, "
                    f"pending {p.get('pending')}")
            else:
                out("pause: NOT EXERCISED")
            if p.get("late"):
                out(f"pause came too late for step(s) {p['late']}")
        if self.scenario in ("pause-soft", "pause-now", "resume"):
            out("clips already done that were started again: "
                + ("; ".join(f"{s}: asked {a}, launched {l}" for s, a, l in self.redone) if self.redone else "none"))
        if self.qml_warnings:
            out(f"QML warnings: {len(self.qml_warnings)} (first: {self.qml_warnings[0][:200]})")

    def r_summary(self, code):
        out.heading("JOURNAL SUMMARY")
        self.print_summary()

    def r_calls(self, code):
        out.heading("ADAPTER START CALLS (in order)")
        if not self.calls:
            out("  none in this process")
        for i, rec in enumerate(self.calls, 1):
            out(f"  {i:2}. {time.strftime('%H:%M:%S', time.localtime(rec['t']))} {rec['stage']:13} asked "
                f"{rec['clips']} launched {rec['launched'] if rec['launched'] is not None else '-'}"
                + (f" busy after {rec['busy_after']:.1f} s" if rec["busy_after"] is not None else "")
                + (f" problem: {rec['problem']}" if rec["problem"] else ""))
        j = self.journal()
        if j is None or not self.calls:
            return
        ok, text = self.order_check(j)
        label = "groups order" if self.a.order == "groups" or j.options.order == "groups" else "per-stage order"
        out(f"  {label}: {'CONFIRMED' if ok else 'DENIED'} -- {text}")

    def order_check(self, j):
        """The starts as occurrences (consecutive calls of one stage are one step: a retry, or a pause and its
        resume) matched in order against the run's planned steps."""
        steps = j.steps()
        occ = []
        for rec in self.calls:
            if occ and occ[-1]["stage"] == rec["stage"]:
                occ[-1]["clips"] |= set(rec["clips"])
            else:
                occ.append({"stage": rec["stage"], "clips": set(rec["clips"])})
        pi, matched = 0, []
        for o in occ:
            while pi < len(steps) and not (steps[pi]["stage"] == o["stage"] and o["clips"] <= set(steps[pi]["clips"])):
                pi += 1
            if pi >= len(steps):
                return False, (f"a start of {o['stage']} {sorted(o['clips'])} comes out of the plan's order "
                               f"(after {len(matched)} matching steps)")
            matched.append(steps[pi])
            pi += 1
        groups = sorted({s["group"] for s in matched if s["group"]})
        seq = " ".join(f"{s['stage'][:5]}{('/g' + str(s['group'])) if s['group'] else ''}" for s in matched)
        if j.options.order == "groups":
            text = f"{len(matched)} starts matched the plan group by group (groups {groups}): {seq}"
        else:
            text = f"{len(matched)} starts matched the plan stage by stage: {seq}"
        if not self.resuming and self.scenario != "resume":
            unmatched = [s for s in steps if s not in matched and s["stage"] in PL.CLIP_STAGES
                         and any(j.clip_status(s["stage"], c)["status"] == "done" for c in s["clips"])]
            if unmatched:
                return False, text + f"; but {len(unmatched)} step(s) with done clips were never started here: " \
                    + ", ".join(self._step_name(s) for s in unmatched)
        return True, text

    def r_outputs(self, code):
        out.heading("EXPECTED OUTPUTS PER CLIP (project.clip_outputs)")
        j = self.journal() or (J.Journal.load(self.project) if J.Journal.exists(self.project) else None)
        if j is None or not j.clips_known:
            out("  (no clip list)")
            return
        ix = P.ClipIndex(self.project)
        for c in j.clips:
            outs = P.clip_outputs(self.project, c, ix)
            out(f"  {c}")
            for k in ("source", "source_failed", "depth", "sidecar", "hires", "lowres", "inpainted", "merged"):
                pth = outs[k]
                n = size_of(pth)
                state = "-" if not pth else ("exists" if n is not None else "MISSING")
                if k == "source_failed" and not pth:
                    state = "- (good)"
                out(f"    {k:13} {state:8} {human(n) if n is not None else '':>10}  {pth}")

    def rel(self, p):
        """`p` relative to the project folder, for short evidence lines."""
        if not p:
            return "-"
        try:
            return fwd(os.path.relpath(p, self.project))
        except ValueError:
            return fwd(p)

    def counted(self, path, facts):
        """`facts` with frames as ffprobe -count_frames counts them (as probed when that fails)."""
        if not facts:
            return facts
        n = count_frames(path)
        return dict(facts, frames=n, frames_probed=facts.get("frames")) if n is not None else facts

    def movie_counted(self):
        if getattr(self, "_movie_counted", None) is None:
            self._movie_counted = self.counted(self.movie, self.movie_facts or {}) or {}
        return self._movie_counted

    def r_final(self, code):
        out.heading("FINAL VIDEO")
        path = self.find_final()
        fa = self.adapters.get("final")
        res = getattr(fa, "result", {}) or {}
        if res:
            out(f"  Merge All's result: { {k: v for k, v in res.items() if k != 'outputs'} }")
        if not path:
            out("  none found")
            return
        f = self.counted(path, PF.probe_source(path))
        self.final_facts = f
        out(f"  path      {path}  ({human(size_of(path))})")
        if not f:
            out("  ffprobe can't read it")
            return
        m = self.movie_counted()
        out(f"  video     {f['width']} x {f['height']}, {f['fps']:.3f} fps, {f['frames']} frames (counted; "
            f"the header says {f.get('frames_probed', '?')}), {f['duration']:.3f} s")
        out(f"  movie     {m.get('width')} x {m.get('height')}, {m.get('frames')} frames (counted), "
            f"{m.get('duration', 0):.3f} s")
        if m.get("frames"):
            diff = f["frames"] - m["frames"]
            out(f"  length    {diff:+d} frame(s) against the test movie" + ("" if diff == 0 else "  <-- differs"))
        out(f"  audio     {'yes' if f['has_audio'] else 'NO'}")
        if m.get("width"):
            out(f"  width     {f['width']} = {f['width'] / m['width']:.2f} x the movie's (Full SBS = 2.00)")

    def r_disk(self, code):
        out.heading("DISK CALIBRATION (a rough check only: speed settings and a synthetic movie)")
        m = self.movie_facts or {}
        w, h, n = int(m.get("width") or W), int(m.get("height") or H), int(m.get("frames") or self.movie_frames)
        j = self.journal() or (J.Journal.load(self.project) if J.Journal.exists(self.project) else None)
        if j is None or not os.path.isdir(self.project):
            out("  nothing to measure")
            return
        opts = j.options
        sp = self.objs.get("Splatting")
        dual = True
        try:
            dual = bool(sp._map.value("dual_output"))
        except Exception:
            pass
        panels = 2 if dual else 4
        ix = P.ClipIndex(self.project)
        dirs = ix.dirs

        def videos(folder, must=""):
            return [p for name, p in ix.listing(folder) if must in name]

        measured = {
            "source_clips": [p for _s, _n, p in P.scene_clips(self.project, opts.source)],
            "depth_maps": videos(dirs["depth"], "_depth"),
            "splats_hires": videos(os.path.join(dirs["splats"], "hires")),
            "splats_lowres": videos(os.path.join(dirs["splats"], "lowres")),
            "inpainted": videos(dirs["inpainted"]),
            "merged": videos(dirs["merged"]),
            "final": [self.find_final()] if self.find_final() else [],
        }
        src = float(w) * h
        lh = float(INPAINT_HEIGHT)
        basis = {"source_clips": src, "depth_maps": src, "splats_hires": src * panels,
                 "splats_lowres": lh * lh * D.LOWRES_ASPECT * panels, "inpainted": src * 2, "merged": src * 2,
                 "final": src * 2}
        out(f"  basis as disk.estimate counts it: {w}x{h} source, {n} frames, {panels} panels, low-res height "
            f"{int(lh)} at {D.LOWRES_ASPECT}:1")
        out(f"  {'item':14} {'files':>5} {'measured':>11} {'pixels x frames':>22} {'bpp measured':>13} "
            f"{'RATES':>7} {'ratio':>7}")
        total = 0
        for item in D.ITEMS:
            if item == "checkpoints":
                out(f"  {item:14} {'-':>5} {'not measured':>11} {'':>22} {'':>13} {D.RATES[item]:7.2f} {'-':>7}"
                    "  (DepthCrafter removes it once the map is saved)")
                continue
            files = [p for p in measured.get(item, []) if p and os.path.isfile(p)]
            b = sum(size_of(p) or 0 for p in files)
            total += b
            px = basis[item]
            bpp = b * 8.0 / (px * n) if px and n else 0.0
            rate = D.RATES[item]
            out(f"  {item:14} {len(files):5} {human(b):>11} {f'{int(px):,} x {n}':>22} {bpp:13.4f} {rate:7.2f} "
                f"{(bpp / rate if rate else 0):7.3f}")
        est = D.estimate(w, h, n, order=opts.order, group_size=opts.group_size, clips=len(j.clips),
                         keep_intermediates=True, inpaint_height=int(lh), panels=panels)
        no_ckpt = est["total_written"] - est["checkpoints"]
        out(f"  disk.estimate total_written {human(est['total_written'])} (without checkpoints {human(no_ckpt)}); "
            f"measured {human(total)}; estimate / measured = {(no_ckpt / total if total else 0):.2f}")
        out("  These numbers come from tiny speed settings on a synthetic movie; they only show whether RATES are in "
            "the right range, not what a real film takes.")

    # -- ASSUMPTIONS ------------------------------------------------------------------------------------------

    def r_assumptions(self, code):
        out.heading("ASSUMPTIONS (the adapters' as far as this run shows them)")
        rows = [
            ("Scene Cut, Whole Movie with Split into chapters off, writes its clips flat into the project's "
             "Source Clips as <movie>-Scene-NNN.mp4", self.a_flat),
            ("Scene Cut's \"Done! Found N scenes\" reaches the adapter while it drives (its record is written, "
             "N = the clips found)", self.a_done),
            ("A stage that is started is seen busy at once: no \"didn't start\" retry, no START_TIMEOUT wait, no "
             "GpuJobs refusal", self.a_busy),
            ("Each stage's own input list holds the clips by name: every clip asked for is launched "
             "(nothing lost in _map_clips)", self.a_lists),
            ("DepthCrafter writes <clip>_depth.mp4 and moves each source into Source Clips/finished; "
             "clip_outputs still finds both", self.a_dc),
            ("DepthCrafter's prompts come while the adapter drives, with titles it knows, and are answered at once",
             self.a_prompts),
            ("No dialog is left open in the window by the unattended run (open item 3: the pages' own dialogs)",
             self.a_dialogs),
            ("Prepare writes a FULL sidecar beside each depth map (<clip>_depth.fssidecar, convergence_plane) "
             "and its record", self.a_prepare),
            ("Splatting reads that sidecar (the sidecar read path): it is where clip_outputs says and keeps "
             "Prepare's convergence", self.a_sidecar_read),
            ("Splatting's startOnly runs only the clips handed to it and writes both a hi-res and a low-res splat",
             self.a_splat),
            ("A pause finishes (soft) or cuts off (now) the clip in hand, reaches \"paused\", and the resume "
             "redoes nothing that was done", self.a_pause),
            ("Inpainting V1 takes the low-res splats by splat_base and writes <clip>_<w>_inpainted_*",
             self.a_inpaint),
            ("Merging finds every clip's original (no missingOriginals) and writes <clip>_<w>_merged_*",
             self.a_merge),
            ("The final join (Merge All over Merged, the movie's soundtrack) makes one video as long as the movie, "
             "with audio", self.a_final),
        ]
        for i, (text, fn) in enumerate(rows, 1):
            try:
                status, evidence = fn()
            except Exception as e:
                status, evidence = "NOT OBSERVED", f"(couldn't be judged: {e})"
            out(f"  {i:2}. {status:12} {text}")
            out(f"      evidence: {evidence or '(none given: a bug in this harness)'}")

    def _snaps(self, stage):
        return [s for s in self.snaps if s["stage"] == stage]

    def a_flat(self):
        sc = self._snaps("scenecut")
        if not sc:
            return "NOT OBSERVED", "Scene Cut didn't finish in this process"
        s = sc[0]
        src = P.wanted_dirs(self.project)["source"]
        found = s.get("scene") or []
        if not found:
            return "CONTRADICTED", f"no <movie>-Scene-NNN.mp4 in {src} after Scene Cut (folders there: {s.get('src_dirs')})"
        parents = sorted({fwd(os.path.dirname(p)) for _c, _n, p in found})
        flat = all(key(p) == key(src) for p in parents)
        extra = [d for d in s.get("src_dirs", []) if d.lower() not in ("finished", "failed")]
        text = (f"{len(found)} clips ({self.a.scenes if not self.resuming else '?'} scenes in the movie) in "
                f"{parents}; other folders in Source Clips: {extra or 'none'}")
        return ("CONFIRMED" if flat and not extra else "CONTRADICTED"), text

    def a_done(self):
        sc = self._snaps("scenecut")
        if not sc:
            return "NOT OBSERVED", "Scene Cut didn't finish in this process"
        rec = sc[0].get("sc_record")
        found = len(sc[0].get("scene") or [])
        dones = [n for n in self.notes if n[1] == "SceneCut" and "Done!" in n[5]]
        if not rec:
            return "CONTRADICTED", f"no .autoconvert_scenecut.json; Scene Cut said Done! {len(dones)} time(s)"
        ok = int(rec.get("scenes") or 0) == found and key(rec.get("movie")) == key(self.movie)
        return ("CONFIRMED" if ok else "CONTRADICTED"), f"record {rec}; clips found {found}; Done! notes {len(dones)}"

    def a_busy(self):
        retries = [m for _l, _n, m in self.seq_logs if "didn't start" in m]
        refused = [m for _l, _n, m in self.seq_logs if "is running; wait" in m or "is already running" in m]
        slow = [(r["stage"], round(r["busy_after"], 1)) for r in self.calls if r["busy_after"] is not None
                and r["busy_after"] > 5.0]
        if not self.calls:
            return "NOT OBSERVED", "no stage was started"
        delays = [r["busy_after"] for r in self.calls if r["busy_after"] is not None]
        text = (f"{len(self.calls)} starts; seen running after at most {max(delays) if delays else 0:.1f} s; "
                f"retries {retries or 'none'}; refusals {refused or 'none'}; slow (>5 s) {slow or 'none'}")
        return ("CONFIRMED" if not retries and not refused and not slow else "CONTRADICTED"), text

    def a_lists(self):
        lost = [(r["stage"], r["problem"]) for r in self.calls if r["problem"].startswith("None of the")]
        warn = [m for l, n, m in self.seq_logs if "not in" in m and n.endswith("adapters")]
        short = [(r["stage"], len(r["clips"]), len(r["launched"])) for r in self.calls
                 if r["launched"] is not None and len(r["launched"]) < len(r["clips"])
                 and r["stage"] in PL.CLIP_STAGES]
        if not any(r["stage"] in PL.CLIP_STAGES for r in self.calls):
            return "NOT OBSERVED", "no clip stage was started"
        text = (f"lost: {lost or 'none'}; adapter warnings: {warn or 'none'}; launched fewer than asked "
                f"(those already done are left out on purpose): {short or 'none'}")
        return ("CONFIRMED" if not lost and not warn else "CONTRADICTED"), text

    def a_dc(self):
        snaps = self._snaps("depthcrafter")
        if not snaps:
            return "NOT OBSERVED", "no DepthCrafter step finished in this process"
        dc = self.objs.get("DepthCrafter")
        moves = bool(dc._map.value("move_to_finished")) if dc is not None else True
        ix = P.ClipIndex(self.project)
        bad, ok, where = [], [], set()
        for s in snaps:
            for c in s["clips"]:
                if s["status"].get(c) != "done":
                    continue
                o = P.clip_outputs(self.project, c, ix)     # now: after the later stages' "finished" moves too
                moved = "/finished/" in (fwd(o["source"]) + "/").lower()
                if not P.is_complete(o["depth"]) or not o["source"] or (moves and not moved):
                    bad.append(f"{c}: depth {self.rel(o['depth'])}, source {self.rel(o['source'])}")
                else:
                    ok.append(c)
                    where.add(f"depth in {self.rel(os.path.dirname(o['depth']))}, "
                              f"source in {self.rel(os.path.dirname(o['source']))}")
        text = (f"move_to_finished {moves}; clip_outputs finds the depth map and the moved source for {len(ok)} "
                f"clip(s) {ok} ({'; '.join(sorted(where)) or '-'}); not as assumed {bad or 'none'}")
        return ("CONFIRMED" if ok and not bad else "CONTRADICTED"), text

    def a_prompts(self):
        dca = self.adapters.get("depthcrafter")
        answered = list(getattr(dca, "answered", []) or [])
        if not self.prompts and not answered:
            return "NOT OBSERVED", ("DepthCrafter asked nothing (as expected in a fresh run; a pause in DepthCrafter "
                                    "should bring a Resume prompt on the restart)")
        unknown = [t for _t, t, _c in self.prompts if t not in DC_ANSWERS]
        text = f"asked {[t for _t, t, _c in self.prompts]}; answered {answered}; unknown titles {unknown or 'none'}"
        ok = not unknown and len(answered) >= len(self.prompts)
        return ("CONFIRMED" if ok else "CONTRADICTED"), text

    def a_dialogs(self):
        d = self.dialog_state()
        text = (f"PromptDialog opened {len(self.dialog_opens)} time(s): {self.dialog_opens or 'never'}; at the end "
                f"{'OPEN ' + repr(d[1]) + f' (+{d[2]} waiting)' if d[0] else 'closed'}. (Only pages QML has "
                "loaded can open one: offscreen, a page never shown may not have.)")
        return ("CONFIRMED" if not self.dialog_opens else "CONTRADICTED"), text

    def a_prepare(self):
        snaps = self._snaps("prepare")
        if not snaps:
            return "NOT OBSERVED", "no Prepare step finished in this process"
        bad, ok = [], []
        for s in snaps:
            rec = s.get("prepared") or {}
            for c in s["clips"]:
                if s["status"].get(c) != "done":
                    continue
                o, side = s["outs"][c], (s.get("sidecars") or {}).get(c)
                entry = rec.get(c) or {}
                beside = o["sidecar"] and o["depth"] and key(os.path.dirname(o["sidecar"])) == key(os.path.dirname(o["depth"]))
                if side and "convergence_plane" in side and entry and beside \
                        and abs(float(side["convergence_plane"]) - float(entry.get("convergence", -1))) < 1e-6:
                    ok.append(f"{c} {float(side['convergence_plane']):.3f} ({len(side)} keys)")
                else:
                    bad.append(f"{c}: sidecar {o['sidecar'] or '-'} {'read' if side else 'MISSING'}, record "
                               f"{'yes' if entry else 'no'}")
        return ("CONFIRMED" if ok and not bad else "CONTRADICTED"), f"fine {ok}; not as assumed {bad or 'none'}"

    def a_sidecar_read(self):
        snaps = self._snaps("splatting")
        if not snaps:
            return "NOT OBSERVED", "no Splatting step finished in this process"
        # Observed through what Splatting wrote: the sidecar (wherever clip_outputs finds it now) holds Prepare's
        # convergence_plane and Auto 3D's max_disparity (+ auto_estimate.auto_strength), and each hi-res splat's
        # <splat>.shift.json shift_px[0] is proportional to convergence_plane x max_disparity across the clips.
        rec = (read_json(self.adapters["prepare"].record_path) or {}).get("clips") or snaps[-1].get("prepared") or {}
        j = self.journal() or (J.Journal.load(self.project) if J.Journal.exists(self.project) else None)
        auto = (j.options.strength_mode == "auto") if j is not None else True
        ix = P.ClipIndex(self.project)
        rows, bad, done = [], [], []
        for s in snaps:
            done += [c for c in s["clips"] if s["status"].get(c) == "done" and c not in done]
        for c in done:
            o = P.clip_outputs(self.project, c, ix)
            entry = rec.get(c) or {}
            side = read_json(o["sidecar"]) if o["sidecar"] else None
            if not P.is_complete(o["hires"]):
                bad.append(f"{c}: no hi-res splat")
                continue
            if not side:
                bad.append(f"{c}: no sidecar at {self.rel(o['sidecar'])}")
                continue
            conv, disp = side.get("convergence_plane"), side.get("max_disparity")
            strength = (side.get("auto_estimate") or {}).get("auto_strength") if isinstance(side.get("auto_estimate"), dict) else None
            shift = read_json(os.path.splitext(o["hires"])[0] + ".shift.json") or {}
            px = (shift.get("shift_px") or [None])[0]
            why = []
            if not isinstance(conv, (int, float)):
                why.append("no convergence_plane")
            elif not entry:
                why.append("no Prepare record entry")
            elif abs(float(conv) - float(entry.get("convergence", -2))) > 1e-6:
                why.append(f"convergence_plane {conv} but Prepare wrote {entry.get('convergence')}")
            if not isinstance(disp, (int, float)) or not disp:
                why.append("no max_disparity")
            if auto and not isinstance(strength, dict):
                why.append("no auto_estimate.auto_strength")
            if not isinstance(px, (int, float)):
                why.append(f"no shift_px in {self.rel(os.path.splitext(o['hires'])[0] + '.shift.json')}")
            if not why and float(conv) * float(disp) == 0:
                why.append("convergence x disparity is 0")
            if why:
                bad.append(f"{c}: " + ", ".join(why))
                continue
            rows.append((c, float(conv), float(disp), float(px), float(px) / (float(conv) * float(disp))))
        ratios = [r[4] for r in rows]
        spread = (max(ratios) / min(ratios) - 1) if ratios and min(ratios) > 0 else None
        text = ("; ".join(f"{c}: {cv:.3f} x {d:.1f} -> {px:.2f} px (ratio {r:.4f})" for c, cv, d, px, r in rows)
                or "no clip to judge")
        text += (f"; the ratios agree within {spread * 100:.2f} % (2 % allowed)" if spread is not None else "")
        text += f"; Auto 3D {'on' if auto else 'off'}; not as assumed {bad or 'none'}"
        if bad:
            return "CONTRADICTED", text
        if len(rows) < 2 or spread is None:
            return "NOT OBSERVED", text + " (proportionality needs two clips or more)"
        return ("CONFIRMED" if spread <= 0.02 else "CONTRADICTED"), text

    def a_splat(self):
        snaps = self._snaps("splatting")
        if not snaps:
            return "NOT OBSERVED", "no Splatting step finished in this process"
        bad, ok, early = [], [], []
        seen = set()
        ix = P.ClipIndex(self.project)
        for s in snaps:
            seen |= set(s["clips"])
            for c in s["clips"]:
                if s["status"].get(c) != "done":
                    continue
                o = P.clip_outputs(self.project, c, ix)     # now: Splats/*/finished after the later stages
                if P.is_complete(o["hires"]) and P.is_complete(o["lowres"]):
                    ok.append(c)
                else:
                    bad.append(f"{c}: hi-res {self.rel(o['hires'])}, low-res {self.rel(o['lowres'])}")
            for c, o in s["outs"].items():
                if c not in seen and (o["hires"] or o["lowres"]):
                    early.append(c)
        text = f"both splats {ok}; missing one {bad or 'none'}; splatted before their step {early or 'none'}"
        return ("CONFIRMED" if ok and not bad and not early else "CONTRADICTED"), text

    def a_pause(self):
        p = self.pause
        if self.scenario == "resume":
            text = f"resumed in a fresh process; started again although done: {self.redone or 'none'}"
            return ("CONFIRMED" if not self.redone else "CONTRADICTED"), text
        if not p:
            return "NOT OBSERVED", "no pause in this scenario"
        if not p.get("exercised"):
            return "NOT OBSERVED", "the pause never came (the stage was over too soon)"
        text = (f"{p['kind']} pause at {p['stage']} after {p['ran_for']:.1f} s -> {p.get('reached')!r} in "
                f"{p.get('took', 0):.1f} s; done {p.get('done')}, pending {p.get('pending')}; started again although "
                f"done: {self.redone or 'none'}")
        ok = p.get("reached") == "paused" and not self.redone
        return ("CONFIRMED" if ok else "CONTRADICTED"), text

    def _stage_outputs(self, stage, field):
        snaps = self._snaps(stage)
        if not snaps:
            return None
        bad, ok = [], []
        for s in snaps:
            for c in s["clips"]:
                if s["status"].get(c) != "done":
                    continue
                (ok if P.is_complete(s["outs"][c][field]) else bad).append(c)
        return ok, bad

    def a_inpaint(self):
        got = self._stage_outputs("inpainting", "inpainted")
        if got is None:
            return "NOT OBSERVED", "no Inpainting step finished in this process"
        ok, bad = got
        return ("CONFIRMED" if ok and not bad else "CONTRADICTED"), f"inpainted {ok}; missing {bad or 'none'}"

    def a_merge(self):
        got = self._stage_outputs("merging", "merged")
        if got is None:
            return "NOT OBSERVED", "no Merging step finished in this process"
        ok, bad = got
        text = f"merged {ok}; missing {bad or 'none'}; missingOriginals {len(self.missing_originals)} time(s)"
        return ("CONFIRMED" if ok and not bad and not self.missing_originals else "CONTRADICTED"), text

    def a_final(self):
        path = self.find_final()
        if not path:
            return ("NOT OBSERVED" if self.result != "finished" else "CONTRADICTED"), "no final video"
        f = self.final_facts or self.counted(path, PF.probe_source(path))
        m = self.movie_counted()
        if not f:
            return "CONTRADICTED", f"{path} can't be read"
        diff = f["frames"] - int(m.get("frames") or 0)
        ok = f["has_audio"] and abs(diff) <= 1
        return ("CONFIRMED" if ok else "CONTRADICTED"), (f"{os.path.basename(path)}: {f['frames']} frames counted "
                                                         f"({diff:+d} against the movie), audio "
                                                         f"{'yes' if f['has_audio'] else 'NO'}, {f['width']}x{f['height']}")

    # -- the end -------------------------------------------------------------------------------------------------

    def cleanup(self, code):
        if self.work is None or self.a.keep or code != 0:
            if self.work is not None:
                out(f"work folder kept: {self.work}")
            return
        if not (self.work / MARKER).is_file() or key(self.work.parent) != key(self.base):
            out(f"work folder kept (not one this harness made): {self.work}")
            return
        log_copy = self.base / f"{self.work.name}.log"
        try:
            shutil.copyfile(self.work / "run.log", log_copy)
        except OSError:
            pass
        out(f"full success: deleting the run's own work folder {self.work} (its log is kept as {log_copy})")
        if out._f is not None:
            out._f.close()
            out._f = None
        shutil.rmtree(self.work, ignore_errors=True)
        if self.work.exists():
            out(f"  some files couldn't be deleted (still open?); left in {self.work}")


def main():
    h = Harness(ARGS)
    code = 5
    try:
        code = h.run()
    except HarnessTimeout as e:
        h.result = "timeout"
        out(f"TIMEOUT after {h.elapsed() / 60:.1f} min ({e})", stamp=True)
        h.dump_state("timeout")
        h.stop_and_wait()
        code = 3
    except Exception:
        h.result = "error"
        out("HARNESS ERROR:")
        out(traceback.format_exc())
        if h.ac is not None:
            h.dump_state("harness error")
            h.stop_and_wait()
        code = 5
    same = RECORD_H0 == _sha(RECORD)
    if not same and code == 0:
        code = 1                             # the user's job record must never change
    if not ARGS.dry and h.ac is not None:
        h.report(code)
    out("")
    out(f"real last_jobs.json unchanged: {'yes' if same else 'NO'}")
    if ARGS.dry:
        out(f"DRY RESULT: {h.result}; exit code {code} "
            f"({'nothing failed' if code == 0 else EXIT_MEANING.get(code, '?')})")
    else:
        out(f"exit code {code}: {EXIT_MEANING.get(code, '?')}")
    h.cleanup(code)
    return code


_fixtures.exit_now(main())
