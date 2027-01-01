# SPDX-License-Identifier: GPL-3.0-only -- runs inside ComfyUI with Rowan's nodes, both GPL-3.0 (LICENSE-GPL-3.0.txt)
"""layers.py -- how far the running window is (user, 2027-01-01: "is there a way to see the progress another way ... or is
it being 1 step not able to show anything until the 1 step is done").

A window is three parts: its frames read in by the video encoder (17 at a time), H3's one step, which runs its layers one
after another, and the depth drawn (20 frames at a time). Each part is counted as it goes and said as "part" events.

Nothing here makes the card wait. A layer's end is marked with a CUDA event put in the card's own queue, and a thread
asks now and then which ones have passed; counting the layers as Python hands them over would run ahead of the card. The
mark goes in between two layers, outside what ComfyUI records of a layer. Anything that goes wrong here switches it off.
"""

import collections
import threading

#: each part's share of a window until one has been timed (1280x704 on an RTX 5060 Ti class card: 27 / 60 / 33 s)
SHARES = {"Encoding": 0.22, "Depth model": 0.50, "Decoding": 0.28}
TIMED = {"Encoding": "encode_s", "Depth model": "sample_s", "Decoding": "decode_s"}
ORDER = ("Encoding", "Depth model", "Decoding")
STEP = 0.04         # said this seldom: every word redraws Studio's bar, on the card H3 is using
POLL = 0.5


class Layers:
    def __init__(self, long_video, pipe, say):
        import comfy.model_prefetch as mp
        import torch
        self.say, self.pipe, self.cuda = say, pipe, torch.cuda
        self.off = False
        self.marks, self.quit, self.thread = collections.deque(), None, None
        self.begin()
        blocks = pipe["model"].get_model_object("diffusion_model").blocks
        ids, last = {id(b) for b in blocks}, id(blocks[-1])
        pop0, moments0 = mp.prefetch_queue_pop, long_video.guide_moments_trained
        encode0, chunk0 = long_video._encode_clip_trained, long_video.StreamDecoder._decode_chunk
        push0 = long_video.StreamDecoder.push

        def pop(queue, device, module, *a, **k):
            # called before each layer, and once after the last with None: the layers before it are in the card's queue
            if self.what == "Depth model" and not self.off and (module is None or id(module) in ids):
                if self.inside:
                    self.mark()
                self.inside = module is not None
            return pop0(queue, device, module, *a, **k)

        def moments(vae, frames, *a, **k):
            self.expect("Encoding", -(-frames.shape[0] // 17))
            return moments0(vae, frames, *a, **k)

        def encode(*a, **k):
            out = encode0(*a, **k)
            self.did("Encoding")
            return out

        def push(dec, z, *a, **k):
            n = z.shape[2] + (0 if dec.buf is None else dec.buf.shape[2])
            self.expect("Decoding", max(0, (n - dec.span) // dec.chunk + 1))
            return push0(dec, z, *a, **k)

        def chunk(dec, *a, **k):
            out = chunk0(dec, *a, **k)
            self.did("Decoding")
            return out

        mp.prefetch_queue_pop = pop
        long_video.guide_moments_trained, long_video._encode_clip_trained = moments, encode
        long_video.StreamDecoder.push, long_video.StreamDecoder._decode_chunk = push, chunk
        self.layers = len(ids)

    # ---- the clip ----------------------------------------------------------------------------

    def begin(self):
        """A clip starts."""
        self.end()
        self.what, self.window, self.windows, self.packed = "", 1, 1, 1.0
        self.total, self.count, self.said, self.inside = 0, 0, 0.0, False

    def phase(self, what, window, windows, packed=None):
        """The pack's own word on what it does now: run_depth calls it."""
        self.end()
        if window != self.window:
            self.said = 0.0
        self.what, self.window, self.windows = what, int(window), max(int(window), int(windows))
        self.packed = float(packed or self.packed)
        self.total, self.count, self.inside = 0, 0, False
        if what == "Depth model" and not self.off:
            self.expect(what, self.layers)
            self.quit = threading.Event()
            self.thread = threading.Thread(target=self.watch, args=(self.quit,), name="h3-layers", daemon=True)
            self.thread.start()

    def end(self):
        """The step is over, or the clip: the thread goes."""
        if self.thread is not None:
            self.quit.set()
            self.thread.join()
            self.thread = None
        self.marks.clear()

    # ---- counting ----------------------------------------------------------------------------

    def expect(self, what, total):
        if what == self.what:
            self.total, self.count = total, 0

    def did(self, what, n=1):
        if self.off or what != self.what or self.total <= 0:
            return
        self.count = min(self.total, self.count + n)
        try:
            shares = self.shares()
            at = sum(shares[p] for p in ORDER[:ORDER.index(what)]) + shares[what] * self.count / self.total
            if at >= self.said + STEP:
                self.said = at
                self.say("part", window=self.window, windows=self.windows, share=round(at, 3), what=what,
                         packed=round(self.packed, 3))
        except Exception as e:
            self.fail(e)

    def shares(self):
        """Each part's share of a window: as this clip's windows really went, once one is through."""
        timed = self.pipe.get("timing") or {}
        s = {p: float(timed.get(k) or 0) for p, k in TIMED.items()}
        if self.window < 2 or min(s.values()) <= 0:
            return SHARES
        whole = sum(s.values())
        return {p: v / whole for p, v in s.items()}

    def mark(self):
        try:
            e = self.cuda.Event()
            e.record()
            self.marks.append(e)
        except Exception as e:
            self.fail(e)

    def watch(self, quit_):
        try:
            while not quit_.wait(POLL):
                n = 0
                while self.marks and self.marks[0].query():
                    self.marks.popleft()
                    n += 1
                if n:
                    self.did("Depth model", n)
        except Exception as e:
            self.fail(e)

    def fail(self, e):
        self.off = True
        self.say("note", text=f"no progress within a window: {type(e).__name__}: {e}")      # (in H3's own log only)
