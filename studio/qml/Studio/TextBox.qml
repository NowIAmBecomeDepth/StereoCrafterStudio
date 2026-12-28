import QtQuick
import QtQuick.Controls.Basic
import Studio

// A compact text/number box bound to one settings key.
//
// It writes back on Enter or when focus leaves, never per keystroke, so a
// half-typed "-" never reaches the settings. The controller coerces the value
// and refuses one that will not parse (fieldRejected); the box then shakes and
// shows the last good value again.
TextField {
    id: box
    property var store: null
    property string key: ""
    property var owner: null          // the stage controller, for fieldRejected
    property bool numeric: true
    property int boxWidth: 110

    // one of the folders the stage's chapter picker fills: tagged when it lies in
    // another project (ForeignFolderTag, 2026-11-12). Read once; numbers never are.
    readonly property bool projectField: !numeric && !!owner && key !== "" && typeof Shell !== "undefined"
                                         && Shell.projectFieldKeys(owner).indexOf(key) >= 0
    // the stage's Output after an Import from a job outside the chapters, left empty or on a
    // chapter's folder (2026-11-21): highlighted until a folder is set or a chapter picked
    property bool checkOutput: false
    function lookCheck() { checkOutput = projectField && Shell.outputToCheck(owner) === key }
    Component.onCompleted: lookCheck()
    Connections {
        target: box.projectField ? Shell : null
        ignoreUnknownSignals: true
        function onOutputCheckChanged() { box.lookCheck() }
    }

    implicitWidth: boxWidth
    implicitHeight: Theme.rowHeight
    width: boxWidth
    leftPadding: 10
    rightPadding: foreignTag.item && foreignTag.item.visible ? foreignTag.item.width + 14 : 10
    verticalAlignment: TextInput.AlignVCenter
    color: enabled ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
    selectionColor: Theme.alpha(Theme.accent, 0.45)
    selectedTextColor: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
    font.family: Theme.bodyFont
    font.pixelSize: Theme.bodySize
    selectByMouse: true
    inputMethodHints: numeric ? Qt.ImhFormattedNumbersOnly : Qt.ImhNone
    text: store && key ? String(store[key]) : ""

    function commit() {
        if (!store || !key) return
        const current = String(store[key])
        if (text !== current) store[key] = numeric ? text.trim() : text
    }
    onEditingFinished: commit()

    Connections {
        target: box.owner
        ignoreUnknownSignals: true
        function onFieldRejected(k) { if (k === box.key) shake.restart() }
    }

    Loader {
        id: foreignTag
        active: box.projectField
        x: box.width - width - 6
        anchors.verticalCenter: parent.verticalCenter
        sourceComponent: ForeignFolderTag {
            path: box.store && box.key ? String(box.store[box.key]) : ""
            owner: box.owner
            live: box.visible
        }
    }

    background: Rectangle {
        radius: Theme.innerRadius
        // under Liquid Glass: frosted glass, always readable (the "field" glass below)
        color: box.checkOutput ? Theme.alpha(Theme.warning, 0.10) : fieldGlass.visible ? "transparent" : Theme.field
        LiquidGlass { id: fieldGlass; z: -1; variant: "field"; radius: Theme.innerRadius; hoverable: false }
        border.width: box.activeFocus || box.checkOutput ? 1.5 : 1
        border.color: box.activeFocus ? Theme.accent
                    : (box.checkOutput ? Theme.warning : (hover.hovered ? Theme.borderStrong : Theme.border))
        opacity: box.enabled ? 1 : Theme.dim(0.55)
        Behavior on border.color { ColorAnimation { duration: Theme.dur(160) } }
        HoverHandler { id: hover; cursorShape: Qt.IBeamCursor }
    }
    transform: Translate { id: shift }
    SequentialAnimation {
        id: shake
        NumberAnimation { target: shift; property: "x"; to: -7; duration: Theme.dur(45) }
        NumberAnimation { target: shift; property: "x"; to: 6; duration: Theme.dur(70) }
        NumberAnimation { target: shift; property: "x"; to: -4; duration: Theme.dur(70) }
        NumberAnimation { target: shift; property: "x"; to: 0; duration: Theme.dur(60) }
    }
}
