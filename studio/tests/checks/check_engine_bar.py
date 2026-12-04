"""A TensorRT engine build on the pages (user, 2026-11-20: "a loading bar for all tensor rt engine creations in
the console and the main page"), in the real app offscreen: its text and bar in every stage page's ActionBar (shown
while that page's job runs) and in the Depth Map Editor's status line; both gone when the build ends.

    python check_engine_bar.py
"""
import io
from contextlib import redirect_stdout
from _send_back_rig import *
from core.common import trt_progress as P

def texts(name):
    return [str(o.property("text")) for o in find_all(win.contentItem(), lambda c: c.objectName() == name)]

pump(1.0)
n_rows = len(find_all(win.contentItem(), lambda c: c.objectName() == "engineBuildRow"))
check("an engine row in the ActionBars", n_rows >= 1, str(n_rows))
check("...hidden while no page is busy", not any(o.property("visible") for o in
      find_all(win.contentItem(), lambda c: c.objectName() == "engineBuildRow")))
with redirect_stdout(io.StringIO()):
    P.begin("UNet", "svd_unet.engine")
    P.update(phase="Building engine", fraction=0.42)
pump(0.5)
t = texts("engineBuildText")
check("the ActionBars' text names the build and its percent",
      t and all("UNet" in s and "42%" in s for s in t), str(t[:2]))
d = texts("deStatus")
check("the Depth Map Editor's status line shows it", d and "UNet" in d[0] and "42%" in d[0], str(d))
with redirect_stdout(io.StringIO()):
    P.end()
pump(0.5)
check("...and both go back when it ends", all(s == "" for s in texts("engineBuildText"))
      and not any("TensorRT" in s for s in texts("deStatus")), str(texts("deStatus")))
finish()
