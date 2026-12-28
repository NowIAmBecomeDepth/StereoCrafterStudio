import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Studio

// The compact Progress foot of the Depth Map and Inpainting pages (user, 2026-12-21: "put the vram estimate in the
// loading progress area and when a job starts it can switch to the normal loading info"), drawn by ActionBar when its
// `compact` is on -- the words, times and buttons are ActionBar's:
//
//   [ dial / ring ]  what, and how long            [      Start       ] [...]
//                    [ bar                      ]  [ Stop ][Stop After]
//                    the parts, or the clip's facts
// (the tips, or a TensorRT engine's build, are under its glass: ActionBar)
//
// No job: the VRAM estimate -- the dial, the bar cut by what uses the memory, the list's time or the clicked clip's.
// A job: the chunk ring with its sec/it, the clip's bar and ETAs, in the same room: nothing changes height. After
// it, how it ended stays up until a setting changes or a clip is clicked (ActionBar.resultShown).
ColumnLayout {
    id: foot
    required property var act          // the ActionBar
    readonly property var est: act.estimate
    readonly property bool estimating: act.estimateShown
    readonly property bool timeOnly: !!est && !!est.timeOnly      // the estimate is a time alone (H3): no dial, no VRAM
    readonly property real partsTotal: !est ? 0 : timeOnly ? est.parts.reduce((a, p) => a + p.seconds, 0) : Math.max(est.card, est.total)
    readonly property bool stats: act.statsStage !== ""
    property alias buttonSlot: slot
    readonly property color ink: Theme.fgIn(foot)
    readonly property color muted: Theme.fgMutedIn(foot)
    readonly property color stateColor: !est ? Theme.accent : est.fit === "over" ? Theme.danger
                                        : est.fit === "tight" ? Theme.warning : Theme.accent
    // the dial's own colours for its parts (VramDial.partColor)
    function partColor(i) { return i === 1 ? Qt.lighter(stateColor, 1.55) : i === 2 ? Qt.darker(stateColor, 1.7) : stateColor }
    // the dial's and the ring's: one size, so a job starting moves nothing. 72 had "100%" on the ring (user, 2026-12-23)
    readonly property int dialSize: 88
    spacing: 4

    component Line: Text {
        color: foot.ink
        font.family: Theme.bodyFont
        font.pixelSize: Theme.smallSize + 1
        font.features: { "tnum": 1 }
        elide: Text.ElideRight
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 16

        Item {
            implicitWidth: foot.dialSize
            implicitHeight: foot.dialSize
            Layout.alignment: Qt.AlignVCenter
            Loader {
                anchors.fill: parent
                active: !!foot.est && !foot.timeOnly
                visible: foot.estimating && !foot.timeOnly
                sourceComponent: VramDial { objectName: "footVramDial"; calc: foot.est; size: foot.dialSize }
            }
            JobRing {
                visible: !foot.estimating || foot.timeOnly
                size: foot.dialSize
                stage: foot.act.statsStage
                owner: foot.act.statsOwner
                plain: !foot.stats
                value: foot.estimating ? 0 : foot.act.total > 0 ? foot.act.done / foot.act.total : 0
                caption: foot.act.passName
            }
        }
        JobRate {
            visible: foot.stats && !foot.estimating
            stage: foot.act.statsStage
            owner: foot.act.statsOwner
            Layout.alignment: Qt.AlignVCenter
            Layout.preferredWidth: 124
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignVCenter
            spacing: 5

            // ---- the estimate ----
            RowLayout {
                visible: foot.estimating
                Layout.fillWidth: true
                spacing: 8
                RowName { objectName: "estTitle"; text: Tr.t((foot.timeOnly ? "Time estimate" : "VRAM estimate") + (foot.est && foot.est.rough ? " (rough)" : "")) }
                Text {
                    objectName: "estFit"
                    visible: !foot.timeOnly
                    text: Tr.t(!foot.est ? "" : foot.est.fit === "over" ? "WON'T FIT" : foot.est.fit === "tight" ? "TIGHT" : "FITS")
                    color: foot.stateColor
                    font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize; font.weight: Font.DemiBold
                    font.letterSpacing: 1.2
                }
                Text {
                    objectName: "estTime"
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignRight
                    elide: Text.ElideMiddle
                    text: Tr.t(!foot.est ? "" : foot.act.estimateClip !== "" ? foot.est.timeText + " for " + foot.act.estimateClip
                        : foot.est.listClips === 0 ? "No clips in Upcoming Jobs"
                        : (foot.est.listClips === foot.est.listUnknown ? "…" : foot.est.timeOf(foot.est.listSeconds))
                          + (foot.est.listClips === 1 ? " for the 1 clip" : " for all " + foot.est.listClips + " clips"))
                    color: foot.ink
                    font.family: Theme.headingFont; font.pixelSize: 15; font.weight: Font.DemiBold
                }
            }
            Item {
                id: partsBar
                objectName: "estBar"
                visible: foot.estimating
                Layout.fillWidth: true
                implicitHeight: 10
                Rectangle { anchors.fill: parent; radius: 5; color: "#3a3b3e" }
                Row {
                    spacing: 2
                    Repeater {
                        model: foot.est ? foot.est.parts : []
                        Rectangle {
                            required property int index
                            required property var modelData
                            height: partsBar.height
                            radius: 3
                            color: foot.partColor(index)
                            width: Math.max(3, (partsBar.width - 4) * (foot.timeOnly ? modelData.seconds : modelData.gb) / Math.max(0.01, foot.partsTotal))
                            HoverTip { tip: modelData.name + ": " + (foot.timeOnly ? foot.est.timeOf(modelData.seconds) : modelData.gb.toFixed(1) + " GB") + "\n\n" + modelData.tip }
                        }
                    }
                }
            }
            RowLayout {
                visible: foot.estimating
                Layout.fillWidth: true
                spacing: 12
                Repeater {
                    model: foot.est ? foot.est.parts : []
                    Row {
                        required property int index
                        required property var modelData
                        spacing: 5
                        Rectangle { width: 8; height: 8; radius: 2; color: foot.partColor(parent.index); anchors.verticalCenter: parent.verticalCenter }
                        Line { text: Tr.t(Tr.t(parent.modelData.name) + " " + (foot.timeOnly ? foot.est.shortTime(parent.modelData.seconds) : parent.modelData.gb.toFixed(1))); color: foot.muted }
                    }
                }
                Line {
                    objectName: "estDetail"
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignRight
                    color: foot.muted
                    text: Tr.t(!foot.est || foot.est.listClips === 0 ? ""
                        : foot.act.estimateClip !== "" ? foot.est.clipDetail
                          + (foot.est.listClips > 1 && foot.est.listClips > foot.est.listUnknown
                             ? "  ·  all " + foot.est.listClips + ": " + foot.est.timeOf(foot.est.listSeconds) : "")
                        : foot.est.listFrameTotal + " frames"
                          + (foot.est.listUnknown > 0 ? " (" + foot.est.listUnknown + " not read yet)" : "")
                          + " · click a clip for its own")
                }
            }

            // ---- the job ----
            RowLayout {
                visible: !foot.estimating
                Layout.fillWidth: true
                spacing: 12
                MorphLabel {
                    objectName: "abStatus"
                    Layout.fillWidth: true
                    clip: true
                    text: foot.act.statusLine
                    color: foot.ink
                    family: Theme.bodyFont
                    pixelSize: Theme.bodySize
                }
                Line {
                    objectName: "batchEtaHeader"
                    visible: foot.act.batchEtaShown
                    text: Tr.t(visible ? foot.act.etaText(foot.act.batchEtaS, foot.act.batchEtaPartial, "Batch") : "")
                    color: foot.act.batchEtaS >= 0 ? foot.ink : Theme.fgFaintIn(foot)
                }
            }
            RowLayout {
                id: clipRow
                visible: !foot.estimating
                Layout.fillWidth: true
                spacing: 10
                readonly property bool mine: foot.stats && foot.act.statsMine
                readonly property bool phased: foot.act.mergePhase !== ""     // Merging: the clip's part running; the ring has the batch
                readonly property bool counted: phased || (foot.stats ? mine && JobStats.chunks > 0 : foot.act.total > 0)
                readonly property real clip: phased ? JobStats.mergePercent / 100 : !foot.stats ? (foot.act.clipPart >= 0 ? foot.act.clipPart : foot.act.total > 0 ? foot.act.done / foot.act.total : 0)
                    : !mine ? 0
                    : foot.act.phase === "render" ? (JobStats.renderTotal > 0 ? JobStats.renderDone / JobStats.renderTotal : 0)
                    : foot.act.phase === "encode" ? 1 : JobStats.fraction
                ShimmerBar {
                    objectName: "clipBar"
                    Layout.fillWidth: true
                    implicitHeight: 10
                    value: clipRow.clip
                    shimmer: false
                }
                Line {
                    objectName: "clipPercent"
                    Layout.preferredWidth: foot.act.phaseStage !== "" ? 116 : 64
                    horizontalAlignment: Text.AlignRight
                    text: Tr.t(!clipRow.counted ? "—" : clipRow.phased ? foot.act.phaseText
                        : foot.act.phase === "render" ? "render " + Math.round(clipRow.clip * 100) + "%"
                        : foot.act.phase === "encode" ? "encode" : Math.round(clipRow.clip * 100) + "%")
                    color: clipRow.counted ? foot.ink : Theme.fgFaintIn(foot)
                }
            }
            RowLayout {
                visible: !foot.estimating
                Layout.fillWidth: true
                spacing: 12
                // the clip in hand (what Current Clip Info listed)
                Line {
                    id: facts
                    objectName: "clipFacts"
                    Layout.fillWidth: true
                    elide: Text.ElideMiddle
                    color: foot.muted
                    text: Tr.t(foot.act.clipFacts.map(f => String(f || "").trim()).filter(f => f !== "" && f !== "N/A").join("  ·  "))
                    HoverTip { tip: facts.truncated ? facts.text : "" }
                }
                Line {
                    objectName: "jobEtaText"
                    readonly property bool own: foot.act.ownClipEta && foot.act.busy
                    readonly property real seconds: own ? foot.act.ownClipEtaSeconds : typeof JobStats !== "undefined" ? JobStats.eta : -1
                    visible: own || foot.stats && foot.act.statsMine
                    text: Tr.t(visible ? foot.act.etaText(seconds, !own && JobStats.etaPartial, "Clip ETA") : "")
                    color: visible && seconds >= 0 ? foot.ink : Theme.fgFaintIn(foot)
                }
            }
        }

        AccentButton {
            visible: !!foot.act.besideAction
            objectName: visible ? foot.act.besideAction.name : ""
            text: visible ? foot.act.besideAction.text : ""
            enabled: visible && foot.act.besideAction.enabled
            kind: "outline"
            Layout.alignment: Qt.AlignVCenter
            onClicked: foot.act.besideAction.run()
            HoverTip { tip: foot.act.besideAction ? foot.act.besideAction.tip || "" : "" }
        }
        Item {
            id: slot                    // ActionBar's own buttons
            implicitWidth: childrenRect.width
            implicitHeight: childrenRect.height
            Layout.alignment: Qt.AlignVCenter
        }
        RowLayout {
            objectName: "abTrailing"
            Layout.alignment: Qt.AlignVCenter
            spacing: 2
            IconButton {
                id: moreBtn
                objectName: "footMore"
                visible: foot.act.moreActions.length > 0
                iconGlyph: Theme.icon.more
                size: 34
                onClicked: moreMenu.opened ? moreMenu.close() : moreMenu.popup(moreBtn, moreBtn.width - moreMenu.width, -moreMenu.height - 6)
                HoverTip { tip: Tr.t("More:") + " " + foot.act.moreActions.map(a => Tr.t(a.text)).join(", ") }
            }
            // never disabled: checking finished clips mid-batch is the point (v1)
            IconButton {
                objectName: "footOutput"
                iconGlyph: Theme.icon.openFolder
                size: 34
                onClicked: foot.act.openOutput()
                HoverTip { tip: "View Output Folder. Works while a batch is still running, so you can check finished clips early." }
            }
            IconButton {
                objectName: "openConsole"
                visible: foot.act.consoleRef !== null
                iconGlyph: Theme.icon.console
                size: 34
                onClicked: foot.act.consoleRef.bringUp()
                HoverTip { tip: "Open Console (Ctrl+`)" }
            }
        }
    }

    StudioMenu {
        id: moreMenu
        objectName: "footMoreMenu"
        Instantiator {
            model: foot.act.moreActions
            delegate: MenuItem {
                required property var modelData
                objectName: modelData.name || ""
                text: modelData.text
                enabled: modelData.enabled === undefined || modelData.enabled
                // shut first, then run: a run that starts a job rebuilds this list, and the item gone before the menu
                // shut itself left the menu open for the whole job (check_merging_phase4)
                onTriggered: { const run = modelData.run; moreMenu.close(); Qt.callLater(run) }
                HoverTip { tip: modelData.tip || "" }
            }
            onObjectAdded: (i, item) => moreMenu.insertItem(i, item)
            onObjectRemoved: (i, item) => moreMenu.removeItem(item)
        }
    }
}
