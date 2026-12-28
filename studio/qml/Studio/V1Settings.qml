import QtQuick
import QtQuick.Layouts
import Studio

// Inpainting V1's settings, as V2's card (user, 2026-12-14: "redesign inpaint v1's page to be similar to v2 ... these
// controls can go in a drawer group ... add a similar vram estimation area too"): ONE Parameters card, each row's help
// a tooltip on its name. In TWO columns under the steps + Direction row (user, same day: one column was "way way way
// too tall. i dont want to have to scroll the main page"): the chunks and sampling on the left; Tiles, memory and the
// switches on the right, each right beside its name (user, 2026-12-21); the Hole Mask drawer under both. The VRAM
// estimate (V1Estimate, `calc`) is the Progress foot's (user, 2026-12-21), and the clip's facts too.
Item {
    id: ms
    property var page: null
    readonly property var st: page.st
    readonly property var ip: page.ip
    readonly property var bh: page.bh
    // Upcoming Jobs: a click on a clip there prices that clip; the list's rows give the whole list's time
    property var queue: null
    property alias calc: vc
    property bool maskOpen: false            // the Hole Mask drawer
    function help(k) { return page.help(k) }
    readonly property int pickedIndex: queue && !ip.busy && queue.pickedPath !== "" ? queue.paths.indexOf(queue.pickedPath) : -1
    readonly property string clipLabel: pickedIndex >= 0 ? queue.shortName(queue.clipNames[pickedIndex] || "") : ""
    readonly property bool clipShown: pickedIndex >= 0 && vc.picked
    // the dial's VRAM with none clicked: the list's largest clip (its worst case); during a job, the job's clip
    readonly property int biggestIndex: {
        if (!queue || ip.busy) return -1
        const sizes = queue.sizes || [], frames = queue.frameCounts || [], skip = queue.archived || []
        let best = -1, most = 0
        for (let i = 0; i < sizes.length; i++) {
            const m = String(sizes[i] || "").match(/(\d+)\D+(\d+)/)
            if (skip[i] || !m || !(Number(frames[i]) > 0)) continue
            const a = Number(m[1]) * Number(m[2])
            if (a > most) { most = a; best = i }
        }
        return best
    }
    readonly property int dialIndex: pickedIndex >= 0 ? pickedIndex : biggestIndex
    V1Estimate {
        id: vc
        objectName: "v1Estimate"
        st: ms.st
        ip: ms.ip
        clipSize: ms.dialIndex >= 0 ? String(ms.queue.sizes[ms.dialIndex] || "") : ""
        clipFrames: ms.dialIndex >= 0 ? Number(ms.queue.frameCounts[ms.dialIndex]) || 0 : 0
        listSizes: ms.queue ? ms.queue.sizes : []
        listFrames: ms.queue ? ms.queue.frameCounts : []
        listSkip: ms.queue ? ms.queue.archived : []
    }
    TextVeils { root: ms }
    implicitHeight: paramSection.implicitHeight
    component Hair: Rectangle {
        Layout.fillWidth: true
        implicitHeight: 1
        color: Theme.fgMutedIn(paramSection)
        opacity: 0.18
    }
    Section {
        id: paramSection
        title: "Parameters"
        objectName: "v1Parameters"
        anchors.fill: parent
        spacing: 0
        enabled: ms.page.idle

        // the steps counter at the left, Direction on the same row (as V2's), across both columns
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 0
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 4
                Layout.bottomMargin: 4
                spacing: 14
                RowName { text: Tr.t("Inference steps"); HoverTip { tip: ms.help("num_inference_steps") } }
                NumberStepper { objectName: "v1Steps"; st: ms.st; key: "num_inference_steps"; from: 1; to: 50 }
                Item { Layout.fillWidth: true }
                RowName { text: Tr.t("Direction"); HoverTip { tip: ms.help("inpaint_direction") } }
                SettingSegments { objectName: "v1Direction"; st: ms.st; key: "inpaint_direction"; model: ms.ip.choices.inpaint_direction }
            }
            Hair {}
        }

        // names right beside their controls (user, 2026-12-21: "right next to their names and not distanced")
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 5
            spacing: 30
            // ---- left: the chunks and the sampling ----
            ColumnLayout {
                objectName: "v1LeftColumn"
                Layout.fillWidth: true
                Layout.preferredWidth: 10
                Layout.alignment: Qt.AlignTop
                spacing: Theme.rowGap
                SettingLine {
                    title: "Frames / chunk"; fill: true
                    help: ms.help("frames_chunk") + "\n\nUp to 40 (user, 2026-12-14): SVD's own window is 25 frames; longer chunks "
                          + "mean fewer seams but more VRAM (the estimate below follows it)." + "\n\nThis clip: " + vc.chunks + (vc.chunks === 1 ? " chunk." : " chunks.")
                    SliderRow { store: ms.st; key: "frames_chunk"; labelWidth: 0; from: 5; to: 40; step: 1; decimals: 0; valueWidth: 36 }
                }
                SettingLine {
                    title: "Frames overlap"; fill: true
                    help: ms.help("frame_overlap")
                    SliderRow { store: ms.st; key: "frame_overlap"; labelWidth: 0; from: 0; to: 12; step: 1; decimals: 0; valueWidth: 36 }
                }
                SettingLine {
                    objectName: "inputBiasRow"
                    title: "Input bias"; fill: true
                    help: "Original input bias.\n\n" + ms.help("original_input_blend_strength")
                    SliderRow { store: ms.st; key: "original_input_blend_strength"; labelWidth: 0; from: 0; to: 1; step: 0.05; decimals: 2; valueWidth: 36 }
                }
                SettingLine {
                    objectName: "guidanceScaleRow"
                    title: "Guidance scale"; fill: true
                    shown: !ms.bh["inp.guidance_scale"]
                    help: ms.help("guidance_scale")
                    SliderRow { objectName: "guidanceScaleSlider"; store: ms.st; key: "guidance_scale"; labelWidth: 0; from: 1; to: 10; step: 0.5; decimals: 1; valueWidth: 36 }
                }
                SettingLine {
                    title: "Process length"
                    shown: !ms.bh["inp.process_length"]           // v1 hides it in Beginner Mode
                    help: ms.help("process_length") + "\n\n-1 = the whole clip."
                    TextBox { store: ms.st; owner: ms.ip; key: "process_length"; boxWidth: 80 }
                    RowHint { text: Tr.t("-1 = the whole clip"); color: Theme.fgMutedIn(paramSection) }
                }
            }

            // ---- right: Tiles, memory, what happens after ----
            ColumnLayout {
                objectName: "v1RightColumn"
                Layout.fillWidth: true
                Layout.preferredWidth: 12
                Layout.alignment: Qt.AlignTop
                spacing: Theme.rowGap
                SettingLine {
                    title: "Tiles / axis"; nameWidth: 126
                    help: ms.help("tile_num") + (vc.tiles > 1 ? "\n\nThis clip: tiles of " + vc.tileW + " × " + vc.tileH + " px." : "")
                    // as V2's (user, 2026-12-13: "no one will need to go above 3x3"); a saved 4 loads as 3 (settings.TILE_MAX)
                    SettingSegments { objectName: "v1Tiles"; st: ms.st; key: "tile_num"; model: ["Off", "2 × 2", "3 × 3"]; values: ["1", "2", "3"] }
                }
                SettingLine {
                    title: "CPU Offload"; nameWidth: 126
                    help: ms.help("offload_type") + "\n\n" + vc.modeHint
                    Dropdown { objectName: "v1Offload"; store: ms.st; key: "offload_type"; model: vc.modes; boxWidth: 150 }
                }
                // Torch Compile and TensorRT don't go together: either one on hides the other (both shown if a saved
                // config has both); Torch Compile hidden with SageAttention 1 (RTX 20): its Triton 3.2 breaks it
                // two columns of switches, each lined up under the controls above (user, 2026-12-21)
                GridLayout {
                    objectName: "v1Switches"
                    Layout.topMargin: 6
                    columns: 2
                    rowSpacing: 4
                    columnSpacing: 14
                    CheckFieldSwitch { Layout.row: 0; Layout.column: 0; nameWidth: 126
                        objectName: "v1Compile"
                        shown: !Theme.sage1 && (!ms.st.use_tensorrt || !!ms.st.use_compile)
                        store: ms.st; key: "use_compile"; text: "Torch Compile"
                        help: "Compiles the model for this GPU when a run starts: each chunk is about 13% faster (with SageAttention), but the first chunk of each run takes about 10 minutes longer while it compiles. Worth it for long unattended runs such as a whole chapter, not for a clip or two. TensorRT is hidden while this is on: the two don't go together."
                    }
                    CheckFieldSwitch { Layout.row: 0; Layout.column: 1; nameWidth: 86
                        objectName: "v1TensorRT"
                        shown: Theme.sage1 || !ms.st.use_compile || !!ms.st.use_tensorrt
                        store: ms.st; key: "use_tensorrt"; text: "TensorRT"
                        guard: () => Theme.needModel("tensorrt", "TensorRT isn't installed yet",
                                                     "Install NVIDIA TensorRT here, then turn TensorRT on again.")
                        help: "Runs the model through NVIDIA TensorRT: chunks are about 1.5 to 1.8 times faster, against Torch Compile's 13%. The first chunk at a new frame or tile size waits a few minutes while its engines are built (about 3 GB of disk per size, kept in trt_engines and reused).\n\nThe normal way (PyTorch with SageAttention, compiled or not) is slightly more accurate. TensorRT works in half precision, so its fill comes out a touch different: on average under half a level out of 255 inside the holes, about a fifth of a level along their edges. That is far below what the eye can see, even flipping between the two, and the rest of the frame is untouched.\n\nNeeds TensorRT installed once (Settings > Studio > Models: NVIDIA TensorRT, Install); without it Inpainting runs the normal way. Torch Compile is hidden while this is on: the two don't go together."
                    }
                    // no Post-Inpainting Blend (user, 2026-10-11): Merging blends the fill in with more control
                    CheckFieldSwitch { Layout.row: 1; Layout.column: 0; nameWidth: 126; objectName: "v1ColorTransfer"; shown: !ms.bh["inp.color_transfer"]; store: ms.st; key: "enable_color_transfer"; text: "Color Transfer"; help: ms.help("enable_color_transfer") }
                    CheckFieldSwitch { Layout.row: 1; Layout.column: 1; nameWidth: 86; objectName: "v1KeepCache"; shown: !ms.bh["inp.keep_cache"]; store: ms.st; key: "keep_inpaint_cache"; text: "Keep Cache"; help: "Keep Cache For Re-Merge.\n\n" + ms.help("keep_inpaint_cache") }
                    CheckFieldSwitch { Layout.row: 2; Layout.column: 0; nameWidth: 126
                        objectName: "v1SkipHiRes"
                        store: ms.st; key: "skip_hires_blend"; text: "Skip Hi-Res Blend"
                        help: "Skips the hi-res blending step: the output is the low-res inpaint, and no hi-res clip is read. Turn it on for long clips that run out of RAM in the hi-res finish."
                    }
                    CheckFieldSwitch { Layout.row: 2; Layout.column: 1; nameWidth: 86; objectName: "v1Resume"; store: ms.st; key: "move_to_finished"; text: "Resume"; help: ms.help("move_to_finished") }
                }
            }
        }
        // the hole mask's tuning in a drawer, folded by default (user, 2026-12-14): how the splat's holes become the
        // mask SVD fills -- rarely touched
        SettingDrawer {
            objectName: "v1MaskDrawer"
            headName: "v1MaskDrawerHead"
            title: "Hole mask"
            inkFrom: paramSection
            Layout.topMargin: 8
            visible: !ms.bh["inp.pre_thresh"] || !ms.bh["inp.post_thresh"] || !ms.bh["inp.morph_close"]
                     || !ms.bh["inp.dilate_kernel"] || !ms.bh["inp.blur_kernel"]
            open: ms.maskOpen
            onToggled: ms.maskOpen = !ms.maskOpen
            help: "How the splat's holes become the mask V1 fills: thresholds, closing, growing and softening it. Rarely needs changing."
            GridLayout {
                Layout.fillWidth: true
                columns: 6
                columnSpacing: 12
                rowSpacing: 6
                component MaskName: RowName { property string help: ""; HoverTip { tip: parent.help } }
                component MaskBox: TextBox { store: ms.st; owner: ms.ip; boxWidth: 64; Layout.rightMargin: 14 }
                MaskName { text: Tr.t("Pre threshold"); visible: !ms.bh["inp.pre_thresh"]; help: ms.help("inpaint_mask_initial_threshold") }
                MaskBox { key: "inpaint_mask_initial_threshold"; visible: !ms.bh["inp.pre_thresh"] }
                MaskName { text: Tr.t("Post threshold"); visible: !ms.bh["inp.post_thresh"]; help: ms.help("inpaint_mask_post_threshold") }
                MaskBox { key: "inpaint_mask_post_threshold"; visible: !ms.bh["inp.post_thresh"] }
                MaskName { text: Tr.t("Dilate kernel"); visible: !ms.bh["inp.dilate_kernel"]; help: ms.help("inpaint_mask_dilate_kernel_size") }
                MaskBox { key: "inpaint_mask_dilate_kernel_size"; visible: !ms.bh["inp.dilate_kernel"] }
                MaskName { text: Tr.t("Blur kernel"); visible: !ms.bh["inp.blur_kernel"]; help: ms.help("inpaint_mask_blur_kernel_size") }
                MaskBox { key: "inpaint_mask_blur_kernel_size"; visible: !ms.bh["inp.blur_kernel"] }
                MaskName { text: Tr.t("Morph close"); visible: !ms.bh["inp.morph_close"]; help: ms.help("inpaint_mask_morph_kernel_size") }
                MaskBox { key: "inpaint_mask_morph_kernel_size"; visible: !ms.bh["inp.morph_close"] }
            }
        }
    }
}
