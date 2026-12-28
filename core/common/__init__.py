"""Shared utilities across all GUI applications.

This package contains modules that are common to multiple GUI applications
within the StereoCrafter project.

Its names are imported when first used (PEP 562): importing any one module of it (keyframes, recycle_bin, at
Studio's start) used to import video_io -- torch and decord with it, ~3 s of Studio's startup (user, 2026-12-04).
video_io itself still imports torch before decord (the order is load-bearing: decord first segfaults).
"""

import importlib

from core.common import torch_first  # noqa: F401  -- torch before decord, wherever decord comes from

_WHERE = {"VideoIO": "video_io", "read_video_frames": "video_io",
          "move_files_to_finished": "file_organizer", "restore_finished_files": "file_organizer",
          "FileOrganizerWorker": "file_organizer"}

__all__ = ["VideoIO", "read_video_frames", "move_files_to_finished", "restore_finished_files", "FileOrganizerWorker"]


def __getattr__(name):
    mod = _WHERE.get(name)
    if mod is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f".{mod}", __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(_WHERE))
