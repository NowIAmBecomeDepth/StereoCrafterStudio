import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Studio

// Auto Mode, before the finished movie is joined: the scenes that couldn't be converted (user, 2026-12-27), to run
// once more -- so the first finished movie has every scene in 3D -- or to keep in 2D. The run waits meanwhile.
// Closed with Decide Later (or Esc), the page's own panel stays and opens it again.
Popup {
    id: pop
    objectName: "failedScenes"
    property var ac: null
    property var items: []
    readonly property bool working: !!ac && ac.preparingAgain
    signal later()

    parent: Overlay.overlay
    readonly property real roomW: parent ? parent.width : 1280
    readonly property real roomH: parent ? parent.height : 800
    width: Math.min(720, roomW - 48)
    x: Math.round((roomW - width) / 2)
    y: Math.round((roomH - height) / 2)
    padding: 28
    modal: true
    dim: false                                  // the mode's own blur is the dim
    focus: true
    closePolicy: working ? Popup.NoAutoClose : Popup.CloseOnEscape
    onAboutToShow: items = ac ? ac.failedScenes() : []
    onOpened: again.forceActiveFocus()
    onVisibleChanged: Theme.modals = Math.max(0, Theme.modals + (visible ? 1 : -1))
    onClosed: if (ac && ac.askFailed) later()
    enter: Transition { ParallelAnimation {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.dur(160) }
        NumberAnimation { property: "scale"; from: 0.97; to: 1; duration: Theme.dur(220); easing.type: Easing.OutCubic } } }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Theme.dur(120) } }
    Overlay.modal: Item {}
    background: Item {
        GlassFill { radius: 22; tint: Theme.surface; strength: 0.72; blurAmount: 1.0; blurMax: 48 }
        Rectangle { anchors.fill: parent; radius: 22; color: "transparent"; border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.2) }
    }

    contentItem: ColumnLayout {
        spacing: 14
        Text {
            objectName: "failedScenesTitle"
            Layout.fillWidth: true; wrapMode: Text.Wrap
            text: Tr.t(pop.items.length === 1 ? "1 scene isn't in 3D yet" : pop.items.length + " scenes aren't in 3D yet")
            color: Theme.fgIn(pop.contentItem); font.family: Theme.headingFont; font.pixelSize: 22; font.weight: Font.DemiBold
        }
        Text {
            Layout.fillWidth: true; wrapMode: Text.Wrap
            text: Tr.t("Every other scene is done. Run these again before the movie is joined, or keep them in 2D.")
            color: Theme.fgMutedIn(pop.contentItem); font.family: Theme.bodyFont; font.pixelSize: 13
        }
        ListView {
            id: list
            objectName: "failedScenesList"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(contentHeight, Math.max(90, pop.roomH - 330))
            clip: true; spacing: 8
            boundsBehavior: Flickable.StopAtBounds
            model: pop.items
            ScrollBar.vertical: SlimScrollBar { policy: list.contentHeight > list.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
            delegate: Rectangle {
                id: row
                required property var modelData
                width: ListView.view.width - (list.contentHeight > list.height + 1 ? 14 : 0)
                height: Math.max(84, words.implicitHeight + 20); radius: 12
                color: Theme.alpha(Theme.trough, 0.55)
                Rectangle {
                    id: thumb
                    x: 10; anchors.verticalCenter: parent.verticalCenter
                    width: 114; height: 64; radius: 8; clip: true; color: Theme.trough
                    Image {
                        anchors.fill: parent; fillMode: Image.PreserveAspectCrop; asynchronous: true
                        source: row.modelData.source ? "image://clipthumb/h180/" + encodeURIComponent(row.modelData.source) : ""
                    }
                }
                ColumnLayout {
                    id: words
                    anchors { left: thumb.right; right: parent.right; leftMargin: 14; rightMargin: 14; verticalCenter: parent.verticalCenter }
                    spacing: 3
                    Text {
                        Layout.fillWidth: true; elide: Text.ElideRight
                        text: Tr.t("Scene " + row.modelData.number + "  ·  " + row.modelData.stage)
                        color: Theme.fgIn(row); font.family: Theme.bodyFont; font.pixelSize: 13; font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
                        text: Tr.t(row.modelData.error || "It couldn't be converted.")
                        color: Theme.fgMutedIn(row); font.family: Theme.bodyFont; font.pixelSize: 12
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true; Layout.topMargin: 4
            spacing: 10
            AccentButton {
                id: again
                objectName: "failedScenesAgain"
                enabled: !pop.working
                text: pop.working ? "Getting them ready..." : pop.items.length === 1 ? "Run it again" : "Run them again"
                kind: "filled"; iconGlyph: Theme.icon.refresh
                onClicked: pop.ac.runFailedAgain()
            }
            AccentButton {
                objectName: "failedScenesKeep"
                enabled: !pop.working
                text: pop.items.length === 1 ? "Keep it in 2D" : "Keep them in 2D"; kind: "outline"
                onClicked: pop.ac.keepFailedIn2D()
                HoverTip { tip: "Joins the movie now, with these scenes in as their own 2D picture, in step with the sound." }
            }
            Item { Layout.fillWidth: true }
            AccentButton {
                objectName: "failedScenesLater"
                enabled: !pop.working
                text: "Decide later"; kind: "ghost"
                onClicked: pop.close()
            }
        }
    }
}
