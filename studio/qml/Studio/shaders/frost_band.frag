#version 440
// A soft frosted band (user, 2026-12-03: "a frosted band going across and a little past the text then fading back
// into background"): the blurred backdrop (Theme.liquidSoft) at full strength over the band's own rectangle (the
// item less `fade` all round), easing to nothing over `fade` px outside it on every side -- no edge anywhere.
// FrostBand.qml behind each tab row. Nothing redraws on its own. Compile: see README.md beside this file.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 itemSize;      // this item, px: the band plus `fade` all round
    vec2 srcOrigin;     // this item's top-left on the backdrop, px
    vec2 srcSize;       // the backdrop, px
    float pscale;       // its pixels cover this much backdrop (UI Scale)
    float fade;         // px of ease-out round the band
    float radius;       // the band's corner radius, px
    float strength;     // 0..1
};
layout(binding = 1) uniform sampler2D blurred;  // the backdrop, blurred

void main() {
    vec2 p = qt_TexCoord0 * itemSize;
    vec2 half_ = max(itemSize * 0.5 - vec2(fade), vec2(1.0));
    vec2 q = abs(p - itemSize * 0.5) - half_ + vec2(radius);
    float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - radius;   // outside the band: > 0
    float t = clamp(d / max(fade, 1.0), 0.0, 1.0);
    // falls away at once outside the band and tails off slowly (user, 2026-12-03: "stronger edge blur"): full
    // frost only over the band itself, no plateau beyond it, still nothing at the outer end
    float a = pow(1.0 - t, 2.2) * strength;
    vec3 col = texture(blurred, clamp((srcOrigin + p * pscale) / srcSize, vec2(0.0), vec2(1.0))).rgb;
    fragColor = vec4(col * a, a) * qt_Opacity;
}
