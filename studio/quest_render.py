"""quest_render.py -- what is around the Meta Quest preview's screen, drawn with Direct3D 11 through ctypes
(user, 2026-12-28: "the environment have a few 360 backgrounds inspired by the light streaks ... liquid glass panel
edges to the meta controls window and be partially translucent").

* **The backgrounds** (`SKIES`) are light streaks all the way round, dark and each of one colour (user: "no rainbow ones,
  choose darker colors"): worked out from the direction looked in, so there is no seam and no picture on disk. The one
  picked is painted once into a cube texture (`set_sky`); a frame only looks it up. They are dimmer in front, where the
  film is.
* **The controls' pane** is a slab of glass under the controls' own picture: its rim bends the background like a lens,
  red and blue split; its middle is frosted and tinted with the theme's ground, so the controls read. It is drawn for
  each eye from where that eye is, so the bend has depth of its own.
* **One layer over the film.** Where the film shows it is clear (alpha 0): the film is the compositor's own quad
  underneath, sampled once. Black and Passthrough are clear all round, with the pane alone drawn.

No OpenXR and no Qt here; `offscreen()` gives the checks a device without a headset.
"""

from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, byref, c_char_p, c_float, c_int32, c_size_t, c_uint8, c_uint32, c_void_p
from typing import Dict, Optional, Sequence, Tuple

import numpy as np

from .sr_display import _com, _release

#: DXGI formats
RGBA8, RGBA8_SRGB, BGRA8, BGRA8_SRGB = 28, 29, 87, 91
RGBA16F = 10
_SRGB = {RGBA8_SRGB, BGRA8_SRGB}
#: The backgrounds: key -> its number in the shader
SKIES = {"midnight-blue": 0, "violet-tide": 1, "ember-glow": 2, "teal-drift": 3, "silk-ribbon": 4}
#: Each face of the cube, px (six of them, RGBA16F: about 64 MB with its mips)
FACE = 1024
#: The pane reaches this far past the controls' picture, and its corners' radius: shares of its width
PANE_PAD, PANE_RADIUS = 0.022, 0.030

SHADER = r"""
cbuffer Frame : register(b0) {
    float4 tans;          // the eye's lens: tan left, right, up, down
    float4 eye;           // where it is; w: 1 encode sRGB here
    float4 ex;            // its right, up and back; ex.w: the background shows
    float4 ey;            // ey.w, ez.w: the background's turn (cos, sin)
    float4 ez;
    float4 fc;            // the film: its middle; w: it shows
    float4 fr;            // its right (w: half its width) and up (w: half its height)
    float4 fu;
    float4 pc;            // the pane: its middle; w: it shows
    float4 pr;
    float4 pu;
    float4 pane;          // x: corner radius, m; y: pointed at (0..1); z: the film pointed at; w: spare
    float4 tint;          // the pane's colour (linear); w: how much of it
    float4 dots[2];       // where the hands point on the film: across, up (m); z: how much it shows; w: just pressed
};
cbuffer Bake : register(b1) { float4 bake; };      // x: which background, y: the cube's face
TextureCube sky : register(t0);
Texture2D pic : register(t1);
SamplerState smp : register(s0);

struct V { float4 pos : SV_Position; float2 uv : TEXCOORD0; };
V vs_main(uint id : SV_VertexID) {
    V o;
    o.uv = float2((id << 1) & 2, id & 2);
    o.pos = float4(o.uv * float2(2, -2) + float2(-1, 1), 0, 1);
    return o;
}

// ---- the light ----
float h13(float3 p) { p = frac(p * 0.1031); p += dot(p, p.zyx + 31.32); return frac((p.x + p.y) * p.z); }
float n3(float3 p) {
    float3 i = floor(p), f = frac(p);
    f = f * f * f * (f * (f * 6 - 15) + 10);
    return lerp(lerp(lerp(h13(i), h13(i + float3(1,0,0)), f.x), lerp(h13(i + float3(0,1,0)), h13(i + float3(1,1,0)), f.x), f.y),
                lerp(lerp(h13(i + float3(0,0,1)), h13(i + float3(1,0,1)), f.x), lerp(h13(i + float3(0,1,1)), h13(i + float3(1,1,1)), f.x), f.y), f.z);
}
float fbm(float3 p) { return 0.55 * n3(p) + 0.28 * n3(p * 2.1 + 7.7) + 0.17 * n3(p * 4.3 + 3.1); }
float bell(float x, float w) { x /= w; return exp(-x * x); }
// a streak of light running out of `a` toward `b`: thin and hot at first, opening and fading as it goes
float3 streak(float3 d, float3 a, float3 b, float w, float reach, float3 core, float3 glow) {
    a = normalize(a);
    float3 n = normalize(cross(a, b));
    float s = asin(clamp(dot(d, n), -1, 1)), u = atan2(dot(d, cross(n, a)), dot(d, a));      // across, along (0 at a)
    float open = 0.12 + 0.88 * (0.5 - 0.5 * cos(u));
    float way = smoothstep(0.0, 0.5, u) * smoothstep(3.0, 1.7, u) * exp(-max(u, 0.0) / reach);   // gone before it comes round
    float soft = s > 0 ? bell(s, w * open * 9) : bell(s, w * open * 2.2);           // a sharp side and a long one
    return (core * bell(s, w * open) + glow * soft) * way;
}
// a lit crest that wanders round the horizon: sharp above, long and soft below (`soft` radians)
float3 crest(float3 d, float3 e, float lift, float amp, float ph, float sharp, float soft, float3 core, float3 glow) {
    float az = atan2(d.x, -d.z), lat = asin(clamp(d.y, -1, 1));
    float y = lift + amp * (0.6 * sin(az + ph) + 0.4 * sin(2 * az + ph * 1.7 + e.x) + e.y * sin(3 * az - ph));
    float s = lat - y;
    float edge = smoothstep(sharp, -sharp, s);
    float lum = 0.55 + 0.45 * sin(az * 2 + ph * 2.3 + e.z);
    return (core * bell(s, sharp * 1.3) * lum + glow * edge * exp(s / soft)) * smoothstep(1.55, 1.0, abs(lat));
}

float3 light(float3 d, int k) {
    float haze = fbm(d * 1.5 + 40.0);
    float az = atan2(d.x, -d.z), up = asin(clamp(d.y, -1, 1));
    float3 c;
    if (k == 0) {                   // Midnight Blue: two cold streaks over deep blue
        c = lerp(float3(0.0006, 0.0012, 0.0050), float3(0.0016, 0.0042, 0.0170), saturate(0.45 + 0.6 * d.y)) * (0.4 + 1.2 * haze);
        c += streak(d, float3(-0.85, -0.70, -0.50), float3(-0.60, 1.0, -0.60), 0.016, 1.5, float3(0.16, 0.30, 0.62), float3(0.004, 0.020, 0.095));
        c += streak(d, float3(0.95, 0.90, 0.10), float3(0.85, -1.0, -0.55), 0.013, 1.3, float3(0.12, 0.26, 0.55), float3(0.003, 0.016, 0.080));
        c += streak(d, float3(-0.30, -0.70, 1.0), float3(0.60, 0.9, 0.8), 0.018, 1.6, float3(0.13, 0.26, 0.58), float3(0.004, 0.018, 0.090));
    } else if (k == 1) {            // Violet Tide: dark violet waves with lit crests
        c = lerp(float3(0.0012, 0.0006, 0.0050), float3(0.0040, 0.0014, 0.0140), saturate(0.5 + 0.6 * d.y)) * (0.4 + 1.2 * haze);
        c += crest(d, float3(0.4, 0.15, 1.0),  0.56, 0.26, 0.6, 0.014, 0.34, float3(0.30, 0.13, 0.46), float3(0.017, 0.004, 0.058));
        c += crest(d, float3(1.9, 0.10, 0.0), -0.20, 0.24, 2.7, 0.011, 0.26, float3(0.26, 0.08, 0.36), float3(0.020, 0.003, 0.044));
        c += crest(d, float3(2.9, 0.20, 2.0), -0.70, 0.18, 4.4, 0.014, 0.30, float3(0.12, 0.10, 0.36), float3(0.005, 0.004, 0.040));
    } else if (k == 2) {            // Ember Glow: coals under a black sky, two streaks of orange
        c = float3(0.0045, 0.0012, 0.0008) * (0.3 + 1.4 * haze);
        c += float3(0.055, 0.0085, 0.0016) * exp(-max(up + 0.75, 0) / 0.42) * (0.35 + 1.1 * haze);
        c += streak(d, float3(1.0, -0.62, -0.45), float3(0.75, 1.0, -0.80), 0.015, 1.4, float3(0.70, 0.23, 0.055), float3(0.080, 0.0120, 0.0016));
        c += streak(d, float3(-0.95, 0.75, 0.25), float3(-0.95, -1.0, -0.65), 0.012, 1.1, float3(0.55, 0.16, 0.035), float3(0.058, 0.0080, 0.0012));
        c += streak(d, float3(0.45, -0.60, 1.0), float3(-0.70, 0.7, 0.9), 0.016, 1.5, float3(0.60, 0.18, 0.04), float3(0.065, 0.0095, 0.0014));
    } else if (k == 3) {            // Teal Drift: slow teal light over deep water
        c = lerp(float3(0.0003, 0.0022, 0.0034), float3(0.0006, 0.0060, 0.0078), saturate(0.5 + 0.7 * d.y)) * (0.4 + 1.2 * haze);
        c += crest(d, float3(0.0, 0.22, 0.6),  0.50, 0.28, 3.6, 0.018, 0.40, float3(0.055, 0.30, 0.28), float3(0.0010, 0.0230, 0.0250));
        c += crest(d, float3(1.2, 0.12, 2.2), -0.34, 0.22, 1.1, 0.012, 0.30, float3(0.040, 0.24, 0.30), float3(0.0008, 0.0150, 0.0240));
    } else {                        // Silk Ribbon: one folded ribbon of blue light on indigo
        c = float3(0.0014, 0.0014, 0.0068) * (0.4 + 1.2 * haze);
        [unroll] for (int i = 0; i < 7; i++) {
            float q = i / 6.0;
            float y = -0.02 + 0.40 * sin(az + 0.9 + 0.55 * q) + 0.18 * sin(2 * az - 1.0 + 1.5 * q) + 0.26 * (q - 0.5);
            float s = up - y, shine = 0.5 + 0.5 * sin(az * 2 + 2.2 * q + 0.5);
            float3 tone = lerp(float3(0.045, 0.110, 0.42), float3(0.170, 0.075, 0.40), q);
            c += tone * (0.42 * bell(s, 0.009) + 0.085 * smoothstep(0.004, -0.004, s) * exp(min(s, 0) / 0.11)) * (0.15 + 0.85 * shine * shine);
        }
        c *= lerp(1, 0.25, smoothstep(1.0, 1.5, abs(up)));
    }
    // the film is in front: the light keeps to the sides of it
    float front = acos(clamp(-d.z, -1, 1));
    return max(c, 0) * lerp(0.35, 1.0, smoothstep(0.35, 1.05, front));
}

float4 ps_bake(V i) : SV_Target {
    float2 q = i.uv * 2 - 1;
    int f = (int)(bake.y + 0.5);
    float3 d = f == 0 ? float3(1, -q.y, -q.x) : f == 1 ? float3(-1, -q.y, q.x) : f == 2 ? float3(q.x, 1, q.y)
             : f == 3 ? float3(q.x, -1, -q.y) : f == 4 ? float3(q.x, -q.y, 1) : float3(-q.x, -q.y, -1);
    return float4(light(normalize(d), (int)(bake.x + 0.5)), 1);
}

// ---- a frame ----
float3 turned(float3 d) { return float3(ey.w * d.x + ez.w * d.z, d.y, -ez.w * d.x + ey.w * d.z); }
float3 at(float3 d, float lod) { return ex.w > 0.5 ? sky.SampleLevel(smp, turned(normalize(d)), lod).rgb : float3(0, 0, 0); }
// (the film's shoulder: bright light rolls off instead of clipping to flat colour)
float3 shoulder(float3 c) { return 1 - exp(-c * 1.35); }
bool meet(float3 d, float3 c, float3 r, float3 u, out float2 xy, out float t) {
    float3 n = cross(r, u);
    float q = dot(d, n);
    t = abs(q) > 1e-6 ? dot(c - eye.xyz, n) / q : -1;
    float3 h = eye.xyz + d * t - c;
    xy = float2(dot(h, r), dot(h, u));
    return t > 0;
}
float box(float2 p, float2 b, float r) {
    float2 q = abs(p) - b + r;
    return length(max(q, 0)) + min(max(q.x, q.y), 0) - r;
}
float3 encode(float3 c) { return c <= 0.0031308 ? 12.92 * c : 1.055 * pow(abs(c), 1.0 / 2.4) - 0.055; }

float4 ps_main(V i) : SV_Target {
    float3 v = float3(lerp(tans.x, tans.y, i.uv.x), lerp(tans.z, tans.w, i.uv.y), -1);
    float3 d = normalize(ex.xyz * v.x + ey.xyz * v.y + ez.xyz * v.z);
    float px = (tans.y - tans.x) * length(ddx(i.uv) + ddy(i.uv));             // about a pixel, radians
    float4 o = ex.w > 0.5 ? float4(shoulder(at(d, 0)), 1) : float4(0, 0, 0, 0);
    float2 xy; float t;
    if (fc.w > 0.5 && meet(d, fc.xyz, fr.xyz, fu.xyz, xy, t)) {
        float s = box(xy, float2(fr.w, fu.w), 0), e = px * t;
        o *= smoothstep(-1.5 * e, -0.3 * e, s);                               // clear over the film, just inside its edge
        float ring = pane.z * smoothstep(0.5 * e, 1.5 * e, s) * (1 - smoothstep(0.004 * t, 0.004 * t + e, s));
        o = lerp(o, float4(0.074, 0.366, 1.0, 1), ring);
        // the aiming dots: white with a dark edge, blue and wider as the trigger is pressed
        [unroll] for (int k = 0; k < 2; k++) {
            float m = length(xy - dots[k].xy), rr = t * (0.0042 + 0.0050 * dots[k].w);
            float dark = 0.6 * (1 - smoothstep(rr, rr * 1.9, m)), lit = 1 - smoothstep(rr - 0.7 * e, rr + 0.7 * e, m);
            o = lerp(o, float4(0, 0, 0, 1), dark * dots[k].z);
            o = lerp(o, float4(lerp(float3(0.9, 0.9, 0.9), float3(0.074, 0.366, 1.0), dots[k].w), 1), lit * dots[k].z);
        }
    }
    if (pc.w > 0.5 && meet(d, pc.xyz, pr.xyz, pu.xyz, xy, t)) {
        float2 b = float2(pr.w, pu.w);
        float r = pane.x, s = box(xy, b, r), e = px * t;
        // its shadow on what is behind
        o.rgb *= 1 - 0.45 * exp(-max(s, 0) / (r * 0.9)) * step(0, s);
        if (s < e) {
            float h = e * 0.5;
            float2 g = normalize(float2(box(xy + float2(h, 0), b, r) - box(xy - float2(h, 0), b, r),
                                        box(xy + float2(0, h), b, r) - box(xy - float2(0, h), b, r)) + 1e-9);
            float bevel = r * 0.85, x = saturate(1 + s / bevel);              // 0 on the flat .. 1 at the edge
            float bend = x * x * x;                                           // a rounded edge: steeper toward its end
            float3 dir = pr.xyz * g.x + pu.xyz * g.y, n = cross(pr.xyz, pu.xyz);
            // the rim: the background from round the corner, each colour bent a little differently
            float3 rim = float3(at(d - dir * bend * 1.00, 1).r, at(d - dir * bend * 1.10, 1).g, at(d - dir * bend * 1.22, 1).b);
            float3 mid = at(d + (pr.xyz * xy.x + pu.xyz * xy.y) * 0.08, 5.0);
            float on = smoothstep(0.02, 0.45, x);
            float3 c = lerp(lerp(shoulder(mid * 1.9), tint.rgb, tint.w), shoulder(rim * 1.9) * 0.92 + 0.012, on);
            // light on the edge: from the upper left, and thrown back at the lower right
            float3 nn = normalize(n * (1.02 - x) + dir * x);
            float3 lamp = normalize(pr.xyz * -0.55 + pu.xyz * 0.80 + n * 0.35);
            float spec = pow(saturate(dot(nn, lamp)), 9) + 0.55 * pow(saturate(dot(nn, normalize(-lamp + n * 0.8))), 12);
            float hair = smoothstep(-2.6 * e, -1.2 * e, s) * (0.10 + 0.55 * saturate(0.5 + 0.6 * dot(g, float2(-0.57, 0.82))));
            c += spec * x * 0.55 + hair;
            c += pane.y * float3(0.05, 0.25, 0.70) * smoothstep(0.55, 1.0, x);
            float a = lerp(0.74, 0.40, on);                                   // what shows through where nothing is drawn behind
            a = saturate(a + 0.5 * hair + 0.4 * spec * x) * smoothstep(e, 0, s);
            o = float4(c * a + o.rgb * (1 - a), a + o.a * (1 - a));
        }
    }
    // a little noise under one step of 8 bits: slow gradients in the dark would band
    float2 pq = i.pos.xy;
    float z = h13(float3(pq, 1)) + h13(float3(pq, 7)) - 1;
    float3 c8 = encode(saturate(o.rgb)) + z / 255.0 * step(1e-4, o.a);
    c8 = saturate(c8);
    if (eye.w > 0.5) return float4(c8, o.a);
    return float4(c8 <= 0.04045 ? c8 / 12.92 : pow(abs((c8 + 0.055) / 1.055), 2.4), o.a);
}

// the controls' picture (premultiplied as Qt gives it, in its own encoding) as the compositor blends it: in linear light
float4 ps_picture(V i) : SV_Target {
    float4 c = pic.SampleLevel(smp, i.uv, 0);
    float3 s = c.a > 0.002 ? saturate(c.rgb / c.a) : float3(0, 0, 0);
    float3 l = (s <= 0.04045 ? s / 12.92 : pow(abs((s + 0.055) / 1.055), 2.4)) * c.a;
    return float4(eye.w > 0.5 ? encode(l) : l, c.a);
}
"""


# ---- Direct3D 11 structures ----------------------------------------------------------------

class _BufferDesc(Structure):
    _fields_ = [("ByteWidth", c_uint32), ("Usage", c_uint32), ("BindFlags", c_uint32), ("CPUAccessFlags", c_uint32),
                ("MiscFlags", c_uint32), ("StructureByteStride", c_uint32)]


class _InitData(Structure):
    _fields_ = [("pSysMem", c_void_p), ("SysMemPitch", c_uint32), ("SysMemSlicePitch", c_uint32)]


class _Tex2DDesc(Structure):
    _fields_ = [("Width", c_uint32), ("Height", c_uint32), ("MipLevels", c_uint32), ("ArraySize", c_uint32),
                ("Format", c_uint32), ("SampleCount", c_uint32), ("SampleQuality", c_uint32), ("Usage", c_uint32),
                ("BindFlags", c_uint32), ("CPUAccessFlags", c_uint32), ("MiscFlags", c_uint32)]


class _ViewDesc(Structure):
    """RTV / DSV / SRV descriptions: format, dimension, then a union (DSV: flags first)."""
    _fields_ = [("Format", c_uint32), ("Dim", c_uint32), ("u", c_uint32 * 4)]


class _SamplerDesc(Structure):
    _fields_ = [("Filter", c_uint32), ("AddressU", c_uint32), ("AddressV", c_uint32), ("AddressW", c_uint32),
                ("MipLODBias", c_float), ("MaxAnisotropy", c_uint32), ("ComparisonFunc", c_uint32),
                ("BorderColor", c_float * 4), ("MinLOD", c_float), ("MaxLOD", c_float)]


class _Viewport(Structure):
    _fields_ = [("X", c_float), ("Y", c_float), ("W", c_float), ("H", c_float), ("MinDepth", c_float),
                ("MaxDepth", c_float)]


class _Mapped(Structure):
    _fields_ = [("pData", c_void_p), ("RowPitch", c_uint32), ("DepthPitch", c_uint32)]


_P = POINTER(c_void_p)


def _check(hr, what):
    if hr != 0:
        raise OSError(f"{what} failed (0x{hr & 0xFFFFFFFF:08X})")


def compile_hlsl(src: str, entry: str, target: str) -> bytes:
    """HLSL -> bytecode by Windows' own d3dcompiler_47."""
    dll = ctypes.WinDLL("d3dcompiler_47")
    fn = dll.D3DCompile
    fn.restype = ctypes.c_long
    fn.argtypes = [c_char_p, c_size_t, c_char_p, c_void_p, c_void_p, c_char_p, c_char_p, c_uint32, c_uint32,
                   _P, _P]
    code, err = c_void_p(), c_void_p()
    data = src.encode()
    hr = fn(data, len(data), b"quest_sky", None, None, entry.encode(), target.encode(), 1 << 11, 0,
            byref(code), byref(err))         # OPTIMIZATION_LEVEL3
    text = ""
    if err:
        p = _com(err, 3, c_void_p)(err)
        n = _com(err, 4, c_size_t)(err)
        text = ctypes.string_at(p, n).decode(errors="replace")
        _release(err)
    if hr != 0 or not code:
        raise OSError(f"the headset background's shader {entry} did not compile: {text}")
    p = _com(code, 3, c_void_p)(code)
    n = _com(code, 4, c_size_t)(code)
    out = ctypes.string_at(p, n)
    _release(code)
    return out


def offscreen():
    """A Direct3D 11 device on the default graphics card, for drawing without a headset: (device, context)."""
    dev, ctx, got = c_void_p(), c_void_p(), c_int32()
    levels = (c_int32 * 2)(0xB100, 0xB000)
    _check(ctypes.windll.d3d11.D3D11CreateDevice(None, 1, None, 0, levels, 2, 7, byref(dev), byref(got),
                                                 byref(ctx)), "D3D11CreateDevice")
    return dev, ctx


class SkyRenderer:
    """The background, the controls' pane and the controls' picture on one device.

    `fmt`: the targets' DXGI format -- an sRGB one has the hardware encode, otherwise the shader does."""

    def __init__(self, dev, ctx, fmt: int):
        self.dev, self.ctx, self.fmt = dev, ctx, int(fmt)
        self._made: list = []                    # every COM object but the ones below, released on close
        self._target_rtv: Dict[int, c_void_p] = {}
        self._cube = self._cube_srv = None
        self._faces: list = []
        self._pic = self._pic_srv = None
        self._pic_size: Optional[Tuple[int, int]] = None
        self.sky: Optional[str] = None
        d, c = dev, ctx
        self._create_tex = _com(d, 5, ctypes.c_long, POINTER(_Tex2DDesc), c_void_p, _P)
        self._create_srv = _com(d, 7, ctypes.c_long, c_void_p, c_void_p, _P)
        self._create_rtv = _com(d, 9, ctypes.c_long, c_void_p, POINTER(_ViewDesc), _P)
        self._ps_srv = _com(c, 8, None, c_uint32, c_uint32, _P)
        self._ps_set = _com(c, 9, None, c_void_p, c_void_p, c_uint32)
        self._ps_smp = _com(c, 10, None, c_uint32, c_uint32, _P)
        self._vs_set = _com(c, 11, None, c_void_p, c_void_p, c_uint32)
        self._draw = _com(c, 13, None, c_uint32, c_uint32)
        self._ps_cb = _com(c, 16, None, c_uint32, c_uint32, _P)
        self._ia_layout = _com(c, 17, None, c_void_p)
        self._ia_topo = _com(c, 24, None, c_uint32)
        self._om_rt = _com(c, 33, None, c_uint32, _P, c_void_p)
        self._om_blend = _com(c, 35, None, c_void_p, c_void_p, c_uint32)
        self._rs_state = _com(c, 43, None, c_void_p)
        self._rs_vp = _com(c, 44, None, c_uint32, POINTER(_Viewport))
        self._update = _com(c, 48, None, c_void_p, c_uint32, c_void_p, c_void_p, c_uint32, c_uint32)
        self._gen_mips = _com(c, 54, None, c_void_p)
        self._frame = np.zeros((15, 4), np.float32)
        try:
            self.vs = self._shader("vs_main", "vs_5_0", 12)
            self.ps = self._shader("ps_main", "ps_5_0", 15)
            self.ps_bake = self._shader("ps_bake", "ps_5_0", 15)
            self.ps_picture = self._shader("ps_picture", "ps_5_0", 15)
            self.cb, self.cb_bake = self._constants(240), self._constants(16)
            self.sampler = c_void_p()
            _check(_com(d, 23, ctypes.c_long, POINTER(_SamplerDesc), _P)(
                d, byref(_SamplerDesc(0x15, 3, 3, 3, 0.0, 1, 1, (c_float * 4)(), 0.0, 3.4e38)), byref(self.sampler)),
                "CreateSamplerState")
            self._made.append(self.sampler)
        except Exception:
            self.close()
            raise

    def _shader(self, entry: str, target: str, slot: int) -> c_void_p:
        code = compile_hlsl(SHADER, entry, target)
        out = c_void_p()
        _check(_com(self.dev, slot, ctypes.c_long, c_char_p, c_size_t, c_void_p, _P)(
            self.dev, code, len(code), None, byref(out)), f"Create shader {entry}")
        self._made.append(out)
        return out

    def _constants(self, size: int) -> c_void_p:
        buf = c_void_p()
        _check(_com(self.dev, 3, ctypes.c_long, POINTER(_BufferDesc), POINTER(_InitData), _P)(
            self.dev, byref(_BufferDesc(size, 0, 4, 0, 0, 0)), None, byref(buf)), "CreateBuffer")
        self._made.append(buf)
        return buf

    def _pass(self, rtv, w: int, h: int, ps, srvs: Sequence) -> None:
        c = self.ctx
        self._om_rt(c, 0, None, None)
        views = (c_void_p * 2)(*srvs)
        self._ps_srv(c, 0, 2, ctypes.cast(views, _P))
        self._ia_layout(c, None)
        self._ia_topo(c, 4)                                     # TRIANGLELIST
        self._vs_set(c, self.vs, None, 0)
        self._ps_set(c, ps, None, 0)
        cbs = (c_void_p * 2)(self.cb, self.cb_bake)
        self._ps_cb(c, 0, 2, ctypes.cast(cbs, _P))
        self._ps_smp(c, 0, 1, byref(self.sampler))
        self._rs_state(c, None)
        self._rs_vp(c, 1, byref(_Viewport(0.0, 0.0, float(w), float(h), 0.0, 1.0)))
        self._om_blend(c, None, None, 0xFFFFFFFF)
        self._om_rt(c, 1, byref(rtv), None)
        self._draw(c, 3, 0)
        self._om_rt(c, 0, None, None)
        none = (c_void_p * 2)()
        self._ps_srv(c, 0, 2, ctypes.cast(none, _P))

    def set_sky(self, name: Optional[str]) -> None:
        """Paint a background (`SKIES`) into the cube; None: none, and its memory is given back."""
        if name == self.sky:
            return
        if name is None:
            self._drop_cube()
            return
        which = SKIES[name]
        if self._cube is None:
            self._cube, self._cube_srv = c_void_p(), c_void_p()
            levels = int(np.log2(FACE)) + 1
            _check(self._create_tex(self.dev, byref(_Tex2DDesc(FACE, FACE, levels, 6, RGBA16F, 1, 0, 0, 0x28, 0, 5)), None,
                                    byref(self._cube)), "CreateTexture2D (background)")      # GENERATE_MIPS | TEXTURECUBE
            _check(self._create_srv(self.dev, self._cube, byref(_ViewDesc(RGBA16F, 9, (c_uint32 * 4)(0, levels))),
                                    byref(self._cube_srv)), "CreateShaderResourceView (background)")
            for f in range(6):
                rtv = c_void_p()
                _check(self._create_rtv(self.dev, self._cube, byref(_ViewDesc(RGBA16F, 5, (c_uint32 * 4)(0, f, 1))),
                                        byref(rtv)), "CreateRenderTargetView (background)")
                self._faces.append(rtv)
        for f, rtv in enumerate(self._faces):
            k = np.array([which, f, 0, 0], np.float32)
            self._update(self.ctx, self.cb_bake, 0, None, k.ctypes.data, 0, 0)
            self._pass(rtv, FACE, FACE, self.ps_bake, (None, None))
        self._gen_mips(self.ctx, self._cube_srv)
        self.sky = name

    def _rtv_for(self, target) -> c_void_p:
        key = int(target if isinstance(target, int) else target.value)
        rtv = self._target_rtv.get(key)
        if rtv is None:
            rtv = c_void_p()
            _check(self._create_rtv(self.dev, c_void_p(key), byref(_ViewDesc(self.fmt, 4)), byref(rtv)),
                   "CreateRenderTargetView (target)")
            self._target_rtv[key] = rtv
        return rtv

    def forget_targets(self) -> None:
        """The swapchains went (made again at another size): let go of the views of their pictures."""
        for rtv in self._target_rtv.values():
            _release(rtv)
        self._target_rtv.clear()

    def draw(self, target, w: int, h: int, fov: Sequence[float], eye: Sequence[float], axes: Sequence[Sequence[float]],
             turn: float = 0.0, film=None, pane=None, film_lit: bool = False, pane_lit: bool = False,
             tint: Sequence[float] = (0.01, 0.01, 0.015), tint_amount: float = 0.42,
             dots: Sequence[Sequence[float]] = ()) -> None:
        """One eye's view into `target` (an ID3D11Texture2D, w x h). `fov`: its angles left, right, up, down (radians);
        `eye`: where it is; `axes`: its right, up and back. `turn`: the background's heading (radians, about up).
        `film` / `pane`: (middle, right, up, width, height) in metres, or None; the pane is drawn PANE_PAD larger all
        round. `..._lit`: a controller points at it. `tint`: the pane's colour, linear.
        `dots`: at most two spots pointed at on the film, (across, up from its middle in metres, shows, pressed)."""
        f = self._frame
        f[:] = 0
        f[0] = np.tan(np.asarray(fov, np.float64))
        f[1] = (*eye, 0.0 if self.fmt in _SRGB else 1.0)
        f[2, :3], f[3, :3], f[4, :3] = axes
        f[2, 3], f[3, 3], f[4, 3] = 1.0 if self.sky else 0.0, np.cos(turn), np.sin(turn)
        if film is not None:
            f[5, :3], f[6, :3], f[7, :3] = film[0], film[1], film[2]
            f[5, 3], f[6, 3], f[7, 3] = 1.0, film[3] / 2, film[4] / 2
        if pane is not None:
            pad = pane[3] * PANE_PAD
            f[8, :3], f[9, :3], f[10, :3] = pane[0], pane[1], pane[2]
            f[8, 3], f[9, 3], f[10, 3] = 1.0, pane[3] / 2 + pad, pane[4] / 2 + pad
            f[11, 0] = min(pane[3] * PANE_RADIUS, pane[4] / 2)
        f[11, 1], f[11, 2] = float(pane_lit), float(film_lit)
        f[12] = (*tint, tint_amount)
        for i, d in enumerate(dots[:2]):
            f[13 + i] = d
        self._update(self.ctx, self.cb, 0, None, f.ctypes.data, 0, 0)
        self._pass(self._rtv_for(target), w, h, self.ps, (self._cube_srv if self.sky else None, None))

    def picture(self, target, w: int, h: int, rgba: np.ndarray) -> None:
        """The controls' picture (H x W x 4, premultiplied as Qt gives it) into `target`, ready to be blended."""
        rgba = np.ascontiguousarray(rgba)
        ph, pw = rgba.shape[:2]
        if self._pic_size != (pw, ph):
            self._drop_picture()
            self._pic, self._pic_srv = c_void_p(), c_void_p()
            _check(self._create_tex(self.dev, byref(_Tex2DDesc(pw, ph, 1, 1, RGBA8, 1, 0, 0, 8, 0, 0)), None,
                                    byref(self._pic)), "CreateTexture2D (controls)")
            _check(self._create_srv(self.dev, self._pic, None, byref(self._pic_srv)), "CreateShaderResourceView (controls)")
            self._pic_size = (pw, ph)
        self._update(self.ctx, self._pic, 0, None, rgba.ctypes.data, pw * 4, 0)
        self._frame[:] = 0
        self._frame[1, 3] = 0.0 if self.fmt in _SRGB else 1.0
        self._update(self.ctx, self.cb, 0, None, self._frame.ctypes.data, 0, 0)
        self._pass(self._rtv_for(target), w, h, self.ps_picture, (None, self._pic_srv))

    def _drop_cube(self) -> None:
        for obj in self._faces + [self._cube_srv, self._cube]:
            _release(obj)
        self._faces, self._cube, self._cube_srv, self.sky = [], None, None, None

    def _drop_picture(self) -> None:
        for obj in (self._pic_srv, self._pic):
            _release(obj)
        self._pic = self._pic_srv = self._pic_size = None

    def close(self) -> None:
        self.forget_targets()
        self._drop_cube()
        self._drop_picture()
        for obj in reversed(self._made):
            _release(obj)
        self._made.clear()


def read_back(dev, ctx, tex, w: int, h: int) -> np.ndarray:
    """A w x h 8-bit RGBA texture's pixels (H x W x 4), through a staging copy -- for the checks."""
    staging = c_void_p()
    _check(_com(dev, 5, ctypes.c_long, POINTER(_Tex2DDesc), c_void_p, _P)(
        dev, byref(_Tex2DDesc(w, h, 1, 1, RGBA8_SRGB, 1, 0, 3, 0, 0x20000, 0)), None, byref(staging)),
        "CreateTexture2D (staging)")
    try:
        _com(ctx, 47, None, c_void_p, c_void_p)(ctx, staging, tex)                     # CopyResource
        m = _Mapped()
        _check(_com(ctx, 14, ctypes.c_long, c_void_p, c_uint32, c_uint32, c_uint32, POINTER(_Mapped))(
            ctx, staging, 0, 1, 0, byref(m)), "Map")
        try:
            raw = ctypes.string_at(m.pData, m.RowPitch * h)
        finally:
            _com(ctx, 15, None, c_void_p, c_uint32)(ctx, staging, 0)
        return np.frombuffer(raw, np.uint8).reshape(h, m.RowPitch // 4, 4)[:, :w].copy()
    finally:
        _release(staging)


def target_texture(dev, w: int, h: int, fmt: int = RGBA8_SRGB) -> c_void_p:
    """A plain w x h texture to draw into (the checks' stand-in for a swapchain image)."""
    tex = c_void_p()
    _check(_com(dev, 5, ctypes.c_long, POINTER(_Tex2DDesc), c_void_p, _P)(
        dev, byref(_Tex2DDesc(w, h, 1, 1, fmt, 1, 0, 0, 0x20 | 0x8, 0, 0)), None, byref(tex)),
        "CreateTexture2D (target)")
    return tex
