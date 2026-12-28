import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Studio

// The foot of a stage, arranged as v1 arranges it:
//
//   [ progress bar                                                        ]
//                          status line (centred)
//               [Start] [Cancel] [ ... ]                 [View Output Folder]
//                        [ secondary buttons ]
//
// DepthCrafter has the bar bare; Inpainting puts the whole foot -- bar, status and buttons (user,
// 2026-12-03: the buttons too, as the bare foot's glass holds them) -- in a "Progress" section: set
// `title` for that. The buttons are the default
// property and are centred; `trailing` sits at the far right, as v1 packs
// View Output Folder. `secondary` is a centred row beneath, folded away
// while `secondaryShown` is false -- DepthCrafter's segment tools, which do
// nothing without Process as Segments.
Item {
    id: bar
    objectName: "actionBar"
    property string title: ""
    // the console window (Main's); set, Open Console sits in the progress slab's top-right corner (user,
    // 2026-12-05: "move all open console buttons to the top right corner of the progress glass slab"): a titled
    // bar's heading, at its right end; a bare foot, at its top line's right end
    property var consoleRef: null
    readonly property bool cornerConsole: consoleRef !== null && !titled && !compact
    readonly property bool tipsShown: tips.length > 0 && (typeof Shell === "undefined" || Shell.showTips)
    // One row (user, 2026-12-21: the Depth Map and Inpainting pages): CompactFoot's layout in place of the one below,
    // with the VRAM estimate while no job runs. No `title` with it.
    property bool compact: false
    property var estimate: null              // V1Estimate / V2Estimate / DepthEstimate; null: none
    property string pickedPath: ""           // Upcoming Jobs' clicked clip: a click there shows the estimate again
    property string estimateClip: ""         // the clicked clip's name while the estimate is its own
    property string estimateSettings: ""     // the settings it stands on: a change puts a finished job's line away
    property var clipFacts: []               // the running clip's facts, on the line under the bar
    property real clipPart: -1               // a stage without JobStats' numbers: the running clip's part done, 0..1, on the
                                             // bar while the ring has the batch; -1: the batch on both
    property string passName: ""             // a stage without JobStats' numbers: its pass, under the ring's percent
    property var moreActions: []             // [{ name, text, enabled, run, tip }]: the "..." menu
    property var besideAction: null          // one of those, a button of its own left of Start (Splatting's sidecar)
    signal openOutput()
    property bool resultShown: false         // how the last job (or a refused Start) ended, until something changes
    readonly property bool estimateShown: compact && !!estimate && !busy && !resultShown
    onPickedPathChanged: resultShown = false
    onEstimateSettingsChanged: resultShown = false
    function engineText(b) {
        // one of a set (DVD's six): which, and the time left until the last is built
        const some = b.count > 1
        const time = b.late ? "taking longer than expected, "
            : some ? (b.left < 0 ? "" : b.left < 60 ? "under a minute left, " : "about " + Math.round(b.left / 60) + " min left, ")
            : b.expected > 0 ? "about " + Math.max(1, Math.round(b.expected / 60)) + " min, " : ""
        return !b.label ? "" : (some ? "Building TensorRT engine " + b.index + " of " + b.count : "Building a TensorRT engine")
            + " for " + b.label + (b.phase ? "  \u00b7  " + b.phase : "")
            + (b.fraction >= 0 ? "  " + Math.round(b.fraction * 100) + "%" : "")
            + "  \u00b7  " + time + "once for this size"
    }
    property bool busy: false
    property int done: 0
    property int total: 0
    property string status: ""
    // How long the job took, after the status once it ends (user, 2026-10-04:
    // "time completed in" as Inpainting has, for every stage): "Completed in
    // 12m 05s", or "Stopped after ..." when the status says it was stopped.
    // Measured here, from busy going on to off -- two clock readings, nothing
    // redraws while the job runs. Shown while the finish status stands;
    // false for a stage whose own status already says it (Inpainting).
    property bool jobTime: true
    property double jobStartedAt: 0
    property double jobEndedAt: 0
    property string jobTook: ""
    property string jobStatus: ""
    onBusyChanged: {
        if (busy) {
            jobStartedAt = Date.now(); jobTook = ""
        } else if (jobStartedAt > 0) {
            jobEndedAt = Date.now()
            jobTook = jobTime ? fmtDuration((jobEndedAt - jobStartedAt) / 1000) : ""
            jobStatus = status
            jobStartedAt = 0
            resultShown = true
        }
    }
    // the finish message can land just after busy goes off: it is still the job's
    onStatusChanged: {
        // a word while idle that isn't "Ready" (why a Start was refused): in the estimate's place too
        if (compact && !busy && settled && status !== "" && !/^ready/i.test(status)) resultShown = true
        noteJobStatus()
    }
    property bool settled: false
    Component.onCompleted: settled = true
    function noteJobStatus() { if (jobTook !== "" && Date.now() - jobEndedAt < 3000) jobStatus = status }
    function fmtDuration(s) {
        s = Math.max(0, Math.round(s))
        const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), sec = s % 60
        const two = (n) => (n < 10 ? "0" : "") + n
        return h > 0 ? h + "h " + two(m) + "m " + two(sec) + "s" : m > 0 ? m + "m " + two(sec) + "s" : sec + "s"
    }
    readonly property string statusShown: {
        if (busy || jobTook === "" || status !== jobStatus) return status
        const stopped = /stop|cancel/i.test(status)
        const took = (stopped ? "Stopped after " : "Completed in ") + jobTook
        return status !== "" ? status + "  ·  " + took : took
    }
    default property alias buttons: buttonRow.data
    property alias trailing: trailRow.data
    property alias secondary: secondRow.data
    property bool secondaryShown: false
    // DepthCrafter / Inpainting: the chunk ring, the s/it and a clip bar in
    // place of the batch bar (JobRing, JobRate, job_stats.py). Empty: the bar.
    property string statsStage: ""
    // which of the stage's pages this bar is (Inpainting's "v1", "v2", "m2s"): only its own job's
    // numbers, never another page's run (user, 2026-10-24). "" = the stage's, whoever runs it
    property string statsOwner: ""
    readonly property bool statsMine: typeof JobStats !== "undefined" && JobStats.stage === statsStage
        && (statsOwner === "" || JobStats.owner === statsOwner)
    // Tips above the bar (TipTicker); empty: none.
    property var tips: []
    // Set ("frames inpainted"): while the job runs, the line under the bar
    // is "50 / 400 frames inpainted" from the finished chunks, in place of
    // the batch's "Processing video n of m" (Current Clip Info has that).
    property string framesLabel: ""
    // Merging (user, 2026-09-27): while the job runs, the bar is the part of
    // the clip running -- the grain match first, then the render (then the
    // L/R split) -- each from 0, read off the engine's own console bars.
    property string phaseStage: ""
    readonly property string mergePhase: phaseStage !== "" && busy && typeof JobStats !== "undefined"
        && JobStats.stage === phaseStage && status.indexOf("Stopping") !== 0 ? JobStats.mergePhase : ""
    // the clip's part running and its percent, "" when none is told apart; and the line that says so
    readonly property string phaseText: mergePhase === "" ? ""
        : (mergePhase === "grain" ? "grain match " : mergePhase === "split" ? "split L/R " : "render ") + Math.round(JobStats.mergePercent) + "%"
    readonly property string statusLine: showFrames ? framesText
        : mergePhase === "grain" ? "Matching grain" + (JobStats.mergeClip ? ": " + JobStats.mergeClip : "…")
        : mergePhase === "split" ? "Splitting into left / right videos…" : statusShown
    readonly property bool showFrames: framesLabel !== "" && busy && typeof JobStats !== "undefined"
        && statsMine && JobStats.frames > 0 && status.indexOf("Stopping") !== 0
    // Inpainting, once the chunks are done (JobStats.phase): the bar starts
    // again for the hi-res blend's render, then the encode.
    readonly property string phase: showFrames ? JobStats.phase : ""
    // the batch's ETA, while clips come after this one: under the bar beside the clip's, or on a titled
    // bar's heading (user, 2026-10-24)
    readonly property bool batchEtaShown: ownEtaShown || (statsStage === "inpainting" || statsStage === "depthcrafter")
        && statsMine && JobStats.batchClips > 0
    // a stage that works out its batch's ETA itself (Splatting, Merging -- studio/batch_eta.py; user, 2026-12-12):
    // shown while its batch of more than one clip runs, the seconds left (-1: not yet, "Batch N/A")
    property bool ownEta: false
    property real ownEtaSeconds: -1
    readonly property bool ownEtaShown: ownEta && busy
    // ...and its running clip's, on the compact foot (H3; user, 2026-12-22), with its word for "not yet"
    property bool ownClipEta: false
    property real ownClipEtaSeconds: -1
    property string etaUnknown: "N/A"
    readonly property real batchEtaS: ownEtaShown ? ownEtaSeconds
        : typeof JobStats !== "undefined" ? JobStats.batchEta : -1
    readonly property bool batchEtaPartial: !ownEtaShown && typeof JobStats !== "undefined" && JobStats.etaPartial
    readonly property string framesText: !showFrames ? ""
        : phase === "render" ? "Hi-res blend: " + JobStats.renderDone + " / " + JobStats.renderTotal + " frames rendered"
        : phase === "encode" ? "Encoding the final video…"
        : JobStats.framesDone + " / " + JobStats.frames + " " + framesLabel

    // Under Liquid Glass a bare foot (no "Progress" section of its own) is a slab of glass like a section's
    // (user, 2026-12-03), its contents inset as a section's are; a titled bar's progress is a Section already
    readonly property bool footGlass: footGlassSlab.visible
    // the glass follows a drag and springs back, its text and buttons with it (user, 2026-12-11: "make the info and
    // text move with the glass panels ... splatting progress the glass doesnt move at all"): a bare foot pulls its
    // slab (the whole bar moves); a titled one is a Section that pulls itself, and the column over it follows
    GlassPull { id: barPull; glass: bar.titled ? null : footGlassSlab }
    transform: Translate { x: barPull.pullX; y: barPull.pullY }
    readonly property real sectionPullX: bar.titled && bar.titledSection ? bar.titledSection.pullX : 0
    readonly property real sectionPullY: bar.titled && bar.titledSection ? bar.titledSection.pullY : 0
    // the ink the slab's spot asks for under Liquid Glass (Theme.inkAt, as a Section's): its text follows it through
    // Theme.fgIn (user, 2026-12-10: "text should be white on the progress section for this background" -- with no
    // localInk of its own the bare foot's text took the theme's dark ink over a dark backdrop). A titled bar's column
    // lies OVER its Section, not in it, so it asks that Section (user, 2026-12-28: Scene Cut's tip and Ready)
    readonly property string localInk: titled ? (titledSection ? titledSection.localInk : "")
        : footGlassSlab.visible && !footGlassSlab.viaWindow
        ? Theme.inkAt(footGlassSlab.origin.x, footGlassSlab.origin.y, footGlassSlab.width, footGlassSlab.height,
                      footGlassSlab.tint, footGlassSlab.tintAmount) : ""
    readonly property bool titled: title.length > 0
    // ...a floating pill (user, 2026-12-03): no wider than pillMax, centred, its ends fully round, a shadow under
    // it; the contents kept clear of the round ends (a constant, so the height never feeds back into the width)
    readonly property real pillMax: 1240
    readonly property real pillInset: footGlass ? Math.max(0, (width - pillMax) / 2) : 0
    readonly property real padX: footGlass ? Theme.sectionInset + (compact ? 12 : 22) + pillInset : compact ? Theme.sectionInset : 0
    readonly property real padY: footGlass ? Theme.sectionPad + (compact ? 0 : 4) : compact ? Theme.sectionPad : 0
    implicitHeight: titled && titledSection ? titledSection.implicitHeight
        : slabTop + slabHeight
    // the panel or glass itself: an untitled foot's tips sit above it, in the gap to the panes (user, 2026-12-22; and
    // Splatting's "like the other stages")
    readonly property real slabTop: over.shown ? over.implicitHeight + 10 : 0
    readonly property real slabHeight: (compact && compactLoader.item ? compactLoader.item.implicitHeight : column.implicitHeight) + 2 * padY

    Item {
        x: bar.pillInset
        y: bar.slabTop
        width: parent.width - 2 * bar.pillInset
        height: bar.slabHeight
        z: -1
        LiquidGlass {
            id: footGlassSlab; objectName: "footGlass"; active: bar.title === ""; radius: 12
            capsule: true; margin: 16; shadowSet: 0.55
            pressed: barPull.active
            ink: bar.localInk !== "" ? bar.localInk : Theme.fgIn(bar.parent)   // its guard works toward this ink
        }
    }

    // a backing over thin glass (Theme.bed) for a bare foot; a titled one is a Section, its own panel
    Rectangle {
        x: -6
        y: bar.slabTop - 6
        width: parent.width + 12
        height: bar.slabHeight + 12
        radius: 12
        visible: Theme.bedAlpha > 0 && !bar.footGlass && !bar.titled && !bar.compact
        color: Theme.bed
    }
    // the compact foot's own panel, as a Section's, where there is no glass
    Rectangle {
        y: bar.slabTop
        width: parent.width
        height: bar.slabHeight
        visible: bar.compact && !bar.footGlass
        radius: 12
        color: Theme.panel
        border.width: Theme.outlineWidth
        border.color: Theme.outline
    }
    Loader {
        id: compactLoader
        active: bar.compact
        x: bar.padX
        y: bar.slabTop + bar.padY
        width: bar.width - 2 * bar.padX
        sourceComponent: CompactFoot { act: bar }
    }
    // Over the glass, on the backdrop itself, between the panes and the Progress (user, 2026-12-22: "too much bottom text";
    // under it for a day): a tip, or a TensorRT engine being built while it lasts. In the ink its own spot asks for, on a
    // soft frosted band as the window's status text; it stays put when the glass is pulled
    Item {
        id: over
        objectName: "overFoot"
        readonly property bool building: bar.compact && bar.busy && !!engineOver.b.label
        readonly property bool shown: building || !bar.titled && bar.tipsShown
        readonly property string localInk: overFrost.visible
            ? Theme.inkAt(overFrost.origin.x, overFrost.origin.y, overFrost.width + 28, overFrost.height + 28, "#000000", 0) : ""
        visible: shown
        x: bar.padX
        width: bar.width - 2 * bar.padX
        implicitHeight: building ? engineOver.implicitHeight : tipOver.implicitHeight
        height: implicitHeight
        transform: Translate { x: -barPull.pullX; y: -barPull.pullY }
        FrostBand {
            id: overFrost
            objectName: "overFrost"
            width: Math.min(over.width, over.building ? over.width : tipOver.contentWidth)
            height: over.height
            radius: 4
            fade: 14
        }
        ColumnLayout {
            id: engineOver
            objectName: "engineBuildRow"
            readonly property var b: typeof EngineBuild !== "undefined" ? EngineBuild.state : ({})
            visible: over.building
            width: parent.width
            spacing: 2
            Text {
                objectName: "engineBuildText"
                Layout.fillWidth: true
                elide: Text.ElideRight
                text: Tr.t(bar.engineText(engineOver.b))
                color: Theme.fgMutedIn(over)
                font.family: Theme.bodyFont
                font.pixelSize: Theme.smallSize + 1
                font.features: { "tnum": 1 }
            }
            ShimmerBar {
                objectName: "engineBuildBar"
                Layout.fillWidth: true
                implicitHeight: 3
                value: engineOver.b.fraction > 0 ? engineOver.b.fraction : 0
                shimmer: false
            }
        }
        TipTicker {
            id: tipOver
            objectName: bar.titled ? "" : "tipTicker"
            visible: !over.building
            width: parent.width
            tips: bar.titled ? [] : bar.tips
        }
    }

    function etaText(s, partial, label) {
        label = label || "ETA"
        if (s < 0)
            return label + " " + bar.etaUnknown
        var m = Math.round(s / 60)
        var left = s < 60 ? "< 1 min" : m < 60 ? m + " min" : Math.floor(m / 60) + " h " + (m % 60) + " min"
        // a TensorRT engine still building past its expected time: no finish time to give, only what follows it
        if (bar.statsStage !== "" && bar.statsMine && JobStats.etaLate)
            return label + " " + left + " after the engine build"
        if (partial)    // what isn't timed yet: Inpainting's hi-res render, DepthCrafter's encode / decode
            return label + " " + left + (bar.statsStage === "depthcrafter" ? " + encode/decode" : " + render")
        return label + " " + left + " \u00b7 " + new Date(Date.now() + s * 1000).toLocaleTimeString(Qt.locale(), Locale.ShortFormat)
    }

    component Progress: RowLayout {
        spacing: 16
        // DepthCrafter / Inpainting (user, 2026-09-27): the running chunk as a
        // ring, the last step's s/it beside it, then the bar -- the whole CLIP
        // (finished chunks plus the running one's steps), not the batch.
        JobRing {
            visible: bar.statsStage !== ""
            stage: bar.statsStage
            owner: bar.statsOwner
            Layout.alignment: Qt.AlignVCenter
        }
        JobRate {
            visible: bar.statsStage !== ""
            stage: bar.statsStage
            owner: bar.statsOwner
            Layout.alignment: Qt.AlignVCenter
            Layout.preferredWidth: 140      // "Inference Step 15 / 15"
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: 6
            TipTicker {
                objectName: bar.titled ? "tipTicker" : ""
                // a titled bar's; an untitled one's are above its glass (`over`)
                // Settings > Appearance > Show Tips turns them off everywhere
                visible: bar.titled && bar.tipsShown
                tips: bar.titled ? bar.tips : []
                Layout.fillWidth: true
                Layout.bottomMargin: 6
                // clear of the Batch ETA and a bare foot's Open Console at this line's right end
                Layout.rightMargin: (batchEta.visible ? batchEta.implicitWidth + 24 : 0)
                                    + (phaseEta.visible ? phaseEta.implicitWidth + 24 : 0)
                                    + (bar.cornerConsole ? cornerConsoleBtn.width + 16 : 0)
            }
            // a TensorRT engine being built for this page's job (user, 2026-11-20): its own little bar,
            // above the job's, while it lasts -- it moves a whole percent at a time (EngineBuild)
            ColumnLayout {
                id: engineRow
                objectName: "engineBuildRow"
                readonly property var b: typeof EngineBuild !== "undefined" ? EngineBuild.state : ({})
                visible: bar.busy && !!b.label
                Layout.fillWidth: true
                spacing: 4
                Text {
                    objectName: "engineBuildText"
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                    text: Tr.t(bar.engineText(engineRow.b))
                    color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                    font.family: Theme.bodyFont
                    font.pixelSize: Theme.smallSize + 1
                    font.features: { "tnum": 1 }
                }
                ShimmerBar {
                    objectName: "engineBuildBar"
                    Layout.fillWidth: true
                    implicitHeight: 4
                    value: engineRow.b.fraction > 0 ? engineRow.b.fraction : 0
                    shimmer: false
                }
            }
            // the clip, when this stage has the numbers
            RowLayout {
                visible: bar.statsStage !== ""
                Layout.fillWidth: true
                spacing: 10
                readonly property bool mine: bar.statsMine
                readonly property real clip: !mine ? 0
                    : bar.phase === "render" ? (JobStats.renderTotal > 0 ? JobStats.renderDone / JobStats.renderTotal : 0)
                    : bar.phase === "encode" ? 1
                    : JobStats.fraction
                ShimmerBar {
                    objectName: "clipBar"
                    Layout.fillWidth: true
                    implicitHeight: 8
                    value: parent.clip
                    shimmer: false
                }
                Text {
                    id: clipPercent
                    objectName: "clipPercent"
                    // just the number (user, 2026-10-09); the blend and the encode keep their word
                    text: Tr.t(!(parent.mine && JobStats.chunks > 0) ? "—"
                        : bar.phase === "render" ? "render " + Math.round(parent.clip * 100) + "%"
                        : bar.phase === "encode" ? "encode"
                        : Math.round(parent.clip * 100) + "%")
                    color: parent.mine && JobStats.chunks > 0 ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                    font.family: Theme.bodyFont
                    font.pixelSize: Theme.smallSize + 1
                    font.features: { "tnum": 1 }
                    Layout.preferredWidth: 64
                    horizontalAlignment: Text.AlignRight
                    // Inpainting: when the clip will be done (JobStats.eta, worked out
                    // per step and chunk), under the percentage. Anchored, not laid out,
                    // so it never narrows the bar; a finish time, so nothing ticks
                    // between updates (Theme.calm).
                    Text {
                        id: jobEta
                        objectName: "jobEtaText"
                        visible: (bar.statsStage === "inpainting" || bar.statsStage === "depthcrafter")
                                 && clipPercent.parent.mine
                        anchors.right: parent.right
                        anchors.top: parent.bottom
                        anchors.topMargin: 4
                        text: Tr.t(visible ? bar.etaText(JobStats.eta, JobStats.etaPartial, "Clip ETA") : "")  // user, 2026-10-27: "Clip ETA"
                        color: JobStats.eta >= 0 ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                        font.family: Theme.bodyFont
                        font.pixelSize: Theme.smallSize + 1
                        font.features: { "tnum": 1 }
                    }
                    // ...and the whole batch's, while clips come after this one (JobStats.batchEta;
                    // user, 2026-10-21) -- above the percentage, at the tip line's end (user,
                    // 2026-10-27: beside the clip's it crowded the status); a titled bar has it on its heading
                    Text {
                        id: batchEta
                        objectName: "batchEtaText"
                        visible: bar.batchEtaShown && bar.title === ""
                        anchors.right: parent.right
                        // left of a bare foot's Open Console, which has that corner (user, 2026-12-14: "console button and batch eta clash")
                        anchors.rightMargin: bar.cornerConsole ? cornerConsoleBtn.width + 16 : 0
                        anchors.bottom: parent.top
                        anchors.bottomMargin: 8
                        text: Tr.t(visible ? bar.etaText(bar.batchEtaS, bar.batchEtaPartial, "Batch") : "")
                        color: bar.batchEtaS >= 0 ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                        font.family: Theme.bodyFont
                        font.pixelSize: Theme.smallSize + 1
                        font.features: { "tnum": 1 }
                    }
                }
            }
            // the batch, elsewhere -- or Merging's running phase
            RowLayout {
                id: phaseRow
                visible: bar.statsStage === ""
                Layout.fillWidth: true
                spacing: 10
                readonly property bool phased: bar.mergePhase !== ""
                Item {
                    Layout.fillWidth: true
                    implicitHeight: 8
                    ShimmerBar {
                        objectName: "batchBar"
                        anchors.fill: parent
                        value: phaseRow.phased ? JobStats.mergePercent / 100
                             : (bar.total > 0 ? bar.done / bar.total : 0)
                        shimmer: false   // it shows only while busy, and never draws then (Theme.calm)
                    }
                    // the whole batch's ETA (Splatting's bare foot; user, 2026-12-12), above the bar's right
                    // end as Inpainting's is; a titled bar has it on its heading. Changes only as the job
                    // reports (the page's batchEta), a finish time: nothing ticks in between (Theme.calm)
                    Text {
                        id: phaseEta
                        objectName: "batchEtaPhase"
                        visible: bar.ownEtaShown && bar.title === ""
                        anchors.right: parent.right
                        // left of a bare foot's Open Console, which has that corner (user, 2026-12-14: "console button and batch eta clash")
                        anchors.rightMargin: bar.cornerConsole ? cornerConsoleBtn.width + 16 : 0
                        anchors.bottom: parent.top
                        anchors.bottomMargin: 8
                        text: Tr.t(visible ? bar.etaText(bar.batchEtaS, false, "Batch") : "")
                        color: bar.batchEtaS >= 0 ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                        font.family: Theme.bodyFont
                        font.pixelSize: Theme.smallSize + 1
                        font.features: { "tnum": 1 }
                    }
                    // No spinner or indeterminate bar (user, 2026-09-27): the bar
                    // moves only when the job reports progress, so a running job
                    // leaves the window still -- with the card full, every redraw
                    // costs the job (see Spinner).
                }
                Text {
                    objectName: "phasePercent"
                    visible: phaseRow.phased
                    text: Tr.t(bar.phaseText)
                    color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                    font.family: Theme.bodyFont
                    font.pixelSize: Theme.smallSize + 1
                    font.features: { "tnum": 1 }
                }
            }
            Row {
                Layout.alignment: Qt.AlignHCenter
                spacing: 8
                MorphLabel {
                    objectName: "abStatus"
                    anchors.verticalCenter: parent.verticalCenter
                    text: bar.statusLine
                    color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                    family: Theme.bodyFont
                    pixelSize: Theme.bodySize
                }
            }
        }
    }

    // a titled bar: the "Progress" section drawn round the whole foot -- its heading, and room in its body
    // (holder) where the column below lies; built only for a titled bar
    Loader {
        id: titledLoader
        active: bar.titled
        width: bar.width
        sourceComponent: Section {
                title: bar.title
                headerRight: [
                    // the batch's ETA at the heading's right end (user, 2026-10-24: beside the clip's,
                    // under the bar, a long status line ran into it)
                    Text {
                        objectName: "batchEtaHeader"
                        visible: bar.batchEtaShown
                        Layout.alignment: Qt.AlignVCenter
                        text: Tr.t(visible ? bar.etaText(bar.batchEtaS, bar.batchEtaPartial, "Batch") : "")
                        color: bar.batchEtaS >= 0 ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                        font.family: Theme.bodyFont
                        font.pixelSize: Theme.smallSize + 1
                        font.features: { "tnum": 1 }
                    },
                    // Open Console in the corner, after the ETA; live during a job
                    AccentButton {
                        objectName: "openConsole"
                        visible: bar.consoleRef !== null
                        text: "Open Console"
                        kind: "ghost"
                        iconGlyph: Theme.icon.console
                        implicitHeight: 26
                        onClicked: bar.consoleRef.bringUp()
                    }
                ]
                // the column's room: the holder is the body's last item, so the column sits from the section's
                // foot (less its padding) up by its own height
                Item { objectName: "progressHolder"; Layout.fillWidth: true; implicitHeight: column.implicitHeight }
        }
    }
    readonly property Item titledSection: titledLoader.item
    // a bare foot's Open Console, at the top line's right end (the tips' line, kept clear of it)
    AccentButton {
        id: cornerConsoleBtn
        transform: Translate { x: bar.sectionPullX; y: bar.sectionPullY }
        objectName: bar.titled ? "" : "openConsole"     // a titled bar's is on its heading
        visible: bar.cornerConsole
        z: 2
        x: column.x + column.width - width
        y: Math.max(bar.slabTop, column.y - 5)     // (no slab without the glass: not above the bar)
        text: "Open Console"
        kind: "ghost"
        iconGlyph: Theme.icon.console
        implicitHeight: 26
        onClicked: bar.consoleRef.bringUp()
    }

    ColumnLayout {
        id: column
        transform: Translate { x: bar.sectionPullX; y: bar.sectionPullY }
        objectName: "actionColumn"
        x: bar.titled ? Theme.sectionInset : bar.padX
        y: bar.titled && titledSection ? titledSection.height - Theme.sectionPad - implicitHeight : bar.slabTop + bar.padY
        width: parent.width - 2 * (bar.titled ? Theme.sectionInset : bar.padX)
        spacing: 8
        visible: !bar.compact

        // a line for Open Console in a bare foot's corner, and the batch's ETA beside it
        Item { Layout.fillWidth: true; implicitHeight: 18; visible: bar.cornerConsole }
        Progress { Layout.fillWidth: true }

        Item {
            id: buttonLine
            Layout.fillWidth: true
            // The buttons centred, the trailing ones at the right; slid left clear of them when
            // there's room for both, else the trailing ones on a line of their own under the rest
            // (2026-10-11: Merging's Merge All beside View Output Folder covered Move to Finish)
            readonly property bool tight: trailRow.implicitWidth > 0
                && buttonRow.implicitWidth + 16 + trailRow.implicitWidth > width
            implicitHeight: tight ? buttonRow.implicitHeight + 8 + trailRow.implicitHeight
                                  : Math.max(buttonRow.implicitHeight, trailRow.implicitHeight)
            GridLayout {
                id: buttonRow; objectName: "abButtons"; columnSpacing: 10; rowSpacing: 8
                // a compact foot has two rows: Start over the stop buttons, as wide as they are (user, 2026-12-21)
                columns: !bar.compact ? 99 : children.length > 2 && children[2].visible ? 2 : 1
                Component.onCompleted: {
                    if (!bar.compact) return
                    for (let i = 0; i < children.length; i++) children[i].Layout.fillWidth = true
                    // over both while Stop After Clip is there; one column with Stop alone, so the two are as wide
                    const c = children
                    if (c.length) c[0].Layout.columnSpan = Qt.binding(() => c.length > 2 && c[2].visible ? 2 : 1)
                }
                parent: bar.compact && compactLoader.item ? compactLoader.item.buttonSlot : buttonLine
                y: bar.compact ? 0 : (buttonLine.tight ? buttonRow.implicitHeight : buttonLine.height) / 2 - height / 2
                x: bar.compact ? 0 : buttonLine.tight ? (buttonLine.width - width) / 2
                                    : Math.max(0, Math.min((buttonLine.width - width) / 2, buttonLine.width - trailRow.implicitWidth - 16 - width))
            }
            RowLayout {
                id: trailRow; objectName: "abTrailing"; spacing: 8
                anchors.right: parent.right
                y: buttonLine.tight ? buttonRow.implicitHeight + 8 : (buttonLine.height - height) / 2
            }
        }

        Item {
            id: second
            Layout.fillWidth: true
            // Folds like a FieldRow; the column's spacing folds with it, so a
            // hidden row costs no height at all.
            property real reveal: bar.secondaryShown && secondRow.children.length > 0 ? 1 : 0
            Behavior on reveal { NumberAnimation { duration: Theme.dur(300); easing.type: Easing.InOutCubic } }
            implicitHeight: secondRow.implicitHeight * reveal
            Layout.topMargin: (reveal - 1) * column.spacing
            opacity: reveal
            visible: reveal > 0.001
            clip: reveal < 1
            RowLayout { id: secondRow; objectName: "abSecondary"; anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; spacing: 10 }
        }
    }
}
