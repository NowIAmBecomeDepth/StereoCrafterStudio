"""Every shader pack Studio ships carries Direct3D bytecode, not HLSL source (2026-12-10): with source only, Qt
compiles it on each new window's first frame -- liquid_backdrop took 7.2 s, so Open Console showed a white window for
~8 s (Liquid Glass on) and Studio's own window started that much later. Built with qsb -c (shaders/README.md)."""
import subprocess
import unittest
from pathlib import Path

import studio.tests  # noqa: E402,F401  -- the settings and the job record go to a temp folder, before the project loads

REPO = Path(__file__).resolve().parents[2]
QSB = REPO / ".venv" / "Scripts" / "pyside6-qsb.exe"


class ShaderPacksTest(unittest.TestCase):
    def test_every_pack_has_dxbc(self):
        packs = sorted((REPO / "studio" / "qml").rglob("*.qsb"))
        self.assertTrue(packs, "no .qsb found")
        if not QSB.exists():
            self.skipTest("pyside6-qsb not in .venv")
        for p in packs:
            with self.subTest(pack=p.name):
                dump = subprocess.run([str(QSB), "-d", str(p)], capture_output=True, text=True, timeout=60).stdout
                self.assertTrue("DXBC 50" in dump, f"{p.name}: no DXBC -- rebuild it with qsb -c (shaders/README.md)")
                self.assertFalse("HLSL 50" in dump, f"{p.name}: HLSL source, compiled at run time on every new window")


if __name__ == "__main__":
    unittest.main()
