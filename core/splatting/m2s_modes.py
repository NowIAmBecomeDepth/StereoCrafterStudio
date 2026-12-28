"""The M2S mask and warp backends the Splatting UI offers, without the backends themselves: Studio's settings
lists read these at start, and m2s_backends imports torch and dependency_R's M2S code (user, 2026-12-04: "make
... startup faster")."""

#: Mask backends the UI can ask for, in the order they are offered.
MASK_MODES = ("SC", "M2S", "Hybrid", "Dual")

#: Warp backends the UI can ask for.
SPLAT_BACKENDS = ("SC", "M2S", "M2S+Fix")


def backend_present() -> bool:
    """Whether the vendored M2S backend is there to import, found without importing it (m2s_backends'
    backend_available() imports it, torch and all). Should that import fail later, the backends fall back to
    SC on their own, as they always have."""
    import importlib.util
    try:
        return importlib.util.find_spec("dependency_R.m2s_backend") is not None
    except (ImportError, ValueError):
        return False
