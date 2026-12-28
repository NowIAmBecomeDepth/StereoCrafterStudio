import QtQuick
import QtQuick.Layouts
import Studio

// A settings card's drawer (user, 2026-12-14, V1's Hole Mask: "make the hole mask dropdown more clear to see"; a
// component of its own since 2026-12-21, for the compact Depth Map card too): a bar that reads as a button -- its own
// faint fill and hairline, lighter on hover -- with the drawer's name in the settings' own style (no icon, no hint:
// user, 2026-12-20), Show / Hide and a chevron in a round well; open, its settings below it. A dot beside the name:
// something folded away in here is on.
ColumnLayout {
    id: dr
    property string title: ""
    property string help: ""
    property bool open: false
    property bool inUse: false
    property string headName: ""         // the bar's and its name's objectNames
    property Item inkFrom: null          // the card it lies on, for the text's colour
    default property alias content: body.data
    signal toggled()
    Layout.fillWidth: true
    spacing: 0
    Rectangle {
        id: head
        objectName: dr.headName
        Layout.fillWidth: true
        implicitHeight: 32
        radius: 10
        readonly property color ink: Theme.fgIn(dr.inkFrom || dr)
        color: Theme.alpha(ink, headTap.pressed ? 0.16 : headHover.hovered ? 0.12 : 0.07)
        border.width: 1
        border.color: Theme.alpha(ink, headHover.hovered || dr.open ? 0.35 : 0.2)
        Behavior on color { ColorAnimation { duration: Theme.dur(140) } }
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 12
            anchors.rightMargin: 5
            spacing: 8
            RowName {
                objectName: dr.headName !== "" ? dr.headName.replace(/Head$/, "Title") : ""
                text: Tr.t(dr.title)
                color: head.ink
            }
            Rectangle { visible: dr.inUse; implicitWidth: 7; implicitHeight: 7; radius: 3.5; color: Theme.accent }
            Item { Layout.fillWidth: true }
            Text {
                text: Tr.t(dr.open ? "Hide" : "Show")
                color: head.ink
                font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize + 1; font.weight: Font.Medium
            }
            Rectangle {
                implicitWidth: 22; implicitHeight: 22; radius: 11
                color: Theme.alpha(head.ink, 0.12)
                Icon {
                    anchors.centerIn: parent
                    glyph: Theme.icon.down
                    size: 11
                    color: head.ink
                    rotation: dr.open ? 180 : 0
                    Behavior on rotation { NumberAnimation { duration: Theme.dur(260); easing.type: Easing.OutBack } }
                }
            }
        }
        HoverHandler { id: headHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { id: headTap; onTapped: dr.toggled() }
        HoverTip { tip: dr.help }
    }
    Item {
        id: drawerBody
        Layout.fillWidth: true
        property real reveal: dr.open ? 1 : 0
        Behavior on reveal { NumberAnimation { duration: Theme.dur(280); easing.type: Easing.InOutCubic } }
        implicitHeight: (body.implicitHeight + 10) * reveal
        clip: true
        visible: reveal > 0
        ColumnLayout {
            id: body
            y: 8
            width: parent.width
            opacity: drawerBody.reveal
            spacing: Theme.rowGap
        }
    }
}
