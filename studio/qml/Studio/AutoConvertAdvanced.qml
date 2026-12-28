import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects
import QtQuick.Layouts
import Studio

// Auto Convert's Advanced settings (user, 2026-11-16): a glass panel in the middle of the Cinema mode, the
// whole window blurred behind it (AutoConvertMode's layer) -- every setting not on the Split panel, in three
// columns: the movie and project and the size for each aspect ratio; the output, the order and what happens
// when a scene fails; the encoding (depth maps 10-bit MP4, the finished video H.265 in an MP4, DNxHR off
// unless asked for). For, Quality, Depth and Convergence (each with its Auto) are on the Split panel.
Popup {
    id: drawer
    objectName: "autoConvertAdvanced"
    property var ac: null
    signal chooseMovie()
    signal chooseProject()
    readonly property var o: ac ? ac.options : ({})
    readonly property var enc: ac ? ac.encodingChoices : ({})

    parent: Overlay.overlay
    readonly property real roomW: parent ? parent.width : 1280
    readonly property real roomH: parent ? parent.height : 800
    width: Math.min(1300, roomW - 48)
    height: Math.min(flick.contentHeight + 2, roomH - 64)
    x: Math.round((roomW - width) / 2)
    y: Math.round((roomH - height) / 2 + 8)
    padding: 0
    modal: true
    dim: false                                  // the mode's own blur is the dim
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    onVisibleChanged: Theme.modals = Math.max(0, Theme.modals + (visible ? 1 : -1))
    enter: Transition { ParallelAnimation {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.dur(160) }
        NumberAnimation { property: "scale"; from: 0.97; to: 1; duration: Theme.dur(220); easing.type: Easing.OutCubic } } }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Theme.dur(120) } }
    Overlay.modal: Item {}
    // light glass over the blurred window (user, 2026-11-16: "slightly darker than the regular blur")
    background: Item {
        GlassFill { radius: 22; tint: Theme.surface; strength: 0.5; blurAmount: 1.0; blurMax: 48 }
        Rectangle { anchors.fill: parent; radius: 22; color: "transparent"; border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.2) }
    }

    // ---- pieces ----
    component Faint: Text { color: Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.bodyFont; font.pixelSize: 11 }
    component Lbl: Text {
        Layout.preferredWidth: 104
        color: Theme.fgIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.bodyFont; font.pixelSize: 13
        elide: Text.ElideRight
    }
    component GroupTitle: Text {
        Layout.topMargin: 12
        color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.headingFont; font.pixelSize: 11; font.weight: Font.DemiBold
        font.letterSpacing: 0.8
    }
    component ABox: TextBox {
        store: drawer.ac ? drawer.ac.store : null
        owner: drawer.ac
        placeholderTextColor: Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
    }
    // a choice among an option's values, shown under other names
    component Choice: SegmentedControl {
        property string key: ""
        property var values: []
        compact: true; controlled: true
        currentIndex: Math.max(0, values.indexOf(drawer.o[key]))
        onActivated: (i) => drawer.ac.setOption(key, values[i])
    }
    component Pick: Dropdown {
        property string key: ""
        property var values: []
        currentIndex: Math.max(0, values.indexOf(drawer.o[key]))
        onActivated: (i) => drawer.ac.setOption(key, values[i])
    }

    // ---- resolution rows (the pop-outs of the Auto Convert window) ----
    property var dcCtl: (typeof DepthCrafter !== "undefined") ? DepthCrafter : null
    property var spCtl: (typeof Splatting !== "undefined") ? Splatting : null
    readonly property var shapeRows: {
        const s = drawer.o.movie_shapes || []
        return s.length ? s.map((x, i) => ({ shape: x, main: i === 0 })) : [{ shape: "", main: true }]
    }
    function sizeText(which, shape, main) {
        if (main) return (which === "dc" ? o.dc_resolution : o.inpaint_resolution) || ""
        return ((which === "dc" ? o.dc_shape_sizes : o.inpaint_shape_sizes) || {})[shape] || ""
    }
    function sizeOf(text) {
        const m = /^\s*(\d+)\s*[x×*]\s*(\d+)\s*$/i.exec(text || "")
        return m ? { w: Number(m[1]), h: Number(m[2]) } : { w: 0, h: 0 }
    }
    function autoPick(ctl, shape) {
        const picks = ctl && shape ? ctl.autoSizes() : null
        return picks && picks[shape] ? String(picks[shape]).replace("x", "×") : "its pick"
    }
    function setSize(which, shape, main, value) {
        if (main) ac.setOption(which === "dc" ? "dc_resolution" : "inpaint_resolution", value)
        else ac.setShapeSize(which, shape, value)
    }
    function idleText(which, shape, main) {
        if (o.quality) return o.quality.charAt(0).toUpperCase() + o.quality.slice(1)     // Inpaint Quality's size
        if (main) return which === "dc" ? "DepthCrafter's own" : "Splatting's own"
        return "Auto: " + autoPick(which === "dc" ? dcCtl : spCtl, shape)
    }

    contentItem: Flickable {
        id: flick
        clip: true
        contentWidth: width
        contentHeight: body.implicitHeight + 56
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: SlimScrollBar { policy: flick.contentHeight > flick.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }

        ColumnLayout {
            id: body
            x: 32; y: 24; width: flick.width - 64
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                ColumnLayout {
                    spacing: 4
                    Text { text: Tr.t("Advanced settings"); color: Theme.fgIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.headingFont; font.pixelSize: 20; font.weight: Font.DemiBold }
                    Faint {
                        font.pixelSize: 12
                        text: Tr.t((drawer.ac && drawer.ac.movieTitle ? drawer.ac.movieTitle + "  ·  " : "")
                              + "3D output, Inpaint Quality, Depth and Convergence are on the panel beside it.")
                    }
                }
                Item { Layout.fillWidth: true }
                IconButton { objectName: "advancedClose"; iconGlyph: Theme.icon.close; size: 30; onClicked: drawer.close() }
            }
            Rectangle { Layout.fillWidth: true; Layout.topMargin: 16; Layout.bottomMargin: 6; implicitHeight: 1; color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.14) }

            // three columns, two when the window is narrow
            GridLayout {
                id: cols
                Layout.fillWidth: true
                // three only when each gets 360+: the encoding column's rows need about 330 (user, 2026-12-14: they ran
                // past the drawer's edge in a window a little under the default size)
                columns: drawer.width >= 1250 ? 3 : 2
                columnSpacing: 36
                rowSpacing: 10
                // every column the same width, whatever its contents would like
                readonly property real colW: Math.floor((body.width - (columns - 1) * columnSpacing) / columns)

                // ---------------- column 1: the movie and project, the sizes ----------------
                ColumnLayout {
                    Layout.row: 0; Layout.column: 0; Layout.rowSpan: cols.columns === 3 ? 1 : 2
                    Layout.preferredWidth: cols.colW; Layout.maximumWidth: cols.colW; Layout.minimumWidth: cols.colW
                    Layout.alignment: Qt.AlignTop
                    spacing: 8

                    GroupTitle { text: Tr.t("MOVIE AND PROJECT") }
                    // the movie and the project folder as drop boxes (user, 2026-12-03); in a drawer: modal
                    RowLayout {
                        objectName: "advancedPathBoxes"
                        Layout.fillWidth: true; spacing: 8
                        PathBox {
                            objectName: "advancedSource"
                            key: "source"; label: "Movie"
                            modal: true; folder: false
                            files: ["mp4", "mkv", "mov", "avi", "m2ts", "ts", "webm"]
                            path: drawer.ac && drawer.ac.store ? String(drawer.ac.store.source || "") : ""
                            help: "The movie file."
                            onPicked: (p) => drawer.ac.setOption("source", p)
                            onBrowse: drawer.chooseMovie()
                        }
                        PathBox {
                            objectName: "advancedProject"
                            key: "project_dir"; label: "Output Folder"
                            modal: true
                            path: drawer.ac && drawer.ac.store ? String(drawer.ac.store.project_dir || "") : ""
                            help: "Where conversions go: each movie gets a folder of its own inside it (named for the movie) with its scenes, every step's files, the final video and the record of the run. Picked beside the movie unless you choose one."
                            onPicked: (p) => drawer.ac.setOption("project_dir", p)
                            onBrowse: drawer.chooseProject()
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Lbl { text: Tr.t("Look the movie up on Wikipedia"); Layout.fillWidth: true; Layout.preferredWidth: -1
                              HoverTip { tip: "Its year, title and a short description, from Wikipedia. Sends only the movie's name (and year) there; off, nothing leaves this PC." } }
                        Toggle {
                            objectName: "advancedLookUp"
                            checked: !!drawer.o.look_up_movie
                            onToggled: {
                                drawer.ac.setOption("look_up_movie", checked)
                                if (checked) drawer.ac.lookUpAgain()
                                checked = Qt.binding(() => !!drawer.o.look_up_movie)
                            }
                        }
                    }

                    // only part of the movie (user, 2026-11-17)
                    GroupTitle { text: Tr.t("PART OF THE MOVIE") }
                    // both boxes share what the column has (user, 2026-11-17: fixed widths pushed the column into the next)
                    RowLayout {
                        Layout.fillWidth: true; spacing: 8
                        Lbl { text: Tr.t("Start at"); HoverTip { tip: "Converts only the scenes from here to the end time. 1:23:45, 83:20 or 95 (seconds). Empty: from the start." } }
                        ABox { objectName: "advancedStart"; key: "start_time"; numeric: false; placeholderText: Tr.t("the start")
                               Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.minimumWidth: 64 }
                        Lbl { text: Tr.t("End at"); Layout.preferredWidth: implicitWidth }
                        ABox { objectName: "advancedEnd"; key: "end_time"; numeric: false; placeholderText: Tr.t("the end")
                               Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.minimumWidth: 64 }
                    }
                    Faint {
                        Layout.fillWidth: true; wrapMode: Text.Wrap
                        text: Tr.t("Scene Cut still reads the whole movie; only the scenes that show any of this part are converted, and the sound follows them.")
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        GroupTitle { text: Tr.t("RESOLUTION"); Layout.fillWidth: true }
                        Text {
                            Layout.topMargin: 12
                            visible: !!drawer.o.source && !!drawer.ac && drawer.ac.shapesState !== "looking"
                            text: Tr.t("Look again")
                            color: Theme.accentInk; font.family: Theme.bodyFont; font.pixelSize: 12
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: drawer.ac.redetectShapes() }
                            HoverTip { tip: "Read the movie again for its aspect ratios." }
                        }
                    }
                    GridLayout {
                        columns: 3; columnSpacing: 8; rowSpacing: 6
                        Item { implicitWidth: 84; implicitHeight: 1 }
                        Faint { text: Tr.t("DepthCrafter") }
                        Faint { text: Tr.t("Inpainting") }
                        Repeater {
                            model: drawer.shapeRows
                            delegate: Text {
                                required property var modelData
                                required property int index
                                Layout.row: 1 + index; Layout.column: 0
                                text: Tr.t(!modelData.shape ? "Every scene" : modelData.shape + (modelData.main && drawer.shapeRows.length > 1 ? "  main" : ""))
                                color: Theme.fgIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.bodyFont; font.pixelSize: 13
                            }
                        }
                        Repeater {
                            model: drawer.shapeRows
                            delegate: PresetButton {
                                required property var modelData
                                required property int index
                                objectName: "advancedDcRes" + (modelData.main ? "" : "_" + modelData.shape)
                                Layout.row: 1 + index; Layout.column: 1
                                Layout.preferredWidth: 120
                                readonly property string val: drawer.sizeText("dc", modelData.shape, modelData.main)
                                dc: drawer.dcCtl
                                presets: drawer.dcCtl ? (drawer.dcCtl.presets && drawer.dcCtl.presetsFor(modelData.shape)) : []
                                note: ""
                                st: drawer.sizeOf(val)
                                widthKey: "w"; heightKey: "h"
                                valueText: val.replace("x", "×")
                                idleText: drawer.idleText("dc", modelData.shape, modelData.main)
                                clearText: drawer.o.quality ? "768 wide (always)" : modelData.main ? "DepthCrafter's own setting" : "Auto Size pick (" + drawer.autoPick(drawer.dcCtl, modelData.shape) + ")"
                                clear: () => drawer.setSize("dc", modelData.shape, modelData.main, "")
                                apply: (w, h) => drawer.setSize("dc", modelData.shape, modelData.main, w + "x" + h)
                                emptyText: "No sizes for this shape yet. Tick some in Settings > DepthCrafter > Custom Resolution Presets."
                            }
                        }
                        Repeater {
                            model: drawer.shapeRows
                            delegate: PresetButton {
                                required property var modelData
                                required property int index
                                objectName: "advancedInpaintRes" + (modelData.main ? "" : "_" + modelData.shape)
                                Layout.row: 1 + index; Layout.column: 2
                                Layout.preferredWidth: 120
                                readonly property string val: drawer.sizeText("inpaint", modelData.shape, modelData.main)
                                dc: drawer.spCtl
                                presets: drawer.spCtl ? (drawer.spCtl.presets && drawer.spCtl.presetsFor(modelData.shape)) : []
                                note: ""
                                st: drawer.sizeOf(val)
                                widthKey: "w"; heightKey: "h"
                                valueText: val.replace("x", "×")
                                idleText: drawer.idleText("inpaint", modelData.shape, modelData.main)
                                clearText: drawer.o.quality ? "Inpaint Quality's size" : modelData.main ? "Splatting's own Low Res size" : "Auto Size pick (" + drawer.autoPick(drawer.spCtl, modelData.shape) + ")"
                                clear: () => drawer.setSize("inpaint", modelData.shape, modelData.main, "")
                                apply: (w, h) => drawer.setSize("inpaint", modelData.shape, modelData.main, w + "x" + h)
                                emptyText: "No sizes for this shape yet. Tick some in Settings > Splatting > Custom Resolution Presets."
                            }
                        }
                    }
                    Faint {
                        Layout.fillWidth: true; wrapMode: Text.Wrap
                        color: drawer.ac && drawer.ac.shapesState === "failed" ? Theme.warning : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                        text: Tr.t(!drawer.ac ? "" : drawer.ac.shapesState === "looking" ? "Looking through the movie for other aspect ratios…"
                              : drawer.ac.shapesState === "failed" ? "Couldn't read the movie's aspect ratios: " + drawer.ac.shapesError
                              : (drawer.o.movie_shapes || []).length > 1 ? "Scene Cut crops each shot to its picture, so each shape gets its own size."
                              : drawer.o.quality ? "Inpaint Quality picks these; a size here wins." : "Pick Inpaint Quality, or a size here; none: the stages' own.")
                    }

                }

                // ---------------- column 2: output, order, failures ----------------
                ColumnLayout {
                    Layout.row: 0; Layout.column: 1
                    Layout.preferredWidth: cols.colW; Layout.maximumWidth: cols.colW; Layout.minimumWidth: cols.colW
                    Layout.alignment: Qt.AlignTop
                    spacing: 8

                    GroupTitle { text: Tr.t("OUTPUT AND ORDER") }
                    RowLayout {
                        spacing: 8
                        Lbl { text: Tr.t("3D output") }
                        Dropdown {
                            objectName: "advancedFormat"
                            readonly property var choices: drawer.ac ? drawer.ac.finalLayouts : []
                            model: choices
                            boxWidth: 210
                            currentIndex: Math.max(0, choices.indexOf(drawer.o.final_layout))
                            onActivated: (i) => drawer.ac.setOption("final_layout", choices[i])
                        }
                    }
                    RowLayout {
                        spacing: 8
                        Lbl { text: Tr.t("Order") }
                        SegmentedControl {
                            objectName: "advancedOrder"
                            compact: true; controlled: true
                            model: ["Step by step", "Groups of scenes"]
                            currentIndex: drawer.o.order === "groups" ? 1 : 0
                            onActivated: (i) => drawer.ac.setOption("order", i === 1 ? "groups" : "per_stage")
                            HoverTip { tip: "Step by step: each step for every scene, then the next -- the fewest model loads, the quickest way through; 3D arrives near the end and it needs the most disk space. Groups: a few scenes through every step, then the next few -- 3D sooner, far less disk." }
                        }
                    }
                    RowLayout {
                        visible: drawer.o.order === "groups"
                        spacing: 8
                        Lbl { text: Tr.t("Scenes per group") }
                        SpinField { objectName: "advancedGroupSize"; store: drawer.ac ? drawer.ac.store : null; key: "group_size"; from: 1; to: 9999; boxWidth: 56 }
                    }

                    RowLayout {
                        spacing: 8
                        Lbl { text: Tr.t("Test scenes") }
                        Choice {
                            objectName: "advancedTrialScenes"
                            key: "trial_scenes"; values: [1, 2, 3]
                            model: ["1", "2", "3"]
                            HoverTip { tip: "How many random scenes Try … first cuts and converts: one from each part of the movie, 48 frames or longer where it can, in a test folder beside the project." }
                        }
                    }

                    // the 3D itself (user, 2026-11-17)
                    GroupTitle { text: Tr.t("3D") }
                    RowLayout {
                        Layout.fillWidth: true
                        Lbl { text: Tr.t("Smooth convergence across cuts"); Layout.fillWidth: true; Layout.preferredWidth: -1
                              HoverTip { tip: "Auto convergence: the screen plane moves at most 0.15 from one scene to the next, so a cut never jolts it; a scene where none is found takes the one before's." } }
                        Toggle {
                            objectName: "advancedSmoothCuts"
                            checked: !!drawer.o.smooth_cuts
                            onToggled: { drawer.ac.setOption("smooth_cuts", checked); checked = Qt.binding(() => !!drawer.o.smooth_cuts) }
                        }
                    }

                    GroupTitle { text: Tr.t("WHEN SOMETHING GOES WRONG") }
                    RowLayout {
                        Layout.fillWidth: true
                        Lbl { text: Tr.t("Check each finished scene"); Layout.fillWidth: true; Layout.preferredWidth: -1
                              HoverTip { tip: "Each merged scene is checked: as long as its clip, and a depth map that isn't flat. One that fails stays in 2D in the movie and says why on its card." } }
                        Toggle {
                            objectName: "advancedCheckScenes"
                            checked: !!drawer.o.check_scenes
                            onToggled: { drawer.ac.setOption("check_scenes", checked); checked = Qt.binding(() => !!drawer.o.check_scenes) }
                        }
                    }
                    RowLayout {
                        spacing: 8
                        Lbl { text: Tr.t("If a scene fails") }
                        SegmentedControl {
                            objectName: "advancedOnFail"
                            compact: true; controlled: true
                            model: ["Keep it in 2D, go on", "Wait for me"]
                            currentIndex: drawer.ac ? drawer.ac.onFailChoices.indexOf(drawer.o.on_fail) : 0
                            onActivated: (i) => drawer.ac.setOption("on_fail", drawer.ac.onFailChoices[i])
                            HoverTip { tip: "Keep it in 2D: that scene goes into the movie as it was and the run goes on. Wait for me: the run pauses until you look." }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Lbl { text: Tr.t("Keep in-between files"); Layout.fillWidth: true; Layout.preferredWidth: -1; HoverTip { tip: "On: every step's files stay. Off: each is removed once nothing needs it -- much less disk space." } }
                        Toggle {
                            objectName: "advancedKeep"
                            checked: !!drawer.o.keep_intermediates
                            onToggled: { drawer.ac.setOption("keep_intermediates", checked); checked = Qt.binding(() => !!drawer.o.keep_intermediates) }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Lbl { text: Tr.t("DepthCrafter: Process as Segments"); Layout.fillWidth: true; Layout.preferredWidth: -1
                              HoverTip { tip: "Saves each DepthCrafter window as it finishes, so Pause now, a crash or a power cut loses one window, not the whole scene. DepthCrafter's Overlap must be no more than half its Window." } }
                        Toggle {
                            objectName: "advancedDcSegments"
                            checked: !!drawer.o.dc_segments
                            onToggled: { drawer.ac.setOption("dc_segments", checked); checked = Qt.binding(() => !!drawer.o.dc_segments) }
                        }
                    }
                }

                // ---------------- column 3: encoding (user, 2026-11-16); under column 2 when narrow ----------------
                ColumnLayout {
                    Layout.row: cols.columns === 3 ? 0 : 1; Layout.column: cols.columns === 3 ? 2 : 1
                    Layout.preferredWidth: cols.colW; Layout.maximumWidth: cols.colW; Layout.minimumWidth: cols.colW
                    Layout.alignment: Qt.AlignTop
                    spacing: 8

                    // no Depth maps choice (user, 2026-12-19): always 10-bit MP4 -- 8-bit bands, even from 10-bit sources

                    GroupTitle { text: Tr.t("FINISHED VIDEO") }
                    RowLayout {
                        spacing: 8
                        enabled: !drawer.o.dnxhr
                        Lbl { text: Tr.t("Codec") }
                        Choice { objectName: "advancedCodec"; key: "final_codec"; values: drawer.enc.final_codec || []; model: values
                                 HoverTip { tip: "H.265: smaller for the same look; every headset player and most TVs play it. H.264: for older players." } }
                    }
                    RowLayout {
                        spacing: 8
                        enabled: !drawer.o.dnxhr
                        Lbl { text: Tr.t("Container") }
                        Choice { objectName: "advancedContainer"; key: "final_container"; values: drawer.enc.final_container || []; model: values
                                 HoverTip { tip: "MP4: plays almost anywhere. MKV: for players that like it (it holds more kinds of sound and subtitles)." } }
                    }
                    RowLayout {
                        spacing: 8
                        enabled: !drawer.o.dnxhr
                        Lbl { text: Tr.t("Bit depth") }
                        Choice { objectName: "advancedBitDepth"; key: "final_bit_depth"; values: drawer.enc.final_bit_depth || []
                                 model: ["Auto", "8-bit", "10-bit"]
                                 HoverTip { tip: "Auto: 10-bit when the merged scenes are, else 8-bit." } }
                    }
                    RowLayout {
                        spacing: 8
                        enabled: !drawer.o.dnxhr
                        Lbl { text: Tr.t("Preset") }
                        Pick { objectName: "advancedPreset"; key: "final_preset"; values: drawer.enc.final_preset || []; model: values; boxWidth: 140
                               HoverTip { tip: "The encoder's preset: slower makes a smaller file at the same look." } }
                    }
                    RowLayout {
                        spacing: 8
                        enabled: !drawer.o.dnxhr
                        Lbl { text: Tr.t("Quality (CRF)") }
                        SpinField { objectName: "advancedCrf"; store: drawer.ac ? drawer.ac.store : null; key: "final_crf"; from: 1; to: 51; boxWidth: 52
                                    HoverTip { tip: "Lower is finer and bigger. 18 looks like the merged scenes; 23 is smaller." } }
                    }
                    RowLayout {
                        spacing: 8
                        enabled: !drawer.o.dnxhr
                        Lbl { text: Tr.t("Encoder") }
                        Pick { objectName: "advancedEncoder"; key: "final_encoder"; values: drawer.enc.final_encoder || []
                               model: ["Auto (NVENC when there is one)", "NVENC", "CPU"]; boxWidth: Math.min(290, cols.colW - 112) }
                    }
                    RowLayout {
                        spacing: 8
                        Lbl { text: Tr.t("Sound") }
                        Pick { objectName: "advancedAudio"; key: "final_audio"; values: drawer.enc.final_audio || []
                               model: ["Copy from the movie", "AAC (re-encoded)"]; boxWidth: Math.min(290, cols.colW - 112)
                               HoverTip { tip: "Copy: the movie's own soundtrack, untouched. AAC: re-encoded, for a player that can't play the movie's sound." } }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Lbl { text: Tr.t("Tag HDR movies as Rec.709"); Layout.fillWidth: true; Layout.preferredWidth: -1
                              HoverTip { tip: "An HDR-tagged movie converted as it is plays oversaturated. On: every step and the finished video are tagged Rec.709, which plays as testers graded it." } }
                        Toggle {
                            objectName: "advancedHdrRetag"
                            checked: !!drawer.o.hdr_retag
                            onToggled: { drawer.ac.setOption("hdr_retag", checked); checked = Qt.binding(() => !!drawer.o.hdr_retag) }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Lbl { text: Tr.t("Say the 3D layout in an MKV"); Layout.fillWidth: true; Layout.preferredWidth: -1
                              HoverTip { tip: "The MKV says it is side by side, top and bottom or anaglyph, so a player can show it in 3D without asking." } }
                        Toggle {
                            objectName: "advancedStereoTags"
                            checked: !!drawer.o.stereo_tags
                            onToggled: { drawer.ac.setOption("stereo_tags", checked); checked = Qt.binding(() => !!drawer.o.stereo_tags) }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Lbl { text: Tr.t("Put the black bars back (16:9)"); Layout.fillWidth: true; Layout.preferredWidth: -1
                              HoverTip { tip: "Scene Cut crops a movie's black bars off before converting. On: each finished scene and the movie are 16:9 in each eye again -- every scene at its own size in the middle, black above and below (or at the sides)." } }
                        Toggle {
                            objectName: "advancedPad169"
                            checked: !!drawer.o.pad_16_9
                            onToggled: { drawer.ac.setOption("pad_16_9", checked); checked = Qt.binding(() => !!drawer.o.pad_16_9) }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.topMargin: 6
                        Lbl { text: Tr.t("DNxHR, for editing"); Layout.fillWidth: true; Layout.preferredWidth: -1 }
                        Toggle {
                            objectName: "advancedDnxhr"
                            checked: !!drawer.o.dnxhr
                            onToggled: { drawer.ac.setOption("dnxhr", checked); checked = Qt.binding(() => !!drawer.o.dnxhr) }
                        }
                    }
                    Faint {
                        Layout.fillWidth: true; wrapMode: Text.Wrap
                        text: Tr.t("Off: one file any player opens. On: every step and the finished video as DNxHR .mov, for an editor; many times larger.")
                    }
                }
            }

            Repeater {
                model: drawer.ac ? drawer.ac.optionProblems : []
                Text {
                    required property var modelData
                    Layout.fillWidth: true; Layout.topMargin: 6; wrapMode: Text.Wrap
                    text: Tr.t(modelData)
                    color: Theme.warning; font.family: Theme.bodyFont; font.pixelSize: 13
                }
            }
            Rectangle { Layout.fillWidth: true; Layout.topMargin: 18; implicitHeight: 1; color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.14) }
            RowLayout {
                Layout.fillWidth: true; Layout.topMargin: 14
                Faint { Layout.fillWidth: true; font.pixelSize: 12; elide: Text.ElideRight; text: Tr.t(drawer.ac ? drawer.ac.diskText : "") }
                AccentButton { objectName: "advancedDone"; text: "Done"; kind: "filled"; implicitWidth: 112; onClicked: drawer.close() }
            }
        }
    }
}
