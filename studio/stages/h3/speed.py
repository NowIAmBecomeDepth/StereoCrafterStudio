# SPDX-License-Identifier: GPL-3.0-only -- runs inside ComfyUI with Rowan's nodes, both GPL-3.0 (LICENSE-GPL-3.0.txt)
"""speed.py -- ComfyUI's faster fp16 sums for H3's video decoder (user, 2026-12-22: "any potential speedups?"). And, further
down, the memory care that lets it run on 8 GB cards.

The pack's code stays as it is: install() wraps its StreamDecoder and switches torch's fp16 accumulation on while the
decoder draws, nowhere else. Measured on the 5060 Ti at 150 W, one 124-frame window at 1280x544: decoder 56-60 -> 43 s,
the window 139-143 -> 124 s; the depth moves 0.04 of 255 on average, 4.4 at most.

Tried and left out:
- the same sums in the VIDEO ENCODER: 4-7 s less, but the depth moves 1.5 of 255 on average (the main model reacts);
- the decoder's blocks kept on the card: they and the main model push each other out (84 s; with the main model
  unloaded first it crawled for ten minutes and was stopped);
- FP8 (8.4 s a chunk) and int8 (5.4 s) against these sums (6.2 s): FP8 slower, both further off (up to 23 and 14 of 255).
"""

import contextlib

#: what the video encoder and the decoder with its depth head use of the card, their weights included
ROOM = 6.3 * 2 ** 30
HEAD_ROOM = 3.4 * 2 ** 30        # the depth head's part of it


def make_room(model):
    """Takes as much of the main model off the card as the VAE is short of (its weights stay in RAM). The depth head and
    the encoder allocate through PyTorch: ComfyUI doesn't move weights aside for that, and on a full card Windows put
    their memory in shared RAM instead of failing (8 GB: 25-30 s a batch of tiles in the head, 0.5 s with room)."""
    import torch
    get = getattr(model, "_vbar_get", None)
    vbar = get() if get is not None else None
    if vbar is None:
        return
    torch.cuda.synchronize()
    short = ROOM - torch.cuda.mem_get_info()[0] - (torch.cuda.memory_reserved() - torch.cuda.memory_allocated())
    if short > 0:
        vbar.free_memory(int(short))


@contextlib.contextmanager
def fast_sums():
    import torch
    m = torch.backends.cuda.matmul
    was, m.allow_fp16_accumulation = m.allow_fp16_accumulation, True
    try:
        yield
    finally:
        m.allow_fp16_accumulation = was


def keep_decoder(vae):
    """The decoder's weights stay on the card while it draws. The main model had the first claim since its run, so they
    were read from RAM again for every batch of tiles."""
    import comfy.model_management as mm
    mm.load_models_gpu([vae.patcher], memory_required=HEAD_ROOM)


def drop_scratch():
    """Gives back the main model's scratch memory (2 GB and up, growing with the window). ComfyUI does this after every
    node; the pack's windows all run inside one."""
    import comfy.model_management
    import comfy.model_prefetch
    comfy.model_prefetch.cleanup_prefetch_queues()
    comfy.model_management.reset_cast_buffers()


def install(long_video, model):
    push0, moments0 = long_video.StreamDecoder.push, long_video.guide_moments_trained
    window0 = long_video.sample_window

    def window(*a, **k):
        try:
            return window0(*a, **k)
        finally:
            drop_scratch()

    def push(self, *a, **k):
        make_room(model)
        keep_decoder(self.vae)
        with fast_sums():
            return push0(self, *a, **k)

    def moments(*a, **k):
        make_room(model)
        return moments0(*a, **k)

    long_video.StreamDecoder.push, long_video.guide_moments_trained = push, moments
    long_video.sample_window = window
