import QtQuick
import Studio

// On the page where its controls were, while they are in the Stereo Controls window: Studio's own window can be on
// a screen the full-screen preview doesn't cover, and its empty rails would look broken.
Column {
    id: note
    objectName: "controlsAwayNote"
    signal back()
    spacing: 12
    topPadding: 40
    Text {
        width: note.width
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        text: Tr.t("These controls are in their own window")
        color: Theme.groundInk
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
    }
    AccentButton {
        anchors.horizontalCenter: parent.horizontalCenter
        text: "Bring Them Back"
        kind: "outline"
        onClicked: note.back()
    }
}
