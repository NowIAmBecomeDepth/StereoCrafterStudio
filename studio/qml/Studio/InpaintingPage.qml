import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import Studio
import "tips.js" as Tips

// Inpainting, v2. Two engines under one tab, as in v1: V1 (SVD) below, V2
// (Wan VACE) in InpaintingV2Page.qml.
//
// V1 as V2's page (user, 2026-12-14; until then v1's two-settings-a-row grid):
//
//   Folders
//   Parameters     V1Settings: steps + Direction, chunks, Tiles, Sampling, Memory, Post-Processing, the Hole Mask
//                  drawer, the VRAM dial (V1Estimate)   |  Upcoming Jobs, Current Clip Info under it
//   [ progress, status, Start / Stop, View Output Folder, menu ]
//
// Encoding Options sits at the right end of the V1 / V2 tabs (user, 2026-10-30: out of Settings,
// a thin solid button like Splatting's and Merging's); V1 and V2 share it, M2S has its own.
Item {
    id: page
    property bool active: false
    property real flipAngle: 0
    property var prompt: null
    property var consoleRef: null
    property int engine: 0               // 0 = V1 (SVD), 1 = V2 (Wan VACE), 2 = M2SVid (personal/)
    // M2SVid (personal/m2svid): the user's own engine, not released -- its sub tab only where it is
    readonly property string m2sPage: Shell.personalM2svidPage
    property bool m2sOpened: false       // its page loads the first time its tab is picked, then stays
    // Settings > Hide M2S Tab (user, 2026-12-21): not while its job runs, so its Stop is always in reach
    readonly property bool m2sShown: m2sPage !== "" && (!Shell.hideM2sTab
                                                        || (typeof InpaintingM2S !== "undefined" && !!InpaintingM2S && InpaintingM2S.busy))
    onM2sShownChanged: if (!m2sShown && engine === 2) engine = 0
    onEngineChanged: {
        if (engine === 2) m2sOpened = true
        StageQueue.inpaintEngine = engine            // Run Through's engine
        Shell.lastInpaintModel = engine
    }

    readonly property var ip: Inpainting
    readonly property var st: ip.settings
    // Studio > Use Beginner Mode: v1's rule key -> hidden (beginner.py).
    readonly property var bh: Beginner.hide
    // v1 hides the V2 sub-tab in Beginner Mode; showing it goes back to V1.
    Connections { target: Beginner; function onChanged() { if (page.bh["inp.v2_tab"] && page.engine > 0) page.engine = 0 } }
    // A picked chapter fills every path, so the rows are put away (v1's
    // collapse); Change Folders brings them back without leaving it.
    property bool foldersOpen: false
    // (no chapter yet in the project, 2026-11-12: folded too -- the picker says "Pick a chapter")
    // One state for every tab of the stage, V1, V2 and M2S alike (user, 2026-12-28: "i want it to affect all models")
    readonly property bool chapterMode: engineCtl.hasProject && (engineCtl.chapterNum >= 0 || engineCtl.needsChapter)
    // Manual paths: put away by Hide Folders, remembered (user, 2026-09-30)
    readonly property bool manualHidden: !!Shell.foldersHidden["inpainting"]
    readonly property bool pathsFolded: chapterMode ? !foldersOpen : manualHidden
    function toggleFolders() {
        if (chapterMode) foldersOpen = !foldersOpen
        else Shell.setFoldersHidden("inpainting", !manualHidden)
    }
    readonly property bool idle: !ip.busy

    // v1 fits 787; Post-Processing's checkbox pairs beside Clip Info's
    // heading and Open Console need a little more (840 left Open Console
    // 4px past the panel's edge).
    // the settings (v1's width) and Upcoming Jobs beside them (user, 2026-10-10)
    readonly property int settingsWidth: 760         // the card's least: its two columns (V1Settings), v1's grid's width
    readonly property int listMin: 330
    readonly property int requiredWidth: engineRail.room + 36 + settingsWidth + Theme.gap + listMin
    readonly property real requiredHeight: engine === 0
        ? v1.y + content.y + content.implicitHeight + Theme.gap + actionBar.implicitHeight + 12
        : engine === 2 && m2s.item ? m2s.y + m2s.item.requiredHeight
        : v2.y + v2.requiredHeight

    transform: Rotation {
        origin.x: page.width / 2; origin.y: page.height / 2
        axis { x: 0; y: 1; z: 0 }
        angle: page.flipAngle
    }

    function help(k) { return page.ip.help[k] || "" }

    onActiveChanged: if (active) { ip.refreshImport(); ip.refreshChapters() }

    Connections {
        target: page.ip
        function onToast(kind, title, message) { Theme.toast(kind, title, message) }
    }
    function confirm(title, message, yesText, action) {
        page.prompt.ask({
            title: title, message: message,
            buttons: [{ text: yesText, code: 1, kind: "filled" }, { text: "Cancel", code: 0, kind: "ghost" }],
            onDone: (code) => { if (code === 1) action() }
        })
    }

    // ---- dialogs ----------------------------------------------------------
    // one picker for a folder or a single clip (user, 2026-10-05: FolderPicker, Columns)
    FolderPicker {
        id: loFolderDlg; title: "Lo-Res Blend: a folder, or a single clip to inpaint"
        allowFiles: true
        fileTypes: ["mp4", "mov", "mkv"]
        currentFolder: page.st.input_folder
        onAccepted: page.st.input_folder = selectedPath.replace(/\\/g, "/")
    }
    FolderPicker {
        id: hiFolderDlg; title: "Hi-Res Blend: a folder, or a single clip"
        allowFiles: true
        fileTypes: ["mp4", "mov", "mkv"]
        currentFolder: page.st.hires_blend_folder
        onAccepted: page.st.hires_blend_folder = selectedPath.replace(/\\/g, "/")
    }
    FolderPicker {
        id: outFolderDlg; title: "Output Folder"
        currentFolder: Shell.pathToUrl(page.st.output_folder)
        onAccepted: page.st.output_folder = Shell.urlToPath(selectedFolder).replace(/\\/g, "/")
    }
    FileDialog {
        id: loadSettingsDlg; title: Tr.t("Load Settings from File")
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: page.ip.loadSettingsFrom(Shell.urlToPath(selectedFile))
    }
    FileDialog {
        id: saveSettingsDlg; title: Tr.t("Save Settings to File")
        fileMode: FileDialog.SaveFile; defaultSuffix: "json"
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: page.ip.saveSettingsTo(Shell.urlToPath(selectedFile))
    }
    // V2's own (user, 2026-10-11: here in Settings as V1's are, off the V2 page)
    FileDialog {
        id: loadV2SettingsDlg; title: Tr.t("Load V2 Settings from File")
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: InpaintingV2.loadSettingsFrom(Shell.urlToPath(selectedFile))
    }
    FileDialog {
        id: saveV2SettingsDlg; title: Tr.t("Save V2 Settings to File")
        fileMode: FileDialog.SaveFile; defaultSuffix: "json"
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: InpaintingV2.saveSettingsTo(Shell.urlToPath(selectedFile))
    }
    EncodingDialog { id: encodingDlg; ctl: page.ip }
    // M2S's own (personal/m2svid: InpaintingM2S only where it is)
    EncodingDialog { id: m2sEncodingDlg; ctl: typeof InpaintingM2S !== "undefined" ? InpaintingM2S : null }

    // ---- engine switch: vertical tabs down the page's left edge (EngineRail; user, 2026-12-21) ----
    // the names: the release's, or the user's own copy's (personal/ui_names.py)
    readonly property var tabNames: Shell.personalInpaintingTabs.length >= 3 ? Shell.personalInpaintingTabs
                                    : ["V1 (SVD)", "V2 (Wan VACE)", "M2SVid"]
    readonly property var engineNames: page.bh["inp.v2_tab"] ? [tabNames[0]]
                                       : [tabNames[0], tabNames[1]].concat(page.m2sShown ? [tabNames[2]] : [])
    readonly property string engineSwitchName: "inpEngineSwitch"
    EngineRail {
        id: engineRail
        objectName: page.engineSwitchName
        x: 12
        y: 6
        z: 6
        // the short of each: "V2 (Wan VACE)" is V2, the whole name its tooltip
        model: page.engineNames.map(n => String(n).replace(/\s*\(.*\)\s*$/, ""))
        tips: page.engineNames
        currentIndex: page.engine
        onActivated: (i) => page.engine = i
    }
    // V2's name: a gold sheen glides over it every few seconds (user, 2026-12-11: "make it look new"; still while a
    // job runs)
    TabSheen { bar: engineRail; index: 1 }

    // Encoding Options (user, 2026-10-30): V1's and V2's in their Progress foot's "..." menu since 2026-12-21; M2S's
    // page keeps its button, on a line above it
    AccentButton {
        id: encodingButton
        objectName: "encodingButton"
        // not "m2s": that's the M2S page Loader's id, which a name here would read instead
        readonly property bool forM2s: page.engine === 2 && m2sEncodingDlg.ctl !== null
        text: "Encoding Options…"
        iconGlyph: Theme.icon.video
        kind: "outline"         // raised glass (user, 2026-12-05)
        height: 24
        font.pixelSize: Theme.buttonSize - 1
        visible: page.engine === 2
        y: 4
        anchors.right: parent.right
        anchors.rightMargin: 18
        onClicked: (encodingButton.forM2s ? m2sEncodingDlg : encodingDlg).open()
        HoverTip {
            tip: encodingButton.forM2s
                 ? "How M2S writes its right eyes: codec, encoder, quality, CRF, NVENC and DNxHR options."
                 : "How the inpainted clips are saved, for V1 and V2 alike: codec, encoder, quality, CRF, "
                   + "Container, and the NVENC / DNxHR options. The 8-bit / 10-bit presets set the codec side in one click."
        }
    }

    // the feet's "..." menus: Encoding Options (V1's and V2's alike) and Restore Finished
    readonly property var moreActionsV1: [
        { name: "encodingMenu", text: "Encoding Options...", run: () => encodingDlg.open() },
        { name: "v1RestoreFinished", text: "Restore Finished...", enabled: page.idle, run: () => page.askRestore() }]
    function openEncoding() { encodingDlg.open() }
    function askRestore() {
        page.confirm("Restore Finished Files",
                     "Are you sure you want to move all processed videos from the 'finished' folders back to their respective input directories?",
                     "Restore", () => page.ip.restoreFinished())
    }

    // ---- V1 ------------------------------------------------------------------
    Item {
        id: v1
        x: engineRail.room
        y: 0
        width: page.width - x
        height: page.height - y
        opacity: page.engine === 0 ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(260) } }
        transform: Translate { x: page.engine === 0 ? 0 : -40; Behavior on x { NumberAnimation { duration: Theme.dur(320); easing.type: Easing.OutCubic } } }

        ColumnLayout {
            id: content
            objectName: "pageContent"
            x: 18
            y: 6
            width: parent.width - 36
            height: Math.max(implicitHeight, actionBar.y - Theme.gap - y)    // down to the foot (as V2's)
            spacing: Theme.gap

            // the paths: InpaintingPage's shared Folders (user, 2026-12-03: one set of boxes for V1 and V2 that
            // stays put when the engine changes; M2S keeps its own); this keeps its room
            Item {
                id: foldersRoom
                objectName: "sharedPathsRoom"
                Layout.fillWidth: true
                implicitHeight: page.sharedPathsHeight
            }

            // The settings in v1's width on the left, Upcoming Jobs on the right (user,
            // 2026-10-10: the room the wide rows left empty), as tall as the settings
            RowLayout {
                id: settingsRow
                objectName: "settingsAndQueue"
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: Theme.gap
                // one card, as V2's (user, 2026-12-14: "redesign inpaint v1's page to be similar to v2"): the
                // settings list and the Hole Mask drawer; its VRAM estimate and the clip's facts are the Progress foot's
                V1Settings {
                    id: v1Settings
                    page: page
                    queue: ipQueue
                    Layout.fillWidth: true
                    Layout.preferredWidth: 3
                    Layout.minimumWidth: page.settingsWidth
                    Layout.fillHeight: true
                }
                // Upcoming Jobs' place in the row: the list itself is laid over it (below), so it
                // can run on down to the Progress box without making the page ask for more height
                Item {
                    id: queueSlot
                    Layout.fillWidth: true
                    Layout.preferredWidth: 2
                    Layout.fillHeight: true
                    Layout.minimumWidth: page.listMin
                    Layout.minimumHeight: 370
                }
            }
        }

        JobQueue {
            id: ipQueue
            objectName: "ipJobQueue"
            compactHead: true
            // a click on a clip prices it in the VRAM estimate (as V2's, user 2026-12-14)
            pickRows: true
            // over its slot in the row; down to the Progress box when the window has the room
            // (user, 2026-10-10), never shorter than the settings
            x: content.x + settingsRow.x + queueSlot.x
            y: content.y + settingsRow.y
            width: queueSlot.width
            height: Math.max(180, actionBar.y - Theme.gap - y)
            source: page.ip.jobClips
            ctl: page.ip
            busy: page.ip.busy
            // only ever the job's clips ("N/A" between them, which names none)
            trustRunning: true
            running: page.ip.busy && page.ip.clipName && page.ip.clipName !== "N/A" ? String(page.ip.clipName) : ""
            progress: typeof JobStats !== "undefined" && JobStats.stage === "inpainting" && JobStats.owner === "v1"
                      ? JobStats.fraction : 0
            countText: page.ip.progressCount || ""
            // the same, as icon buttons on each row while the window is enlarged (user, 2026-11-25)
            // the still plays its Lo-Res splat before the job, Inpainting's result after (user, 2026-11-30)
            thumbPlays: true
            thumbPlayLabel: "Play the Lo-Res splat"
            thumbPlayDoneLabel: "Play the inpainted result"
            rowButtons: [{ id: "play", glyph: Theme.icon.play, tip: "Play the splat" },
                         { id: "explore", glyph: Theme.icon.openFolder, tip: "Open the splat in Explorer" },
                         { id: "rerun", glyph: Theme.icon.undo, tip: "Rerun in Splatting" },
                         { id: "finished", glyph: Theme.icon.toFolder, tip: "Move to Finished" },
                         { id: "run", glyph: Theme.icon.bolt, tip: "Inpaint This Clip Now" }]
            rowActions: [{ id: "run", text: "Inpaint This Clip Now" }, { id: "test", text: "Test Render" },
                         { id: "finished", text: "Move to Finished" },
                         { id: "rerun", text: "Rerun in Splatting", back: true },
                         { id: "send", text: "Send to Merging", whenDone: true }]
            onRowAction: (id, path) => {
                if (id === "run") page.ip.startClip(path)
                else if (id === "test") page.ip.testClip(path)          // into Test Renders (user, 2026-10-15)
                else if (id === "finished") page.ip.jobClips.moveToFinished(path)
                else if (id === "rerun") sendBack(path, "splatting", Splatting, 1, -1)    // user, 2026-10-31
                else if (id === "send") sendOn(path, page.ip, "merging", Merging, 3)
            }
        }

        ActionBar {
            consoleRef: page.consoleRef     // Open Console in the slab's corner (user, 2026-12-05)
            id: actionBar
            statsStage: "inpainting"
            statsOwner: "v1"        // V1's job only: V2 and M2S show their own (user, 2026-10-24)
            framesLabel: "frames inpainted"
            // workflow and troubleshooting, typed out above the bar (user, 2026-09-27)
            tips: Tips.forStage("inpainting")      // studio/qml/Studio/tips.js: Settings > Tips lists them all
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.margins: 12
            anchors.leftMargin: 18; anchors.rightMargin: 18     // in line with the cards
            busy: page.ip.busy
            done: page.ip.progressDone
            total: page.ip.progressTotal
            status: page.ip.status
            jobTime: false      // "Processing completed in ..." says it already
            // one row, the VRAM estimate in it while no job runs (user, 2026-12-21)
            compact: true
            estimate: v1Settings.calc
            pickedPath: ipQueue.pickedPath
            estimateClip: v1Settings.clipShown ? v1Settings.clipLabel : ""
            estimateSettings: JSON.stringify(["frames_chunk", "frame_overlap", "process_length", "tile_num", "offload_type", "num_inference_steps",
                                               "use_compile", "use_tensorrt", "skip_hires_blend"].map(k => page.st[k]))
            clipFacts: [page.ip.clipName, page.ip.clipResolution, page.ip.clipFrames && page.ip.clipFrames !== "N/A" ? page.ip.clipFrames + " frames" : "",
                        page.ip.clipOverlap && page.ip.clipOverlap !== "N/A" ? "overlap " + page.ip.clipOverlap : "",
                        page.ip.clipBias && page.ip.clipBias !== "N/A" ? "bias " + page.ip.clipBias : "",
                        page.ip.progressCount ? "clip " + page.ip.progressCount : ""]
            onOpenOutput: page.ip.openOutputFolder()
            moreActions: page.moreActionsV1

            QueueStart { objectName: "ipStart"; stage: "inpainting"; idle: page.idle; onStart: page.ip.start() }
            AccentButton {
                objectName: "ipStop"
                text: "Stop"; kind: "outline"; enabled: page.ip.busy
                // asks, then stops now (audit #13); Stop After Clip is the gentle way
                onClicked: (page.prompt ? page.prompt.askStop({ stage: "Inpainting", safeText: "Stop after this chunk", safeDetail: "the chunk being inpainted finishes and is kept; the next Start on this clip carries on from there. The rest of the folder is left for the next Start.", onSafe: () => page.ip.stopAtChunk(), onYes: () => page.ip.stop() })
                         : page.ip.stop())
            }
            AccentButton {
                objectName: "ipStopAfter"
                text: page.ip.stopAfterClip ? "Stopping After Clip" : "Stop After Clip"
                kind: page.ip.stopAfterClip ? "tonal" : "outline"
                // only while a folder of clips is running (user, 2026-09-28)
                visible: page.ip.busy && page.ip.multiClip
                onClicked: page.ip.toggleStopAfterClip()
                HoverTip {
                    tip: "Let the clip being processed finish, then stop before the next one.\n"
                         + "The finished clips are complete; the rest of the folder is\n"
                         + "left for the next Start. Click again to carry on instead."
                }
            }
        }
    }

    // ---- V2 ------------------------------------------------------------------
    InpaintingV2Page {
        id: v2
        objectName: "inpaintingV2Page"
        onOpenEncoding: page.openEncoding()
        sharedPathsHeight: page.sharedPathsHeight
        x: engineRail.room
        y: 0
        width: page.width - x
        height: page.height - y
        prompt: page.prompt
        consoleRef: page.consoleRef
        opacity: page.engine === 1 ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(260) } }
        transform: Translate { x: page.engine === 1 ? 0 : 40; Behavior on x { NumberAnimation { duration: Theme.dur(320); easing.type: Easing.OutCubic } } }
    }

    // M2SVid's page, from personal/m2svid (not released): loaded the first time its tab is picked
    Loader {
        id: m2s
        objectName: "inpaintingM2sPage"
        active: page.m2sPage !== "" && page.m2sOpened
        source: page.m2sPage
        x: engineRail.room
        y: 28                   // under its Encoding Options
        width: page.width - x
        height: page.height - y
        onLoaded: {
            item.prompt = Qt.binding(() => page.prompt)
            item.stage = page           // Hide Folders goes for V1, V2 and M2S alike (user, 2026-12-28)
            // V1's foot on it (user, 2026-10-24): Inpainting's tips and the console's Open Console
            item.tips = Tips.forStage("inpainting")
            item.consoleRef = Qt.binding(() => page.consoleRef)
        }
        opacity: page.engine === 2 ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(260) } }
        transform: Translate { x: page.engine === 2 ? 0 : 40; Behavior on x { NumberAnimation { duration: Theme.dur(320); easing.type: Easing.OutCubic } } }
    }

    // v1's menus for this stage, as sections of Settings > Inpainting: V1's and V2's apart (user, 2026-11-28:
    // "a better differentiation of the v1 and v2 settings"), each under its own heading
    readonly property var stageMenus: [fileMenu, v2Menu, helpMenu]

    StudioMenu {
        id: fileMenu
        title: "Inpainting V1"
        MenuItem { text: "Load Settings..."; enabled: page.idle; onTriggered: loadSettingsDlg.open() }
        MenuItem { text: "Save Settings..."; enabled: page.idle; onTriggered: saveSettingsDlg.open() }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem {
            text: "Use " + Theme.sageName
            checkable: true
            checked: !!page.st.use_sageattention
            onTriggered: page.st.use_sageattention = checked
        }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem {
            text: "Reset to Default"
            property string tip: "Puts every setting on this stage back to its default. Asks first."
            enabled: page.idle
            onTriggered: page.confirm("Reset Settings", "Are you sure you want to reset all settings to their default values?",
                                      "Reset", () => page.ip.resetDefaults())
        }
        MenuItem {
            text: "Restore Finished"
            property string tip: "Moves the inputs already processed, from the 'finished' folders, back into their input folders so they can be run again."
            enabled: page.idle
            onTriggered: page.confirm("Restore Finished Files",
                                      "Are you sure you want to move all processed videos from the 'finished' folders back to their respective input directories?",
                                      "Restore", () => page.ip.restoreFinished())
        }
    }

    // Inpainting V2's settings (they were V1's File menu's "(for V2)" items; user, 2026-11-28)
    StudioMenu {
        id: v2Menu
        title: "Inpainting V2"
        MenuItem {
            text: "Use " + Theme.sageName
            checkable: true
            checked: !!InpaintingV2.settings.use_sageattention
            onTriggered: InpaintingV2.settings.use_sageattention = checked
        }
        // V2's switches that were on its page (user, 2026-11-23: the page cleaned up; Close Holes on by default)
        MenuItem {
            objectName: "v2CloseHoles"
            text: "Close Holes"
            property string tip: "Fills the thin lines of real picture that run through a splat's holes, then grows each "
                                 + "hole a few pixels, before the model sees it -- as M2SVid does. Without it the model can "
                                 + "keep those lines and draw a coloured seam along the hole's far edge. Sizes follow the "
                                 + "splat's width: 9 px closing, 3 px grow at 1184 wide; 15 and 5 at 1920."
            checkable: true
            checked: !!InpaintingV2.settings.close_holes
            onTriggered: InpaintingV2.settings.close_holes = checked
        }
        MenuItem {
            objectName: "v2SteadyContext"
            text: "Steady Context"
            property string tip: "Each chunk starts with the last few frames the chunk before it made. Without this the "
                                 + "model may paint those frames' holes again, so the fill can jump where a chunk starts "
                                 + "(stray hairs change, an edge moves). With it, those frames count as finished picture."
            checkable: true
            checked: !!InpaintingV2.settings.steady_context
            onTriggered: InpaintingV2.settings.steady_context = checked
        }
        // the Fewer-Steps LoRA (user, 2026-11-28: on by default, only turned off here; its strength here too)
        MenuItem {
            objectName: "v2DistillLora"
            text: "Fewer-Steps LoRA"
            property string tip: "Folds lightx2v's step-distillation LoRA into the model when it loads, so V2 denoises in "
                                 + "3 to 6 steps instead of 15 or more, at about the same quality. On by default; off, "
                                 + "V2 takes at least 15 steps. With it comes the Clean Edges LoRA (trained for Studio, "
                                 + "2026-12-08): holes beside people and things are filled with what's behind them, "
                                 + "without the thin line traced along hair or a glow off a face, and at the "
                                 + "background's own colour. Changing it reloads the model at the next Start. Not "
                                 + "downloaded yet: Start asks, and opens the Models page to get it."
            checkable: true
            checked: !!InpaintingV2.settings.use_distill_lora
            onTriggered: InpaintingV2.settings.use_distill_lora = checked
        }
        MenuItem {
            objectName: "v2LoraStrength"
            text: "Fewer-Steps LoRA strength"
            // Settings draws a number box for it (SettingsDialog.ValueRow)
            property var valueStore: InpaintingV2.settings
            property var valueOwner: InpaintingV2
            property string valueKey: "distill_lora_strength"
            property string tip: "How much of the LoRA is folded in, 0 to 2: 1.0 is as it was made. Less keeps more of "
                                 + "the model's own look and wants more steps. Changing it reloads the model at the next Start."
            enabled: !!InpaintingV2.settings.use_distill_lora
        }
        MenuItem {
            objectName: "v2LcmSampler"
            text: "LCM"
            property string tip: "Steps the way lightx2v trained the Fewer-Steps LoRA for: each step takes the finished "
                                 + "picture the model predicts and adds fresh noise for the next, instead of the usual "
                                 + "Euler step. With it, 3 steps hold up. Only with the Fewer-Steps LoRA on."
            enabled: !!InpaintingV2.settings.use_distill_lora
            checkable: true
            checked: !!InpaintingV2.settings.use_lcm_sampler
            onTriggered: InpaintingV2.settings.use_lcm_sampler = checked
        }
        MenuItem {
            text: "Load V2 Settings..."
            property string tip: "Reads Inpainting V2's settings from a file saved with Save V2 Settings."
            enabled: !InpaintingV2.busy && !InpaintingV2.loading
            onTriggered: loadV2SettingsDlg.open()
        }
        MenuItem {
            text: "Save V2 Settings..."
            property string tip: "Writes Inpainting V2's settings to a file, to keep a setup or take it to another PC."
            enabled: !InpaintingV2.busy && !InpaintingV2.loading
            onTriggered: saveV2SettingsDlg.open()
        }
    }

    StudioMenu {
        id: helpMenu
        title: "Help"
        MenuItem {
            text: "Enable Debugging"
            checkable: true
            checked: !!page.st.debug_mode
            onTriggered: page.st.debug_mode = checked
        }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem {
            text: "About"
            onTriggered: page.prompt.ask({
                title: "About Batch Video Inpainting",
                message: "Batch Video Inpainting Application
Version: 1.0
"
                         + "This tool processes 'splatted' videos to fill occlusions using a Stable Video Diffusion inpainting pipeline.
"
                         + "It supports custom mask processing, color transfer and a hi-res finish for high-quality outputs.",
                buttons: [{ text: "OK", code: 1, kind: "filled" }] })
        }
    }

    // drag and drop (user, 2026-10-25): Drop Zones over the folders
    // ---- Folders, shared by V1 and V2 (user, 2026-12-03) -----------------------------------------------
    // One set of path boxes over both engines' pages: it stays put while they fade and slide, and the
    // Lo-Res Blend and Output Folder set in it -- or by either engine (Import from Splatting, a chapter) --
    // are both engines'. V2 has no Hi-Res Blend: its box goes while V2 shows. M2S needs a different splat and
    // keeps its own paths; the shared section fades out over it.
    readonly property bool sharedOn: engine <= 1
    readonly property var engineCtl: engine === 1 ? v2.wan : ip
    readonly property var pathSettings: [ip.settings, v2.st]
    readonly property bool anyInpaintBusy: ip.busy || v2.wan.busy
    readonly property real sharedPathsHeight: sharedPaths.height
    readonly property var inputTypes: engine === 1 ? ["mp4", "mkv", "mov", "avi", "webm"] : ["mp4", "mov", "mkv"]
    function sharePath(key, v) {
        v = String(v || "")
        for (const s of pathSettings) if (s && String(s[key] || "") !== v) s[key] = v
    }
    QtObject {
        id: pathSync
        property string v1In: page.st.input_folder || ""
        property string v2In: v2.st.input_folder || ""
        property string v1Out: page.st.output_folder || ""
        property string v2Out: v2.st.output_folder || ""
        onV1InChanged: page.sharePath("input_folder", v1In)
        onV2InChanged: page.sharePath("input_folder", v2In)
        onV1OutChanged: page.sharePath("output_folder", v1Out)
        onV2OutChanged: page.sharePath("output_folder", v2Out)
    }
    Component.onCompleted: {
        // Studio starts on the tab used last (user, 2026-12-28), where it is still there
        const last = Shell.lastInpaintModel
        if (!bh["inp.v2_tab"] && (last === 1 || last === 2 && m2sShown)) engine = last
        const s = page.ip.settings
        page.sharePath("input_folder", s.input_folder)
        page.sharePath("output_folder", s.output_folder)
    }
    FolderPicker {
        id: sharedInDlg
        objectName: "sharedInputPicker"
        title: "Lo-Res Blend: a folder, or a single clip to inpaint"
        allowFiles: true
        fileTypes: page.inputTypes
        currentFolder: page.st.input_folder
        onAccepted: page.sharePath("input_folder", selectedPath.replace(/\\/g, "/"))
    }
    FolderPicker {
        id: sharedOutDlg
        objectName: "sharedOutputPicker"
        title: "Output Folder"
        currentFolder: Shell.pathToUrl(page.st.output_folder)
        onAccepted: page.sharePath("output_folder", Shell.urlToPath(selectedFolder).replace(/\\/g, "/"))
    }
    Section {
        sunk: true                          // the folders: sunk in, the fields raised (user, 2026-12-04)
        id: sharedPaths
        objectName: "sharedFolders"
        x: 18 + engineRail.room
        y: 6
        width: page.width - 36 - engineRail.room
        z: 5
        title: "Folders"
        // Import and the chapter on the heading, over the boxes, as Merging's (user, 2026-12-21; it was one row)
        bodyShown: !page.pathsFolded
        enabled: !page.anyInpaintBusy
        opacity: page.sharedOn ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(260) } }
        headerRight: [
            ImportButton {
                objectName: "importFromSplatting"
                visible: page.engineCtl.importDescription.length > 0
                text: "Import from Splatting"
                onClicked: page.engineCtl.importFromSplatting()
                about: "Fill this stage's folders from the most recent completed Splatting job, "
                         + "whichever ran last on this machine: in a project, its chapter's folders, Output too.\n"
                         + "Clicking replaces whatever those fields currently hold.\n\n"
                         + (page.engineCtl.hasProject ? "Fills:\n" : "Most recent job:\n") + page.engineCtl.importDescription
            },
            ChangeFoldersButton {
                iconOnly: true
                open: !page.pathsFolded
                manual: !page.chapterMode
                onClicked: page.toggleFolders()
                paths: [{ label: "Lo-Res Blend Folder", value: page.st.input_folder },
                        { label: "Hi-Res Blend Folder", value: page.st.hires_blend_folder },
                        { label: "Output Folder", value: page.st.output_folder }]
                        .filter(function (p) { return !(p.label === "Hi-Res Blend Folder"
                                                        && (page.engine === 1 || page.st.skip_hires_blend)) })
            },
            ChapterPicker { visible: page.engineCtl.hasProject || Shell.markers.any; dc: page.engineCtl; onPicked: page.foldersOpen = false }
        ]
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            PathBox {
                owner: page.engineCtl
                objectName: "inpLoResBox"
                slim: true
                key: "input_folder"
                label: "Lo-Res Blend"
                path: page.st.input_folder || ""
                files: page.inputTypes
                help: page.help("input_folder")
                onPicked: (p) => page.sharePath("input_folder", p)
                onBrowse: sharedInDlg.open()
            }
            PathBox {
                owner: page.engineCtl
                objectName: "inpHiResBox"
                slim: true
                key: "hires_blend_folder"
                visible: page.engine === 0 && !page.st.skip_hires_blend
                label: "Hi-Res Blend"
                path: page.st.hires_blend_folder || ""
                files: ["mp4", "mov", "mkv"]
                help: page.help("hires_blend_folder")
                onPicked: (p) => page.st.hires_blend_folder = p
                onBrowse: hiFolderDlg.open()
            }
            PathBox {
                owner: page.engineCtl
                objectName: "inpOutputBox"
                slim: true
                key: "output_folder"
                label: "Output Folder"
                path: page.st.output_folder || ""
                progressOf: page.st.input_folder || ""  // its input's clips done (2026-12-03)
                help: page.help("output_folder")
                onPicked: (p) => page.sharePath("output_folder", p)
                onBrowse: sharedOutDlg.open()
            }
        }
    }
}
