import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import Studio

// Fill Reach (user, 2026-11-23; core/common/fill_reach.py): boxes over the holes whose masks should reach further
// on their background side, so the inpainter repaints the blurred wall beside them too -- for one hole, not the
// whole frame as Dilate X does. The splat of the frame on screen: holes red, what Fill Reach adds green, the boxes
// outlined (the selected one yellow). A click puts a box there, a click in a box selects it, a drag moves it, a
// drag from its bottom-right corner resizes it. Keyframes hold where the boxes are; a keyframe
// set to Glide moves them smoothly from the one before. The rules are in stages/splatting/editors.FillReach and
// run on the preview's worker; this is only the window.
Window {
    id: win
    property var pv: null
    property var prompt: null
    property var s: ({})
    property int serial: 0
    property bool wanted: false

    title: Tr.t("Fill Reach — frame " + (s.frame !== undefined ? s.frame : 0))
    width: 1500
    height: 950
    minimumWidth: 900
    minimumHeight: 600
    color: Theme.bg
    visible: false

    function openFor() {
        if (visible) { raise(); requestActivate(); return }
        wanted = true
        pv.openEditor("fillreach")
    }
    onClosing: {
        wanted = false
        pxTimer.stop()
        pv.closeEditor("fillreach")
    }

    Connections {
        target: win.pv
        function onEditorChanged(name, state) {
            if (name !== "fillreach" || !win.wanted) return
            if (!state.open) return
            win.s = state
            if (state.serial) win.serial = state.serial
            if (!pxKnob.pressed && !pxHot.running) {
                knobs.px = Number(state.px || 0)
                knobs.tol = Number(state.tol || 0.06)
                knobs.front = Number(state.front || 0)
            }
            if (!win.visible) { win.show(); win.raise(); win.requestActivate() }
        }
        function onEditorRefused(name, message) {
            if (name !== "fillreach") return
            win.wanted = false
            if (win.prompt) win.prompt.ask({ title: "Fill Reach", message: message })
        }
    }

    QtObject { id: knobs; property real px: 12; property real tol: 0.06; property real front: 0 }
    Timer { id: pxHot; interval: 1200 }
    Timer { id: pxTimer; interval: 150; onTriggered: win.pv.editorOp("fillreach", "set_px", [knobs.px]) }
    Timer { id: tolTimer; interval: 150; onTriggered: win.pv.editorOp("fillreach", "set_tol", [knobs.tol]) }
    Timer { id: frontTimer; interval: 150; onTriggered: win.pv.editorOp("fillreach", "set_tol", [knobs.front]) }
    readonly property bool hasSelection: !!s.selected
    readonly property string tool: s.tool || "reach"
    // Track Person (user, 2026-11-25; stages/splatting/subject_track.py): SAM 3 follows the clicked person
    readonly property var tracker: pv ? pv.subjectTracker : null
    readonly property var subject: s.subject || ({})
    readonly property bool tracking: !!tracker && tracker.busy
    property string trackNote: ""
    Connections {
        target: win.tracker
        function onFinished(ok, message, box) {
            win.trackNote = message
            win.pv.editorOp("fillreach", "reload_subjects", [])
            if (ok) win.pv.editorOp("fillreach", "select_subject", [box])
        }
    }

    // Liquid Glass (user, 2026-12-04): the window's own backdrop, which the glass in it bends
    property Item glassBackdrop: Theme.liquid ? ownBackdrop : null
    GlassBackdrop { id: ownBackdrop }
    PromptDialog { id: confirmDlg }

    // on the bare backdrop: each in the ink its own spot asks for (Theme.inkOn; user, 2026-12-28)
    component InkDial: DialField { id: inkDial; readonly property string localInk: Theme.inkOn(inkDial, win.glassBackdrop) }
    component InkCheck: AnimCheck { id: inkCheck; readonly property string localInk: Theme.inkOn(inkCheck, win.glassBackdrop); textColor: Theme.fgIn(inkCheck) }
    component Note: Text {
        id: note
        property bool muted: false
        readonly property string localInk: Theme.inkOn(note, win.glassBackdrop)
        color: muted ? Theme.fgMutedIn(note) : Theme.fgIn(note)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
        wrapMode: Text.WordWrap
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: 8
        spacing: 10

      ColumnLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: 6
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#101010"
            Image {
                id: pic
                objectName: "frPicture"
                anchors.fill: parent
                fillMode: Image.PreserveAspectFit
                smooth: false
                cache: false
                source: win.serial > 0 ? "image://splatpreview/fillreach/" + win.serial : ""
                readonly property real ox: (width - paintedWidth) / 2
                readonly property real oy: (height - paintedHeight) / 2
                function norm(p) { return [(p.x - ox) / paintedWidth, (p.y - oy) / paintedHeight] }
            }
            // the selected box in screen pixels, its corner handle, and the box while it is dragged (the picture
            // redraws once it's dropped)
            readonly property var box: (win.s.box || []).length === 4 ? win.s.box : null
            readonly property rect boxRect: box ? Qt.rect(pic.ox + box[0] * pic.paintedWidth, pic.oy + box[1] * pic.paintedHeight,
                                                         box[2] * pic.paintedWidth, box[3] * pic.paintedHeight) : Qt.rect(0, 0, 0, 0)
            property string dragMode: ""          // "move" | "resize" | ""
            // the drag's offset as it last stood: by the time the release reaches onActiveChanged the handler has
            // already put its own back to 0 (Qt 6.11), so a dropped corner or box sent no change at all (user, 2026-11-23)
            property point dragBy: Qt.point(0, 0)
            Rectangle {
                objectName: "frCorner"
                visible: !!parent.box
                width: 12; height: 12
                color: "#ffdc28"
                x: parent.boxRect.x + parent.boxRect.width - 6
                y: parent.boxRect.y + parent.boxRect.height - 6
            }
            Rectangle {
                id: dragGhost
                visible: drag.active && parent.dragMode !== ""
                color: "transparent"
                border.color: "#ffdc28"
                border.width: 2
                x: parent.boxRect.x + (parent.dragMode === "move" ? parent.dragBy.x : 0)
                y: parent.boxRect.y + (parent.dragMode === "move" ? parent.dragBy.y : 0)
                width: Math.max(4, parent.boxRect.width + (parent.dragMode === "resize" ? parent.dragBy.x : 0))
                height: Math.max(4, parent.boxRect.height + (parent.dragMode === "resize" ? parent.dragBy.y : 0))
            }
            TapHandler {
                onTapped: (point) => {
                    if (pic.paintedWidth <= 0 || pic.paintedHeight <= 0) return
                    const n = pic.norm(point.position)
                    if (n[0] < 0 || n[0] >= 1 || n[1] < 0 || n[1] >= 1) return
                    win.pv.editorOp("fillreach", "click", [n[0], n[1], 1])
                }
            }
            // Track Person: a right-click marks what isn't the person (SAM 3's negative point)
            TapHandler {
                objectName: "frRightClick"
                acceptedButtons: Qt.RightButton
                enabled: win.tool === "subject"
                onTapped: (point) => {
                    if (pic.paintedWidth <= 0 || pic.paintedHeight <= 0) return
                    const n = pic.norm(point.position)
                    if (n[0] < 0 || n[0] >= 1 || n[1] < 0 || n[1] >= 1) return
                    win.pv.editorOp("fillreach", "click", [n[0], n[1], 0])
                }
            }
            DragHandler {
                id: drag
                target: null
                enabled: win.hasSelection
                onActiveTranslationChanged: if (active) parent.dragBy = activeTranslation
                onActiveChanged: {
                    const area = parent
                    if (active) {
                        const p = centroid.pressPosition, r = area.boxRect
                        const nearCorner = Math.abs(p.x - (r.x + r.width)) <= 12 && Math.abs(p.y - (r.y + r.height)) <= 12
                        const inside = p.x >= r.x && p.x <= r.x + r.width && p.y >= r.y && p.y <= r.y + r.height
                        area.dragMode = nearCorner ? "resize" : (inside ? "move" : "")
                        area.dragBy = Qt.point(0, 0)
                        return
                    }
                    const by = area.dragBy
                    if (area.dragMode !== "" && pic.paintedWidth > 0 && (by.x !== 0 || by.y !== 0))
                        win.pv.editorOp("fillreach", area.dragMode, [by.x / pic.paintedWidth, by.y / pic.paintedHeight])
                    area.dragMode = ""
                    area.dragBy = Qt.point(0, 0)
                }
            }
        }
        // the frame slider (user, 2026-11-24): seeks the main preview, whose every render redraws this picture
        RowLayout {
            id: frameRow
            readonly property string localInk: Theme.inkOn(frameRow, win.glassBackdrop)
            Layout.fillWidth: true
            spacing: 12
            readonly property bool usable: !!win.pv && win.pv.loaded && win.pv.frameCount > 1
            visible: usable
            Text {
                objectName: "frFrameText"
                Layout.preferredWidth: 130
                color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont
                font.pixelSize: Theme.bodySize
                font.features: { "tnum": 1 }
                text: Tr.t(parent.usable ? "Frame " + ((frScrub.pressed ? Math.round(frScrub.value) : win.pv.frame) + 1)
                                      + " / " + win.pv.frameCount : "")
            }
            Slider {
                id: frScrub
                objectName: "frSlider"
                Layout.fillWidth: true
                from: 0
                to: parent.usable ? win.pv.frameCount - 1 : 0
                stepSize: 1
                snapMode: Slider.SnapAlways
                focusPolicy: Qt.NoFocus
                // the frame shown, but not while held (a late seek's result would pull the handle back)
                Binding on value { when: !frScrub.pressed; value: win.pv ? win.pv.frame : 0; restoreMode: Binding.RestoreNone }
                property int lastSeek: -1
                onMoved: {
                    const f = Math.round(value)
                    if (pressed && f !== lastSeek) { lastSeek = f; win.pv.seek(f) }
                }
                onPressedChanged: {
                    if (!win.pv) return
                    win.pv.setDragging(pressed)
                    if (!pressed) {
                        const f = lastSeek >= 0 ? lastSeek : Math.round(value)   // exactly where let go
                        lastSeek = -1
                        win.pv.seek(f)
                    }
                }
            }
            AccentButton {
                text: ""; iconGlyph: Theme.icon.left; kind: "outline"
                HoverTip { tip: "Previous frame" }
                enabled: !!win.pv && win.pv.frame > 0
                onClicked: win.pv.seek(win.pv.frame - 1)
            }
            AccentButton {
                text: ""; iconGlyph: Theme.icon.right; kind: "outline"
                HoverTip { tip: "Next frame" }
                enabled: !!win.pv && win.pv.frame < win.pv.frameCount - 1
                onClicked: win.pv.seek(win.pv.frame + 1)
            }
        }
      }

        ColumnLayout {
            Layout.alignment: Qt.AlignTop
            Layout.preferredWidth: 240
            Layout.maximumWidth: 240
            spacing: 4

            Note {
                Layout.fillWidth: true
                text: Tr.t(win.tool === "subject"
                      ? "Click the person: SAM 3 tracks them through the whole clip, and only the holes they make "
                        + "reach further right -- on every frame they're in. Right-click what isn't them."
                      : win.tool === "depth"
                      ? "Click a hole (red): every hole made by something at that depth reaches further right, "
                        + "anywhere in the frame and on every frame -- one head's whole hole."
                      : win.tool === "block"
                        ? "Click to put a block zone: no reach goes into it. The holes in it stay as they are."
                        : "Click to put a box over a hole; the holes inside it reach further right, so the "
                          + "inpainter repaints the wall beside them too.")
                Layout.bottomMargin: 2
            }
            Note {
                Layout.fillWidth: true
                muted: true
                font.pixelSize: Theme.smallSize
                text: Tr.t("Click a box (or a picked hole) to select it, drag to move it, drag the yellow corner to "
                      + "resize it. Click outside to let go.")
                Layout.bottomMargin: 6
            }
            // what a click makes (user, 2026-11-23: the whole hole picked by depth; a zone the reach can't enter)
            // stacked: in a row the three ran past the 240 px column, Block under the window's edge (user, 2026-11-24)
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4
                Repeater {
                    model: [{ t: "reach", l: "Box" }, { t: "depth", l: "Pick by Depth" }, { t: "subject", l: "Track Person" },
                            { t: "block", l: "Block" }]
                    AccentButton {
                        required property var modelData
                        objectName: "frTool_" + modelData.t
                        Layout.fillWidth: true
                        text: modelData.l
                        kind: win.tool === modelData.t ? "filled" : "outline"
                        onClicked: win.pv.editorOp("fillreach", "set_tool", [modelData.t])
                    }
                }
            }

            // the selected person: clicks, Track (SAM 3), its progress and how it went
            ColumnLayout {
                objectName: "frSubjectPanel"
                visible: win.tool === "subject" || win.s.kind === "subject"
                Layout.fillWidth: true
                Layout.topMargin: 4
                spacing: 4
                Note {
                    objectName: "frSubjectInfo"
                    Layout.fillWidth: true
                    muted: true
                    font.pixelSize: Theme.smallSize
                    text: Tr.t(win.subject.id === undefined
                          ? "No person selected: a click starts one."
                          : win.subject.clicks + " click(s) on frame " + (win.subject.pframe + 1) + " · "
                            + (win.subject.trackedEver ? "tracked: in " + win.subject.tracked + " frame(s)"
                                                       : "not tracked yet")
                            + (win.subject.stale ? " · clicks changed: track again" : ""))
                }
                AccentButton {
                    objectName: "frTrack"
                    Layout.fillWidth: true
                    visible: !win.tracking
                    text: win.subject.trackedEver ? "Track Again" : "Track Person"
                    kind: "filled"
                    enabled: !!win.tracker && win.subject.id !== undefined && (win.subject.clicks || 0) > 0
                    onClicked: { win.trackNote = ""; win.tracker.track(win.subject.track) }
                    HoverTip { tip: "Runs SAM 3 on the GPU: it follows the clicked person both ways through the whole "
                                    + "clip (a minute or more on a long clip), then lets go of the GPU." }
                }
                AccentButton {
                    objectName: "frTrackStop"
                    Layout.fillWidth: true
                    visible: win.tracking
                    text: "Stop"; kind: "outline"
                    onClicked: win.tracker.stop()
                }
                ShimmerBar {
                    objectName: "frTrackBar"
                    Layout.fillWidth: true
                    visible: win.tracking
                    implicitHeight: 6
                    value: win.tracker ? win.tracker.progress : 0
                    tint: Theme.listFill
                    track: Theme.listTrack
                    shimmer: false
                }
                Note {
                    objectName: "frTrackStatus"
                    Layout.fillWidth: true
                    visible: text !== ""
                    muted: true
                    font.pixelSize: Theme.smallSize
                    text: Tr.t(win.tracking ? win.tracker.status : win.trackNote)
                }
                RowLayout {
                    spacing: 4
                    AccentButton {
                        text: "New Person"; kind: "outline"; implicitWidth: 110
                        enabled: !win.tracking
                        onClicked: win.pv.editorOp("fillreach", "new_subject", [])
                    }
                    AccentButton {
                        text: "Clear Clicks"; kind: "outline"; implicitWidth: 110
                        enabled: !win.tracking && (win.subject.clicks || 0) > 0
                        onClicked: win.pv.editorOp("fillreach", "clear_points", [])
                    }
                }
            }

            InkDial {
                id: pxKnob
                objectName: "frReach"
                store: knobs
                key: "px"
                label: "Reach (px at 1920)"
                size: 84
                from: 0; to: 120; step: 1; decimals: 0
                defaultValue: 12; fillFrom: 0
                enabled: win.hasSelection
                help: "How far the selected box's holes reach past their edge, toward the background, in pixels at "
                      + "1920 wide (scaled for the low-res splat). Right-click goes back to 12."
                onMoved: (v) => { knobs.px = v; pxHot.restart(); pxTimer.restart() }
                onReleased: (v) => { knobs.px = v; pxHot.restart(); pxTimer.restart() }
            }

            InkDial {
                id: tolKnob
                objectName: "frTol"
                visible: win.s.kind === "depth"
                store: knobs
                key: "tol"
                label: "Depth Tolerance"
                size: 84
                from: 0.005; to: 0.3; step: 0.005; decimals: 3
                defaultValue: 0.06; fillFrom: 0.005
                help: "How close in depth to the picked hole's edge counts as the same object. Lower takes in "
                      + "less; raise it if parts of the head's hole are missed. Right-click goes back to 0.06."
                onMoved: (v) => { knobs.tol = v; pxHot.restart(); tolTimer.restart() }
                onReleased: (v) => { knobs.tol = v; pxHot.restart(); tolTimer.restart() }
            }
            // a box's own tolerance (user, 2026-11-24: "so i can keep out the things behind")
            InkDial {
                id: frontKnob
                objectName: "frFront"
                visible: win.s.kind === "reach"
                store: knobs
                key: "front"
                label: "Depth Tolerance"
                size: 84
                from: 0; to: 0.3; step: 0.005; decimals: 3
                defaultValue: 0; fillFrom: 0
                help: "Keeps the things behind out of the box: only holes made by the box's main subject (the near or middle thing making "
                      + "most of its hole), anything nearer, and anything no more than this much behind it reach -- "
                      + "read on every frame. Raise it if parts of the subject's own hole are missed. 0 is off, every "
                      + "hole in the box. Right-click goes back to 0."
                onMoved: (v) => { knobs.front = v; pxHot.restart(); frontTimer.restart() }
                onReleased: (v) => { knobs.front = v; pxHot.restart(); frontTimer.restart() }
            }
            Note {
                visible: win.s.kind === "reach"
                text: Tr.t(Number(win.s.front || 0) > 0 ? "The main subject and nearer" : "Off: every hole in the box")
                muted: true
                font.pixelSize: Theme.smallSize
            }
            Note {
                visible: win.s.kind === "depth" && Number(win.s.depth) >= 0
                text: Tr.t("Picked depth " + Number(win.s.depth || 0).toFixed(3))
                muted: true
                font.pixelSize: Theme.smallSize
            }

            Note {
                objectName: "frNote"
                Layout.fillWidth: true
                visible: !!win.s.note
                text: Tr.t(win.s.note || "")
                color: Theme.warning
                font.pixelSize: Theme.smallSize
                Layout.topMargin: 6
            }
            Note { objectName: "frInfo"; text: Tr.t(win.s.info || "0 box(es)"); Layout.topMargin: 8 }

            AccentButton {
                text: "Delete Box"; kind: "outline"
                enabled: win.hasSelection
                onClicked: win.pv.editorOp("fillreach", "delete_box", [])
            }

            InkCheck {
                objectName: "frKeyframes"
                text: "Keyframes"
                Layout.topMargin: 10
                checked: !!win.s.keyed
                onToggled: {
                    const on = checked
                    checked = Qt.binding(() => !!win.s.keyed)
                    if (!on && (win.s.keys || 0) > 1)
                        confirmDlg.ask({
                            title: "Fill Reach",
                            message: "Use the boxes on this frame for the whole clip? The other keyframes are removed.",
                            buttons: [{ text: "Whole Clip", code: 1, kind: "filled" }, { text: "Cancel", code: 0, kind: "ghost" }],
                            onDone: (code) => { if (code === 1) win.pv.editorOp("fillreach", "set_keyed", [false]) }
                        })
                    else
                        win.pv.editorOp("fillreach", "set_keyed", [on])
                }
                HoverTip { tip: "Off: the boxes hold for the whole clip. On: each keyframe holds where its boxes are -- "
                                + "for a hole that moves. Moving a box on a frame makes a keyframe there." }
            }
            InkCheck {
                objectName: "frGlide"
                visible: !!win.s.keyed
                enabled: !!win.s.onKey
                text: "Glide in"
                checked: !!win.s.glide
                onToggled: {
                    const on = checked
                    checked = Qt.binding(() => !!win.s.glide)
                    win.pv.editorOp("fillreach", "set_glide", [on])
                }
                HoverTip { tip: "On: this keyframe's boxes (place and reach) move smoothly from the keyframe before it "
                                + "across the frames between. Off: they jump on this frame." }
            }
            RowLayout {
                spacing: 4
                Layout.topMargin: 6
                AccentButton { visible: !!win.s.keyed; text: "Add Key"; kind: "outline"; implicitWidth: 70; onClicked: win.pv.editorOp("fillreach", "add_key", []) }
                AccentButton { visible: !!win.s.keyed; enabled: !!win.s.onKey; text: "Del Key"; kind: "outline"; implicitWidth: 70; onClicked: win.pv.editorOp("fillreach", "del_key", []) }
                AccentButton {
                    text: "Clear All"; kind: "outline"; implicitWidth: 76
                    onClicked: confirmDlg.ask({
                        title: "Fill Reach", message: "Clear ALL Fill Reach boxes for this clip?",
                        buttons: [{ text: "Yes", code: 1, kind: "filled" }, { text: "No", code: 0, kind: "ghost" }],
                        onDone: (code) => { if (code === 1) win.pv.editorOp("fillreach", "clear_all", []) }
                    })
                }
            }

            AccentButton { text: "Close"; kind: "outline"; Layout.topMargin: 10; onClicked: win.close() }
        }
    }
}
