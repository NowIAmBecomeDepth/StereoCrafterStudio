#version 440
// What the liquid glass bends: textures drawn here, not pictures on disk. `mode` picks one; `shift` slides
// it (the lab's Drift, off unless asked; frozen while a job runs). Each is static -- drawn again only when
// the window, the mode, the colours or `shift` change.
// Studio's copy (Main.qml, under Liquid Glass); the lab's own is prototypes/liquid_glass_lab/backdrop.frag.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 size;          // px
    float mode;         // 0 stripes, 1 grid, 2 aurora, 3 dots, 4 checker, 5 waves, 6 theme glow, 7 rings,
                        // 8 textured gradient
    float shift;        // px the pattern has slid
    float scale;        // pattern size, 1 = default
    vec4 ground;        // the theme's ground (mode 6) / dark ink (others)
    vec4 accent;        // the theme's accent
    vec4 paper;         // light ink
    // mode 8, the textured gradients (user, 2026-12-03: "just include all the gradients and textures in that
    // twitter post" -- the twenty of a set posted on X, drawn here from their colour stops and effects):
    // five colour stops top to bottom, and the card's own effect
    vec4 c0;            // 0 %
    vec4 c1;            // 25 %
    vec4 c2;            // 50 %
    vec4 c3;            // 75 %
    vec4 c4;            // 100 %
    float effect;       // 0..19 in the post's order (Theme.liquidGradients); 20..22 the light leaks
    float dpr;          // screen pixels per px: the light leaks' grain is one SCREEN pixel
    // The background and its texture are chosen apart (user, 2026-12-07: "rework the textures to work on any
    // background"): what lies under (a gradient's stops, a light leak, or the user's picture) and, over it, any of
    // the textures -- the twenty cards' effects and the three made for the light leaks -- at Texture Size
    float bgKind;       // 0 a gradient (c0..c4), 1 a light leak (c0..c4 its indigo, `leak` which), 2 the picture
    float leak;         // 0 Prism Leak, 1 Coral Beam, 2 Violet Lines, 3 Teal Drift, 4 Amber Burn, 5 Emerald Prism,
                        // 6 Ocean Ember, 7 Crimson Night, 8 Night Dune, 9 Orbit Rim, 10 Silk Ribbon, 11 Ember Arc,
                        // 12 Violet Dawn
    float pattern;      // -1 none; 0..19 the cards' effects; 20 rings, 21 halftone, 22 dot grid
    vec2 picSize;       // the picture's own size, px (cover-cropped to the window as the Image was)
    float texLevel;     // the texture's marks lighter (+) or darker (-), -1..1, 0 as made (user, 2026-12-07)
    float picGrain;     // 1: the picture is one of Studio's light streak pictures (user, 2026-12-08) -- the light
                        // leaks' grain on it, one screen pixel each, so it stays sharp full-screen at 4K
    // The window as one glass slab (user, 2026-12-14: "lets add that glass slab effect to the entire studio window",
    // after the splash's rim): inside a band along the window's edge the backdrop is read from further in -- the
    // deeper into the band, the further (t^2) -- the band lit toward the top left and
    // shaded at the bottom right. In the backdrop itself, so every glass pane (which reads this picture) sees it bent
    // too, and nothing is drawn twice. 0 (the default: the tool windows' backdrops) = no rim.
    float rimBand;      // px, 0 = off
    float rimRadius;    // the window's corner, px
    float rimLight;     // the band's light and shade, 0..1
};
layout(binding = 1) uniform sampler2D picture;

float aa(float v, float w) { return smoothstep(-w, w, v); }

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}
float vnoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash21(i), hash21(i + vec2(1.0, 0.0)), u.x),
               mix(hash21(i + vec2(0.0, 1.0)), hash21(i + vec2(1.0, 1.0)), u.x), u.y);
}
float fbm(vec2 p) {
    float v = 0.0, a = 0.5;
    for (int k = 0; k < 4; ++k) { v += a * vnoise(p); p = p * 2.03 + vec2(17.1, 9.2); a *= 0.5; }
    return v;
}
float luma(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }

vec3 gradAt(float t) {
    t = clamp(t, 0.0, 1.0) * 4.0;
    if (t < 1.0) return mix(c0.rgb, c1.rgb, t);
    if (t < 2.0) return mix(c1.rgb, c2.rgb, t - 1.0);
    if (t < 3.0) return mix(c2.rgb, c3.rgb, t - 2.0);
    return mix(c3.rgb, c4.rgb, t - 3.0);
}

// a mark on the colour: lighter on dark colour, darker on light, turning over at mid-grey. The turn was 0.38..0.62,
// where the marks faded to nothing -- a band of a gradient with no texture at all (user, 2026-12-20: "the texture
// is fading out in the background"); now 0.46..0.54, just wide enough to show no seam
vec3 inkOn(vec3 col, float mark, float k) {
    float sgn = 1.0 - 2.0 * smoothstep(0.46, 0.54, luma(col));
    return clamp(col * (1.0 + sgn * mark * k) + vec3(sgn * mark * k * 0.06), 0.0, 1.0);
}

// 3 x 5 pixel glyphs, packed row by row from the top-left (bit 14) -- digits, and the ASCII ramp .:-=+*#%@
float glyphBit(float code, vec2 g) {
    float idx = (4.0 - floor(g.y)) * 3.0 + (2.0 - floor(g.x));
    return mod(floor(code / exp2(idx)), 2.0);
}
float digitCode(float n) {
    if (n < 0.5) return 31599.0; if (n < 1.5) return 11415.0; if (n < 2.5) return 29671.0;
    if (n < 3.5) return 29647.0; if (n < 4.5) return 23497.0; if (n < 5.5) return 31183.0;
    if (n < 6.5) return 31215.0; if (n < 7.5) return 29257.0; if (n < 8.5) return 31727.0;
    return 31695.0;
}
float asciiCode(float n) {
    if (n < 0.5) return 2.0; if (n < 1.5) return 1040.0; if (n < 2.5) return 448.0; if (n < 3.5) return 3640.0;
    if (n < 4.5) return 1488.0; if (n < 5.5) return 21973.0; if (n < 6.5) return 24445.0; if (n < 7.5) return 21157.0;
    return 31719.0;
}
float glyphIn(vec2 f, vec2 lo, vec2 span, float code) {
    vec2 g = (f - lo) / span * vec2(3.0, 5.0);
    return (g.x >= 0.0 && g.y >= 0.0 && g.x < 3.0 && g.y < 5.0) ? glyphBit(code, g) : 0.0;
}
float triSdf(vec2 q, float r) {                     // an equilateral triangle, point up
    const float k = 1.7320508;
    q.x = abs(q.x) - r; q.y = q.y + r / k;
    if (q.x + k * q.y > 0.0) q = vec2(q.x - k * q.y, -k * q.x - q.y) / 2.0;
    q.x -= clamp(q.x, -2.0 * r, 0.0);
    return -length(q) * sign(q.y);
}
float bayer2(vec2 a) { a = floor(a); return fract(a.x * 0.5 + a.y * a.y * 0.75); }
float bayer4(vec2 a) { return bayer2(0.5 * a) * 0.25 + bayer2(a); }
float bayer8(vec2 a) { return bayer4(0.5 * a) * 0.25 + bayer2(a); }

// ---- the light leaks (user, 2026-12-07, after Adam Fuhrer's light pieces): a saturated indigo field (the preset's
// stops) under a vignette; beams that are spectra -- the hue across a wide beam (red, orange, yellow, green) or along a
// long one (coral to magenta); small prismatic flares with rainbow rims where beams end or cross; and very heavy colour
// grain, one SCREEN pixel per grain (`dpr`): sharp full-screen on a 4K monitor at 150 %, not 1.5-pixel blobs.
vec3 spectrumHue(float t) {                 // 0 red .. 1 violet
    t = clamp(t, 0.0, 1.0);
    return clamp(vec3(abs(t * 6.0 - 3.0) - 1.0, 2.0 - abs(t * 6.0 - 2.0), 2.0 - abs(t * 6.0 - 4.0)), 0.0, 1.0);
}
vec2 beamUV(vec2 p, vec2 o, float a, float w) {
    vec2 dir = vec2(cos(a), sin(a));
    return vec2(dot(p - o, vec2(-dir.y, dir.x)) / w, dot(p - o, dir));
}
float beamAlong(float s, float len) { return smoothstep(-len * 0.08, len * 0.05, s) * exp(-max(s - len, 0.0) / (len * 0.35)); }
vec3 spectrumBeam(vec2 p, vec2 o, float a, float w, float len, float k) {
    vec2 u = beamUV(p, o, a, w);
    vec3 c = mix(vec3(1.0, 0.25, 0.20), spectrumHue(0.02 + 0.30 * (u.x * 0.5 + 0.5)), 0.75);
    return c * exp(-u.x * u.x * 0.9) * beamAlong(u.y, len) * k;
}
// a spectrum beam over a chosen stretch of hues (h0 at one side of the beam, h1 at the other)
vec3 hueBeam(vec2 p, vec2 o, float a, float w, float len, float h0, float h1, float k) {
    vec2 u = beamUV(p, o, a, w);
    return spectrumHue(mix(h0, h1, u.x * 0.5 + 0.5)) * exp(-u.x * u.x * 0.9) * beamAlong(u.y, len) * k;
}
// a soft round glow (a film burn's hot core, a halo)
vec3 glow(vec2 uv, vec2 c, vec2 r, vec3 col) {
    vec2 d = (uv - c) / r;
    return col * exp(-dot(d, d));
}
vec3 plainBeam(vec2 p, vec2 o, float a, float w, float len, vec3 c0, vec3 c1, float k) {
    vec2 u = beamUV(p, o, a, w);
    return mix(c0, c1, clamp(u.y / len, 0.0, 1.0)) * exp(-u.x * u.x * 1.4) * beamAlong(u.y, len) * k;
}
vec3 prismFlare(vec2 p, vec2 o, vec2 r, float a, float k) {
    vec2 d = p - o;
    vec2 q = vec2(cos(a) * d.x + sin(a) * d.y, -sin(a) * d.x + cos(a) * d.y) / r;
    float rr = length(q);
    vec3 ring = spectrumHue(clamp(rr * 0.8, 0.0, 1.0)) * exp(-pow(rr - 0.6, 2.0) * 6.0);
    return (ring * 0.8 + vec3(1.0, 0.45, 0.35) * exp(-rr * rr * 3.0)) * k * exp(-rr * rr * 0.6);
}
// ---- the dark purple gradients (user, 2026-12-14, after a set of "2027 dark purple gradients" posted on X): a deep
// violet field, one glowing curve -- a dune's crest, a planet's rim, a ribbon, an arc -- lit in a core and a wide halo,
// under the same grain. `d` is the distance from the curve in window heights.
float sq(float x) { return x * x; }                 // pow(x, 2.0) is undefined for x < 0 on D3D
vec3 curveLight(float d, vec3 c, float core, float halo, float k) {
    return c * (exp(-d * d / (core * core)) + 0.45 * exp(-d * d / (halo * halo))) * k;
}
vec3 purpleCurves(vec2 p, vec2 uv, int v, vec3 col) {
    float S = max(size.y, 1.0);
    vec2 q = p / S;                                 // window heights
    float A = size.x / S;
    float xn = uv.x;
    float px = 1.0 / S;                             // one px in window heights
    if (v == 8) {                                   // Night Dune: a lavender crest under a crescent moon and two stars
        col += glow(uv, vec2(0.20, 0.55), vec2(0.70, 0.30), vec3(0.16, 0.14, 0.42));
        float yc = 0.64 + 0.07 * sin(xn * 4.0 + 0.5) + 0.06 * xn;
        float sl = (0.28 * cos(xn * 4.0 + 0.5) + 0.06) / A;
        float d = (q.y - yc) / sqrt(1.0 + sl * sl);                 // > 0 below the crest
        col += curveLight(d, vec3(0.78, 0.74, 1.0), 0.012, 0.09, 0.75 * (1.15 - 0.6 * xn));
        float below = smoothstep(-0.004, 0.02, d);
        col += vec3(0.40, 0.36, 0.95) * below * exp(-max(d, 0.0) / 0.10) * 0.35;
        col += vec3(0.30, 0.26, 0.80) * below * exp(-max(d, 0.0) / 0.30)
             * (0.5 + 0.5 * sin((q.y + 0.04 * sin(q.x * 3.0)) * 420.0)) * 0.10;        // the sand's ripples
        col *= mix(1.0, 0.55, smoothstep(0.08, 0.40, d));
        vec2 mc = vec2(A * 0.66, 0.22);
        float r = 0.030;
        float disc = 1.0 - smoothstep(r - px, r + px, length(q - mc));
        float bite = 1.0 - smoothstep(r * 0.92 - px, r * 0.92 + px, length(q - mc - vec2(-0.011, -0.010)));
        col += vec3(0.92, 0.92, 1.0) * disc * (1.0 - bite) * 0.95;
        col += vec3(0.45, 0.45, 1.0) * exp(-dot(q - mc, q - mc) / 0.004) * 0.28;
        col += vec3(0.80, 0.80, 1.0) * exp(-dot(q - vec2(A * 0.60, 0.29), q - vec2(A * 0.60, 0.29)) / 0.000018) * 0.8;
        col += vec3(0.80, 0.80, 1.0) * exp(-dot(q - vec2(A * 0.57, 0.30), q - vec2(A * 0.57, 0.30)) / 0.000012) * 0.6;
    } else if (v == 9) {                            // Orbit Rim: a dark planet's edge, cyan inside, pink, then orange haze
        col += glow(uv, vec2(0.55, 0.62), vec2(0.45, 0.14), vec3(0.42, 0.22, 0.32));
        vec2 c = vec2(A * 0.98, 1.32);
        float R = 0.80;
        float d = length(q - c) - R;                                // > 0 outside the planet
        float lit = 0.35 + 0.65 * exp(-sq((q.y - 0.72) / 0.40));
        col = mix(col, col * 0.12 + vec3(0.008, 0.008, 0.025), 1.0 - smoothstep(-px, px, d));
        col += vec3(0.60, 0.90, 1.0) * exp(-d * d / 0.00004) * 1.05 * lit;
        col += vec3(0.35, 0.65, 1.0) * exp(-min(d, 0.0) * min(d, 0.0) / 0.0004) * step(d, 0.0) * 0.35 * lit;
        col += vec3(1.0, 0.45, 0.70) * exp(-sq(d - 0.016) / 0.00020) * 0.75 * lit;
        col += vec3(1.0, 0.50, 0.22) * exp(-sq(d - 0.040) / 0.0010) * 0.55 * lit;
        col += vec3(0.55, 0.30, 0.55) * exp(-max(d, 0.0) / 0.20) * step(0.0, d) * 0.22 * lit;
    } else if (v == 10) {                           // Silk Ribbon: an S of light, blue at the left to pink at the right
        float e2 = exp(clamp((xn - 0.45) * 9.0, -30.0, 30.0));
        float t = (e2 - 1.0) / (e2 + 1.0);                          // tanh: not in GLSL 1.00 / 1.20
        float yc = 0.50 + 0.26 * t;
        float sl = 0.26 * 4.5 * (1.0 - t * t) / A;
        float d = (q.y - yc) / sqrt(1.0 + sl * sl);
        vec3 rc = mix(vec3(0.30, 0.42, 1.0), vec3(1.0, 0.52, 0.68), smoothstep(0.35, 0.90, xn));
        rc = mix(rc, vec3(0.88, 0.92, 1.0), exp(-sq((xn - 0.40) / 0.12)) * 0.7);
        vec2 dv = (uv - vec2(0.82, 0.38)) / vec2(0.20, 0.24);
        col *= 1.0 - 0.65 * exp(-dot(dv, dv));                      // the dark pocket the ribbon curls round
        col += curveLight(d, rc, 0.010, 0.07, 0.85);
        col += rc * smoothstep(-0.004, 0.02, d) * exp(-max(d, 0.0) / 0.14) * 0.25;
    } else if (v == 11) {                           // Ember Arc: a great arc, orange-red over a lavender glow, on blue
        vec2 c = vec2(A * 0.82, 1.18);
        float R = 0.90;
        float d = length(q - c) - R;                                // > 0 above the arc
        col += vec3(1.0, 0.32, 0.14) * exp(-sq(d - 0.055) / 0.0040) * 0.85;
        col += vec3(1.0, 0.62, 0.40) * exp(-sq(d - 0.018) / 0.0010) * 0.45;
        col += vec3(0.86, 0.82, 1.0) * exp(-min(d, 0.0) * min(d, 0.0) / 0.006) * step(d, 0.0) * 0.85;
        col += vec3(0.38, 0.38, 1.0) * smoothstep(0.0, -0.45, d) * 0.22;
    } else {                                        // Violet Dawn: a soft lilac horizon low at the right
        vec2 c = vec2(A * 0.90, 3.62);
        float R = 3.0;
        float d = length(q - c) - R;                                // < 0 below the horizon, which rises to the right
        vec3 hc = mix(vec3(0.45, 0.48, 1.0), vec3(0.98, 0.70, 1.0), smoothstep(0.25, 0.95, xn));
        float k = 0.40 + 0.60 * xn;
        col += hc * exp(-d * d / 0.0025) * 0.55 * k;                // the horizon's glow
        col += hc * step(d, 0.0) * (0.35 + 0.45 * exp(d / 0.12)) * k;   // the lit ground below it
        col += hc * exp(-max(d, 0.0) / 0.16) * step(0.0, d) * 0.28 * k; // the sky's haze above
        col += vec3(0.40, 0.55, 1.0) * exp(-sq(d - 0.06) / 0.00008) * 0.30 * k;    // a thin blue band over it
    }
    vec2 vv = uv - 0.5;
    col *= 1.0 - 0.40 * smoothstep(0.25, 0.80, length(vv * vec2(1.0, 1.2)));      // vignette
    return clamp(col, 0.0, 1.0);
}
vec3 lightLeakBase(vec2 p, vec2 uv, int v) {
    float S = size.y, W = size.x;
    vec3 col = gradAt(uv.y * 0.6 + uv.x * 0.4);                    // the indigo, darker to the bottom right
    if (v >= 8) return purpleCurves(p, uv, v, col);
    if (v == 0) {                                   // Prism Leak: a wide spectrum beam, a blue slant, a level line
        col += vec3(0.25, 0.08, 0.05) * exp(-dot(uv - vec2(0.0, 0.25), uv - vec2(0.0, 0.25)) * 3.0);
        col += spectrumBeam(p, vec2(W * 0.30, -S * 0.05), 1.62, S * 0.065, S * 0.62, 0.95);
        col += plainBeam(p, vec2(W * 0.10, -S * 0.05), 1.30, S * 0.022, S * 0.70, vec3(0.45, 0.50, 1.0), vec3(0.75, 0.70, 1.0), 0.55);
        col += plainBeam(p, vec2(0.0, S * 0.62), 0.0, S * 0.006, W * 0.45, vec3(0.55, 0.40, 1.0), vec3(0.45, 0.55, 1.0), 0.45);
        col += plainBeam(p, vec2(W * 0.40, S * 0.62), 1.5708, S * 0.012, S * 0.40, vec3(0.85, 0.30, 1.0), vec3(0.55, 0.30, 1.0), 0.55);
        col += prismFlare(p, vec2(W * 0.38, S * 0.62), vec2(S * 0.035, S * 0.012), 0.0, 0.55);
    } else if (v == 1) {                            // Coral Beam: one wide diagonal, coral to magenta, ending in a flare
        col += vec3(0.45, 0.20, 0.55) * exp(-dot(uv - vec2(1.0, 0.0), uv - vec2(1.0, 0.0)) * 5.0);
        col += plainBeam(p, vec2(-W * 0.02, S * 1.02), -0.95, S * 0.06, S * 0.95, vec3(1.0, 0.35, 0.35), vec3(0.95, 0.35, 0.85), 0.75);
        col += prismFlare(p, vec2(W * 0.48, S * 0.21), vec2(S * 0.08, S * 0.025), -0.35, 0.55);
    } else if (v == 3) {                            // Teal Drift: a deep teal field, a wide cyan-to-mint beam, a gold line
        col += glow(uv, vec2(0.05, 0.10), vec2(0.55, 0.45), vec3(0.05, 0.22, 0.24));
        col += hueBeam(p, vec2(W * 0.18, -S * 0.06), 1.35, S * 0.075, S * 0.85, 0.36, 0.52, 0.80);
        col += plainBeam(p, vec2(W * 0.05, -S * 0.04), 1.18, S * 0.016, S * 0.75, vec3(0.55, 1.0, 0.90), vec3(0.40, 0.85, 1.0), 0.45);
        col += plainBeam(p, vec2(-W * 0.02, S * 0.70), -0.06, S * 0.006, W * 0.62, vec3(1.0, 0.80, 0.40), vec3(1.0, 0.62, 0.35), 0.50);
        col += prismFlare(p, vec2(W * 0.58, S * 0.66), vec2(S * 0.03, S * 0.010), -0.06, 0.40);
    } else if (v == 4) {                            // Amber Burn: a film leak burning in from the right, orange to a white core
        col += glow(uv, vec2(1.02, 0.30), vec2(0.42, 0.70), vec3(0.85, 0.30, 0.05));
        col += glow(uv, vec2(1.00, 0.32), vec2(0.20, 0.38), vec3(0.75, 0.55, 0.20));
        col += glow(uv, vec2(1.00, 0.34), vec2(0.07, 0.16), vec3(0.55, 0.50, 0.40));
        col += glow(uv, vec2(0.78, 0.15), vec2(0.30, 0.20), vec3(0.45, 0.06, 0.04));                 // the red fringe
        col += plainBeam(p, vec2(W * 0.70, -S * 0.04), 1.75, S * 0.030, S * 1.0, vec3(1.0, 0.55, 0.20), vec3(0.95, 0.30, 0.15), 0.35);
        col += prismFlare(p, vec2(W * 0.28, S * 0.74), vec2(S * 0.05, S * 0.016), 0.25, 0.30);
    } else if (v == 5) {                            // Emerald Prism: a forest field, a yellow-green-cyan spectrum, white hairlines
        col += glow(uv, vec2(0.85, 0.85), vec2(0.50, 0.45), vec3(0.02, 0.16, 0.10));
        col += hueBeam(p, vec2(W * 0.92, -S * 0.05), 2.05, S * 0.070, S * 0.95, 0.14, 0.46, 0.85);
        col += plainBeam(p, vec2(-W * 0.02, S * 0.30), 0.08, S * 0.005, W * 0.80, vec3(0.90, 1.0, 0.90), vec3(0.75, 1.0, 0.85), 0.40);
        col += plainBeam(p, vec2(W * 0.35, S * 1.02), -1.50, S * 0.007, S * 0.55, vec3(0.70, 1.0, 0.55), vec3(0.95, 1.0, 0.70), 0.35);
        col += prismFlare(p, vec2(W * 0.36, S * 0.47), vec2(S * 0.012, S * 0.035), 0.1, 0.45);
    } else if (v == 6) {                            // Ocean Ember: navy, a coral-orange beam crossing a cyan one, a flare where they cross
        col += glow(uv, vec2(0.10, 0.95), vec2(0.45, 0.40), vec3(0.30, 0.10, 0.04));
        col += plainBeam(p, vec2(-W * 0.02, S * 1.00), -0.70, S * 0.055, W * 0.85, vec3(1.0, 0.45, 0.20), vec3(1.0, 0.70, 0.35), 0.75);
        col += plainBeam(p, vec2(W * 1.02, S * 0.95), 3.70, S * 0.020, W * 0.80, vec3(0.20, 0.85, 1.0), vec3(0.45, 0.95, 1.0), 0.55);
        col += plainBeam(p, vec2(W * 0.82, -S * 0.02), 1.62, S * 0.006, S * 0.60, vec3(0.70, 0.90, 1.0), vec3(0.40, 0.70, 1.0), 0.30);
        col += prismFlare(p, vec2(W * 0.50, S * 0.58), vec2(S * 0.05, S * 0.018), -0.4, 0.50);
    } else if (v == 7) {                            // Crimson Night: a black-red field, rose beams, one thin teal line against them
        col += glow(uv, vec2(0.30, 0.00), vec2(0.60, 0.40), vec3(0.30, 0.03, 0.06));
        col += plainBeam(p, vec2(W * 0.22, -S * 0.04), 1.40, S * 0.040, S * 0.90, vec3(1.0, 0.20, 0.25), vec3(1.0, 0.45, 0.55), 0.70);
        col += plainBeam(p, vec2(W * 0.30, -S * 0.04), 1.28, S * 0.010, S * 0.80, vec3(1.0, 0.55, 0.50), vec3(1.0, 0.30, 0.45), 0.40);
        col += plainBeam(p, vec2(W * 1.02, S * 0.40), 3.05, S * 0.005, W * 0.75, vec3(0.25, 0.95, 0.95), vec3(0.20, 0.70, 0.85), 0.40);
        col += prismFlare(p, vec2(W * 0.40, S * 0.82), vec2(S * 0.010, S * 0.032), 0.2, 0.40);
        col += prismFlare(p, vec2(W * 0.66, S * 0.43), vec2(S * 0.008, S * 0.026), -0.3, 0.35);
    } else {                                        // Violet Lines: thin magenta beams crossing, sparks at their ends
        col += plainBeam(p, vec2(-W * 0.02, S * 0.08), 0.18, S * 0.012, W * 0.70, vec3(1.0, 0.30, 0.75), vec3(0.80, 0.40, 0.95), 0.45);
        col += plainBeam(p, vec2(W * 1.02, S * 0.90), 3.42, S * 0.012, W * 0.45, vec3(1.0, 0.35, 0.45), vec3(0.85, 0.35, 0.90), 0.45);
        col += plainBeam(p, vec2(-W * 0.02, S * 0.80), -0.12, S * 0.010, W * 0.42, vec3(0.95, 0.35, 0.80), vec3(0.75, 0.40, 0.95), 0.35);
        col += plainBeam(p, vec2(W * 0.12, -S * 0.02), 1.57, S * 0.006, S * 1.0, vec3(1.0, 0.65, 0.40), vec3(0.95, 0.55, 0.60), 0.25);
        col += prismFlare(p, vec2(W * 0.62, S * 0.80), vec2(S * 0.010, S * 0.03), 0.3, 0.45);
        col += prismFlare(p, vec2(W * 0.80, S * 0.26), vec2(S * 0.008, S * 0.028), -0.3, 0.40);
    }
    vec2 vv = uv - 0.5;
    col *= 1.0 - 0.45 * smoothstep(0.25, 0.75, length(vv * vec2(1.0, 1.2)));      // vignette
    return clamp(col, 0.0, 1.0);
}
// the light leaks' very heavy colour grain, one screen pixel each (over whatever texture is on them)
vec3 leakGrain(vec2 p) {
    vec2 g = floor(p * max(dpr, 1.0));
    vec3 nc = vec3(hash21(g + 0.37), hash21(g + 11.7), hash21(g + 23.1)) - 0.5;
    return nc * 0.20 + vec3((hash21(g + 41.3) - 0.5) * 0.05);
}

// what lies under the texture, at any point: a gradient, a light leak, or the picture (cover-cropped)
vec3 bgAt(vec2 p) {
    vec2 uv = p / max(size, vec2(1.0));
    int k = int(bgKind + 0.5);
    if (k == 2 && picSize.x > 0.5 && picSize.y > 0.5) {
        float f = max(size.x / picSize.x, size.y / picSize.y);
        vec2 shown = picSize * f;
        return texture(picture, clamp((p - (size - shown) * 0.5) / shown, vec2(0.0), vec2(1.0))).rgb;
    }
    if (k == 1) return lightLeakBase(p, uv, int(leak + 0.5));
    return gradAt(uv.y);
}

// The textures over whatever lies under (the sizes are the cards' own, x `scale`)
vec3 textured(vec2 p, vec2 uv, float s) {
    vec3 col = bgAt(p);
    float L = luma(col);
    int e = int(floor(pattern + 0.5));
    if (e < 0) return col;                          // no texture
    if (e == 0) {                                   // hatching, 11 px
        float v = fract((p.x + p.y) / (11.0 * s));
        return inkOn(col, smoothstep(0.30, 0.42, v) * (1.0 - smoothstep(0.80, 0.92, v)), 0.22);
    } else if (e == 1) {                            // flow lines, 12 px
        float w = 12.0 * s;
        float y = p.y + 6.0 * s * sin(p.x / (90.0 * s) + fbm(p / (260.0 * s)) * 5.0);
        return inkOn(col, 1.0 - aa(abs(fract(y / w) - 0.5) * w - 0.8 * s, 0.6), 0.30);
    } else if (e == 2) {                            // film grain, 5 % lightness
        return clamp(col + vec3((hash21(floor(p / max(s, 0.5))) - 0.5) * 0.10), 0.0, 1.0);
    } else if (e == 3) {                            // digits, 16 px
        float c = 16.0 * s;
        vec2 cell = floor(p / c);
        float n = floor(hash21(cell * 1.37 + 3.1) * 10.0);
        return inkOn(col, glyphIn(fract(p / c), vec2(0.25, 0.15), vec2(0.5, 0.7), digitCode(n)), 0.30);
    } else if (e == 4) {                            // ring halftone, 13 px
        float c = 13.0 * s; vec2 q = mod(p, c) - c * 0.5;
        float r = c * (0.16 + 0.24 * (1.0 - L));
        return inkOn(col, 1.0 - aa(abs(length(q) - r) - 0.9 * s, 0.6), 0.28);
    } else if (e == 5) {                            // engraving, 3 layers at 9 px
        float m = 0.0, w = 9.0 * s;
        for (int i = 0; i < 3; ++i) {
            float fi = float(i);
            float a = 0.35 + fi * 1.05;
            vec2 dir = vec2(cos(a), sin(a));
            float u = dot(p, dir) + 3.0 * s * sin(dot(p, vec2(-dir.y, dir.x)) / (36.0 * s) + fi * 2.1);
            float width = (1.0 - L) * 2.2 * s * step(fi / 3.0, 1.0 - L);   // darker: more layers, wider
            m = max(m, 1.0 - aa(abs(fract(u / w) - 0.5) * w - width, 0.6));
        }
        return mix(col, col * 0.55, m * 0.8);
    } else if (e == 6) {                            // triangle dots, 18 px
        float c = 18.0 * s; vec2 q = mod(p, c) - c * 0.5;
        return inkOn(col, 1.0 - aa(triSdf(vec2(q.x, -q.y), c * (0.12 + 0.18 * (1.0 - L))), 0.6), 0.26);
    } else if (e == 7) {                            // LED matrix, 13 px pitch
        float c = 13.0 * s; vec2 q = mod(p, c) - c * 0.5;
        float d = 1.0 - aa(length(q) - c * 0.36, 0.7);
        return clamp(mix(col * 0.42, col * 1.18 + vec3(0.03), d), 0.0, 1.0);
    } else if (e == 8) {                            // hex dots, 13 px pitch
        float c = 13.0 * s;
        vec2 r = vec2(c, c * 1.7320508);
        vec2 a = mod(p, r) - r * 0.5, b = mod(p - r * 0.5, r) - r * 0.5;
        vec2 q = dot(a, a) < dot(b, b) ? a : b;
        return inkOn(col, 1.0 - aa(length(q) - c * (0.22 + 0.16 * (1.0 - L)), 0.6), 0.28);
    } else if (e == 9) {                            // fluted glass, 14 px ribs
        float u = fract(p.x / (14.0 * s));
        vec3 g = bgAt(p + vec2(0.0, (u - 0.5) * 0.03 * size.y));
        return clamp(g * (0.86 + 0.22 * sin(u * 3.14159) + 0.10 * smoothstep(0.85, 1.0, u)), 0.0, 1.0);
    } else if (e == 10) {                           // wave lines, 14 px
        float w = 14.0 * s;
        float y = p.y + 4.0 * s * sin(p.x / (55.0 * s));
        return inkOn(col, 1.0 - aa(abs(fract(y / w) - 0.5) * w - 0.8 * s, 0.6), 0.30);
    } else if (e == 11) {                           // contour bands, 5.5 % lightness
        // banded by lightness, each band one shade, a fine line where it steps
        float n = 18.0, q = L * n;
        vec3 g = col * clamp(((floor(q) + 0.5) / n) / max(L, 1e-3), 0.0, 3.0);
        float edge = 1.0 - aa(fract(q) / max(fwidth(q), 1e-4) - 1.0, 0.6);
        return clamp(g * (1.0 - 0.06 * edge), 0.0, 1.0);
    } else if (e == 12) {                           // ascii, ramp .:-=+*#%@
        vec2 cw = vec2(9.0 * s, 13.0 * s);
        vec2 cell = floor(p / cw);
        float lv = clamp((1.0 - L) * 8.0 + (hash21(cell) - 0.5) * 2.5, 0.0, 8.0);
        return inkOn(col, glyphIn(fract(p / cw), vec2(0.17, 0.12), vec2(0.66, 0.76), asciiCode(floor(lv))), 0.30);
    } else if (e == 13) {                           // braille, 7 px dot pitch
        float d = 7.0 * s;
        vec2 cs = vec2(3.0 * d, 4.5 * d);
        vec2 cell = floor(p / cs), f = p - cell * cs;
        vec2 di = floor((f - vec2(0.5 * d)) / d + 0.5);
        float m = 0.0;
        if (di.x >= 0.0 && di.x <= 1.0 && di.y >= 0.0 && di.y <= 3.0) {
            float on = step(hash21(cell * 7.0 + di), 0.35 + 0.45 * (1.0 - L));
            m = on * (1.0 - aa(length(f - vec2(0.5 * d) - di * d) - 1.5 * s, 0.6));
        }
        return inkOn(col, m, 0.30);
    } else if (e == 14) {                           // mezzotint, 4 px grain
        float n = vnoise(p / (4.0 * s)) * 0.6 + hash21(floor(p / max(s, 0.5))) * 0.4;
        float th = 0.62 - 0.25 * (1.0 - L);
        return inkOn(col, smoothstep(th, th + 0.08, n), 0.24);
    } else if (e == 15) {                           // diamond dots, 13 px
        float c = 13.0 * s; vec2 q = mod(p, c) - c * 0.5;
        return inkOn(col, 1.0 - aa(abs(q.x) + abs(q.y) - c * (0.18 + 0.20 * (1.0 - L)), 0.6), 0.28);
    } else if (e == 16) {                           // Bayer dither, 8 x 8 at 5 px
        float n = 10.0;
        return clamp(floor(col * n + bayer8(floor(p / (5.0 * s)))) / n, 0.0, 1.0);
    } else if (e == 17) {                           // pixel dither, 10 px cells
        vec2 cell = floor(p / (10.0 * s));
        vec3 cc = bgAt((cell + 0.5) * 10.0 * s) + vec3((hash21(cell) - 0.5) * 0.06);
        return clamp(floor(cc * 14.0 + 0.5) / 14.0, 0.0, 1.0);
    } else if (e == 18) {                           // CRT scanlines, 18 px triads
        float u = fract(p.x / (18.0 * s)) * 3.0;
        vec3 mask = vec3(step(u, 1.0), step(1.0, u) * step(u, 2.0), step(2.0, u));
        float scan = 0.80 + 0.20 * smoothstep(0.15, 0.35, abs(fract(p.y / (6.0 * s)) - 0.5));
        // the triads tint the card's own colour, not a rainbow over it (grabbed 2026-12-03: 0.62..1.35 was)
        return clamp(col * mix(vec3(0.80), vec3(1.16), mask) * scan, 0.0, 1.0);
    } else if (e >= 20) {
        // the three made with the light leaks; edges antialiased over one SCREEN pixel, crisp at 4K
        float px = 0.6 / max(dpr, 1.0);
        float W = size.x, S = size.y;
        if (e == 20) {
            // the icon's / splash's rings: a depth map's contour lines round a point off the bottom-left corner, each
            // with its anaglyph red / cyan pair beside it (build_app_icons.py "contours_ana")
            vec2 c = vec2(-W * 0.02, S * 1.02);
            float per = 26.0 * s, lw = max(0.7 * s, 0.75 / max(dpr, 1.0)), off = 2.4 * s;
            float rW = length(p - c), rR = length(p - c + vec2(off, 0.0)), rC = length(p - c - vec2(off, 0.0));
            float mW = 1.0 - smoothstep(lw - px, lw + px, abs(mod(rW + per * 0.5, per) - per * 0.5));
            float mR = 1.0 - smoothstep(lw - px, lw + px, abs(mod(rR + per * 0.5, per) - per * 0.5));
            float mC = 1.0 - smoothstep(lw - px, lw + px, abs(mod(rC + per * 0.5, per) - per * 0.5));
            float fade = 0.55 + 0.45 * smoothstep(W * 1.1, 0.0, rW);          // strongest round the corner it comes from
            return clamp(col + (vec3(1.0, 0.15, 0.20) * mR * 0.10 + vec3(0.10, 0.85, 1.0) * mC * 0.10
                                + vec3(1.0) * mW * 0.06) * fade, 0.0, 1.0);
        } else if (e == 21) {
            // a 45-degree halftone screen, the dots growing where it is darker (light shapes read through them)
            vec2 rr = vec2(p.x + p.y, p.y - p.x) * 0.70710678;
            float cell = 12.0 * s; vec2 q = mod(rr, cell) - cell * 0.5;
            float rad = cell * (0.10 + 0.30 * clamp(1.0 - L * 1.6, 0.0, 1.0));
            float m = 1.0 - smoothstep(rad - px, rad + px, length(q));
            return mix(col, col * 0.62, m * 0.55);
        }
        // a dot grid (user, 2026-12-07: "microscopic all the way zoomed out"): 22 px apart, ~3 px round at size 1,
        // never under 1.6 screen pixels
        float cell = 22.0 * s; vec2 q = mod(p, cell) - cell * 0.5;
        float rad = max(3.2 * s, 1.6 / max(dpr, 1.0));
        float m = 1.0 - smoothstep(rad - px, rad + px, length(q));
        return inkOn(col, m, 0.35);
    }
    // halftone, 14 px screen at 45 degrees
    vec2 rr = vec2(p.x + p.y, p.y - p.x) * 0.70710678;
    float c = 14.0 * s; vec2 q = mod(rr, c) - c * 0.5;
    float rad = c * 0.5 * sqrt(clamp(1.0 - L, 0.0, 1.0)) * 0.85 + c * 0.06;
    return inkOn(col, 1.0 - aa(length(q) - rad, 0.6), 0.25);
}

vec3 aurora(vec2 uv) {
    vec3 col = vec3(0.04, 0.03, 0.06);
    vec2 b1 = vec2(0.25, 0.30), b2 = vec2(0.80, 0.35), b3 = vec2(0.55, 0.85), b4 = vec2(0.10, 0.90);
    col += vec3(0.55, 0.25, 0.65) * exp(-dot(uv - b1, uv - b1) * 5.0);
    col += vec3(0.95, 0.45, 0.70) * exp(-dot(uv - b2, uv - b2) * 4.0);
    col += vec3(0.95, 0.30, 0.25) * exp(-dot(uv - b3, uv - b3) * 6.0);
    col += vec3(0.25, 0.35, 0.85) * exp(-dot(uv - b4, uv - b4) * 7.0);
    col *= 1.0 - 0.75 * exp(-dot(uv - vec2(0.5, 0.62), uv - vec2(0.5, 0.62)) * 9.0);   // the dark hole
    return col;
}

// mode 8 at a point of the window: the background, its texture, the texture's level (the rim reads it bent)
vec3 back8(vec2 p, float s) {
    vec2 uv = p / max(size, vec2(1.0));
    vec3 col = textured(p + vec2(shift, 0.0), uv, s);
    // Texture Brightness: below 0 every mark is drawn DARKER than what lies under it, above 0 LIGHTER, more so the
    // further from 0 -- whichever way it was made. It used to add the level to the mark as made, so a light mark
    // on a dark ground pulled darker met its ground and vanished (user, 2026-12-20, at -0.35: the texture gone
    // over the dark part of the window and from the texture thumbnails)
    if (abs(texLevel) > 0.001) {
        vec3 bg = bgAt(p + vec2(shift, 0.0));
        vec3 dv = col - bg;
        float dm = max(abs(luma(col) - luma(bg)), length(dv) * 0.57735);   // how strong the mark is, either way
        col = clamp(bg + vec3(sign(texLevel) * dm * (1.0 + 2.0 * abs(texLevel))), 0.0, 1.0);
    }
    return col;
}

// the window's rounded rect: signed distance (negative inside) and its outward normal at p
float rimSdf(vec2 p, out float nx, out float ny) {
    vec2 c = size * 0.5;
    float r = min(rimRadius, min(c.x, c.y));
    vec2 q = abs(p - c) - (c - vec2(r));
    vec2 o = max(q, vec2(0.0));
    float outside = length(o);
    float d = outside + min(max(q.x, q.y), 0.0) - r;
    vec2 sg = vec2(p.x < c.x ? -1.0 : 1.0, p.y < c.y ? -1.0 : 1.0);
    if (q.x > 0.0 && q.y > 0.0) { nx = sg.x * q.x / max(outside, 1e-4); ny = sg.y * q.y / max(outside, 1e-4); }
    else if (q.x > q.y) { nx = sg.x; ny = 0.0; }
    else { nx = 0.0; ny = sg.y; }
    return d;
}

void main() {
    vec2 p = qt_TexCoord0 * size;
    vec2 uv = qt_TexCoord0;
    float s = max(scale, 0.2);
    vec3 dark = ground.rgb, light = paper.rgb;
    vec3 col;
    int m = int(mode + 0.5);
    if (m == 0) {                                   // stripes
        float w = 34.0 * s;
        float x = mod(p.x + shift, w * 2.0);
        col = mix(dark, light, aa(x - w, 0.8) * (1.0 - aa(x - w * 2.0 + 0.8, 0.8)));
    } else if (m == 1) {                            // grid on a soft grey ramp
        vec3 g0 = vec3(0.90, 0.91, 0.93), g1 = vec3(0.32, 0.35, 0.40);
        col = mix(g0, g1, smoothstep(0.2, 1.3, uv.x * 0.6 + uv.y * 0.7));
        float cell = 180.0 * s;
        vec2 q = mod(p + vec2(shift, 0.0), cell);
        float line = max(1.0 - aa(q.x - 1.0, 0.6), 1.0 - aa(q.y - 1.0, 0.6));
        col = mix(col, vec3(0.12, 0.13, 0.16), line * 0.85);
    } else if (m == 2) {                            // aurora
        col = aurora(uv + vec2(shift / max(size.x, 1.0), 0.0));
    } else if (m == 3) {                            // halftone dots
        float cell = 26.0 * s;
        vec2 q = mod(p + vec2(shift, 0.0), cell) - cell * 0.5;
        float rad = cell * (0.18 + 0.22 * uv.x);
        col = mix(light, dark, 1.0 - aa(length(q) - rad, 0.8));
    } else if (m == 4) {                            // checker
        float cell = 40.0 * s;
        vec2 q = floor((p + vec2(shift, 0.0)) / cell);
        col = mod(q.x + q.y, 2.0) < 1.0 ? dark : light;
    } else if (m == 5) {                            // waves: colour bands
        float v = sin((p.x + shift) / (60.0 * s) + sin(p.y / (90.0 * s)) * 1.6);
        col = mix(vec3(0.10, 0.45, 0.85), vec3(0.98, 0.55, 0.30), 0.5 + 0.5 * v);
        col = mix(col, vec3(0.05), 0.5 * aa(abs(v) - 0.92, 0.04));
    } else if (m == 6) {                            // the theme's ground with soft accent glows
        col = ground.rgb;
        vec2 a1 = vec2(0.22, 0.28), a2 = vec2(0.78, 0.72);
        vec2 o = vec2(shift / max(size.x, 1.0), 0.0);
        col += accent.rgb * 0.55 * exp(-dot(uv - a1 - o, uv - a1 - o) * 9.0);
        col += accent.rgb * 0.35 * exp(-dot(uv - a2 + o, uv - a2 + o) * 7.0);
        col += vec3(0.5) * 0.06 * exp(-dot(uv - vec2(0.5, 0.0), uv - vec2(0.5, 0.0)) * 3.0);
    } else if (m == 8) {                            // a background, and over it a texture
        float nx = 0.0, ny = 0.0;
        float d = rimBand > 0.5 ? -rimSdf(p, nx, ny) : 1e6;        // depth inside the window's edge
        // the slab's rim: in the band the backdrop is read from further in. ONE read: three (a red / blue fringe, as the
        // splash has) made fxc time out inlining the textures three times, and qsb then keeps HLSL source -- a white
        // window for seconds on each first frame (shaders/README.md)
        float t = d < rimBand ? 1.0 - max(d, 0.0) / rimBand : 0.0;
        vec2 n = vec2(nx, ny);
        col = back8(p - n * (rimBand * 0.4 * t * t), s);          // < 0.5 band: never folds back on itself
        if (t > 0.0) {
            float facing = -(nx + ny) * 0.70710678;               // +1 facing the light (top left), -1 away
            col += vec3(0.22 * rimLight * max(facing, 0.0) * t * t * t);
            col *= 1.0 - 0.20 * rimLight * max(-facing, 0.0) * t * t * t;
            col = clamp(col, 0.0, 1.0);
        }
        // the grain stays put: one screen pixel each, not bent
        if (int(bgKind + 0.5) == 1 || (int(bgKind + 0.5) == 2 && picGrain > 0.5)) col = clamp(col + leakGrain(p), 0.0, 1.0);
    } else {                                        // rings
        float v = length(p - size * vec2(0.5, 0.55)) + shift;
        float w = 22.0 * s;
        col = mix(dark, light, aa(mod(v, w * 2.0) - w, 0.8));
    }
    fragColor = vec4(col, 1.0) * qt_Opacity;
}
