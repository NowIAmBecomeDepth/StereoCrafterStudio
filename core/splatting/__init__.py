"""Splatting GUI core modules.

This package contains the modularized components of the Splatting GUI,
organized by functionality.

Its names are imported when first used (PEP 562), not with the package: importing any one module of it (the
settings' config_manager, at Studio's start) used to import them all -- torch and moviepy with them, ~5 s of
Studio's startup (user, 2026-12-04: "how else can we make ui navigation and startup faster").
"""

import importlib

from core.common import torch_first  # noqa: F401  -- torch before decord, wherever decord comes from

_WHERE = {
    "BatchProcessor": "batch_processing", "ProcessingTask": "batch_processing",
    "ProcessingSettings": "batch_processing", "BatchSetupResult": "batch_processing",
    "BorderScanner": "border_scanning",
    "ConfigManager": "config_manager", "SPLATTER_DEFAULT_CONFIG": "config_manager", "load_config": "config_manager",
    "save_config": "config_manager", "load_settings_from_file": "config_manager",
    "save_settings_to_file": "config_manager", "get_current_config": "config_manager",
    "reset_to_defaults": "config_manager",
    "ConvergenceEstimatorWrapper": "convergence",
    "compute_global_depth_stats": "depth_processing", "load_pre_rendered_depth": "depth_processing",
    "DEPTH_VIS_TV10_BLACK_NORM": "depth_processing", "DEPTH_VIS_TV10_WHITE_NORM": "depth_processing",
    "ForwardWarpStereo": "forward_warp", "execute_forward_warp": "forward_warp",
    "FusionSidecarGenerator": "fusion_export",
    "build_m2s_occlusion_mask_from_disparity": "m2s_mask",
    "PreviewRenderer": "preview_rendering",
    "AnalysisService": "analysis_service",
    "ConvergenceCache": "convergence_cache",
}

__all__ = sorted(_WHERE)


def __getattr__(name):
    mod = _WHERE.get(name)
    if mod is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f".{mod}", __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(_WHERE))
