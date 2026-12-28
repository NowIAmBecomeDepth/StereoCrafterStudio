"""H3: Depth Map's H3 tab, Rowan's H3Depth on MiniMax H3 (public since 2.0: MiniMax approved it, user, 2026-12-27).

h3_env.py     -- where H3 lives in the models folder, whether it is ready, and setting it up
settings.py   -- defaults, coercion and the per-run snapshot (no Qt, no torch)
runner.py     -- the batch: each clip through H3's own process, evened out, normalised, written where Splatting reads it
controller.py -- the QObject QML talks to; upscale.py: 2x Upscale on finished maps; joins.py, eta.py: the steps where
                 two windows meet, the time estimates

Run by H3's own Python, never by Studio's: h3_worker.py and speed.py. They import ComfyUI and Rowan's nodes,
both GPL-3.0, so these two files are GPL-3.0 too (LICENSE-GPL-3.0.txt). Studio talks to that process over a pipe; no
ComfyUI or H3Depth file is in this repository.
"""
