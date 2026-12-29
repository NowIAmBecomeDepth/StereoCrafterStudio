import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Studio

// A stage's input or output path as a box (user, 2026-12-03: "i want those square boxes to be the permanent
// throughout studio's stages", in place of the text box + Browse rows): what the Drop Zones showed only while
// a file was dragged in, now always there.
//
//   empty       its label, and "Drop or click to choose"
//   set         a folder icon or a film icon (a single clip), the folder's or the clip's name
//   not there   the name in the warning colour, "Not found"
//   a drag      a folder or a file dragged over the window: a dashed edge round every box -- accent where it
//               can go, red with the reason where it can't, brighter under the pointer; letting go sets it
//   hover       a card with the whole path, Copy Path and Paste Path (a moment's rest first, as a tooltip)
//   click       browse(): the page opens its picker
//
//   PathBox { label: "Output Folder"; path: page.st.output_dir; onPicked: (p) => page.st.output_dir = p
//             onBrowse: outputFolderDlg.open() }
//
// It takes the drop itself: it registers with FileDrop as a drop group of one (live / contains / dropAt).
Item {
    id: box
    objectName: "pathBox"
    property string key: ""                 // the setting it shows (for the checks; the owner writes it)
    property string label: ""
    property string path: ""
    property bool folder: true              // takes a folder
    property var files: []                  // ...and/or these file types (lower case, no dot)
    property bool slash: true               // a dropped path with forward slashes (false: Windows' own)
    property string help: ""                // shown on the card while the box is empty
    property bool blocked: false            // refuse drops (a job runs)
    property bool modal: false              // in a dialog: live only while a dialog is open
    property var owner: null                // the stage controller: the project tag + the Output highlight
    property bool projectTag: false         // tag it as a project folder though the chapter picker doesn't fill it
    property string tagClickTip: ""         // the tag's own word on a click (the Depth Map Editor's)
    // What's in the folder, at the box's right (user, 2026-12-03: "too much empty space ... do clip count,
    // progress, size on disk/free space on drive"): its clips and their size; an output box -- given its
    // input folder -- how many of the input's clips it has, and the drive's free space. FolderStats reads the
    // disk on its own thread; the box pokes it again every 30 s while no job runs.
    property string progressOf: ""          // an output box: its input folder ("38 of 124 done")
    property bool output: progressOf !== "" // ...and the free space on the drive
    property bool statsShown: !modal        // none in a dialog's boxes
    readonly property var stats: statsShown && hasPath && found && !isFile && typeof FolderStats !== "undefined"
                                 ? (FolderStats.revision, FolderStats.info(path, progressOf)) : ({})
    readonly property bool hasStats: stats.count !== undefined
    readonly property string countText: !hasStats ? ""
        : stats.of !== undefined && stats.of > 0 ? stats.done + " of " + stats.of + " done"
        : stats.count === 0 && !stats.finished ? "No clips"
        : stats.count + (stats.count === 1 ? " clip" : " clips") + (stats.finished > 0 ? " · " + stats.finished + " finished" : "")
    readonly property string sizeText: !hasStats ? ""
        : [stats.size, output && stats.free ? stats.free + " free" : ""].filter(t => t !== "").join(" · ")
    // The stage on a Resolve marker colour (user, 2026-12-05: "after importing markers, the inputs don't recognize
    // all the different inputs from different clips"): the box stands for the folder each of the colour's chapters
    // gives it, not the stage's own last folder -- "Cream markers · 3 chapters", how many of the marked clips are
    // there (an output box: done), the folders in the hover card. A click shows them; a drop or a pasted path
    // takes the stage off the colour (Manual paths) and sets the folder.
    readonly property var marked: !!owner && key !== "" && typeof Shell !== "undefined" && !!Shell.markers
                                  && owner.chapterNum !== undefined && owner.chapterNum <= -1000
                                  && owner.chapterNum >= -1099
                                  ? (Shell.markers.importedAt, owner.chapterNum, Shell.markers.box(owner, key)) : ({})
    readonly property bool onMarker: !!marked.folders && marked.folders.length > 0
    readonly property var markedStats: onMarker && statsShown && typeof FolderStats !== "undefined"
                                       ? (FolderStats.revision, FolderStats.marked(marked.folders, marked.stems)) : ({})
    readonly property bool markedRead: markedStats.of !== undefined
    readonly property bool markedLost: markedRead && markedStats.missing >= marked.folders.length
    readonly property string markedWhere: !onMarker ? ""
        : marked.color + " markers · " + (marked.chapters.length === 1 ? marked.chapters[0]
                                          : marked.chapters.length > 1 ? marked.chapters.length + " chapters"
                                          : "found by name")
    readonly property string markedCount: !markedRead ? ""
        : output ? markedStats.have + " of " + markedStats.of + " done"
        : markedStats.have === markedStats.of ? markedStats.of + (markedStats.of === 1 ? " clip" : " clips")
        : markedStats.have + " of " + markedStats.of + " clips here"
    readonly property string markedSize: !markedRead ? ""
        : markedStats.missing > 0 ? markedStats.missing + (markedStats.missing === 1 ? " folder" : " folders") + " not found"
        : output && markedStats.free ? markedStats.free + " free" : ""
    // a pick by hand leaves the colour first: the stage is on Manual paths, as an edited chapter field puts it
    function leaveMarker() { if (onMarker && owner.pickChapter) owner.pickChapter(-1) }
    // On a colour a click opens the picker as anywhere else (user, 2026-12-07: "input folders dont open on dc or
    // dvd" -- it only showed the chapters' folders); a folder picked there leaves the colour for Manual paths, as a
    // drop or a paste does -- after the pick, so a cancelled picker leaves the stage on its colour
    property bool browseLeaves: false
    function openPicker() { card.close(); browseLeaves = onMarker; browse() }      // the click
    Timer { id: browseLeavesEnd; interval: 800; onTriggered: box.browseLeaves = false }
    Connections {
        target: box.browseLeaves ? box.Window.window : null
        ignoreUnknownSignals: true
        function onActiveChanged() { if (box.Window.window && box.Window.window.active) browseLeavesEnd.restart() }
    }
    signal browse()
    signal picked(string path)

    // one of a slim row (Section.slim; user, 2026-12-21): shorter, its icon smaller, a plain box under Liquid Glass too
    property bool slim: false
    implicitHeight: slim ? 44 : 64
    implicitWidth: 180
    Layout.fillWidth: true
    Layout.preferredWidth: 1

    readonly property bool hasPath: path.trim() !== ""
    // Under Liquid Glass a glass folder (user, 2026-12-07: "compact"; FolderFace): a frame of one of its clips on the
    // back sheet, peeking out above a frosted pocket that holds the words; the row keeps its height
    readonly property bool folderLook: Theme.liquid && !slim
    readonly property bool milky: !Theme.isDark
    readonly property string sample: isFile ? path.trim() : (stats.sample || "")
    readonly property bool isFile: hasPath && typeof Folders !== "undefined" && Folders.isFile(path)
    readonly property bool found: !hasPath || isFile || (typeof Folders !== "undefined" && Folders.isDir(path))
    readonly property string name: {
        const p = path.trim().replace(/[\\/]+$/, "")
        const parts = p.split(/[\\/]/)
        return parts[parts.length - 1] || p
    }

    // ---- a drop (FileDrop's group interface) ------------------------------------------------------
    readonly property bool live: visible && opacity > 0.5 && width > 0 && height > 0
                                 && (Theme.modalOpen ? modal : !modal)
    readonly property bool idle: enabled && !blocked
    readonly property bool dragging: FileDrop.active && live
    readonly property bool hot: dragging && (FileDrop.x, FileDrop.y, contains(FileDrop.x, FileDrop.y)
                                                 || (anywhere !== null && FileDrop.groupAt(FileDrop.x, FileDrop.y) === box))
    readonly property bool good: idle && (FileDrop.isDir ? folder : (files || []).indexOf(FileDrop.ext) >= 0)
    property bool flash: false
    // This box takes a drop anywhere on `anywhere` (its page) that no other box is under, its folders put away or not
    // (a 2.0 user, 2026-12-29: a clip dropped beside the box did nothing, and the last one stayed)
    property Item anywhere: null
    function catches(px, py) {
        if (!anywhere || !anywhere.visible || !anywhere.enabled || Theme.modalOpen) return false
        const p = anywhere.mapFromItem(null, px, py)
        return p.x >= 0 && p.y >= 0 && p.x <= anywhere.width && p.y <= anywhere.height
    }

    // as TextBox's (2026-11-12 / 2026-11-21): one of the folders the stage's chapter picker fills is tagged
    // "In <Other>" when it lies in another project; the Output after an Import from outside the chapters is
    // highlighted until a folder is set or a chapter picked
    readonly property bool projectField: !!owner && key !== "" && typeof Shell !== "undefined"
                                         && (projectTag || Shell.projectFieldKeys(owner).indexOf(key) >= 0)
    property bool checkOutput: false
    function lookCheck() { checkOutput = projectField && !projectTag && !onMarker && Shell.outputToCheck(owner) === key }
    onOnMarkerChanged: lookCheck()
    onProjectFieldChanged: lookCheck()
    onPathChanged: {
        lookCheck()
        if (browseLeaves) { browseLeaves = false; leaveMarker() }       // a folder picked on a colour (above)
    }
    Connections {
        target: box.projectField ? Shell : null
        ignoreUnknownSignals: true
        function onOutputCheckChanged() { box.lookCheck() }
    }
    readonly property Item background: face   // as TextBox's, for the checks
    // the text's ink on glass: white or near-black by what lies under this box (Theme.inkAt); the theme's elsewhere
    readonly property string localInk: folderLook ? (milky ? "#141414" : "#f4f4f4")
        : faceGlass.visible && !faceGlass.viaWindow
        ? Theme.inkAt(faceGlass.origin.x, faceGlass.origin.y, width, height, faceGlass.tint, faceGlass.tintAmount, faceGlass.target) : ""
    readonly property color ink0: localInk !== "" ? localInk : Theme.fgIn(typeof parent !== "undefined" ? parent : null)
    readonly property color ink1: localInk !== "" ? Theme.alpha(ink0, 0.72) : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)   // (alpha of the COLOUR: a string has no .r)
    // the sunk section it sits in (Section.sunk: the folder sections), or null
    readonly property Item well: {
        for (let p = box.parent; p; p = p.parent) if (p.sunk === true) return p
        return null
    }

    Component.onCompleted: { FileDrop.register(box); lookCheck() }
    Component.onDestruction: FileDrop.unregister(box)
    function contains(px, py) {
        const p = mapFromItem(null, px, py)
        return p.x >= 0 && p.y >= 0 && p.x <= width && p.y <= height
    }
    function why() {
        if (!idle) return "Not while a job runs"
        if (FileDrop.isDir) return "Takes a file, not a folder"
        if (!folder && !(files || []).length) return "Can't take this"
        if (!(files || []).length) return "Takes a folder, not a file"
        return "Takes " + (folder ? "a folder or " : "") + (files.length > 3 ? "a clip" : files.map(e => "." + e).join(" / "))
    }
    function dropAt(px, py) {
        const shown = live
        if (!(shown && contains(px, py)) && !catches(px, py)) return false
        if (!good) { Theme.toast("info", box.label, why()); return true }
        leaveMarker()
        picked(slash ? FileDrop.path.replace(/\\/g, "/") : FileDrop.path)
        if (!shown) Theme.toast("success", box.label, FileDrop.path.replace(/^.*[\\/](?=.)/, ""))    // put away: say so
        flash = true
        flashTimer.restart()
        return true
    }
    Timer { id: flashTimer; interval: 700; onTriggered: box.flash = false }

    // Paste Path (user, 2026-12-03): the clipboard's text, if it names a folder or a file this box takes --
    // quotes and spaces round it (Explorer's Copy as path) dropped; else a toast says why and nothing changes
    function paste(text) {
        const t = String(text || "").trim().replace(/^"(.*)"$/, "$1").trim()
        if (t === "") { Theme.toast("info", box.label, "The clipboard holds no path."); return false }
        const isDir = Folders.isDir(t), isFile = !isDir && Folders.isFile(t)
        if (!isDir && !isFile) { Theme.toast("warning", box.label, "Not found: " + t); return false }
        const ext = isFile ? (t.split(".").pop() || "").toLowerCase() : ""
        if (isDir && !folder) { Theme.toast("info", box.label, "Takes a file, not a folder."); return false }
        if (isFile && (files || []).indexOf(ext) < 0) {
            Theme.toast("info", box.label, (files || []).length ? "Takes " + (folder ? "a folder or " : "")
                        + files.map(e => "." + e).join(" / ") : "Takes a folder, not a file.")
            return false
        }
        leaveMarker()
        picked(slash ? t.split(String.fromCharCode(92)).join("/") : t)
        flash = true
        flashTimer.restart()
        return true
    }

    // ---- the face -------------------------------------------------------------------------------
    readonly property color ink: flash ? Theme.success : !dragging ? Theme.borderStrong
                                 : !good ? Theme.danger : hot ? Theme.accent : Theme.alpha(Theme.accent, 0.8)
    FolderFace {
        id: folderFace
        objectName: "pathBoxFolder"
        anchors.fill: parent
        visible: box.folderLook
        // a splatted clip by its right half (the warped eye; the left is mostly black -- user, 2026-12-07)
        source: box.sample === "" ? ""
              : "image://clipthumb/h160/" + (/_splatted/i.test(box.sample.split(/[\\/]/).pop()) ? "right/" : "")
                + encodeURIComponent(box.sample)
        milky: box.milky
        missing: box.hasPath && !box.found
        // its sunk section's corners (or the look's), as the boxes had them (user, 2026-12-05), no rounder than its pocket
        r: Math.min(box.well ? box.well.radius : Theme.sectionRadius, (box.height - pT) / 2)
    }
    Rectangle {
        id: face
        // as a glass folder only the pocket's body: the drop / flash / check tints sit on it, under the peek strip
        x: 0; y: box.folderLook ? folderFace.pT : 0
        width: parent.width; height: parent.height - y
        // the section's own corners (Theme.sectionRadius: 35 in the Apple look), no rounder than a capsule -- in a
        // sunk folder section, that section's own shape (user, 2026-12-05: "now that the shape of the inward glass is
        // like this, lets try matching the shape on the input output boxes")
        radius: box.folderLook ? folderFace.r
                : box.well ? Math.min(box.well.radius, height / 2) : Math.min(Theme.sectionRadius, height / 2)
        color: box.flash ? Theme.alpha(Theme.success, 0.2)
               : box.checkOutput && !box.dragging ? Theme.alpha(Theme.warning, 0.12)
               : box.dragging ? (!box.good ? Theme.alpha(Theme.danger, box.hot ? 0.18 : 0.06)
                                           : Theme.alpha(Theme.accent, box.hot ? 0.26 : 0.08))
               : faceGlass.visible || box.folderLook ? (tap.hovered && box.enabled ? Theme.alpha(box.ink0, 0.06) : "transparent")
               : tap.hovered && box.enabled ? Theme.mix(Theme.field, Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.05) : Theme.field
        border.width: box.dragging || box.flash || faceGlass.visible || box.folderLook ? 0 : 1
        border.color: Theme.border
        Behavior on color { ColorAnimation { duration: Theme.dur(140) } }
        // clear: no text guard lightening it under the text (user, 2026-12-05: "instead of making the inputs all
        // bright on a dark background, just change the text to white") -- the text takes the ink its spot asks for
        LiquidGlass { id: faceGlass; objectName: "pathBoxGlass"; z: -1; variant: "field"; radius: face.radius; hoverable: false
                      active: !box.folderLook                  // the glass folder draws its own pocket
                      inkGuard: 0; ink: box.ink0 }
    }
    // "In <Other>": another project's folder (a click puts the stage back on the open project's)
    Loader {
        id: tagLoader
        active: box.projectField && !box.onMarker
        x: box.width - width - 10
        y: box.folderLook ? folderFace.bodyTop + 4 : 8
        z: 3
        sourceComponent: ForeignFolderTag {
            path: box.path
            owner: box.owner
            live: box.visible
            clickTip: box.tagClickTip
        }
    }
    // the dashed edge: only while something is dragged over the window (or just set)
    Canvas {
        objectName: "pathBoxDash"
        x: 0; y: face.y; width: parent.width; height: face.height                     // the pocket, as a glass folder
        visible: box.dragging || box.flash
        property color ink: box.ink
        property real corner: face.radius
        onInkChanged: requestPaint()
        onCornerChanged: requestPaint()
        onVisibleChanged: if (visible) requestPaint()
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            const ctx = getContext("2d"); ctx.reset()
            ctx.setLineDash([7, 5]); ctx.lineWidth = 2; ctx.strokeStyle = ink
            ctx.beginPath(); const r = Math.max(0, face.radius - 1)
            ctx.roundedRect(1, 1, width - 2, height - 2, r, r); ctx.stroke()
        }
    }

    RowLayout {
        anchors.fill: parent
        anchors.topMargin: box.folderLook ? folderFace.bodyTop : 0       // on the pocket's body
        anchors.leftMargin: 14
        anchors.rightMargin: box.folderLook ? 10 : 14
        spacing: box.slim ? 9 : 12
        opacity: box.enabled ? 1 : Theme.dim(0.45)
        Icon {
            objectName: "pathBoxIcon"
            visible: !box.folderLook || box.flash || box.dragging       // a glass folder shows its button instead
            Layout.alignment: Qt.AlignVCenter
            readonly property string kind: box.flash ? "check" : box.onMarker ? "folder" : !box.hasPath ? "empty"
                                           : box.isFile ? "film" : "folder"
            glyph: kind === "check" ? Theme.icon.check : kind === "film" ? Theme.icon.video
                   : kind === "folder" ? Theme.icon.folder : Theme.icon.add
            size: box.slim ? 17 : 24
            color: box.dragging || box.flash ? box.ink : box.onMarker ? (box.markedLost ? Theme.warning : Theme.accent)
                   : !box.found ? Theme.warning : box.hasPath ? Theme.accent : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: 1
            Text {
                objectName: "pathBoxLabel"
                Layout.fillWidth: true
                visible: !(box.slim && box.onMarker) || box.dragging || box.flash
                // slim: "Not found" beside the label, not on a third line
                text: Tr.t(box.label + (box.slim && box.hasPath && !box.found && !box.onMarker ? "  ·  Not found" : ""))
                color: box.slim && box.hasPath && !box.found && !box.onMarker ? Theme.warning : box.ink1
                font.family: Theme.bodyFont
                font.pixelSize: Theme.smallSize
                font.letterSpacing: 0.3
                elide: Text.ElideRight
            }
            Text {
                objectName: "pathBoxName"
                Layout.fillWidth: true
                text: Tr.t(box.flash ? "Set"
                      : box.dragging ? (box.good ? (box.folder && !(box.files || []).length ? "Drop a folder here"
                                                    : "Drop it here") : box.why())
                      : box.onMarker ? (box.marked.leaf !== "" ? box.marked.leaf : box.marked.folders.length + " folders")
                      : box.hasPath ? box.name : "Drop or click to choose")
                color: box.flash ? Theme.success : box.dragging ? (box.good ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.danger)
                       : box.onMarker ? (box.markedLost ? Theme.warning : box.ink0)
                       : !box.hasPath ? Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null) : !box.found ? Theme.warning : box.ink0
                font.family: Theme.bodyFont
                font.pixelSize: Theme.bodySize + 1
                font.weight: (box.hasPath || box.onMarker) && !box.dragging ? Font.DemiBold : Font.Normal
                elide: Text.ElideMiddle
            }
            Text {
                visible: !box.slim && box.hasPath && !box.found && !box.dragging && !box.flash && !box.onMarker
                text: Tr.t("Not found")
                color: Theme.warning
                font.family: Theme.bodyFont
                font.pixelSize: Theme.smallSize
            }
            Text {
                objectName: "pathBoxMarker"
                Layout.fillWidth: true
                visible: box.onMarker && !box.dragging && !box.flash
                text: Tr.t(box.markedWhere)
                color: box.ink1
                font.family: Theme.bodyFont
                font.pixelSize: Theme.smallSize
                elide: Text.ElideRight
            }
        }
        // the folder's clips, progress, size and free space (below the "In <Other>" tag when it shows)
        ColumnLayout {
            objectName: "pathBoxStats"
            visible: (box.onMarker ? box.markedRead : box.hasStats) && !box.dragging && !box.flash
            Layout.alignment: Qt.AlignVCenter | Qt.AlignRight
            Layout.topMargin: tagLoader.item && tagLoader.item.visible ? 22 : 0
            spacing: 1
            Text {
                objectName: "pathBoxCount"
                Layout.alignment: Qt.AlignRight
                text: Tr.t(box.onMarker ? box.markedCount : box.countText)
                color: box.ink0
                font.family: Theme.bodyFont
                font.pixelSize: Theme.smallSize + 1
                font.features: { "tnum": 1 }
            }
            Text {
                objectName: "pathBoxSize"
                visible: text !== ""
                Layout.alignment: Qt.AlignRight
                text: Tr.t(box.onMarker ? box.markedSize : box.sizeText)
                // the drive nearly full: in the warning colour (an output box); a chapter's folder not there
                color: box.onMarker ? (box.markedStats.missing > 0 || (box.output && box.markedStats.freeLow)
                                       ? Theme.warning : box.ink1)
                       : box.output && box.stats.freeLow ? Theme.warning : box.ink1
                font.family: Theme.bodyFont
                font.pixelSize: Theme.smallSize
                font.features: { "tnum": 1 }
            }
        }
        // a glass folder's button: a small glossy square, a click browses (as the whole box does)
        Rectangle {
            objectName: "pathBoxBrowse"
            visible: box.folderLook && !box.dragging && !box.flash
            Layout.alignment: Qt.AlignVCenter
            implicitWidth: 28; implicitHeight: 28
            radius: 8
            color: box.milky ? "#eef1f4" : "#0b0e12"
            border.width: 1; border.color: box.milky ? "#ffffff" : "#40ffffff"
            Rectangle {
                anchors.fill: parent; anchors.margins: 1; radius: parent.radius - 1
                gradient: Gradient {
                    GradientStop { position: 0.0; color: box.milky ? "#ffffffff" : "#38ffffff" }
                    GradientStop { position: 0.5; color: "#00ffffff" }
                }
            }
            Icon {
                anchors.centerIn: parent
                glyph: box.hasPath || box.onMarker ? Theme.icon.folder : Theme.icon.add
                size: 15
                color: box.milky ? "#1c2228" : "#ffffff"
            }
        }
    }
    Timer {
        interval: 30000
        repeat: true
        running: (box.hasStats || box.markedRead) && box.visible && !Theme.calm
        onTriggered: {
            if (box.onMarker) { for (const f of box.marked.folders) FolderStats.poke(f); return }
            FolderStats.poke(box.path); if (box.progressOf !== "") FolderStats.poke(box.progressOf)
        }
    }

    // a page's box takes no pointer while a dialog or popout is open over it, a dialog's only then (user,
    // 2026-12-03: "selecting a gradient/texture also selects the input folders behind it" -- the popout's tile
    // took the click, and it went on through to the box under it)
    readonly property bool pointerLive: !Theme.modalOpen || modal
    HoverHandler {
        id: tap
        // (nor on a page not shown: the pointer resting there as the page changed kept its card open)
        enabled: box.pointerLive && box.visible
        cursorShape: box.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onHoveredChanged: card.check()
    }
    TapHandler {
        enabled: box.enabled && box.pointerLive
        onTapped: box.openPicker()
    }

    // ---- the hover card: the whole path, Copy Path ------------------------------------------------
    Popup {
        id: card
        objectName: "pathBoxCard"
        parent: box
        x: 0
        y: box.height + 4
        width: Math.min(Math.max(box.width, 320), 560)
        padding: 12
        modal: false
        focus: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
        // counted while shown, and let go if destroyed while shown (user, 2026-12-06): a tip whose owner went
        // while it showed (a row rebuilt on a clip load) kept the count up for good -- the window's glass picture
        // stayed on, and its layer cut the whole Glasses-Free 3D picture out until a restart
        property bool tipCounted: false
        onVisibleChanged: if (visible !== tipCounted) { tipCounted = visible; Theme.tipsShowing = Math.max(0, Theme.tipsShowing + (visible ? 1 : -1)) }
        Component.onDestruction: if (tipCounted) Theme.tipsShowing = Math.max(0, Theme.tipsShowing - 1)
        function check() {
            if (tap.hovered || cardHover.hovered) {
                closeTimer.stop()
                if (!opened && !FileDrop.active) openTimer.restart()
            } else {
                openTimer.stop()
                // `visible`, not `opened`: that is false until the enter animation ends, and a pointer gone before
                // then left the card up for good, holding the window's glass picture (2026-12-21)
                if (visible) closeTimer.restart()
            }
        }
        onOpened: check()
        Timer { id: openTimer; interval: 600; onTriggered: if (tap.hovered && !FileDrop.active) card.open() }
        Timer { id: closeTimer; interval: 220; onTriggered: card.close() }
        Connections { target: FileDrop; function onActiveChanged() { if (FileDrop.active) card.close() } }

        enter: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.dur(140) }
                NumberAnimation { property: "scale"; from: 0.96; to: 1; duration: Theme.dur(180); easing.type: Easing.OutCubic }
            }
        }
        exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Theme.dur(100) } }

        background: Rectangle {
            radius: cardGlass.visible ? 18 : 10
            color: cardGlass.visible ? "transparent" : Theme.field
            border.width: cardGlass.visible ? 0 : 1
            border.color: Theme.borderStrong
            LiquidGlass { id: cardGlass; z: -1; variant: "tip"; useWindow: true; radius: parent.radius; margin: 10
                          hoverable: false; inkGuard: 0 }
        }
        contentItem: ColumnLayout {
            spacing: 8
            HoverHandler { id: cardHover; onHoveredChanged: card.check() }
            Text {
                objectName: "pathBoxFullPath"
                Layout.fillWidth: true
                text: Tr.t(box.onMarker ? box.markedWhere + (box.marked.folders.length === 1 ? ", read from:" : ", read from each chapter's own:")
                                     + "\n" + box.marked.folders.map(f => f || "(not set)").join("\n")
                                     + "\n\nDrop or paste a folder to leave the colour for Manual paths."
                      : box.hasPath ? box.path : box.help !== "" ? box.help : "No path chosen yet.")
                color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont
                font.pixelSize: 13
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
            }
            RowLayout {
                spacing: 6
                AccentButton {
                    objectName: "pathBoxCopy"
                    visible: box.hasPath && !box.onMarker
                    text: "Copy Path"
                    kind: "ghost"
                    iconGlyph: Theme.icon.copy
                    implicitHeight: 28
                    onClicked: {
                        Shell.copyText(box.path)
                        Theme.toast("success", "Path copied", box.path)
                        card.close()
                    }
                }
                // the clipboard's path into the box (user, 2026-12-03), checked as a drop is
                AccentButton {
                    objectName: "pathBoxPaste"
                    text: "Paste Path"
                    kind: "ghost"
                    iconGlyph: Theme.icon.paste
                    implicitHeight: 28
                    enabled: box.idle
                    onClicked: { if (box.paste(Shell.clipboardText())) card.close() }
                }
            }
        }
    }
}
