import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Studio

// Edge Fill (Extra tab; user, 2026-10-14 -- it began as Merging's Fill Edges dialog,
// 2026-10-13; core/removal/edge_fill.py, stages/edgefill/controller.py). ROSE refills the
// strip a deep 3D shift leaves at a frame's edge.
//
//   left    Folders (merged clips, their splat masks) and the fill's settings: Steps,
//           Resolution, Match Grain
//   right   the merged folder's clips as a grid of stills: each the eye with the strip,
//           at the frame it's widest once its mask is measured (remembered beside the
//           clips), a red line where it ends and its width under it. A click ticks;
//           a right-click fills just that clip or plays its files. Select All, and a
//           slider for the stills' size.
//   bottom  Fill / Stop and the job's progress
//
// The grid looks when the page shows, when a folder changes, when a fill ends and on Refresh
// -- only while the page shows, and never during another stage's job (a look reads every mask
// and still; bug sweep 2026-10-14): then it waits, and looks when that job ends. Its measuring
// stops when the page goes away or another job starts.
Item {
    id: page
    property bool active: false
    property var prompt: null
    property var consoleRef: null

    readonly property var ef: EdgeFill
    readonly property var st: ef.settings
    readonly property bool idle: !ef.busy
    // the Inpainter (user, 2026-11-03): ROSE, or MiniMax-Remover -- Steps and Pre-fill are ROSE's only
    readonly property bool mmr: st.inpainter === "MiniMax-Remover"
    // Inpainting V2 (2026-11-22, core/removal/v2_env.py): its own steps and grey, so no Steps or Pre-fill either
    readonly property bool v2: st.inpainter === "Inpainting V2"
    // the Method (user, 2026-11-07): Fill, or a cover -- Black Bar / Zoom, no model, no fill settings
    readonly property bool covering: st.method === "Black Bar" || st.method === "Zoom"
    readonly property bool ready: covering || (v2 ? !!info.v2 : mmr ? !!info.minimax : !!info.rose)

    property var info: ({})
    property string phase: "none"          // none | scanning | waiting | error | list
    property string waitingFor: ""          // the stage whose job a look waits for
    // another stage's job running (Main's Theme.calm is up for any, Edge Fill's own included)
    readonly property bool otherJob: Theme.calm && !ef.busy
    property var picked: []                 // names of the clips to fill
    // the clip last clicked to tick (user, 2026-11-08: Create Sidecar for it alone, with others ticked);
    // ticked clips only -- else the one ticked last
    property string lastClicked: ""
    readonly property string sidecarOne: picked.indexOf(lastClicked) >= 0 ? lastClicked
                                         : (picked.length ? picked[picked.length - 1] : "")
    property var measured: ({})             // name -> EdgeFill.measured's map
    readonly property var clips: info.clips || []
    // Edge Fill's lists as copies, read once per change: an Array method (indexOf, every) called straight on a
    // Python list property reads the whole list again for every element it looks at -- per tile, N x N (the
    // same trap froze Upcoming Jobs through a long DVD batch, tester 2026-11-18)
    readonly property var filledNow: ef ? ef.filledNow : []
    readonly property var sidecarClips: ef ? ef.sidecarClips : []
    // Draw Fill Line's clips (user, 2026-12-03; EdgeLineWindow)
    readonly property var linedClips: ef ? ef.linedClips : []
    // the grid's clips (Edge Fill's own Resolve marks and Marked Only went 2026-12-05: a marker colour in the
    // chapter list lists just its clips, from every chapter -- marker_mode)
    readonly property var shownClips: clips

    readonly property int requiredWidth: 1000
    // the left column's own height, as the other stages ask (2026-11-15: a fixed 620 put the action bar
    // over Fill Settings once those had grown past it); the clip grid scrolls, so 620 stays the floor
    readonly property real requiredHeight: Math.max(620, left.y + left.implicitHeight + Theme.gap
                                                         + actionBar.implicitHeight + 12)
    readonly property real preferredHeight: requiredHeight
    readonly property int leftWidth: 330

    function help(k) { return page.ef.help[k] || "" }
    // the grid's scroll through a look again at the same folder (user, 2026-11-07: after every fill the
    // grid jumped to the top) -- a look hides the grid and empties it, so the place is put back once the
    // tiles are there again; another folder starts at the top
    property real keepY: -1
    property string keepFolder: ""
    function look() {
        if (!page.active || !page.idle) return
        if (page.phase === "list") { page.keepY = list.contentY; page.keepFolder = page.info.folder || "" }
        if (page.otherJob) { page.waitingFor = ef.otherStage(); page.phase = "waiting"; return }
        page.phase = "scanning"
        page.ef.scan()
    }
    function toggle(name, on) {
        const p = picked.filter(n => n !== name)
        if (on) { p.push(name); lastClicked = name }
        picked = p
    }
    function fill(only) {
        const names = only ? [only] : shownClips.map(c => c.name).filter(n => picked.indexOf(n) >= 0)   // in the grid's order
        if (names.length) page.ef.fill(names)
    }

    // the grid looks when the page shows (the project's chapters read again, as the stages do);
    // its measuring stops when it goes
    onActiveChanged: if (active) { ef.refreshChapters(); look() } else ef.stopLooking()
    // another stage's job: the measuring stops, and the grid looks again once it ends
    onOtherJobChanged: {
        if (otherJob) { ef.stopLooking(); waitingFor = ef.otherStage(); if (phase === "scanning") phase = "waiting" }
        else if (active) look()
    }
    // a fill ended (here or from Merging's Upcoming Jobs): the grid shows the filled clips as filled
    readonly property bool fillBusy: ef.busy
    // a tick later: look() starts a scan, whose stateChanged re-read ef.busy inside this very
    // change ("Binding loop detected for property fillBusy")
    onFillBusyChanged: if (!fillBusy && active) Qt.callLater(look)
    // a folder typed or picked: look again, once the typing stops
    Timer { id: relook; interval: 700; onTriggered: page.look() }
    Connections {
        target: page.st
        function onValueChanged(key, value) {
            if (page.active && (key === "merged_folder" || key === "mask_folder")) relook.restart()
        }
    }
    // ...and when they change from Python -- a chapter picked, Merging's button, a project switch
    // (the map's valueChanged only comes for QML's own writes; user, 2026-10-14)
    Connections {
        target: page.ef
        function onFoldersChanged() { if (page.active) relook.restart() }
    }
    Connections {
        target: page.ef
        function onScanned(result) {
            if (result.waiting) { page.waitingFor = result.waiting; page.phase = "waiting"; return }
            const before = page.info.folder
            page.info = result
            list.restoreY = !result.error && page.keepY > 0 && page.keepFolder === (result.folder || "") ? page.keepY : -1
            page.keepY = -1
            page.phase = result.error ? "error" : "list"
            list.restoreScroll()
            // a new folder: its ready clips ticked; the same one again: the ticks kept (filled ones dropped)
            const ready = (result.clips || []).filter(c => c.state === "ready").map(c => c.name)
            page.picked = before === result.folder ? page.picked.filter(n => ready.indexOf(n) >= 0) : ready
            if (before !== result.folder) page.measured = ({})
        }
        function onMeasured(m) {
            const all = Object.assign({}, page.measured)
            all[m.name] = m
            page.measured = all
            if (m.px === 0) page.toggle(m.name, false)       // no strip: nothing to fill
        }
        function onMessage(kind, title, text) {
            page.prompt.ask({ title: title, message: text, buttons: [{ text: "OK", code: 1, kind: "filled" }] })
        }
        function onToast(kind, title, message) { Theme.toast(kind, title, message) }
    }

    FolderPicker {
        id: mergedDlg
        title: "Select the folder of merged clips"
        currentFolder: Shell.pathToUrl(page.st.merged_folder || "")
        onAccepted: page.st.merged_folder = Shell.urlToPath(selectedFolder).replace(/\\/g, "/")
    }
    FolderPicker {
        id: depthDlg
        title: "Select the folder of depth maps"
        currentFolder: Shell.pathToUrl(page.st.depth_folder || "")
        onAccepted: page.st.depth_folder = Shell.urlToPath(selectedFolder).replace(/\\/g, "/")
    }
    FolderPicker {
        id: maskDlg
        title: "Select the folder of splat masks"
        currentFolder: Shell.pathToUrl(page.st.mask_folder || "")
        onAccepted: page.st.mask_folder = Shell.urlToPath(selectedFolder).replace(/\\/g, "/")
    }

    // ---- left: folders and settings ----------------------------------------------------------
    ColumnLayout {
        id: left
        objectName: "edgeFillLeft"
        x: 18
        y: 6
        width: page.leftWidth
        spacing: Theme.gap
        // idle-only per section, not on the whole column: Open Console stays live during a fill

        Section {
            sunk: true                          // the folders: sunk in, the fields raised (user, 2026-12-04)
            id: foldersSection
            title: "Folders"
            enabled: page.idle
            // a chapter of the project: its merged clips and their splats (user, 2026-10-14)
            headerRight: [
                ChapterPicker {
                    objectName: "edgeFillChapter"
                    visible: page.ef.hasProject || Shell.markers.any
                    dc: page.ef
                    Layout.maximumWidth: 190
                }
            ]
            // as many boxes a row as fit at a readable width, else one under another (user, 2026-12-04: "our new
            // folder section messes with edge fills page" -- three in this 330 px column were cut to round blobs)
            GridLayout {
                objectName: "edgeFillPathBoxes"
                Layout.fillWidth: true
                readonly property int boxMin: 210
                columns: Math.max(1, Math.min(3, Math.floor((width + columnSpacing) / (boxMin + columnSpacing))))
                columnSpacing: 10
                rowSpacing: 8
                PathBox {
                    owner: page.ef
                    objectName: "edgeFillMerged"
                    slim: true
                    key: "merged_folder"; label: "Merged Folder"
                    path: page.st.merged_folder || ""
                    help: page.help("merged_folder")
                    onPicked: (p) => page.st.merged_folder = p
                    onBrowse: mergedDlg.open()
                }
                PathBox {
                    owner: page.ef
                    objectName: "edgeFillMasks"
                    slim: true
                    key: "mask_folder"; label: "Mask Folder"
                    path: page.st.mask_folder || ""
                    help: page.help("mask_folder")
                    onPicked: (p) => page.st.mask_folder = p
                    onBrowse: maskDlg.open()
                }
                // Depth Aware's depth maps (user, 2026-11-07): empty, Splatting's Input Depth Maps
                PathBox {
                    owner: page.ef
                    objectName: "edgeFillDepth"
                    slim: true
                    key: "depth_folder"; label: "Depth Maps Folder"
                    path: page.st.depth_folder || ""
                    help: page.help("depth_folder")
                    onPicked: (p) => page.st.depth_folder = p
                    onBrowse: depthDlg.open()
                }
            }
        }

        Section {
            title: "Fill Settings"
            enabled: page.idle
            FieldRow {
                label: "Method"; labelWidth: 110
                help: page.help("method")
                Dropdown {
                    objectName: "fillEdgesMethod"
                    store: page.st; key: "method"
                    model: page.ef.methods
                    boxWidth: 190
                }
            }
            // Zoom's way (user, 2026-11-16): keep the shape, or grow to fit a 16:9 screen
            FieldRow {
                visible: page.st.method === "Zoom"
                label: "Zoom"; labelWidth: 110
                help: page.help("zoom_mode")
                Dropdown {
                    objectName: "fillEdgesZoomMode"
                    store: page.st; key: "zoom_mode"
                    model: page.ef.zoomModes
                    boxWidth: 190
                }
            }
            FieldRow {
                visible: !page.covering
                label: "Inpainter"; labelWidth: 110
                help: page.help("inpainter")
                Dropdown {
                    objectName: "fillEdgesInpainter"
                    store: page.st; key: "inpainter"
                    model: page.ef.inpainters
                    boxWidth: 190
                }
            }
            CheckField {
                objectName: "fillEdgesBothEdges"
                store: page.st
                key: "both_edges"
                text: "Right Edge Too"
                help: page.help("both_edges")
            }
            // user, 2026-11-07: what is nearer than the background beside the strip is left alone
            CheckField {
                visible: !page.covering
                objectName: "fillEdgesDepthAware"
                store: page.st
                key: "depth_aware"
                text: "Depth Aware"
                help: page.help("depth_aware")
            }
            // Edge Blur (user, 2026-11-20): the near mask's outline softened -- a subject crossing the strip
            // was cut out harsh, and not always exactly
            SliderRow {
                visible: !page.covering && !!page.st.depth_aware
                objectName: "fillEdgesDepthSoften"
                store: page.st; key: "depth_soften"
                label: "Edge Blur:"; labelWidth: 110
                from: 0; to: 12; step: 1; decimals: 0; defaultValue: 4
                help: page.help("depth_soften")
            }
            // user, 2026-11-02: the real picture from other frames first, ROSE for the rest
            CheckField {
                visible: !page.covering
                objectName: "fillEdgesCopyFrames"
                store: page.st
                key: "copy_frames"
                text: "Copy From Other Frames"
                help: page.help("copy_frames")
            }
            // what copies from other frames: AllTracker or SEA-RAFT (user, 2026-11-07)
            FieldRow {
                visible: !page.covering && !!page.st.copy_frames
                label: "Copy With"; labelWidth: 110
                help: page.help("copy_with")
                Dropdown {
                    objectName: "fillEdgesCopyWith"
                    store: page.st; key: "copy_with"
                    model: page.ef.copiers
                    boxWidth: 190
                }
            }
            // MiniMax-Remover's own Steps, 6 or 12 (user, 2026-11-03)
            FieldRow {
                visible: page.mmr && !page.covering
                label: "Steps"; labelWidth: 110
                help: page.help("mmr_steps")
                Dropdown {
                    objectName: "fillEdgesMmrSteps"
                    store: page.st; key: "mmr_steps"
                    model: page.ef.mmrSteps
                    boxWidth: 80
                }
            }
            // LightVAE Lite for MiniMax-Remover's decode (user, 2026-12-04): Pro whenever it's in the models
            // folder, this box takes the faster, softer Lite
            CheckField {
                visible: page.mmr && !page.covering
                objectName: "fillEdgesMmrLightLite"
                store: page.st
                key: "mmr_light_lite"
                text: "LightVAE Lite"
                help: page.help("mmr_light_lite")
            }
            // Inpainting V2's own Steps, typed 1-6, 4 by default (user, 2026-11-24)
            FieldRow {
                visible: page.v2 && !page.covering
                label: "Steps"; labelWidth: 110
                help: page.help("v2_steps")
                TextBox { objectName: "fillEdgesV2Steps"; store: page.st; owner: page.ef; key: "v2_steps"; boxWidth: 80 }
            }
            FieldRow {
                visible: !page.mmr && !page.v2 && !page.covering
                label: "Steps"; labelWidth: 110
                help: page.help("steps")
                TextBox { objectName: "fillEdgesSteps"; store: page.st; owner: page.ef; key: "steps"; boxWidth: 80 }
            }
            FieldRow {
                visible: !page.covering
                label: "Resolution"; labelWidth: 110
                help: page.help("size")
                Dropdown {
                    objectName: "fillEdgesSize"
                    store: page.st; key: "size"
                    model: page.ef.sizes
                    boxWidth: 190
                    shortens: true
                }
            }
            FieldRow {
                visible: !page.mmr && !page.v2 && !page.covering
                label: "Pre-fill"; labelWidth: 110
                help: page.help("prefill")
                Dropdown {
                    objectName: "fillEdgesPrefill"
                    store: page.st; key: "prefill"
                    model: page.ef.prefills
                    boxWidth: 190
                }
            }
            CheckField {
                visible: !page.covering
                objectName: "fillEdgesGrain"
                store: page.st
                key: "grain"
                text: "Match Grain"
                help: page.help("grain")
            }
            CheckField {
                visible: !page.covering
                objectName: "fillEdgesDetail"
                store: page.st
                key: "detail"
                text: "Match Detail"
                help: page.help("detail")
            }
        }

        Text {
            objectName: "fillEdgesNoRose"
            visible: page.phase === "list" && !page.ready
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.danger
            font.family: Theme.bodyFont; font.pixelSize: Theme.bodySize
            text: Tr.t(page.v2 ? "Inpainting V2's models aren't downloaded yet: download them on the Inpainting V2 page."
                 : page.mmr ? "MiniMax-Remover isn't downloaded yet: Settings > Studio > Models > MiniMax-Remover."
                           : "ROSE isn't set up yet: Depth Map Editor > Erase > Set Up ROSE first.")
        }
    }

    // ---- right: the clips --------------------------------------------------------------------
    Section {
        id: clipsSection
        objectName: "edgeFillClips"
        title: "Clips"
        x: left.x + left.width + Theme.gap
        y: left.y
        width: page.width - x - 18
        height: actionBar.y - Theme.gap - y
        Layout.fillWidth: false

        headerRight: [
            AccentButton {
                objectName: "edgeFillRefresh"
                text: "Refresh"; kind: "ghost"
                enabled: page.idle && page.phase !== "scanning"
                onClicked: page.look()
                HoverTip { tip: "Look through the folders again." }
            }
        ]

        // Select All / Deselect All, then the stills' size (kept between looks)
        RowLayout {
            id: toolbar
            visible: page.phase === "list"
            Layout.fillWidth: true
            // never wider than the section (user, 2026-10-14: at 150% the row's full width pushed the grid past the
            // section's edge): the slider narrows first, then "Thumbnails" goes; the counts are never cut (user, 2026-12-28)
            Layout.maximumWidth: clipsSection.width - 28
            Layout.minimumWidth: 0
            spacing: 8
            AccentButton {
                id: selectAll
                objectName: "fillEdgesSelectAll"
                // every clip that can be filled and has a strip (one measured at 0 px has nothing to fill)
                readonly property var pickable: page.shownClips.filter(c => c.state !== "no"
                    && !(page.measured[c.name] && page.measured[c.name].px === 0)).map(c => c.name)
                readonly property bool all: pickable.length > 0 && pickable.every(n => page.picked.indexOf(n) >= 0)
                text: all ? "Deselect All" : "Select All"
                kind: "outline"
                enabled: pickable.length > 0 && page.idle
                onClicked: page.picked = all ? [] : pickable.slice()
                HoverTip { tip: "Tick every clip with a strip to fill (clips already filled too), or untick them all." }
            }
            Text {
                id: pickedCount
                objectName: "edgeFillPickedCount"
                text: Tr.t(page.picked.length + " of " + page.shownClips.length + " ticked")
                color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize
                elide: Text.ElideRight
                Layout.minimumWidth: Math.ceil(implicitWidth)
                Layout.preferredWidth: implicitWidth
                Layout.fillWidth: true
                Layout.maximumWidth: implicitWidth
            }
            Item { Layout.fillWidth: true; Layout.minimumWidth: 0 }
            Text {
                id: thumbWord
                objectName: "fillEdgesThumbWord"
                visible: toolbar.width >= selectAll.implicitWidth + pickedCount.implicitWidth + implicitWidth + smaller.implicitWidth
                                          + tileSize.Layout.minimumWidth + bigger.implicitWidth + perRow.implicitWidth + 7 * toolbar.spacing
                text: Tr.t("Thumbnails")
                color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize
                elide: Text.ElideRight
                Layout.minimumWidth: Math.ceil(implicitWidth)
                Layout.preferredWidth: implicitWidth
                Layout.fillWidth: true
                Layout.maximumWidth: implicitWidth
            }
            AccentButton {
                id: smaller
                objectName: "fillEdgesSmaller"
                text: "−"; kind: "ghost"
                enabled: tileSize.value > tileSize.from
                onClicked: tileSize.set(tileSize.value - tileSize.stepSize)
                HoverTip { tip: "Smaller thumbnails: more to a row." }
            }
            Slider {
                id: tileSize
                objectName: "fillEdgesTileSize"
                Layout.preferredWidth: 160
                Layout.minimumWidth: 60
                Layout.fillWidth: true
                Layout.maximumWidth: 160
                from: 120; to: 420; stepSize: 20
                snapMode: Slider.SnapAlways
                focusPolicy: Qt.NoFocus
                value: page.st ? (page.st["tile"] || 200) : 200
                function set(v) {
                    v = Math.max(from, Math.min(to, v))   // the setting moves the slider (its binding)
                    if (page.st) page.st["tile"] = v
                }
                onMoved: set(value)
                background: Rectangle {
                    x: tileSize.leftPadding
                    y: tileSize.topPadding + tileSize.availableHeight / 2 - 2
                    width: tileSize.availableWidth
                    height: 4
                    radius: 2
                    color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.15)
                    Rectangle { width: tileSize.visualPosition * parent.width; height: 4; radius: 2; color: Theme.accent }
                }
                handle: Rectangle {
                    x: tileSize.leftPadding + tileSize.visualPosition * (tileSize.availableWidth - width)
                    y: tileSize.topPadding + tileSize.availableHeight / 2 - height / 2
                    width: 10; height: 20; radius: 4
                    color: Theme.field
                    border.width: 2
                    border.color: Theme.accent
                }
                HoverTip { tip: "How big the thumbnails are: drag right for bigger, fewer to a row." }
            }
            AccentButton {
                id: bigger
                objectName: "fillEdgesBigger"
                text: "+"; kind: "ghost"
                enabled: tileSize.value < tileSize.to
                onClicked: tileSize.set(tileSize.value + tileSize.stepSize)
                HoverTip { tip: "Bigger thumbnails: fewer to a row." }
            }
            Text {
                id: perRow
                objectName: "fillEdgesPerRow"
                text: Tr.t(grid.cols + " to a row")
                color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize
                elide: Text.ElideRight
                Layout.minimumWidth: Math.ceil(implicitWidth)
                Layout.preferredWidth: implicitWidth
                Layout.fillWidth: true
                Layout.maximumWidth: implicitWidth
            }
        }

        // what it can and can't rebuild (user, 2026-10-18): over the grid, where there's width for it
        Text {
            id: suits
            objectName: "fillEdgesSuits"
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize
            text: Tr.t("Best on simple backgrounds with little movement: walls, sky and plain objects (a house, a bench, "
                  + "a cabinet) carry on well. It can't rebuild fine detail -- faces or text in the strip stay rough.")
        }

        // looking / can't
        RowLayout {
            visible: page.phase === "scanning"
            spacing: 12
            Spinner { running: page.active && page.phase === "scanning"; Layout.preferredWidth: 22; Layout.preferredHeight: 22 }
            Text { text: Tr.t("Looking through the merged folder for clips and their splat masks...")
                   color: Theme.fgIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.bodyFont; font.pixelSize: Theme.bodySize }
        }
        Text {
            objectName: "edgeFillWaiting"
            visible: page.phase === "waiting" || (page.phase === "list" && page.otherJob)
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont; font.pixelSize: Theme.bodySize
            text: Tr.t((page.waitingFor ? page.waitingFor + "'s" : "Another stage's") + " job is running: the clips are "
                  + "looked at (their masks read, their stills made) once it ends, so it isn't slowed.")
        }
        Text {
            objectName: "edgeFillError"
            visible: page.phase === "error" || page.phase === "none"
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont; font.pixelSize: Theme.bodySize
            text: Tr.t(page.phase === "error" ? (page.info.error || "")
                  : "Pick the folder of merged clips and the folder of their splat masks, on the left.")
        }

        Flickable {
            id: list
            objectName: "fillEdgesList"
            visible: page.phase === "list"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.max(160, clipsSection.height - 2 * Theme.sectionPad - 46 - toolbar.height - 8
                                                - suits.height - 8)
            contentHeight: grid.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: SlimScrollBar {}
            // where a look at the same folder left the grid (page.keepY), put back as the tiles come in
            property real restoreY: -1
            function restoreScroll() {
                if (restoreY < 0 || !visible) return
                const most = Math.max(0, contentHeight - height)
                contentY = Math.min(restoreY, most)
                if (most >= restoreY) restoreY = -1          // all the way there: done
            }
            onContentHeightChanged: restoreScroll()
            onVisibleChanged: restoreScroll()
            // the user scrolls first: theirs wins
            onMovementStarted: restoreY = -1
            Flow {
                id: grid
                objectName: "fillEdgesGrid"
                width: Math.min(list.width, clipsSection.width - 28) - 10
                spacing: 10
                // as many tiles of the slider's size as fit, stretched to fill the row
                readonly property int cols: Math.max(1, Math.floor((width + spacing) / (tileSize.value + spacing)))
                readonly property real tileW: (width - spacing * (cols - 1)) / cols
                Repeater {
                    model: page.phase === "list" ? page.shownClips : []
                    delegate: Rectangle {
                        id: tile
                        objectName: "fillEdgesTile"
                        required property var modelData
                        readonly property bool can: modelData.state !== "no"
                        readonly property bool ticked: page.picked.indexOf(modelData.name) >= 0
                        // filled (its record says so), or by this run before the grid looks again: a light
                        // green, as the clip lists show a finished row (user, 2026-10-18)
                        readonly property bool finished: modelData.state === "done"
                                                         || page.filledNow.indexOf(modelData.name) >= 0
                        readonly property var m: page.measured[modelData.name] || null
                        // the eye with the strip, at its widest frame once measured
                        readonly property string thumb: m && m.thumb ? m.thumb : (modelData.thumb || "")
                        readonly property string original: m && m.thumb ? (m.original || "") : (modelData.original || "")
                        readonly property string part: m && m.thumb ? m.part : (modelData.part || "whole")
                        readonly property int frame: m && m.thumb ? m.frame : -1
                        // the file's version: a filled clip's still is asked for again (Qt caches by URL)
                        readonly property string ver: String(m && m.thumb ? (m.ver || "0") : (modelData.ver || "0"))
                        width: grid.tileW
                        height: col.implicitHeight + 12
                        radius: 8
                        // stronger than the lists' 0.16 (user, 2026-11-07: too dim to tell from the rest --
                        // the still covers most of the tile, so only its edge and label carry the green),
                        // and a green edge unless the tick's accent edge is on
                        color: finished ? Theme.alpha(Theme.success, tileHover.hovered ? 0.48 : 0.40)
                             : Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), tileHover.hovered && can ? 0.09 : 0.05)
                        border.width: ticked || finished ? 2 : 1
                        border.color: ticked ? Theme.accent : finished ? Theme.alpha(Theme.success, 0.85)
                                    : Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.08)
                        opacity: can ? 1 : Theme.dim(0.55)

                        ColumnLayout {
                            id: col
                            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                            anchors.margins: 6
                            spacing: 4
                            Rectangle {
                                Layout.fillWidth: true
                                Layout.preferredHeight: width * 0.54
                                radius: 4
                                color: "#000000"
                                clip: true
                                Image {
                                    id: still
                                    objectName: "fillEdgesThumb"
                                    anchors.fill: parent
                                    asynchronous: true       // Qt's loader thread, never the UI thread
                                    fillMode: Image.PreserveAspectFit
                                    sourceSize.height: 324
                                    source: tile.thumb ? "image://edgethumb/" + tile.frame + "/" + tile.part + "/"
                                                         + tile.ver + "/" + encodeURIComponent(tile.thumb) : ""
                                    opacity: status === Image.Ready ? 1 : 0
                                }
                                // where the strip ends: a thin line over the still
                                Canvas {
                                    id: tileLine
                                    objectName: "fillEdgesDrawnLine"
                                    anchors.fill: parent
                                    readonly property var line: page.linedClips.indexOf(tile.modelData.name) >= 0
                                                                ? page.ef.lineOf(tile.modelData.name) : null
                                    visible: !!line && still.status === Image.Ready
                                    onLineChanged: requestPaint()
                                    onVisibleChanged: requestPaint()
                                    onWidthChanged: requestPaint()
                                    onPaint: {
                                        const c = getContext("2d")
                                        c.reset()
                                        if (!line || !line.points || still.status !== Image.Ready) return
                                        const ox = (still.width - still.paintedWidth) / 2, oy = (still.height - still.paintedHeight) / 2
                                        const s = line.points.map(p => Qt.point(ox + p[0] * still.paintedWidth, oy + p[1] * still.paintedHeight))
                                        c.strokeStyle = "#39e07a"
                                        c.lineWidth = 1.5
                                        c.beginPath()
                                        c.moveTo(s[0].x, oy)
                                        for (let i = 0; i < s.length; i++) c.lineTo(s[i].x, s[i].y)
                                        c.lineTo(s[s.length - 1].x, oy + still.paintedHeight)
                                        c.stroke()
                                    }
                                }
                                Rectangle {
                                    objectName: "fillEdgesStripLine"
                                    visible: !!tile.m && tile.m.px > 0 && still.status === Image.Ready && !tileLine.visible
                                    readonly property real px: visible ? Math.max(1, tile.m.px / Math.max(1, tile.m.eyeWidth) * still.paintedWidth) : 0
                                    readonly property real x0: (still.width - still.paintedWidth) / 2
                                    x: tile.m && tile.m.edge === "right" ? x0 + still.paintedWidth - px : x0 + px
                                    y: (still.height - still.paintedHeight) / 2
                                    width: 1
                                    height: still.paintedHeight
                                    color: Theme.danger
                                    opacity: 0.85
                                }
                                AnimCheck {
                                    objectName: "fillEdgesPick"
                                    anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 4
                                    enabled: tile.can && page.idle
                                    visible: tile.can
                                    checked: tile.ticked
                                    onToggled: page.toggle(tile.modelData.name, checked)
                                }
                                // the merged right eye in the PC's default player (user, 2026-11-08) -- the
                                // scan's still is always the right eye's file (the SBS whole, when it's one)
                                AbstractButton {
                                    id: playRight
                                    objectName: "fillEdgesPlayRight"
                                    readonly property string path: tile.modelData.thumb || ""
                                    visible: path.length > 0
                                    anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 4
                                    width: 26; height: 26
                                    hoverEnabled: true
                                    background: Rectangle {
                                        radius: width / 2
                                        color: Theme.alpha(Theme.bg, playRight.pressed ? 0.95 : playRight.hovered ? 0.9 : 0.72)
                                        border.width: 1
                                        border.color: playRight.hovered ? Theme.accent : Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.25)
                                    }
                                    contentItem: Item {
                                        Icon {
                                            anchors.centerIn: parent
                                            anchors.horizontalCenterOffset: 1
                                            glyph: Theme.icon.play
                                            size: 12
                                            color: playRight.hovered ? Theme.accent : Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                                        }
                                    }
                                    onClicked: {
                                        const why = Shell.openFile(path)
                                        if (why) Theme.toast("warning", "Couldn't open it", why)
                                    }
                                    HoverTip { tip: "Play the merged right eye in your default player\n" + playRight.path.replace(/\//g, "\\") }
                                }
                                // Fill Just This Clip, a click away (user, 2026-11-08): a brush, not another play,
                                AbstractButton {
                                    id: fillThis
                                    objectName: "fillEdgesFillThis"
                                    visible: tile.can
                                    // never disabled: a disabled button lets the click through to tick the tile
                                    readonly property bool can: page.ready && page.idle
                                    // bottom left (user, 2026-11-08), under the play button's corner
                                    anchors.left: parent.left; anchors.bottom: parent.bottom
                                    anchors.margins: 4
                                    width: 26; height: 26
                                    hoverEnabled: true
                                    opacity: can ? 1 : Theme.dim(0.45)
                                    background: Rectangle {
                                        radius: width / 2
                                        color: Theme.alpha(Theme.bg, fillThis.pressed ? 0.95 : fillThis.hovered ? 0.9 : 0.72)
                                        border.width: 1
                                        border.color: fillThis.hovered && fillThis.can ? Theme.accent : Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.25)
                                    }
                                    contentItem: Item {
                                        Icon {
                                            anchors.centerIn: parent
                                            glyph: Theme.icon.brush
                                            size: 12
                                            color: fillThis.hovered && fillThis.can ? Theme.accent : Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                                        }
                                    }
                                    onClicked: if (can) page.fill(tile.modelData.name)
                                    HoverTip { tip: !page.idle ? "Fill just this clip -- once the job running now ends"
                                                    : !page.ready ? "Fill just this clip -- its Inpainter isn't installed yet"
                                                    : "Fill just this clip now, the ticks left as they are" }
                                }
                                // a sidecar: filled with its own settings (user, 2026-11-07)
                                Rectangle {
                                    objectName: "fillEdgesSidecarChip"
                                    visible: page.sidecarClips.indexOf(tile.modelData.name) >= 0
                                    anchors.left: playRight.visible ? playRight.right : parent.left
                                    anchors.top: parent.top
                                    anchors.margins: 6; anchors.topMargin: 7
                                    width: chipText.implicitWidth + 14; height: chipText.implicitHeight + 6
                                    radius: height / 2
                                    color: Theme.alpha(Theme.bg, 0.8)
                                    border.width: 1; border.color: Theme.accent
                                    Text {
                                        id: chipText
                                        anchors.centerIn: parent
                                        text: Tr.t("Sidecar")
                                        color: Theme.accent
                                        font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize; font.weight: Font.DemiBold
                                    }
                                    HoverTip { tip: "This clip has a sidecar: it is filled with the settings saved in it, not the page's. Right-click to load, update or remove it." }
                                }
                            }
                            Text {
                                text: Tr.t(tile.modelData.name)
                                color: tile.can ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                                font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize + 1; font.weight: Font.DemiBold
                                elide: Text.ElideMiddle
                                Layout.fillWidth: true
                            }
                            // on a marker colour: the chapter it is read from and filled in (2026-12-05)
                            Text {
                                objectName: "fillEdgesChapter"
                                visible: !!tile.modelData.chapter
                                text: Tr.t(tile.modelData.chapter || "")
                                color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                                font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                objectName: "fillEdgesStrip"
                                text: Tr.t((() => {
                                    const md = tile.modelData, m = tile.m
                                    if (md.state === "no") return md.note
                                    const pre = md.state === "done" ? "Filled  ·  " : ""
                                    if (!m) return pre + (page.otherJob ? "Waiting to measure the strip" : "Measuring the strip...")
                                    // its frame count from the file's header (user, 2026-11-21)
                                    // (\u00a0: a line too long for its tile goes on below between its parts, never inside one)
                                    const frames = m.frames > 0 ? "  ·  " + m.frames + "\u00a0frames" : ""
                                    if (m.px < 0) return pre + "Couldn't measure the strip" + frames
                                    if (m.px === 0) return pre + "No strip" + frames
                                    return pre + m.px + "\u00a0px\u00a0strip  ·  " + (m.eye || (tile.part === "left" ? "L" : "R"))
                                           + "\u00a0eye,\u00a0" + m.edge + "\u00a0edge" + frames
                                })())
                                // the end was cut off on small tiles (user, 2026-12-24)
                                wrapMode: Text.WordWrap
                                maximumLineCount: 2
                                color: tile.m && tile.m.px > 0 && tile.modelData.state === "ready" ? Theme.danger : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                                font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                        HoverHandler { id: tileHover; cursorShape: tile.can ? Qt.PointingHandCursor : Qt.ArrowCursor }
                        TapHandler {
                            enabled: tile.can && page.idle
                            onTapped: page.toggle(tile.modelData.name, !tile.ticked)
                        }
                        TapHandler {
                            objectName: "fillEdgesTileMenuArea"
                            acceptedButtons: Qt.RightButton
                            onTapped: {
                                tileMenu.name = tile.modelData.name
                                tileMenu.can = tile.can
                                tileMenu.lineSrc = {
                                    name: tile.modelData.name, thumb: tile.thumb, part: tile.part, ver: tile.ver,
                                    frame: tile.frame, frames: (tile.m && tile.m.frames) || tile.modelData.frames || 1,
                                    eye: (tile.m && tile.m.eye) ? tile.m.eye : (tile.part === "left" ? "L" : "R"),
                                    stripFrac: tile.m && tile.m.px > 0 ? tile.m.px / Math.max(1, tile.m.eyeWidth) : 0,
                                    stripEdge: tile.m && tile.m.edge ? tile.m.edge : ""
                                }
                                // the eye with the bar, to play (user, 2026-10-14: see the whole clip, bar
                                // and all) -- only it (user, 2026-11-03: "play right eye blend", the left
                                // eye is just the source)
                                const folder = tile.modelData.folder || page.info.folder || ""
                                const shown = tile.thumb
                                const leftEye = (tile.m && tile.m.eye) ? tile.m.eye === "L" : tile.part === "left"
                                tileMenu.plays = (shown ? [{ path: shown, text: leftEye ? "Play Left Eye Blend" : "Play Right Eye Blend" }] : [])
                                        // a filled clip's unfilled original, kept beside it (user, 2026-11-07)
                                        .concat(tile.original ? [{ path: tile.original, text: leftEye ? "Play Original Left Eye" : "Play Original Right Eye" }] : [])
                                // the merged clip and its hi-res splat, selected in Explorer (user, 2026-10-18)
                                const merged = shown || (tile.modelData.files.length ? folder + "/" + tile.modelData.files[0] : "")
                                tileMenu.explores = (merged ? [{ path: merged, text: "Open Merged Clip in Explorer" }] : [])
                                        .concat(tile.modelData.mask ? [{ path: tile.modelData.mask, text: "Open Hi-Res Splat in Explorer" }] : [])
                                tileMenu.popup()
                            }
                        }
                        HoverTip {
                            objectName: "fillEdgesTileTip"
                            // not over a corner button: the button's own tip shows alone (user, 2026-11-08)
                            tip: playRight.hovered || fillThis.hovered ? ""
                                 : tile.modelData.name + "\n" + tile.modelData.files.join("\n")
                                 + (tile.can ? "\nClick to tick or untick. Right-click to fill just this clip, play it or open it in Explorer."
                                             : "\nRight-click to play it or open it in Explorer.")
                        }
                    }
                }
            }
        }
    }
    EdgeLineWindow { id: lineWin; objectName: "edgeLineWin"; ef: page.ef }
    StudioMenu {
        id: tileMenu
        objectName: "fillEdgesTileMenu"
        property string name: ""
        property bool can: false
        property var lineSrc: ({})
        property var plays: []
        property var explores: []
        MenuItem {
            objectName: "fillEdgesJustThis"
            text: "Fill Just This Clip"
            enabled: tileMenu.can && page.ready && page.idle
            onTriggered: page.fill(tileMenu.name)
        }
        // Draw Fill Line (user, 2026-12-03): where the fill reaches to, drawn by hand (EdgeLineWindow)
        MenuItem {
            objectName: "fillEdgesDrawLine"
            readonly property bool has: page.linedClips.indexOf(tileMenu.name) >= 0
            text: has ? "Edit Fill Line..." : "Draw Fill Line..."
            enabled: page.idle && !!tileMenu.lineSrc.thumb
            onTriggered: lineWin.openFor(tileMenu.lineSrc)
            property string tip: "Draw the line the fill reaches to from the frame's edge, in place of the splat mask's strip. A clip with a line needs no splat."
        }
        MenuItem {
            objectName: "fillEdgesRemoveLine"
            text: "Remove Fill Line"
            visible: page.linedClips.indexOf(tileMenu.name) >= 0
            height: visible ? implicitHeight : 0
            enabled: page.idle
            onTriggered: page.ef.clearLine(tileMenu.name)
        }
        // its sidecar (user, 2026-11-07: "like splatting ... a create/update sidecar button")
        MenuItem {
            objectName: "fillEdgesSaveSidecar"
            readonly property bool has: page.sidecarClips.indexOf(tileMenu.name) >= 0
            text: has ? "Update Sidecar" : "Create Sidecar"
            enabled: page.idle
            onTriggered: page.ef.saveSidecar([tileMenu.name])
            property string tip: "Saves the Fill Settings shown now as this clip's sidecar: it is filled with them, every clip without one with the page's."
        }
        MenuItem {
            objectName: "fillEdgesLoadSidecar"
            text: "Load Sidecar Settings"
            enabled: page.idle && page.sidecarClips.indexOf(tileMenu.name) >= 0
            onTriggered: page.ef.loadSidecar(tileMenu.name)
            property string tip: "Puts this clip's sidecar settings on the page, to look at or change and save again."
        }
        MenuItem {
            objectName: "fillEdgesRemoveSidecar"
            text: "Remove Sidecar"
            enabled: page.idle && page.sidecarClips.indexOf(tileMenu.name) >= 0
            onTriggered: page.ef.removeSidecar(tileMenu.name)
        }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        // in the default player, as Upcoming Jobs' "Play ..."
        Instantiator {
            model: tileMenu.plays
            delegate: MenuItem {
                required property var modelData
                objectName: "fillEdgesPlay"
                text: modelData.text
                onTriggered: {
                    const why = Shell.openFile(modelData.path)
                    if (why) Theme.toast("warning", "Couldn't open it", why)
                }
                HoverTip { tip: modelData.path.replace(/\//g, "\\") }
            }
            onObjectAdded: (i, item) => tileMenu.insertItem(7 + i, item)
            onObjectRemoved: (i, item) => tileMenu.removeItem(item)
        }
        MenuSeparator {
            contentItem: Rectangle { implicitHeight: tileMenu.explores.length ? 1 : 0; color: Theme.border }
            padding: tileMenu.explores.length ? 6 : 0
        }
        // last in the menu: appended after the separator above
        Instantiator {
            model: tileMenu.explores
            delegate: MenuItem {
                required property var modelData
                objectName: "fillEdgesExplore"
                text: modelData.text
                onTriggered: {
                    const why = Shell.revealFile(modelData.path)
                    if (why) Theme.toast("warning", "Couldn't open Explorer", why)
                }
                HoverTip { tip: modelData.path.replace(/\//g, "\\") }
            }
            onObjectAdded: (i, item) => tileMenu.addItem(item)
            onObjectRemoved: (i, item) => tileMenu.removeItem(item)
        }
    }

    // ---- bottom: Fill / Stop and the job ------------------------------------------------------
    ActionBar {
        id: actionBar
        objectName: "actionBar"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 12
        title: "Fill"
        consoleRef: page.consoleRef     // Open Console in the slab's corner (user, 2026-12-05)
        busy: page.ef.busy
        done: Math.round(page.ef.progress * 100)
        total: 100
        status: page.ef.busy && page.ef.clipCount ? page.ef.clipCount + "  ·  " + page.ef.status : page.ef.status

        AccentButton {
            objectName: "fillEdgesGo"
            text: page.picked.length === 1 ? "Fill 1 Clip" : "Fill " + page.picked.length + " Clips"
            iconGlyph: Theme.icon.play
            enabled: page.idle && !page.otherJob && page.phase === "list" && page.picked.length > 0 && page.ready
            onClicked: page.fill("")
            HoverTip { tip: page.covering ? page.help("method") : page.help("fill") }
        }
        // the Fill Settings shown, as a clip's sidecar (user, 2026-11-07: "like splatting") -- with several
        // ticked, the one last clicked first (user, 2026-11-08), every ticked clip's beside it
        AccentButton {
            objectName: "fillEdgesSidecarButton"
            readonly property bool update: page.sidecarOne.length > 0 && page.sidecarClips.indexOf(page.sidecarOne) >= 0
            text: (update ? "Update " : "Create ") + "Sidecar"
            kind: page.picked.length > 1 ? "tonal" : "outline"
            enabled: page.idle && page.sidecarOne.length > 0
            onClicked: page.ef.saveSidecar([page.sidecarOne])
            HoverTip {
                tip: "Saves the Fill Settings shown now as " + (page.sidecarOne ? page.sidecarOne + "'s" : "the ticked clip's")
                     + " sidecar" + (page.picked.length > 1 ? " -- the clip you ticked last, not the others" : "")
                     + ". A fill runs each clip with its sidecar, and every clip without one with the page's settings."
            }
        }
        AccentButton {
            objectName: "fillEdgesSidecarAllButton"
            visible: page.picked.length > 1
            readonly property bool update: page.picked.every(n => page.sidecarClips.indexOf(n) >= 0)
            text: (update ? "Update " : "Create ") + page.picked.length + " Sidecars"
            kind: "outline"
            enabled: page.idle
            onClicked: page.ef.saveSidecar(page.picked)
            HoverTip { tip: "Saves the Fill Settings shown now as every ticked clip's sidecar. A fill runs each clip with its sidecar, and every clip without one with the page's settings." }
        }
        AccentButton {
            objectName: "fillEdgesStop"
            text: "Stop"; kind: "outline"
            enabled: page.ef.busy
            onClicked: page.ef.stop()
            HoverTip { tip: "Stops now: the clip being filled is left as it was; clips already filled stay filled." }
        }
    }

    readonly property var stageMenus: []
}
