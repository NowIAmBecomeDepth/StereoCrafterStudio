import QtQuick
import QtQuick.Controls.Basic
import Studio

// Meta Quest (user, 2026-11-07; studio/quest_display.py): the preview on a movie screen in
// the headset. Tells the hub when the page shows the view face up, keeps it paused while a
// job runs (Theme.calm), and puts a line over the picture saying where the headset stands
// ("Put on your headset."). The picture underneath is the left eye. Fill the picture's area
// with it; it takes no clicks but its End VR Preview button's, which closes the session for good and puts the page
// back on the view it had.
Item {
    id: root
    property string stage: ""
    property bool wanted: false      // the page is showing the view, face up

    readonly property bool hasHub: typeof Quest !== "undefined" && Quest !== null
    readonly property string state_: hasHub ? Quest.state : ""
    readonly property string text: hasHub && wanted ? Quest.message : ""

    // the view each side of the card had before Meta Quest
    readonly property string pre: stage === "merging" ? "merge" : "splat"
    readonly property string front: Shell[pre + "FlipFront"]
    readonly property string back: Shell[pre + "FlipBack"]
    property string frontWas: "Dubois Anaglyph"
    property string backWas: stage === "merging" ? "Blended Image" : "Splat Result"
    onFrontChanged: if (front !== "Meta Quest") frontWas = front
    onBackChanged: if (back !== "Meta Quest") backWas = back
    Connections {
        target: root.hasHub ? Quest : null
        function onEndAsked() {
            if (root.front === "Meta Quest") Shell[root.pre + "FlipFront"] = root.frontWas
            if (root.back === "Meta Quest") Shell[root.pre + "FlipBack"] = root.backWas
        }
    }

    // the trigger pressed on the film in the headset: where on the picture (0..1 across and down)
    signal picked(real x, real y)
    Connections {
        target: root.hasHub ? Quest : null
        function onPicked(stage, x, y) { if (stage === root.stage && root.wanted) root.picked(x, y) }
    }

    onWantedChanged: if (hasHub) Quest.want(stage, wanted)
    Component.onCompleted: {
        if (!hasHub) return
        Quest.calm = Theme.calm
        Quest.want(stage, wanted)
    }
    Component.onDestruction: if (hasHub) Quest.want(stage, false)
    // a job running: the session ends until it's done (nothing may slow a job)
    Connections {
        target: Theme
        function onCalmChanged() { if (root.hasHub) Quest.calm = Theme.calm }
    }

    Rectangle {
        id: banner
        objectName: "questBanner"
        anchors { top: parent.top; horizontalCenter: parent.horizontalCenter; topMargin: 10 }
        width: Math.min(parent.width - 24, row.implicitWidth + 24)
        height: row.implicitHeight + 12
        radius: height / 2
        color: Theme.alpha(Theme.surface, 0.92)
        border.color: Theme.borderStrong
        border.width: 1
        visible: opacity > 0.01
        opacity: root.text !== "" ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(160) } }

        Row {
            id: row
            anchors.centerIn: parent
            spacing: 8
            Rectangle {
                width: 8; height: 8; radius: 4
                anchors.verticalCenter: parent.verticalCenter
                color: root.state_ === "on" ? Theme.success
                     : root.state_ === "error" ? Theme.danger
                     : root.state_ === "paused" ? Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null) : Theme.warning
            }
            Text {
                objectName: "questBannerText"
                text: Tr.t(root.text)
                color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont
                font.pixelSize: Theme.bodySize
                elide: Text.ElideRight
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, root.width - 76 - endBtn.width)
            }
            AccentButton {
                id: endBtn
                objectName: "questEnd"
                text: "End VR Preview"
                kind: "outline"
                onClicked: Quest.end()
                HoverTip { tip: "Closes the headset session, frees the graphics memory it used and puts the preview back on the view it had. Pick Meta Quest again to go back in." }
            }
        }
    }
}
