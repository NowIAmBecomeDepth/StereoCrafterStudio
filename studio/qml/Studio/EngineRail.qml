import QtQuick
import Studio

// A stage's engines (Depth Map's DepthCrafter / VDA / DVD / Blend, Inpainting's V1 / V2) as vertical tabs down the
// page's left edge (user, 2026-12-21: "lets try vertical tabs for the substages", the names upright: "dont orient the
// actual text sideways... just abbreviate for depthcrafter to dc"): a slim trough, one thumb that slides to the current one -- the stage key's glass under Liquid Glass. The row they had
// under the stage tabs, and its height, are gone.
Rectangle {
    id: rail
    property var model: []
    property var tips: []                // each one's name in full
    property int currentIndex: 0
    signal activated(int index)
    readonly property int count: model ? model.length : 0
    // what the page gives up on its left: nothing with a single engine (Beginner Mode's V1)
    readonly property real room: count > 1 ? width + 2 : 0
    visible: count > 1
    // dead while a popout is open over the page (as StageTabBar's: user, 2026-12-04)
    readonly property bool pointerLive: !Theme.modalOpen
    // the widest name, whichever is current (they are all in the bold weight)
    width: Math.max(44, Math.ceil(widest) + 20)
    readonly property real widest: {
        void nameFont.height
        let w = 0
        for (const n of model || []) w = Math.max(w, nameFont.advanceWidth(Tr.t(String(n)).toUpperCase()) + 0.6 * Tr.t(String(n)).length)
        return w
    }
    FontMetrics { id: nameFont; font.family: Theme.tabFont; font.pixelSize: Theme.smallSize + 1; font.weight: Font.DemiBold }
    height: col.implicitHeight + 8
    radius: Theme.liquid ? 20 : 10
    color: troughGlass.visible ? "transparent" : Theme.trough
    border.width: troughGlass.visible ? 0 : 1
    border.color: Theme.border
    // the glass key can be dragged to another engine (user, 2026-12-21: "draggable like it was before on the horizontal
    // layout"), as the stage strip's: it lifts as it's pressed, follows the pointer, settles on the nearest tab
    property real dragY: 0
    property real grabDY: 0
    readonly property alias dragging: keyDrag.active
    function tabAt(y) {
        let best = null, bestD = 1e9
        for (let i = 0; i < rep.count; ++i) {
            const t = rep.itemAt(i)
            const d = t ? Math.abs(col.y + t.y + t.height / 2 - y) : 1e9
            if (d < bestD) { bestD = d; best = t }
        }
        return best
    }
    // the key is clear glass: its name in the ink of what is seen through IT, not of the frosted trough round it (user,
    // 2026-12-28: "if the grabbable glass is dark, the text inside should be white" -- dark DC on a navy key)
    readonly property string keyInk: keyGlass.visible && !keyGlass.viaWindow
        ? Theme.inkAt(keyGlass.origin.x, keyGlass.origin.y, thumb.width, thumb.height, "#000000", 0, keyGlass.target) : ""
    readonly property color keyFg: keyInk !== "" ? Theme.inkColor(keyInk, 1) : Theme.fgIn(rail)
    // the names, drawn bent through the key while it is held or moving
    ShaderEffectSource { id: namesSrc; sourceItem: Theme.liquid ? col : null; hideSource: false; visible: false }
    LiquidGlass { id: troughGlass; z: -1; variant: "field"; radius: rail.radius; hoverable: false }

    Rectangle {
        id: thumb
        objectName: "railThumb"
        // looked up again as each tab is made (as SegmentedControl's: a page built later counts them first)
        readonly property Item target: rep.built > rail.currentIndex && rail.currentIndex >= 0 ? rep.itemAt(rail.currentIndex) : null
        visible: !!target
        z: keyGlass.visible ? 2 : 0         // Liquid Glass: over the names (it draws them)
        x: 4
        readonly property real restY: target ? col.y + target.y : 4
        readonly property real motion: rail.dragging ? 1 : Math.min(1, Math.max(0, Math.abs(y - restY) - 0.5) / 30)
        y: rail.dragging ? rail.dragY : restY
        width: rail.width - 8
        height: target ? target.height : 0
        radius: Theme.liquid ? height / 2 : 7
        color: keyGlass.visible ? "transparent" : Theme.accent
        KeyGlass {
            id: keyGlass
            objectName: "railThumbGlass"
            held: keyHold.active || rail.dragging
            overlayBend: Math.max(lift, thumb.motion)
            overlaySource: Theme.liquid ? namesSrc : null
            overlayItem: Theme.liquid ? col : null
            ink: rail.keyFg
        }
        DragHandler {
            id: keyDrag
            objectName: "railThumbDrag"
            enabled: Theme.liquid && rail.pointerLive
            target: null
            xAxis.enabled: false
            cursorShape: Qt.ClosedHandCursor
            grabPermissions: PointerHandler.CanTakeOverFromAnything
            function here() { return rail.mapFromItem(null, centroid.scenePosition.x, centroid.scenePosition.y) }
            onActiveChanged: {
                if (active) {
                    rail.grabDY = here().y - thumb.y
                    rail.dragY = thumb.y
                } else {
                    const t = rail.tabAt(rail.dragY + thumb.height / 2)
                    if (t && t.index !== rail.currentIndex) rail.activated(t.index)
                }
            }
            onCentroidChanged: if (active)
                rail.dragY = Math.max(col.y, Math.min(col.y + col.height - thumb.height, here().y - rail.grabDY))
        }
        PointHandler { id: keyHold; enabled: Theme.liquid && rail.pointerLive; acceptedButtons: Qt.LeftButton }
        HoverHandler { enabled: Theme.liquid && rail.pointerLive; cursorShape: Qt.OpenHandCursor }
        Behavior on y { enabled: !Theme.calm && !rail.dragging; SpringAnimation { spring: 3.6; damping: 0.36; epsilon: 0.05 } }
        Behavior on height { enabled: !Theme.calm; SpringAnimation { spring: 3.6; damping: 0.36; epsilon: 0.05 } }
    }

    Column {
        id: col
        y: 4
        width: rail.width
        Repeater {
            id: rep
            model: rail.model
            property int built: 0
            onItemAdded: built = built + 1
            onItemRemoved: built = Math.max(0, built - 1)
            Item {
                id: tab
                objectName: "railTab"
                required property int index
                required property var modelData
                readonly property bool current: index === rail.currentIndex
                width: rail.width
                height: 38
                Text {
                    id: name
                    anchors.centerIn: parent
                    text: Tr.t(String(tab.modelData).toUpperCase())      // capitals, as the sub tabs' since 2026-12-04
                    font.family: Theme.tabFont
                    font.pixelSize: Theme.smallSize + 1
                    font.letterSpacing: 0.6
                    font.weight: Font.DemiBold
                    color: tab.current ? (keyGlass.visible ? rail.keyFg : Theme.accentFg)
                                       : hover.hovered ? Theme.fgIn(rail) : Theme.fgMutedIn(rail)
                    Behavior on color { ColorAnimation { duration: Theme.dur(180) } }
                }
                HoverHandler { id: hover; enabled: rail.pointerLive; cursorShape: Qt.PointingHandCursor }
                TapHandler { enabled: rail.pointerLive; onTapped: rail.activated(tab.index) }
                HoverTip { tip: rail.tips && rail.tips[tab.index] || "" }
            }
        }
    }
}
