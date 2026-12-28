import QtQuick
import QtQuick.Effects
import QtQuick.Window
import Studio

// The accent as frosted glass (user, 2026-11-16: Auto Convert's Cinema mode; "not shiny, just a blurred
// background"): the picture behind it blurred, with the tint over it -- no sheen, no edge. The picture is
// Theme.glassBackdrop (the mode's frame), the patch of it under this item; with none, or `blurred` off, the
// tint alone. Nothing here moves on its own: the blurred patch is drawn again only when the frame or this
// item's place changes.
Item {
    id: gf
    objectName: "glassFill"
    property real radius: 0
    property color tint: Theme.accent
    property real strength: 0.42           // how much of the tint shows over the blur
    property bool blurred: true
    property real blurAmount: 1.0           // 0..1 of blurMax
    property int blurMax: 40
    readonly property Item backdrop: Theme.glassBackdrop
    anchors.fill: parent

    // where this item is on the backdrop
    property rect area: Qt.rect(0, 0, 0, 0)
    function place() {
        if (!backdrop || width <= 0 || height <= 0) return
        const p = gf.mapToItem(backdrop, 0, 0)
        const r = Qt.rect(p.x, p.y, width, height)
        if (r.x !== area.x || r.y !== area.y || r.width !== area.width || r.height !== area.height) area = r
    }
    onWidthChanged: place()
    onHeightChanged: place()
    onVisibleChanged: if (visible) place()
    onBackdropChanged: place()
    Component.onCompleted: place()
    Connections {
        target: gf.Window.window
        function onWidthChanged() { gf.place() }
        function onHeightChanged() { gf.place() }
    }

    Loader {
        objectName: "glassBlur"
        anchors.fill: parent
        active: gf.blurred && !!gf.backdrop && gf.visible && gf.width > 0 && gf.height > 0
        sourceComponent: Item {
            ShaderEffectSource {
                id: picture
                sourceItem: gf.backdrop
                sourceRect: gf.area
                live: true
                visible: false
            }
            Rectangle { id: shape; anchors.fill: parent; radius: gf.radius; color: "black" }
            ShaderEffectSource { id: shapeMask; sourceItem: shape; hideSource: true; visible: false }
            MultiEffect {
                anchors.fill: parent
                source: picture
                autoPaddingEnabled: false
                blurEnabled: true
                blur: gf.blurAmount
                blurMax: gf.blurMax
                maskEnabled: true
                maskSource: shapeMask
            }
        }
    }
    Rectangle { anchors.fill: parent; radius: gf.radius; color: Theme.alpha(gf.tint, gf.strength) }
}
