#version 440
// Auto Mode's setup page: the backdrop's frame in 3D (user, 2026-12-14; studio/autoconvert/parallax.py). Each pixel
// is read from a little further along `offset` the nearer it is (its depth, 0 far .. 1 near): as the pointer moves
// and the frame sways, the near things shift more than the far -- parallax. A few steps of the depth lookup at the
// shifted spot keep edges from tearing. `crop`: the share of the picture the Image shows (PreserveAspectCrop).
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 offset;         // the shift of the nearest pixels, 0..1 of the picture
    vec2 crop;           // the shown share of the picture
    float still;         // the depth that stays put (0 far .. 1 near)
};
layout(binding = 1) uniform sampler2D source;
layout(binding = 2) uniform sampler2D depth;

void main() {
    vec2 uv = (qt_TexCoord0 - 0.5) * crop + 0.5;
    vec2 p = uv;
    for (int i = 0; i < 4; ++i) {
        float d = texture(depth, p).r;
        p = uv - offset * (d - still);
    }
    fragColor = texture(source, clamp(p, vec2(0.0), vec2(1.0))) * qt_Opacity;
}
