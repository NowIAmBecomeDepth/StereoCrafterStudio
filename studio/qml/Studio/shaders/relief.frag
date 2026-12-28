#version 440
// Auto Mode's Convergence and Depth popups (AutoConvertMode.qml ReliefView; user, 2026-11-17): the frame in 3D at
// the Depth setting (relief.py's pictures at the two DEPTH_LEVELS either side of it, blended by `blend`) and a glass
// SCREEN plane at the convergence. A pixel nearer than the plane comes out at you: full colour, an accent glow round
// it; one behind it is seen through the glass. Everything per pixel: either slider moves only uniforms -- no picture
// is made again. Compiled to relief.frag.qsb (pyside6-qsb, see the README beside it).
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float conv;          // 0: the farthest depth at the screen .. 1: the nearest
    float blend;         // 0: the lower depth's pictures alone .. 1: the upper's
    vec2 texel;          // one pixel of the pictures, 0..1
    vec4 accent;         // the glow round what comes out
    vec4 glass;          // the plane's tint (a: how much)
    vec2 q0;             // the plane's corners, 0..1: top-left, top-right, bottom-right, bottom-left
    vec2 q1;
    vec2 q2;
    vec2 q3;
};
layout(binding = 1) uniform sampler2D colorA;
layout(binding = 2) uniform sampler2D levelA;
layout(binding = 3) uniform sampler2D colorB;
layout(binding = 4) uniform sampler2D levelB;

float side(vec2 p, vec2 a, vec2 b) { return (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x); }

float segDist(vec2 p, vec2 a, vec2 b) {
    vec2 pa = (p - a) / texel, ba = (b - a) / texel;
    float h = clamp(dot(pa, ba) / max(dot(ba, ba), 1e-6), 0.0, 1.0);
    return length(pa - ba * h);
}

bool frontA(vec2 uv) { return texture(colorA, uv).a > 0.5 && texture(levelA, uv).r > conv; }
bool frontB(vec2 uv) { return texture(colorB, uv).a > 0.5 && texture(levelB, uv).r > conv; }

// one depth's picture with the plane: `which` 0 = A, 1 = B
vec4 shade(vec2 uv, int which, bool inside, float edge) {
    vec4 c = which == 0 ? texture(colorA, uv) : texture(colorB, uv);
    float lv = which == 0 ? texture(levelA, uv).r : texture(levelB, uv).r;
    bool front = c.a > 0.5 && lv > conv;
    vec4 res = vec4(c.rgb * c.a, c.a);
    if (front)
        return res;
    if (inside) {
        res = res * (1.0 - glass.a) + vec4(glass.rgb, 1.0) * glass.a;
        if (c.a > 0.5) res.rgb *= 0.86;                     // what's behind the screen: a shade back
    }
    res = mix(res, vec4(1.0), edge);
    // the glow: how much of what comes out is near (two rings of taps)
    float g = 0.0;
    for (int i = 0; i < 12; ++i) {
        float a = 6.2831853 * float(i) / 12.0;
        vec2 d = vec2(cos(a), sin(a)) * texel;
        bool n3 = which == 0 ? frontA(uv + d * 3.0) : frontB(uv + d * 3.0);
        bool n7 = which == 0 ? frontA(uv + d * 7.0) : frontB(uv + d * 7.0);
        g += n3 ? 1.0 : 0.0;
        g += n7 ? 0.6 : 0.0;
    }
    float glow = clamp(g / 19.2, 0.0, 1.0) * 0.6;
    return res * (1.0 - glow) + vec4(accent.rgb, 1.0) * glow;
}

void main() {
    vec2 uv = qt_TexCoord0;
    float s0 = side(uv, q0, q1), s1 = side(uv, q1, q2), s2 = side(uv, q2, q3), s3 = side(uv, q3, q0);
    bool inside = (s0 >= 0.0 && s1 >= 0.0 && s2 >= 0.0 && s3 >= 0.0) || (s0 <= 0.0 && s1 <= 0.0 && s2 <= 0.0 && s3 <= 0.0);
    float e = min(min(segDist(uv, q0, q1), segDist(uv, q1, q2)), min(segDist(uv, q2, q3), segDist(uv, q3, q0)));
    float edge = (1.0 - smoothstep(0.6, 1.8, e)) * 0.9;
    vec4 res = shade(uv, 0, inside, edge);
    if (blend > 0.001)
        res = mix(res, shade(uv, 1, inside, edge), blend);
    fragColor = res * qt_Opacity;
}
