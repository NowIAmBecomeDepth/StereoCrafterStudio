import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects
import Studio

// Studio's stage tabs, Qt Quick edition. A raised key springs to the selected
// tab and its label goes bold; hover shows a faint pill of its own.
Item {
    id: root
    property var model: []
    property int currentIndex: 0
    property bool numbered: true
    // Only the first N tabs are numbered stages (Main: 4 -- Extra is not one).
    property int numberedCount: -1
    signal activated(int index)
    // A tab with choices under it (user, 2026-10-18: Extra's three tools): {tab index: [names]}. Hovering
    // the tab drops them down; picking one sends menuPicked. A click on the tab itself is as before.
    property var menus: ({})
    signal menuPicked(int index, int item)
    // how long the pointer rests on such a tab before its list drops (user, 2026-11-01: at 120 ms a pass
    // over Depth Map or Extra dropped a list over the options right below them)
    property int menuDelay: 1000
    readonly property alias hoverMenu: hoverMenu
    // a backing under the labels over thin glass (Theme.bed); Main's strip
    // has one of its own
    property bool bed: true
    // The row under the stage tabs (user, 2026-11-01: two accent lines one above the other felt
    // repetitive; picked in prototypes/subtab_lab): no pill and no line -- the label under the pointer
    // grows, the current one stays full size and bright with a glowing dot under it, the rest sit
    // smaller and dimmer.
    property bool subTabs: false
    // ...but under Liquid Glass a sub-tab row is a stage strip in small (user, 2026-12-03: "the sub sections
    // for depth map and inpainting and extra should match the style of the stage pickers"): the glass key
    // over its labels, draggable, on the bare ground with the backdrop's ink. The dot and the grow/dim are
    // the sub-tab look without it.
    readonly property bool subStyle: subTabs && !Theme.liquid
    // the stages and the sub tabs (Depth Map's, Inpainting's, Extra's) in capitals alike (user, 2026-12-04:
    // "lets make the sub stage names all caps"; they kept their own case from 2026-12-03)
    function label(t) { return Theme.tabText(t) }
    // on the bare ground (Main's stage strip): its labels take Theme.groundInk, the backdrop's ink under
    // Liquid Glass, where the strip has no backing (user, 2026-12-02)
    property bool onGround: false
    readonly property color ink: onGround || (subTabs && Theme.liquid) ? Theme.groundInk : Theme.fgIn(typeof parent !== "undefined" ? parent : null)
    readonly property real restScale: 0.70
    readonly property real hoverScale: 0.86
    // under Liquid Glass (user, 2026-12-03: "i dont like the stage and sub stage text getting bold when selected.
    // instead do what we do for non glass where selected stage text is full size and the others are a little
    // smaller"): no bold; the current tab full size, the rest a little smaller, a touch bigger hovered
    readonly property real liquidRestScale: 0.86
    readonly property real liquidHoverScale: 0.93
    readonly property real restInk: 0.46        // of the ink a resting label keeps (hovered: + 0.35)

    implicitHeight: 48
    implicitWidth: row.implicitWidth

    // by the tabs made, not repeater.count (user, 2026-12-05: "sometimes the glass slider doesnt show up in sub tabs"):
    // a strip built late (DeferPages: the Extra tab's) counts its tabs before it makes them, itemAt() gave null, and
    // nothing asked again -- the key stayed 0 wide (as the segmented thumb's, fixed 2026-12-05)
    readonly property Item currentTab: repeater.built > currentIndex && currentIndex >= 0 ? repeater.itemAt(currentIndex) : null

    // under Liquid Glass: a soft frosted band behind the labels, a little past them, fading out on every side
    // (user, 2026-12-03: "a frosted band going across and a little past the text then fading back into background")
    // the frosted band behind the labels; off where the owner puts glass of its own behind them (the project list)
    property bool frosted: true
    FrostBand {
        id: tabFrost
        objectName: "tabFrost"
        active: root.frosted
        // full only over the labels (each tab carries 16 px either side: 12 of it left out), then a long, soft
        // fade (user, 2026-12-03: "shorter, less curved corners and stronger edge blur where it's mostly only fully
        // frosted where the text is")
        x: row.x + 12
        width: Math.max(0, row.width - 24)
        height: 16
        radius: 4
        fade: 34
        anchors.verticalCenter: row.verticalCenter
    }

    Rectangle {
        anchors.fill: parent
        anchors.topMargin: 4          // clear of the strip above (user, 2026-10-01: its top looked cut off)
        radius: 10
        visible: root.bed && Theme.bedAlpha > 0 && !Theme.liquid
        color: Theme.bed
    }
    // The selected stage as a raised key (user, 2026-11-29, picked in prototypes/stagetab_lab: "Raised"):
    // the field colour with a hairline edge, like a segmented control. It was an accent pill at 16 %, a
    // glowing 3 px bar and bold all at once -- busy, and a light accent thinned over a dark ground came
    // out murky (Citron's lemon read khaki).
    // Under Liquid Glass (user, 2026-12-02): the key lies OVER the labels and bends them like a lens (the
    // labels, drawn into labelsSrc, refracted with the backdrop), and it can be dragged across the stages --
    // let go and it settles on the stage under it and opens that stage.
    readonly property bool liquidKey: Theme.liquid
    // nothing here answers while a popout is open over the window (user, 2026-12-04: a click on the theme popout
    // picked the Inpainting engine under it); the hover menu, a popup of this bar's own, still does
    // in a modal popup of its own (the project list's Movies / TV Shows; user, 2026-12-05: "movies and tv shows are
    // both unclickable"): live while a modal is open, as PathBox's `modal` -- a page's strip stays dead under one
    property bool modal: false
    readonly property bool pointerLive: !Theme.modalOpen || modal
    ShaderEffectSource {
        id: labelsSrc
        sourceItem: root.liquidKey ? row : null
        hideSource: false
        visible: false
    }
    property real dragX: 0
    property real grabDX: 0
    readonly property bool keyDragging: keyDrag.active
    // the tab whose middle is nearest x (in this bar)
    function tabAt(x) {
        let best = null, bestD = 1e9
        for (let i = 0; i < repeater.count; ++i) {
            const t = repeater.itemAt(i)
            if (!t || !t.enabled) continue
            const d = Math.abs(t.x + t.width / 2 - x)
            if (d < bestD) { bestD = d; best = t }
        }
        return best
    }
    readonly property Item dragTab: keyDragging ? tabAt(dragX + pill.width / 2) : null
    Rectangle {
        id: pill
        objectName: "stageKey"
        visible: !root.subStyle
        z: root.liquidKey ? 2 : 0                 // Liquid Glass: over the labels (it draws them bent)
        x: root.keyDragging ? root.dragX : restX
        // where it rests, and how much it is moving (user, 2026-12-05: "increase the bend effect on the glass
        // sliders, but when they're static on a stage they dont bend the text at all"): 1 held or a tab's
        // half-width away, easing to 0 as the spring settles -- no frame of its own, it follows x
        readonly property real restX: root.currentTab ? root.currentTab.x + root.keyInset : 0
        readonly property real motion: Math.max(lift, root.keyDragging ? 1 : Math.min(1, Math.max(0, Math.abs(x - restX) - 0.5) / 30))
        // lifted the moment it is grabbed (user, 2026-12-05: "bend the text immediately upon grabbing it, as if
        // you were lifting the glass to move it"): the press, not the drag -- a drag only starts once the pointer
        // has moved past the threshold. Eased in quickly; 0 at once under Theme.calm.
        property real lift: keyHold.active && !Theme.calm ? 1 : 0
        Behavior on lift { NumberAnimation { duration: Theme.dur(120); easing.type: Easing.OutCubic } }
        width: root.keyDragging && root.dragTab ? root.dragTab.width - 2 * root.keyInset
             : root.currentTab ? root.currentTab.width - 2 * root.keyInset : 0
        y: root.keyTop
        height: root.height - 2 * root.keyTop
        radius: 7
        // a little of the accent (user, 2026-11-29): a touch in the face, more in the edge -- opaque mixes,
        // not the accent at low alpha, so a light accent over a dark ground doesn't turn murky
        color: Theme.liquid ? "transparent" : Theme.mix(Theme.field, Theme.accent, 0.07)
        border.width: Theme.liquid ? 0 : Theme.hairline
        border.color: Theme.mix(Theme.field, Theme.accent, 0.55)
        // under Liquid Glass the key is a drop of glass with a touch of the accent
        LiquidGlass {
            z: -1
            variant: "clear"
            // over the frosted band: frosted all through, so dragged anywhere along the row it never shows the
            // sharp backdrop texture under the band (user, 2026-12-03)
            frostSet: tabFrost.visible ? 1 : -1
            radius: pill.height / 2                                       // a capsule (Apple's)
            margin: 8
            // clear, not white (user, 2026-12-03: "make the glass grabber transparent not white"): no veil, no
            // sheen, no tint -- just the rim and the bend
            tint: Theme.liquidNeutral
            tintAmount: 0
            veilSet: 0
            sheenSet: 0
            // ...and no ink guard (user, 2026-12-04: "the grabbable glass should be not tinted"): it kept the
            // glass light under the dark labels -- a milky white over the band
            inkGuard: 0
            // the label under it unmagnified, unbowed (user, 2026-12-04: "it should only bend when the glass isnt
            // centered on it"); at rest not bent at all. Held or moving (user, 2026-12-05): a MILD warp across
            // more of the face, with coloured fringes -- "too strong, just want to see mild warp on the text with
            // colored fringes" (a 36 px rim at 2.2x refraction with the press spring squashed the label to dots)
            // -- but the wide rim's roundness and light kept ("i did like the extra roundedness on the glass with
            // the lighting"): the rim 12 -> 36 px, its refraction halved (the bend grows with the rim's width), a
            // small lens curve, the red / blue split at its fullest
            magnify: 0
            // the text stretched a little more (user, 2026-12-05): 70 % of the rest refraction, twice the curve
            refraction: look.refraction * (1 - 0.3 * pill.motion)
            bevel: look.bevel + 24 * pill.motion
            curve: (look.curve + 0.3) * pill.motion
            // fringes, not a rainbow (user, 2026-12-05: "too much color warp now" at 1.0): 0.15 -> 0.45
            dispersion: look.dispersion + 0.3 * pill.motion
            overlayBend: pill.motion
            overlaySource: root.liquidKey ? labelsSrc : null
            ink: root.ink                  // the labels it bends: the backdrop's ink on the stage strip
            overlayItem: root.liquidKey ? row : null
        }
        DragHandler {
            id: keyDrag
            objectName: "stageKeyDrag"
            enabled: root.liquidKey && root.pointerLive
            target: null
            yAxis.enabled: false
            cursorShape: Qt.ClosedHandCursor
            function here() { return root.mapFromItem(null, centroid.scenePosition.x, centroid.scenePosition.y) }
            onActiveChanged: {
                if (active) {
                    root.grabDX = here().x - pill.x
                    root.dragX = pill.x
                } else {
                    const t = root.tabAt(root.dragX + pill.width / 2)
                    if (t && t.index !== root.currentIndex) {
                        hoverMenu.close()
                        root.currentIndex = t.index
                        root.activated(t.index)
                    }
                }
            }
            onCentroidChanged: if (active)
                root.dragX = Math.max(0, Math.min(row.width - pill.width, here().x - root.grabDX))
        }
        // the hold: a passive watch of the press on the key (it takes nothing from the drag or the tabs' clicks)
        PointHandler {
            id: keyHold
            objectName: "stageKeyHold"
            enabled: root.liquidKey && root.pointerLive
            acceptedButtons: Qt.LeftButton
        }
        HoverHandler { enabled: root.liquidKey && root.pointerLive; cursorShape: Qt.OpenHandCursor }
        Behavior on x { enabled: !Theme.calm && !root.keyDragging; SpringAnimation { spring: 3.2; damping: 0.28; epsilon: 0.05 } }
        Behavior on width { enabled: !Theme.calm; SpringAnimation { spring: 3.2; damping: 0.28; epsilon: 0.05 } }
    }
    // the key's (and the hover pill's) inset from the tab's sides and from the strip's top / foot
    // under Liquid Glass the key is a little larger than the label's tab (user, 2026-12-03: "make the glass
    // hovering over them a bit larger"): flush with the tab's sides, 4 from the strip's top and foot
    readonly property real keyInset: Theme.liquid ? 0 : 4
    readonly property real keyTop: Theme.liquid ? 4 : 7

    Rectangle {
        id: dot
        objectName: "subTabDot"
        visible: root.subStyle && !!root.currentTab
        width: 6
        height: 6
        radius: 3
        x: root.currentTab ? root.currentTab.x + root.currentTab.width / 2 - 3 : 0
        y: root.height - 6
        color: Theme.accent
        Behavior on x { enabled: !Theme.calm; SpringAnimation { spring: 2.6; damping: 0.26; epsilon: 0.05 } }
        layer.enabled: visible
        layer.effect: MultiEffect {
            shadowEnabled: true
            shadowColor: Theme.accent
            shadowBlur: 0.8
            shadowOpacity: 1.0
            shadowVerticalOffset: 0
        }
    }

    Row {
        id: row
        height: parent.height
        spacing: 2
        Repeater {
            id: repeater
            model: root.model
            property int built: 0
            onItemAdded: built = built + 1
            onItemRemoved: built = Math.max(0, built - 1)
            Item {
                id: tab
                required property int index
                required property var modelData
                readonly property bool current: index === root.currentIndex
                // a sub-tab keeps room for its label bold and full size, so nothing beside it moves
                width: (root.subStyle ? fullWidth.width : content.implicitWidth) + 32
                TextMetrics {
                    id: fullWidth
                    text: Tr.t(root.label(tab.modelData))
                    font.family: Theme.stageTabFont
                    font.pixelSize: Theme.tabSize + 1
                    font.weight: Font.Bold
                }
                height: row.height

                Rectangle {
                    objectName: "tabHoverPill"
                    anchors.fill: parent
                    anchors.topMargin: root.keyTop
                    anchors.bottomMargin: root.keyTop
                    anchors.leftMargin: root.keyInset
                    anchors.rightMargin: root.keyInset
                    radius: 7
                    color: Theme.hover
                    // none under Liquid Glass (user, 2026-12-04: "remove the more square like shape when hovering
                    // over other stages, only make the text grow"): there the label grows instead
                    opacity: hover.hovered && !tab.current && !root.subStyle && !Theme.liquid ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: Theme.dur(160) } }
                }

                Row {
                    id: content
                    anchors.centerIn: parent
                    anchors.verticalCenterOffset: root.subStyle ? -2 : 0
                    scale: tab.current ? 1.0
                         : root.subStyle ? (hover.hovered ? root.hoverScale : root.restScale)
                         : Theme.liquid ? (hover.hovered ? root.liquidHoverScale : root.liquidRestScale)
                         : 1.0
                    Behavior on scale { NumberAnimation { duration: Theme.dur(Theme.liquid ? 160 : 60); easing.type: Easing.OutCubic } }
                    spacing: 6
                    // "1." plain (user, 2026-09-26; it was a disc filled with the accent).
                    // Solid ink, every tab; the current one is told by weight alone
                    // (user, 2026-10-01): see-through grey text read as grey with a
                    // thin light rim over glass. Disabled: the faint ink, not opacity
                    // (that made it see-through again).
                    // a stage's place in dots, one per stage, laid out like a die (user, 2026-12-03: "1." .. "4."
                    // became one dot for Depth Map, a pair side by side for Splatting, a triangle for Inpainting,
                    // a square for Merging): every dot the same size (~3 px: 4.2 was too big), two rows of
                    // them no taller than the capitals beside them, centred on the capitals
                    Item {
                        id: dotsBox
                        objectName: "tabNumber"
                        readonly property int dots: tab.index + 1
                        readonly property real capH: capMetrics.tightBoundingRect.height
                        readonly property real dot: capH * 0.3                // ~3 px at the tab size
                        readonly property real gap: capH * 0.16
                        readonly property real step: dot + gap
                        // each dot's centre, in dot steps from the shape's top-left
                        readonly property var spots: dots === 1 ? [[0, 0]]
                            : dots === 2 ? [[0, 0], [1, 0]]
                            : dots === 3 ? [[0.5, 0], [0, 1], [1, 1]]
                            : [[0, 0], [1, 0], [0, 1], [1, 1]]
                        readonly property real shapeW: dots === 1 ? dot : dot + step
                        readonly property real shapeH: dots <= 2 ? dot : dot + step
                        visible: root.numbered && (root.numberedCount < 0 || tab.index < root.numberedCount)
                        anchors.verticalCenter: parent.verticalCenter
                        width: shapeW
                        height: label.height
                        TextMetrics {
                            id: capMetrics
                            text: Tr.t("H")
                            font.family: Theme.stageTabFont
                            font.pixelSize: Theme.tabSize + 1
                        }
                        Item {
                            objectName: "tabDots"
                            width: dotsBox.shapeW
                            height: dotsBox.shapeH
                            y: label.baselineOffset - dotsBox.capH / 2 - height / 2
                            Repeater {
                                model: dotsBox.spots
                                Rectangle {
                                    required property var modelData
                                    x: modelData[0] * dotsBox.step
                                    y: modelData[1] * dotsBox.step
                                    width: dotsBox.dot
                                    height: dotsBox.dot
                                    radius: dotsBox.dot / 2
                                    color: tab.enabled ? root.ink : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                                }
                            }
                        }
                    }
                    Text {
                        id: label
                        anchors.verticalCenter: parent.verticalCenter
                        // v1 app_fonts: Bahnschrift caps; the current tab Bold
                        text: Tr.t(root.label(tab.modelData))
                        color: !tab.enabled ? Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                               : !root.subStyle || tab.current ? root.ink
                               : Theme.mix(Theme.surface, Theme.fgIn(typeof parent !== "undefined" ? parent : null), hover.hovered ? root.restInk + 0.35 : root.restInk)
                        font.family: Theme.stageTabFont
                        font.pixelSize: Theme.tabSize + 1
                        font.weight: tab.current && !Theme.liquid ? Font.Bold : Font.Normal
                        Behavior on color { ColorAnimation { duration: Theme.dur(root.subStyle ? 60 : 200) } }
                    }
                }

                HoverHandler {
                    id: hover
                    enabled: root.pointerLive
                    cursorShape: Qt.PointingHandCursor
                    onHoveredChanged: {
                        if (hovered && root.menus[tab.index]) hoverMenu.openFor(tab)
                        else hoverMenu.check()
                    }
                }
                TapHandler {
                    enabled: root.pointerLive
                    onTapped: {
                        hoverMenu.close()
                        root.currentIndex = tab.index
                        root.activated(tab.index)
                    }
                }
                // the handler's own state, not a copy: a copy could still be the old value inside the change
                readonly property alias hovered: hover.hovered
            }
        }
    }

    // The drop-down under a tab with a menu. Opens a moment after the pointer arrives (a pass across the
    // strip opens nothing) and closes a moment after it has left both the tab and the list, so the pointer
    // can travel from one to the other.
    Popup {
        id: hoverMenu
        objectName: "tabHoverMenu"
        property var tab: null            // a tab delegate: its own `hovered` is read (an Item-typed one hides it)
        property int tabIndex: -1
        readonly property var items: tabIndex >= 0 ? (root.menus[tabIndex] || []) : []
        parent: tab || root
        x: 0
        y: (tab ? tab.height : root.height) - 4
        padding: 5
        modal: false
        focus: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
        transformOrigin: Popup.Top
        // under Liquid Glass it is frosted glass over the window, as the tooltips are (user, 2026-12-03): the
        // window's picture is made only while one shows (Theme.tipsShowing, Main's pageGlassOn)
        // counted while shown, and let go if destroyed while shown (user, 2026-12-06): a tip whose owner went
        // while it showed (a row rebuilt on a clip load) kept the count up for good -- the window's glass picture
        // stayed on, and its layer cut the whole Glasses-Free 3D picture out until a restart
        property bool tipCounted: false
        onVisibleChanged: if (visible !== tipCounted) { tipCounted = visible; Theme.tipsShowing = Math.max(0, Theme.tipsShowing + (visible ? 1 : -1)) }
        Component.onDestruction: if (tipCounted) Theme.tipsShowing = Math.max(0, Theme.tipsShowing - 1)

        function openFor(t) {
            closeTimer.stop()
            if (opened && tab === t) return
            tab = t
            tabIndex = t.index
            openTimer.restart()
        }
        // the pointer moved: close once it is on neither the tab nor the list
        function check() {
            if ((tab && tab.hovered) || listHover.hovered) closeTimer.stop()
            else { openTimer.stop(); if (opened) closeTimer.restart() }
        }
        Timer { id: openTimer; interval: root.menuDelay; onTriggered: if (hoverMenu.tab && hoverMenu.tab.hovered) hoverMenu.open() }
        Timer { id: closeTimer; interval: 220; onTriggered: hoverMenu.close() }

        enter: PopIn { fromScale: 0.92; ms: 260 }
        exit: PopOut {}

        background: Rectangle {
            PopupGrain { radius: 10; visible: !menuGlass.visible }   // the window's film grain
            radius: menuGlass.visible ? 18 : 10                      // the tooltips' round corners
            color: menuGlass.visible ? "transparent" : Theme.field
            border.width: menuGlass.visible ? 0 : 1
            border.color: Theme.borderStrong
            LiquidGlass { id: menuGlass; objectName: "tabMenuGlass"; z: -1; variant: "tip"; useWindow: true
                          radius: parent.radius; margin: 10; hoverable: false; inkGuard: 0 }
            layer.enabled: !menuGlass.visible
            layer.effect: MultiEffect {
                shadowEnabled: true
                shadowColor: "#000000"
                shadowBlur: 0.9
                shadowOpacity: Theme.isDark ? 0.55 : 0.2
                shadowVerticalOffset: 6
            }
        }

        contentItem: Column {
            HoverHandler { id: listHover; onHoveredChanged: hoverMenu.check() }
            Repeater {
                model: hoverMenu.items
                Rectangle {
                    id: rowItem
                    objectName: "tabMenuItem"
                    required property int index
                    required property string modelData
                    width: Math.max(200, rowLabel.implicitWidth + 28)
                    height: 32
                    radius: 6
                    color: rowHover.hovered ? Theme.alpha(Theme.accent, 0.16) : "transparent"
                    Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
                    // no tick for the one last used (user, 2026-10-25: "i don't think theres any use case for it")
                    Text {
                        id: rowLabel
                        x: 14
                        anchors.verticalCenter: parent.verticalCenter
                        text: Tr.t(rowItem.modelData)
                        color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                        font.family: Theme.bodyFont
                        font.pixelSize: Theme.bodySize
                    }
                    HoverHandler { id: rowHover; cursorShape: Qt.PointingHandCursor }
                    // a MouseArea, not a TapHandler: it takes the press, so the click never also reaches what lies
                    // under the list (Depth Map's own sub tabs sit right below it: picking DepthCrafter also
                    // tapped the VDA tab beneath, 2026-12-03)
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            const i = hoverMenu.tabIndex
                            hoverMenu.close()
                            root.menuPicked(i, rowItem.index)
                        }
                    }
                }
            }
        }
    }
}
