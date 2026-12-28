import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import Studio
import "tips.js" as Tips

// DVD: Depth Map's DVD tab (user, 2026-11-07), VDA's page (VdaPage.qml) for DVD:
//
//   Input Source: one row, shared with DepthCrafter
//   the settings, one card | Upcoming Jobs
//   Progress: the VRAM estimate, or the job (ActionBar.compact; user, 2026-12-21)
//
// The work is stages/dvd (controller, runner) over core/dvd. Its maps land where DepthCrafter's do, under
// the same name; a map of another kind already there moves into its kind's folder (DepthCrafter/, VDA/).
Item {
    id: page
    property var prompt: null
    property real sharedPathsHeight: 0     // DepthCrafterPage's shared Input Source (2026-12-03)
    property var consoleRef: null

    readonly property var dvd: DVD
    readonly property var st: dvd.settings
    readonly property bool idle: !dvd.busy

    readonly property real cardWidth: 750        // the settings card, on every engine
    readonly property real listMin: 330
    readonly property int requiredWidth: 36 + cardWidth + Theme.gap + listMin
    readonly property real requiredHeight: content.y + content.implicitHeight + Theme.gap + actionBar.implicitHeight + 12

    component VBox: TextBox { store: page.st; owner: page.dvd }
    component VDrop: Dropdown { store: page.st }
    component VSwitch: CheckFieldSwitch { store: page.st; gapAfter: 20 }
    component Hint: RowHint { color: Theme.fgMutedIn(params) }
    component Caption: Text {
        color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
        wrapMode: Text.WordWrap
        Layout.fillWidth: true
    }
    function help(k) { return page.dvd.help[k] || "" }

    Connections {
        target: page.dvd
        function onToast(kind, title, message) { Theme.toast(kind, title, message) }
    }
    function confirm(title, message, yesText, action) {
        page.prompt.ask({
            title: title, message: message,
            buttons: [{ text: yesText, code: 1, kind: "filled" }, { text: "Cancel", code: 0, kind: "ghost" }],
            onDone: (code) => { if (code === 1) action() }
        })
    }

    // The picked size's download, run by Settings > Studio > Models (as the Depth Map Editor's SAM 3)
    readonly property var dl: {
        const d = typeof Models !== "undefined" && Models ? Models.download : ({})
        const key = page.dvd.weightsKey
        const running = d.key === key
        const queued = (d.queued || []).indexOf(key) >= 0
        const err = d.error && d.error.key === key ? d.error.text : ""
        return { on: running || queued, running: running, progress: d.progress || 0, text: d.text || "", error: err }
    }
    Connections {
        target: typeof Models !== "undefined" ? Models : null
        ignoreUnknownSignals: true
        function onDownloadChanged() { page.dvd.recheckWeights() }
        function onChanged() { page.dvd.recheckWeights() }
    }

    FolderPicker {
        id: inputFolderDlg
        title: "Input: a folder of videos, or a single video"
        allowFiles: true
        fileTypes: ["mp4", "avi", "mov", "mkv", "webm", "flv", "gif"]
        currentFolder: page.st.input_dir_or_file_var
        onAccepted: page.st.input_dir_or_file_var = selectedPath
    }
    FolderPicker {
        id: outputFolderDlg
        title: "Output folder"
        currentFolder: Shell.pathToUrl(page.st.output_dir)
        onAccepted: page.st.output_dir = Shell.urlToPath(selectedFolder)
    }
    FileDialog {
        id: loadSettingsDlg
        title: Tr.t("Load Settings File")
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: page.dvd.loadSettingsFrom(Shell.urlToPath(selectedFile))
    }
    FileDialog {
        id: saveSettingsDlg
        title: Tr.t("Save Settings As")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "json"
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: page.dvd.saveSettingsTo(Shell.urlToPath(selectedFile))
    }

    ColumnLayout {
        id: content
        objectName: "dvdContent"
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
                objectName: "dvdParameters"
                title: "DVD"
                width: page.cardWidth
                height: Math.max(implicitHeight, dvdQueue.height)
                enabled: page.idle
                spacing: 5

                RowLayout {
                    Layout.fillWidth: true
                    Layout.minimumHeight: 36
                    spacing: 12
                    RowName { text: Tr.t("Model"); HoverTip { tip: page.help("model") } }
                    Text {
                        objectName: "dvdModel"
                        text: Tr.t("DVD v1.1  ·  Wan 2.1 1.3B")
                        color: Theme.fgIn(params)
                        font.family: Theme.bodyFont
                        font.pixelSize: Theme.bodySize
                    }
                    Item { Layout.fillWidth: true }
                    VSwitch { objectName: "dvdEarlyDownsample"; key: "early_downsample"; text: "Early Downsample"; help: page.help("early_downsample") }
                }
                ColumnLayout {
                    objectName: "dvdWeightsMissing"
                    visible: !page.dvd.weightsInstalled
                    Layout.fillWidth: true
                    spacing: 6
                    Caption {
                        text: Tr.t(page.dl.error !== "" ? page.dl.error
                              : page.dl.running ? page.dl.text
                              : page.dl.on ? "Waiting for the download running in Settings > Studio > Models."
                              : "DVD isn't in the models folder yet.")
                    }
                    RowLayout {
                        spacing: 8
                        Layout.fillWidth: true
                        AccentButton {
                            objectName: "dvdDownload"
                            visible: !page.dl.on
                            text: "Download Weights"
                            kind: "tonal"
                            onClicked: {
                                const why = Models.start(page.dvd.weightsKey)
                                if (why) Theme.toast("warning", "Download Weights", why)
                            }
                            HoverTip { tip: "Downloads DVD's checkpoint from Hugging Face into the models folder (4.5 GB; "
                                            + "CC-BY-NC-4.0, non-commercial use only). Settings > Studio > Models lists them all." }
                        }
                        ProgressBar {
                            visible: page.dl.running
                            Layout.fillWidth: true
                            from: 0; to: 1; value: page.dl.running ? page.dl.progress : 0
                            background: Rectangle { implicitHeight: 6; radius: 3; color: Theme.trough }
                            contentItem: Item { Rectangle { width: parent.parent.visualPosition * parent.width; height: 6; radius: 3; color: Theme.accent } }
                        }
                        AccentButton {
                            visible: page.dl.on
                            text: "Stop"; kind: "ghost"
                            onClicked: page.dl.running ? Models.stop() : Models.unqueue(page.dvd.weightsKey)
                        }
                    }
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
                        SettingLine {
                            title: "Input Size"; help: page.help("input_size")
                            VBox { objectName: "dvdInputSize"; key: "input_size"; boxWidth: 80 }
                            AccentButton {
                                id: sizesBtn
                                objectName: "dvdInputSizes"
                                kind: "outline"
                                iconGlyph: Theme.icon.down
                                implicitWidth: 34
                                onClicked: sizesMenu.opened ? sizesMenu.close() : sizesMenu.popup(sizesBtn, 0, sizesBtn.height + 4)
                                HoverTip { tip: "Short sides DVD takes (multiples of 16). 480 is what it's trained at." }
                            }
                            StudioMenu {
                                id: sizesMenu
                                objectName: "dvdInputSizesMenu"
                                Instantiator {
                                    model: page.dvd.choices.input_size
                                    delegate: MenuItem {
                                        required property var modelData
                                        objectName: "dvdInputSizeItem"
                                        text: String(modelData) + (modelData === 480 ? "  (trained)" : "")
                                        onTriggered: page.st.input_size = modelData
                                    }
                                    onObjectAdded: (i, item) => sizesMenu.insertItem(i, item)
                                    onObjectRemoved: (i, item) => sizesMenu.removeItem(item)
                                }
                            }
                        
                        }
                        SettingLine {
                            title: "Width"; help: page.help("width")
                            VBox { objectName: "dvdWidth"; key: "width"; boxWidth: 80 }
                        }
                        SettingLine {
                            title: "Window"; help: page.help("window")
                            VBox { objectName: "dvdWindow"; key: "window"; boxWidth: 80 }
                            AccentButton {
                                id: windowsBtn
                                objectName: "dvdWindows"
                                kind: "outline"
                                iconGlyph: Theme.icon.down
                                implicitWidth: 34
                                onClicked: windowsMenu.opened ? windowsMenu.close() : windowsMenu.popup(windowsBtn, 0, windowsBtn.height + 4)
                                HoverTip { tip: "Window lengths, 9 to 81 frames. 81 is DVD's own default." }
                            }
                            StudioMenu {
                                id: windowsMenu
                                objectName: "dvdWindowsMenu"
                                Instantiator {
                                    model: page.dvd.choices.window
                                    delegate: MenuItem {
                                        required property var modelData
                                        objectName: "dvdWindowItem"
                                        text: String(modelData) + (modelData === 81 ? "  (default)" : "")
                                        onTriggered: page.st.window = modelData
                                    }
                                    onObjectAdded: (i, item) => windowsMenu.insertItem(i, item)
                                    onObjectRemoved: (i, item) => windowsMenu.removeItem(item)
                                }
                            }
                        
                        }
                        SettingLine {
                            title: "Overlap"; help: page.help("overlap")
                            VBox { objectName: "dvdOverlap"; key: "overlap"; boxWidth: 80 }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.alignment: Qt.AlignTop
                        spacing: Theme.rowGap
                        SettingLine {
                            title: "Normalise"; help: page.help("normalise_mode")
                            VDrop { objectName: "dvdNormalise"; key: "normalise_mode"; model: page.dvd.choices.normalise_mode; boxWidth: 150 }
                        }
                        SettingLine {
                            title: "Decay / Buffer"; help: page.help("ema"); shown: page.st.normalise_mode === "EMA"
                            VBox { key: "ema_decay"; boxWidth: 72 }
                            VBox { key: "ema_buffer"; boxWidth: 72 }
                        
                        }
                        SettingLine {
                            title: "Output Format"; help: page.help("output_format")
                            VDrop { objectName: "dvdOutputFormat"; key: "output_format"; model: page.dvd.choices.output_format; boxWidth: 150 }
                        }
                        SettingLine {
                            title: "Output Suffix"; help: page.help("output_suffix")
                            VBox { key: "output_suffix"; numeric: false; boxWidth: 150 }
                        }
                        SettingLine {
                            title: "Max Frames"; help: page.help("process_length")
                            VBox { key: "process_length"; boxWidth: 80 }
                            Hint { text: Tr.t("-1 = all") }
                        }
                        // the switches lined up under the boxes, each right beside its name (user, 2026-12-21)
                        ColumnLayout {
                            Layout.topMargin: 4
                            spacing: 4
                            VSwitch { nameWidth: 112; gapAfter: 0
                                objectName: "dvdTensorRT"; key: "use_tensorrt"; text: "TensorRT"
                                guard: () => Theme.needModel("tensorrt", "TensorRT isn't installed yet",
                                                             "Install NVIDIA TensorRT here, then tick TensorRT again.")
                                help: page.help("use_tensorrt")
                            }
                            VSwitch { nameWidth: 112; gapAfter: 0
                                objectName: "dvdLightVae"; key: "use_lightvae"; text: "LightVAE Pro"
                                guard: () => Theme.needModel("lightvae", "LightVAE isn't downloaded yet",
                                                             "Download LightVAE here, then tick LightVAE Pro again.")
                                help: page.help("use_lightvae")
                            }
                            VSwitch { nameWidth: 112; gapAfter: 0; objectName: "dvdResume"; key: "move_to_finished"; text: "Resume"; help: page.help("move_to_finished") }
                        }
                    }
                }
            }

            JobQueue {
                id: dvdQueue
                objectName: "dvdJobQueue"
                compactHead: true
                pickRows: true               // a click on a clip prices it in the VRAM estimate
                x: grid.listX
                width: Math.max(0, grid.width - x)
                height: Math.max(grid.height, actionBar.y - Theme.gap - content.y - grid.y)
                source: page.dvd.jobClips
                ctl: page.dvd
                busy: page.dvd.busy
                trustRunning: true
                running: page.dvd.busy && page.dvd.clipName && page.dvd.clipName !== "N/A" ? String(page.dvd.clipName) : ""
                progress: page.dvd.framesTotal > 0
                          ? (page.dvd.framesPhase === "encode" ? 0.85 + 0.15 * page.dvd.framesDone / page.dvd.framesTotal
                                                               : 0.85 * page.dvd.framesDone / page.dvd.framesTotal) : 0
                countText: page.dvd.progressCount || ""
                // the same, as icon buttons on each row while the window is enlarged (user, 2026-11-25)
                // the still plays its source clip before the job, its depth map after (user, 2026-11-30)
                thumbPlays: true
                thumbPlayLabel: "Play the source clip"
                thumbPlayDoneLabel: "Play the depth map"
                rowButtons: [{ id: "play", glyph: Theme.icon.play, tip: "Play the source clip" },
                             { id: "explore", glyph: Theme.icon.openFolder, tip: "Open the source clip in Explorer" },
                             { id: "finished", glyph: Theme.icon.toFolder, tip: "Move to Finished" },
                             { id: "run", glyph: Theme.icon.bolt, tip: "Process This Clip Now" }]
                rowActions: [{ id: "run", text: "Process This Clip Now" }, { id: "test", text: "Test Render" },
                             { id: "finished", text: "Move to Finished" },
                             { id: "send", text: "Send to Splatting", whenDone: true }]
                onRowAction: (id, path) => {
                    if (id === "run") page.dvd.startClip(path)
                    else if (id === "test") page.dvd.testClip(path)
                    else if (id === "finished") page.dvd.jobClips.moveToFinished(path)
                    else if (id === "send") sendOn(path, page.dvd, "splatting", Splatting, 1)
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
        tips: Tips.forStage("dvd")
        // one row, the VRAM estimate in it while no job runs (user, 2026-12-21)
        compact: true
        estimate: est
        pickedPath: dvdQueue.pickedPath
        estimateClip: est.picked ? dvdQueue.shortName(dvdQueue.clipNames[est.pickedIndex] || "") : ""
        estimateSettings: JSON.stringify(est.opts)
        passName: page.dvd.framesPhase === "encode" ? "encode" : "depth"
        clipFacts: [page.dvd.clipName, page.dvd.clipResolution,
                    page.dvd.clipFrames && page.dvd.clipFrames !== "N/A" ? page.dvd.clipFrames + " frames" : ""]
        onOpenOutput: page.dvd.openOutputFolder()
        moreActions: runAll.actions
        busy: page.dvd.busy
        // the clip's frames, depth then encode (the batch's count is in the status)
        done: page.dvd.busy ? page.dvd.framesDone : page.dvd.progressDone
        total: page.dvd.busy ? page.dvd.framesTotal : page.dvd.progressTotal
        // ...with the pass's speed and its time left (user, 2026-11-01), as the console's progress line
        status: page.dvd.busy && page.dvd.framesTotal > 0
                ? (page.dvd.framesPhase === "encode" ? "Encoding " : "Depth ") + page.dvd.framesDone + " / "
                  + page.dvd.framesTotal + " frames"
                  + (page.dvd.fps > 0 ? "  ·  " + page.dvd.fps.toFixed(1) + " fps" : "")
                  + (page.dvd.timeLeft ? "  ·  " + page.dvd.timeLeft + " left" : "")
                  + (page.dvd.progressCount ? "  ·  clip " + page.dvd.progressCount : "")
                : page.dvd.status

        AccentButton {
            objectName: "dvdStart"
            text: "Start"
            iconGlyph: Theme.icon.play
            enabled: page.idle
            onClicked: page.dvd.start()
        }
        AccentButton {
            objectName: "dvdStop"
            text: "Stop"
            kind: "outline"
            enabled: page.dvd.busy
            onClicked: (page.prompt ? page.prompt.askStop({ stage: "DVD", safeText: "Stop after this clip", safeDetail: "the clip being processed finishes and its map is kept; the rest of the folder is left for the next Start.", onSafe: () => page.dvd.stopAfterClip(), onYes: () => page.dvd.stop() })
                         : page.dvd.stop())
        }
    }
    RunThrough { id: runAll; stage: "depthcrafter_dvd"; idle: page.idle; count: dvdQueue.clipNames.length - dvdQueue.archivedCount }
    DepthEstimate {
        id: est
        objectName: "dvdEstimate"
        engine: "dvd"
        st: page.st
        queue: dvdQueue
        busy: page.dvd.busy
        keys: ["input_size", "width", "early_downsample", "window", "overlap", "use_tensorrt", "use_lightvae", "process_length"]
    }

    readonly property var stageMenus: [fileMenu]

    StudioMenu {
        id: fileMenu
        title: "File"
        MenuItem { text: "Load Settings..."; enabled: page.idle; onTriggered: loadSettingsDlg.open() }
        MenuItem { text: "Save Settings As..."; enabled: page.idle; onTriggered: saveSettingsDlg.open() }
        MenuItem {
            text: "Reset to Default"
            property string tip: "Puts every DVD setting back to its default. Asks first."
            enabled: page.idle
            onTriggered: page.confirm("Reset Settings", "Are you sure you want to reset all DVD settings to their default values?",
                                      "Reset", () => page.dvd.resetDefaults())
        }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem {
            text: "Restore Finished Input Files..."
            enabled: page.idle
            onTriggered: page.confirm("Restore Finished Input Files",
                                      "Move the original input files from the 'Finished' subfolder back to their original input directory?",
                                      "Restore", () => page.dvd.restoreInputs("finished"))
        }
        MenuItem {
            text: "Restore Failed Input Files..."
            enabled: page.idle
            onTriggered: page.confirm("Restore Failed Input Files",
                                      "Move the original input files from the 'Failed' subfolder back to their original input directory?",
                                      "Restore", () => page.dvd.restoreInputs("failed"))
        }
    }

}
