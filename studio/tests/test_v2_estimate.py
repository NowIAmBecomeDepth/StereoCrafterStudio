"""Inpainting V2's time estimate (V2Estimate.qml) against a real batch (user, 2026-12-14: "v2 took 31 mins and the
estimator says 40, any way we can make it more accurate"): 5 clips at 1408x768 an eye -- 66, 177, 44, 34, 30 frames
-- Frames / chunk 93, overlap 10, 2 x 2 tiles at 96 px, 3 steps, MMGP + FP8 Math: 31 min 26 s start to finish
(studio_last_run.log). The old model said ~40 min. Also: the chunk plan is the engine's (177 frames = 93 + 53 + 53).
Loads the real QML offscreen; no torch, no user data.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

import studio.tests  # noqa: F401  -- the data redirect first: tests never touch the user's data

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
REPO = Path(__file__).resolve().parents[2]

QML = b"""
import QtQuick
import Studio
Item {
    property alias est: e
    QtObject {
        id: st
        property var frames_chunk: "93"
        property var frames_overlap: "10"
        property var tile_num: "2"
        property var tile_overlap: "96"
        property var inference_steps: "3"
        property var offload_mode: "MMGP streaming (int8)"
        property var use_fp8_matmul: true
        property var use_int8_matmul: false
    }
    V2Estimate {
        id: e
        st: st
        wan: null
        listSizes: ["1408x768", "1408x768", "1408x768", "1408x768", "1408x768"]
        listFrames: [66, 177, 44, 34, 30]
        listSkip: [false, false, false, false, false]
        clipSize: "1408x768"
        clipFrames: 177
    }
}
"""


class V2EstimateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QGuiApplication
        cls.app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])

    def _load(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlExpression
        eng = QQmlEngine()
        eng.addImportPath(str(REPO / "studio" / "qml"))
        comp = QQmlComponent(eng)
        comp.setData(QML, QUrl.fromLocalFile(str(REPO / "studio" / "qml" / "est_test.qml")))
        root = comp.create()
        self.assertIsNotNone(root, comp.errorString())
        QQmlEngine.setObjectOwnership(root, QQmlEngine.ObjectOwnership.CppOwnership)
        self._keep = (eng, comp, root)

        def ev(expr):
            v = QQmlExpression(eng.rootContext(), root, expr).evaluate()
            return v[0] if isinstance(v, tuple) else v
        return eng, root, ev

    def test_this_pcs_speed(self):
        eng, root, ev = self._load()
        batch, was, one = ev("est.batchSec"), ev("est.listSeconds"), ev("est.seconds")
        self.assertFalse(ev("est.rough"))
        ev("est.speeds = ({ v2: { scale: 0.5, rough: true } })")
        self.assertAlmostEqual(ev("est.seconds"), one / 2, delta=0.1)
        self.assertAlmostEqual(ev("est.listSeconds"), (was - batch) / 2 + batch, delta=0.1)
        self.assertTrue(ev("est.rough"))

    def test_the_real_batch(self):
        eng, root, ev = self._load()
        minutes = ev("est.listSeconds") / 60
        self.assertAlmostEqual(minutes, 31.4, delta=1.0, msg=f"{minutes:.1f} min for the 31.4-min batch")

    def test_the_engines_chunk_plan(self):
        eng, root, ev = self._load()
        lengths = ev("est.chunkLengths(177).join(',')")
        self.assertEqual(lengths, "93,53,53")
        self.assertEqual(ev("est.chunkLengths(66).join(',')"), "69")
        self.assertEqual(ev("est.chunks"), 3)
        self.assertEqual((ev("est.tileW"), ev("est.tileH")), (752, 432))


if __name__ == "__main__":
    unittest.main()
