import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import Studio
import "tips.js" as Tips

// The Depth Map stage: DepthCrafter, and VDA / DVD / Blend beside it (vertical tabs at its left edge).
//
//   Input Source: one row (shared by DepthCrafter, VDA and DVD)
//   DepthCrafter (one card, two columns, two drawers) | Upcoming Jobs
//   Progress: the VRAM estimate, or the job (ActionBar.compact)
//
// Compact since 2026-12-21 (user: "improve its look while compacting the window where possible"): the settings and
// their rules are v1's (depthcrafter_gui_seg); Process as Segments' options are in a drawer, so it no longer widens
// the window, and Current Clip Info is a line in the Progress foot.
Item {
    id: page
    property bool active: false
    property real flipAngle: 0
    property var prompt: null            // Main's PromptDialog
    property var consoleRef: null        // Main's ConsoleWindow
    // the sub tabs (user, 2026-10-25), as Inpainting's: 0 = DepthCrafter, 1 = Video Depth Anything (VdaPage.qml),
    // 2 = DVD (DvdPage.qml; user, 2026-11-07), 3 = Blend (BlendPage.qml).
    // Main's openStage(0, 1) picks VDA -- Splatting's "Rerun with Video Depth Anything".
    // 4 = H3 (H3Page.qml). Studio starts on the tab used last (user, 2026-12-28); with none yet, on H3 once it is
    // set up (user, 2026-12-22), DepthCrafter until then
    property int engine: 0
    onEngineChanged: Shell.lastDepthModel = engine
    readonly property var h3: typeof H3 !== "undefined" ? H3 : null

    readonly property var dc: DepthCrafter
    readonly property var st: dc.settings
    // Studio > Use Beginner Mode: v1's rule key -> hidden (beginner.py).
    readonly property var bh: Beginner.hide
    // A picked chapter fills every path, so the rows are put away (v1's
    // collapse); Change Folders brings them back without leaving it.
    property bool foldersOpen: false
    // (no chapter yet in the project, 2026-11-12: folded too -- the picker says "Pick a chapter")
    // One state for every tab of the stage, DC, H3, VDA and DVD alike (user, 2026-12-28: "i want it to affect all models")
    readonly property bool chapterMode: engineCtl.hasProject && (engineCtl.chapterNum >= 0 || engineCtl.needsChapter)
    // Manual paths: put away by Hide Folders, remembered (user, 2026-09-30)
    readonly property bool manualHidden: !!Shell.foldersHidden["depthcrafter"]
    readonly property bool pathsFolded: chapterMode ? !foldersOpen : manualHidden
    function toggleFolders() {
        if (chapterMode) foldersOpen = !foldersOpen
        else Shell.setFoldersHidden("depthcrafter", !manualHidden)
    }
    readonly property bool idle: !dc.busy

    //: Height the page needs to show everything as currently expanded. Main
    //: keeps the window at least this tall, so nothing is ever cut off.
    // v1 fits 787 wide, 1067 with the third column; these are the narrowest
    // widths nothing clips at here. Wide as soon as the column starts in,
    // narrow only once it has gone, so it never animates in a window too small.
    // (2026-10-10: plus Upcoming Jobs' least width)
    readonly property int cardWidth: 750         // the settings card, on every engine
    readonly property int listMin: 330
    readonly property int bodyMin: 370           // the settings' and Upcoming Jobs' least height, alike on the five compact
                                                 // pages: the window keeps its height from one engine to the next
    property bool rangeOpen: false               // the card's drawers
    property bool segmentsOpen: !!st.process_as_segments_var
    readonly property int requiredWidth: engineRail.room + (engine === 1 ? vdaPage.requiredWidth
                                         : engine === 2 ? dvdPage.requiredWidth
                                         : engine === 3 ? blendPage.requiredWidth
                                         : engine === 4 && h3Page.item ? h3Page.item.requiredWidth
                                         : 36 + cardWidth + Theme.gap + listMin)
    readonly property real requiredHeight: engine === 1 ? vdaPage.y + vdaPage.requiredHeight
                                           : engine === 2 ? dvdPage.y + dvdPage.requiredHeight
                                           : engine === 3 ? blendPage.y + blendPage.requiredHeight
                                           : engine === 4 && h3Page.item ? h3Page.y + h3Page.item.requiredHeight
                                           : content.y + content.implicitHeight + Theme.gap + actionBar.implicitHeight + 12

    transform: Rotation {
        origin.x: page.width / 2; origin.y: page.height / 2
        axis { x: 0; y: 1; z: 0 }
        angle: page.flipAngle
    }

    // Controls pre-bound to this stage's settings.
    component DcBox: TextBox { store: page.st; owner: page.dc }
    component DcDrop: Dropdown { store: page.st }
    component DcCheck: CheckField { store: page.st }
    component DcSwitch: CheckFieldSwitch { store: page.st; gapAfter: 18 }
    component Caption: Text {
        color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
        Layout.alignment: Qt.AlignVCenter
    }
    function help(k) { return page.dc.help[k] || "" }

    onActiveChanged: if (active) { dc.refreshSceneCut(); dc.refreshChapters(); VDA.refreshSceneCut(); VDA.refreshChapters()
                                   DVD.refreshSceneCut(); DVD.refreshChapters()
                                   if (h3) { h3.refreshSceneCut(); h3.refreshChapters() } }

    // ---- runner prompts and toasts --------------------------------------
    Connections {
        target: page.dc
        function onPromptRequested(title, message, allowCancel) {
            // Auto Convert driving: its adapter answers (and logs) it; a dialog here would answer a second time
            if (typeof AutoConvert !== "undefined" && AutoConvert.driving) return
            const buttons = [{ text: "Yes", code: 1, kind: "filled" }, { text: "No", code: 0, kind: "outline" }]
            if (allowCancel) buttons.push({ text: "Cancel", code: -1, kind: "ghost" })
            page.prompt.ask({ title: title, message: message, buttons: buttons,
                              onDone: (code) => page.dc.answerPrompt(code) })
        }
        function onToast(kind, title, message) { Theme.toast(kind, title, message) }
    }
    function confirm(title, message, yesText, action) {
        page.prompt.ask({
            title: title, message: message,
            buttons: [{ text: yesText, code: 1, kind: "filled" }, { text: "Cancel", code: 0, kind: "ghost" }],
            onDone: (code) => { if (code === 1) action() }
        })
    }

    // ---- file dialogs (native) ------------------------------------------
    // one picker for a folder or a single clip (user, 2026-10-05: FolderPicker, Columns)
    FolderPicker {
        id: inputFolderDlg
        title: "Input: a folder, or a single video, image or sequence frame"
        allowFiles: true
        fileTypes: ["mp4", "avi", "mov", "mkv", "webm", "flv", "gif", "png", "jpg", "jpeg", "bmp", "tiff", "exr"]
        currentFolder: page.st.input_dir_or_file_var
        onAccepted: page.st.input_dir_or_file_var = selectedPath
    }
    FolderPicker {
        id: outputFolderDlg
        title: "Output folder"
        currentFolder: Shell.pathToUrl(page.st.output_dir)
        onAccepted: page.st.output_dir = Shell.urlToPath(selectedFolder)
    }

    property string pendingMeta: ""
    FileDialog {
        id: remergeMetaDlg
        title: Tr.t("Select Master Metadata JSON for Re-Merging")
        currentFolder: Shell.pathToUrl(page.st.output_dir)
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: {
            page.pendingMeta = Shell.urlToPath(selectedFile)
            const fmt = page.st.merge_output_format_var
            if (fmt.indexOf("sequence") >= 0) {
                remergeFolderDlg.open()
            } else {
                const base = Shell.baseName(page.pendingMeta).replace("_master_meta", "") + page.st.merge_output_suffix_var
                const ext = fmt === "exr" ? ".exr" : ".mp4"
                remergeSaveDlg.selectedFile = Shell.fileUrl(page.st.output_dir, base + ext)
                remergeSaveDlg.open()
            }
        }
    }
    FileDialog {
        id: remergeSaveDlg
        title: Tr.t("Save Re-Merged Output As")
        fileMode: FileDialog.SaveFile
        currentFolder: Shell.pathToUrl(page.st.output_dir)
        nameFilters: page.st.merge_output_format_var === "exr" ? ["EXR File (*.exr)", "All files (*)"]
                                                             : ["MP4 (*.mp4)", "All files (*)"]
        onAccepted: page.dc.remerge(page.pendingMeta, Shell.urlToPath(selectedFile))
    }
    FolderPicker {
        id: remergeFolderDlg
        title: "Select Parent Folder for the Re-Merged Sequence"
        currentFolder: Shell.pathToUrl(page.st.output_dir)
        onAccepted: page.dc.remerge(page.pendingMeta, Shell.urlToPath(selectedFolder))
    }
    FileDialog {
        id: visualsMetaDlg
        title: Tr.t("Select Master Metadata JSON for Segment Visual Generation")
        currentFolder: Shell.pathToUrl(page.st.output_dir)
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: {
            const meta = Shell.urlToPath(selectedFile)
            const fmt = page.st.keep_intermediate_segment_visual_format_var
            if (fmt === "none") {
                Theme.toast("info", "Pick a format", "Segment Format is 'none'. Choose a format under Merged Output Options.")
                return
            }
            page.confirm("Generate / overwrite visuals?",
                         "Generate '" + fmt + "' visuals for the segments in " + Shell.baseName(meta) + "?\nThis may overwrite existing visuals.",
                         "Generate", () => page.dc.generateVisuals(meta))
        }
    }
    FileDialog {
        id: loadSettingsDlg
        title: Tr.t("Load Settings File")
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: page.dc.loadSettingsFrom(Shell.urlToPath(selectedFile))
    }
    FileDialog {
        id: saveSettingsDlg
        title: Tr.t("Save Settings As")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "json"
        nameFilters: ["JSON files (*.json)", "All files (*)"]
        onAccepted: page.dc.saveSettingsTo(Shell.urlToPath(selectedFile))
    }

    // ---- engine switch: DepthCrafter | VDA | DVD | Blend, vertical tabs down the page's left edge
    // (EngineRail; user, 2026-12-21: the row under the stage tabs gave its height back) ----
    readonly property var engineNames: ["DC"].concat(h3 ? ["H3"] : [], ["VDA", "DVD", "Blend"])   // user, 2026-10-25: "rename the tab to vda"; 2026-12-21: DC
    readonly property var engineOrder: [0].concat(h3 ? [4] : [], [1, 2, 3])      // the tabs' engines: H3 right under DC (user, 2026-12-28)
    readonly property string engineSwitchName: "dcEngineSwitch"
    EngineRail {
        id: engineRail
        objectName: page.engineSwitchName
        x: 12
        y: 6
        z: 6
        model: page.engineNames
        tips: ["DepthCrafter"].concat(page.h3 ? ["H3Depth (MiniMax H3)"] : [], ["Video Depth Anything", "DVD", "Blend: two depth maps into one"])
        currentIndex: page.engineOrder.indexOf(page.engine)
        onActivated: (i) => page.engine = page.engineOrder[i]
    }
    // V2's gold sheen on H3's name too (user, 2026-12-22)
    Loader {
        active: page.h3 !== null
        sourceComponent: TabSheen { objectName: "h3Sheen"; bar: engineRail; index: 1 }
    }

    // ---- the page -------------------------------------------------------
    ColumnLayout {
        id: content
        objectName: "pageContent"
        x: 18 + engineRail.room
        y: 6
        width: page.width - 36 - engineRail.room
        spacing: Theme.gap
        opacity: page.engine === 0 ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(260) } }
        transform: Translate { x: page.engine === 0 ? 0 : page.engine === 4 ? 40 : -40; Behavior on x { NumberAnimation { duration: Theme.dur(320); easing.type: Easing.OutCubic } } }

        // the paths: DepthCrafterPage's shared Input Source (user, 2026-12-03: one set of boxes for DC, VDA and
        // DVD that stays put when the engine changes); this keeps its room
        Item {
            id: inputSourceSection
            objectName: "sharedPathsRoom"
            Layout.fillWidth: true
            implicitHeight: page.sharedPathsHeight
        }

        // ---- the settings, one card (user, 2026-12-21: compact, as Inpainting's), and Upcoming Jobs beside it ----
        Item {
            id: grid
            Layout.fillWidth: true
            implicitHeight: Math.max(dcParams.implicitHeight, page.bodyMin)
            readonly property real cardW: page.cardWidth
            readonly property real listX: cardW + Theme.gap

            Section {
                id: dcParams
                objectName: "dcParameters"
                title: "DepthCrafter"          // as the VDA and DVD pages' cards (user, 2026-12-21)
                width: grid.cardW
                height: Math.max(implicitHeight, dcQueue.height)
                enabled: page.idle
                spacing: 5

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    RowName { text: Tr.t("Inference Steps"); HoverTip { tip: page.help("inference_steps") } }
                    NumberStepper { objectName: "dcSteps"; st: page.st; key: "inference_steps"; from: 1; to: 100; valueWidth: 40 }
                    Item { Layout.fillWidth: true }
                    RowName { text: Tr.t("Size"); HoverTip { tip: page.help("resolution_preset") } }
                    PresetButton { dc: page.dc; st: page.st }
                    DcBox { key: "target_width"; boxWidth: 58; HoverTip { tip: page.help("target_width") } }
                    Caption { text: "×" }
                    DcBox { key: "target_height"; boxWidth: 58; HoverTip { tip: page.help("target_height") } }
                    DcSwitch { key: "auto_resolution_var"; text: "Auto"; help: page.help("auto_resolution") }
                }
                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.fgMutedIn(dcParams); opacity: 0.18 }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 30
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.alignment: Qt.AlignTop
                        spacing: Theme.rowGap
                        SettingLine {
                            title: "Window Size"; fill: true; help: page.help("window_size")
                            SliderRow { store: page.st; key: "window_size"; labelWidth: 0; from: 10; to: Math.max(200, Number(page.st.window_size) || 0); step: 5; typedStep: 1; decimals: 0; showValue: false; valueWidth: 0 }
                            DcBox { objectName: "dc_window_size"; key: "window_size"; boxWidth: 54 }      // any value: the slider goes by 5 (user, 2026-12-21)
                        }
                        SettingLine {
                            title: "Overlap"; fill: true; help: page.help("overlap")
                            SliderRow { store: page.st; key: "overlap"; labelWidth: 0; from: 0; to: Math.max(150, Number(page.st.overlap) || 0); step: 5; typedStep: 1; decimals: 0; showValue: false; valueWidth: 0 }
                            DcBox { objectName: "dc_overlap"; key: "overlap"; boxWidth: 54 }      // any value: the slider goes by 5 (user, 2026-12-21)
                        }
                        SettingLine { title: "Guidance Scale"; shown: !page.bh["dc.guidance_scale"]; help: page.help("guidance_scale"); DcBox { key: "guidance_scale"; boxWidth: 80 } }
                        SettingLine { title: "Seed"; help: page.help("seed"); SeedField { st: page.st } }
                        SettingLine { title: "Max Frames"; shown: !page.bh["dc.process_max_frames"]; help: page.help("process_length"); DcBox { key: "process_length"; boxWidth: 80 } Caption { text: Tr.t("-1 = all") } }
                        SettingLine { title: "Target FPS"; shown: !page.bh["dc.target_fps"]; help: page.help("target_fps"); DcBox { key: "target_fps"; boxWidth: 80 } Caption { text: Tr.t("-1 = original") } }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.alignment: Qt.AlignTop
                        spacing: Theme.rowGap
                        SettingLine {
                            title: "CPU Offload"; nameWidth: 122; help: page.help("cpu_offload")
                            DcDrop { key: "cpu_offload"; model: page.dc.choices.cpu_offload; boxWidth: 150 }
                        }
                        SettingLine {
                            title: "Output Format"; nameWidth: 122; help: page.help("merge_output_format")
                            DcDrop { key: "merge_output_format_var"; model: page.dc.choices.merge_output_format_var; boxWidth: 190 }
                        }
                        SettingLine {
                            title: "Encoder CRF"; nameWidth: 122; shown: !page.bh["dc.output_crf"]; help: page.help("output_crf")
                            DcBox { key: "output_crf_var"; numeric: false; boxWidth: 50 }
                            DcDrop { key: "output_preset_var"; model: page.dc.choices.output_preset_var; boxWidth: 110 }
                        }
                        // the switches in one line under the boxes, each right beside its name (user, 2026-12-21)
                        ColumnLayout {
                            objectName: "dcSwitches"
                            Layout.topMargin: 4
                            spacing: 4
                            DcSwitch { nameWidth: 122; gapAfter: 0
                                objectName: "dcTensorRT"
                                // the VAE and the UNet both (user, 2026-12-21: the "UNet Too" switch is gone, it follows this one)
                                key: "use_tensorrt_var"; text: "TensorRT"
                                // not installed: to Settings > Studio > Models to install it (user, 2026-10-29)
                                guard: () => Theme.needModel("tensorrt", "TensorRT isn't installed yet",
                                                             "Install NVIDIA TensorRT here, then turn TensorRT on again.")
                                help: "Runs DepthCrafter through NVIDIA TensorRT: about 1.8 to 2 times as fast overall. The first clip at a new "
                                      + "size or Window Size waits several minutes while its engines are built (about 3 GB of disk); after that "
                                      + "they're reused, for shorter clips too. The depth is not bit-identical: about 1.7 10-bit codes from exact "
                                      + "on average, mostly the whole frame a code or two brighter. Not with CPU Offload \"sequential\"."
                            }
                            DcSwitch { nameWidth: 122; gapAfter: 0; key: "latent_checkpoint_var"; text: "Save Checkpoint"; help: page.help("latent_checkpoint") }
                            // as the other stages' Resume (user, 2026-10-25)
                            DcSwitch { nameWidth: 122; gapAfter: 0
                                objectName: "dcResume"
                                key: "move_to_finished"; text: "Resume"
                                help: page.help("move_to_finished")
                                      || "On: each clip whose depth map is done moves into a 'finished' folder inside the input "
                                       + "folder (a failed one into 'failed'), so the next Start skips it and an interrupted batch "
                                       + "picks up where it stopped. Off: the clips stay where they are, and every Start runs them "
                                       + "all again -- and Splatting, which reads them from 'finished', needs its Source Clips "
                                       + "pointed at this folder instead. Restore Finished moves them back."
                            }
                        }
                    }
                }

                // the settings touched less often, folded; a dot on the bar says one of them is on
                SettingDrawer {
                    objectName: "dcRangeDrawer"
                    headName: "dcRangeDrawerHead"
                    title: "Depth Range"
                    inkFrom: dcParams
                    Layout.topMargin: 4
                    visible: !page.bh["dc.stabilize_depth"] || !page.bh["dc.percentile_norm"]
                    inUse: !!page.st.stabilize_depth_var || !!page.st.full_percentile_norm_var
                    open: page.rangeOpen
                    onToggled: page.rangeOpen = !page.rangeOpen
                    help: "How the depth is scaled across the clip: keeping its scale steady, and the percentiles its range is taken from."
                    DcCheck { key: "stabilize_depth_var"; shown: !page.bh["dc.stabilize_depth"]; text: "Stabilize Depth Scale"; help: page.help("stabilize_depth") }
                    FieldRow {
                        label: "   ↳ Reference"
                        help: page.help("stabilize_ref_mode")
                        shown: !!page.st.stabilize_depth_var && !page.bh["dc.stabilize_depth"]
                        RowLayout {
                            spacing: 8
                            DcDrop { key: "stabilize_ref_mode_var"; model: page.dc.choices.stabilize_ref_mode_var; boxWidth: 100 }
                            Caption { text: Tr.t("Index") }
                            // Stays visible but inactive in "auto": a live option of a
                            // section in use, unlike the section as a whole (v1).
                            DcBox { key: "stabilize_ref_index_var"; boxWidth: 64; enabled: page.st.stabilize_ref_mode_var === "manual" }
                        }
                    }
                    FieldRow {
                        label: "   ↳ Smooth"
                        help: page.help("stabilize_smooth_window")
                        shown: !!page.st.stabilize_depth_var && !page.bh["dc.stabilize_depth"]
                        DcBox { key: "stabilize_smooth_window_var"; boxWidth: 64 }
                    }
                    DcCheck { key: "full_percentile_norm_var"; shown: !page.bh["dc.percentile_norm"]; text: "Percentile Output Norm"; help: page.help("full_percentile_norm") }
                    FieldRow {
                        label: "   ↳ Low % / High %"
                        help: page.help("full_norm_low_perc")
                        shown: !!page.st.full_percentile_norm_var && !page.bh["dc.percentile_norm"]
                        RowLayout {
                            spacing: 8
                            DcBox { key: "full_norm_low_perc_var"; boxWidth: 72 }
                            DcBox { key: "full_norm_high_perc_var"; boxWidth: 72 }
                        }
                    }
                    // Auto top (user, 2026-10-12): the range from the clip's usual frames only
                    DcCheck {
                        key: "full_norm_auto_top_var"
                        shown: !!page.st.full_percentile_norm_var && !page.bh["dc.percentile_norm"]
                        text: "   ↳ Auto Top (let brief close passes clip)"
                        help: page.help("full_norm_auto_top")
                    }
                }
                SettingDrawer {
                    objectName: "dcSegmentsDrawer"
                    headName: "dcSegmentsDrawerHead"
                    title: "Segments & Extra Outputs"
                    inkFrom: dcParams
                    Layout.topMargin: 4
                    inUse: !!page.st.process_as_segments_var || !!page.st.enable_dual_output_robust_norm || !!page.st.save_final_output_json_var
                    open: page.segmentsOpen
                    onToggled: page.segmentsOpen = !page.segmentsOpen
                    help: "Processing a long clip in segments, for a card short of memory, and how they are merged; a second depth map at its own range; the sidecar JSON."
                    DcCheck { key: "process_as_segments_var"; text: "Process as Segments (Low VRAM Mode)"; help: page.help("process_as_segments") }
                    RowLayout {
                        objectName: "dcMergeOptions"
                        visible: !!page.st.process_as_segments_var
                        Layout.fillWidth: true
                        Layout.leftMargin: 14
                        spacing: 24
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.alignment: Qt.AlignTop
                            spacing: Theme.rowGap
                            DcCheck { key: "keep_intermediate_npz_var"; text: "Keep intermediate NPZ"; help: page.help("keep_npz") }
                            FieldRow {
                                label: "   ↳ Min thresh. to Keep"
                                labelWidth: 160
                                help: page.help("min_frames_npz")
                                enabled: !!page.st.keep_intermediate_npz_var
                                DcBox { key: "min_frames_to_keep_npz_var"; boxWidth: 72 }
                            }
                            FieldRow {
                                label: "   ↳ Segment Format"
                                labelWidth: 160
                                help: page.help("segment_visual_format")
                                enabled: !!page.st.keep_intermediate_npz_var
                                DcDrop { key: "keep_intermediate_segment_visual_format_var"; model: page.dc.choices.keep_intermediate_segment_visual_format_var; boxWidth: 140 }
                            }
                            FieldRow {
                                label: "Alignment Method"
                                labelWidth: 160
                                help: page.help("merge_alignment_method")
                                DcDrop { key: "merge_alignment_method_var"; model: page.dc.choices.merge_alignment_method_var; boxWidth: 140 }
                            }
                            FieldRow {
                                label: "Output Suffix"
                                labelWidth: 160
                                help: page.help("merge_output_suffix")
                                DcBox { key: "merge_output_suffix_var"; numeric: false; boxWidth: 140 }
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.alignment: Qt.AlignTop
                            spacing: Theme.rowGap
                            DcCheck { key: "merge_dither_var"; text: "Dithering"; help: page.help("merge_dither") }
                            FieldRow {
                                label: "   ↳ Strength"
                                labelWidth: 160
                                help: page.help("merge_dither_strength")
                                enabled: !!page.st.merge_dither_var
                                DcBox { key: "merge_dither_strength_var"; boxWidth: 72 }
                            }
                            DcCheck { key: "merge_gamma_correct_var"; text: "Gamma Adjust"; help: page.help("merge_gamma") }
                            FieldRow {
                                label: "   ↳ Value"
                                labelWidth: 160
                                help: page.help("merge_gamma_value")
                                enabled: !!page.st.merge_gamma_correct_var
                                DcBox { key: "merge_gamma_value_var"; boxWidth: 72 }
                            }
                            DcCheck { key: "merge_percentile_norm_var"; text: "Normalization"; help: page.help("merge_percentile_norm") }
                            FieldRow {
                                label: "   ↳ Low / High"
                                labelWidth: 160
                                help: page.help("merge_norm_low_perc")
                                enabled: !!page.st.merge_percentile_norm_var
                                RowLayout {
                                    spacing: 8
                                    DcBox { key: "merge_norm_low_perc_var"; boxWidth: 64 }
                                    DcBox { key: "merge_norm_high_perc_var"; boxWidth: 64 }
                                }
                            }
                        }
                    }
                    DcCheck { key: "save_final_output_json_var"; shown: !page.bh["dc.save_final_json"]; text: "Save Sidecar JSON for Final Output"; help: page.help("save_final_json") }
                    DcCheck { shown: !page.bh["dc.secondary_output"]; key: "enable_dual_output_robust_norm"; text: "Enable Secondary Output"; help: page.help("enable_secondary_output") }
                    FieldRow {
                        label: "Depth Output Range (0-1)"
                        labelWidth: 176
                        help: page.help("robust_norm_output_min")
                        shown: !!page.st.enable_dual_output_robust_norm && !page.bh["dc.secondary_output"]
                        RowLayout {
                            spacing: 8
                            DcBox { key: "robust_norm_output_min"; boxWidth: 64 }
                            DcBox { key: "robust_norm_output_max"; boxWidth: 64 }
                        }
                    }
                    FieldRow {
                        label: "Clipped Output % Range"
                        labelWidth: 176
                        help: page.help("robust_norm_low_percentile")
                        shown: !!page.st.enable_dual_output_robust_norm && !page.bh["dc.secondary_output"]
                        RowLayout {
                            spacing: 8
                            DcBox { key: "robust_norm_low_percentile"; boxWidth: 64 }
                            DcBox { key: "robust_norm_high_percentile"; boxWidth: 64 }
                        }
                    }
                    FieldRow {
                        label: "Output Suffix"
                        labelWidth: 176
                        help: page.help("robust_output_suffix")
                        shown: !!page.st.enable_dual_output_robust_norm && !page.bh["dc.secondary_output"]
                        DcBox { key: "robust_output_suffix"; numeric: false; boxWidth: 150 }
                    }
                }
            }

            // Upcoming Jobs (user, 2026-10-10): the clips a Start would process -- at least as
            // tall as the columns, and down to the action bar when the window has the room. It
            // isn't part of the grid's height, so the page never asks for more for it.
            JobQueue {
                objectName: "dcJobQueue"
                x: grid.listX
                width: Math.max(0, grid.width - x)
                height: Math.max(grid.height, actionBar.y - Theme.gap - content.y - grid.y)
                source: page.dc.jobClips
                compactHead: true
                pickRows: true               // a click on a clip prices it in the VRAM estimate
                id: dcQueue
                ctl: page.dc
                busy: page.dc.busy
                // only ever the job's clips ("N/A" between them, which names none)
                trustRunning: true
                running: page.dc.busy && page.dc.clipName && page.dc.clipName !== "N/A" ? String(page.dc.clipName) : ""
                progress: typeof JobStats !== "undefined" && JobStats.stage === "depthcrafter" ? JobStats.fraction : 0
                countText: page.dc.progressCount || ""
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
                             // no depth to give (user, 2026-11-08: end credits): straight to the Merged folder
                             { id: "flat", text: "Render as 2D Full SBS (No Depth)" },
                             { id: "send", text: "Send to Splatting", whenDone: true }]
                onRowAction: (id, path) => {
                    if (id === "run") page.dc.startClip(path)
                    else if (id === "test") page.dc.testClip(path)      // into Test Renders (user, 2026-10-15)
                    else if (id === "finished") page.dc.jobClips.moveToFinished(path)
                    else if (id === "flat") flatSbsDlg.show(page.dc, path)     // asks where first
                    else if (id === "send") sendOn(path, page.dc, "splatting", Splatting, 1)
                }
            }
        }
    }

    FlatSbsDialog { id: flatSbsDlg }

    // ---- action bar -----------------------------------------------------
    ActionBar {
        consoleRef: page.consoleRef     // Open Console in the slab's corner (user, 2026-12-05)
        id: actionBar
        statsStage: "depthcrafter"
        // one row, the VRAM estimate in it while no job runs (user, 2026-12-21)
        compact: true
        estimate: dcEst
        pickedPath: dcQueue.pickedPath
        estimateClip: dcEst.picked ? dcQueue.shortName(dcQueue.clipNames[dcEst.pickedIndex] || "") : ""
        estimateSettings: JSON.stringify(dcEst.opts)
        clipFacts: [page.dc.clipName, page.dc.clipResolution, page.dc.clipFrames && page.dc.clipFrames !== "N/A" ? page.dc.clipFrames + " frames" : "",
                    page.dc.progressCount ? "clip " + page.dc.progressCount : ""]
        onOpenOutput: page.dc.openOutputFolder()
        // the segment tools, only while segments are on
        moreActions: runDc.actions.concat(!!page.st.process_as_segments_var && !page.bh["dc.remerge"]
            ? [{ name: "dcRemerge", text: "Re-Merge Segments...", enabled: page.idle, run: () => remergeMetaDlg.open() },
               { name: "dcVisuals", text: "Generate Segment Visuals...", enabled: page.idle, run: () => visualsMetaDlg.open() }] : [])
        opacity: page.engine === 0 ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(260) } }
        anchors.left: parent.left
        anchors.right: parent.right
        // this stage's own tips, typed out above the bar (user, 2026-09-27)
        tips: Tips.forStage("depthcrafter")      // studio/qml/Studio/tips.js: Settings > Tips lists them all
        anchors.bottom: parent.bottom
        anchors.margins: 12
        anchors.leftMargin: 18 + engineRail.room; anchors.rightMargin: 18     // in line with the cards
        busy: page.dc.busy
        done: page.dc.progressDone
        total: page.dc.progressTotal
        status: page.dc.status

        AccentButton {
            text: "Start"
            iconGlyph: Theme.icon.play
            enabled: page.idle
            onClicked: page.dc.start()
            HoverTip { tip: page.help("start_button") }
        }
        AccentButton {
            text: "Cancel"
            kind: "outline"
            objectName: "dcCancel"
            enabled: page.dc.busy
            // asks, then stops now (audit #13)
            onClicked: (page.prompt ? page.prompt.askStop({ stage: "DepthCrafter", safeText: "Stop after this segment", safeDetail: "the segment being processed finishes and is kept; Resume carries on from the next one. (A clip processed whole, without segments, finishes first.)", onSafe: () => page.dc.cancelAtSafePoint(), onYes: () => page.dc.cancel() })
                         : page.dc.cancel())
            HoverTip { tip: page.help("cancel_button") }
        }
    }
    RunThrough { id: runDc; stage: "depthcrafter"; idle: page.idle; count: dcQueue.clipNames.length - dcQueue.archivedCount }
    DepthEstimate {
        id: dcEst
        objectName: "dcEstimate"
        engine: "depthcrafter"
        st: page.st
        queue: dcQueue
        busy: page.dc.busy
        keys: ["target_width", "target_height", "window_size", "overlap", "inference_steps", "cpu_offload",
               "use_tensorrt_var", "process_as_segments_var", "process_length"]
    }

    // v1's menus for this stage. Main puts them on the menu bar after the
    // Studio / View / GPU menus while this tab is showing.
    readonly property var stageMenus: engine === 1 ? vdaPage.stageMenus : engine === 2 ? dvdPage.stageMenus
                                    : engine === 3 ? blendPage.stageMenus
                                    : engine === 4 && h3Page.item ? h3Page.item.stageMenus
                                                                        : [fileMenu, helpMenu]
    // ...and after them, the custom resolution presets (user, 2026-10-05)
    readonly property Component settingsExtra: Component { DcPresetEditor { dc: page.dc } }

    StudioMenu {
        id: fileMenu
        title: "File"
        MenuItem { text: "Load Settings..."; enabled: page.idle; onTriggered: loadSettingsDlg.open() }
        MenuItem { text: "Save Settings As..."; enabled: page.idle; onTriggered: saveSettingsDlg.open() }
        MenuItem {
            text: "Reset to Default"
            property string tip: "Puts every setting on this stage back to its default. Asks first."
            enabled: page.idle
            onTriggered: page.confirm("Reset Settings", "Are you sure you want to reset all settings to their default values?",
                                      "Reset", () => page.dc.resetDefaults())
        }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem {
            text: "Restore Finished Input Files..."
            enabled: page.idle
            onTriggered: page.confirm("Restore Finished Input Files",
                                      "Are you sure you want to move original input files from the 'Finished' subfolder back to their original input directory?",
                                      "Restore", () => page.dc.restoreInputs("finished"))
        }
        MenuItem {
            text: "Restore Failed Input Files..."
            enabled: page.idle
            onTriggered: page.confirm("Restore Failed Input Files",
                                      "Are you sure you want to move original input files from the 'Failed' subfolder back to their original input directory?",
                                      "Restore", () => page.dc.restoreInputs("failed"))
        }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem {
            text: "Use Local Models Only"
            checkable: true
            enabled: page.idle
            checked: !!page.st.use_local_models_only_var
            onTriggered: page.st.use_local_models_only_var = checked
        }
        MenuItem {
            text: "Use " + Theme.sageName
            checkable: true
            checked: !!page.st.use_sageattention_var
            onTriggered: page.st.use_sageattention_var = checked
        }
    }

    StudioMenu {
        id: helpMenu
        title: "Help"
        MenuItem {
            text: "Enable Debug Logging"
            checkable: true
            enabled: page.idle
            checked: !!page.st.debug_logging
            onTriggered: page.st.debug_logging = checked
        }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem {
            text: "GUI Overview"
            property string tip: "A tour of this stage's settings."
            onTriggered: page.prompt.ask({ title: "GUI Overview", message: page.help("general_gui_overview"),
                                           buttons: [{ text: "OK", code: 1, kind: "filled" }] })
        }
    }

    // ---- Video Depth Anything ------------------------------------------------
    VdaPage {
        id: vdaPage
        objectName: "vdaPage"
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
        transform: Translate { x: page.engine === 1 ? 0 : page.engine > 1 && page.engine < 4 ? -40 : 40; Behavior on x { NumberAnimation { duration: Theme.dur(320); easing.type: Easing.OutCubic } } }
    }

    // ---- DVD (user, 2026-11-07) -----------------------------------------------------------
    DvdPage {
        id: dvdPage
        objectName: "dvdPage"
        sharedPathsHeight: page.sharedPathsHeight
        x: engineRail.room
        y: 0
        width: page.width - x
        height: page.height - y
        prompt: page.prompt
        consoleRef: page.consoleRef
        opacity: page.engine === 2 ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(260) } }
        transform: Translate { x: page.engine === 2 ? 0 : page.engine === 3 ? -40 : 40; Behavior on x { NumberAnimation { duration: Theme.dur(320); easing.type: Easing.OutCubic } } }
    }

    // ---- Blend: the two maps into one (user, 2026-10-26) ------------------------------
    BlendPage {
        id: blendPage
        objectName: "blendPage"
        x: engineRail.room
        y: 0
        width: page.width - x
        height: page.height - y
        prompt: page.prompt
        consoleRef: page.consoleRef
        opacity: page.engine === 3 ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(260) } }
        transform: Translate { x: page.engine === 3 ? 0 : 40; Behavior on x { NumberAnimation { duration: Theme.dur(320); easing.type: Easing.OutCubic } } }
    }

    // ---- H3 ----
    Loader {
        id: h3Page
        objectName: "h3PageLoader"
        active: page.h3 !== null
        source: "H3Page.qml"
        x: engineRail.room
        y: 0
        width: page.width - x
        height: page.height - y
        onLoaded: {
            item.prompt = Qt.binding(() => page.prompt)
            item.consoleRef = Qt.binding(() => page.consoleRef)
            item.sharedPathsHeight = Qt.binding(() => page.sharedPathsHeight)
        }
        opacity: page.engine === 4 ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(260) } }
        transform: Translate { x: page.engine === 4 ? 0 : -40; Behavior on x { NumberAnimation { duration: Theme.dur(320); easing.type: Easing.OutCubic } } }
    }

    // ---- Input Source, shared by DepthCrafter, VDA and DVD (user, 2026-12-03) -------------------------
    // One set of path boxes over the three engines' pages: it stays put while they fade and slide, and every
    // path set in it -- or by any engine (Import from Scene Cut, a chapter) -- is every engine's. Each page
    // keeps its room (inputSourceSection there). Blend has its own maps; it fades out over Blend.
    readonly property var engineCtl: engine === 1 ? vdaPage.vda : engine === 2 ? dvdPage.dvd : engine === 4 && h3 ? h3 : dc
    readonly property var credit: engine === 4 && h3Page.item ? h3Page.item.credit : null      // Main's status line
    readonly property var pathSettings: [dc.settings, vdaPage.st, dvdPage.st].concat(h3 ? [h3.settings] : [])
    readonly property bool anyDepthBusy: dc.busy || vdaPage.vda.busy || dvdPage.dvd.busy || (h3 !== null && h3.busy)
    readonly property real sharedPathsHeight: sharedPaths.height
    readonly property var inputTypes: engine === 0
        ? ["mp4", "avi", "mov", "mkv", "webm", "flv", "gif", "png", "jpg", "jpeg", "bmp", "tiff", "exr"]
        : ["mp4", "avi", "mov", "mkv", "webm", "flv", "gif"]
    function sharePath(key, v) {
        v = String(v || "")
        for (const s of pathSettings) if (s && String(s[key] || "") !== v) s[key] = v
    }
    // a path changed anywhere (a box, Import from Scene Cut, a chapter, a loaded settings file): everyone's
    QtObject {
        id: pathSync
        property string dcIn: page.st.input_dir_or_file_var || ""
        property string vdaIn: vdaPage.st.input_dir_or_file_var || ""
        property string dvdIn: dvdPage.st.input_dir_or_file_var || ""
        property string dcOut: page.st.output_dir || ""
        property string vdaOut: vdaPage.st.output_dir || ""
        property string dvdOut: dvdPage.st.output_dir || ""
        property string h3In: page.h3 ? page.h3.settings.input_dir_or_file_var || "" : ""
        property string h3Out: page.h3 ? page.h3.settings.output_dir || "" : ""
        onH3InChanged: if (page.h3) page.sharePath("input_dir_or_file_var", h3In)
        onH3OutChanged: if (page.h3) page.sharePath("output_dir", h3Out)
        onDcInChanged: page.sharePath("input_dir_or_file_var", dcIn)
        onVdaInChanged: page.sharePath("input_dir_or_file_var", vdaIn)
        onDvdInChanged: page.sharePath("input_dir_or_file_var", dvdIn)
        onDcOutChanged: page.sharePath("output_dir", dcOut)
        onVdaOutChanged: page.sharePath("output_dir", vdaOut)
        onDvdOutChanged: page.sharePath("output_dir", dvdOut)
    }
    // at start: DepthCrafter's paths are everyone's, whichever engine shows
    Component.onCompleted: {
        const last = Shell.lastDepthModel
        if (engineOrder.indexOf(last) >= 0) engine = last
        else if (h3 && h3.weightsInstalled) engine = 4  // once: a set-up finishing doesn't move the page
        const s = page.dc.settings
        page.sharePath("input_dir_or_file_var", s.input_dir_or_file_var)
        page.sharePath("output_dir", s.output_dir)
    }
    FolderPicker {
        id: sharedInDlg
        objectName: "sharedInputPicker"
        title: page.engine === 0 ? "Input: a folder, or a single video, image or sequence frame"
                                 : "Input: a folder of videos, or a single video"
        allowFiles: true
        fileTypes: page.inputTypes
        currentFolder: page.engineCtl.settings.input_dir_or_file_var
        onAccepted: page.sharePath("input_dir_or_file_var", selectedPath)
    }
    FolderPicker {
        id: sharedOutDlg
        objectName: "sharedOutputPicker"
        title: "Output folder"
        currentFolder: Shell.pathToUrl(page.engineCtl.settings.output_dir)
        onAccepted: page.sharePath("output_dir", Shell.urlToPath(selectedFolder))
    }
    Section {
        sunk: true                          // the folders: sunk in, the fields raised (user, 2026-12-04)
        id: sharedPaths
        objectName: "sharedInputSource"
        x: 18 + engineRail.room
        y: 6
        width: page.width - 36 - engineRail.room
        z: 5
        title: "Input Source"
        slim: true                          // one row, no heading (user, 2026-12-21)
        bodyShown: !page.pathsFolded
        enabled: !page.anyDepthBusy
        opacity: page.engine !== 3 ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(260) } }
        headerRight: [
            ImportButton {
                visible: page.engineCtl.sceneCutDescription.length > 0
                text: "Import from Scene Cut"
                onClicked: page.engineCtl.importFromSceneCut()
                about: "Fill this stage's folders from the most recent Scene Cut split: in a project, "
                         + "its chapter's folders, Output too.\n"
                         + "Clicking replaces whatever those fields currently hold.\n\n"
                         + (page.engineCtl.hasProject ? "Fills:\n" : "Most recent job:\n") + page.engineCtl.sceneCutDescription
            },
            ChangeFoldersButton {
                iconOnly: true
                open: !page.pathsFolded
                manual: !page.chapterMode
                onClicked: page.toggleFolders()
                paths: [{ label: "Input Folder/File", value: page.engineCtl.settings.input_dir_or_file_var },
                        { label: "Output Folder", value: page.engineCtl.settings.output_dir }]
            },
            ChapterPicker { visible: page.engineCtl.hasProject || Shell.markers.any; dc: page.engineCtl; onPicked: page.foldersOpen = false }
        ]
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            PathBox {
                owner: page.engineCtl
                objectName: "dmInputBox"
                anywhere: page.engine !== 3 ? page : null       // a drop anywhere on the tab (Blend has its own maps)
                slim: true
                key: "input_dir_or_file_var"
                label: "Input Folder/File"
                path: page.engineCtl.settings.input_dir_or_file_var || ""
                files: page.inputTypes
                slash: false
                help: page.engineCtl.help["input_dir_or_file"] || ""
                onPicked: (p) => page.sharePath("input_dir_or_file_var", p)
                onBrowse: sharedInDlg.open()
            }
            PathBox {
                owner: page.engineCtl
                objectName: "dmOutputBox"
                slim: true
                key: "output_dir"
                label: "Output Folder"
                path: page.engineCtl.settings.output_dir || ""
                progressOf: page.engineCtl.settings.input_dir_or_file_var || ""  // its input's clips done (2026-12-03)
                slash: false
                help: page.engineCtl.help["output_dir"] || ""
                onPicked: (p) => page.sharePath("output_dir", p)
                onBrowse: sharedOutDlg.open()
            }
        }
    }
}
