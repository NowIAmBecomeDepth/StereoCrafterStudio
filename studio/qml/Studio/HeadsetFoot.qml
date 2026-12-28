import QtQuick
import QtQuick.Layouts
import Studio

// The foot of the headset's controls (StereoControlsWindow `headset`): how big and how far the screen is, what is round
// it, and the divergence readout (studio/quest_display.py). Loaded only there: `Quest` is always there.
Section {
    id: foot
    objectName: "headsetFoot"
    slim: true
    property real farPct: -1
    readonly property var numbers: Quest.readout(farPct, Quest.screenWidth, Quest.screenDistance, Quest.ipd,
                                                 Quest.frameWidth, Quest.ipdMeasured)
    // what can be round the screen, with its picture (skies/, from quest_render itself)
    readonly property var backgrounds: [
        { key: "black", name: "Black" },
        { key: "midnight-blue", name: "Midnight Blue" },
        { key: "violet-tide", name: "Violet Tide" },
        { key: "ember-glow", name: "Ember Glow" },
        { key: "teal-drift", name: "Teal Drift" },
        { key: "silk-ribbon", name: "Silk Ribbon" },
        { key: "passthrough", name: "Passthrough" }
    ]
    component Quiet: Text {
        color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
    }

    // side by side where there is room, else one over the other
    GridLayout {
        id: rows
        objectName: "headsetFootRows"
        Layout.fillWidth: true
        columns: screenRow.implicitWidth + backRow.implicitWidth + columnSpacing <= foot.width - 40 ? 2 : 1
        columnSpacing: 24
        rowSpacing: 8
        RowLayout {
            id: screenRow
            spacing: 8
            Quiet { text: Tr.t("Screen:") }
            AccentButton { objectName: "headsetMonitor"; text: "Monitor"; kind: "outline"; onClicked: Quest.preset("monitor") }
            AccentButton { objectName: "headsetTv"; text: "TV"; kind: "outline"; onClicked: Quest.preset("tv") }
            AccentButton { objectName: "headsetTheater"; text: "Theater"; kind: "outline"; onClicked: Quest.preset("theater") }
            AccentButton { objectName: "headsetRecenter"; text: "Recenter"; kind: "tonal"; onClicked: Quest.recenter() }
            // (later: it hides the window its own click is in)
            AccentButton {
                objectName: "headsetEnd"; text: "End VR Preview"; kind: "danger"
                onClicked: Qt.callLater(Quest.end)
                HoverTip { tip: "Closes the headset session, frees the graphics memory it used and puts the preview back on the view it had. Pick Meta Quest again to go back in." }
            }
        }
        RowLayout {
            id: backRow
            Layout.alignment: rows.columns === 2 ? Qt.AlignRight : Qt.AlignLeft
            spacing: 8
            Quiet { text: Tr.t("Background:") }
            Text {
                objectName: "headsetBackgroundName"
                // as wide as the longest name, so the pictures stay put
                Layout.preferredWidth: widest.width
                text: Tr.t((foot.backgrounds.find(b => b.key === Quest.surround) || foot.backgrounds[0]).name)
                color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont
                font.pixelSize: Theme.bodySize
                Item {
                    id: widest
                    visible: false
                    width: { let w = 0; for (let i = 0; i < names.count; ++i) { const t = names.itemAt(i); if (t) w = Math.max(w, t.implicitWidth) } return Math.ceil(w) }
                    Repeater { id: names; model: foot.backgrounds; Quiet { required property var modelData; text: Tr.t(modelData.name) } }
                }
            }
            Repeater {
                model: foot.backgrounds
                delegate: Rectangle {
                    id: tile
                    required property var modelData
                    objectName: "headsetBackground_" + modelData.key
                    readonly property bool picked: Quest.surround === modelData.key
                    implicitWidth: 58; implicitHeight: 34
                    radius: 8
                    color: modelData.key === "black" ? "#000000" : Theme.trough
                    Image {
                        anchors.fill: parent
                        visible: tile.modelData.key !== "black" && tile.modelData.key !== "passthrough"
                        source: visible ? Qt.resolvedUrl("skies/" + tile.modelData.key + ".png") : ""
                        sourceSize: Qt.size(174, 102)
                    }
                    // Passthrough: an eye
                    Text {
                        anchors.centerIn: parent
                        visible: tile.modelData.key === "passthrough"
                        text: Theme.icon.view
                        color: Theme.fg
                        font.family: Theme.iconFont
                        font.pixelSize: 16
                    }
                    Rectangle {
                        anchors.fill: parent
                        radius: parent.radius
                        color: "transparent"
                        border.width: tile.picked ? 2 : 1
                        border.color: tile.picked ? Theme.accent : tileHover.hovered ? Theme.fg : Theme.borderStrong
                    }
                    HoverHandler { id: tileHover; cursorShape: Qt.PointingHandCursor }
                    // picked again (Passthrough refused): tried again
                    TapHandler { onTapped: Quest.setSurround(tile.modelData.key) }
                    HoverTip { tip: tile.modelData.name }
                }
            }
        }
    }

    // the divergence readout: how far behind the screen the eyes can follow at this size
    RowLayout {
        Layout.fillWidth: true
        spacing: 12
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 2
            Text {
                objectName: "headsetScreenSize"
                text: Tr.t(foot.numbers.size || "")
                color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont
                font.pixelSize: Theme.smallSize
                font.features: { "tnum": 1 }
            }
            Text {
                objectName: "headsetReadout"
                Layout.fillWidth: true
                text: Tr.t(foot.numbers.screen || "")
                color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont
                font.pixelSize: Theme.smallSize
                font.features: { "tnum": 1 }
                wrapMode: Text.WordWrap
            }
            Text {
                objectName: "headsetVerdict"
                Layout.fillWidth: true
                visible: text !== ""
                text: Tr.t(foot.numbers.clip || "")
                color: foot.numbers.verdict === "diverges" ? Theme.danger
                     : foot.numbers.verdict === "close" ? Theme.warning : Theme.success
                font.family: Theme.bodyFont
                font.pixelSize: Theme.smallSize
                font.features: { "tnum": 1 }
                wrapMode: Text.WordWrap
            }
            Text {
                objectName: "headsetSurroundNote"
                Layout.fillWidth: true
                visible: text !== ""
                text: Tr.t(Quest.surroundNote)
                color: Theme.warning
                font.family: Theme.bodyFont
                font.pixelSize: Theme.smallSize
                wrapMode: Text.WordWrap
            }
        }
        Text {
            objectName: "headsetMouseHint"
            Layout.alignment: Qt.AlignTop
            text: Tr.t(Quest.mouseFree ? "Mouse free until the headset comes off and on"
                                                : "Esc lets the mouse leave this window")
            color: Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: Theme.smallSize
            elide: Text.ElideRight
            Layout.maximumWidth: 260
        }
    }
}
