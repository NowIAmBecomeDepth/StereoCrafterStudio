import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import Studio

// The stage's controls in a window of their own beside Full Preview (user, 2026-12-24: "open the splatting or
// merging controls as a separate window that you can drag to another monitor and get the full stereo controls on
// one monitor and full screen preview on another"). Opened by the button beside Full Preview's X. Across the top
// the clip, the views, playback and the frame; under them the page's own blocks in columns, lent by the page while
// this shows (HeadsetLoan: the real controls, back on the page after) -- nothing is copied.
// It opens on a screen the preview isn't on when there is one, else over it, and remembers its place per stage.
// Closing it leaves the full screen up; leaving full screen closes it.
//
// `headset`: the same window for Meta Quest (user, 2026-12-28: "treat the previewer like the full screen one where a
// separate window of the controls is also in the environment"; studio/quest_display.py). It shows while the headset is
// worn, the mouse kept inside it (Esc lets it go), and is copied into the headset, on a pane of glass, each time it
// redraws: worn, it has no ground of its own and its sections are see-through, so the glass shows between and under
// them. HeadsetFoot, at its foot: the screen's size, the background and the divergence readout.
Window {
    id: win
    property bool headset: false
    objectName: headset ? "headsetControls" : "stereoControls"
    property Window host: null          // headset: the window it first opens over (Studio's)
    // headset: the clip's farthest background as Splatting's disparity (% of the width); -1: unknown
    property real farPct: -1
    readonly property bool hasHub: headset && typeof Quest !== "undefined" && Quest !== null
    readonly property bool seeThrough: hasHub && Quest.state === "on"
    readonly property bool plainGlass: headset      // LiquidGlass: none here, the pane in the headset is the glass
    readonly property color paneTint: Theme.bg
    property var pv: null
    property string stage: ""
    property Window preview: null       // the FullPreviewWindow it belongs to
    property Component tools: null      // the page's own: Front / Back, brightness
    property Component underB: null     // the page's own, under the middle column's blocks (Splatting: the sidecar button)
    property bool idle: true            // no job running
    property int ffStep: 5
    property var loopStore: null        // the stage's settings (loop_playback)
    // the narrowest nothing clips at, and the side columns' least width (page units, before the zoom)
    property int needWidth: 1430
    property int openWidth: 1560
    property int sideWidth: 440
    // the page's columns (HeadsetLoan's `column`): A, B, C side by side, D under C (the clip list)
    property alias slotA: colA
    property alias slotB: colB
    property alias slotC: colC
    property alias slotD: colD
    property alias prompt: ownPrompt    // the page's questions, asked here: Studio's window is under the full screen
    // true from just before the blocks leave the page until just after they are back: the page holds its shape
    property bool out: false
    readonly property bool loaded: !!pv && pv.loaded

    // This window's own scale (user, 2026-12-26: "a ui scale for the controls ui"), never more than fits across the
    // screen. Auto: Studio's UI Scale, by the screen THIS window is on (Main.autoZoom)
    function autoZoomFor(h) { return Shell.uiScale !== "auto" ? Number(Shell.uiScale) || 1 : h >= 1300 ? 1 : h >= 1000 ? 0.85 : 0.75 }
    function pctOf(s) { return parseInt(s) / 100 }
    function fits(s, w) { return s === "Auto" || needWidth * pctOf(s) <= w - 20 }
    function zoomFor(w, h) {
        const auto = autoZoomFor(h), s = Shell.controlsScale
        return s === "Auto" ? auto : fits(s, w) ? pctOf(s) : Math.min(pctOf(s), Math.max(auto, (w - 20) / needWidth))
    }
    readonly property real zoom: zoomFor(Screen.width > 0 ? Screen.width : 2560, Screen.height > 0 ? Screen.height : 1440)
    readonly property var tooBig: Shell.controlsScales.filter(s => !fits(s, Screen.width > 0 ? Screen.width : 2560))
    // Ctrl+= / Ctrl+-: the next size up / down from what shows
    function stepScale(dir) {
        const all = Shell.controlsScales.filter(s => s !== "Auto" && fits(s, Screen.width))
        const next = dir > 0 ? all.find(s => pctOf(s) > zoom + 0.001) : all.reverse().find(s => pctOf(s) < zoom - 0.001)
        if (next) Shell.controlsScale = next
    }
    // bigger than the window has room for: wider, and still all on its screen
    function growToFit() {
        if (!visible || visibility !== Window.Windowed) return
        if (width < minimumWidth) width = minimumWidth
        if (height < minimumHeight) height = minimumHeight
        const right = Screen.virtualX + Screen.width
        if (x + width > right) x = Math.max(Screen.virtualX, right - width)
    }

    title: Tr.t(headset ? "StereoCrafter Studio — Headset Controls"
                        : "StereoCrafter Studio — " + (stage === "merging" ? "Merging" : "Splatting") + " Controls")
    color: seeThrough ? "transparent" : Theme.bg
    visible: hasHub && Quest.controlsShown && Quest.activeStage === stage       // (else opened by hand)
    // on top while the headset is worn: the mouse's clicks must land on it, never on Studio under it
    flags: headset ? Qt.Window | Qt.WindowStaysOnTopHint : Qt.Window
    width: 1400
    height: 860
    minimumWidth: Math.min(Math.ceil(needWidth * zoom), (Screen.width || 1920) - 20)
    minimumHeight: Math.ceil(420 * zoom)
    transientParent: preview            // on one screen it stays over the full screen, never lost behind it

    function screenOf(g) {
        const scr = Qt.application.screens
        for (let i = 0; i < scr.length; ++i) {
            const s = scr[i], cx = g[0] + g[2] / 2
            // enough of its caption on the screen to grab it
            if (cx >= s.virtualX && cx < s.virtualX + s.width && g[1] >= s.virtualY && g[1] < s.virtualY + s.height - 60) return s
        }
        return null
    }
    function place() {
        const scr = Qt.application.screens, full = preview && preview.screen ? preview.screen.name : ""
        const g = (Shell.stereoControlsGeometry || {})[stage]
        const was = g && g.length === 4 ? screenOf(g) : null
        if (was && (was.name !== full || scr.length === 1)) {
            win.screen = was
            x = g[0]; y = g[1]; width = g[2]; height = g[3]
            return
        }
        let to = null
        for (let i = 0; i < scr.length; ++i) if (scr[i].name !== full) { to = scr[i]; break }
        for (let i = 0; !to && i < scr.length; ++i) if (scr[i].name === full) to = scr[i]
        if (!to) return
        const z = zoomFor(to.width, to.height)
        win.screen = to
        width = Math.round(Math.min(openWidth * z, to.width * 0.95))
        height = Math.round(Math.min(1000 * z, to.height - 120))
        x = to.virtualX + Math.round((to.width - width) / 2)
        y = to.virtualY + Math.round((to.height - height) / 2)
    }
    // headset: over the middle of Studio's window the first time, no bigger than its screen allows
    property bool placed: false
    function placeOverHost() {
        placed = true
        if (host.screen) win.screen = host.screen
        const z = zoomFor(Screen.width, Screen.height)
        width = Math.max(minimumWidth, Math.round(Math.min(openWidth * z, Screen.width * 0.95)))
        height = Math.max(minimumHeight, Math.round(Math.min(1080 * z, Screen.height * 0.85)))
        x = Math.max(Screen.virtualX, host.x + Math.round((host.width - width) / 2))
        y = Math.max(Screen.virtualY, host.y + Math.round((host.height - height) / 2))
    }
    function openBeside() {
        if (!visible) {
            place()
            out = true
            show()
        }
        raise()
        requestActivate()
    }
    onClosing: if (!headset && visibility === Window.Windowed) Shell.setStereoControlsGeometry(stage, [x, y, width, height])
    onVisibleChanged: {
        if (hasHub) {
            if (visible) {
                if (!placed && host) placeOverHost()
                raise()
                requestActivate()
            }
            Quest.controlsVisibilityChanged()
        }
        if (visible) return
        if (pv) pv.setDragging(false)       // hidden under a held slider: its release never comes
        Qt.callLater(() => { if (!win.visible) win.out = false })
    }
    Connections {
        target: win.preview
        function onVisibleChanged() { if (!win.preview.visible && win.visible) win.close() }
    }

    // UI Scale for the popups too (Main.syncOverlay)
    function syncOverlay() {
        const o = root.Overlay.overlay
        if (!o) return
        o.transformOrigin = Item.TopLeft
        o.scale = zoom
        o.width = win.width / zoom
        o.height = win.height / zoom
    }
    onZoomChanged: { Qt.callLater(syncOverlay); Qt.callLater(growToFit) }
    onWidthChanged: Qt.callLater(syncOverlay)
    onHeightChanged: Qt.callLater(syncOverlay)
    Component.onCompleted: {
        Qt.callLater(syncOverlay)
        if (hasHub) Quest.attachControls(stage, win)
    }

    property Item glassBackdrop: Theme.liquid && !headset ? ownBackdrop : null
    GlassBackdrop { id: ownBackdrop; visible: Theme.liquid && !win.headset }
    PromptDialog { id: ownPrompt; objectName: win.headset ? "headsetPrompt" : "stereoControlsPrompt" }

    component Ink: Text {
        color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
        font.features: { "tnum": 1 }
        Layout.alignment: Qt.AlignVCenter
    }

    Item {
        id: root
        objectName: "stereoControlsRoot"
        transformOrigin: Item.TopLeft
        scale: win.zoom
        width: win.width / win.zoom
        height: win.height / win.zoom

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 16
            spacing: 10

            // a section of its own, untitled: on its panel (or glass) the sliders' tracks and the labels read
            Section {
                objectName: "stereoHead"
                slim: true
                // the clip, and the stage's own view choices
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    AccentButton {
                        objectName: "stereoPrevClip"
                        text: "Prev"; iconGlyph: Theme.icon.left; kind: "outline"
                        enabled: win.idle && win.loaded && !win.pv.loading && win.pv.videoIndex > 0
                        onClicked: win.pv.step(-1)
                    }
                    AccentButton {
                        objectName: "stereoNextClip"
                        text: "Next"; iconGlyph: Theme.icon.right; iconAfter: true; kind: "outline"
                        enabled: win.idle && win.loaded && !win.pv.loading && win.pv.videoIndex < win.pv.videoCount - 1
                        onClicked: win.pv.step(1)
                    }
                    Ink { text: Tr.t(win.loaded ? (win.pv.videoIndex + 1) + " / " + win.pv.videoCount : "") }
                    Ink {
                        objectName: "stereoClipName"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 80
                        readonly property var names: win.pv ? win.pv.clips : null
                        text: Tr.t(win.loaded ? String((names || [])[win.pv.videoIndex] || "") : "No clip loaded")
                        font.weight: Font.DemiBold
                        elide: Text.ElideMiddle
                    }
                    Loader {
                        objectName: "stereoTools"
                        sourceComponent: win.tools
                        enabled: win.idle
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    // playback and the frame
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        enabled: win.idle && win.loaded
                        AccentButton {
                            objectName: "stereoPlay"
                            text: ""; implicitWidth: 40; kind: "outline"
                            iconGlyph: win.loaded && win.pv.playing && !win.pv.fastForward ? Theme.icon.pause : Theme.icon.play
                            onClicked: win.pv.togglePlay()
                            HoverTip { tip: "Play/Pause. Shortcut: Spacebar" }
                        }
                        AccentButton {
                            text: ""; implicitWidth: 40; kind: "outline"
                            iconGlyph: win.loaded && win.pv.fastForward ? Theme.icon.pause : Theme.icon.fastForward
                            onClicked: win.pv.toggleFastForward(win.ffStep)
                            HoverTip { tip: "Fast Forward (step " + win.ffStep + " frames). Shortcut: Shift+Spacebar" }
                        }
                        AccentButton {
                            text: ""; iconGlyph: Theme.icon.loop; implicitWidth: 36
                            kind: win.loopStore && win.loopStore.loop_playback ? "tonal" : "ghost"
                            onClicked: win.loopStore.loop_playback = !win.loopStore.loop_playback
                            HoverTip { tip: "Loop playback. When reaching the end, wrap to the first frame and continue." }
                        }
                        Ink {
                            objectName: "stereoFrameText"
                            Layout.preferredWidth: 140
                            horizontalAlignment: Text.AlignRight
                            text: Tr.t(win.loaded ? "Frame " + ((scrub.pressed ? Math.round(scrub.value) : win.pv.frame) + 1)
                                               + " / " + win.pv.frameCount : "")
                        }
                        Slider {
                            id: scrub
                            objectName: "stereoScrub"
                            Layout.fillWidth: true
                            from: 0
                            to: win.loaded ? Math.max(0, win.pv.frameCount - 1) : 0
                            stepSize: 1
                            snapMode: Slider.SnapAlways
                            focusPolicy: Qt.NoFocus
                            // the keyframes, as on the page's own slider: blue static, orange dynamic
                            Repeater {
                                model: win.pv && win.pv.keyframes ? win.pv.keyframes : []
                                Rectangle {
                                    required property var modelData
                                    x: scrub.leftPadding + (scrub.to > 0 ? modelData.frame / scrub.to : 0) * (scrub.availableWidth - 8) + 4 - width / 2
                                    y: scrub.topPadding + scrub.availableHeight / 2 + 5
                                    width: 4; height: 8; radius: 1
                                    color: modelData.kind === "dynamic" ? "#ffb347" : "#4fa8ff"
                                }
                            }
                            // the frame shown, but not while held (a late seek pulled the handle back)
                            Binding on value { when: !scrub.pressed; value: win.loaded ? win.pv.frame : 0; restoreMode: Binding.RestoreNone }
                            property int lastSeek: -1
                            onMoved: {
                                const f = Math.round(value)
                                if (pressed && f !== lastSeek) { lastSeek = f; win.pv.seek(f) }
                            }
                            onPressedChanged: {
                                if (!win.pv) return
                                win.pv.setDragging(pressed)
                                if (!pressed) {
                                    const f = lastSeek >= 0 ? lastSeek : Math.round(value)
                                    lastSeek = -1
                                    win.pv.seek(f)
                                }
                            }
                            background: Rectangle {
                                x: scrub.leftPadding
                                y: scrub.topPadding + scrub.availableHeight / 2 - 2
                                width: scrub.availableWidth
                                height: 4
                                radius: 2
                                color: Theme.trough
                                Rectangle { width: scrub.visualPosition * parent.width; height: 4; radius: 2; color: Theme.accent }
                            }
                            handle: Rectangle {
                                x: scrub.leftPadding + scrub.visualPosition * (scrub.availableWidth - width)
                                y: scrub.topPadding + scrub.availableHeight / 2 - height / 2
                                width: 8; height: 18; radius: 3
                                color: Theme.knob
                                border.width: 2
                                border.color: Theme.accent
                            }
                        }
                    }
                    // this window's own scale (user, 2026-12-26), apart from Studio's
                    Ink { text: Tr.t("UI Scale"); Layout.leftMargin: 8 }
                    Dropdown {
                        objectName: "stereoScale"
                        store: Shell; key: "controlsScale"
                        model: Shell.controlsScales
                        boxWidth: 90
                        disabledItems: win.tooBig
                        disabledTip: "Too big for this screen: the controls would not fit across it."
                        HoverTip { tip: "How large this window's controls are drawn. Auto follows Studio's own UI Scale. Shortcut: Ctrl+= / Ctrl+-" }
                    }
                }
            }

            // the page's blocks: A | B | C over D (placed by hand: the columns' sizes come from this item's)
            Item {
                id: cols
                objectName: "stereoColumns"
                Layout.fillWidth: true
                Layout.fillHeight: true
                readonly property bool hasC: colC.used || colD.used
                readonly property real room: width - Theme.gap * (hasC ? 2 : 1)
                readonly property real side: hasC ? Math.max(win.sideWidth, room * 0.31) : room / 2
                LoanColumn { id: colA; objectName: "stereoColA"; width: cols.side; height: cols.height }
                LoanColumn {
                    id: colB
                    objectName: "stereoColB"
                    foot: win.underB
                    x: cols.side + Theme.gap
                    width: cols.hasC ? cols.room - 2 * cols.side : cols.side
                    height: cols.height
                }
                Item {
                    x: colB.x + colB.width + Theme.gap
                    width: cols.side
                    height: cols.height
                    visible: cols.hasC
                    LoanColumn {
                        id: colC
                        objectName: "stereoColC"
                        width: parent.width
                        height: colD.used ? Math.min(contentHeight, parent.height * 0.6) : parent.height
                    }
                    LoanColumn {
                        id: colD
                        objectName: "stereoColD"
                        y: colC.used ? colC.height + Theme.gap : 0
                        width: parent.width
                        height: Math.max(0, parent.height - y)
                    }
                }
            }

            Loader {
                Layout.fillWidth: true
                active: win.headset
                visible: active
                sourceComponent: HeadsetFoot { farPct: win.farPct }
            }
        }

        // the toasts too: Studio's own are under the full screen
        Loader {
            active: win.visible
            width: 400
            height: 420
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: 14
            z: 100
            sourceComponent: ToastHost { main: false; objectName: win.headset ? "headsetToasts" : "stereoControlsToasts" }
        }
    }

    // a column of lent blocks: scrolls when they are taller than it
    component LoanColumn: Flickable {
        id: fl
        readonly property Item slot: slotItem
        readonly property bool used: slotItem.children.length > 0
        visible: used
        clip: true
        contentWidth: width
        property Component foot: null       // under the blocks, scrolling with them
        contentHeight: slotItem.childrenRect.height + (footer.item ? Theme.gap + footer.height : 0)
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height + 1
        ScrollBar.vertical: SlimScrollBar { }
        Item {
            id: slotItem
            width: fl.width
            height: childrenRect.height
        }
        Loader {
            id: footer
            y: slotItem.height + Theme.gap
            width: fl.width
            active: fl.foot !== null
            sourceComponent: fl.foot
            enabled: win.idle
        }
    }

    // ---- keys: the page's, while this window is typed at (not in a field)
    readonly property bool typing: !!activeFocusItem && activeFocusItem.hasOwnProperty("cursorPosition")
    readonly property bool keysLive: Shell.focusWindow === win && loaded && idle && !typing
    Shortcut { enabled: Shell.focusWindow === win; sequence: "Escape"; onActivated: if (win.headset) Quest.freeMouse(); else win.close() }
    Shortcut { enabled: Shell.focusWindow === win; sequence: "F11"; onActivated: if (win.preview) win.preview.close() }
    Shortcut { enabled: Shell.focusWindow === win; sequences: ["Ctrl+=", "Ctrl++"]; onActivated: win.stepScale(1) }
    Shortcut { enabled: Shell.focusWindow === win; sequence: "Ctrl+-"; onActivated: win.stepScale(-1) }
    Shortcut { enabled: win.keysLive; sequence: "Space"; onActivated: win.pv.togglePlay() }
    Shortcut { enabled: win.keysLive; sequence: "Shift+Space"; onActivated: win.pv.toggleFastForward(win.ffStep) }
    Shortcut { enabled: win.keysLive; sequence: "Left"; onActivated: win.pv.stepFrames(-1) }
    Shortcut { enabled: win.keysLive; sequence: "Right"; onActivated: win.pv.stepFrames(1) }
    Shortcut { enabled: win.keysLive; sequence: "Shift+Left"; onActivated: win.pv.stepFrames(-10) }
    Shortcut { enabled: win.keysLive; sequence: "Shift+Right"; onActivated: win.pv.stepFrames(10) }
    Shortcut { enabled: win.keysLive; sequences: ["Up", "Ctrl+Left"]; onActivated: win.pv.step(-1) }
    Shortcut { enabled: win.keysLive; sequences: ["Down", "Ctrl+Right"]; onActivated: win.pv.step(1) }
    Shortcut { enabled: win.keysLive; sequence: "Home"; onActivated: win.pv.seek(0) }
    Shortcut { enabled: win.keysLive; sequence: "End"; onActivated: win.pv.seek(Math.max(0, win.pv.frameCount - 1)) }
}
