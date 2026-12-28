import QtQuick
import Studio

// A soft frosted band behind a row of text under Liquid Glass (user, 2026-12-03: "a frosted band going across and a
// little past the text then fading back into background"): fill the band's rectangle (anchors / x, y, size from the
// owner); the frost is full over it and eases out over `fade` px on every side. Static: it is drawn again only when
// it moves on the backdrop (the window's animating frame checks, as LiquidGlass does).
Item {
    id: band
    objectName: "frostBand"
    property real fade: 26
    property real radius: 18
    property real strength: 1
    // a tool window's own backdrop (GlassBackdrop), as LiquidGlass
    readonly property Item ownBackdrop: band.Window.window && band.Window.window.glassBackdrop !== undefined
                                        ? band.Window.window.glassBackdrop : null
    readonly property Item backdrop: ownBackdrop ? ownBackdrop : Theme.liquidBackdrop
    property bool active: true             // an owner may turn it off (the project list's tabs: glass instead)
    visible: active && Theme.liquid && !!(ownBackdrop ? ownBackdrop.soft : Theme.liquidSoft) && !!backdrop

    // where it sits on the backdrop, and at what scale
    property point origin: Qt.point(0, 0)
    property real pscale: 1
    function place() {
        const b = band.backdrop
        if (!b || !visible) return
        const o = fx.mapToItem(b, 0, 0), e = fx.mapToItem(b, 1, 0)
        const s = Math.hypot(e.x - o.x, e.y - o.y)
        if (o.x !== origin.x || o.y !== origin.y) origin = Qt.point(o.x, o.y)
        if (Math.abs(s - pscale) > 1e-4) pscale = s
    }
    Connections {
        target: band.Window.window      // switched by `enabled`, never by the target (LiquidGlass.qml: a crash)
        enabled: band.visible
        function onAfterAnimating() { band.place() }
    }
    onVisibleChanged: place()
    Component.onCompleted: place()

    ShaderEffect {
        id: fx
        x: -band.fade
        y: -band.fade
        width: band.width + 2 * band.fade
        height: band.height + 2 * band.fade
        property size itemSize: Qt.size(width, height)
        property point srcOrigin: band.origin
        property size srcSize: band.backdrop ? Qt.size(Math.max(1, band.backdrop.width), Math.max(1, band.backdrop.height))
                                                    : Qt.size(1, 1)
        property real pscale: band.pscale
        property real fade: band.fade
        property real radius: Math.min(band.radius, band.height / 2)
        property real strength: band.strength
        property var blurred: band.ownBackdrop ? band.ownBackdrop.soft : Theme.liquidSoft
        fragmentShader: "shaders/frost_band.frag.qsb"
    }
}
