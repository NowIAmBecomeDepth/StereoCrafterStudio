import QtQuick
import Studio

// iOS-style segmented control: one thumb springs between segments and
// stretches to each one's width.
Rectangle {
    id: root
    property var model: ["One", "Two", "Three"]
    property int currentIndex: 0
    property int fontSize: 13
    property bool compact: false
    // ...but under Liquid Glass every switch is the full-size glass of Splatting's encoding presets (user, 2026-12-04:
    // "match the glass size and bend level from the encoding presets splatting page onto the merging page, and the
    // depth map editor page"): a compact one's 30 px pill bent its lens over a smaller slab
    readonly property bool small: compact && !Theme.liquid
    // Controlled: a click only reports the choice (activated) and leaves
    // currentIndex to its binding, e.g. "the preset the settings match".
    property bool controlled: false
    // Segments listed but not to be picked: greyed, a click does nothing; `hoveredDisabled` while
    // the pointer is over one, for the page's tip to say why (user, 2026-10-11: Glasses-Free 3D)
    property var disabledItems: []
    readonly property bool hoveredDisabled: _hoverOff > 0
    property int _hoverOff: 0
    signal activated(int index)
    // the thumb dragged (2026-12-05): where it is, where it was grabbed; the segment nearest a point
    property real dragX: 0
    property real grabDX: 0
    function segAt(px) {
        let best = null, bestD = 1e9
        for (let i = 0; i < repeater.count; ++i) {
            const t = repeater.itemAt(i)
            if (!t || t.off) continue
            const d = Math.abs(row.x + t.x + t.width / 2 - px)
            if (d < bestD) { bestD = d; best = t }
        }
        return best
    }

    implicitWidth: row.implicitWidth + 8
    implicitHeight: small ? 30 : 36
    radius: height / 2
    // under Liquid Glass (user, 2026-12-03): the trough frosted glass like a text box, the thumb accent glass
    // like a filled button; inside a popup both keep their solid faces (the glass hides itself there)
    color: troughGlass.visible ? "transparent" : Theme.trough
    border.width: troughGlass.visible ? 0 : 1
    border.color: Theme.border
    // in a glass popup (the folder browser): trough and thumb bend the window's picture (2026-12-05)
    property bool windowGlass: false
    // the thumb as the stage key's clear glass, not accent glass (the theme popout's look grabber, user 2026-12-07:
    // "a glass grabber like the stages"): no tint, veil, sheen or ink guard; the picked label keeps the text colour
    property bool clearThumb: false
    LiquidGlass { id: troughGlass; objectName: "segTroughGlass"; z: -1; variant: "field"; radius: root.radius; hoverable: false
                  useWindow: root.windowGlass
                  frostSet: root.clearThumb ? 1 : -1 }          // the page's text under a popup's grabber, blurred out

    // Under Liquid Glass (user, 2026-12-03): the thumb lies OVER the labels as a lens -- the labels drawn into
    // labelsSrc and bent through it, the stage key's way -- so the picked one swells a little under the glass
    ShaderEffectSource {
        id: labelsSrc
        sourceItem: Theme.liquid ? row : null
        hideSource: false
        visible: false
    }
    Rectangle {
        id: thumb
        z: thumbGlass.visible ? 2 : 0
        // looked up again as each segment is made (user, 2026-12-05: Merging's preset had no thumb on start): a page
        // built later (DeferPages) counts its segments before it makes them, and itemAt() then gave null for good
        readonly property Item target: repeater.built > root.currentIndex && root.currentIndex >= 0
                                       ? repeater.itemAt(root.currentIndex) : null
        x: dragging ? root.dragX : restX
        // where it rests, and how much it is moving (user, 2026-12-05): 1 a segment's half-width away, 0 settled
        readonly property real restX: target ? row.x + target.x : 4
        readonly property real motion: dragging ? 1 : Math.min(1, Math.max(0, Math.abs(x - restX) - 0.5) / 30)   // the spring's last half pixel: at rest
        // the glass slab can be dragged to another segment, as the stage key (user, 2026-12-05: "allow 8/10 bit preset
        // glass slab to be draggable"): let go, it settles on the nearest one
        readonly property bool dragging: thumbDrag.active
        DragHandler {
            id: thumbDrag
            objectName: "segThumbDrag"
            enabled: Theme.liquid && root.enabled
            target: null
            // kept once started: the default lets anything take it, and the glass card under it did (GlassPull), so the
            // slab never moved (user, 2026-12-21)
            grabPermissions: PointerHandler.CanTakeOverFromAnything
            yAxis.enabled: false
            cursorShape: Qt.ClosedHandCursor
            function here() { return root.mapFromItem(null, centroid.scenePosition.x, centroid.scenePosition.y) }
            onActiveChanged: {
                if (active) {
                    root.grabDX = here().x - thumb.x
                    root.dragX = thumb.x
                } else {
                    const s = root.segAt(root.dragX + thumb.width / 2)
                    if (s && s.index !== root.currentIndex) {
                        if (!root.controlled) root.currentIndex = s.index
                        root.activated(s.index)
                    }
                }
            }
            onCentroidChanged: if (active)
                root.dragX = Math.max(row.x, Math.min(row.x + row.width - thumb.width, here().x - root.grabDX))
        }
        HoverHandler { enabled: Theme.liquid && root.enabled; cursorShape: Qt.OpenHandCursor }
        width: target ? target.width : 0
        y: 3
        height: root.height - 6
        radius: height / 2
        color: Theme.glassAccent || thumbGlass.visible ? "transparent" : Theme.accent
        GlassFill { visible: Theme.glassAccent; radius: parent.radius; strength: 0.5 }
        LiquidGlass {
            id: thumbGlass
            objectName: "segThumbGlass"
            bendScale: 1                    // over the labels: the Bend dial leaves it, so they stay readable
            active: !Theme.glassAccent
            useWindow: root.windowGlass
            variant: root.clearThumb ? "clear" : "accent"
            radius: thumb.radius
            tint: root.clearThumb ? Theme.liquidNeutral : Theme.accent
            tintAmount: root.clearThumb ? 0 : look.tintAmount
            veilSet: root.clearThumb ? 0 : -1
            sheenSet: root.clearThumb ? 0 : -1
            inkGuard: root.clearThumb ? 0 : 1
            // frosted through (user, 2026-12-07: "add some frost cause the text behind liquid glass is competing"):
            // a clear key over a popup bent the page's text under it sharp
            frostSet: root.clearThumb ? 1 : -1
            ink: root.clearThumb ? Theme.fgIn(root) : Theme.accentFg
            hoverable: false
            // the label under it unmagnified, unbowed (user, 2026-12-04: "dont magnify the text under the glass
            // grabbers, it should only bend when the glass isnt centered on it"); at rest not bent at all. Moving
            // (user, 2026-12-05: "just want to see mild warp on the text with colored fringes"): the look's
            // refraction, a slightly wider rim, a small lens curve and the red / blue split raised
            magnify: 0
            // the wide rim's roundness and light kept, its refraction halved (2026-12-05, as the stage key's)
            // the text stretched a little more (user, 2026-12-05): 70 % of the rest refraction, twice the curve
            refraction: look.refraction * (1 - 0.3 * thumb.motion)
            bevel: look.bevel + 24 * thumb.motion
            curve: (look.curve + 0.3) * thumb.motion
            // fringes, not a rainbow (user, 2026-12-05: "too much color warp now" at 1.0): 0.15 -> 0.45
            dispersion: look.dispersion + 0.3 * thumb.motion
            overlayBend: thumb.motion
            overlaySource: Theme.liquid ? labelsSrc : null
            overlayItem: Theme.liquid ? row : null
        }
        Behavior on x { enabled: !Theme.calm && !thumb.dragging; SpringAnimation { spring: 3.6; damping: 0.3; epsilon: 0.05 } }
        Behavior on width { enabled: !Theme.calm; SpringAnimation { spring: 3.6; damping: 0.3; epsilon: 0.05 } }
        // under Liquid Glass it stretches along its way while it travels, settling round as it lands (user,
        // 2026-12-07, after liquidglass.onemorethink.dev: their thumbs' motion stretch): from the spring's travel,
        // or while dragged from the drag's speed (held still, it is round); a transform only, never fed back into x
        property real dragSpeed: 0
        property real lastDragX: 0
        Connections {
            target: root
            function onDragXChanged() {
                if (thumb.dragging && !Theme.calm) {
                    thumb.dragSpeed = Math.min(1, thumb.dragSpeed * 0.6 + Math.min(1, Math.abs(root.dragX - thumb.lastDragX) / 14) * 0.4)
                    dragSettle.restart()
                }
                thumb.lastDragX = root.dragX
            }
        }
        Timer { id: dragSettle; interval: 80; onTriggered: thumb.dragSpeed = 0 }
        Behavior on dragSpeed { NumberAnimation { duration: Theme.dur(110); easing.type: Easing.OutCubic } }
        readonly property real stretch: !thumbGlass.visible || Theme.calm ? 0 : dragging ? dragSpeed : motion
        transform: Scale {
            origin.x: thumb.width / 2; origin.y: thumb.height / 2
            xScale: 1 + 0.12 * thumb.stretch; yScale: 1 - 0.06 * thumb.stretch
        }
    }

    Row {
        id: row
        x: 4
        anchors.verticalCenter: parent.verticalCenter
        Repeater {
            id: repeater
            model: root.model
            property int built: 0
            onItemAdded: built = built + 1
            onItemRemoved: built = Math.max(0, built - 1)
            Item {
                id: seg
                required property int index
                required property var modelData
                readonly property bool current: index === root.currentIndex
                readonly property bool off: (root.disabledItems || []).indexOf(modelData) >= 0
                opacity: off ? Theme.dim(0.45) : 1
                width: segText.implicitWidth + (root.small ? 22 : 30)
                height: root.height - 6
                Text {
                    id: segText
                    anchors.centerIn: parent
                    text: Tr.t(seg.modelData)
                    color: seg.current ? (root.clearThumb && thumbGlass.visible ? Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                                          : Theme.glassAccent ? "#ffffff" : Theme.accentFg) : (hover.hovered ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null))
                    font.family: Theme.bodyFont
                    font.pixelSize: root.fontSize
                    font.weight: seg.current ? Font.DemiBold : Font.Normal
                    Behavior on color { ColorAnimation { duration: Theme.dur(200) } }
                }
                HoverHandler {
                    id: hover
                    cursorShape: seg.off ? Qt.ArrowCursor : Qt.PointingHandCursor
                    readonly property bool overOff: hovered && seg.off
                    onOverOffChanged: root._hoverOff += overOff ? 1 : -1
                }
                TapHandler {
                    enabled: !seg.off
                    onTapped: {
                        if (!root.controlled) root.currentIndex = seg.index
                        root.activated(seg.index)
                    }
                }
            }
        }
    }
}
