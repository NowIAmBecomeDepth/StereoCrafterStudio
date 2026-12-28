#version 440
// Liquid glass (user, 2026-11-29: "more refractive glass reflection", Figma's Glass / liquidGL / Apple's
// Liquid Glass as the look). A rounded slab over the picture behind it: flat in the middle, a rounded bevel
// at the rim that bends what is behind (refraction x depth), splits it into red / green / blue a little
// (dispersion), mixes in a blurred copy (frost), lights the rim from one side (light angle, light), and lays
// a tint over the middle so text on it reads. It reacts to the pointer: hover brings a highlight that
// follows it round the rim and a soft glow under it; a press bends harder. Everything per pixel from
// uniforms -- nothing here redraws on its own; QML changes a number, Qt draws once.
// Studio's copy (LiquidGlass.qml); the lab's own is prototypes/liquid_glass_lab/glass.frag.
// Compile: see README.md beside this file.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 itemSize;      // this item, px (the slab plus `margin` all round for its shadow)
    vec2 srcOrigin;     // this item's top-left on the backdrop, px
    vec2 srcSize;       // the backdrop, px
    vec2 mouse;         // the pointer, px in this item
    float pscale;       // the slab's own scale (hover lift / press): its pixels cover this much backdrop
    float margin;       // px round the slab, room for the shadow
    float radius;       // corner radius, px
    float bevel;        // rim width, px ("depth")
    float refraction;   // 0..1: how far the rim bends what is behind
    float dispersion;   // 0..1: red / blue split at the rim
    float frost;        // 0..1: blurred copy mixed in
    float lightAngle;   // degrees, 0 = from the right, 90 = from the top
    float light;        // 0..1: rim highlight
    float tintAmount;   // 0..1: tint over the middle
    float shadow;       // 0..1
    float hover;        // 0..1, eased by QML
    float press;        // 0..1, eased by QML
    float curve;        // 0..1: the whole top is a shallow lens, so lines behind it bow, not only at the rim
    float magnify;      // 0..0.2: the middle shows what is behind a little enlarged, like a thick lens (Apple's look)
    float calmText;     // 0..1: the flat top, where text sits, calmed so text never fights the backdrop
    float inkLight;     // 1: the text on this glass is light (keep what is behind it dark), 0: dark text
    // The rim's light (user, 2026-12-02: "not so uniformly reflective and bubbly", after a recording of iOS's
    // glass folders: a thin crisp line round the rim, no broad gloss, no shading inside). The lab's own look
    // is rimPower 2.2, rimGather 0, shade 0.18, veil 0.
    float rimPower;     // how tight the glossy band hugs the edge: 2.2 a broad band .. 10 a thin line
    float rimGather;    // 0..1: the line gathered where the rim faces the light (and its far side), fading between
    float shade;        // 0..0.3: the dark side inside the rim, away from the light (the slab's thickness)
    float veil;         // 0..0.4: a white haze over the whole slab, brightening what is behind (iOS's folders)
    vec4 tint;
    // What lies on the backdrop but under the glass -- the stage tab labels under the stage key (user,
    // 2026-12-02: "the warp/refraction/glass effect to the stage picker"): drawn into `overlay` and bent
    // through the slab with the backdrop, so the key is a lens over the labels. Its place on the backdrop:
    vec2 overlayOrigin; // px
    vec2 overlaySize;   // px
    float overlayOn;    // 1 when there is one
    // However the glass is set, its text stays readable (user, 2026-12-03: white section text was lost over
    // a light backdrop): light text never sits on glass brighter than 0.32, dark text never on glass darker
    // than 0.70. Over a dark backdrop under light text it changes nothing.
    float inkGuard;     // 0..1
    // Recessed glass (user, 2026-12-03: "two kinds of glass" -- sections raised, the fields sunk into them): the
    // rim reads as a wall going DOWN -- a soft inner shadow on the side facing the light (the wall blocks it),
    // a thin light catch on the far side, a touch darker overall, and none of the raised glass's rim gloss.
    float recess;       // 0..1
    // A still sheen (user, 2026-12-03: "a fixed top-left light"): a soft glow a little way inside the rim that
    // faces the light, broader than the rim line, as light caught in the slab's edge. Raised glass only.
    float sheen;        // 0..1
    // How much a recessed glass darkens its whole floor, beside the wall's shadow: the fields 1, the sunk folder
    // sections 0 (user, 2026-12-05: "i dont want dimming on the inputfolders glass")
    float recessDim;    // 0..1
    // How much what lies under the glass (`overlay`: the tab labels under a key) bends with the backdrop (user,
    // 2026-12-05: "when they're static on a stage they dont bend the text at all"): the key's own motion, 0 at
    // rest -- the labels then sit straight under it while its rim still bends the backdrop -- up to 1 sliding
    float overlayBend;  // 0..1
    // Touch-ups after liquidglass.onemorethink.dev (user, 2026-12-07): the frosted part shows its backdrop a little
    // more saturated (their glass: 1.5x behind the blur -- frosting alone greys it), and the rim's hairline fades
    // over a light backdrop (theirs: a white hairline on dark glass, none on light)
    float vibrance;     // 0..1: saturation boost, x (1 + vibrance) where fully frosted, none where clear
    float edgeByTone;   // 0..1: how far the hairline fades over a light local backdrop
};
layout(binding = 1) uniform sampler2D source;   // the backdrop, sharp
layout(binding = 2) uniform sampler2D blurred;  // the backdrop, blurred
layout(binding = 3) uniform sampler2D overlay;  // what lies under the glass on the backdrop (premultiplied)

vec4 overlayAt(vec2 px) {
    vec2 uv = (px - overlayOrigin) / max(overlaySize, vec2(1.0));
    if (uv.x < 0.0 || uv.y < 0.0 || uv.x > 1.0 || uv.y > 1.0) return vec4(0.0);
    return texture(overlay, uv);
}

float sdRoundBox(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + vec2(r);
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

vec3 sampleAt(vec2 px, float f) {
    vec2 uv = clamp(px / srcSize, vec2(0.0), vec2(1.0));
    return mix(texture(source, uv).rgb, texture(blurred, uv).rgb, f);
}

void main() {
    vec2 p = qt_TexCoord0 * itemSize;
    vec2 c = itemSize * 0.5;
    vec2 half_ = c - vec2(margin);
    float r = min(radius, min(half_.x, half_.y));
    float d = sdRoundBox(p - c, half_, r);           // < 0 inside the slab

    // outside: only the soft shadow under it (a little lower, larger when lifted by hover)
    if (d > 0.0) {
        vec2 ps = p - c - vec2(0.0, margin * (0.18 + 0.12 * hover - 0.1 * press));
        float ds = max(sdRoundBox(ps, half_, r), 0.0);
        float spread = max(1.0, margin * (0.40 + 0.15 * hover));
        float s = shadow * (0.38 + 0.12 * hover) * exp(-ds / spread) * smoothstep(margin, 0.0, d);
        fragColor = vec4(0.0, 0.0, 0.0, s) * qt_Opacity;
        return;
    }

    // the outward direction here (the SDF's gradient)
    float e = 0.75;
    vec2 g = vec2(sdRoundBox(p - c + vec2(e, 0.0), half_, r) - sdRoundBox(p - c - vec2(e, 0.0), half_, r),
                  sdRoundBox(p - c + vec2(0.0, e), half_, r) - sdRoundBox(p - c - vec2(0.0, e), half_, r));
    vec2 n = length(g) > 1e-5 ? normalize(g) : vec2(0.0);

    // the rim: t = 0 at the edge .. 1 where the flat top begins; a quarter-circle profile
    float bw = max(bevel, 1.0);
    float t = clamp(-d / bw, 0.0, 1.0);
    float u = 1.0 - t;                                 // 1 at the edge
    float slope = min(u / sqrt(max(1.0 - u * u, 0.02)), 3.0);

    // bend inward like a convex lens: the rim shows what lies further in; a press bends harder
    float bend = refraction * (1.0 + 0.6 * press);
    // how far it reaches grows with the rim, but not past ~48 px of rim: a lens all rim (a sphere)
    // would otherwise reach hundreds of px and smear
    // ...its profile never past the slab's middle (user, 2026-12-05: "its ripping the text in half in the middle"):
    // a rim wider than half the slab (a held key's 36 px on a 36 px key) met itself at the middle line, the bend
    // pointing up above it and down below -- a tear. The bend fades to 0 there; the light keeps the wide rim.
    float bwb = max(min(bw, min(half_.x, half_.y)), 1.0);
    float ub = 1.0 - clamp(-d / bwb, 0.0, 1.0);
    float slopeB = min(ub / sqrt(max(1.0 - ub * ub, 0.02)), 3.0);
    vec2 off = -n * slopeB * bend * min(bw, 48.0) * 0.9;
    // the shallow lens over the whole top (user, 2026-11-29: "the vertical lines crossing over the glass
    // should be warped too"): pulled in by the cube of the distance from the centre, so a straight line
    // behind it bows, gently in the middle, more toward the rim, where it meets the rim's own bend
    vec2 q = (p - c) / max(half_, vec2(1.0));
    off += -q * dot(q, q) * curve * (1.0 + 0.4 * press) * min(half_.x, half_.y) * 0.35;
    off += -(p - c) * magnify;
    vec3 col;
    if (dispersion > 0.001) {
        float k = dispersion * 0.35;
        col.r = sampleAt(srcOrigin + p * pscale + off * (1.0 + k), frost).r;
        col.g = sampleAt(srcOrigin + p * pscale + off, frost).g;
        col.b = sampleAt(srcOrigin + p * pscale + off * (1.0 - k), frost).b;
    } else {
        col = sampleAt(srcOrigin + p * pscale + off, frost);
    }
    if (vibrance > 0.001 && frost > 0.001) {
        float Lv = dot(col, vec3(0.2126, 0.7152, 0.0722));
        col = max(mix(vec3(Lv), col, 1.0 + vibrance * frost), vec3(0.0));
    }

    // Text stays readable over any backdrop (user, 2026-11-29: "a way for text to not interfere with the
    // background"): on the flat top the backdrop's detail is pressed toward its blurred local average and
    // its brightness kept on the far side of the ink's -- no brighter than 0.30 under light text, no darker
    // than 0.72 under dark text. The rim keeps its full bend, so the glass still reads as glass.
    // what Calm Behind Text already did to the brightness, so the ink guard below does not do it twice (user,
    // 2026-12-03: text boxes and tooltips -- calmed AND guarded -- came out a dark slab at ~0.15)
    float calmCap = 10.0, calmFloor = -1.0;
    if (calmText > 0.001) {
        float w = calmText * smoothstep(0.35, 1.0, t);
        vec3 avg = texture(blurred, clamp((srcOrigin + p * pscale) / srcSize, vec2(0.0), vec2(1.0))).rgb;
        col = mix(col, avg, w * 0.75);
        float L = dot(col, vec3(0.2126, 0.7152, 0.0722));
        if (inkLight > 0.5) {
            float cap = mix(1.0, 0.30, w);
            col *= min(1.0, cap / max(L, 1e-3));
            calmCap = cap;
        } else {
            float floorL = mix(0.0, 0.72, w);
            col = mix(col, vec3(1.0), clamp((floorL - L) / max(1.0 - L, 1e-3), 0.0, 1.0));
            calmFloor = floorL;
        }
    }

    // Measured on the local AVERAGE (the blurred backdrop), not pixel by pixel: per pixel it pulled every
    // light line and every gap to the same 0.32 -- the texture went flat, and sections over a light backdrop
    // looked frosted while those over a dark one stayed clear (user, 2026-12-03). Now the whole patch is
    // darkened (or lightened) together and its texture keeps its contrast.
    if (inkGuard > 0.001) {
        vec3 avgG = texture(blurred, clamp((srcOrigin + p * pscale) / srcSize, vec2(0.0), vec2(1.0))).rgb;
        float La = dot(avgG, vec3(0.2126, 0.7152, 0.0722));
        if (inkLight > 0.5) {
            col *= mix(1.0, min(1.0, 0.32 / max(min(La, calmCap), 1e-3)), inkGuard);
        } else {
            float Lf = max(La, calmFloor);
            col = mix(col, vec3(1.0), inkGuard * clamp((0.70 - Lf) / max(1.0 - Lf, 1e-3), 0.0, 1.0));
        }
    }

    // the tint, strongest on the flat top where text sits
    col = mix(col, tint.rgb, tintAmount * mix(0.55, 1.0, t));

    // light: a highlight on the rim facing the light, a fainter one on the far rim, a hairline edge
    float a = radians(lightAngle);
    vec2 L = vec2(cos(a), -sin(a));
    float facing = dot(n, L);
    col = mix(col, vec3(1.0), veil);
    if (overlayOn > 0.5) {
        vec2 base = srcOrigin + p * pscale;
        float k = dispersion * 0.35;
        vec2 ob = off * overlayBend;
        // red, green AND blue fringes on the text (user, 2026-12-05: "i dont like how much only red comes through,
        // i want to see red green and blue refractions"): along one line red went out and blue in -- and blue on a
        // dark ground hardly shows. Each channel is shifted its own way, a third of a turn apart, by the bend's
        // own size, so all three show round the letters (none at rest: no bend, no shift).
        float m = length(ob) * k * 1.5;
        vec2 dir = length(ob) > 1e-4 ? ob / length(ob) : vec2(1.0, 0.0);
        vec2 side = vec2(-dir.y, dir.x);
        vec4 oR = overlayAt(base + ob + m * dir);
        vec4 oG = overlayAt(base + ob + m * (-0.5 * dir + 0.866 * side));
        vec4 oB = overlayAt(base + ob + m * (-0.5 * dir - 0.866 * side));
        col = vec3(col.r * (1.0 - oR.a) + oR.r, col.g * (1.0 - oG.a) + oG.g, col.b * (1.0 - oB.a) + oB.b);
    }
    float rim = pow(u, max(rimPower, 1.0));
    float gather = mix(1.0, pow(abs(facing), 2.0) * 1.3, rimGather);
    float spec = light * rim * (max(facing, 0.0) * 0.9 + max(-facing, 0.0) * 0.35) * mix(1.0, 0.5, rimGather);
    float edge = light * 0.55 * smoothstep(1.6, 0.0, -d) * gather;
    if (edgeByTone > 0.001) {
        vec3 bk = texture(blurred, clamp((srcOrigin + p * pscale) / srcSize, vec2(0.0), vec2(1.0))).rgb;
        float Lb = dot(bk, vec3(0.2126, 0.7152, 0.0722));
        edge *= 1.0 - edgeByTone * 0.85 * smoothstep(0.45, 0.80, Lb);
    }
    // the hairline catches the light on the side facing it and, fainter, on the far side too (light passing
    // through the slab and out of its other rim -- what Apple's WWDC25 film shows)
    float raised = 1.0 - recess;
    col += vec3(spec + edge * mix(0.35 + 0.65 * abs(facing), 1.0, rimGather)) * raised;
    col *= 1.0 - shade * light * rim * max(-facing, 0.0) * raised;   // the slab's thickness, away from the light
    if (sheen > 0.001) {
        float inner = exp(-(-d) / max(min(bw, 24.0) * 0.55, 1.0));
        col += vec3(sheen * 0.16 * inner * pow(max(facing, 0.0), 1.5)) * raised;
    }
    if (recess > 0.001) {
        float wall = exp(-(-d) / max(bw * 0.45, 1.0));            // 1 at the edge, gone a bevel in
        col *= 1.0 - recess * (0.06 * recessDim + 0.42 * wall * (0.35 + 0.65 * max(facing, 0.0)));
        col += vec3(recess * 0.22 * smoothstep(1.6, 0.0, -d) * max(-facing, 0.0));
    }

    // the pointer: a highlight that slides round the rim with it, and a soft glow under it
    float md = length(p - mouse);
    float near = exp(-(md * md) / (2.0 * pow(max(half_.y, 40.0) * 0.55, 2.0)));
    // (a quieter highlight where the rim light is gathered: the iOS look keeps its gloss thin)
    float hg = mix(1.0, 0.45, rimGather);
    col += vec3(hover * hg * (0.55 * rim + 0.6 * smoothstep(1.6, 0.0, -d)) * near);
    col += vec3(hover * hg * 0.05 * exp(-(md * md) / (2.0 * pow(max(half_.y, 40.0) * 0.9, 2.0))));
    col -= vec3(press * 0.04);                          // pressed in: a touch darker

    // dither (user, 2026-12-20: "i can see the ripples from my mouse in the glass from the highlighting hover effect"):
    // the hover glow and the frosted gradients are faint and wide, and in 8 bits they fall into rings one shade
    // apart. A fixed triangular noise of +-1 shade per screen pixel breaks the steps into grain too fine to see --
    // tied to the screen pixel, so it never moves and asks for no frame
    vec2 fc = gl_FragCoord.xy;
    float n1 = fract(sin(dot(fc, vec2(12.9898, 78.233))) * 43758.5453);
    float n2 = fract(sin(dot(fc + vec2(19.19, 47.11), vec2(12.9898, 78.233))) * 43758.5453);
    col += vec3((n1 + n2 - 1.0) / 255.0);

    float aa = smoothstep(0.0, -1.0, d);               // antialiased edge
    fragColor = vec4(clamp(col, 0.0, 1.0), 1.0) * aa * qt_Opacity;
}
