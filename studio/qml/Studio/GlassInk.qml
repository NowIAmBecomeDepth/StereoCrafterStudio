import QtQuick
import QtQuick.Effects
import QtQuick.Window
import Studio

// Big text as liquid glass (user, 2026-12-14: "any of the really big text give a liquid glass translucent texture
// too"): a Text's layer.effect -- `layer.enabled: true; layer.effect: GlassInk { backdrop: <the picture behind> }`.
// The letters show the picture behind them, frosted and lifted, with a milky body and a lit top edge; a soft shade
// round them keeps them readable over a bright frame. Plain MultiEffects (no shader pack of its own). Nothing moves
// on its own: the patch of the picture is drawn again only when the picture or the text's place changes.
Item {
    id: gi
    objectName: "glassInk"
    property var source: null              // the Text's layer (the layer system sets it)
    property Item backdrop: null           // what shows through the letters
    property real frost: 0.45              // how blurred the picture is in the letters (0..1 of 32 px)
    property real lift: 0.22               // how much brighter it is there
    property real milk: 0.30               // the white body of the glass

    // where the text is on the backdrop
    property rect area: Qt.rect(0, 0, 0, 0)
    function place() {
        if (!backdrop || width <= 0 || height <= 0) return
        const p = gi.mapToItem(backdrop, 0, 0)
        const r = Qt.rect(p.x, p.y, width, height)
        if (r.x !== area.x || r.y !== area.y || r.width !== area.width || r.height !== area.height) area = r
    }
    onWidthChanged: place()
    onHeightChanged: place()
    onBackdropChanged: place()
    Component.onCompleted: place()
    Connections {
        target: gi.Window.window      // switched by `enabled`, never by the target (LiquidGlass.qml: a crash)
        enabled: gi.visible
        function onAfterAnimating() { gi.place() }
    }

    ShaderEffectSource {
        id: picture
        sourceItem: gi.backdrop
        sourceRect: gi.area
        live: true
        visible: false
    }
    // a soft shade round the letters, so they read over a bright frame
    MultiEffect {
        anchors.fill: parent
        source: gi.source
        autoPaddingEnabled: false     // padding would grow the drawing past the text and stretch it
        brightness: -1.0
        opacity: 0.55
        shadowEnabled: true
        shadowColor: Qt.rgba(0, 0, 0, 0.7)
        shadowBlur: 0.5
        shadowVerticalOffset: 2
        shadowHorizontalOffset: 0
    }
    // the lit top edge: a white copy a pixel higher, of which only the sliver above each letter stays uncovered
    MultiEffect {
        anchors.fill: parent
        source: gi.source
        autoPaddingEnabled: false     // padding would grow the drawing past the text and stretch it
        brightness: 1.0
        opacity: 0.6
        shadowEnabled: true
        shadowColor: Qt.rgba(1, 1, 1, 0.9)
        shadowBlur: 0.0
        shadowVerticalOffset: -1
        shadowHorizontalOffset: 0
    }
    // the picture behind, frosted and lifted, inside the letters
    MultiEffect {
        anchors.fill: parent
        source: picture
        autoPaddingEnabled: false
        blurEnabled: gi.frost > 0
        blur: gi.frost
        blurMax: 32
        brightness: gi.lift
        saturation: 0.25
        maskEnabled: true
        maskSource: gi.source
        // MultiEffect ramps the mask over (min (1 + spread) - spread .. min (1 + spread)): 0.25 .. 0.75 here, the
        // glyphs' anti-aliased edge; min 0 with spread 1 let the whole rectangle through (2026-12-14)
        maskThresholdMin: 0.5
        maskSpreadAtMin: 0.5
    }
    // the milky body
    MultiEffect {
        anchors.fill: parent
        source: gi.source
        autoPaddingEnabled: false
        opacity: gi.milk
    }
}
