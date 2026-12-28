import QtQuick
import QtQuick.Layouts
import Studio

// Option B's row: name + a line of help on the left, the control in a fixed column on the right,
// a hairline under it unless it is the last of its group
ColumnLayout {
    id: lr
    property string title: ""
    property string hint: ""
    property string help: ""         // the description as a tooltip on the row's name (Mix)
    property bool warnHint: false
    property bool last: false
    property int controlWidth: 330
    property int pad: 7              // above and below the row (the compact cards' 3; user, 2026-12-21)
    default property alias control: slot.data
    Layout.fillWidth: true
    spacing: 0
    RowLayout {
        Layout.fillWidth: true
        Layout.topMargin: lr.pad
        Layout.bottomMargin: lr.pad
        spacing: 18
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 1
            RowName { text: Tr.t(lr.title); Layout.fillWidth: true; Layout.minimumWidth: Math.min(implicitWidth, 140); HoverTip { tip: lr.help } }
            RowHint { text: Tr.t(lr.hint); warn: lr.warnHint; visible: text !== "" }
        }
        Item {
            id: slot
            Layout.fillWidth: true
            Layout.preferredWidth: lr.controlWidth
            Layout.maximumWidth: lr.controlWidth
            Layout.minimumWidth: 180
            Layout.preferredHeight: childrenRect.height
            Layout.alignment: Qt.AlignVCenter
        }
    }
    Rectangle {
        visible: !lr.last
        Layout.fillWidth: true
        implicitHeight: 1
        color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
        opacity: 0.18
    }
}
