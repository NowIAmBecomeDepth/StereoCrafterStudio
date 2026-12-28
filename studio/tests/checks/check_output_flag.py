"""Offscreen: an Import from a job outside the chapters leaves Output a chapter's folder -- that Output box
is highlighted (amber border), and goes back once a folder is set in it (user, 2026-11-21).

    python studio/tests/checks/check_output_flag.py
"""
import sys
sys.argv = sys.argv[:1]
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _send_back_rig import *  # noqa: F401,F403
from studio import project_memory

sp = objs["Splatting"]
shell = objs["Shell"]


def output_box():
    boxes = [b for b in find_all(win.contentItem(), lambda c: c.property("key") == "output_splatted"
                                 and c.property("checkOutput") is not None)]
    return boxes[0] if boxes else None


show(2)
pump(0.8)
box = output_box()
check("Splatting's Output box is found", box is not None)
check("...not highlighted at first", box is not None and not box.property("checkOutput"))
sp._map.insert("output_splatted", "")
shell.setProperty("projectFolder", str(tmp).replace("\\", "/"))   # any project open
pump(0.5)
project_memory._set_check(sp, "output_splatted")                   # as an Import from a scratch job leaves it
pump(0.5)
check("...highlighted after the Import", bool(box.property("checkOutput")))
tint = box.property("background").property("color")
check("...tinted (not the plain field colour)", tint.alpha() < 255, tint.name(tint.NameFormat.HexArgb))
sp._map.setProperty("output_splatted", str(tmp / "mine").replace("\\", "/"))  # as the Browse dialog sets it
pump(0.5)
check("...and back once a folder is set in it", not box.property("checkOutput"))
check("no QML warnings", not warns, str(warns[:3]))
finish()
