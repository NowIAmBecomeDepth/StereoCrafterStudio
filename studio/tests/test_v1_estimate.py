"""Inpainting V1's estimate (V1Estimate.qml): the hi-res blend in the time (user, 2026-12-14: "include the hires blend
time in the eta when skip hi res blend is unselected"). Studio's runs learn the blend + encode a frame by hi-res size
(config/inpainting_eta.json, ip.tailRates); the estimate takes the learned size nearest the clip's shape, "lowres"
with Skip Hi-Res Blend. Loads the real QML offscreen; no torch, no user data.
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
    property alias st: st
    QtObject {
        id: st
        property var num_inference_steps: "15"
        property var tile_num: "2"
        property var frames_chunk: "25"
        property var frame_overlap: "5"
        property var offload_type: "model"
        property var process_length: "-1"
        property var use_tensorrt: false
        property var use_compile: false
        property var use_sageattention: true
        property var skip_hires_blend: false
    }
    QtObject {
        id: ip
        property var choices: ({ offload_type: ["model", "sequential", "none"] })
        property string clipResolution: ""
        property var clipFrames: 0
        // the user's learned rates, 2026-12-14
        property var tailRates: ({ "1920x1038": 0.26541, "lowres": 0.71514, "1920x802": 0.19144,
                                   "1920x1080": 0.32039, "1920x1016": 0.24344 })
    }
    V1Estimate { id: e; st: st; ip: ip; clipSize: "1408x768"; clipFrames: 200 }
}
"""


class V1EstimateTest(unittest.TestCase):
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
        comp.setData(QML, QUrl.fromLocalFile(str(REPO / "studio" / "qml" / "est_v1_test.qml")))
        root = comp.create()
        self.assertIsNotNone(root, comp.errorString())
        QQmlEngine.setObjectOwnership(root, QQmlEngine.ObjectOwnership.CppOwnership)
        self._keep = (eng, comp, root)

        def ev(expr):
            v = QQmlExpression(eng.rootContext(), root, expr).evaluate()
            return v[0] if isinstance(v, tuple) else v
        return ev

    def test_the_learned_rate_for_the_clips_shape(self):
        ev = self._load()
        # 1408x768 (1.833) is nearest 1920x1038 (1.850) of the learned sizes
        self.assertAlmostEqual(ev("est.tailRate"), 0.26541, places=5)
        with_blend = ev("est.seconds")
        ev("st.skip_hires_blend = true")
        self.assertAlmostEqual(ev("est.tailRate"), 0.71514, places=5)     # the learned "lowres" finish
        ev("st.skip_hires_blend = false")
        self.assertAlmostEqual(ev("est.seconds"), with_blend, places=3)

    def test_this_pcs_speed(self):
        ev = self._load()
        blend = 200 * ev("est.tailRate")            # learned here already: never scaled
        was = ev("est.seconds") - blend
        ev("est.speeds = ({ v1: { scale: 0.5, rough: true }, v1_tensorrt: { scale: 0.8, rough: false } })")
        self.assertAlmostEqual(ev("est.seconds") - blend, was / 2, delta=0.1)
        self.assertTrue(ev("est.rough"))
        ev("st.use_tensorrt = true")                # TensorRT's own speed
        self.assertAlmostEqual(ev("est.pcScale"), 0.8)
        self.assertFalse(ev("est.rough"))

    def test_the_blend_adds_its_frames(self):
        ev = self._load()
        with_blend = ev("est.seconds")
        ev("est.ip.tailRates = ({})")         # nothing learned: the measured 0.26 s a frame; Skip: nothing
        self.assertAlmostEqual(ev("est.seconds") - with_blend, (0.26 - 0.26541) * 200, places=3)
        ev("st.skip_hires_blend = true")
        self.assertAlmostEqual(ev("est.tailRate"), 0.0)


if __name__ == "__main__":
    unittest.main()
