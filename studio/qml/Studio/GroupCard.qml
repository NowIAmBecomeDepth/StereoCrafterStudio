import QtQuick
import QtQuick.Layouts
import Studio

// Grouped settings rows (user, 2026-12-03: idea 10 of the Liquid Glass brainstorm, from the mockup in
// prototypes/grouped_rows): one rounded card per group, a hairline between its rows (midway in the gap, inset on
// the left only, as Apple's lists), each row's label on the left and its switch, value or button on the right.
// Put rows straight in it; hidden ones (and empty Repeaters) get no line.
Rectangle {
    id: card
    objectName: "groupCard"
    default property alias rows: col.data
    property alias spacing: col.spacing    // between rows; the hairline sits midway
    property int padX: 16
    property int padY: 10
    Layout.fillWidth: true
    implicitHeight: col.implicitHeight + 2 * padY
    radius: 14
    color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), Theme.isDark ? 0.05 : 0.04)
    border.width: 1
    border.color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.08)

    ColumnLayout {
        id: col
        x: card.padX
        y: card.padY
        width: card.width - 2 * card.padX
        spacing: 18
    }

    // where the lines go: midway between each visible row and the next, in the card
    property var lines: []
    function relayout() {
        const ys = []
        let prev = null
        for (let i = 0; i < col.children.length; ++i) {
            const c = col.children[i]
            if (!c.visible || c.height <= 0) continue
            if (prev) ys.push(Math.round(col.y + (prev.y + prev.height + c.y) / 2))
            prev = c
        }
        if (JSON.stringify(ys) !== JSON.stringify(lines)) lines = ys
    }
    Connections {
        target: col
        function onImplicitHeightChanged() { Qt.callLater(card.relayout) }
        function onWidthChanged() { Qt.callLater(card.relayout) }
    }
    onVisibleChanged: Qt.callLater(relayout)
    Component.onCompleted: Qt.callLater(relayout)
    Repeater {
        model: card.lines
        Rectangle {
            required property var modelData
            objectName: "groupLine"
            x: card.padX
            y: modelData
            width: card.width - card.padX
            height: 1
            color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.08)
        }
    }
}
