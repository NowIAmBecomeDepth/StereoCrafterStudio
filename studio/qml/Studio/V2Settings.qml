import QtQuick
import QtQuick.Layouts
import Studio

// Inpainting V2's settings (user, 2026-12-11; prototyped in prototypes/v2_params_mock): ONE Parameters card, a
// settings list -- Inference steps with Direction, then two columns (user, 2026-12-21): the chunks and Tiles; Offload
// mode, Seed and the switches -- each row's help a tooltip on its name. The VRAM estimate (V2Estimate, `calc`) is the
// Progress foot's, and the clip's facts too. The text on the card has the text backing (TextVeils:
// Theme.textBacking, the Liquid Glass popout's Text Backing).
Item {
    id: ms
    property var page: null
    readonly property var st: page.st
    readonly property var wan: page.wan
    // Upcoming Jobs: a click on a clip there prices that clip; the list's rows give the whole list's time (user, 2026-12-11)
    property var queue: null
    property alias calc: vc
    // the clicked clip's row while idle (a job prices its own clip)
    readonly property int pickedIndex: queue && !wan.busy && queue.pickedPath !== "" ? queue.paths.indexOf(queue.pickedPath) : -1
    readonly property string clipLabel: pickedIndex >= 0 ? queue.shortName(queue.clipNames[pickedIndex] || "") : ""
    // a clicked clip gets its own estimate under the list's (user, 2026-12-11: no "typical clip" line)
    readonly property bool clipShown: pickedIndex >= 0 && vc.picked
    // the dial's VRAM with none clicked: the list's largest clip (its worst case); during a job, the job's clip
    readonly property int biggestIndex: {
        if (!queue || wan.busy) return -1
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
    V2Estimate {
        id: vc
        objectName: "v2Estimate"
        st: ms.st
        wan: ms.wan
        clipSize: ms.dialIndex >= 0 ? String(ms.queue.sizes[ms.dialIndex] || "") : ""
        clipFrames: ms.dialIndex >= 0 ? Number(ms.queue.frameCounts[ms.dialIndex]) || 0 : 0
        listSizes: ms.queue ? ms.queue.sizes : []
        listFrames: ms.queue ? ms.queue.frameCounts : []
        listSkip: ms.queue ? ms.queue.archived : []
    }
    // the text backing on this card only (user, 2026-12-11)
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
        objectName: "v2MixParameters"
        anchors.fill: parent
        spacing: 0
        // the Experimental section's findings and How to get a better result, as the heading's (i)
        headerRight: [
            Item {
                objectName: "v2BetterResult"
                implicitWidth: 22
                implicitHeight: 22
                Layout.alignment: Qt.AlignVCenter
                HoverHandler { id: infoHover }
                Icon {
                    anchors.centerIn: parent
                    glyph: Theme.icon.info
                    size: 16
                    color: infoHover.hovered ? Theme.fgIn(paramSection) : Theme.fgMutedIn(paramSection)
                }
                HoverTip {
                    // the Experimental section's findings (measured 2026-11-28, v2_timing, 257 frames, PCIe Gen4, 150 W
                    // cap) and How to get a better result (user, 2026-11-28), here since that section went (2026-12-11)
                    tip: "How to get a better result\n\n"
                         + "1. Splat holes should not touch the subject's edges at all.\n\n"
                         + "2. V2 usually needs its own Local Color Match, which Merging applies to V2's clips "
                         + "automatically.\n\n"
                         + "3. With the Fewer-Steps LoRA, 3 steps can be used for speed. If the fill is too noisy, raise to "
                         + "5 or 6 steps.\n\n"
                         + "4. Offload mode: 8-16 GB cards, MMGP streaming (int8), with 32 GB of system RAM. Tested at "
                         + "1184x640 an eye: 12 GB cards run at the default Tiles 2; 8 GB cards need Tiles 3, which V2 "
                         + "picks by itself on cards under 12 GB. When the card is short, the last step (decoding the "
                         + "frames) runs in tiles too. 20-24 GB cards, FP8 resident: the "
                         + "whole model on the GPU, with the separate StereoCrafter2-FP8 download. 32 GB cards, None: "
                         + "the full model on the GPU (about 28 GB).\n\n"
                         + "Keep Tiles / axis at 2 on a 16 GB card: 1 runs out of memory with 81-frame chunks."
                }
            }
        ]
        // the steps counter at the left, Direction on the same row (user, 2026-12-11)
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 0
            RowLayout {
                id: stepsRow
                // the steps' help, read by its name's tooltip (and the checks)
                readonly property string help: "How many denoising steps each chunk takes. With the Fewer-Steps LoRA (on by default, "
                    + "Settings > Inpainting V2) 3 is enough, and the LoRA never needs more than 6: raise it "
                    + "to 5 or 6 if the fill looks noisy; past that it only adds time. Without the LoRA V2 "
                    + "takes at least 15 steps."
                Layout.fillWidth: true
                Layout.topMargin: 6
                Layout.bottomMargin: 6
                spacing: 14
                RowName {
                    text: Tr.t("Inference steps")
                    HoverTip { tip: stepsRow.help }
                }
                NumberStepper { st: ms.st; key: "inference_steps"; from: 1; to: 30 }
                Item { Layout.fillWidth: true }
                RowName {
                    text: Tr.t("Direction")
                    HoverTip { tip: "Forward inpaints from the clip's first frame to its last. Reverse starts at the last frame and works back: "
                  + "use it when the background behind the holes only comes into view near the end. The output plays forward "
                  + "either way. For only some clips, right-click each in Upcoming Jobs: Inpaint This Clip in Reverse." }
                }
                SettingSegments { objectName: "v2Direction"; st: ms.st; key: "inpaint_direction"; model: ["Forward", "Reverse"] }
            }
            Hair {}
        }
        // two columns (user, 2026-12-21), as V1's: names right beside their controls
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 5
            spacing: 30
            ColumnLayout {
                objectName: "v2LeftColumn"
                Layout.fillWidth: true
                Layout.preferredWidth: 10
                Layout.alignment: Qt.AlignTop
                spacing: Theme.rowGap
                SettingLine {
                    title: "Frames / chunk"; fill: true
                    help: (ms.page.tips.PARAM_TIP_CHUNK || "") + "\n\nThis clip: " + vc.chunks + (vc.chunks === 1 ? " chunk." : " chunks.")
                    SliderRow { store: ms.st; key: "frames_chunk"; labelWidth: 0; from: 17; to: 121; step: 4; decimals: 0; valueWidth: 36 }
                }
                SettingLine {
                    title: "Frames overlap"; fill: true
                    help: ms.page.tips.PARAM_TIP_OVERLAP || ""
                    SliderRow { store: ms.st; key: "frames_overlap"; labelWidth: 0; from: 0; to: 32; step: 1; decimals: 0; valueWidth: 36 }
                }
                SettingLine {
                    title: "Tiles / axis"
                    help: "How many tiles the frame is cut into on each side. More tiles: less VRAM, longer runs. Off paints the whole "
                          + "frame at once (the most VRAM)." + (vc.tiles > 1 ? "\n\nThis clip: tiles of " + vc.tileW + " × " + vc.tileH + " px." : "")
                    // no 4 x 4 (user, 2026-12-13: "no one will need to go above 3x3"); a saved 4 loads as 3 (settings.TILE_MAX)
                    SettingSegments { st: ms.st; key: "tile_num"; model: ["Off", "2 × 2", "3 × 3"]; values: ["1", "2", "3"] }
                }
                SettingLine {
                    title: "Tile overlap"; fill: true
                    help: "Pixels two tiles share, so the seam between them blends. Only with tiles on."
                    opacity: vc.tiles > 1 ? 1 : 0.45
                    SliderRow { enabled: vc.tiles > 1; store: ms.st; key: "tile_overlap"; labelWidth: 0; from: 0; to: 256; step: 16; decimals: 0; valueWidth: 36 }
                }
            }
            ColumnLayout {
                objectName: "v2RightColumn"
                Layout.fillWidth: true
                Layout.preferredWidth: 12
                Layout.alignment: Qt.AlignTop
                spacing: Theme.rowGap
                SettingLine {
                    title: "Offload mode"; nameWidth: 156
                    help: (ms.page.tips.OFFLOAD_TIP || "") + "\n\n" + vc.modeHint
                    Dropdown { store: ms.st; key: "offload_mode"; model: vc.modes; boxWidth: 200 }
                }
                SettingLine {
                    title: "Seed"; nameWidth: 156
                    help: "Random seed for reproducible results: the same seed gives the same fill. Shuffle for a different one."
                    SeedField { st: ms.st }
                }
                // the switches, each right beside its name (user, 2026-12-21); the page's own rules for which show
                // (2026-10-31 .. 2026-12-04)
                ColumnLayout {      // lined up under the boxes above
                    objectName: "v2Switches"
                    Layout.topMargin: 6
                    spacing: 4
                    // FP8 Math (stages/inpainting_v2/fp8_matmul.py): MMGP streaming only, and not with Torch Compile (untested
                    // together): each hides the other, as V1's TensorRT does
                    CheckFieldSwitch { nameWidth: 156
                        objectName: "v2Fp8"
                        shown: ms.page.mmgp && ms.wan.eightBitMath === "fp8" && !(!Theme.sage1 && !!ms.st.use_compile)
                        store: ms.st; key: "use_fp8_matmul"; text: "FP8 Math (RTX 40/50)"
                        help: "Runs the model's matrix maths in FP8 on RTX 40 and 50 series cards: on a 16 GB RTX 5060 Ti "
                              + "a step took 19.0 s instead of 22.3 (1184x640), the fill too close to the normal run's to "
                              + "see. MMGP streaming only; older cards run the normal way. Torch Compile is hidden while "
                              + "this is on: the two don't go together."
                    }
                    // Int8 Math (stages/inpainting_v2/int8_matmul.py): FP8 Math's sibling for RTX 20/30 cards -- the page shows
                    // whichever the card takes (InpaintingV2.eightBitMath), same rules
                    CheckFieldSwitch { nameWidth: 156
                        objectName: "v2Int8"
                        shown: ms.page.mmgp && ms.wan.eightBitMath === "int8" && !(!Theme.sage1 && !!ms.st.use_compile)
                        store: ms.st; key: "use_int8_matmul"; text: "Int8 Math (RTX 20/30)"
                        help: "Runs the model's matrix maths on the int8 cores of RTX 20 and 30 series cards, which "
                              + "have no FP8. In a test the multiplies ran about 1.2x faster, within half a percent of "
                              + "the normal result; a whole clip gains less, since only part of each step is those "
                              + "multiplies. The weights stay as MMGP stores them; the few unusually large values go "
                              + "the normal way. MMGP streaming only. Torch Compile is hidden while this is on: the "
                              + "two don't go together."
                    }
                    // Torch Compile -- SageAttention 1 (RTX 20): its Triton 3.2 breaks it; hidden while 8-bit Math is on
                    CheckFieldSwitch { nameWidth: 156
                        objectName: "v2Compile"
                        shown: !Theme.sage1 && !(ms.page.mmgp && ms.page.eightBitOn)
                        store: ms.st; key: "use_compile"; text: "Torch Compile"
                        help: "Compiles the model for this GPU when a run starts: faster chunks, after a first chunk that takes "
                              + "several minutes longer while it compiles (the compiled kernels are kept, so the next run of the "
                              + "same size starts sooner). Worth it for long unattended runs, not for a clip or two. Works with "
                              + "Offload mode None, FP8 resident and MMGP streaming; the other offload modes run without it."
                    }
                    // hidden under MMGP streaming, which holds its own references and ignores it (v1
                    // _sync_free_te_visibility); the value is kept
                    CheckFieldSwitch { nameWidth: 156
                        shown: !ms.page.mmgp
                        store: ms.st; key: "free_text_encoder"; text: "Free Text Encoder"
                        help: "Frees the text encoder once the prompt is read: saves about 11 GB of RAM.\n\n" + (ms.page.tips.FREE_TE_TIP || "")
                    }
                    CheckFieldSwitch { nameWidth: 156; objectName: "v2Resume"; store: ms.st; key: "move_to_finished"; text: "Resume"; help: ms.page.tips.RESUME_TIP || "" }
                    // (LightVAE Lite's switch was here: removed, user 2026-12-15 -- V2 decodes with LightVAE Pro when it's
                    // in the models folder, else Wan's own decoder)
                }
            }
        }
    }
}
