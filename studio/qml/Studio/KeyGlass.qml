import QtQuick
import Studio

// The stage key's glass (StageTabBar's pill) for a header pill or round button that never moves: the VRAM pill,
// the theme button, Settings and the bell. Clear -- no veil, sheen, tint or ink guard, as the key. Flat at rest as
// the key is, and held it lifts as the key does -- the rim 3x wider, a lens curve, its colour fringes up (user,
// 2026-12-14: "do the same for the vram and theme picker pill, and make circular ones in the same style for the
// settings and notification icons"; until then always the held look, 2026-12-06). Nothing laid over it is bent:
// the owner's own text sits above the glass. A capsule (a circle on a square owner); the owner gives it its size.
LiquidGlass {
    id: kg
    // the owner's press; `lift` eases 0 -> 1 in 120 ms as the key's, and stays 0 under Theme.calm
    property bool held: false
    property real lift: held && !Theme.calm ? 1 : 0
    Behavior on lift { NumberAnimation { duration: Theme.dur(120); easing.type: Easing.OutCubic } }
    z: -1
    variant: "clear"
    capsule: true
    margin: 8
    // over the header's frosted band, as the key over the stage strip's
    frostSet: 1
    tint: Theme.liquidNeutral
    tintAmount: 0
    veilSet: 0
    sheenSet: 0
    inkGuard: 0
    magnify: 0
    // the key at motion `lift` (StageTabBar)
    refraction: look.refraction * Theme.liquidBend * (1 - 0.3 * kg.lift)
    bevel: look.bevel + 24 * kg.lift
    curve: (look.curve + 0.3) * Theme.liquidBend * kg.lift
    dispersion: look.dispersion + 0.3 * kg.lift
}
