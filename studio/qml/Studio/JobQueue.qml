import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Studio

// Upcoming Jobs (user, 2026-09-27; Merging, then Splatting): the clips the
// batch will work through, the Batch Progress counter above them. Idle, a
// click on a row loads that clip into the preview. While a job runs, each row
// carries its own bar: the clips done full, the one being worked on at
// `progress` (the page says how far, when it can), the rest empty.
//
// The page supplies the stage's side: `running` (the clip the job reports,
// with or without its extension), `progress`, the counter, and `trustRunning`
// -- whether `running` only ever names the job's clips (Splatting blanks it at
// the start) or can still name the preview's (Merging), in which case a clip
// counts as worked on only once `working` goes true for it.
//
// The rows arrive one after another when the list changes -- only then, and
// only while no job runs (Theme.calm): nothing here animates during a job.
//
// A right-click on a row (user, 2026-10-10) offers what the page puts in
// `rowActions` -- [{ id, text, whenDone }] -- and sends the pick back as rowAction(id, path);
// a whenDone action is offered on a row finished this run (green) only.
Section {
    id: queue
    objectName: "jobQueue"
    title: "Upcoming Jobs"

    property var pv: null                  // the stage's preview (jobClips, clipPaths, videoIndex, showClip)
    // a stage with no preview can still let a click pick a row (Inpainting V2's estimate, user 2026-12-11):
    // with pickRows on, the row clicked is pickedPath, highlighted as a preview's shown clip is
    property bool pickRows: false
    property string pickedPath: ""
    // the stage's controller: Process Selected runs its startSelected()
    property var ctl: null
    // A stage with no preview (DepthCrafter, Inpainting; user, 2026-10-10) hands its
    // ClipQueue here: its rows don't load anything on a click
    property var source: null
    // the list itself: from the input folders (clip_queue.py), there before
    // any clip is picked and kept through a job
    readonly property var src: source ? source : (pv ? pv.jobClips : null)
    // The lists read ONCE per change, here; the rows index these. Each row read
    // src.clipPaths / clipFrames / clipFx itself -- a fresh copy of the whole list
    // from Python per read, about 6N copies of N entries per change (bug sweep A2)
    readonly property var paths: src ? src.clipPaths : []
    readonly property var frameCounts: src ? src.clipFrames : []
    readonly property var ratios: src && src.clipRatios !== undefined ? src.clipRatios : []
    readonly property var sizes: src && src.clipSizes !== undefined ? src.clipSizes : []     // one panel's "WxH"
    readonly property var fxs: src ? src.clipFx : []
    // ...and the names (tester, 2026-11-18: `src.clips.findIndex` on every clip change read the whole Python
    // list again for EVERY element it looked at -- N x N: 9 s a clip at 1500 clips, minutes at 6400, and the
    // window froze through a long DVD batch). Array methods on this copy cost nothing.
    readonly property var clipNames: src ? src.clips : []
    // the clip the preview shows
    readonly property string shownPath: pv && pv.loaded ? (pv.clipPaths[pv.videoIndex] || "") : ""
    property bool busy: false
    // a row's right-click menu: what the page offers ([] none), and the pick
    property var rowActions: []
    // a rowActions entry with toggle: true is an on/off for the row (Inpainting V2's Reverse, 2026-11-28): its
    // menu text is `text` while rowToggled(id, path) is false, `onText` while true
    property var rowToggled: null
    // a check before Process Selected starts the stage: beforeRun(go) calls go() when the run may start
    // (Inpainting V2: a missing Fewer-Steps LoRA asked about first, 2026-11-28); null starts at once
    property var beforeRun: null
    // a click on a row's still plays the stage's input for that clip (user, 2026-11-25: Inpainting V2's Lo-Res
    // splat; 2026-11-30: every list -- DepthCrafter's source, Splatting's depth map), its tip saying what...
    property bool thumbPlays: false
    property string thumbPlayLabel: "Play the clip"
    // ...and once the clip's job is done, what it plays instead: the stage's result, as src.thumbPlay gives it
    // (V2's inpaint, a depth map, a Lo-Res splat, a merge). "" = the input always.
    property string thumbPlayDoneLabel: ""
    // little icon buttons on each row, between the clip's name and its bar (user, 2026-11-25): the
    // right-click menu's items one click away -- [{ id, glyph, tip }], id "play" (the row's clip in the
    // PC's player), "explore" (Explorer with it selected) or a rowActions id (offered as the menu offers
    // it: a whenDone one on a finished row, a "back" one only on a Show Finished row, none during a job).
    // Shown only while the window is maximized or full screen, and only where the row has the room.
    property var rowButtons: []
    readonly property bool enlarged: !!Window.window && (Window.window.visibility === Window.Maximized
                                                         || Window.window.visibility === Window.FullScreen)
    function rowActionOf(id) { return rowActions.find(a => a.id === id) || null }
    signal rowAction(string id, string path)

    // "Send to <next stage>" (user, 2026-10-11; studio.send_on): a finished clip's
    // output loaded as the next stage's input, its output the same chapter's folder
    // -- `ctl` this stage, `next` / `nextCtl` / `stageIndex` the one after it
    function sendOn(path, ctl, next, nextCtl, stageIndex) {
        if (nextCtl.busy) { Theme.toast("warning", "Busy", "Wait for that stage's job to finish, then try again."); return }
        let ch = ({})
        if (ctl.chapterNum >= 0) {
            const c = (ctl.chapters || []).find(c => c.num === ctl.chapterNum)
            ch = Shell.stagePaths(next, ctl.chapterNum, c ? c.name : "")
        }
        const p = queue.src.sendPlan(path, ch)
        if (p.error) { Theme.toast("warning", "Couldn't send it on", p.error); return }
        nextCtl.loadSent(p)
        Shell.openStage(stageIndex, stageIndex === 2 ? 0 : -1)        // Inpainting: V1, which lists clips
    }
    // "Rerun in <stage before>" (user, 2026-10-31; studio.send_back): this clip -- or, when it is
    // ticked with others, every ticked clip -- back to `target` (its controller `targetCtl`): its
    // files brought back out of finished/, the old copies set aside, the clips ticked there and its
    // page (`stageIndex`, `tool`) shown once that is done
    property int backStage: -1
    property int backTool: -1
    function backPaths(path) {
        const i = paths.indexOf(path)
        return i >= 0 && ticks[i] && picked > 1 ? paths.filter((_p, k) => !!ticks[k]) : [path]
    }
    function sendBack(path, target, targetCtl, stageIndex, tool) {
        if (targetCtl.busy) { Theme.toast("warning", "Busy", "Wait for that stage's job to finish, then try again."); return }
        backStage = stageIndex; backTool = tool
        queue.src.sendBack(target, backPaths(path), targetCtl)
    }
    Connections {
        target: queue.src
        ignoreUnknownSignals: true
        function onSentBack(target, ok, title, text) {
            if (!ok) { Theme.toast("warning", title, text); return }
            if (queue.backStage >= 0) Shell.openStage(queue.backStage, queue.backTool)
        }
    }
    // Show Finished's rows (studio.clip_queue.archived_rows): dimmed, for a rerun only
    readonly property var archived: src && src.clipArchived !== undefined ? src.clipArchived : []
    // Inpainting V2: its inpaint there already, from any session -- the row green as one done this run (2026-11-25)
    // H3's list: a map made at 1x is there to upscale -- the row's 2x icon, and actions marked upscale (2026-12-23)
    readonly property var upscales: src && src.clipUpscale !== undefined ? src.clipUpscale : []
    function upscalePaths(path) { return backPaths(path).filter(p => !!upscales[paths.indexOf(p)]) }
    function offers(a, row) {
        return a.upscale ? row.canUpscale : row.archived ? !!a.back : (!a.whenDone || row.finished)
    }
    property string finishedTip: "Right-click one to rerun it in the stage before."
    readonly property var made: src && src.clipMade !== undefined ? src.clipMade : []
    // on a Resolve marker colour (marker_mode, 2026-12-05): each row's chapter, shown under its name
    readonly property var rowChapters: src && src.clipChapters !== undefined ? src.clipChapters : []
    readonly property int archivedCount: archived.filter(a => !!a).length
    // the ticks (user, 2026-09-30): Process Selected, Move Selected to Finished
    readonly property var ticks: src ? src.checked : []
    readonly property int picked: src ? src.checkedCount : 0
    readonly property bool moving: !!src && src.moving
    // Shift+click (a tester, 2026-10-29): every row from the last one ticked or unticked to this
    // one takes this one's new state. The anchor is a path, so a rescan can't point it elsewhere.
    property string tickAnchor: ""
    function tickTo(index) {
        if (!src || busy || moving || index < 0 || index >= paths.length) return
        const on = !ticks[index]
        const a = paths.indexOf(tickAnchor)
        const lo = a < 0 ? index : Math.min(a, index), hi = a < 0 ? index : Math.max(a, index)
        src.setCheckedMany(paths.slice(lo, hi + 1), on)
        tickAnchor = paths[index]
    }
    Connections {
        target: queue.src
        function onMovedToFinished(moved, left) {
            if (left.length)
                Theme.toast("warning", "Some clips were not moved", left.join(", ")
                            + " -- still in use. The rest went to finished.")
            else
                Theme.toast("success", moved === 1 ? "1 clip moved to finished" : moved + " clips moved to finished",
                            "Restore Finished brings them back.")
        }
    }
    property string running: ""            // the clip the job is on ("" idle)
    property real progress: 0              // how far the job is into `running`, 0-1
    property bool working: false           // Merging: the job really is working on `running`
    property bool trustRunning: false
    property string countText: "—"
    property string countHelp: ""
    // Splatting: a bar per pass, H over L (user, 2026-09-28: the one bar sat
    // empty until the clip was done). The page gives the labels, which passes
    // the job runs, and for the running clip the frames each pass has made
    // and which have finished; the row's frame count makes that a fraction.
    property var passes: []                // e.g. ["H", "L"]; empty: one bar from `progress`
    property var passOn: []
    property var passFrames: []
    property var passDone: []
    // Splatting's High VRAM Mode (user, 2026-10-30): every clip a job is on, [{name, frames, done}] (frames
    // and done per pass, as passFrames / passDone), and the clips its jobs finished this run
    property var jobs: []
    property var jobsDone: []
    function jobOf(k) {
        for (let i = 0; i < jobs.length; ++i)
            if (keyOf(jobs[i].name) === k) return jobs[i]
        return null
    }
    // the running clip is finished: every pass it runs done
    readonly property bool runningFinished: passes.length
        ? passes.every((_p, i) => !passOn[i] || !!passDone[i]) : progress >= 1
    // the name part that the job's reports and the list share
    function keyOf(name) { return String(name).replace(/\.[^.\\/]+$/, "") }
    // the clips the stage's run failed on (ctl.failedClips: Inpainting V2's, user 2026-12-14: "make the highlighted
    // clip red instead of green when a clip fails"), by key; copied to a JS array before mapping (the Python list)
    readonly property var failedKeys: {
        const raw = ctl && ctl.failedClips !== undefined ? ctl.failedClips : []
        const out = []
        for (let i = 0; i < raw.length; i++) out.push(keyOf(String(raw[i]).split(/[\\/]/).pop()))
        return out
    }
    readonly property int rowHeight: 52       // room for the clip's still (user, 2026-09-27)
    // a row with badges besides the sidecar's: a line for them under the name (user, 2026-10-17)
    readonly property int fxLineHeight: 16
    function fxUnder(fx) { return !!fx && fxOrder.some(f => f.kind !== "sidecar" && !!fx[f.flag]) }     // any badge but the sidecar's
    // the row numbers' column: as wide as the list's biggest number
    TextMetrics {
        id: numberMetrics
        font.family: Theme.bodyFont
        font.pixelSize: Theme.smallSize + 1
        text: Tr.t(String(Math.max(9, queue.clipNames.length)).replace(/./g, "0"))
    }
    // each row's bar: a set width, the name takes the rest
    readonly property real barWidth: Math.max(40, Math.min(110, (list.width - 8) * 0.22))
    // the bars' column: with passes, each bar has its letter before it
    readonly property real passColumnWidth: barWidth + (passes.length ? passMetrics.width + 4 : 0)
    TextMetrics {
        id: passMetrics
        font.family: Theme.bodyFont
        font.pixelSize: Theme.smallSize
        font.weight: Font.DemiBold
        text: Tr.t("L:")
    }
    // the clip count on the heading line (user, 2026-09-27), giving way with "..." in a narrow list (tester carlobs,
    // 2026-11-18); Refresh and Show Finished beside it are icons, their tips say the words (every width: 2026-12-21)
    // One heading line (user, 2026-12-21, the Depth Map and Inpainting pages): Select there instead of the tick bar,
    // which comes up once a clip is ticked; no Batch Progress line (the Progress foot has the batch's count)
    property bool compactHead: false
    headerRight: [
        Text {
            objectName: "queueClipCount"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.preferredWidth: implicitWidth
            elide: Text.ElideRight
            horizontalAlignment: Text.AlignRight
            // cut to a letter or two beside Select: not at all (the foot's estimate has the count)
            opacity: queue.compactHead && width < implicitWidth * 0.8 ? 0 : 1
            text: Tr.t(queue.clipNames.length
                  ? (queue.clipNames.length - queue.archivedCount) + " clips"
                    + (queue.archivedCount ? "  ·  " + queue.archivedCount + " finished" : "")
                    + (queue.picked ? "  ·  " + queue.picked + " selected" : "") : "")
            color: Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: Theme.smallSize
        },
        IconButton {
            objectName: "queueSelect"
            visible: queue.compactHead && !queue.busy && !!queue.src && queue.clipNames.length > 0 && queue.picked === 0
            iconGlyph: Theme.icon.multiSelect
            size: 24
            enabled: !queue.moving
            onClicked: queue.src.checkAll()
            HoverTip { tip: "Select All: ticks every clip in the list, and shows what to do with them: Process Selected, Move to Finished. "
                            + "Tick a clip's own box for just that one; Shift+click ticks a run of them." }
        },
        // Refresh (a tester, 2026-11-02): the input folders read again -- clips added from
        // outside Studio show up without changing a folder setting first. Every stage's list.
        IconButton {
            objectName: "queueRefreshIcon"
            visible: !!queue.src
            iconGlyph: Theme.icon.refresh
            size: 24
            enabled: !queue.busy && !queue.moving
            onClicked: queue.src.rescan()
            HoverTip { tip: "Refresh: reads the input folders again, so clips added or removed outside Studio show up in the list." }
        },
        // Show Finished (user, 2026-10-31): with Resume on, a finished clip leaves the list; this
        // lists those in finished/ again, dimmed, so one can be sent back to the stage before
        IconButton {
            objectName: "queueShowFinishedIcon"
            visible: !!queue.src && !!queue.src.canShowFinished
            iconGlyph: Theme.icon.view
            size: 24
            enabled: !queue.busy && !queue.moving
            onClicked: queue.src.setShowFinished(!queue.src.showFinished)
            HoverTip { tip: (queue.src && queue.src.showFinished ? "Hide Finished" : "Show Finished")
                            + ": the clips this stage has finished and Resume moved into its 'finished' folders, dimmed. "
                            + queue.finishedTip }
        }
    ]
    // Takes the room the rail has left rather than asking for its own: the
    // page must still fit a 1080p screen at 85% (check_merging_preview), and
    // the rail had 18 px to spare. So its implicit height is fixed -- the
    // heading, the counter and one row -- and the list fills whatever height
    // the layout gives the box (Layout.fillHeight).
    readonly property real headRowHeight: 26
    readonly property real fixedPart: 2 * Theme.sectionPad + 36 + (compactHead ? 0 : headRowHeight + spacing)
    // the compact lists' line shows only with a clip ticked
    readonly property bool ticksOn: !busy && !!src && clipNames.length > 0 && (!compactHead || picked > 0)
    readonly property real tickPart: compactHead && ticksOn ? headRowHeight + spacing : 0
    // one whole row at least -- the tallest one: a row with its badge line under the name is
    // fxLineHeight taller (user, 2026-10-24: in a squeezed Splatting list it was cut off)
    readonly property bool anyFxUnder: { for (let i = 0; i < fxs.length; i++) if (fxUnder(fxs[i])) return true; return false }
    readonly property real minList: rowHeight + (anyFxUnder ? fxLineHeight : 0) + 4
    // the room the rows have: the box less its heading, counter and tick bar. Short of one whole
    // row the list and its legend step aside -- the heading and counter stay -- rather than show
    // a row cut off at the bottom; the legend shows only where it fits under a whole row.
    readonly property real listRoom: height - fixedPart - tickPart
    readonly property bool listFits: listRoom >= minList
    // ...plus the tick bar when it shows: without it a short page (Merging at its minimum height) squeezed
    // the list below one row and the row spilled out of the box (user, 2026-10-10: "the alignment is off").
    implicitHeight: fixedPart + minList + tickPart
    Layout.fillHeight: true
    // Clipped only when squeezed below its own content (user, 2026-12-05: "the shadow on the bottom of clip list
    // on all except merging gets cut off" -- the pages clipped the whole card, and its floating shadow lies in the
    // glass's margin outside the card). The rows scroll inside the list's own clip either way.
    clip: height < implicitHeight - 0.5

    // the clips it has finished this run, by keyOf
    property var done: ({})
    property string lastRunning: ""
    // the clips the job has actually worked on: at the start, clipName still
    // names whatever the preview held, and that clip is not done by being left
    property var worked: ({})
    // a marker colour's run, chapter by chapter (ClipQueue.chainActive / chainBase / chainTotal; user, 2026-12-05):
    // the rows done in its earlier chapters stay done, and the count is the whole run's
    readonly property bool inChain: !!src && src.chainActive === true && src.chainBase > 0
    function chainCount(t) {
        if (!src || !(src.chainTotal > 0)) return t
        const m = String(t || "").match(/^\s*(\d+)\s*\/\s*(\d+)/)
        // the stages' own counts are the whole run's already (marker_run.count_text, 2026-12-10)
        return m && Number(m[2]) !== src.chainTotal ? (src.chainBase + Number(m[1])) + " / " + src.chainTotal : t
    }
    onBusyChanged: {
        if (busy && !inChain) {
            done = ({}); worked = ({}); lastRunning = ""
            if (src && src.chainActive !== true && src.chainTotal > 0) src.clearChain()   // an ordinary run: its own count
        }
        batchKey = pathsKey       // the clips the batch ran over (held while it runs)
        batchPaths = paths.slice()
        countStale = false
    }
    // The batch's count stays up after it ends -- until the list holds other
    // clips (a new batch loaded): then it's "—" until the next run (user,
    // 2026-10-05: the last batch's 29 / 29 sat over a new batch of 40). Clips
    // that only LEFT the list (the batch moved them to finished, and the list is
    // read again after every job) keep it.
    readonly property string pathsKey: src ? JSON.stringify(paths) : ""
    property string batchKey: ""
    property var batchPaths: []
    property bool countStale: false
    onPathsKeyChanged: if (!busy && batchKey !== "" && pathsKey !== batchKey
                           && paths.some(p => batchPaths.indexOf(p) < 0)) countStale = true
    function markWorked() {
        const k = keyOf(running)
        if (running !== "" && (trustRunning || working) && !worked[k]) {
            const w = Object.assign({}, worked); w[k] = true; worked = w
        }
    }
    onWorkingChanged: markWorked()
    onRunningChanged: {
        const k = keyOf(running)
        // on to ANOTHER clip: the one before is done. The name clearing as the
        // job ends is not that -- the end is judged by its passes below (audit
        // 2026-09-28: a Stop between the passes marked the clip done here)
        // (with jobs side by side the name moves to the clip started last: the one before may still run)
        if (running !== "" && lastRunning !== "" && lastRunning !== k && worked[lastRunning] && !jobOf(lastRunning)) {
            const d = Object.assign({}, done); d[lastRunning] = true; done = d
        }
        if (running !== "") lastRunning = k
        markWorked()
    }
    // when the job ends, the last clip it was on is done too (unless stopped
    // part-way -- the counter says which; a stopped clip keeps its bar)
    Connections {
        target: queue
        function onBusyChanged() {
            if (!queue.busy && queue.lastRunning !== "" && queue.worked[queue.lastRunning] && queue.runningFinished) {
                const d = Object.assign({}, queue.done); d[queue.lastRunning] = true; queue.done = d
            }
        }
    }

    // the list's label: no _inpainted_ suffix and no extension (the tooltip has the file)
    function shortName(name) {
        return keyOf(String(name).replace(/_inpainted_(right_eye|dual_sbs|sbs)F?(?=\.[^.]+$)/, ""))
    }
    // The clip the job is on shows its live progress even if it was marked done
    // earlier in the run (a clip done twice, or a stale mark): done is for the
    // clips the job has left.
    function passProgressOf(name, i, frames) {
        if (!passOn[i]) return 0
        const k = keyOf(name)
        const job = jobOf(k)            // High VRAM Mode: each job's clip shows its own passes
        if (job) return job.done[i] ? 1 : frames > 0 ? Math.max(0, Math.min(1, (job.frames[i] || 0) / frames)) : 0
        if (jobsDone.indexOf(k) >= 0) return 1
        // the clip the job is on -- or, once a job was stopped part-way, the
        // one it stopped on: it keeps its bars (the passes stay until the next
        // run starts) rather than showing empty
        const live = (running !== "" && k === keyOf(running))
                     || (!busy && running === "" && k === lastRunning && !done[k] && !!worked[k])
        if (!live) return done[k] ? 1 : 0
        if (passDone[i]) return 1
        return frames > 0 ? Math.max(0, Math.min(1, (passFrames[i] || 0) / frames)) : 0
    }
    function progressOf(name) {
        const k = keyOf(name)
        if (running !== "" && k === keyOf(running)) return Math.max(0, Math.min(1, progress))
        return done[k] ? 1 : 0
    }

    // entrance: rows made within a moment of the list changing arrive staggered
    property double revealAt: 0
    Connections {
        target: queue.src
        function onChanged() {
            const n = queue.clipNames.length
            if (n !== list.count || queue._firstNames !== (n ? queue.clipNames[0] : "")) {
                queue._firstNames = n ? queue.clipNames[0] : ""
                queue.revealAt = Date.now()
            }
        }
    }
    property string _firstNames: ""

    // ---- the Special FX badges (user, 2026-09-27 on) and their legend (2026-10-03) ----
    // [kind, the row flag it reads (clip_queue.splat_fx), objectName, name]; the
    // order they sit in on a row
    readonly property var fxOrder: [
        { kind: "sidecar", flag: 3, name: "fxSidecar", label: "Sidecar saved" },
        { kind: "edited", flag: 4, name: "fxDepthEdited", label: "Depth map edited in the Depth Map Editor" },
        { kind: "vda", flag: 8, name: "fxVda", label: "Depth map from Video Depth Anything" },     // user, 2026-10-25
        { kind: "dvd", flag: 9, name: "fxDvd", label: "Depth map from DVD" },                      // user, 2026-11-07
        { kind: "h3", flag: 13, name: "fxH3", label: "Depth map from H3" },                        // 2026-12-22
        { kind: "blend", flag: 12, name: "fxBlend", label: "Depth map blended from two" },         // user, 2026-12-21
        { kind: "text", flag: 5, name: "fxTextMask", label: "Detect Text mask saved" },
        { kind: "keyframe", flag: 0, name: "fxKeyframe", label: "Keyframes" },
        { kind: "break", flag: 1, name: "fxFrameBreak", label: "Frame Break" },
        { kind: "pop", flag: 2, name: "fxPopBoost", label: "Pop Out Boost" },
        { kind: "particles", flag: 6, name: "fxParticles", label: "Rain" },      // was "Particles (rain)" (user, 2026-10-10)
        { kind: "erased", flag: 7, name: "fxErased", label: "Object removed (Erase from Clip)" },  // user, 2026-10-16
        { kind: "v2", flag: 10, name: "fxV2", label: "Inpainted by Inpainting V2" },              // user, 2026-11-25
        { kind: "reverse", flag: 11, name: "fxReverse", label: "Inpainted in reverse, from the last frame to the first" }  // user, 2026-11-28
    ]
    // which the legend names, in its order (down each column); [] hides it
    property var legendKinds: []
    readonly property var legendItems: legendKinds.map(k => fxOrder.find(f => f.kind === k)).filter(f => !!f)
    readonly property var legendText: ({ sidecar: "Sidecar", edited: "Depth edited", text: "Detect Text",
                                         keyframe: "Keyframes", "break": "Frame Break", pop: "Pop Out Boost",
                                         particles: "Rain", erased: "Object removed", vda: "VDA map", dvd: "DVD map", h3: "H3 map", blend: "Blended map",
                                         v2: "Inpainting V2", reverse: "Reverse" })

    component FxIcon: Item {
        id: fxIcon
        property string kind: ""
        // off: nothing of it is made. A row has a place for all fourteen, and their drawings, hidden or not, were 364 of
        // its 451 items -- 20 ms a row while the list scrolled (user, 2026-12-31: "scrolling is laggy still")
        property bool shown: true
        property string tip: ""
        readonly property string pillText: ({ vda: "VDA", dvd: "DVD", h3: "H3", blend: "BLEND", v2: "V2", reverse: "REV" })[kind] || ""
        visible: shown
        width: pillText !== "" ? (art.item ? art.item.width : 12) : kind === "text" || kind === "break" ? 14 : kind === "sidecar" ? 11 : 12
        height: 12
        Loader {
            id: art
            active: fxIcon.shown
            anchors.centerIn: parent
            sourceComponent: fxIcon.pillText !== "" ? pillArt : ({ sidecar: sidecarArt, edited: editedArt, text: textArt,
                keyframe: keyframeArt, "break": breakArt, particles: particlesArt, erased: erasedArt, pop: popArt })[fxIcon.kind] || null
        }
        Loader {
            active: fxIcon.shown && fxIcon.tip !== ""
            anchors.fill: parent
            sourceComponent: Component { Item { HoverTip { tip: fxIcon.tip } } }
        }
        // a sidecar: a page with its corner folded down
        Component {
            id: sidecarArt
            Item {
                width: 11; height: 12
                Rectangle {
                    x: 1; y: 0
                    width: 9; height: 12; radius: 1.5
                    color: "transparent"
                    border.width: 1.2
                    border.color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                    Rectangle { x: 2.5; y: 4.5; width: 4; height: 1.2; color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null) }
                    Rectangle { x: 2.5; y: 7.2; width: 4; height: 1.2; color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null) }
                }
                Rectangle { x: 7; y: 0; width: 3; height: 3; color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null); radius: 0.5 }
            }
        }
        // the depth map is an edit from the Depth Map Editor: a pencil, in the accent ink
        Component {
            id: editedArt
            Icon {
                glyph: Theme.icon.edit
                size: 11
                color: Theme.accentInk
            }
        }
        // a Video Depth Anything map (user, 2026-10-25): "VDA" in a pill, in the accent ink; a DVD map's the same (user,
        // 2026-11-07); V2: an Inpainting V2 clip; REV: one Inpainting V2 runs in reverse (2026-11-28)
        Component {
            id: pillArt
            TagPill {
                text: fxIcon.pillText
            }
        }
        // Detect Text saved a mask: a caption box with a T in it
        Component {
            id: textArt
            Rectangle {
                width: 14; height: 11; radius: 2
                color: "transparent"
                border.width: 1.2
                border.color: Theme.accentInk
                Text {
                    anchors.centerIn: parent
                    anchors.verticalCenterOffset: 0.5
                    text: Tr.t("T")
                    color: Theme.accentInk
                    font.family: Theme.buttonFont
                    font.pixelSize: 8
                    font.weight: Font.Bold
                }
            }
        }
        // keyframes: a diamond, in the keyframe strip's blue
        Component {
            id: keyframeArt
            Rectangle {
                width: 8; height: 8; rotation: 45; radius: 1
                color: "#4fa8ff"
            }
        }
        // frame break: a frame with letterbox bars
        Component {
            id: breakArt
            Rectangle {
                width: 14; height: 10; radius: 1.5
                color: "transparent"
                border.width: 1.2
                border.color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                Rectangle { x: 0; y: 0; width: parent.width; height: 2.5; color: Theme.accentInk }
                Rectangle { x: 0; y: parent.height - 2.5; width: parent.width; height: 2.5; color: Theme.accentInk }
            }
        }
        // particles (user, 2026-10-08): three short slanting streaks, like falling rain
        Component {
            id: particlesArt
            Item {
                width: 12; height: 12
                Repeater {
                    model: [[2, 1], [6.5, 3.5], [3.5, 7]]
                    Rectangle {
                        required property var modelData
                        x: modelData[0]; y: modelData[1]
                        width: 1.6; height: 4.5; radius: 0.8
                        rotation: 20
                        color: "#7fc4ff"
                    }
                }
            }
        }
        // object removed (user, 2026-10-16): a circle struck through
        Component {
            id: erasedArt
            Item {
                width: 12; height: 12
                Rectangle {
                    anchors.centerIn: parent
                    width: 11; height: 11; radius: 5.5
                    color: "transparent"
                    border.width: 1.4
                    border.color: "#c38bff"
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: 1.6; height: 13; radius: 0.8
                    rotation: 45
                    color: "#c38bff"
                }
            }
        }
        // pop out boost: a burst -- a dot with a ring around it
        Component {
            id: popArt
            Rectangle {
                width: 11; height: 11; radius: 5.5
                color: "transparent"
                border.width: 1.5
                border.color: Theme.warning
                Rectangle { anchors.centerIn: parent; width: 4; height: 4; radius: 2; color: Theme.warning }
            }
        }
    }

    // One line of icons over the rows (user, 2026-12-21: "clean up these functions in the clip lists with icons instead
    // of full text"; it was the Batch Progress line and a line of four text buttons). Idle: a tick box in line with the
    // rows' own -- all, or none -- then what to do with the ticked ones; during a job: the batch's count in their place.
    // Its height comes from fixedPart / listRoom.
    RowLayout {
        id: headRow
        visible: !queue.compactHead || queue.ticksOn
        Layout.fillWidth: true
        Layout.preferredHeight: queue.headRowHeight
        Layout.maximumHeight: queue.headRowHeight
        spacing: 8
        RowLayout {
            id: tickBar
            objectName: "queueTickBar"
            visible: queue.ticksOn
            spacing: 4
            Layout.leftMargin: 10               // the rows' own margin
            AnimCheck {
                id: tickAll
                objectName: "queueSelectAll"
                readonly property int total: queue.clipNames.length - queue.archivedCount
                checkable: false
                checked: total > 0 && queue.picked >= total
                enabled: !queue.moving && total > 0
                onClicked: queue.picked > 0 ? queue.src.checkNone() : queue.src.checkAll()
                // some, not all: a dash
                Rectangle {
                    objectName: "queueSomeTicked"
                    x: 5; anchors.verticalCenter: parent.verticalCenter
                    width: 10; height: 2; radius: 1
                    visible: queue.picked > 0 && !tickAll.checked
                    color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                }
                HoverTip { tip: queue.picked > 0 ? "Deselect All: unticks every clip." : "Select All: ticks every clip in the list." }
            }
            IconButton {
                objectName: "queueProcessSelected"
                Layout.leftMargin: 4
                iconGlyph: Theme.icon.bolt
                size: 26; glyphSize: 15
                enabled: !!queue.ctl && !queue.moving && queue.picked > 0
                opacity: enabled ? 1 : Theme.dim(0.35)
                onClicked: queue.beforeRun ? queue.beforeRun(() => queue.ctl.startSelected()) : queue.ctl.startSelected()
                HoverTip { tip: "Process Selected: runs the batch on the ticked clips only, with the settings as they are. "
                                + "Start still runs every clip." }
            }
            IconButton {
                objectName: "queueMoveFinished"
                iconGlyph: Theme.icon.toFolder
                size: 26; glyphSize: 15
                enabled: !queue.moving && queue.picked > 0
                opacity: enabled ? 1 : Theme.dim(0.35)
                onClicked: queue.src.moveCheckedToFinished()
                HoverTip { tip: "Move to Finished: moves the ticked clips, and the files that go with each, into the 'finished' "
                                + "folders now, without processing them. They leave the list; Restore Finished brings them back." }
            }
            Text {
                objectName: "queueTickCount"
                visible: queue.moving || queue.compactHead
                text: Tr.t(queue.moving ? "Moving..." : queue.picked + " selected")
                color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont
                font.pixelSize: Theme.smallSize
            }
        }
        Text {
            visible: !queue.compactHead && queue.busy
            text: Tr.t("Batch Progress:")
            color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: Theme.bodySize
            HoverTip { tip: queue.countHelp }
        }
        // the last run's count stays up after it (user, 2026-10-05); no run yet: nothing to see
        Text {
            objectName: "queueBatchProgress"
            visible: !queue.compactHead
            opacity: text === "—" || text === "N/A" ? 0 : 1
            text: Tr.t(queue.countStale && !(queue.src && queue.src.chainTotal > 0) ? "—" : (queue.chainCount(queue.countText) || "—"))
            color: queue.busy ? Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                              : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: queue.busy ? Theme.bodySize : Theme.smallSize
            font.features: { "tnum": 1 }
            HoverTip { tip: queue.countHelp }
        }
        Item { Layout.fillWidth: true }
        // what the bars are, its P over their left ends (user, 2026-09-27):
        // a row's bar ends 10 px in from the row, the row 8 px in from the list
        Text {
            objectName: "queueProgressLabel"
            visible: !queue.compactHead
            text: Tr.t("Progress")
            color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: Theme.smallSize
            Layout.preferredWidth: queue.passColumnWidth + 18
            horizontalAlignment: Text.AlignLeft
            HoverTip { tip: queue.passes.length ? "H is the full-resolution pass, L the low-resolution one: each fills as the job renders that pass, full once done."
                                                   : "Each clip's bar fills as the job works on it: full once done." }
        }
    }

    ListView {
        id: list
        objectName: "jobQueueList"
        Layout.fillWidth: true
        Layout.preferredHeight: Math.max(queue.minList, queue.listRoom
                                         - (legend.visible ? legend.height + queue.spacing : 0))
        visible: queue.listFits
        clip: true
        spacing: 6
        model: queue.clipNames
        // a row that scrolls out is given the next clip instead of a new one being made (user, 2026-12-31)
        reuseItems: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: SlimScrollBar { onPressedChanged: if (pressed) wheelGlide.stop() }
        // The wheel scrolls two rows a notch (user, 2026-09-28: Qt's own step
        // crawled through a long list); a touchpad keeps its own pixel steps.
        // A notch glides there (user, 2026-10-05: smooth scrolling); notches in
        // quick succession add up and the glide carries on to the sum. It glides
        // during Splatting's and Merging's own jobs too (not heavy on the GPU --
        // user); while a heavier stage runs (Theme.durLight) it's an instant jump.
        property real wheelTarget: 0
        // where the wheel may take it: from originY, not 0. With rows of two heights (a badge row is
        // taller) the list only estimates the rows it hasn't built and shifts originY when it learns
        // better -- clamped to 0 .. contentHeight - height, the wheel stopped short of the last row,
        // or ran past it (user, 2026-10-24: "i can't scroll further down than this")
        function clampY(y) {
            const lo = list.originY
            return Math.max(lo, Math.min(Math.max(lo, lo + list.contentHeight - list.height), y))
        }
        NumberAnimation {
            id: wheelGlide
            objectName: "jobQueueGlide"
            target: list
            property: "contentY"
            duration: Theme.durLight(220)
            easing.type: Easing.OutCubic
            // the rows built on the way may move originY again: the glide lands inside the list
            onFinished: list.contentY = list.clampY(list.contentY)
        }
        WheelHandler {
            objectName: "jobQueueWheel"
            parent: list
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            onWheel: (e) => {
                const step = queue.rowHeight + list.spacing
                e.accepted = true
                if (e.pixelDelta.y !== 0) {            // a touchpad: already smooth, follow it
                    wheelGlide.stop()
                    list.contentY = list.clampY(list.contentY - e.pixelDelta.y)
                    return
                }
                // from where a glide still running is heading, so quick notches add up
                const from = wheelGlide.running ? list.wheelTarget : list.contentY
                list.wheelTarget = list.clampY(from - e.angleDelta.y / 120 * step * 2)
                if (wheelGlide.duration <= 0) {        // a heavy job runs: no animation
                    wheelGlide.stop()
                    list.contentY = list.wheelTarget
                    return
                }
                wheelGlide.stop()
                wheelGlide.from = list.contentY
                wheelGlide.to = list.wheelTarget
                wheelGlide.start()
            }
        }
        // a flick, a drag of the scroll bar or the list keeping the job's clip in
        // view takes over from a glide
        onMovementStarted: wheelGlide.stop()
        // the job's clip kept in view as it moves on
        Connections {
            target: queue
            function onRunningChanged() {
                if (!queue.src || queue.running === "") return
                const k = queue.keyOf(queue.running)
                const i = queue.clipNames.findIndex(n => queue.keyOf(n) === k)
                if (i >= 0) { wheelGlide.stop(); list.positionViewAtIndex(i, ListView.Contain) }
            }
        }

        delegate: Rectangle {
            id: row
            required property int index
            required property string modelData
            objectName: "jobQueueRow"
            width: ListView.view.width - 8
            readonly property var fx: queue.fxs.length > row.index ? queue.fxs[row.index] : null
            readonly property bool fxUnder: queue.fxUnder(fx)
            height: queue.rowHeight + (fxUnder ? queue.fxLineHeight : 0)
            radius: 8
            readonly property string path: queue.paths.length > index ? queue.paths[index] : ""
            // the clip the preview shows
            readonly property bool selected: !queue.busy && path !== ""
                                             && (queue.shownPath === path || (queue.pickRows && queue.pickedPath === path))
            readonly property bool current: (queue.running !== "" && queue.keyOf(modelData) === queue.keyOf(queue.running))
                                            || (queue.busy && !!queue.jobOf(queue.keyOf(modelData)))
            // finished this run: a light green of its own (user, 2026-10-05), until
            // the next run starts (queue.done is cleared then)
            readonly property bool finished: !current && !failed && (!!queue.done[queue.keyOf(modelData)] || !!queue.made[index]
                                                          || queue.jobsDone.indexOf(queue.keyOf(modelData)) >= 0)
            // Show Finished's: Resume moved it into finished/ (user, 2026-10-31)
            readonly property bool archived: !!queue.archived[index]
            readonly property bool canUpscale: !!queue.upscales[index]
            // the run failed on it (out of VRAM, say): red, not the finished green (user, 2026-12-14)
            readonly property bool failed: !current && queue.failedKeys.indexOf(queue.keyOf(modelData)) >= 0
            color: current ? Theme.alpha(Theme.accent, 0.16)
                 : failed ? Theme.alpha(Theme.danger, 0.20)
                 : finished ? Theme.alpha(Theme.success, 0.16)
                 : selected ? Theme.alpha(Theme.accent, 0.12)
                 : rowHover.hovered && !queue.busy ? Theme.hover : Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.04)
            border.width: selected || current ? 1 : 0
            border.color: Theme.alpha(Theme.accent, 0.6)

            // given another clip: its bar and tick are there at once, not eased over from the clip before
            property bool reusing: false
            ListView.onPooled: { reusing = true; enter.complete() }
            ListView.onReused: reusing = false

            // staggered entrance
            opacity: 1
            transform: Translate { id: slide; x: 0 }
            Component.onCompleted: {
                if (Theme.calm || Date.now() - queue.revealAt > 1200) return
                opacity = 0; slide.x = 18
                enter.start()
            }
            SequentialAnimation {
                id: enter
                PauseAnimation { duration: Math.min(10, row.index) * Theme.dur(45) }
                ParallelAnimation {
                    NumberAnimation { target: row; property: "opacity"; to: 1; duration: Theme.dur(260); easing.type: Easing.OutCubic }
                    NumberAnimation { target: slide; property: "x"; to: 0; duration: Theme.dur(320); easing.type: Easing.OutCubic }
                }
            }

            RowLayout {
                id: rowLay
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                spacing: 8
                // ticked for Process Selected / Move to Finished (user, 2026-09-30);
                // its own click target: a click on the rest of the row still
                // loads the clip into the preview
                AnimCheck {
                    id: tick
                    objectName: "jobQueueCheck"
                    checkable: false
                    still: row.reusing
                    checked: !!queue.ticks[row.index]
                    enabled: !queue.busy && !queue.moving && row.path !== ""
                    Layout.alignment: Qt.AlignVCenter
                    onClicked: { queue.src.setChecked(row.path, !checked); queue.tickAnchor = row.path }
                    // Shift+click: the run from the last tick to here. On a layer over the box, so it
                    // takes the press before the box does (check_clip_select: the run, and only once)
                    Item {
                        anchors.fill: parent
                        TapHandler {
                            objectName: "jobQueueCheckShift"
                            acceptedModifiers: Qt.ShiftModifier
                            gesturePolicy: TapHandler.ReleaseWithinBounds
                            enabled: tick.enabled
                            onTapped: queue.tickTo(row.index)
                        }
                    }
                    HoverTip { tip: "Tick to include this clip in Process Selected or Move to Finished. "
                                    + "Shift+click ticks every clip from the last one you ticked to this one." }
                }
                // its place in the batch (user, 2026-09-28), before the still;
                // wide enough for the list's biggest number so the stills line up
                Text {
                    objectName: "jobQueueNumber"
                    text: Tr.t(String(row.index + 1))
                    color: row.current ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                    font.family: Theme.bodyFont
                    font.pixelSize: Theme.smallSize + 1
                    font.features: { "tnum": 1 }
                    horizontalAlignment: Text.AlignRight
                    Layout.preferredWidth: numberMetrics.width
                    Layout.alignment: Qt.AlignVCenter
                }
                // a still from the clip, in place of the camera icon
                Rectangle {
                    objectName: "jobQueueThumbBox"
                    Layout.preferredWidth: 64
                    Layout.preferredHeight: 36
                    radius: 4
                    color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.06)
                    border.width: row.current ? 1 : 0
                    border.color: Theme.accent
                    clip: true
                    Image {
                        objectName: "jobQueueThumb"
                        anchors.fill: parent
                        anchors.margins: row.current ? 1 : 0
                        asynchronous: true           // Qt's loader thread, never the UI thread
                        cache: true
                        fillMode: Image.PreserveAspectCrop
                        sourceSize.height: 72
                        source: row.path ? "image://clipthumb/" + encodeURIComponent(row.path) : ""
                        opacity: status === Image.Ready ? 1 : 0
                        Behavior on opacity { NumberAnimation { duration: Theme.dur(200) } }
                    }
                    // the still plays its clip (queue.thumbPlays; user, 2026-11-25, Inpainting V2's Lo-Res splat):
                    // hovered, the whole still dims and an accent play icon shows over it; a click opens it in the
                    // PC's player. During a job too -- playing is only a look. Its press is its own: the row's
                    // click (load into the preview) doesn't fire under it.
                    // built only where it's wanted: no hidden play icon in the other stages' rows
                    Loader {
                        id: thumbPlayLoader
                        anchors.fill: parent
                        active: queue.thumbPlays
                        sourceComponent: Component {
                            MouseArea {
                                id: thumbPlay
                                objectName: "jobQueueThumbPlay"
                                anchors.fill: parent
                                visible: row.path !== ""
                                enabled: !Theme.modalOpen
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                acceptedButtons: Qt.LeftButton
                                // the stage's input before the clip's job, its result once that's there
                                // (thumbPlayDoneLabel; V2's inpaint, user 2026-11-25; every stage 2026-11-30) --
                                // looked up while hovered only (a folder listing; never one per row), so a clip that
                                // finished a moment ago plays its result at once
                                function pick() {
                                    const p = queue.src && queue.src.thumbPlay ? queue.src.thumbPlay(row.path) : null
                                    if (!p) return { path: row.path, result: false }
                                    const res = queue.thumbPlayDoneLabel !== "" && p.done
                                    return { path: (res ? p.result : p.input) || row.path, result: res }
                                }
                                readonly property var play: containsMouse ? pick() : ({ path: row.path, result: false })
                                readonly property string playPath: play.path
                                readonly property bool playsResult: play.result
                                onClicked: {
                                    const why = Shell.openFile(pick().path)
                                    if (why) Theme.toast("warning", "Couldn't open it", why)
                                }
                                Rectangle {
                                    objectName: "jobQueueThumbDim"
                                    anchors.fill: parent
                                    radius: 4
                                    color: Qt.rgba(0, 0, 0, thumbPlay.containsMouse ? (thumbPlay.pressed ? 0.62 : 0.5) : 0)
                                    Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
                                }
                                Icon {
                                    objectName: "jobQueueThumbPlayIcon"
                                    anchors.centerIn: parent
                                    anchors.horizontalCenterOffset: 1
                                    glyph: Theme.icon.play
                                    size: 16
                                    color: Theme.accent
                                    opacity: thumbPlay.containsMouse ? 1 : 0
                                    Behavior on opacity { NumberAnimation { duration: Theme.dur(120) } }
                                }
                                HoverTip { tip: (thumbPlay.playsResult ? queue.thumbPlayDoneLabel : queue.thumbPlayLabel)
                                                + "\n" + thumbPlay.playPath.replace(/\//g, "\\") }
                            }
                        }
                    }
                }
                // the name, its frame count under it (user, 2026-09-27)
                ColumnLayout {
                    id: nameCol
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignVCenter
                    spacing: 0
                    Text {
                        id: nameText
                        objectName: "jobQueueName"
                        text: Tr.t(queue.shortName(row.modelData) + (row.archived && !row.canUpscale ? "  (finished)" : ""))
                        color: row.archived ? Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null) : Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                        font.family: Theme.bodyFont
                        font.pixelSize: Theme.bodySize
                        elide: Text.ElideMiddle
                        Layout.fillWidth: true
                    }
                    Text {
                        id: frames
                        objectName: "jobQueueFrames"
                        readonly property int n: queue.frameCounts.length > row.index ? queue.frameCounts[row.index] : 0
                        // the clip's shape beside its length (user, 2026-10-11)
                        readonly property string shape: queue.ratios.length > row.index ? (queue.ratios[row.index] || "") : ""
                        readonly property string chapter: queue.rowChapters.length > row.index ? (queue.rowChapters[row.index] || "") : ""
                        visible: n > 0 || chapter !== ""
                        text: Tr.t([n > 0 ? n + " frames" : "", shape, chapter].filter(t => t).join("  ·  "))
                        elide: Text.ElideRight
                        color: Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                        font.family: Theme.bodyFont
                        font.pixelSize: Theme.smallSize
                        font.features: { "tnum": 1 }
                        Layout.fillWidth: true
                    }
                    // the Special FX this clip's sidecar uses (Splatting: jobClips.clipFx), as little badges, on
                    // their own line under the name (user, 2026-10-17); the sidecar's stays by the bars
                    Row {
                        id: fxUnderRow
                        objectName: "jobQueueFxUnder"
                        HoverHandler { id: fxUnderHover }
                        spacing: 5
                        readonly property var fx: row.fx
                        visible: row.fxUnder
                        topPadding: 3
                        Repeater {
                            model: queue.fxOrder.filter(f => f.kind !== "sidecar")
                            FxIcon {
                                required property var modelData
                                kind: modelData.kind
                                objectName: modelData.name
                                shown: !!row.fx && !!row.fx[modelData.flag]
                                tip: modelData.label
                            }
                        }
                    }
                }
                // its map can go up to 2x: one click does it (user, 2026-12-23), at any window size
                Loader {
                    id: upLoader
                    active: row.canUpscale
                    visible: active
                    Layout.alignment: Qt.AlignVCenter
                    sourceComponent: AbstractButton {
                        id: upButton
                        objectName: "jobQueueUpscale"
                        implicitWidth: 32; implicitHeight: 28
                        hoverEnabled: true
                        enabled: !queue.busy && !queue.moving && !Theme.modalOpen
                        opacity: enabled ? 1 : 0.4
                        onClicked: queue.rowAction("up2x", row.path)
                        HoverHandler { cursorShape: Qt.PointingHandCursor }
                        background: Item {
                            Rectangle {
                                anchors.centerIn: parent
                                width: 28; height: 20; radius: 10
                                color: Theme.alpha(Theme.accent, upButton.pressed ? 0.42 : upButton.hovered ? 0.3 : 0.14)
                                border.width: 1.2
                                border.color: Theme.accentInk
                                Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
                            }
                        }
                        contentItem: Text {
                            text: Tr.t("2x")
                            color: Theme.accentInk
                            font.family: Theme.buttonFont
                            font.pixelSize: 11
                            font.weight: Font.Bold
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                        HoverTip {
                            readonly property int many: upButton.hovered ? queue.upscalePaths(row.path).length : 1
                            tip: (many > 1 ? "Upscale " + many + " Selected Maps to 2x" : "Upscale Map to 2x")
                                 + ": doubles the finished depth map's size, using the clip's picture for the edges, "
                                 + "and replaces the old map. The depth isn't made again."
                        }
                    }
                }
                // the sidecar's badge, beside the bars
                Row {
                    id: sideFx
                    objectName: "jobQueueFx"
                    // over a badge, only the badge's tip shows (not the clip name's too)
                    HoverHandler { id: fxHover }
                    spacing: 5
                    readonly property var fx: row.fx
                    visible: !!fx && !!fx[3]
                    Layout.alignment: Qt.AlignVCenter
                    Repeater {
                        model: queue.fxOrder.filter(f => f.kind === "sidecar")
                        FxIcon {
                            required property var modelData
                            kind: modelData.kind
                            objectName: modelData.name
                            shown: !!row.fx && !!row.fx[modelData.flag]
                            tip: modelData.label
                        }
                    }
                }
                ColumnLayout {
                    id: barCol
                    visible: queue.passes.length === 0
                    // a set width: the name takes the rest of the row
                    Layout.preferredWidth: queue.barWidth
                    Layout.maximumWidth: queue.barWidth
                    Layout.alignment: Qt.AlignVCenter
                    spacing: 5
                    // an inpainter's clip: its low-res splat's size, one eye's (user, 2026-12-22: "the resolution of the low
                    // res splat it will be inpainting") -- over the bar: the name's column is too narrow for it
                    Text {
                        id: sizeText
                        objectName: "jobQueueSize"
                        text: Tr.t(queue.src && queue.src.showSizes === true && queue.sizes.length > row.index ? (queue.sizes[row.index] || "") : "")
                        visible: text !== ""
                        color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                        font.family: Theme.bodyFont
                        font.pixelSize: Theme.smallSize
                        font.features: { "tnum": 1 }
                        horizontalAlignment: Text.AlignRight
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: 8
                        Layout.fillWidth: true
                    }
                    ShimmerBar {
                        id: rowBar
                        objectName: "jobQueueBar"
                        Layout.fillWidth: true
                        implicitHeight: 6
                        still: row.reusing
                        value: queue.progressOf(row.modelData)
                        tint: row.failed ? Theme.danger : Theme.listFill
                        track: Theme.listTrack
                        shimmer: false
                    }
                }
                // one bar per pass, its letter before it; a pass the job
                // doesn't run is faded
                ColumnLayout {
                    id: passCol
                    objectName: "jobQueuePasses"
                    visible: queue.passes.length > 0
                    Layout.preferredWidth: queue.passColumnWidth
                    Layout.alignment: Qt.AlignVCenter
                    spacing: 3
                    Repeater {
                        model: queue.passes
                        RowLayout {
                            id: passRow
                            required property int index
                            required property string modelData
                            objectName: "jobQueuePass"
                            Layout.fillWidth: true
                            spacing: 4
                            opacity: queue.passOn[index] ? 1 : 0.35
                            Text {
                                text: Tr.t(passRow.modelData + ":")
                                color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                                font.family: Theme.bodyFont
                                font.pixelSize: Theme.smallSize
                                font.weight: Font.DemiBold
                                Layout.preferredWidth: passMetrics.width
                            }
                            ShimmerBar {
                                objectName: "jobQueuePassBar"
                                Layout.preferredWidth: queue.barWidth
                                implicitHeight: 5
                                still: row.reusing
                                value: queue.passProgressOf(row.modelData, passRow.index, frames.n)
                                tint: Theme.listFill
                                track: Theme.listTrack
                                shimmer: false
                            }
                        }
                    }
                }
            }
            // the row's icon buttons (queue.rowButtons), centred in the gap between the end of the name
            // (or the line under it, whichever is longer) and the start of the badge / bar; built only
            // while the window is enlarged, and shown only where that gap holds them
            Loader {
                id: rowButtonsLoader
                active: queue.enlarged && queue.rowButtons.length > 0 && row.path !== ""
                readonly property real nameEnd: rowLay.x + nameCol.x + Math.max(nameText.paintedWidth,
                    frames.visible ? frames.paintedWidth : 0, fxUnderRow.visible ? fxUnderRow.width : 0)
                readonly property real barStart: rowLay.x + (upLoader.visible ? upLoader.x : sideFx.visible ? sideFx.x : barCol.visible ? barCol.x : passCol.x)
                readonly property bool fits: !!item && barStart - nameEnd >= item.implicitWidth + 32
                x: Math.round((nameEnd + barStart - width) / 2)
                anchors.verticalCenter: parent.verticalCenter
                visible: fits
                sourceComponent: Row {
                    objectName: "jobQueueRowButtons"
                    spacing: 2
                    // over the buttons, only a button's tip shows (not the row's too)
                    readonly property bool hovered: buttonsHover.hovered
                    HoverHandler { id: buttonsHover }
                    Repeater {
                        model: queue.rowButtons
                        IconButton {
                            id: rb
                            required property var modelData
                            // play / explore: the row's own clip, any time (only a look); else a menu act
                            readonly property bool direct: modelData.id === "play" || modelData.id === "explore"
                            readonly property var act: direct ? null : queue.rowActionOf(modelData.id)
                            // offered as the right-click menu offers it
                            readonly property bool offered: direct || (act !== null && queue.offers(act, row))
                            readonly property int many: act && act.back ? queue.backPaths(row.path).length : 1
                            objectName: "jobQueueRowButton_" + modelData.id
                            visible: offered
                            enabled: !Theme.modalOpen && !queue.moving && (direct || !queue.busy)
                            opacity: enabled ? 1 : 0.35
                            size: 28
                            iconGlyph: modelData.glyph
                            tint: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                            onClicked: {
                                let why = ""
                                if (modelData.id === "play") why = Shell.openFile(row.path)
                                else if (modelData.id === "explore") why = Shell.revealFile(row.path)
                                else queue.rowAction(modelData.id, row.path)
                                if (why) Theme.toast("warning", modelData.id === "play" ? "Couldn't open it"
                                                                                        : "Couldn't open Explorer", why)
                            }
                            HoverTip {
                                tip: (rb.many > 1 ? rb.modelData.tip.replace(/^Rerun /, "Rerun " + rb.many + " Selected ")
                                                  : rb.modelData.tip)
                                     + (rb.direct ? "\n" + row.path.replace(/\//g, "\\") : "")
                            }
                        }
                    }
                }
            }
            HoverHandler { id: rowHover; enabled: !queue.busy && !Theme.modalOpen; cursorShape: queue.pv || queue.pickRows ? Qt.PointingHandCursor : Qt.ArrowCursor }
            TapHandler {
                enabled: !queue.busy && !!queue.pv && !Theme.modalOpen && !row.archived     // not in the preview's list
                acceptedModifiers: Qt.NoModifier
                onTapped: queue.pv.showClip(row.path)
            }
            // ...or, with no preview, picks the row (pickRows)
            TapHandler {
                objectName: "jobQueueRowPick"
                enabled: queue.pickRows && !queue.pv && !queue.busy && !Theme.modalOpen && row.path !== "" && !row.archived
                acceptedModifiers: Qt.NoModifier
                onTapped: queue.pickedPath = queue.pickedPath === row.path ? "" : row.path     // again: the whole list (2026-12-21)
            }
            // Shift+click on the row ticks a run too, as on its box
            TapHandler {
                objectName: "jobQueueRowShift"
                enabled: !queue.busy && !queue.moving && row.path !== "" && !Theme.modalOpen
                acceptedModifiers: Qt.ShiftModifier
                onTapped: queue.tickTo(row.index)
            }
            // open during a job too: Play is only a look (the actions wait for the job)
            TapHandler {
                objectName: "jobQueueRowMenuArea"
                acceptedButtons: Qt.RightButton
                enabled: !!queue.src && !queue.moving && row.path !== "" && !Theme.modalOpen
                onTapped: {
                    rowMenu.path = row.path
                    // an action marked whenDone shows on a row this run finished (green)
                    // only (user, 2026-10-11: "Send to <next stage>")
                    // a Show Finished row: the reruns only (a "back" action); on a ticked row with
                    // others ticked, a rerun takes them all and says how many (user, 2026-10-31)
                    const many = queue.backPaths(row.path).length
                    rowMenu.actions = queue.rowActions
                        .filter(a => queue.offers(a, row))
                        .map(a => a.upscale && queue.upscalePaths(row.path).length > 1
                             ? Object.assign({}, a, { text: a.manyText.replace("%1", queue.upscalePaths(row.path).length) }) : a)
                        .map(a => a.back && many > 1
                             ? Object.assign({}, a, { text: a.text.replace(/^Rerun /, "Rerun " + many + " Selected ") }) : a)
                        .map(a => a.toggle && queue.rowToggled && queue.rowToggled(a.id, row.path)
                             ? Object.assign({}, a, { text: a.onText || a.text }) : a)
                        // ...and, on a ticked row with others ticked, for all of them (as Rerun)
                        .map(a => a.toggle && many > 1
                             ? Object.assign({}, a, { text: a.text.replace("This Clip", many + " Selected Clips") }) : a)
                    rowMenu.plays = queue.src.playables(row.path)
                    rowMenu.explores = queue.src.explorables ? queue.src.explorables(row.path) : []
                    if (rowMenu.actions.length || rowMenu.plays.length || rowMenu.explores.length) rowMenu.popup()
                }
            }
            HoverTip {
                // not over the still's play area either: it has its own tip (user, 2026-11-28: two tips stacked)
                tip: fxHover.hovered || fxUnderHover.hovered
                     || (thumbPlayLoader.item && thumbPlayLoader.item.containsMouse)
                     || (upLoader.item && upLoader.item.hovered)
                     || (rowButtonsLoader.item && rowButtonsLoader.visible && rowButtonsLoader.item.hovered) ? "" : queue.busy ? row.modelData
                     : row.modelData + (queue.pv ? "\nClick to load it into the preview." : "")
                       + (queue.rowActions.length ? (queue.pv ? " Right-click for more." : "\nRight-click for more.") : "")
            }
        }

        Text {
            anchors.centerIn: parent
            width: Math.min(implicitWidth, parent.width - 16)
            wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
            visible: list.count === 0
            text: Tr.t("The clips appear here once the input folders are set.")
            color: Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: Theme.smallSize + 1
        }
    }

    // a row's right-click menu: the page's rowActions, then "Play ..." for each file
    // that goes with the clip (user, 2026-10-10: in the default player), then "Open ... in
    // Explorer" for each, selected there (user, 2026-10-18)
    StudioMenu {
        id: rowMenu
        objectName: "jobQueueRowMenu"
        property string path: ""
        property var actions: []
        property var plays: []
        property var explores: []
        Instantiator {
            model: rowMenu.actions
            delegate: MenuItem {
                required property var modelData
                objectName: "jobQueueAction_" + modelData.id
                text: modelData.text
                enabled: !queue.busy
                onTriggered: queue.rowAction(modelData.id, rowMenu.path)
            }
            onObjectAdded: (i, item) => rowMenu.insertItem(i, item)
            onObjectRemoved: (i, item) => rowMenu.removeItem(item)
        }
        MenuSeparator {
            contentItem: Rectangle { implicitHeight: rowMenu.plays.length && rowMenu.actions.length ? 1 : 0; color: Theme.border }
            padding: rowMenu.plays.length && rowMenu.actions.length ? 6 : 0
        }
        Instantiator {
            model: rowMenu.plays
            delegate: MenuItem {
                required property var modelData
                objectName: "jobQueuePlay"
                text: modelData.text
                onTriggered: {
                    const why = Shell.openFile(modelData.path)
                    if (why) Theme.toast("warning", "Couldn't open it", why)
                }
                HoverTip { tip: modelData.path }
            }
            onObjectAdded: (i, item) => rowMenu.insertItem(rowMenu.actions.length + 1 + i, item)
            onObjectRemoved: (i, item) => rowMenu.removeItem(item)
        }
        MenuSeparator {
            readonly property bool shown: rowMenu.explores.length > 0 && (rowMenu.plays.length + rowMenu.actions.length) > 0
            contentItem: Rectangle { implicitHeight: parent.shown ? 1 : 0; color: Theme.border }
            padding: shown ? 6 : 0
        }
        // last in the menu: appended after the separator above
        Instantiator {
            model: rowMenu.explores
            delegate: MenuItem {
                required property var modelData
                objectName: "jobQueueExplore"
                text: modelData.text
                onTriggered: {
                    const why = Shell.revealFile(modelData.path)
                    if (why) Theme.toast("warning", "Couldn't open Explorer", why)
                }
                HoverTip { tip: modelData.path.replace(/\//g, "\\") }
            }
            onObjectAdded: (i, item) => rowMenu.addItem(item)
            onObjectRemoved: (i, item) => rowMenu.removeItem(item)
        }
    }

    // what the badges on the rows mean (user, 2026-10-03), in up to three lined-up columns filled downwards: the badges
    // centred on one line, the names starting on another (user, 2026-12-22: "organize these so they're more neatly placed")
    Row {
        id: legend
        objectName: "jobQueueLegend"
        Layout.fillWidth: true
        Layout.preferredWidth: 0            // wraps in the list's width, as the tick bar does
        Layout.minimumWidth: 0
        Layout.maximumWidth: queue.width - 28
        visible: queue.legendItems.length > 0 && list.count > 0 && queue.listFits
                 && queue.listRoom - implicitHeight - queue.spacing >= queue.minList
        readonly property real room: queue.width - 28
        // the badge's width, near enough to choose the columns by (a pill's follows its font)
        readonly property var badgeW: ({ vda: 26, dvd: 26, blend: 36, v2: 19, reverse: 26 })
        function widthIn(cols) {            // of all the columns, without the gaps between them
            const all = queue.legendItems, rows = Math.ceil(all.length / cols)
            let sum = 0
            for (let i = 0; i < all.length; i += rows) {
                const col = all.slice(i, i + rows)
                sum += Math.max(...col.map(f => badgeW[f.kind] || 14)) + 6
                       + Math.max(...col.map(f => legendFont.advanceWidth(Tr.t(queue.legendText[f.kind] || ""))))
            }
            return sum
        }
        readonly property int columns: {
            void legendFont.font.family; void legendFont.font.pixelSize      // a new font: measured again
            for (let c = Math.min(3, queue.legendItems.length); c > 1; c--)
                if (widthIn(c) + (c - 1) * 12 <= room) return c
            return 1
        }
        readonly property int perColumn: Math.max(1, Math.ceil(queue.legendItems.length / columns))
        spacing: columns < 2 ? 0 : Math.max(12, Math.min(28, Math.floor((room - widthIn(columns)) / (columns - 1))))
        FontMetrics { id: legendFont; font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize }
        Repeater {
            model: Math.ceil(queue.legendItems.length / legend.perColumn)
            Column {
                id: legendColumn
                required property int index
                property real slot: 0       // the widest badge in this column
                function measure() {
                    let w = 0
                    for (let i = 0; i < legendRows.count; i++) {
                        const it = legendRows.itemAt(i)
                        if (it) w = Math.max(w, it.badgeWidth)
                    }
                    slot = w
                }
                spacing: 6
                Repeater {
                    id: legendRows
                    model: queue.legendItems.slice(legendColumn.index * legend.perColumn, (legendColumn.index + 1) * legend.perColumn)
                    onItemAdded: legendColumn.measure()
                    onItemRemoved: legendColumn.measure()
                    Row {
                        required property var modelData
                        readonly property real badgeWidth: badge.width
                        onBadgeWidthChanged: legendColumn.measure()
                        objectName: "jobQueueLegendItem"
                        spacing: 6
                        Item {
                            width: legendColumn.slot
                            height: badge.height
                            anchors.verticalCenter: parent.verticalCenter
                            FxIcon { id: badge; objectName: "jobQueueLegendBadge"; kind: modelData.kind; anchors.centerIn: parent }
                        }
                        Text {
                            objectName: "jobQueueLegendName"
                            anchors.verticalCenter: parent.verticalCenter
                            text: Tr.t(queue.legendText[parent.modelData.kind] || "")
                            color: Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                            font.family: Theme.bodyFont
                            font.pixelSize: Theme.smallSize
                        }
                    }
                }
            }
        }
    }
}
