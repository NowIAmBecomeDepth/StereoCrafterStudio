import QtQuick
import QtQuick.Effects
import Studio

// A gold sheen that glides over the V2 sub-tab's label (user, 2026-12-11: "make a gold sheen glide over the text", in
// place of the gold letters and sparkles): the label keeps its own colour; every 2 seconds (user, 2026-12-11) a soft
// band of gold light crosses its glyphs and is gone. It lays itself over the label of tab `index` of the StageTabBar `bar`, as that
// label's child (so it grows and shrinks with it). Between passes nothing is drawn; while a job runs (Theme.calm)
// nothing moves.
Item {
    id: sp
    objectName: "v2Sheen"
    property Item bar: null
    property int index: 1
    property int glide: 1600
    property int rest: 2000 - glide     // a pass starts every 2 s
    readonly property bool playing: cycle.running
    // light lettering (a dark theme's white V2): the pale gold's bright core vanishes on it, so the band turns a deeper
    // gold there (user, 2026-12-11: "kind of hard to see when V2 is white"); a true gold, not amber (user, 2026-12-28: "too orangey")
    readonly property bool lightText: !!label && (0.299 * label.color.r + 0.587 * label.color.g + 0.114 * label.color.b) > 0.6
    readonly property color edgeGold: lightText ? Qt.rgba(0.93, 0.70, 0.16, 1) : Qt.rgba(0.95, 0.76, 0.31, 1)
    readonly property color coreGold: lightText ? Qt.rgba(0.83, 0.60, 0.02, 1) : Qt.rgba(1.0, 0.95, 0.77, 1)
    property Item label: null
    anchors.fill: parent
    visible: !!label
    z: 2

    property real sweep: 0             // the sheen's place: 0 just off the label's left .. 1 just off its right

    function findTab(it) {
        const kids = it.children
        for (let i = 0; i < kids.length; ++i) {
            const k = kids[i]
            if (k.index === sp.index && k.modelData !== undefined && k.current !== undefined) return k
            const r = findTab(k)
            if (r) return r
        }
        return null
    }
    function findLabel(it) {
        const kids = it.children
        for (let i = 0; i < kids.length; ++i) {
            const k = kids[i]
            if (k.contentWidth !== undefined && k.font !== undefined && String(k.text || "") !== "") return k
            const r = findLabel(k)
            if (r) return r
        }
        return null
    }
    function attach() {
        const tab = bar ? findTab(bar) : null
        const l = tab ? findLabel(tab) : null
        if (!l) { if (++tries < 20) retry.start(); return }
        label = l
        parent = l
    }
    property int tries: 0             // the tab may not be there (Beginner mode shows V1 only): give up after 10 s
    Timer { id: retry; interval: 500; onTriggered: sp.attach() }
    Component.onCompleted: Qt.callLater(attach)

    // the label's own glyphs, as the gold's mask
    Text {
        id: mask
        visible: false
        layer.enabled: true
        text: Tr.t(sp.label ? sp.label.text : "")
        font.family: sp.label ? sp.label.font.family : Theme.stageTabFont
        font.pixelSize: sp.label ? sp.label.font.pixelSize : Theme.tabSize + 1
        font.weight: sp.label ? sp.label.font.weight : Font.Normal
        font.letterSpacing: sp.label ? sp.label.font.letterSpacing : 0
        anchors.fill: parent
        verticalAlignment: Text.AlignVCenter
        color: "white"
    }
    // the sheen: a band of gold light, its own width, sliding across a clipped layer the label's size
    Item {
        id: goldFill
        anchors.fill: parent
        visible: false
        clip: true
        layer.enabled: true
        Rectangle {
            readonly property real bandW: Math.max(14, sp.width * 0.7)
            width: bandW
            height: parent.height * 1.6
            anchors.verticalCenter: parent.verticalCenter
            x: -bandW + sp.sweep * (sp.width + bandW)      // sweep 0: just off the left; 1: just off the right
            rotation: 14                                    // a slight slant, as light across a bevel
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: Theme.alpha(sp.edgeGold, 0) }
                GradientStop { position: 0.32; color: Theme.alpha(sp.edgeGold, sp.lightText ? 0.9 : 0.8) }
                GradientStop { position: 0.5; color: sp.coreGold }
                GradientStop { position: 0.68; color: Theme.alpha(sp.edgeGold, sp.lightText ? 0.9 : 0.8) }
                GradientStop { position: 1.0; color: Theme.alpha(sp.edgeGold, 0) }
            }
        }
    }
    MultiEffect {
        objectName: "v2GoldText"
        anchors.fill: parent
        source: goldFill
        maskEnabled: true
        maskSource: mask
        visible: sp.sweep > 0 && sp.sweep < 1           // nothing between passes
    }

    // one glide, then a rest; nothing at all while a job runs
    SequentialAnimation {
        id: cycle
        running: sp.visible && !Theme.calm
        loops: Animation.Infinite
        NumberAnimation { target: sp; property: "sweep"; from: 0; to: 1; duration: sp.glide; easing.type: Easing.InOutSine }
        ScriptAction { script: sp.sweep = 0 }
        PauseAnimation { duration: sp.rest }
        onRunningChanged: if (!running) sp.sweep = 0
    }
}
