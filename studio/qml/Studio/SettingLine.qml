import QtQuick
import QtQuick.Layouts
import Studio

// One line of a compact settings card (user, 2026-12-21): the setting's name, its help a tooltip on it, then its
// control right beside it -- not across the card from it.
//
//   fill: the control takes the rest of the line (a slider); else it keeps its own width
RowLayout {
    id: line
    property string title: ""
    property string help: ""
    property bool shown: true
    property bool fill: false
    property int nameWidth: Tr.on ? 118 : 112      // other languages run longer
    default property alias control: slot.data
    visible: shown
    Layout.fillWidth: true
    spacing: 10
    RowName {
        text: Tr.t(line.title)
        Layout.preferredWidth: line.nameWidth
        Layout.maximumWidth: line.nameWidth
        HoverTip { tip: line.help }
    }
    RowLayout {
        id: slot
        Layout.fillWidth: line.fill
        Layout.minimumHeight: Theme.rowHeight + 4
        spacing: 8
    }
    Item { visible: !line.fill; Layout.fillWidth: true; implicitHeight: 1 }
}
