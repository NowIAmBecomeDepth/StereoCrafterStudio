"""A stand-in for h3_worker.py --serve (check_h3_tab.py): the same lines, no model. By the clip's name: "bad" fails,
"crash" ends the process, "slow" hangs with a child process running; else a 16-bit FFV1 where frame k is the ramp
0..1 across the width, times (k + 1) / frames."""
import json, os, subprocess, sys, time
import numpy as np


def say(event, **kw):
    print("@H3 " + json.dumps({"event": event, **kw}), flush=True)


log = os.environ["FAKE_H3_LOG"]
with open(log, "a") as f:
    f.write(json.dumps({"start": sys.argv[1:], "pid": os.getpid()}) + "\n")
print("some ComfyUI chatter", flush=True)
say("ready")
say("loaded", seconds=0.1)
W, H = 128, 64
for line in sys.stdin:
    job = json.loads(line)
    if "--upscale" in sys.argv:             # the 2x step alone: each pixel of the 1x map four times
        n, (w, h) = job["limit"], map(int, subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height",
            "-of", "csv=p=0", job["depth"]], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip().split(","))
        say("progress", done=0, total=n, stage="2x", elapsed_s=0)
        if os.environ.get("FAKE_H3_HANG"):
            time.sleep(300)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", job["depth"], "-fps_mode", "passthrough", "-vf",
                        f"scale={2 * w}:{2 * h}:flags=neighbor", "-c:v", "ffv1", "-pix_fmt", "gray16le", job["out"]], check=True, stdin=subprocess.DEVNULL)
        os.remove(job["depth"])
        say("progress", done=n, total=n, stage="2x", elapsed_s=0.1)
        say("done", path=job["out"], frames=n, width=2 * w, height=2 * h, windows=0, joins=[], seconds=0.1)
        continue
    name = os.path.basename(job["clip"])
    n = int(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames", "-of",
                            "csv=p=0", job["clip"]], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout)
    if job["limit"] > 0:
        n = min(n, job["limit"])
    say("progress", done=0, total=n, stage="depth", window=0)
    if name.startswith("bad"):
        say("failed", text="made to fail", oom=True); continue
    if name.startswith("crash"):
        print("last words", flush=True); os._exit(7)
    open(os.path.splitext(job["out"])[0] + ".part.mkv", "wb").close()
    if name.startswith("slow"):
        kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
        with open(log, "a") as f:
            f.write(json.dumps({"kid": kid.pid}) + "\n")
        time.sleep(300)
    ramp = np.tile(np.linspace(0, 1, W), (H, 1))
    data = b"".join((ramp * (k + 1) / n * 65535 + 0.5).astype("<u2").tobytes() for k in range(n))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray16le", "-s", f"{W}x{H}", "-r",
                    "24000/1001", "-i", "-", "-c:v", "ffv1", "-pix_fmt", "gray16le", job["out"]], input=data, check=True)
    os.remove(os.path.splitext(job["out"])[0] + ".part.mkv")
    say("part", window=1, windows=2, share=0.5, what="Depth model"); time.sleep(float(os.environ.get("FAKE_H3_PART", 0)))
    say("progress", done=n // 2, total=n, stage="depth", window=1); say("progress", done=n, total=n, stage="depth", window=2)
    if "--two-x" in sys.argv:
        say("progress", done=n // 2, total=n, stage="2x", elapsed_s=2.0); say("progress", done=n, total=n, stage="2x", elapsed_s=2.0)
    say("done", path=job["out"], frames=n, width=W, height=H, windows=2, joins=[n // 2] if name.startswith("e") else [], seconds=0.1)
