#version 440
// The text backing (prototypes/v2_params_mock, user 2026-12-11): the stage tabs' frosted band (frost_band.frag) under
// one text -- but it shows what the GLASS under the text shows, not the backdrop straight behind it ("it only matches
// when the bend is at 0, it should match whatever color the glass is showing after the bend"). So it bends the backdrop
// the same way liquid_glass.frag does for that slab (the rim's bend, the whole top's curve, the magnify), then the same
// colour steps (vibrance, calm, ink guard, tint, haze) -- on the blurred backdrop only: the glass's colour, no pattern.
// Full over the text's own box, easing out over `fade` px. Nothing redraws on its own.
// Compile (DXBC, -c): see this folder's README.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 itemSize;      // the band plus `fade` all round, px
    vec2 srcOrigin;     // this item's top-left on the backdrop, px
    vec2 srcSize;       // the backdrop, px
    float pscale;
    float fade;
    float radius;       // the band's corners
    float strength;
    // the glass under the text (liquid_glass.frag's own numbers for that slab); hasGlass 0: none, the plain backdrop
    float hasGlass;
    vec2 gRel;          // this item's top-left from the slab's centre, px
    vec2 gHalf;         // the slab's half size, px
    float gRadius;
    float gBevel;
    float gRefraction;
    float gCurve;
    float gMagnify;
    float gFrost;
    float gVibrance;
    float gCalmText;
    float gInkLight;
    float gInkGuard;
    float gTintAmount;
    float gVeil;
    vec4 gTint;
};
layout(binding = 1) uniform sampler2D blurred;  // the backdrop, blurred

float sdRoundBox(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + vec2(r);
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}
vec3 blurAt(vec2 px) { return texture(blurred, clamp(px / srcSize, vec2(0.0), vec2(1.0))).rgb; }

void main() {
    vec2 p = qt_TexCoord0 * itemSize;
    // the band's own shape (frost_band.frag)
    vec2 half_ = max(itemSize * 0.5 - vec2(fade), vec2(1.0));
    vec2 qb = abs(p - itemSize * 0.5) - half_ + vec2(radius);
    float db = length(max(qb, 0.0)) + min(max(qb.x, qb.y), 0.0) - radius;
    float a = pow(1.0 - clamp(db / max(fade, 1.0), 0.0, 1.0), 2.2) * strength;
    if (a <= 0.001) { fragColor = vec4(0.0); return; }

    vec2 here = srcOrigin + p * pscale;              // the backdrop straight behind this pixel
    vec3 col;
    if (hasGlass < 0.5) {
        col = blurAt(here);
    } else {
        // liquid_glass.frag's bend, for this pixel of its slab
        vec2 pc = gRel + p;
        float r = min(gRadius, min(gHalf.x, gHalf.y));
        float d = sdRoundBox(pc, gHalf, r);
        float e = 0.75;
        vec2 g = vec2(sdRoundBox(pc + vec2(e, 0.0), gHalf, r) - sdRoundBox(pc - vec2(e, 0.0), gHalf, r),
                      sdRoundBox(pc + vec2(0.0, e), gHalf, r) - sdRoundBox(pc - vec2(0.0, e), gHalf, r));
        vec2 n = length(g) > 1e-5 ? normalize(g) : vec2(0.0);
        float bw = max(gBevel, 1.0);
        float t = clamp(-d / bw, 0.0, 1.0);
        float bwb = max(min(bw, min(gHalf.x, gHalf.y)), 1.0);
        float ub = 1.0 - clamp(-d / bwb, 0.0, 1.0);
        float slopeB = min(ub / sqrt(max(1.0 - ub * ub, 0.02)), 3.0);
        vec2 off = -n * slopeB * gRefraction * min(bw, 48.0) * 0.9;
        vec2 q = pc / max(gHalf, vec2(1.0));
        off += -q * dot(q, q) * gCurve * min(gHalf.x, gHalf.y) * 0.35;
        off += -pc * gMagnify;
        col = blurAt(here + off);
        // ...and its colour steps
        if (gVibrance > 0.001 && gFrost > 0.001) {
            float Lv = dot(col, vec3(0.2126, 0.7152, 0.0722));
            col = max(mix(vec3(Lv), col, 1.0 + gVibrance * gFrost), vec3(0.0));
        }
        float calmCap = 10.0, calmFloor = -1.0;
        if (gCalmText > 0.001) {
            float w = gCalmText * smoothstep(0.35, 1.0, t);
            col = mix(col, blurAt(here), w * 0.75);
            float L = dot(col, vec3(0.2126, 0.7152, 0.0722));
            if (gInkLight > 0.5) {
                float cap = mix(1.0, 0.30, w);
                col *= min(1.0, cap / max(L, 1e-3));
                calmCap = cap;
            } else {
                float floorL = mix(0.0, 0.72, w);
                col = mix(col, vec3(1.0), clamp((floorL - L) / max(1.0 - L, 1e-3), 0.0, 1.0));
                calmFloor = floorL;
            }
        }
        if (gInkGuard > 0.001) {
            float La = dot(blurAt(here), vec3(0.2126, 0.7152, 0.0722));
            if (gInkLight > 0.5) {
                col *= mix(1.0, min(1.0, 0.32 / max(min(La, calmCap), 1e-3)), gInkGuard);
            } else {
                float Lf = max(La, calmFloor);
                col = mix(col, vec3(1.0), gInkGuard * clamp((0.70 - Lf) / max(1.0 - Lf, 1e-3), 0.0, 1.0));
            }
        }
        col = mix(col, gTint.rgb, gTintAmount * mix(0.55, 1.0, t));
        col = mix(col, vec3(1.0), gVeil);
    }
    fragColor = vec4(clamp(col, 0.0, 1.0) * a, a) * qt_Opacity;
}
