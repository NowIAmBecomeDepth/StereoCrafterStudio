"""Meta Quest (studio/quest_display.py), with no runtime: its OpenXR structures against
pyopenxr's (size, every field's offset, the structure type numbers) -- the calls are ctypes,
so a layout slip would hand the runtime garbage -- and the loader's exports all bind.
Skipped without pyopenxr.
"""

from __future__ import annotations

import ctypes
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import studio.tests  # noqa: E402,F401  -- the data redirect first: tests never touch the user's data
from studio import quest_display as Q  # noqa: E402

try:
    import xr  # noqa: E402
except ImportError:                       # pragma: no cover
    xr = None

ALIAS = {"Pose": "Posef", "Quat": "Quaternionf", "Vec3": "Vector3f", "Vec2": "Vector2f"}


def _ours():
    for name in dir(Q):
        obj = getattr(Q, name)
        if (isinstance(obj, type) and issubclass(obj, ctypes.Structure) and obj is not ctypes.Structure
                and not name.startswith("_") and name not in ("LUID",)):
            yield name, obj


def _offsets(cls, skip=("type", "next", "_type", "_next")):
    out = []
    for c in reversed(cls.__mro__):
        out += [getattr(cls, f[0]).offset for f in c.__dict__.get("_fields_", []) if f[0] not in skip]
    return out


@unittest.skipIf(xr is None, "pyopenxr not installed")
class StructsTest(unittest.TestCase):
    def test_layouts_match_pyopenxr(self):
        checked = 0
        for name, ours in _ours():
            theirs = getattr(xr, ALIAS.get(name, name), None)
            if not (isinstance(theirs, type) and issubclass(theirs, ctypes.Structure)):
                continue
            with self.subTest(name):
                self.assertEqual(ctypes.sizeof(ours), ctypes.sizeof(theirs))
                self.assertEqual(_offsets(ours), _offsets(theirs))
                if hasattr(ours, "_stype"):
                    try:
                        their_type = int(theirs().type)
                    except TypeError:             # (pyopenxr's D3D11 requirements want a LUID)
                        continue
                    self.assertEqual(ours._stype, their_type)
            checked += 1
        self.assertGreaterEqual(checked, 45)

    def test_the_loader_binds(self):
        path = Q.loader_path()
        self.assertTrue(path and path.endswith("openxr_loader.dll"), path)
        Q.OpenXR(path)                         # every export it uses is there (no runtime is started)


class DivergenceTest(unittest.TestCase):
    def test_the_limit_shrinks_as_the_screen_grows(self):
        tv = Q.divergence(1.44, 2.5, 0.063, 1920)
        self.assertAlmostEqual(tv["limit_pct"], 4.375)
        self.assertAlmostEqual(tv["limit_px"], 84.0)
        self.assertAlmostEqual(tv["mm_per_px"], 0.75)
        self.assertAlmostEqual(tv["angle"], 32.15, places=1)
        cinema = Q.divergence(12.0, 15.0, 0.063, 1920)
        self.assertAlmostEqual(cinema["limit_pct"], 0.525)
        self.assertEqual(tv["verdict"], "")             # no clip's background: no verdict

    def test_verdicts(self):
        self.assertEqual(Q.divergence(1.44, 2.5, 0.063, 1920, 1.5)["verdict"], "fine")
        self.assertEqual(Q.divergence(1.44, 2.5, 0.063, 1920, 4.0)["verdict"], "close")     # 91%
        self.assertEqual(Q.divergence(1.44, 2.5, 0.063, 1920, 4.5)["verdict"], "diverges")
        n = Q.divergence(12.0, 15.0, 0.063, 1920, 1.5)
        self.assertEqual(n["verdict"], "diverges")
        self.assertAlmostEqual(n["ratio"], 1.5 / 0.525)

    def test_unknowns(self):
        n = Q.divergence(1.44, 2.5, 0, 0)                # no IPD yet, no frame
        self.assertAlmostEqual(n["limit_pct"], Q.IPD_DEFAULT / 1.44 * 100)
        self.assertEqual(n["limit_px"], 0.0)
        screen, clip = Q.readout_text(n, Q.IPD_DEFAULT, False)
        self.assertIn("(assumed)", screen)
        self.assertNotIn(" px)", screen)
        self.assertEqual(clip, "")


class NamesTest(unittest.TestCase):
    def test_runtime_label(self):
        self.assertEqual(Q.runtime_label(r"C:\Program Files\Meta Horizon\Support\oculus-runtime\oculus_openxr_64.json"),
                         "Meta Quest Link")
        self.assertEqual(Q.runtime_label(r"C:\Steam\steamapps\common\SteamVR\steamxr_win64.json"), "SteamVR")
        self.assertEqual(Q.runtime_label(r"C:\VirtualDesktop\vdxr\virtualdesktop-openxr.json"), "Virtual Desktop")
        self.assertEqual(Q.runtime_label(None), "")


if __name__ == "__main__":
    unittest.main()
