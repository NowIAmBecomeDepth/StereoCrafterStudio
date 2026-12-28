import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import Studio
import "tips.js" as Tips

// Inpainting V2 (Wan VACE), v1's arrangement (inpainting_gui_v2.create_widgets):
//
//   V2 Weights     (only while V2's weights are missing or downloading)
//   Paths          Input file/folder [Browse Folder][Select File], Output folder
//   Parameters     V2Settings (2026-12-11): steps + Direction, chunks, Tiles, Sampling, Memory, the VRAM dial
//   Upcoming Jobs, Current Clip Info under it
//   Progress     V1's ActionBar: ring, sec/it, the clip's bar + ETA, frames inpainted, status,
//                [Start][Stop]   [Restore Finished]   (Load / Save V2 Settings: Settings > Inpainting)
//
// The work is v1's own (stages/inpainting_v2: the generated runner). v1's
// modal dialogs arrive as InpaintingV2.message and are asked in the page.
Item {
    id: page
    property var prompt: null
    property real sharedPathsHeight: 0     // InpaintingPage's shared Folders (2026-12-03)
    signal openEncoding()           // Inpainting's Encoding Options (InpaintingPage's dialog)
    property var consoleRef: null   // the console window: the Progress heading's Open Console
    readonly property var wan: InpaintingV2
    readonly property var st: wan.settings
    // MMGP streaming picked: FP8 Math is offered (user, 2026-10-31)
    readonly property bool mmgp: String(st.offload_mode).toLowerCase().indexOf("mmgp") === 0
    // the 8-bit Math switch this card shows is ticked: FP8 (RTX 40/50) or Int8 (RTX 20/30) -- Torch Compile hides
    readonly property bool eightBitOn: wan.eightBitMath === "int8" ? !!st.use_int8_matmul
                                                                   : (wan.eightBitMath === "fp8" && !!st.use_fp8_matmul)
    readonly property var tips: wan.tips
    readonly property real requiredHeight: content.y + content.implicitHeight + Theme.gap + actionBar.implicitHeight + 12
    // The Fewer-Steps LoRA ticked but not downloaded (user, 2026-11-28): asked before any run starts -- the
    // Models window at its row, or the run without it (Euler at 15 steps, as the engine falls back), or neither
    function withLora(go) {
        if (!st.use_distill_lora || wan.distillLoraAvailable || !page.prompt) { go(); return }
        page.prompt.ask({
            title: "Fewer-Steps LoRA not downloaded",
            message: "Inpainting V2's speed comes from the Fewer-Steps LoRA, and it isn't in the models folder yet. "
                     + "Without it V2 runs at 15 steps instead of 3-5, about three times as long.\n\n"
                     + "Get it from the Models page (1.25 GB), then start again.",
            buttons: [{ text: "Open Models", code: 1, kind: "filled" }, { text: "Run Without It", code: 2, kind: "tonal" },
                      { text: "Cancel", code: 0, kind: "ghost" }],
            onDone: (code) => { if (code === 1) Theme.modelsRequested("distill_lora"); else if (code === 2) go() }
        })
    }
    // The Clean Edges LoRA not downloaded (user, 2026-12-27): said when the page opens, once per Studio run -- what V2's
    // fills look like without it, and the Models window at its row
    property bool edgeAsked: false
    function askEdgeLora() {
        if (edgeAsked || !page.visible || !page.prompt || wan.edgeLoraAvailable) return
        edgeAsked = true
        page.prompt.ask({
            title: "Clean Edges LoRA needed",
            message: "Inpainting V2 needs the Clean Edges LoRA to fill cleanly beside people and things, and it isn't "
                     + "in the models folder yet.\n\n"
                     + "Without it V2 still runs, but its fills can have thin lines traced along hair and heads, a glow "
                     + "off a face, invented pieces such as an extra ear or cheek, and a colour that's too bright beside "
                     + "the background.\n\n"
                     + "Get it from the Models page (202 MB). V2 uses it along with the Fewer-Steps LoRA, with nothing "
                     + "to turn on.",
            buttons: [{ text: "Open Models", code: 1, kind: "filled" }, { text: "Not Now", code: 0, kind: "ghost" }],
            onDone: (code) => { if (code === 1) Theme.modelsRequested("edge_lora") }
        })
    }
    // after the page's slide in, and only if it is still the page shown
    Timer { id: edgeAskTimer; interval: 400; onTriggered: page.askEdgeLora() }
    // chapter folders made on disk since: in the list when the page shows
    onVisibleChanged: {
        if (!visible) { edgeAskTimer.stop(); return }
        wan.refreshImport(); wan.refreshChapters()
        if (!edgeAsked) edgeAskTimer.restart()
    }

    component Body: Text {
        color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
        wrapMode: Text.WordWrap
    }

    Connections {
        target: page.wan
        function onMessage(kind, title, text) {
            page.prompt.ask({ title: title, message: text, buttons: [{ text: "OK", code: 1, kind: "filled" }] })
        }
        function onToast(kind, title, text) { Theme.toast(kind, title, text) }
    }

    readonly property string videoFilter: "Video files (*.mp4 *.mkv *.mov *.avi *.webm)"
    // one picker for a folder or a single clip (user, 2026-10-05: FolderPicker, Columns)
    FolderPicker {
        id: inFolderDlg; title: "Input: a folder, or a single video"
        allowFiles: true
        fileTypes: ["mp4", "mkv", "mov", "avi", "webm"]
        currentFolder: page.st.input_folder
        onAccepted: page.st.input_folder = selectedPath.replace(/\\/g, "/")
    }
    FolderPicker {
        id: outFolderDlg; title: "Output folder"
        currentFolder: Shell.pathToUrl(page.st.output_folder)
        onAccepted: page.st.output_folder = Shell.urlToPath(selectedFolder).replace(/\\/g, "/")
    }

    ColumnLayout {
        id: content
        objectName: "pageContent"
        x: 18
        y: 6
        width: parent.width - 36
        height: Math.max(implicitHeight, actionBar.y - Theme.gap - y)    // down to the foot
        spacing: Theme.gap

        // the paths: InpaintingPage's shared Folders (user, 2026-12-03: one set of boxes for V1 and V2 that
        // stays put when the engine changes; M2S keeps its own); this keeps its room
        Item {
            id: foldersRoom
            objectName: "sharedPathsRoom"
            Layout.fillWidth: true
            implicitHeight: page.sharedPathsHeight
        }

        // V2's weights to download, only while they're missing or a download runs (user, 2026-12-11: the
        // Experimental notice went -- "it's finally moving out of that stage"; its findings and How to get a better
        // result are the Parameters heading's (i), V2Settings)
        Section {
            title: "V2 Weights"
            shown: dlBlock.wanted
            // Download V2 Weights (user, 2026-10-18: as SAM 3 and ROSE have): only while they aren't
            // all here, or a download runs. The sizes are weights.py's, per file, left to fetch.
            ColumnLayout {
                id: dlBlock
                objectName: "v2WeightsBlock"
                Layout.fillWidth: true
                spacing: 6
                readonly property var dl: page.wan.download
                readonly property bool running: !!dl.what
                // read again whenever a download starts, moves or ends
                readonly property var need: (dl, page.wan.weightsNeed())
                readonly property var fp8: (dl, page.wan.fp8Need())
                readonly property bool fp8Picked: String(page.st.offload_mode).toLowerCase().indexOf("fp8") === 0
                // wanted, not `visible` (that is false while its section is folded): the section shows on this
                readonly property bool wanted: running || !page.wan.weightsInstalled || (fp8Picked && !page.wan.fp8Installed)
                visible: wanted

                function ask(what, n) {
                    const lines = n.parts.map(p => "  " + p.name + ": " + p.left
                                              + (p.left !== p.size ? " left of " + p.size : ""))
                    page.prompt.ask({
                        title: what === "fp8" ? "Download StereoCrafter2 FP8?" : "Download V2's weights?",
                        message: "From Hugging Face into " + n.folder + ":\n\n" + lines.join("\n")
                                 + "\n\n" + n.size + " in all" + (n.free ? " (" + n.free + " free on that drive)" : "")
                                 + ". Windows shows it as about " + (n.bytes / 1073741824).toFixed(1) + " GB.\n\n"
                                 + "It runs in the background and can be stopped: the next Download carries on "
                                 + "where it stopped. The models are under their own licences (see the README).",
                        buttons: [{ text: "Download", code: 1, kind: "filled" }, { text: "Cancel", code: 0, kind: "ghost" }],
                        onDone: (code) => { if (code === 1) { if (what === "fp8") page.wan.downloadFp8(); else page.wan.downloadWeights() } }
                    })
                }

                RowLayout {
                    visible: !dlBlock.running && !page.wan.weightsInstalled
                    Layout.fillWidth: true
                    spacing: 10
                    Body {
                        objectName: "weightsStorageNote"
                        Layout.fillWidth: true
                        text: Tr.t("Its weights aren't on this PC yet: " + dlBlock.need.size + " to download"
                              + (dlBlock.need.size !== dlBlock.need.total ? " (of " + dlBlock.need.total + ")" : "")
                              + " -- Wan 2.1 VACE's text encoder, VAE and tokenizer, and StereoCrafter2.")
                    }
                    AccentButton {
                        objectName: "v2DownloadWeights"
                        text: "Download V2 Weights"
                        kind: "outline"
                        iconGlyph: Theme.icon.importIcon
                        enabled: !page.wan.busy
                        onClicked: dlBlock.ask("weights", page.wan.weightsNeed())
                        HoverTip { tip: "Downloads only the files V2 loads, " + dlBlock.need.total + ", into the weights folder." }
                    }
                }
                RowLayout {
                    visible: !dlBlock.running && page.wan.weightsInstalled && dlBlock.fp8Picked && !page.wan.fp8Installed
                    Layout.fillWidth: true
                    spacing: 10
                    Body {
                        objectName: "fp8StorageNote"
                        Layout.fillWidth: true
                        text: Tr.t("FP8 resident runs a pre-quantized StereoCrafter2: " + dlBlock.fp8.size
                              + " more to download (it needs about 20 GB of VRAM).")
                    }
                    AccentButton {
                        objectName: "v2DownloadFp8"
                        text: "Download FP8 Model"
                        kind: "outline"
                        iconGlyph: Theme.icon.importIcon
                        enabled: !page.wan.busy
                        onClicked: dlBlock.ask("fp8", page.wan.fp8Need())
                    }
                }
                RowLayout {
                    visible: dlBlock.running
                    Layout.fillWidth: true
                    spacing: 8
                    ProgressBar {
                        objectName: "v2DownloadProgress"
                        Layout.fillWidth: true
                        from: 0; to: 1; value: dlBlock.dl.progress || 0
                        background: Rectangle { implicitHeight: 6; radius: 3; color: Theme.trough }
                        contentItem: Item { Rectangle { width: parent.parent.visualPosition * parent.width; height: 6; radius: 3; color: Theme.accent } }
                    }
                    AccentButton {
                        objectName: "v2DownloadStop"
                        text: "Stop"
                        kind: "ghost"
                        onClicked: page.wan.cancelDownload()
                        HoverTip { tip: "Stops the download. What came down is kept: the next Download carries on from there." }
                    }
                }
                Text {
                    objectName: "v2DownloadStatus"
                    visible: dlBlock.running
                    Layout.fillWidth: true
                    text: Tr.t(dlBlock.dl.text || "")
                    color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                    font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize + 1
                    elide: Text.ElideRight
                }
            }
        }


        // the settings on the left, Upcoming Jobs beside them (user, 2026-10-11: V1's clip list
        // for V2 too), so the page keeps its height
        RowLayout {
            id: v2SettingsRow
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.gap
            ColumnLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: 3
                Layout.minimumWidth: 760             // the card's two columns, as V1's
                Layout.fillHeight: true
                spacing: Theme.gap
                // one card (user, 2026-12-11); its VRAM estimate and the clip's facts are the Progress foot's (2026-12-21)
                V2Settings { id: v2Settings; page: page; queue: v2Queue; Layout.fillWidth: true; Layout.fillHeight: true }
            }
            // Upcoming Jobs' place in the row: the list is laid over it (below), so it can run on down
            // to the Progress box in a tall window without the page asking for more height (as V1's)
            Item {
                id: v2QueueSlot
                Layout.minimumWidth: 330
                Layout.fillWidth: true
                Layout.preferredWidth: 2
                Layout.fillHeight: true
                Layout.minimumHeight: 370
            }
        }
    }

    JobQueue {
        id: v2Queue
        objectName: "v2JobQueue"
        compactHead: true
        // a click on a clip prices it in the VRAM estimate (user, 2026-12-11)
        pickRows: true
        // each row's still plays its Lo-Res splat (user, 2026-11-25)
        thumbPlays: true
        thumbPlayLabel: "Play the Lo-Res splat"
        thumbPlayDoneLabel: "Play the inpainted result"
        // over its slot in the row; down to the Progress box when the window has the room (as V1's,
        // user 2026-11-22: "the extended clip list in full screen"), never shorter than the settings
        x: content.x + v2SettingsRow.x + v2QueueSlot.x
        y: content.y + v2SettingsRow.y
        width: v2QueueSlot.width
        height: Math.max(180, actionBar.y - Theme.gap - y)
        source: page.wan.jobClips
        ctl: page.wan
        busy: page.wan.busy
        trustRunning: true
        running: page.wan.clipName
        progress: page.wan.busy ? (page.wan.progress || 0) / 100 : 0
        // the same, as icon buttons on each row while the window is enlarged (user, 2026-11-25)
        rowButtons: [{ id: "play", glyph: Theme.icon.play, tip: "Play the splat" },
                     { id: "explore", glyph: Theme.icon.openFolder, tip: "Open the splat in Explorer" },
                     { id: "rerun", glyph: Theme.icon.undo, tip: "Rerun in Splatting" },
                     { id: "finished", glyph: Theme.icon.toFolder, tip: "Move to Finished" },
                     { id: "run", glyph: Theme.icon.bolt, tip: "Inpaint This Clip Now" }]
        rowActions: [{ id: "run", text: "Inpaint This Clip Now" }, { id: "test", text: "Test Render" },
                     { id: "finished", text: "Move to Finished" },
                     { id: "rerun", text: "Rerun in Splatting", back: true },
                     { id: "send", text: "Send to Merging", whenDone: true },
                     // per clip (user, 2026-11-28): this clip in reverse whatever Direction says; a REV badge
                     { id: "reverse", toggle: true, text: "Inpaint This Clip in Reverse",
                       onText: "Inpaint This Clip Forward" }]
        rowToggled: (id, path) => id === "reverse" && page.wan.isClipReversed(path)
        beforeRun: (go) => page.withLora(go)    // Process Selected asks about a missing LoRA too
        onRowAction: (id, path) => {
            if (id === "run") page.withLora(() => page.wan.startClip(path))
            else if (id === "reverse") page.wan.setClipsReversed(backPaths(path), !page.wan.isClipReversed(path))
            else if (id === "test") page.withLora(() => page.wan.testClip(path))   // into Test Renders (user, 2026-10-15)
            else if (id === "finished") page.wan.jobClips.moveToFinished(path)
            else if (id === "rerun") sendBack(path, "splatting", Splatting, 1, -1)    // user, 2026-10-31
            else if (id === "send") sendOn(path, page.wan, "merging", Merging, 3)
        }
    }

    // V1's foot (user, 2026-10-24): the chunk ring, sec/it with "Inference Step n / N", the chunk's
    // frames, the clip's bar with its ETA and the batch's, "n / N frames inpainted", the status --
    // this page's own job's numbers only (statsOwner), as JobStats has them from V2's engine
    ActionBar {
        id: actionBar
        objectName: "v2ActionBar"
        // the page's foot, as V1's: Upcoming Jobs runs down to it (2026-11-22)
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 12
        anchors.leftMargin: 18; anchors.rightMargin: 18     // in line with the cards
        statsStage: "inpainting"
        statsOwner: "v2"
        framesLabel: "frames inpainted"
        tips: Tips.forStage("inpainting")
        // Open Console in the Progress slab's corner, as on every page (user, 2026-12-05)
        consoleRef: page.consoleRef
        busy: page.wan.busy || page.wan.loading
        status: page.wan.status
        jobTime: false      // the finish line says it already, as V1's does
        // one row, the VRAM estimate in it while no job runs (user, 2026-12-21)
        compact: true
        estimate: v2Settings.calc
        pickedPath: v2Queue.pickedPath
        estimateClip: v2Settings.clipShown ? v2Settings.clipLabel : ""
        estimateSettings: JSON.stringify(["frames_chunk", "frames_overlap", "tile_num", "tile_overlap", "inference_steps", "offload_mode",
                                           "use_fp8_matmul", "use_int8_matmul", "use_compile"].map(k => page.st[k]))
        clipFacts: [page.wan.clipInfoName, page.wan.clipResolution, page.wan.clipFrames && page.wan.clipFrames !== "N/A" ? page.wan.clipFrames + " frames" : "",
                    page.wan.progressCount ? "clip " + page.wan.progressCount : ""]
        onOpenOutput: page.wan.openOutputFolder()
        // Restore not during a batch, as V1's (bug sweep 2026-10-09, A7): it moved clips the run had just finished
        // back to be run again
        moreActions: [{ name: "v2EncodingMenu", text: "Encoding Options...", run: () => page.openEncoding() },
                      { name: "v2RestoreFinished", text: "Restore Finished...", enabled: !page.wan.busy && !page.wan.loading,
                        run: () => page.prompt.ask({
                            title: "Restore Finished Files",
                            message: "Are you sure you want to move all processed videos from the 'finished' folder back to the input folder?",
                            buttons: [{ text: "Yes", code: 1, kind: "filled" }, { text: "No", code: 0, kind: "ghost" }],
                            onDone: (code) => { if (code === 1) page.wan.restoreFinished() } }) }]

        QueueStart {
            objectName: "v2Start"
            stage: "inpainting_v2"
            idle: !page.wan.busy && !page.wan.loading
            gate: (go) => page.withLora(go)
            onStart: page.wan.start()
        }
        AccentButton {
            objectName: "v2Stop"
            text: "Stop"; kind: "outline"
            enabled: page.wan.busy
            // asks, then stops now (audit #13); Stop After Clip is the gentle way
            onClicked: (page.prompt ? page.prompt.askStop({ stage: "Inpainting", detail: "the clip being inpainted stops, but the chunks it has finished are kept: the next Start picks it up from the last one. Clips already finished are kept.", safeText: "Stop after this clip", safeDetail: "the clip being processed finishes, then the batch stops. The rest of the folder is left for the next Start.", onSafe: page.wan.multiClip ? () => { if (!page.wan.stopAfterClip) page.wan.toggleStopAfterClip() } : null, onYes: () => page.wan.stop() })
                     : page.wan.stop())
        }
        AccentButton {
            objectName: "v2StopAfter"
            text: page.wan.stopAfterClip ? "Stopping After Clip" : "Stop After Clip"
            kind: page.wan.stopAfterClip ? "tonal" : "outline"
            // only while a folder of clips is running (user, 2026-09-28)
            visible: page.wan.busy && page.wan.multiClip
            onClicked: page.wan.toggleStopAfterClip()
            HoverTip {
                tip: "Let the clip being processed finish, then stop before the next one.\n"
                     + "The finished clips are complete; the rest of the folder is\n"
                     + "left for the next Start. Click again to carry on instead."
            }
        }
    }

    // drag and drop (user, 2026-10-25): Drop Zones over the paths
}
