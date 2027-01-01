"""H3's progress within a window (studio/stages/h3/layers.py; user, 2027-01-01). No H3, no GPU: stand-ins for the pack
and for the card's events.

    python -m unittest studio.tests.test_h3_layers
"""
import importlib.util
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import studio.tests  # noqa: F401
from studio.stages.h3 import runner as R  # noqa: E402 -- before the stand-ins below take torch's name

FILE = Path(__file__).resolve().parents[1] / "stages" / "h3" / "layers.py"


class Event:
    passed = 0          # how many of the marks the card has reached
    made = []

    def __init__(self):
        self.n = len(Event.made)
        Event.made.append(self)

    def record(self):
        pass

    def query(self):
        return self.n < Event.passed


def size(t):
    return types.SimpleNamespace(shape=(1, 24, t))


class LayersTest(unittest.TestCase):
    def setUp(self):
        Event.passed, Event.made = 0, []
        self.said = []
        mp = self.mp = types.ModuleType("comfy.model_prefetch")
        mp.prefetch_queue_pop = lambda queue, device, module, **k: "popped"
        comfy = types.ModuleType("comfy"); comfy.model_prefetch = mp
        torch = types.ModuleType("torch"); torch.cuda = types.SimpleNamespace(Event=Event)
        p = mock.patch.dict(sys.modules, {"comfy": comfy, "comfy.model_prefetch": mp, "torch": torch})
        p.start(); self.addCleanup(p.stop)

        class Dec:
            span, chunk, buf = 7, 5, None

            def _decode_chunk(self, z):
                return z

            def push(self, z, side=None):
                n = z.shape[2]
                while n >= 7:
                    self._decode_chunk(z); n -= 5
                return "frames"
        lv = self.lv = types.SimpleNamespace(StreamDecoder=Dec, _encode_clip_trained=lambda *a: "latents")
        lv.guide_moments_trained = lambda vae, fr: [lv._encode_clip_trained(0) for _ in range(-(-fr.shape[0] // 17))]
        self.blocks = [object() for _ in range(50)]
        net = types.SimpleNamespace(blocks=self.blocks)
        self.pipe = {"model": types.SimpleNamespace(get_model_object=lambda name: net), "timing": {}}
        spec = importlib.util.spec_from_file_location("h3_layers_test", FILE)
        L = self.L = importlib.util.module_from_spec(spec); spec.loader.exec_module(L)
        L.POLL = 0.01
        self.w = L.Layers(lv, self.pipe, lambda event, **k: self.said.append((event, k)))
        self.addCleanup(self.w.end)

    def until(self, want):
        end = time.monotonic() + 3
        while not want() and time.monotonic() < end:
            time.sleep(.005)
        return want()

    def share(self):
        return self.said[-1][1]["share"] if self.said else 0

    def window(self, n=1, of=2):
        self.w.phase("Reading frames", n, of)
        self.w.phase("Encoding", n, of)
        self.lv.guide_moments_trained(None, types.SimpleNamespace(shape=(124,)))
        self.w.phase("Depth model", n, of)
        for b in self.blocks:
            self.assertEqual(self.mp.prefetch_queue_pop([], "cuda", b, malloc_scope="block"), "popped")
        self.mp.prefetch_queue_pop([], "cuda", None, malloc_scope="block")

    def test_it_follows_the_card_not_python(self):
        self.window()
        self.assertEqual(len(Event.made), 50)
        time.sleep(.05)
        self.assertAlmostEqual(self.share(), .22, delta=.01)        # every layer handed over, none done: still at the encode
        Event.passed = 25
        self.assertTrue(self.until(lambda: self.share() > .46), self.share())
        self.assertAlmostEqual(self.share(), .47, delta=.01)
        Event.passed = 50
        self.assertTrue(self.until(lambda: self.share() > .71), self.share())
        self.w.phase("Decoding", 1, 2)
        self.assertFalse([t for t in threading.enumerate() if t.name == "h3-layers"], "the thread goes with the step")
        self.lv.StreamDecoder().push(size(37))
        self.assertAlmostEqual(self.share(), 1.0)
        shares = [k["share"] for _e, k in self.said]
        self.assertEqual(shares, sorted(shares))
        self.assertLess(len(shares), 27, "few words: each one redraws Studio")

    def test_the_next_window_starts_over_at_its_real_split(self):
        self.window()
        self.w.phase("Decoding", 1, 2); self.lv.StreamDecoder().push(size(37))
        self.pipe["timing"] = {"encode_s": 10, "sample_s": 80, "decode_s": 10}
        self.said.clear()
        self.window(2)
        self.assertAlmostEqual(self.share(), .1, delta=.001)
        self.assertEqual(self.said[-1][1]["window"], 2)

    def test_other_modules_are_not_counted(self):
        self.w.phase("Depth model", 1, 1)
        self.mp.prefetch_queue_pop([], "cuda", object())
        self.assertEqual(Event.made, [])

    def test_a_fault_switches_it_off_and_h3_goes_on(self):
        with mock.patch.object(Event, "record", side_effect=RuntimeError("no")):
            self.window()
            self.w.phase("Decoding", 1, 2)
            self.assertEqual(self.lv.StreamDecoder().push(size(37)), "frames")
        self.assertTrue(self.w.off)

    def test_the_bar(self):
        """The runner: each window's share of the frames it really writes (a user's clip, 2027-01-01: 292 frames, 119 / 204
        / 292 written; an even share left the bar at 97 and jumped it to 119); never back, never full before the end."""
        events, done = [dict(event="progress", done=0, total=292, stage="depth", window=0)], [119, 204, 292]
        for w, d in enumerate(done, 1):
            events += [dict(event="part", window=w, windows=3, share=s, packed=1.0) for s in (.5, 1.0)]
            events.append(dict(event="progress", done=d, total=292, stage="depth", window=w))
        it, ticks = iter(events + [dict(event="done")]), []
        me = types.SimpleNamespace(ticker=lambda *a: ticks.append, stop_now=None, _tell_eta=lambda *a: None,
                                   worker=types.SimpleNamespace(send=lambda *a: None, next=lambda *a: next(it)),
                                   eta=types.SimpleNamespace(window=lambda *a: None),
                                   opts={"window": 141, "context": "56 frames", "handover": 5})
        R.H3Runner._depth(me, "c", "o", "c", 292)
        self.assertEqual(ticks, [0, 59, 119, 119, 161, 204, 204, 248, 291, 292])

    def test_what_a_window_writes(self):
        from studio.stages.h3.eta import written
        self.assertEqual([written(w, 3, 292, 141, 17, 5) for w in (1, 2, 3)], [119, 204, 292])
        self.assertEqual(written(1, 1, 61, 141, 17, 5), 61)
        self.assertEqual(written(1, 5, 292, 141, 17, 5, 2.0), 59, "Fine: H3 sees each frame twice")


if __name__ == "__main__":
    unittest.main()
