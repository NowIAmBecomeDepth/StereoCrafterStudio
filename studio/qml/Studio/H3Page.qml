import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import Studio

// H3: Depth Map's H3 tab (2026-12-22), DVD's page (DvdPage.qml) for H3Depth. DepthCrafterPage loads it.
// "Powered by MiniMax H3" on the status line and the model's name here: the licence asks a product to show it.
//
//   Input Source: one row, shared with DepthCrafter
//   the settings, one card | Upcoming Jobs
//   Progress: the time estimate, or the job (no VRAM estimate: H3 streams from RAM and fills whatever the card has)
Item {
    id: page
    property var prompt: null
    property real sharedPathsHeight: 0     // DepthCrafterPage's shared Input Source (2026-12-03)
    property var consoleRef: null
    readonly property var tips: [
        "A clip of up to about 124 frames fits in one window, so its depth has no joins.",
        "If the depth pulses where two windows meet, try a longer Overlap or a longer Window.",
        "Sparks or rain missing from the map? Set Motion Detail to Fine.",
        "The bar moves as H3 works through each window. Frames are written once a window, so the count is an estimate until then.",
        "H3 needs most of the graphics card and a lot of RAM, so close other heavy programs first."
    ]

    // on the status line's right end while this tab shows (user, 2026-12-22)
    readonly property var credit: ({ text: "H3Depth by Rowan  \u00b7  Powered by MiniMax H3", link: "Support on Ko-fi", url: "https://ko-fi.com/rowan3d" })

    readonly property var h3: H3
    readonly property var st: h3.settings
    readonly property bool idle: !h3.busy
    // the clip so far, over its passes: the depth, the 2x pass when it's on, the encode
    readonly property real clipDone: {
        if (h3.framesTotal <= 0) return 0
        if (h3.upscaling)                  // a finished map's 2x step alone
            return (h3.framesPhase === "read" ? 0 : h3.framesPhase === "2x" ? 0.1 : 0.8)
                   + (h3.framesPhase === "read" ? 0.1 : h3.framesPhase === "2x" ? 0.7 : 0.2) * h3.framesDone / h3.framesTotal
        const f = h3.framesDone / h3.framesTotal, depth = st.two_x ? 0.8 : 0.9
        return h3.framesPhase === "encode" ? 0.97 + 0.03 * f : h3.framesPhase === "check" ? 0.95 + 0.02 * f
             : h3.framesPhase === "joins" ? 0.9 + 0.05 * f : h3.framesPhase === "2x" ? 0.8 + 0.1 * f : depth * f
    }
    readonly property string passWord: h3.framesPhase === "encode" ? "Encoding " : h3.framesPhase === "2x" ? "2x " : h3.framesPhase === "read" ? "Reading "
                                      : h3.framesPhase === "joins" ? "Evening out the joins " : h3.framesPhase === "check" ? "Reading the depth range " : "Depth "

    readonly property real cardWidth: 750        // the settings card, on every engine
    readonly property real listMin: 330
    readonly property int requiredWidth: 36 + cardWidth + Theme.gap + listMin
    readonly property real requiredHeight: content.y + content.implicitHeight + Theme.gap + actionBar.implicitHeight + 12

    component VBox: TextBox { store: page.st; owner: page.h3 }
    component VDrop: Dropdown { store: page.st }
    component VSwitch: CheckFieldSwitch { store: page.st; gapAfter: 18 }
    component Hint: RowHint { color: Theme.fgMutedIn(params) }
    component Caption: Text {
        color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
        wrapMode: Text.WordWrap
        Layout.fillWidth: true
    }
    // a box's usual values, dropped down beside it (DVD's Input Size menu)
    component Presets: AccentButton {
        id: pre
        property string key: ""
        property int usual: 0
        property string tip: ""
        kind: "tonal"
        iconGlyph: Theme.icon.down
        implicitWidth: 34
        onClicked: menu.opened ? menu.close() : menu.popup(pre, 0, pre.height + 4)
        HoverTip { tip: pre.tip }
        StudioMenu {
            id: menu
            Instantiator {
                model: page.h3.choices[pre.key]
                delegate: MenuItem {
                    required property var modelData
                    text: String(modelData) + (modelData === pre.usual ? "  (default)" : "")
                    onTriggered: page.st[pre.key] = modelData
                }
                onObjectAdded: (i, item) => menu.insertItem(i, item)
                onObjectRemoved: (i, item) => menu.removeItem(item)
            }
        }
    }
    function help(k) { return page.h3.help[k] || "" }

    Connections {
        target: page.h3
        function onToast(kind, title, message) { Theme.toast(kind, title, message) }
    }
    function confirm(title, message, yesText, action) {
        page.prompt.ask({
            title: title, message: message,
            buttons: [{ text: yesText, code: 1, kind: "filled" }, { text: "Cancel", code: 0, kind: "ghost" }],
            onDone: (code) => { if (code === 1) action() }
        })
    }

    FolderPicker {
        id: inputFolderDlg
        title: Tr.t("Input: a folder of videos, or a single video")
        allowFiles: true
        fileTypes: ["mp4", "avi", "mov", "mkv", "webm", "flv", "gif"]
        currentFolder: page.st.input_dir_or_file_var
        onAccepted: page.st.input_dir_or_file_var = selectedPath
    }
    FolderPicker {
        id: outputFolderDlg
        title: Tr.t("Output folder")
        currentFolder: Shell.pathToUrl(page.st.output_dir)
        onAccepted: page.st.output_dir = Shell.urlToPath(selectedFolder)
    }
    FileDialog {
        id: loadSettingsDlg
        title: Tr.t("Load Settings File")
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: page.h3.loadSettingsFrom(Shell.urlToPath(selectedFile))
    }
    FileDialog {
        id: saveSettingsDlg
        title: Tr.t("Save Settings As")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "json"
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: page.h3.saveSettingsTo(Shell.urlToPath(selectedFile))
    }

    ColumnLayout {
        id: content
        objectName: "h3Content"
        x: 18
        y: 6
        width: page.width - 36
        spacing: Theme.gap

        // the paths: DepthCrafterPage's shared Input Source (user, 2026-12-03: one set of boxes for DC, VDA and
        // DVD that stays put when the engine changes); this keeps its room
        Item {
            id: inputSourceSection
            objectName: "sharedPathsRoom"
            Layout.fillWidth: true
            implicitHeight: page.sharedPathsHeight
        }

        // the settings, one card (user, 2026-12-21: compact, as DepthCrafter's), and Upcoming Jobs beside it
        Item {
            id: grid
            Layout.fillWidth: true
            implicitHeight: Math.max(params.implicitHeight, 370)
            readonly property real listX: page.cardWidth + Theme.gap

            Section {
                id: params
                objectName: "h3Parameters"
                title: "H3Depth"
                width: page.cardWidth
                height: Math.max(implicitHeight, h3Queue.height)
                enabled: page.idle
                spacing: 5

                RowLayout {
                    objectName: "h3Missing"
                    visible: !page.h3.weightsInstalled
                    Layout.fillWidth: true
                    spacing: 10
                    Caption { text: Tr.t(page.h3.missingText) }
                    AccentButton { objectName: "h3SetUp"; text: "Set Up H3"; kind: "filled"; onClicked: Theme.modelsRequested("h3") }
                }
                Rectangle { visible: !page.h3.weightsInstalled; Layout.fillWidth: true; implicitHeight: 1; color: Theme.fgMutedIn(params); opacity: 0.18 }

                // what matters most in one line, as DepthCrafter's Inference Steps and Size (user, 2026-12-24)
                RowLayout {
                    objectName: "h3Headline"
                    Layout.fillWidth: true
                    spacing: 10
                    RowName { text: Tr.t("Motion Detail"); Layout.preferredWidth: 112; HoverTip { tip: page.help("packing") } }
                    VDrop { objectName: "h3Motion"; key: "packing"; model: page.h3.choices.packing; boxWidth: 150 }
                    Item { Layout.fillWidth: true }
                    RowName { text: Tr.t("Size"); HoverTip { tip: page.help("long_side") } }
                    VBox { objectName: "h3Size"; key: "long_side"; boxWidth: 58 }
                    Presets { objectName: "h3Sizes"; key: "long_side"; usual: 1280; tip: "Sizes for the longer side." }
                    VSwitch { objectName: "h3TwoX"; key: "two_x"; text: "2x Upscale"; help: page.help("two_x"); Layout.leftMargin: 8 }
                }
                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.fgMutedIn(params); opacity: 0.18 }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 30
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.alignment: Qt.AlignTop
                        spacing: Theme.rowGap
                        SettingLine {        // Motion Detail's own, right under it
                            title: "Sensitivity"; help: page.help("sensitivity"); shown: page.st.packing === "Auto"
                            VBox { objectName: "h3Sensitivity"; key: "sensitivity"; boxWidth: 80 }
                        }
                        SettingLine {
                            title: "Window"; help: page.help("window")
                            VBox { objectName: "h3Window"; key: "window"; boxWidth: 80 }
                            Presets { objectName: "h3Windows"; key: "window"; usual: 124; tip: "Window lengths H3 takes, in frames." }
                        }
                        SettingLine {
                            title: "Overlap"; help: page.help("context")
                            VDrop { objectName: "h3Overlap"; key: "context"; model: page.h3.choices.context; boxWidth: 150 }
                        }
                        SettingLine {
                            title: "Handover"; help: page.help("handover")
                            VBox { objectName: "h3Handover"; key: "handover"; boxWidth: 80 }
                        }
                        SettingLine {
                            title: "Max Frames"; help: page.help("process_length")
                            VBox { key: "process_length"; boxWidth: 80 }
                            Hint { text: Tr.t("-1 = all") }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.alignment: Qt.AlignTop
                        spacing: Theme.rowGap
                        SettingLine {
                            title: "Output Format"; nameWidth: 122; help: page.help("output_format")
                            VDrop { objectName: "h3OutputFormat"; key: "output_format"; model: page.h3.choices.output_format; boxWidth: 190 }
                        }
                        SettingLine {
                            title: "Output Suffix"; nameWidth: 122; help: page.help("output_suffix")
                            VBox { key: "output_suffix"; numeric: false; boxWidth: 150 }
                        }
                        SettingLine {
                            title: "Normalise"; nameWidth: 122; help: page.help("normalise_mode")
                            VDrop { objectName: "h3Normalise"; key: "normalise_mode"; model: page.h3.choices.normalise_mode; boxWidth: 150 }
                        }
                        SettingLine {
                            title: "Decay / Buffer"; nameWidth: 122; help: page.help("ema"); shown: page.st.normalise_mode === "EMA"
                            VBox { objectName: "h3Decay"; key: "ema_decay"; boxWidth: 72 }
                            VBox { objectName: "h3Buffer"; key: "ema_buffer"; boxWidth: 72 }
                        }
                        ColumnLayout {
                            objectName: "h3Switches"
                            Layout.topMargin: 4
                            spacing: 4
                            VSwitch { nameWidth: 122; gapAfter: 0; objectName: "h3Spark"; key: "spark_attn"; text: "Spark-Attn"; help: page.help("spark_attn") }
                            VSwitch { nameWidth: 122; gapAfter: 0; objectName: "h3Resume"; key: "move_to_finished"; text: "Resume"; help: page.help("move_to_finished") }
                        }
                    }
                }
            }

            JobQueue {
                id: h3Queue
                objectName: "h3JobQueue"
                compactHead: true
                x: grid.listX
                width: Math.max(0, grid.width - x)
                height: Math.max(grid.height, actionBar.y - Theme.gap - content.y - grid.y)
                source: page.h3.jobClips
                ctl: page.h3
                busy: page.h3.busy
                trustRunning: true
                pickRows: true               // a click on a clip shows its own time in the estimate
                running: page.h3.busy && page.h3.clipName && page.h3.clipName !== "N/A" ? String(page.h3.clipName) : ""
                progress: page.clipDone
                countText: page.h3.progressCount || ""
                // the same, as icon buttons on each row while the window is enlarged (user, 2026-11-25)
                // the still plays its source clip before the job, its depth map after (user, 2026-11-30)
                thumbPlays: true
                thumbPlayLabel: "Play the source clip"
                thumbPlayDoneLabel: "Play the depth map"
                finishedTip: "Right-click one whose map H3 made without 2x Upscale to upscale it."
                rowButtons: [{ id: "play", glyph: Theme.icon.play, tip: "Play the source clip" },
                             { id: "explore", glyph: Theme.icon.openFolder, tip: "Open the source clip in Explorer" },
                             { id: "finished", glyph: Theme.icon.toFolder, tip: "Move to Finished" },
                             { id: "run", glyph: Theme.icon.bolt, tip: "Process This Clip Now" }]
                rowActions: [{ id: "run", text: "Process This Clip Now" }, { id: "test", text: "Test Render" },
                             { id: "finished", text: "Move to Finished" },
                             { id: "up2x", text: "Upscale Map to 2x", manyText: "Upscale %1 Selected Maps to 2x", upscale: true },
                             { id: "send", text: "Send to Splatting", whenDone: true }]
                onRowAction: (id, path) => {
                    if (id === "run") page.h3.startClip(path)
                    else if (id === "test") page.h3.testClip(path)
                    else if (id === "finished") page.h3.jobClips.moveToFinished(path)
                    else if (id === "up2x") page.h3.upscale(upscalePaths(path))
                    else if (id === "send") sendOn(path, page.h3, "splatting", Splatting, 1)
                }
            }
        }
    }

    ActionBar {
        consoleRef: page.consoleRef     // Open Console in the slab's corner (user, 2026-12-05)
        id: actionBar
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 12
        anchors.leftMargin: 18; anchors.rightMargin: 18     // in line with the cards
        tips: page.tips
        compact: true
        // how long the list, or the clicked clip, will take, while no job runs (user, 2026-12-24)
        estimate: est
        pickedPath: h3Queue.pickedPath
        estimateClip: est.picked ? h3Queue.shortName(h3Queue.clipNames[est.pickedIndex] || "") : ""
        estimateSettings: JSON.stringify(est.opts)
        // the clip's and the batch's time left, as DepthCrafter's (user, 2026-12-22; eta.py)
        ownClipEta: true
        ownClipEtaSeconds: page.h3.clipEta
        ownEta: page.h3.batchEtaShown
        ownEtaSeconds: page.h3.batchEta
        etaUnknown: "calculating…"
        passName: page.h3.framesPhase || "depth"
        clipFacts: [page.h3.clipName, page.h3.clipResolution,
                    page.h3.clipFrames && page.h3.clipFrames !== "N/A" ? page.h3.clipFrames + " frames" : ""]
        onOpenOutput: page.h3.openOutputFolder()
        moreActions: runAll.actions
        busy: page.h3.busy
        // the clip's frames, depth then encode (the batch's count is in the status)
        done: page.h3.busy ? page.h3.framesDone : page.h3.progressDone
        total: page.h3.busy ? page.h3.framesTotal : page.h3.progressTotal
        // ...with the pass's speed and its time left (user, 2026-11-01), as the console's progress line
        status: page.h3.busy && page.h3.framesTotal > 0 && page.h3.status.indexOf("Stopping") !== 0
                ? page.passWord + page.h3.framesDone + " / "
                  + page.h3.framesTotal + " frames"
                  + (page.h3.fps > 0 ? "  ·  " + page.h3.fps.toFixed(page.h3.fps < 10 ? 2 : 0) + " fps" : "")
                  + (page.h3.progressCount ? "  ·  clip " + page.h3.progressCount : "")
                : page.h3.status

        AccentButton {
            objectName: "h3Start"
            text: "Start"
            iconGlyph: Theme.icon.play
            enabled: page.idle
            onClicked: page.h3.start()
        }
        AccentButton {
            objectName: "h3Stop"
            text: "Stop"
            kind: "outline"
            enabled: page.h3.busy
            onClicked: (page.prompt ? page.prompt.askStop({ stage: "H3", safeText: "Stop after this clip", safeDetail: "the clip being processed finishes and its map is kept; the rest of the folder is left for the next Start.", onSafe: () => page.h3.stopAfterClip(), onYes: () => page.h3.stop() })
                         : page.h3.stop())
        }
    }
    RunThrough { id: runAll; stage: "depthcrafter_h3"; idle: page.idle; count: h3Queue.clipNames.length - h3Queue.archivedCount }
    DepthEstimate {
        id: est
        objectName: "h3Estimate"
        engine: "h3"
        pricer: page.h3
        timeOnly: true
        st: page.st
        queue: h3Queue
        busy: page.h3.busy
        keys: ["long_side", "window", "context", "packing", "two_x", "spark_attn", "process_length"]
    }
    readonly property var stageMenus: [fileMenu]

    StudioMenu {
        id: fileMenu
        title: "File"
        MenuItem { text: "Load Settings..."; enabled: page.idle; onTriggered: loadSettingsDlg.open() }
        MenuItem { text: "Save Settings As..."; enabled: page.idle; onTriggered: saveSettingsDlg.open() }
        MenuItem {
            text: "Reset to Default"
            property string tip: "Puts every H3 setting back to its default. Asks first."
            enabled: page.idle
            onTriggered: page.confirm("Reset Settings", "Are you sure you want to reset all H3 settings to their default values?",
                                      "Reset", () => page.h3.resetDefaults())
        }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem {
            text: "Restore Finished Input Files..."
            enabled: page.idle
            onTriggered: page.confirm("Restore Finished Input Files",
                                      "Move the original input files from the 'Finished' subfolder back to their original input directory?",
                                      "Restore", () => page.h3.restoreInputs("finished"))
        }
        MenuItem {
            text: "Restore Failed Input Files..."
            enabled: page.idle
            onTriggered: page.confirm("Restore Failed Input Files",
                                      "Move the original input files from the 'Failed' subfolder back to their original input directory?",
                                      "Restore", () => page.h3.restoreInputs("failed"))
        }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem {
            objectName: "h3Licence"
            text: "MiniMax H3 Licence"
            onTriggered: Qt.openUrlExternally(page.h3.licenceUrl)
        }
        MenuItem {
            objectName: "h3Report"
            text: "Report Misuse of H3"
            onTriggered: Qt.openUrlExternally(page.h3.reportUrl)
        }
    }

}
