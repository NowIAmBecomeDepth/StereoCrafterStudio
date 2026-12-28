"""H3's set-up (studio/stages/h3/h3_env.py) without the network: what counts as ready, a stopped or outdated set-up, the
licence, and the files Studio asks Hugging Face for.

python -m unittest studio.tests.test_h3_env"""
import io, os, tempfile, threading, unittest, zipfile
from pathlib import Path
from unittest import mock

import studio.tests  # noqa: F401  -- the data redirect first: tests never touch the user's data
from core import weights_paths
from studio import model_catalog as C
from studio.stages.h3 import h3_env as V


def put(base, rel, data=b"x"):
    p = Path(base) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


class H3Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("STUDIO_NO_H3", None)
        was = weights_paths._root, weights_paths._fallback
        weights_paths._root, weights_paths._fallback = Path(self.tmp.name), False
        self.addCleanup(lambda: (setattr(weights_paths, "_root", was[0]), setattr(weights_paths, "_fallback", was[1])))
        self.base = Path(self.tmp.name) / "H3Depth"
        self.steps = []

    def fill(self):
        put(self.base, V.python(self.base).relative_to(self.base))
        put(self.base, "ComfyUI/main.py")
        for part in C.H3_PARTS:
            for f, _n in part.files:
                put(self.tmp.name, f"{part.folder}/{f}")

    def run_setup(self, stop_at="", stop=None):
        def step(name):
            def go(*_a, **_k):
                self.steps.append(name)
                if name == stop_at:
                    raise C.Stopped()
                if name == "download":
                    self.fill()
            return go
        with mock.patch.object(V, "_comfy", step("comfy")), mock.patch.object(V, "_packages", step("packages")), \
                mock.patch.object(V, "_check", step("check")), mock.patch.object(C, "download", step("download")):
            V.setup(lambda f, t: None, stop or threading.Event())

    def test_ready_only_after_a_whole_setup(self):
        self.assertIn("main.py", V.missing())
        with self.assertRaises(C.Stopped):
            self.run_setup("check")
        self.assertEqual(V.missing(), ["its set-up"])           # every file there, and still not done
        self.run_setup()
        self.assertTrue(V.ready())
        self.assertEqual(self.steps[-4:], ["comfy", "packages", "download", "check"])
        self.assertTrue(all((self.base.joinpath(*V.NODES) / f).is_file() for f in V.EMPTY))

    def test_a_newer_pin_wants_it_again_with_fresh_nodes(self):
        self.run_setup()
        old = self.base.joinpath(*V.NODES) / "gone_in_the_new_one.py"
        old.write_bytes(b"x")
        self.run_setup()
        self.assertTrue(old.exists())                           # the same pin: nothing thrown away
        (self.base / V.MARKER).write_text("another", encoding="utf-8")
        (self.base / ".studio_nodes").write_text("another", encoding="utf-8")
        self.assertEqual(V.missing(), ["its set-up"])
        self.run_setup()
        self.assertFalse(old.exists())
        self.assertTrue(V.ready())
        self.assertTrue((self.base / "models/loras" / V.LORA).is_file())

    def test_comfyui_from_its_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("ComfyUI-abc/main.py", "x")
            z.writestr("ComfyUI-abc/comfy/a.py", "x")
        put(self.base, "ComfyUI/half.py")                       # a set-up cut short
        with mock.patch("urllib.request.urlopen", lambda *a, **k: io.BytesIO(buf.getvalue())):
            V._comfy(self.base, lambda f, t: None, threading.Event())
        self.assertTrue((self.base / "ComfyUI/comfy/a.py").is_file())
        self.assertFalse((self.base / "ComfyUI/half.py").exists())
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), [".studio_comfyui", "ComfyUI"])
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("asked again")):
            V._comfy(self.base, lambda f, t: None, threading.Event())

    def test_the_row(self):
        m = C.MODELS_BY_KEY["h3"]
        self.assertEqual((C.status(m)["state"], C.status(m)["size"]), ("missing", "27.5 GB"))
        self.fill()
        self.assertEqual((C.status(m)["state"], C.status(m)["left"]), ("partial", "Packages"))
        self.run_setup()
        self.assertEqual(C.status(m)["state"], "installed")
        for place in ("European Union", "United Kingdom", "South Korea", "United States"):
            self.assertIn(place, m.licence["text"])
            self.assertIn(place, m.licence["tick"])
        self.assertEqual(m.licence["support"], "https://ko-fi.com/rowan3d")
        self.assertIn("Rowan", m.licence["thanks"])
        self.assertIn(m.licence["permission"].split("//")[1], m.licence["text"])

    def test_the_worker_and_studio_name_the_same_files(self):
        text = V.WORKER.read_text(encoding="utf-8")
        for name in (V.UNET, V.VAE, V.LORA, V.HEAD, V.HEAD_2X):
            self.assertIn(f'"{name}"', text)
            self.assertTrue(any(f.endswith("/" + name) for p in C.H3_PARTS for f, _n in p.files), name)


if __name__ == "__main__":
    unittest.main()
