import QtQuick
import Studio

// The text backing under ONE text (user, 2026-12-11): the stage tabs' frosted band, over just the text's own ink box,
// in the colour the glass under it shows AFTER its bend -- text_veil.frag bends the blurred backdrop as that slab's
// liquid_glass.frag does and takes the same colour steps, so it matches at any Bend. A child of the Text, z -1; its
// strength is Theme.textBacking (the Liquid Glass popout's Text Backing slider). Placed again only when the window
// animates, as FrostBand and LiquidGlass are.
Item {
    id: veil
    objectName: "textVeil"
    readonly property Item t: parent
    z: -1
    property real fade: 12
    property real radius: 4
    readonly property Item ownBackdrop: veil.Window.window && veil.Window.window.glassBackdrop !== undefined
                                        ? veil.Window.window.glassBackdrop : null
    readonly property Item backdrop: ownBackdrop ? ownBackdrop : Theme.liquidBackdrop
    visible: Theme.liquid && Theme.textBacking > 0.001 && !!t && t.text !== "" && t.contentWidth > 0
             && !!(ownBackdrop ? ownBackdrop.soft : Theme.liquidSoft) && !!backdrop

    // the text's ink box
    readonly property real cw: !t ? 0 : t.elide !== Text.ElideNone ? Math.min(t.contentWidth, t.width) : t.contentWidth
    readonly property real ch: t ? t.contentHeight : 0
    readonly property int ha: t ? t.effectiveHorizontalAlignment : Text.AlignLeft
    readonly property int va: t ? t.verticalAlignment : Text.AlignTop
    x: !t ? 0 : (ha === Text.AlignRight ? t.width - t.rightPadding - cw
               : ha === Text.AlignHCenter ? t.leftPadding + (t.width - t.leftPadding - t.rightPadding - cw) / 2
               : t.leftPadding)
    y: !t ? 0 : (va === Text.AlignBottom ? t.height - t.bottomPadding - ch
               : va === Text.AlignVCenter ? t.topPadding + (t.height - t.topPadding - t.bottomPadding - ch) / 2
               : t.topPadding)
    width: cw
    height: ch

    // the glass under the text: the nearest one round it, going up the tree, that covers the text -- a glass among an
    // ancestor's children, or a few levels down beside it (a card's dial laid over its Section, the Progress foot's
    // Section in a Loader beside its column) -- and that glass's shader (its numbers)
    property Item glassFx: null
    function isGlass(k) { return k.refraction !== undefined && k.bevel !== undefined && k.curve !== undefined && k.visible }
    function covers(g) {
        const m = t.mapToItem(g, t.width / 2, t.height / 2)
        return m.x >= 0 && m.y >= 0 && m.x <= g.width && m.y <= g.height
    }
    function shaderOf(g) {
        const fk = g.children
        for (let j = 0; j < fk.length; ++j)
            if (String(fk[j].fragmentShader || "").indexOf("liquid_glass") >= 0) return fk[j]
        return null
    }
    function search(it, depth, skip) {
        const kids = it.children
        for (let i = 0; i < kids.length; ++i) {
            const k = kids[i]
            if (k === skip || !k.visible) continue
            if (isGlass(k)) { if (covers(k)) return k; continue }
            if (depth > 0) { const r = search(k, depth - 1, skip); if (r) return r }
        }
        return null
    }
    function findGlass() {
        let below = t
        for (let a = t ? t.parent : null; a; below = a, a = a.parent) {
            const g = search(a, 3, below)
            if (g) return shaderOf(g)
        }
        return null
    }

    property point origin: Qt.point(0, 0)
    property real pscale: 1
    property point gRel: Qt.point(0, 0)
    function place() {
        const b = veil.backdrop
        if (!b || !visible) return
        if (!glassFx) glassFx = findGlass()
        const o = fx.mapToItem(b, 0, 0), e = fx.mapToItem(b, 1, 0)
        const s = Math.hypot(e.x - o.x, e.y - o.y)
        if (o.x !== origin.x || o.y !== origin.y) origin = Qt.point(o.x, o.y)
        if (Math.abs(s - pscale) > 1e-4) pscale = s
        if (glassFx) {
            const r = fx.mapToItem(glassFx, 0, 0)
            const rx = r.x - glassFx.width / 2, ry = r.y - glassFx.height / 2
            if (rx !== gRel.x || ry !== gRel.y) gRel = Qt.point(rx, ry)
        }
    }
    Connections {
        target: veil.Window.window      // switched by `enabled`, never by the target (LiquidGlass.qml: a crash)
        enabled: veil.visible
        function onAfterAnimating() { veil.place() }
    }
    onVisibleChanged: place()
    onXChanged: place()
    onYChanged: place()
    Component.onCompleted: place()

    ShaderEffect {
        id: fx
        x: -veil.fade
        y: -veil.fade
        width: veil.width + 2 * veil.fade
        height: veil.height + 2 * veil.fade
        readonly property Item gf: veil.glassFx
        property size itemSize: Qt.size(width, height)
        property point srcOrigin: veil.origin
        property size srcSize: veil.backdrop ? Qt.size(Math.max(1, veil.backdrop.width), Math.max(1, veil.backdrop.height))
                                             : Qt.size(1, 1)
        property real pscale: veil.pscale
        property real fade: veil.fade
        property real radius: Math.min(veil.radius, veil.height / 2)
        property real strength: Theme.textBacking
        property real hasGlass: gf ? 1 : 0
        property point gRel: veil.gRel
        property size gHalf: gf ? Qt.size(gf.width / 2 - gf.margin, gf.height / 2 - gf.margin) : Qt.size(1, 1)
        property real gRadius: gf ? gf.radius : 0
        property real gBevel: gf ? gf.bevel : 1
        property real gRefraction: gf ? gf.refraction : 0
        property real gCurve: gf ? gf.curve : 0
        property real gMagnify: gf ? gf.magnify : 0
        property real gFrost: gf ? gf.frost : 0
        property real gVibrance: gf ? gf.vibrance : 0
        property real gCalmText: gf ? gf.calmText : 0
        property real gInkLight: gf ? gf.inkLight : 1
        property real gInkGuard: gf ? gf.inkGuard : 0
        property real gTintAmount: gf ? gf.tintAmount : 0
        property real gVeil: gf ? gf.veil : 0
        property color gTint: gf ? gf.tint : "black"
        property var blurred: veil.ownBackdrop ? veil.ownBackdrop.soft : Theme.liquidSoft
        fragmentShader: "shaders/text_veil.frag.qsb"
    }
}
