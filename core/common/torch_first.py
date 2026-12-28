"""torch before decord, always: decord imported first segfaults (an "unused" `import torch` above it is
load-bearing). Studio used to import torch at its start, so that held by itself; since torch loads on first use
(user, 2026-12-04: "make ... startup faster") this hook keeps the order wherever decord is imported from.
Plain Python, imports nothing heavy; install() is idempotent."""

import importlib.abc
import sys


class _TorchFirst(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name == "decord" and "torch" not in sys.modules:
            import torch  # noqa: F401  -- the whole point
        return None                 # the normal finders import decord itself


def install():
    if not any(type(f).__name__ == "_TorchFirst" for f in sys.meta_path):
        sys.meta_path.insert(0, _TorchFirst())


install()
