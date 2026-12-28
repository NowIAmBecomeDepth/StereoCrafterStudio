#version 440
// Glass over a poster (user, 2026-12-05: "i basically just wanted a similar glass layer to the grabber but with maybe
// some scratches on it and a little grain, and mouse hovering over it reflects" -- after an ice version: "too
// rough"). A clear slab like the stage key's: its rim bends the poster in and splits the colours a little, a light
// catches the rim from the top left; on it a few long faint scratches and many fine ones, a little grain; under the
// pointer a soft glossy reflection, the scratches near it glinting. Static but for the pointer (hover 0 while a job
// runs). ProjectPicker.qml's tiles, under Liquid Glass only. Compile: see README.md beside this file.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 itemSize;      // px
    vec2 mouse;         // the pointer over it, px
    float radius;       // the frame's corner radius, px
    float seed;         // each poster its own scratches
    float hover;        // 0..1, eased by QML
    // 1 under Liquid Glass; 0 the poster alone, its corners still round (user, 2026-12-05: "fit the corners so they
    // dont collide smooth and sharp ... i want all smooth" -- this draws every poster, the Image under it hidden)
    float glass;
};
layout(binding = 1) uniform sampler2D source;   // the poster

float hash1(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233)) + seed * 1.7) * 43758.5453); }
float hashf(float n) { return fract(sin(n * 91.345 + seed * 3.1) * 47453.5453); }

float sdRoundBox(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + vec2(r);
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

// how much of a scratch from a to b lies on p (width w px), fading toward its ends
float scratch(vec2 p, vec2 a, vec2 b, float w) {
    vec2 ab = b - a;
    float t = clamp(dot(p - a, ab) / max(dot(ab, ab), 1e-4), 0.0, 1.0);
    float d = length(p - a - ab * t);
    return smoothstep(w, 0.0, d) * sin(3.14159 * t);
}

void main() {
    vec2 uv = qt_TexCoord0;
    vec2 px = uv * itemSize;
    vec2 c = itemSize * 0.5;
    float d = sdRoundBox(px - c, c, radius);
    float alpha = clamp(0.5 - d, 0.0, 1.0);

    // the rim, as the stage key's glass: a quarter-round bevel bending the poster inward
    float e = 0.75;
    vec2 g = vec2(sdRoundBox(px - c + vec2(e, 0.0), c, radius) - sdRoundBox(px - c - vec2(e, 0.0), c, radius),
                  sdRoundBox(px - c + vec2(0.0, e), c, radius) - sdRoundBox(px - c - vec2(0.0, e), c, radius));
    vec2 n = length(g) > 1e-5 ? normalize(g) : vec2(0.0);
    float bevel = 7.0;
    float u = 1.0 - clamp(-d / bevel, 0.0, 1.0);          // 1 at the edge
    float slope = min(u / sqrt(max(1.0 - u * u, 0.02)), 3.0);
    vec2 off = -n * slope * 0.16 * bevel / itemSize * glass;
    float k = 0.12;
    vec3 col;
    col.r = texture(source, clamp(uv + off * (1.0 + k), vec2(0.002), vec2(0.998))).r;
    col.g = texture(source, clamp(uv + off, vec2(0.002), vec2(0.998))).g;
    col.b = texture(source, clamp(uv + off * (1.0 - k), vec2(0.002), vec2(0.998))).b;

    // the rim catching the top-left light, its far side a little
    vec2 L = normalize(vec2(-0.65, -0.75));
    float facing = dot(n, L);
    float rim = pow(u, 6.0);
    col += vec3(0.95, 0.97, 1.0) * rim * (max(facing, 0.0) * 0.55 + max(-facing, 0.0) * 0.18) * glass;
    // a faint sheen across the top left
    col += smoothstep(0.7, 0.0, uv.x + uv.y * 0.7) * 0.06 * glass;

    // the pointer's reflection: a soft gloss round it
    float md = length(px - mouse);
    float gloss = exp(-md * md / (2.0 * 14.0 * 14.0)) * 0.22 * hover * glass;
    col += vec3(0.96, 0.98, 1.0) * gloss;

    // scratches: a few long faint ones, many short fine ones; they glint near the pointer
    float s = 0.0;
    for (int i = 0; i < 6; i++) {
        float fi = float(i) + 1.0;
        vec2 a = vec2(hashf(fi), hashf(fi + 0.5)) * itemSize;
        float ang = hashf(fi + 0.9) * 3.14159;
        float len = mix(0.4, 0.9, hashf(fi + 1.3)) * itemSize.y;
        s += scratch(px, a, a + vec2(cos(ang), sin(ang)) * len, 0.55) * mix(0.35, 0.8, hashf(fi + 2.1));
    }
    for (int i = 0; i < 18; i++) {
        float fi = float(i) + 20.0;
        vec2 a = vec2(hashf(fi), hashf(fi + 0.5)) * itemSize;
        float ang = 0.6 + hashf(fi + 0.9) * 0.9;           // the fine ones mostly one way, as from wiping
        float len = mix(4.0, 14.0, hashf(fi + 1.3));
        s += scratch(px, a, a + vec2(cos(ang), sin(ang)) * len, 0.4) * 0.5;
    }
    float glint = exp(-md * md / (2.0 * 22.0 * 22.0)) * hover;
    col += vec3(0.92, 0.96, 1.0) * clamp(s, 0.0, 1.0) * (0.07 + 0.35 * glint) * glass;

    // a little grain
    col += (hash1(floor(px)) - 0.5) * 0.035 * glass;

    fragColor = vec4(clamp(col, 0.0, 1.0), 1.0) * alpha * qt_Opacity;
}
