import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Effects
import QtQuick.Layouts
import Studio

// The Studio window, arranged as v1's unified shell (unified_gui/shell.py):
//
//   menu strip   Studio  View  GPU  | then the showing stage's own menus
//   tab strip    1. Depth Map  2. Splatting  3. Inpainting  4. Merging  Extra
//   the stage page
//   status bar
//
// Sized as v1 sizes itself (unified_gui/shell.py request_fit): each page
// reports the width and height it needs, and the window fits them -- at
// launch, on a stage switch, and when the page changes shape (Process as
// Segments adds DepthCrafter's third column). A size the user drags to is
// kept, and only ever grown to what the page needs; View > Fit Window to
// Content returns to the fit. Pages never scroll.
ApplicationWindow {
    id: win

    // ---- UI scale: v1's (core/ui/ctk_theme._UI_SCALE_STEPS) -----------------
    // Everything is laid out at 1.00, the size it has on a 1440p-logical
    // screen; a 1080p screen gets 0.85 and anything smaller 0.75, measured
    // on the screen the window is on NOW, so dragging it across monitors
    // rescales it as v1 does. View > UI Scale can fix a factor instead.
    // The whole UI -- zoomRoot below, and the overlay popups sit in -- is
    // scaled as one, so pages keep their unscaled sizes and requiredWidth.
    readonly property real screenHeight: Screen.height > 0 ? Screen.height : 1440
    readonly property real autoZoom: screenHeight >= 1300 ? 1.0 : screenHeight >= 1000 ? 0.85 : 0.75
    readonly property real zoom: Shell.uiScale === "auto" ? autoZoom : Number(Shell.uiScale) || 1.0
    // View > Glass Opacity, into the theme (-1 = the palette's default).
    Binding { target: Theme; property: "glassKeep"; value: Shell.glassOpacity === "auto" ? -1 : Number(Shell.glassOpacity) }
    // The refits nobody asked for (a scale, a page's needs changing) wait
    // while a job runs, and happen when it ends (audit 2026-09-28: a UI Scale
    // change resized the window mid-job). A stage switch or Fit Window to
    // Content still refits at once.
    property bool refitAfterJob: false
    function autoFit() {
        if (userSized) return
        if (Theme.calm) refitAfterJob = true
        else Qt.callLater(fitToContent)
    }
    onZoomChanged: { syncOverlay(); autoFit() }
    Connections {
        target: Theme
        function onCalmChanged() {
            if (!Theme.calm && win.refitAfterJob) {
                win.refitAfterJob = false
                if (!win.userSized) Qt.callLater(win.fitToContent)
            }
        }
    }
    function syncOverlay() {
        const o = win.overlay
        if (!o) return
        o.transformOrigin = Item.TopLeft
        o.scale = zoom
        o.width = win.width / zoom
        o.height = win.height / zoom
    }
    onHeightChanged: {
        if (lockedAspect > 0) Qt.callLater(keepAspect)      // Auto Convert's setup page stays 16:9
        // a height-only drag is the user's too (audit 2026-09-28, minor): only
        // a width change counted, so the next refit snapped the height back
        if (!fitting && !screenMoving && !restoreSettle.running && visibility === Window.Windowed
                && Math.abs(height - fitHeight) > 2) userSized = true
        Qt.callLater(syncOverlay)
        glassRefit.restart()
    }

    readonly property Item currentPage: stage.current >= 0 ? stage.pages[stage.current] : null
    // The stage strip, the Settings gear and the VRAM pill share one row: never
    // narrower than all three (DepthCrafter's page alone is narrower).
    readonly property real headerWidth: tabs.x + tabs.implicitWidth + 12
        + (beginnerSwitch.visible ? beginnerSwitch.width + 10 : 0) + settingsButton.width + 4 + bell.width + 8 + themePicker.width
        + (autoModeButton.visible ? 8 + autoModeButton.width : 0)          // Switch to Auto Mode (2026-12-14)
        + (vramPill.visible && win.vramInRow ? 8 + vramPill.width : 0) + 16
    readonly property int fitWidth: Math.ceil(zoom * Math.max(640, headerWidth,
                                                         currentPage ? currentPage.requiredWidth || 790 : 790))
    width: 790
    height: 900
    // Auto Convert's setup page has its own, smaller minimum (16:9): the hidden stage page's was making the
    // 16:9 window far too big (user, 2026-11-16: "the default 16x9 window is a bit too big")
    readonly property bool cinemaSize: typeof autoConvertMode !== "undefined" && autoConvertMode.visible
    minimumWidth: cinemaSize ? Math.ceil(zoom * 1180) : fitWidth
    // ...but never taller than the screen has room for: past that the page scrolls (stageScroll)
    readonly property int neededHeight: Math.ceil(zoom * Math.max(560, stage.y + statusBar.height
                                                                  + (currentPage ? currentPage.requiredHeight || 0 : 0)))
    minimumHeight: cinemaSize ? Math.ceil(zoom * 664)
                 : Shell.capToScreen ? Math.min(neededHeight, Math.max(Math.ceil(zoom * 560), win.screenRoomHeight - 40))
                                     : neededHeight
    // A page may want more than it needs (Merging: a bigger preview). The fit
    // gives it that much, as far as the screen's free height allows.
    readonly property int fitHeight: Math.max(minimumHeight, Math.min(
        Math.ceil(zoom * (stage.y + statusBar.height + (currentPage ? currentPage.preferredHeight || 0 : 0))),
        win.screenRoomHeight - 40))
    // The free height of THIS window's screen. Not Screen.desktopAvailableHeight:
    // that is the whole desktop, and with the 4K screen stacked above the 1080p
    // one it was both together -- Splatting fitted taller than its screen, the
    // window straddled both, and every refit after moved it again (user,
    // 2026-09-28).
    // (re-read when the window changes screen: win.screen is read here)
    readonly property real screenRoomHeight: (win.screen, Shell.screenRoom(win).height || 1040)

    // the VRAM pill in the tab row only without the custom caption (it sits in the caption, 2026-12-14)
    readonly property bool vramInRow: !titleBar.visible
    property bool userSized: false
    property bool fitting: false
    // Ctrl+= / Ctrl+- (user, 2026-10-02): the theme popout's UI Scale knob, a
    // step at a time (75-100%, 5% steps; the screen's own size is Auto)
    function stepUiScale(delta) {
        const autoPct = Math.round(win.autoZoom * 100)
        const cur = Shell.uiScale === "auto" ? autoPct : Math.round(Number(Shell.uiScale) * 100)
        const next = Math.max(75, Math.min(100, Math.round((cur + delta) / 5) * 5))
        if (next === cur) return
        Shell.uiScale = next === autoPct ? "auto" : String(next / 100)   // no toast (user, 2026-10-31)
    }

    function fitToContent() {
        userSized = false
        if (visibility === Window.Maximized || visibility === Window.FullScreen) return
        if (lockedAspect > 0) { fitAspect(); return }
        fitting = true
        width = fitWidth
        height = fitHeight
        fitting = false
    }
    // Auto Convert's setup page is always 16:9 and resizes only by its corners (user, 2026-11-16; WinFrame
    // holds the shape while a corner is dragged); Studio mode, and the run's pages, any size. The size from
    // before comes back when Cinema mode closes.
    readonly property real lockedAspect: autoConvertMode.visible && !autoConvertMode.running ? 16 / 9 : 0
    property bool aspectSaved: false
    property int savedWidth: 0
    property int savedHeight: 0
    property bool savedUserSized: false
    // the setup page's size: about 60 % of the screen's free height, 16:9 (on the 4K screen at 150 %, 1493 x 840)
    function fitAspect() {
        const room = screenRoomHeight - 40
        let h = Math.max(minimumHeight, Math.round(room * 0.6)), w = Math.round(h * lockedAspect)
        if (w < minimumWidth) { w = minimumWidth; h = Math.round(w / lockedAspect) }
        if (h > room) { h = room; w = Math.max(minimumWidth, Math.round(h * lockedAspect)) }
        fitting = true
        width = w
        height = h
        fitting = false
    }
    // ...and held there whatever moves an edge: the height follows the width (WinFrame lets only the corners
    // resize, and holds the shape while one is dragged; this catches anything that gets past it)
    function keepAspect() {
        if (lockedAspect <= 0 || fitting || screenMoving || visibility !== Window.Windowed) return
        const want = Math.round(width / lockedAspect)
        if (Math.abs(height - want) <= 1) return
        fitting = true
        if (want >= minimumHeight) height = want
        else { height = minimumHeight; width = Math.round(minimumHeight * lockedAspect) }
        fitting = false
    }
    function applyAspect() {
        if (customFrame) WinFrame.setAspect(lockedAspect)
        if (lockedAspect <= 0) return
        if (!aspectSaved && visibility === Window.Windowed) {
            savedWidth = width; savedHeight = height; savedUserSized = userSized; aspectSaved = true
        }
        if (visibility === Window.Windowed) fitAspect()
    }
    // on a change -- and once the frame is attached at start (attachFrame): opened in Cinema mode (remembered),
    // the value never changes, and the lock never went on (user, 2026-11-16: "i was able to resize it")
    onLockedAspectChanged: applyAspect()
    Connections {
        target: autoConvertMode
        function onVisibleChanged() {
            if (autoConvertMode.visible || !win.aspectSaved) return
            win.aspectSaved = false
            if (win.visibility !== Window.Windowed) return
            win.fitting = true
            win.width = Math.max(win.minimumWidth, win.savedWidth)
            win.height = Math.max(win.minimumHeight, win.savedHeight)
            win.fitting = false
            win.userSized = win.savedUserSized
            if (!win.userSized) win.autoFit()
        }
    }
    // Only a size nobody asked for counts as the user's: the platform echoes
    // our own resizes back, and those match the fit.
    onWidthChanged: {
        if (lockedAspect > 0) Qt.callLater(keepAspect)
        if (!fitting && !screenMoving && !restoreSettle.running && visibility === Window.Windowed
                && Math.abs(width - fitWidth) > 2) userSized = true
        Qt.callLater(syncOverlay)
        glassRefit.restart()
    }
    onFitWidthChanged: autoFit()
    // Back from maximised / full screen: Windows restores the size from
    // before -- another stage's, if the stage changed meanwhile -- and that
    // echo counted as a size the user picked, so the window never refit again
    // (user, 2026-09-28). A restore refits to the stage showing instead.
    //
    // Maximised on one screen and dragged by the caption to another (user,
    // 2026-09-28, 1080p -> 4K): Windows can send the maximised size just
    // BEFORE the state, so maximising itself counted as the user's size; the
    // drag restores the window and crosses screens within a second, and the
    // screen move put that stale "user-sized" back -- no stage refit again.
    // So: going enlarged undoes a user-sized set in that last moment, and a
    // restore clears it (and its settled copy) and, for a second, takes no
    // resize or screen move as the user's, then refits.
    property bool wasEnlarged: false
    onVisibilityChanged: (v) => {
        const enlarged = v === Window.Maximized || v === Window.FullScreen
        if (enlarged && !wasEnlarged && userSizedCommit.running) {
            userSizedCommit.stop()
            userSized = userSizedStable
        }
        if (!enlarged && v === Window.Windowed && wasEnlarged) {
            userSizedCommit.stop()
            userSized = false
            userSizedStable = false
            userSizedBeforeMove = false
            restoreSettle.restart()
            Qt.callLater(fitToContent)
        }
        wasEnlarged = enlarged
    }
    Timer {
        id: restoreSettle
        interval: 1000
        onTriggered: if (!win.screenMoving) { win.userSized = false; win.fitToContent() }
    }
    // Moved to another screen (user, 2026-09-28): Windows resizes the window
    // for the new screen's scale, and that too counted as a size the user
    // picked -- the window never refit again. While a move settles, resizes
    // are not the user's; then it refits, unless it was user-sized before.
    property bool screenMoving: false
    property bool userSizedBeforeMove: false
    onScreenChanged: {
        if (!screenMoving) userSizedBeforeMove = restoreSettle.running ? false : userSizedStable
        screenMoving = true
        userSized = userSizedBeforeMove
        screenSettle.restart()
    }
    Timer {
        id: screenSettle
        interval: 700
        onTriggered: {
            win.screenMoving = false
            win.userSized = win.userSizedBeforeMove
            if (!win.userSized) win.fitToContent()
        }
    }
    // userSized as it stood before the latest resizes: a DPI resize can land
    // just before the screen change is reported
    property bool userSizedStable: false
    Timer { id: userSizedCommit; interval: 800; onTriggered: win.userSizedStable = win.userSized }
    onUserSizedChanged: if (!screenMoving) userSizedCommit.restart()
    // And when the page's height need changes (a chapter's folders folding
    // away), shrink as well as grow -- a user-sized window is left alone.
    onMinimumHeightChanged: autoFit()
    visible: true
    // no "v2" (user, 2026-09-28): the CTk Studio was never released, it was the prototype
    title: Tr.t(Beginner.on ? "StereoCrafter Studio (Beginner Mode)" : "StereoCrafter Studio")
    // The caption is TitleBar's; WinFrame gives Windows back everything else.
    readonly property bool customFrame: typeof WinFrame !== "undefined" && WinFrame.active && Shell.customTitleBarAtStart
    // Created as a plain window either way -- see attachFrame(). Under Liquid Glass the window is
    // solid (the backdrop below covers it; its ground is the thinned tint over that).
    color: Theme.liquid ? Theme.p.bg : Theme.ground

    // v1 calls the last tab "Extra" (unified_gui/shell.py BONUS_TITLE).
    // "Depth Map" (user, 2026-10-25): its models, DepthCrafter, VDA and DVD (2026-11-07), are its sub tabs, with Blend
    readonly property var stageNames: ["Depth Map", "Splatting", "Inpainting", "Merging", "Extra"]
    // where each stage is in the manual (F1, and its section of Settings --
    // user, 2026-10-04); Extra: the tool showing
    function manualAt(i) {
        if (i === 4) {
            const extra = stage.pages && stage.pages[4]
            return extra && extra.tool === 1 ? "part3.html" : extra && extra.tool === 2 ? "part2.html#fill-edges"
                                                                           : "part2.html#scenecut"
        }
        if (i === 0 && stage.pages && stage.pages[0] && stage.pages[0].engine === 1)
            return "part2.html#vda"          // DepthCrafter's Video Depth Anything tab
        if (i === 0 && stage.pages && stage.pages[0] && stage.pages[0].engine === 2)
            return "part2.html#dvd"          // its DVD tab
        if (i === 0 && stage.pages && stage.pages[0] && stage.pages[0].engine === 3)
            return "part2.html#blend"        // its Blend tab
        return ["part2.html#depthcrafter", "part2.html#splatting", "part2.html#inpainting",
                "part2.html#merging"][i] || ""
    }
    function manualName(i) {
        if (i === 4) {
            const extra = stage.pages && stage.pages[4]
            return extra && extra.tool === 1 ? "Depth Map Editor" : extra && extra.tool === 2 ? "Edge Fill" : "Scene Cut"
        }
        return stageNames[i] || ""
    }

    // ---- dark caption bar and glass ---------------------------------------
    function syncDark() {
        Shell.setDark(Theme.isDark)
        if (typeof Backdrop !== "undefined") Backdrop.setDark(Theme.isDark)
    }
    Connections { target: Theme; function onIsDarkChanged() { win.syncDark() } }
    // A page asking for another stage (Splatting <-> the Depth Map Editor):
    // the stage, and on the Extra tab which tool
    // Too big for the Recycle Bin (user, 2026-10-14): as Windows asks, in Studio -- deleting it
    // removes it for good. Keep It is the safe choice (and what closing the box answers).
    Connections {
        target: Shell
        function onAskPermanentDelete(rid, path, sizeText) {
            const name = String(path).replace(/\\/g, "/").split("/").pop()
            prompt.ask({
                title: "Too big for the Recycle Bin",
                message: "\u201c" + name + "\u201d (" + sizeText + ") is too big for the Recycle Bin.\n\n"
                         + "Deleting it removes it permanently -- it can't be put back.\n\n" + path,
                buttons: [{ text: "Delete Permanently", code: 1, kind: "danger" }, { text: "Keep It", code: 0, kind: "ghost" }],
                focusIndex: 1,
                onDone: (code) => Shell.answerPermanentDelete(rid, code === 1)
            })
        }
    }
    Connections {
        target: Shell
        function onOpenStageRequested(i, tool) {
            stage.show(i, false)
            const p = stage.loaders[i].item
            if (tool >= 0 && p && p.tool !== undefined) p.tool = tool
            else if (tool >= 0 && p && p.engine !== undefined) p.engine = tool     // Inpainting: V1 / V2
        }
    }

    // The frame in the palette, re-sent through the palette fade. The caption
    // itself is TitleBar's now (so it can be frosted AND tinted); the DWM
    // caption colour still matters wherever Windows draws one -- and if the
    // custom frame is off -- so it is sent solid, as v1 does.
    function syncCaption() {
        if (typeof Backdrop === "undefined") return
        // no window outline (user, 2026-12-10: "either non existent or black"): Windows draws no border for "transparent"
        Backdrop.setCaptionColors(Theme.bg, Theme.fgIn(typeof parent !== "undefined" ? parent : null), "transparent", false)
    }
    Connections {
        target: Theme
        function onBgChanged() { win.syncCaption() }
        function onFgChanged() { win.syncCaption() }
    }

    // Glass on: backdrop first, then thin the tint over it. Glass off: thicken
    // the tint first and drop the backdrop once it is opaque, so nothing ever
    // composites over an empty frame.
    function setGlass(mode, remember) {
        if (typeof Backdrop === "undefined" || !Backdrop.supported) return
        if (remember) Shell.glass = mode
        // Liquid Glass draws its own backdrop over the window: no system material under it
        if (Shell.liquidGlass) mode = "none"
        if (mode === "none") {
            Theme.glass = 0
            dropBackdrop.interval = Math.max(1, Theme.dur(560))
            dropBackdrop.restart()
        } else {
            dropBackdrop.stop()
            if (Backdrop.apply(mode)) Theme.glass = 1
            else {
                // the switch shows what there is (bug sweep 2026-10-09, A1: it stayed ON
                // over no glass, and the refused mode was saved and retried every start)
                Theme.glass = 0
                Shell.glass = "none"
                Theme.toast("warning", "No glass", "Windows refused the " + mode + " material, so Frosted Glass is off. "
                            + "You can turn it back on in the theme menu.")
            }
        }
    }
    Timer { id: dropBackdrop; onTriggered: Backdrop.apply("none") }
    // The acrylic is sized when it is set: re-seat it once a resize settles
    // (the stage fit after launch, a drag, maximise), or what lies past the
    // old size shows stretched pixels (platform_win Backdrop.refresh).
    Timer {
        id: glassRefit
        objectName: "glassRefit"
        interval: 150
        onTriggered: if (typeof Backdrop !== "undefined" && Shell.glass !== "none") Backdrop.refresh()
    }

    // Once more after launch, when Windows has settled the frame: applying the
    // material again is harmless, and it covers a launch where the first
    // apply did not take (seen as a solid window or a solid caption).
    Timer {
        id: glassReassert
        interval: 1500
        onTriggered: if (Shell.glass !== "none") win.setGlass(Shell.glass, false)
    }

    // The custom caption goes on after the FIRST frame, not at load. Created
    // frameless, Qt builds a transparent window differently (layered, no
    // blur-behind) and its glass came out flat grey however it was patched
    // afterwards; created plain it is the window whose glass works, and
    // going frameless later keeps that (same HWND, Qt's frame margins 0).
    function attachFrame() {
        win.frameSwapped.disconnect(attachFrame)
        fitting = true
        try {
            WinFrame.attach(win, titleBar, titleBar.maxButton,
                            [titleBar.minButton, titleBar.closeButton, titleBar.centerButton, titleBar.nameButton,
                             titleBar.chipButton, titleBar.actionButton, vramPill])
        } catch (e) {
            console.warn("Custom title bar did not attach:", e)
        } finally {
            fitting = false
            // The glass goes on AFTER the frame (attaching re-sets the window's
            // styles) -- and whether or not the attach went through, so a
            // failed attach can never leave the window without glass.
            if (Shell.glass !== "none") setGlass(Shell.glass, false)
            glassReassert.start()
        }
        if (!userSized) Qt.callLater(fitToContent)
        Qt.callLater(applyAspect)
    }

    Component.onCompleted: {
        if (customFrame)
            win.frameSwapped.connect(attachFrame)
        syncOverlay()
        syncDark()
        syncCaption()
        if (!customFrame)          // with the custom frame, attachFrame applies it
            Qt.callLater(() => { if (Shell.glass !== "none") setGlass(Shell.glass, false) })
        stage.show(Math.max(0, Math.min(Shell.lastStage, stageNames.length - 1)), true)
        Qt.callLater(fitToContent)
        Qt.callLater(showUpdateNotice)
        startupUpdateCheck.start()
        envCheck.start()
    }
    // What this PC is missing for Studio -- no NVIDIA driver, one too old, no FFmpeg (release check
    // 2026-10-17): once, after the window has settled; each is a warning, kept in the bell
    Timer {
        id: envCheck
        interval: 1500
        onTriggered: Shell.checkEnvironment()
    }
    Connections {
        target: Shell
        function onEnvWarning(title, text) { Theme.toast("warning", title, text) }
    }
    // Import Markers from DaVinci Resolve (a chapter list's last entry; marker_sets, 2026-12-05)
    Connections {
        target: Shell.markers
        function onImported(kind, title, text) { Theme.toast(kind, title, text) }
        // a colour's run asks once before redoing its clips (marker_run, 2026-12-05)
        function onAskRedo(title, text) {
            prompt.ask({ title: title, message: text,
                         buttons: [{ text: "Redo", code: 1, kind: "filled" }, { text: "Cancel", code: 0, kind: "ghost" }],
                         onDone: (code) => Shell.markers.redoAnswer(code === 1) })
        }
        // Remove Markers in DaVinci Resolve asks first (Settings; marker_sets, 2026-12-10)
        function onAskRemove(color, title, text) {
            prompt.ask({ title: title, message: text,
                         buttons: [{ text: "Remove", code: 1, kind: "danger" }, { text: "Cancel", code: 0, kind: "ghost" }],
                         onDone: (code) => Shell.markers.removeAnswer(color, code === 1) })
        }
    }
    // Check for Updates at Startup (off by default): once, after Studio has settled
    Timer {
        id: startupUpdateCheck
        interval: 5000
        onTriggered: if (typeof Updater !== "undefined") Updater.startupCheck()
    }

    // Install & Restart: the helper waits for Studio to close, then updates it
    Connections {
        target: typeof Updater !== "undefined" ? Updater : null
        function onQuitForUpdate() { win.close() }
        function onUpdateFound(n, branch) {
            Theme.toast("info", "Studio update available",
                        (n < 0 ? "A newer version" : n === 1 ? "1 new change" : n + " new changes") + " on " + branch
                        + ". Settings > Studio > Check for Updates installs it.")
        }
    }
    // the last update's outcome, once, at start
    function showUpdateNotice() {
        const n = typeof Updater !== "undefined" ? Updater.notice : null
        if (n && n.message)
            Theme.toast(n.ok ? "success" : "error", n.ok ? "Studio updated" : "Update didn't finish", n.message)
    }

    Connections {
        target: Beginner
        function onRefused(title, text) {
            prompt.ask({ title: title, message: text, buttons: [{ text: "OK", code: 1, kind: "filled" }] })
        }
    }
    // v1 request_job: a stage's Start while another stage renders.
    Connections {
        target: GpuJobs
        function onRefused(title, text) {
            prompt.ask({ title: title, message: text, buttons: [{ text: "OK", code: 1, kind: "filled" }] })
        }
        function onWarned(title, text) { Theme.toast("warning", title, text) }     // bug sweep A2
    }

    Connections { target: StageQueue; function onToast(kind, title, text) { Theme.toast(kind, title, text) } }

    // Every stage that runs jobs, as the status bar and the close guard name it.
    readonly property var jobStages: [
        { name: "DepthCrafter", ctl: DepthCrafter }, { name: "Video Depth Anything", ctl: VDA }, { name: "DVD", ctl: DVD },
        { name: "Blend", ctl: Blend },
        { name: "Splatting", ctl: Splatting },
        { name: "Inpainting", ctl: Inpainting }, { name: "Inpainting V2", ctl: InpaintingV2 },
        { name: "Merging", ctl: Merging }, { name: "Scene Cut", ctl: SceneCut },
        { name: "Depth Map Editor", ctl: DepthEdit }, { name: "Edge Fill", ctl: EdgeFill }]
        // Inpainting's M2SVid engine, where personal/m2svid is (the user's own, not released)
        .concat(typeof InpaintingM2S !== "undefined" && InpaintingM2S ? [{ name: "Inpainting M2S", ctl: InpaintingM2S }] : [])
        // Depth Map's H3 engine
        .concat(typeof H3 !== "undefined" && H3 ? [{ name: "H3", ctl: H3 }] : [])
    Binding { target: Theme; property: "calm"; value: !!win.runningStage }
    Binding { target: Theme; property: "lightJob"
              value: !!win.runningStage && (win.runningStage.name === "Splatting" || win.runningStage.name === "Merging") }
    // the VRAM pill republishes in 0.5 GB steps while a job runs (audit O7)
    Binding { target: Vram; property: "coarse"; value: Theme.calm; when: typeof Vram !== "undefined" && !!Vram }
    // Section outlines one physical pixel wide, whatever the scaling (Theme.hairline)
    Binding { target: Theme; property: "hairline"; value: 1 / Math.max(0.5, (Screen.devicePixelRatio || 1) * win.zoom) }
    readonly property var runningStage: {
        for (const s of jobStages) if (s.ctl.busy) return s
        return null
    }

    // Closing mid-run asks first; each stage's shutdown() stops its worker.
    property bool closeConfirmed: false
    onClosing: (close) => {
        const running = win.runningStage ? win.runningStage.name : ""
        if (running && !closeConfirmed) {
            close.accepted = false
            prompt.ask({
                title: "A " + running + " job is running",
                // audit #13 (user, 2026-09-29): Quit stops the job NOW
                message: running === "Edge Fill"      // no Stop After Clip there (bug sweep 2026-10-14b)
                         ? "Quitting stops it now: the clip being filled is left as it was. Clips already "
                           + "filled stay filled."
                         : "Quitting stops it now: the clip being processed is cut off and its output is "
                           + "discarded. Clips already finished are kept.\n\nTo let this clip finish first, "
                           + "use Stop After Clip and quit once it has stopped.",
                buttons: [{ text: "Quit now", code: 1, kind: "danger" }, { text: "Keep running", code: 0, kind: "ghost" }],
                onDone: (code) => { if (code === 1) { win.closeConfirmed = true; win.close() } }
            })
        }
        // Studio is closing: the console goes with it (an open console would
        // otherwise keep the app running as its last window)
        if (close.accepted)
            consoleWindow.close()
    }

    // the caption's project button: the projects in Settings' Projects Folder
    ProjectPicker {
        id: projectPicker
        anchorItem: titleBar.centerButton
        // its Add Project tile: a folder from anywhere, kept on the list and opened (2026-11-12)
        onAddProject: {
            projectDlg.currentFolder = Shell.pathToUrl(Shell.projectsRoot || Shell.projectFolder)
            projectDlg.open()
        }
        holdOpen: projectDlg.opened || (projectFolders.opened && projectFolders.hoverMode)
        panelFor: projectFolders.visible && projectFolders.hoverMode ? projectFolders.target : ""
        onChooseRoot: projectsRootDlg.open()
        onSwitchTo: (path) => win.switchProject(path)
        onFolders: projectFolders.openFresh(false)
        // a poster hovered: its project's folders beside the list
        onHoverProject: (path, tile) => projectFolders.hoverEnter(path, tile, projectPicker)
        onHoverEnded: (tile) => projectFolders.hoverLeave(tile)
        onClosed: if (projectFolders.hoverMode) projectFolders.close()
    }
    // the title bar's chapter chip: one chapter for every stage (2026-11-12)
    ChapterChipPopup {
        id: chapterChipPopup
        anchorItem: titleBar.chipButton
        onFolders: projectFolders.openFresh(false)
    }
    ProjectFoldersPanel {
        id: projectFolders
        anchorItem: titleBar.centerButton
    }

    // A project switch the user made (the project list, Add Project): ONE toast, the
    // stages' landing summed up (Shell.projectLanded) -- or, should none come, the plain one;
    // a project with no stage folders yet opens Project Folders, once (2026-11-12)
    property string switchName: ""
    function switchProject(path) {
        const was = Shell.projectFolder
        Shell.projectFolder = path
        if (Shell.projectFolder === was) return
        switchName = Shell.projectName
        switchFallback.restart()
    }
    // a folder added to the project list (its Add Project tile, Settings' Set Project
    // Folder…) and opened; the list, if open, on its tab (2026-11-12)
    function addProject(path) {
        const r = Shell.addProject(path)
        if (!r || !r.path) return
        if (projectPicker.opened) projectPicker.showProject(r.path, r.show)
        win.switchProject(r.path)
    }
    function switchSettled() {
        switchName = ""
        if (Shell.projectEmpty) {
            if (projectPicker.opened) projectPicker.close()
            projectFolders.openFresh(true)
        }
    }
    Timer {
        id: switchFallback
        interval: 400                      // once: the summary comes on the next turn of the loop
        onTriggered: if (win.switchName !== "") {
            Theme.toast("success", "Project set", win.switchName)
            win.switchSettled()
        }
    }
    Connections {
        target: Shell
        function onProjectLanded(summary) {
            const mine = win.switchName !== ""
            switchFallback.stop()
            Theme.toast("success", "Project set", summary)
            if (mine) win.switchSettled()
        }
    }
    FolderPicker {
        id: projectsRootDlg
        objectName: "projectsRootDlg"
        title: "Projects folder (holds one folder per movie or show)"
        currentFolder: Shell.pathToUrl(Shell.projectsRoot || Shell.projectFolder)
        onAccepted: {
            Shell.projectsRoot = Shell.urlToPath(selectedFolder)
            Theme.toast("success", "Projects folder set", Shell.projectsRoot)
        }
    }
    FolderPicker {
        id: projectDlg
        objectName: "projectDlg"
        title: "Project folder (holds the Source, DepthMaps, Splats... folders -- or a show's seasons and episodes)"
        currentFolder: Shell.pathToUrl(Shell.projectFolder)
        onAccepted: win.addProject(Shell.urlToPath(selectedFolder))   // kept on the list; its toast: switchProject
    }

    // ---- v1's shell menus, now Settings sections (SettingsDialog draws them) --
    StudioMenu {
        id: studioMenu
        title: "Studio"
        MenuItem {
            text: "Save All Settings"
            property string tip: "Writes every stage's settings to disk now (they are also saved when Studio closes)."
            // every stage (audit 2026-09-28, minor: only DepthCrafter + Inpainting)
            onTriggered: {
                DepthCrafter.save(); VDA.save(); DVD.save(); Blend.save(); Splatting.save(); Inpainting.save(); InpaintingV2.save()
                Merging.save(); SceneCut.save(); DepthEdit.save(); Shell.save()
                if (typeof H3 !== "undefined" && H3) H3.save()
                Theme.toast("success", "Settings saved", "Every stage's settings are on disk.")
            }
        }
        MenuItem { text: "Set Project Folder…"; onTriggered: projectDlg.open() }
        // the models folder, each model's download, the Hugging Face sign-in (user, 2026-10-20)
        MenuItem {
            objectName: "modelsItem"
            text: "Models"
            property string button: "Open Models"
            property string tip: "Where Studio keeps its models, which are here, and a Download for each one missing "
                                 + "(with the Hugging Face sign-in the gated ones need)."
            onTriggered: modelsDlg.open()
        }
        // for the experts who never use it (user, 2026-10-11)
        MenuItem {
            objectName: "hideBeginnerItem"
            text: "Hide Beginner Mode Switch"
            checkable: true
            checked: Shell.hideBeginnerSwitch
            onTriggered: Shell.hideBeginnerSwitch = checked
            property string tip: "Takes the Beginner Mode switch off the top bar. It comes back while Beginner Mode is on, "
                                 + "so you can always turn the mode off."
        }
        // the user's own copy only (personal/m2svid; user, 2026-12-21)
        MenuItem {
            objectName: "hideM2sItem"
            readonly property bool absent: Shell.personalM2svidPage === ""
            text: "Hide M2S Tab"
            checkable: true
            checked: Shell.hideM2sTab
            onTriggered: Shell.hideM2sTab = checked
            property string tip: "Takes the M2S tab off the Inpainting page. It stays while an M2S job is running."
        }
        // off by default (user, 2026-10-31): some prefer the basic Windows window
        MenuItem {
            objectName: "explorerPickersItem"
            text: "Pick Folders with Windows Explorer"
            checkable: true
            checked: Shell.explorerPickers
            onTriggered: Shell.explorerPickers = checked
            property string tip: "Every Browse opens Windows' own folder or file window instead of Studio's picker."
        }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem {
            text: "Check for Updates"   // no "…": a ghost button, the name itself clickable (user)
            property string tip: "Looks for a newer Studio on your GitHub repository and can install it."
            onTriggered: updateDlg.open()
        }
        // off by default (user, 2026-10-05): once, a few seconds after Studio opens
        MenuItem {
            objectName: "checkOnStartItem"
            text: "Check for Updates at Startup"
            checkable: true
            checked: typeof Updater !== "undefined" && Updater.checkOnStart
            onTriggered: if (typeof Updater !== "undefined") Updater.setCheckOnStart(checked)
            property string tip: "Checks your GitHub repository for a newer Studio once, when Studio first opens. It doesn't "
                                 + "check again after that unless you click Check for Updates. It only looks: nothing is "
                                 + "installed until you choose to. Needs the repository set in Check for Updates first."
        }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem { text: "Open Console"; property string tip: "The console window, on the tab of the stage showing (Ctrl+`)."; onTriggered: consoleWindow.bringUp() }
        MenuSeparator { contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuItem { text: "Exit"; onTriggered: win.close() }
    }

    // v1 release_all_gpu (GPU > Release GPU Memory; on the VRAM pill's window since 2026-11-24, user: "lets move
    // the free gpu button to when you click on the vram pill"): refused while any stage runs; every stage's held
    // weights go, Inpainting V2's engine and pinned RAM included.
    function releaseAllGpu() {
        if (win.runningStage !== null) return
        Splatting.releaseGpu(); InpaintingV2.releaseGpu(); Merging.releaseGpu(); SceneCut.releaseGpu()
        DepthEdit.releaseGpu(); Theme.toast("info", "GPU", Shell.releaseGpu())
    }

    // ---- Liquid Glass (user, 2026-11-29; prototypes/liquid_glass_lab) -------------------------
    // What the glass bends: one of liquid_backdrop.frag's textures, or the user's picture, under the whole
    // window, unscaled; the theme's colour thinned over it is the ground (Theme.liquidGroundKeep). The
    // glass reads it sharp and blurred through two ShaderEffectSources -- made only while Liquid Glass is
    // on (off, nothing of it is in video memory). All of it is still: drawn again only when the window,
    // the theme or the texture changes.
    Binding { target: Theme; property: "liquid"; value: Shell.liquidGlass }
    Binding { target: Theme; property: "liquidFrost"; value: Shell.liquidFrost }
    Binding { target: Theme; property: "liquidTint"; value: Shell.liquidTint }
    Binding { target: Theme; property: "liquidBend"; value: Shell.liquidBend }
    Binding { target: Theme; property: "liquidInkGuard"; value: Shell.liquidInkGuard }
    Binding { target: Theme; property: "textBacking"; value: Shell.liquidTextBacking }
    Binding { target: Theme; property: "liquidFieldFrost"; value: Shell.liquidFieldFrost }
    Binding { target: Theme; property: "liquidAccent"; value: Shell.liquidAccent }
    Binding { target: Theme; property: "liquidAutoInk"; value: Shell.liquidAutoInk }
    // Auto Text Colour: how light the backdrop is, from a 64 x 64 grab of the gradient (or picture) itself -- not the
    // ground's veil over it, which follows the flip -- below the stage strip. Measured once the backdrop, the
    // picture or the window's size settles. While a job runs only a newly picked backdrop is measured, once (user, 2026-12-21: "only update once
    // when a new background is picked" -- the text kept the old one's ink until the job ended); a resize waits for its end.
    function measureBackdrop() {
        if (!Theme.liquid) return                                 // (the colour is wanted with Auto Text Colour off too)
        // the picture measured from itself (the shader draws it with its texture over it -- nearly the same light;
        // the offscreen checks can't draw a shader at all)
        const src = liquidBackdrop.picture ? backdropImage : backdropShader
        if (!src || src.width < 1 || src.height < 1) return
        src.grabToImage(r => {
            const v = Shell.imageLuminance(r.image, 0.12)
            if (v >= 0) Theme.liquidBackdropLum = v
            const c = Shell.imageAverage(r.image, 0.12)
            if (c !== "") Theme.liquidBackdropColor = c
            const grid = Shell.imageLumGrid(r.image, 16, 16)          // what lies under each part (2026-12-05)
            if (grid.length) Theme.liquidLumGrid = grid
        }, Qt.size(64, 64))
    }
    Timer { id: backdropMeasure; interval: 400; onTriggered: win.measureBackdrop() }
    // measured again only when what the backdrop is made of changes: Shell's changed() also fires for a stage
    // switch (lastStage), and the grab landed at the end of every switch's slide as a ~26 ms frame
    // (user, 2026-12-04: "switching stages feels quite sluggish"; on-screen frame times)
    readonly property string backdropKey: [Shell.liquidTexture, Shell.liquidGradient, Shell.liquidImage, Shell.liquidPattern,
                                           Shell.liquidTextureScale, Shell.liquidTextureLevel, Theme.p.bg, Theme.accent].join("|")
    onBackdropKeyChanged: {
        if (Theme.liquid) backdropMeasure.restart()
        // a still page picture (a job running) taken again when the look changes under a glass popup
        if (Theme.calm && Theme.glassPopups > 0) jobPictureAgain.restart()
    }
    // ...and when a dial or switch there changes (Shell.changed): at most one picture a quarter second, a slider
    // dragged mid-job is not the window drawn twice every frame
    Connections {
        target: Shell
        function onChanged() { if (Theme.calm && Theme.glassPopups > 0 && win.jobPopupGlass) jobPictureAgain.restart() }
    }
    Timer { id: jobPictureAgain; interval: 250; onTriggered: win.refreshPagePicture() }
    // a resize changes the measure little (the gradient stretches, a picture's crop moves): measured once the
    // size has rested, never inside a stage switch's slide (which refits the window)
    Timer { id: backdropResized; interval: 1500; onTriggered: if (!Theme.calm) win.measureBackdrop() }     // else when the job ends (calm's change)
    Connections {
        target: Theme
        function onLiquidChanged() { if (Theme.liquid) backdropMeasure.restart() }
        function onCalmChanged() { if (!Theme.calm && Theme.liquid) backdropMeasure.restart() }
    }
    Connections {
        target: win
        function onWidthChanged() { if (Theme.liquid) backdropResized.restart() }
        function onHeightChanged() { if (Theme.liquid) backdropResized.restart() }
    }
    // how light the top of the backdrop is, the ground's tint over it (Theme.groundInk)
    Binding {
        target: Theme; property: "liquidTopLuma"
        value: {
            const L = (c) => 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b
            const t = Shell.liquidTexture, g = L(Theme.liquidOwnNeutral), keep = Theme.liquidGroundKeep
            const top = t === "picture" && Shell.liquidImage !== "" ? Shell.liquidImageTopLuma
                      : L(Qt.color(Theme.liquidGradientColors(Shell.liquidGradient)[0]))
            return top * (1 - keep) + g * keep
        }
    }
    Connections {
        target: Shell
        function onChanged() {
            if (win.liquidWas === Shell.liquidGlass) return
            win.liquidWas = Shell.liquidGlass
            // Frosted Glass makes way while Liquid Glass is on, and comes back after it
            if (Shell.glass !== "none") win.setGlass(Shell.glass, false)
        }
    }
    property bool liquidWas: Shell.liquidGlass
    Item {
        id: liquidBackdrop
        objectName: "liquidBackdrop"
        anchors.fill: parent
        visible: Theme.liquid
        readonly property int mode: 8                  // the textured gradients (the patterns are gone)
        readonly property int effect: Theme.liquidGradientIndex(Shell.liquidGradient)
        readonly property bool picture: Shell.liquidTexture === "picture" && Shell.liquidImage !== ""
        ShaderEffect {
            id: backdropShader
            anchors.fill: parent
            // the picture too (user, 2026-12-07: the textures over any background): drawn here from the Image below,
            // cover-cropped, with the chosen texture over it
            visible: !liquidBackdrop.picture || backdropImage.status === Image.Ready
            property size size: Qt.size(width, height)
            property real mode: liquidBackdrop.mode
            property real shift: 0
            property real scale: Shell.liquidTextureScale       // the theme popout's Texture Size
            property color ground: Theme.p.bg          // the PICKED palette's: Auto Text Colour's flip never feeds back
            property color accent: Theme.accent
            property color paper: "#ececec"
            readonly property var cols: Theme.liquidGradientColors(Shell.liquidGradient)
            property color c0: cols[0]
            property color c1: cols[1]
            property color c2: cols[2]
            property color c3: cols[3]
            property color c4: cols[4]
            property real effect: liquidBackdrop.effect
            // the light leaks' grain is one SCREEN pixel: sharp full-screen at 150 % on a 4K monitor (user, 2026-12-07)
            property real dpr: win.screen ? win.screen.devicePixelRatio : 1
            readonly property string bgKey: liquidBackdrop.picture ? "picture" : Shell.liquidGradient
            property real bgKind: liquidBackdrop.picture ? 2 : Theme.liquidLeakIndex(Shell.liquidGradient) >= 0 ? 1 : 0
            property real leak: Math.max(0, Theme.liquidLeakIndex(Shell.liquidGradient))
            property real pattern: Theme.liquidPatternIndex(bgKey, Shell.liquidPattern)
            property real texLevel: Shell.liquidTextureLevel    // the theme popout's Texture Brightness
            // a light streak picture (Theme.liquidStreakPictures) gets the light leaks' live grain, one screen pixel each
            property real picGrain: liquidBackdrop.picture && Theme.isLiquidStreakPicture(Shell.liquidImage) ? 1 : 0
            property var picture: backdropImage
            property size picSize: backdropImage.status === Image.Ready ? Qt.size(backdropImage.implicitWidth, backdropImage.implicitHeight)
                                                                         : Qt.size(0, 0)
            // the whole window as one glass slab (user, 2026-12-14: "lets add that glass slab effect to the entire studio
            // window", after the splash's rim): its edge bends the backdrop -- and so every pane that reads it -- in a
            // band, lit toward the top left; Windows 11's corner, none while maximised. In the backdrop's own pass:
            // nothing is drawn again for it
            property real rimBand: 28
            property real rimRadius: win.visibility === Window.Maximized || win.visibility === Window.FullScreen ? 0 : 8
            property real rimLight: 1
            fragmentShader: "shaders/liquid_backdrop.frag.qsb"
        }
        Image {
            id: backdropImage
            anchors.fill: parent
            // drawn by backdropShader with its texture, over it; kept under it as well (measured, and shown at once).
            // UNDER it: declared after the shader it was drawn on top, the bare picture hiding the texture and the
            // streak pictures' grain (user, 2026-12-08: "they do not overlay on the new backgrounds")
            z: -1
            visible: liquidBackdrop.picture
            onStatusChanged: if (status === Image.Ready) backdropMeasure.restart()
            source: liquidBackdrop.picture && Theme.liquid ? "file:///" + Shell.liquidImage.replace(/\\/g, "/") : ""
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            cache: false
        }
        // the ground: the theme's colour, thinned, over the backdrop -- INSIDE the backdrop, so the glass bends what
        // is really behind it: at Tint 0 a section is the very shade round it (user, 2026-12-03: "default completely
        // clear and matching whatever color is behind it"; out here, the glass showed the backdrop without it)
        Rectangle { objectName: "liquidGround"; anchors.fill: parent; visible: Theme.liquid; color: Theme.ground }
    }
    ShaderEffectSource {
        id: liquidSharp
        sourceItem: Theme.liquid ? liquidBackdrop : null
        hideSource: false
        visible: false
    }
    MultiEffect {
        id: liquidBlur
        anchors.fill: parent
        visible: Theme.liquid
        source: Theme.liquid ? liquidSharp : null
        blurEnabled: true
        blur: 1.0
        blurMax: 48
        autoPaddingEnabled: false
    }
    ShaderEffectSource {
        id: liquidSoft
        sourceItem: Theme.liquid ? liquidBlur : null
        hideSource: true
        visible: false
        // blurred anyway: half size is a quarter of the video memory
        textureSize: Qt.size(Math.max(1, win.width / 2), Math.max(1, win.height / 2))
    }
    Binding { target: Theme; property: "liquidBackdrop"; value: Theme.liquid ? liquidBackdrop : null }
    Binding { target: Theme; property: "liquidSharp"; value: Theme.liquid ? liquidSharp : null }
    Binding { target: Theme; property: "liquidSoft"; value: Theme.liquid ? liquidSoft : null }
    // The window as drawn, for the tooltips' frosted glass (user, 2026-12-03): made only while a tooltip shows,
    // Liquid Glass is on and no job runs (a job's redraws would each draw the window twice); in the overlay,
    // beside the tips, so it never draws itself. Gone again when the last tip closes.
    // (and not while a dialog is open: the picture would be the page under it, not the dialog)
    // -- except a glass popup that is itself the modal (the theme popout): the page under it is its picture
    // the pages' Prompt: inside their Loaders' Components a bare `prompt: prompt` binds the page's own property
    // to itself (the page's scope comes before Main's ids there), so they reach it through win
    readonly property var pagePrompt: prompt
    readonly property bool pageGlassOn: Theme.liquid && (
        (!Theme.calm && (Theme.glassPopups > 0 || (Theme.tipsShowing > 0 && !Theme.modalOpen)))
        // during a job a tooltip too -- one picture as it opens, never live -- when the GPU has room for it (user,
        // 2026-12-05: "do the vram headroom one"): 1 GB free or more, read as it opens; tighter, the plain card
        || (Theme.calm && jobTipGlass && Theme.tipsShowing > 0 && !Theme.modalOpen && Theme.glassPopups === 0)
        // ...and a glass popup (the theme popout, Settings, the bell; user, 2026-12-07: "job running, no glass"): one
        // still picture as it opens, retaken only when the look changes under it -- never live, nothing animates
        || (Theme.calm && jobPopupGlass && Theme.glassPopups > 0))
    property bool jobTipGlass: false
    property bool jobPopupGlass: false
    property real jobTipHeadroomGb: 1.0
    ShaderEffectSource {
        id: pageSharp
        objectName: "pageSharp"
        Component.onCompleted: parent = Overlay.overlay  // the window's overlay, beside the tips
        sourceItem: win.pageGlassOn ? win.contentItem : null
        hideSource: false
        visible: false
        // For a tooltip, one picture taken as it opens, not the window drawn twice and blurred every frame it
        // shows (user, 2026-12-04: "make ui navigation ... faster"); a tip is gone before the page under it
        // moves much. A glass popup (the theme popout, Settings, the bell) keeps it live: picking a theme there
        // changes the page under it.
        live: Theme.glassPopups > 0 && !Theme.calm
    }
    function refreshPagePicture() { if (win.pageGlassOn) pageSharp.scheduleUpdate() }
    onPageGlassOnChanged: refreshPagePicture()
    function jobGlassRoom() {
        return Theme.liquid && typeof Vram !== "undefined" && Vram.available && Vram.freeNow() >= win.jobTipHeadroomGb
    }
    Connections {
        target: Theme
        function onGlassPopupsChanged() {
            if (Theme.glassPopups > 0) {
                if (Theme.calm && !win.jobPopupGlass) win.jobPopupGlass = win.jobGlassRoom()
                win.refreshPagePicture()
            } else {
                win.jobPopupGlass = false
            }
        }
        // a job starting under an open glass popup: its picture stops being live, so one still is taken now
        function onCalmChanged() {
            if (Theme.calm && Theme.glassPopups > 0) { win.jobPopupGlass = win.jobGlassRoom(); win.refreshPagePicture() }
        }
        function onTipsShowingChanged() {
            if (Theme.tipsShowing > 0) {
                if (Theme.calm)
                    win.jobTipGlass = Theme.liquid && !Theme.modalOpen && typeof Vram !== "undefined" && Vram.available
                                      && Vram.freeNow() >= win.jobTipHeadroomGb
                win.refreshPagePicture()
            } else {
                win.jobTipGlass = false
            }
        }
    }
    // in the overlay inside a holder of no size (user, 2026-12-06): Glasses-Free 3D cuts a hole for every popup there
    // (GlassesFreeView.holes(), anything visible with a width), and the blur -- window-sized, visible while any tip
    // or glass popup shows, though pageSoft hides it -- counted as one over the whole picture: lens on, all 2D
    Item {
        objectName: "pageBlurHolder"
        width: 0
        height: 0
        Component.onCompleted: parent = Overlay.overlay  // the window's overlay, beside the tips
        MultiEffect {
            id: pageBlur
            objectName: "pageBlur"
            width: win.width
            height: win.height
            visible: win.pageGlassOn
            source: win.pageGlassOn ? pageSharp : null
            blurEnabled: true
            blur: 1.0
            blurMax: 32
            autoPaddingEnabled: false
        }
    }
    ShaderEffectSource {
        id: pageSoft
        Component.onCompleted: parent = Overlay.overlay  // the window's overlay, beside the tips
        sourceItem: win.pageGlassOn ? pageBlur : null
        hideSource: true
        visible: false
        textureSize: Qt.size(Math.max(1, win.width / 2), Math.max(1, win.height / 2))
    }
    Binding { target: Theme; property: "liquidPageItem"; value: win.contentItem }
    Binding { target: Theme; property: "liquidPageSharp"; value: win.pageGlassOn ? pageSharp : null }
    Binding { target: Theme; property: "liquidPageSoft"; value: win.pageGlassOn ? pageSoft : null }

    // Everything on screen, laid out at 1.00 and scaled by `zoom`.
    Item {
        id: zoomRoot
        objectName: "zoomRoot"
        width: win.width / win.zoom
        height: win.height / win.zoom
        scale: win.zoom
        transformOrigin: Item.TopLeft

        // ---- caption, menu strip, tab strip -----------------------------------
        // one backing under the whole strip over thin glass (Theme.bed)
        Rectangle {
            objectName: "stripBed"
            width: parent.width
            height: stage.y          // ends where the page begins: no overlap with a page's own tab bar
            // not under Liquid Glass (user, 2026-12-02: "remove the darkening rectangle at the top"): the
            // caption's and the tabs' text takes the backdrop's ink instead (Theme.groundInk)
            visible: Theme.bedAlpha > 0 && !Theme.liquid
            color: Theme.bed
        }
        TitleBar {
            id: titleBar
            visible: win.customFrame
            roomAbove: autoConvertMode.visible ? 0 : 8
            height: visible ? implicitHeight : 0
            width: parent.width
            // over Auto Convert's Cinema mode (its picture runs behind the caption)
            z: autoConvertMode.visible ? 60 : 0
            cinema: autoConvertMode.visible
            // black over a bright top of the frame (AutoConvert.headerDark, user 2026-11-16)
            cinemaInk: typeof AutoConvert !== "undefined" && AutoConvert.titleDark ? "#141414" : "#ffffff"
            cinemaCaptionInk: typeof AutoConvert !== "undefined" && AutoConvert.captionsDark ? "#141414" : "#ffffff"
            window: win
            centerText: autoConvertMode.visible ? "" : Shell.projectName
            centerClickable: !autoConvertMode.visible
            onCenterClicked: projectPicker.opened ? projectPicker.close() : projectPicker.open()
            // the chapter every stage is on: in the project popout now (user, 2026-12-14: "move the top center
            // overall chapter picker to inside the project popout"), no chip here
            chipText: ""
            // the name opens the manual at its contents (user, 2026-10-25)
            nameClickable: true
            onNameClicked: if (!Shell.openManual(""))
                               Theme.toast("warning", "Manual not found", "The manual isn't in this Studio folder (docs/manual).")
            // Auto Convert, right of the name (user, 2026-11-16); tinted while a run is going. It switches
            // between Studio and Auto Convert's Cinema mode.
            // in Cinema mode the mode's own top bar has the name and Enter Studio Mode (user, 2026-11-16)
            // ...named Switch to Auto Mode, beside the window's buttons (user, 2026-11-16)
            // ...and since 2026-12-14 a glass button in the tab row, where the VRAM pill was; the VRAM pill here instead
            actionText: ""
            actionTip: autoConvertMode.visible ? "Back to Studio: every stage and setting. A run goes on; Switch to Auto Mode brings you back to it."
                       : "Auto Mode: one movie to 3D on its own, from finding the scenes to the final video, with pause and resume."
            actionActive: typeof AutoConvert !== "undefined" && AutoConvert.busy && !autoConvertMode.visible
            onActionClicked: AutoConvert.setSimpleMode(!autoConvertMode.visible)
        }

        StageTabBar {
            id: tabs
            x: 10
            y: titleBar.visible ? titleBar.height + 1 : 6      // the caption is taller by 8 for the VRAM pill's sake
            implicitHeight: 44
            model: win.stageNames
            numberedCount: 4          // the four stages; Extra is not a fifth
            bed: false                // stripBed
            onActivated: (i) => stage.show(i, false)
            onGround: true            // its labels take the backdrop's ink under Liquid Glass
            // Extra's tools drop down on hover; a click on Extra still opens the one last used (user, 2026-10-18).
            // Depth Map's two models too (user, 2026-10-25), its click the tab last used.
            menus: ({ 0: ["DepthCrafter"].concat(typeof H3 !== "undefined" && H3 ? ["H3"] : [], ["VDA", "DVD", "Blend"]), 4: ["Scene Cut", "Depth Map Editor", "Edge Fill"] })
            onMenuPicked: (i, item) => {
                if (i !== 0 && i !== 4) return
                stage.ensure(i)
                if (i === 0) stage.pages[0].engine = stage.pages[0].engineOrder[item]    // H3 is 4, listed second
                else stage.pages[4].tool = item
                stage.show(i, false)
            }
        }
        // the stage strip's frosted band behind the theme button and the VRAM pill too (user, 2026-12-03)
        FrostBand {
            objectName: "headerFrost"
            readonly property real rightEdge: vramPill.visible && win.vramInRow ? vramPill.x + vramPill.width
                                            : autoModeButton.visible ? autoModeButton.x + autoModeButton.width : themePicker.x + themePicker.width
            x: themePicker.x + 6
            width: Math.max(0, rightEdge - 6 - x)
            height: 16
            radius: 4
            fade: 34
            y: tabs.y + tabs.height / 2 - height / 2
            visible: Theme.liquid && !!Theme.liquidSoft && !autoConvertMode.visible
        }
        // Live VRAM (job_stats.VramMonitor: NVML every 2 s, the whole GPU),
        // at the right end of the stage strip. Redrawn only when it moves.
        // Beginner Mode (user, 2026-09-27: out of Settings, a switch by the gear).
        // v1: hides the advanced settings, renames a few, pins some, and
        // switches the hover text to plain language (beginner.py).
        // The look, one click away (user, 2026-09-27): theme, glass, UI scale,
        // outlines -- between the bell and the VRAM pill (user, 2026-10-08).
        ThemePicker {
            id: themePicker
            window: win
            anchors.right: autoModeButton.visible ? autoModeButton.left : win.vramInRow ? vramPill.left : parent.right
            anchors.rightMargin: autoModeButton.visible || win.vramInRow ? 8 : 16
            y: tabs.y + (tabs.height - height) / 2
        }
        // Switch to Auto Mode (user, 2026-12-14: "switch places for the auto mode button and vram pill. make the auto
        // mode button flat glass like the others"): right of the tab row, a capsule of the stage key's glass as the
        // VRAM pill was; the accent dot while a run is going
        Rectangle {
            id: autoModeButton
            objectName: "studioAutoMode"
            visible: typeof AutoConvert !== "undefined" && !autoConvertMode.visible
            anchors.right: win.vramInRow ? vramPill.left : parent.right
            anchors.rightMargin: win.vramInRow ? 8 : 16
            y: tabs.y + (tabs.height - height) / 2
            height: 28
            width: autoModeRow.implicitWidth + (autoModeGlass.visible ? 28 : 20)
            radius: autoModeGlass.visible ? height / 2 : 8
            color: autoModeGlass.visible ? "transparent"
                   : Theme.alpha(Theme.groundInk, autoModeTap.pressed ? 0.16 : autoModeHover.hovered ? 0.11 : Theme.liquid ? 0.08 : 0.04)
            border.width: autoModeGlass.visible ? 0 : 1
            border.color: Theme.liquid ? Theme.alpha(Theme.groundInk, 0.22) : Theme.border
            readonly property bool running: typeof AutoConvert !== "undefined" && AutoConvert.busy
            KeyGlass { id: autoModeGlass; objectName: "studioAutoModeGlass"; held: autoModeTap.pressed }
            Row {
                id: autoModeRow
                anchors.centerIn: parent
                spacing: 7
                Rectangle {
                    visible: autoModeButton.running
                    anchors.verticalCenter: parent.verticalCenter
                    width: 7; height: 7; radius: 3.5; color: Theme.accent
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: Tr.t("Switch to Auto Mode")
                    color: Theme.groundInk
                    font.family: Theme.bodyFont
                    font.pixelSize: Theme.smallSize + 1
                }
            }
            HoverHandler { id: autoModeHover; cursorShape: Qt.PointingHandCursor }
            TapHandler { id: autoModeTap; onTapped: AutoConvert.setSimpleMode(true) }
            HoverTip { tip: autoModeButton.running ? "Auto Mode: a run is going. Back to it, with its scenes and the time left."
                            : "Auto Mode: one movie to 3D on its own, from finding the scenes to the final video, with pause and resume." }
        }
        Row {
            id: beginnerSwitch
            objectName: "beginnerSwitch"
            // Settings > Studio can hide it; never while the mode is on, or there'd be no way out
            visible: !Shell.hideBeginnerSwitch || Beginner.on
            spacing: 8
            anchors.right: settingsButton.left
            anchors.rightMargin: 10
            y: tabs.y + (tabs.height - height) / 2
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: Tr.t("Beginner Mode")
                color: Beginner.on ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.tabFont
                font.pixelSize: Theme.smallSize + 1
                font.letterSpacing: 0.5
            }
            Toggle {
                objectName: "beginnerToggle"
                anchors.verticalCenter: parent.verticalCenter
                checked: Beginner.on
                onToggled: { Beginner.setEnabled(checked); checked = Qt.binding(() => Beginner.on) }
            }
            HoverTip { tip: "Beginner Mode: hides the advanced settings, gives some plainer names, and switches the hover help to plain language." }
        }
        // (Auto Convert's icon button, for a window without Studio's own caption, was here: Switch to Auto Mode, right
        // of the tab row, is there with or without it, 2026-12-14)
        // Settings (user, 2026-09-27: in place of the menu bar), left of the bell.
        IconButton {
            id: settingsButton
            objectName: "settingsButton"
            size: 34
            iconGlyph: Theme.icon.settings
            tint: Theme.groundInk
            turnOnHover: true
            keyGlass: true                     // a round drop of the stage key's glass (user, 2026-12-14)
            anchors.right: bell.left
            anchors.rightMargin: 4
            y: tabs.y + (tabs.height - height) / 2
            onClicked: settings.openAt(0)      // on the stage, not the last section shown (sweep 2026-10-14c)
            HoverTip { tip: "Settings (Ctrl+,): theme, glass, scale, and each stage's options." }
        }
        // The notification bell (user, 2026-10-05): between Settings and the
        // theme picker, every toast of the session kept in it.
        NotificationBell {
            id: bell
            anchors.right: themePicker.left
            anchors.rightMargin: 8
            y: tabs.y + (tabs.height - height) / 2
        }
        Rectangle {
            id: vramPill
            objectName: "vramPill"
            visible: typeof Vram !== "undefined" && Vram.available && Vram.total > 0 && !autoConvertMode.visible
            // in the caption beside the window's buttons (user, 2026-12-14: where Switch to Auto Mode was); in the
            // tab row only without the custom caption
            anchors.right: parent.right
            anchors.rightMargin: win.vramInRow ? 16 : titleBar.buttonsWidth + 10
            y: win.vramInRow ? tabs.y + (tabs.height - height) / 2 : titleBar.y + (titleBar.height - height) / 2
            height: 28
            width: vramRow.implicitWidth + (vramGlass.visible ? 28 : 20)
            // under Liquid Glass a capsule of the stage key's glass as it looks held (user, 2026-12-06), the old
            // ink-tinted card where there is no glass
            radius: vramGlass.visible ? height / 2 : 8
            color: vramGlass.visible ? "transparent" : Theme.alpha(Theme.groundInk, Theme.liquid ? 0.08 : 0.04)
            border.width: vramGlass.visible ? 0 : 1
            border.color: Theme.liquid ? Theme.alpha(Theme.groundInk, 0.22) : Theme.border
            KeyGlass { id: vramGlass; objectName: "vramPillGlass"; held: vramHold.active }
            // a press lifts its glass as the stage key's (user, 2026-12-14); it takes nothing from anything else
            PointHandler { id: vramHold; acceptedButtons: Qt.LeftButton; enabled: vramGlass.visible }
            // in the text's 0.1 GB steps: the bar moves only when the number does
            // (every redraw during a job costs it; see Spinner)
            readonly property real frac: visible ? Math.min(1, Math.round(Vram.used * 10) / 10 / Vram.total) : 0
            Row {
                id: vramRow
                anchors.centerIn: parent
                spacing: 8
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: Tr.t("VRAM")
                    color: Theme.liquid ? Theme.alpha(Theme.groundInk, 0.7) : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                    font.family: Theme.tabFont
                    font.pixelSize: Theme.smallSize
                    font.letterSpacing: 1
                }
                Text {
                    id: vramText
                    objectName: "vramText"
                    anchors.verticalCenter: parent.verticalCenter
                    text: Tr.t(vramPill.visible ? Vram.used.toFixed(1) + " / " + Vram.total.toFixed(1) + " GB" : "")
                    color: Theme.groundInk
                    font.family: Theme.bodyFont
                    font.pixelSize: Theme.smallSize + 1
                    font.features: { "tnum": 1 }
                    // as wide as it can get on this card ("total / total GB": used never
                    // passes the total, and the digits are tabular), so 9.9 -> 10.0 GB
                    // can't widen the pill and, through headerWidth, the window's
                    // minimum width mid-job (bug sweep 2026-10-09, A1)
                    width: Math.ceil(vramWidest.advanceWidth)
                    horizontalAlignment: Text.AlignRight
                    TextMetrics {
                        id: vramWidest
                        font: vramText.font
                        text: Tr.t(vramPill.visible ? Vram.total.toFixed(1) + " / " + Vram.total.toFixed(1) + " GB" : "")
                    }
                }
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 54; height: 5; radius: 2.5
                    color: Theme.trough
                    Rectangle {
                        width: parent.width * vramPill.frac
                        height: parent.height; radius: 2.5
                        color: vramPill.frac > 0.9 ? Theme.warning : Theme.accent
                    }
                }
            }
            // a click shows the VRAM Status window (user, 2026-09-27: in place of
            // Settings > GPU > Show VRAM Status)
            // ...with Release GPU Memory (user, 2026-11-24: moved here from Settings > GPU); not while a job runs
            function showStatus() {
                const idle = win.runningStage === null
                prompt.ask({ title: "VRAM Status",
                             message: Shell.vramStatus() + (idle ? "" : "\n\nRelease GPU Memory comes back once the job ends."),
                             buttons: (idle ? [{ text: "Release GPU Memory", code: 2, kind: "tonal" }] : [])
                                      .concat([{ text: "OK", code: 1, kind: "filled" }]),
                             focusIndex: idle ? 1 : 0,
                             onDone: (code) => { if (code === 2) win.releaseAllGpu() } })
            }
            HoverHandler { id: vramHover; cursorShape: Qt.PointingHandCursor; enabled: !Theme.modalOpen }
            TapHandler { objectName: "vramTap"; enabled: !Theme.modalOpen; onTapped: vramPill.showStatus() }
            Rectangle {
                anchors.fill: parent; radius: parent.radius
                color: Theme.hover
                opacity: vramHover.hovered ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.dur(120) } }
            }
            HoverTip { tip: "GPU memory in use on the whole card (every program, not only Studio), updated every 2 seconds. Click for the details -- free memory and what Studio itself has allocated -- and Release GPU Memory, which unloads the models the stages are holding." }
        }
        Rectangle {
            id: tabRule
            y: tabs.y + tabs.height
            width: parent.width
            height: 1
            color: Theme.border
        }

        // Only while THIS window has the keyboard (Shell.focusWindow; see
        // shell.py for why not Window.active): the editor and Full Preview
        // windows are transient children of this one, and Alt+F4 pressed in
        // one of them must close that window, not the whole of Studio.
        readonly property bool keysHere: Shell.focusWindow === win
        Shortcut { enabled: zoomRoot.keysHere; sequences: ["Ctrl+Tab"]; onActivated: stage.show((stage.current + 1) % win.stageNames.length, false) }
        Shortcut { enabled: zoomRoot.keysHere; sequences: ["Ctrl+Shift+Tab"]; onActivated: stage.show((stage.current + win.stageNames.length - 1) % win.stageNames.length, false) }
        // Ctrl+` toggles it; a minimized console comes back rather than closing (user, 2026-11-25)
        Shortcut { enabled: zoomRoot.keysHere; sequence: "Ctrl+`"
                   onActivated: consoleWindow.open && consoleWindow.visibility !== Window.Minimized
                                ? consoleWindow.open = false : consoleWindow.bringUp() }
        Shortcut { enabled: zoomRoot.keysHere; sequence: "Ctrl+,"; onActivated: settings.opened ? settings.close() : settings.openAt(0) }
        // Settings' Fit Window to Content (user, 2026-10-01)
        Shortcut { objectName: "fitShortcut"; enabled: zoomRoot.keysHere; sequence: "Ctrl+0"; onActivated: win.fitToContent() }
        // (user, 2026-10-02) Ctrl+1-4 a stage, Ctrl+5 Extra; Ctrl+P the projects;
        // F1 the manual at this stage; Ctrl+= / Ctrl+- UI Scale. All listed in
        // Settings > Keyboard Shortcuts.
        Repeater {
            model: win.stageNames.length
            Item {
                required property int index
                Shortcut { objectName: "stageShortcut"; enabled: zoomRoot.keysHere; sequence: "Ctrl+" + (index + 1); onActivated: stage.show(index, false) }
            }
        }
        Shortcut { objectName: "projectsShortcut"; enabled: zoomRoot.keysHere; sequence: "Ctrl+P"; onActivated: projectPicker.opened ? projectPicker.close() : projectPicker.open() }
        Shortcut {
            objectName: "manualShortcut"
            enabled: zoomRoot.keysHere
            sequence: "F1"
            onActivated: {
                const at = win.manualAt(stage.current)
                if (!Shell.openManual(at))
                    Theme.toast("warning", "Manual not found", "The manual isn't in this Studio folder (docs/manual).")
            }
        }
        Shortcut { objectName: "scaleUpShortcut"; enabled: zoomRoot.keysHere; sequences: ["Ctrl+=", "Ctrl++"]; onActivated: win.stepUiScale(5) }
        Shortcut { objectName: "scaleDownShortcut"; enabled: zoomRoot.keysHere; sequences: ["Ctrl+-"]; onActivated: win.stepUiScale(-5) }
        // The custom frame has no WS_SYSMENU (see platform_win.WindowFrame), so
        // Windows may not turn Alt+F4 into a close by itself.
        Shortcut { enabled: zoomRoot.keysHere; sequence: "Alt+F4"; context: Qt.ApplicationShortcut; onActivated: win.close() }

        // ---- pages ------------------------------------------------------------
        Item {
            id: stage
            objectName: "stage"
            y: tabRule.y + 1
            width: parent.width
            height: parent.height - y - statusBar.height
            clip: true

            property int current: -1
            property Item inPage: null
            property Item outPage: null
            property real outX: 0
            // The stage pages, each in a Loader (user, 2026-12-04: "make ... startup faster"): in the app (main()
            // sets DeferPages) only the stage showing is made before the first frame; the others are made right
            // after it, a piece per frame (asynchronous), ~1 s of the start that was before the window. A page
            // asked for before its turn (a click, a shortcut, a page asking for another) is made there and then.
            // Checks build Studio without DeferPages: every page made at once, as before.
            readonly property var loaders: [l0, l1, l2, l3, l4]
            readonly property var pages: [l0.item, l1.item, l2.item, l3.item, l4.item]
            readonly property bool deferPages: typeof DeferPages !== "undefined" && DeferPages === true
            readonly property bool allPagesMade: !!(l0.item && l1.item && l2.item && l3.item && l4.item)
            function ensure(i) {
                const l = loaders[i]
                if (!l || l.item) return
                l.asynchronous = false       // finishes a load under way at once, or makes it now
                l.active = true
            }
            function makeRest() {
                for (const l of loaders) if (!l.active) { l.asynchronous = true; l.active = true }
            }

            // A page taller than the window scrolls (user, 2026-10-08: "make the controls scrollable
            // if they don't all fit on a screen ... scrollable and grabbable like a touchscreen"): the
            // window's minimum height stops at the screen (minimumHeight), each page keeps at least
            // its required height, and the wheel, the bar or a drag on an empty part scrolls it.
            // UI Scale still shrinks what has to fit.
            Flickable {
                id: stageScroll
                objectName: "stageScroll"
                anchors.fill: parent
                contentWidth: width
                contentHeight: win.currentPage ? win.currentPage.height : height
                readonly property bool scrollable: contentHeight > height + 1
                interactive: scrollable
                boundsBehavior: Flickable.StopAtBounds
                flickableDirection: Flickable.VerticalFlick
                ScrollBar.vertical: SlimScrollBar { policy: stageScroll.scrollable ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }

                // A page not showing keeps the size it last had (user, 2026-12-04: "make ui navigation ... faster"):
                // a refit or a resize lays out only the pages on screen; one coming into view takes the stage's
                // size as it shows (Binding ... when visible)
                Loader { id: l0; objectName: "pageLoader0"; active: !stage.deferPages
                         sourceComponent: Component { DepthCrafterPage { id: p0; visible: false; active: stage.current === 0; prompt: win.pagePrompt; consoleRef: consoleWindow
                             Binding on width { when: p0.visible; value: stage.width; restoreMode: Binding.RestoreNone }
                             Binding on height { when: p0.visible; value: stage.pageHeight(p0); restoreMode: Binding.RestoreNone }
                             Component.onCompleted: { width = stage.width; height = stage.pageHeight(p0) } } } }
                Loader { id: l1; objectName: "pageLoader1"; active: !stage.deferPages
                         sourceComponent: Component { SplattingPage { id: p1; visible: false; active: stage.current === 1; prompt: win.pagePrompt; consoleRef: consoleWindow
                             Binding on width { when: p1.visible; value: stage.width; restoreMode: Binding.RestoreNone }
                             Binding on height { when: p1.visible; value: stage.pageHeight(p1); restoreMode: Binding.RestoreNone }
                             Component.onCompleted: { width = stage.width; height = stage.pageHeight(p1) } } } }
                Loader { id: l2; objectName: "pageLoader2"; active: !stage.deferPages
                         sourceComponent: Component { InpaintingPage { id: p2; visible: false; active: stage.current === 2; prompt: win.pagePrompt; consoleRef: consoleWindow
                             Binding on width { when: p2.visible; value: stage.width; restoreMode: Binding.RestoreNone }
                             Binding on height { when: p2.visible; value: stage.pageHeight(p2); restoreMode: Binding.RestoreNone }
                             Component.onCompleted: { width = stage.width; height = stage.pageHeight(p2) } } } }
                Loader { id: l3; objectName: "pageLoader3"; active: !stage.deferPages
                         sourceComponent: Component { MergingPage { id: p3; visible: false; active: stage.current === 3; prompt: win.pagePrompt; consoleRef: consoleWindow
                             Binding on width { when: p3.visible; value: stage.width; restoreMode: Binding.RestoreNone }
                             Binding on height { when: p3.visible; value: stage.pageHeight(p3); restoreMode: Binding.RestoreNone }
                             Component.onCompleted: { width = stage.width; height = stage.pageHeight(p3) } } } }
                Loader { id: l4; objectName: "pageLoader4"; active: !stage.deferPages
                         sourceComponent: Component { ExtraPage { id: p4; visible: false; active: stage.current === 4; prompt: win.pagePrompt; consoleRef: consoleWindow
                             Binding on width { when: p4.visible; value: stage.width; restoreMode: Binding.RestoreNone }
                             Binding on height { when: p4.visible; value: stage.pageHeight(p4); restoreMode: Binding.RestoreNone }
                             Component.onCompleted: { width = stage.width; height = stage.pageHeight(p4) } } } }
            }
            // the rest of the pages once the window has drawn its first frame
            Timer { id: makeRestTimer; interval: 1; onTriggered: stage.makeRest() }
            // ...and Settings' pages for the stage showing, quietly, once they are all made: its first opening was
            // the slowest (~140 ms; user, 2026-12-04: "make ui navigation ... faster")
            Timer {
                id: settingsPrebuild
                interval: 1500
                running: stage.allPagesMade
                onTriggered: if (!Theme.calm) { if (!settings.visible) settings.syncBuilt(); themePicker.prebuild() }
            }
            Connections {
                target: stage.deferPages && !stage.allPagesMade ? win : null
                function onFrameSwapped() { if (!makeRestTimer.running) makeRestTimer.start() }
            }

            function pageHeight(p) { return Math.max(stage.height, Math.ceil(p.requiredHeight || 0)) }

            function settle(p) { p.x = 0; p.opacity = 1 }

            function show(i, instant) {
                if (i === current || i < 0 || i >= pages.length) return
                switchAnim.complete()
                ensure(i)
                const from = current >= 0 ? loaders[current].item : null
                const to = loaders[i].item
                for (const p of pages) if (p && p !== from && p !== to) { p.visible = false; settle(p) }
                settle(to)
                tabs.currentIndex = i
                Shell.lastStage = i
                stageScroll.contentY = 0
                const dir = i > current ? 1 : -1
                current = i
                Beginner.reapply()         // v1 re-pins on every activation
                to.visible = true
                to.z = 1
                if (!from || instant) {
                    if (!win.userSized) Qt.callLater(win.fitToContent)
                    if (from) { from.visible = false; settle(from) }
                    return
                }
                settle(from)
                from.z = 0
                to.x = dir * width * 0.3
                to.opacity = 0
                outX = -dir * width * 0.2
                outPage = from
                inPage = to
                // The window refits to the new page first (a relayout of ~40-50 ms), THEN the slide: refit inside
                // it was a stall in its first frames (user, 2026-12-04: "switching stages feels quite sluggish")
                if (!win.userSized) Qt.callLater(stage.fitThenSlide)
                else switchAnim.start()
            }
            function fitThenSlide() {
                win.fitToContent()
                if (stage.inPage && stage.inPage.opacity < 1) switchAnim.start()
            }

            ParallelAnimation {
                id: switchAnim
                NumberAnimation { target: stage.inPage; property: "x"; to: 0; duration: Theme.dur(420); easing.type: Easing.OutCubic }
                NumberAnimation { target: stage.inPage; property: "opacity"; to: 1; duration: Theme.dur(320); easing.type: Easing.OutQuad }
                NumberAnimation { target: stage.outPage; property: "x"; to: stage.outX; duration: Theme.dur(420); easing.type: Easing.OutCubic }
                NumberAnimation { target: stage.outPage; property: "opacity"; to: 0; duration: Theme.dur(240); easing.type: Easing.OutQuad }
                onFinished: {
                    if (stage.outPage && stage.outPage !== stage.inPage) {
                        stage.outPage.visible = false
                        stage.settle(stage.outPage)
                    }
                }
            }
        }

        // ---- status bar (v1's shell status line) ------------------------------
        Rectangle {
            id: statusBar
            objectName: "statusBar"
            anchors.bottom: parent.bottom
            width: parent.width
            height: 24
            // under Liquid Glass no bar at all: the status sits on the backdrop, in the bare ground's ink
            // (user, 2026-12-03: "make this bottom gray bar invisible so you see the ready text over the background")
            color: Theme.liquid ? "transparent" : Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.04)
            Rectangle { z: -1; anchors.fill: parent; visible: Theme.bedAlpha > 0 && !Theme.liquid; color: Theme.bed }
            Rectangle { width: parent.width; height: 1; color: Theme.border; visible: !Theme.liquid }
            // a soft frosted band behind the text, in the backdrop's own colours, as behind the stage names (user,
            // 2026-12-21: "a frosted color matched background for the text on the bottom")
            FrostBand {
                id: statusFrost
                objectName: "statusFrost"
                x: statusText.x
                width: statusText.implicitWidth
                height: 14
                radius: 4
                fade: 14                          // clear of the Progress glass above
                anchors.verticalCenter: parent.verticalCenter
            }
            MorphLabel {
                id: statusText
                objectName: "statusText"
                // the ink its own spot asks for: groundInk goes by the TOP of the backdrop (dark text on a dark foot)
                readonly property color spotInk: Theme.inkAt(statusFrost.origin.x, statusFrost.origin.y,
                                                              statusFrost.width + 28, statusFrost.height + 28, "#000000", 0) || Theme.groundInk
                x: Theme.liquid ? 18 : 10
                anchors.verticalCenter: parent.verticalCenter
                text: win.runningStage ? win.runningStage.name + ": " + win.runningStage.ctl.status : "Ready"
                color: Theme.liquid ? Theme.alpha(spotInk, 0.92) : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                family: Theme.bodyFont
                pixelSize: 12
            }
            // the page's credit, opposite the status (user, 2026-12-22: H3's maker and his Ko-fi): {text, link, url}
            FrostBand {
                id: creditFrost
                active: credit.visible
                x: credit.x
                width: credit.width
                height: 14
                radius: 4
                fade: 14
                anchors.verticalCenter: parent.verticalCenter
            }
            Row {
                id: credit
                objectName: "pageCredit"
                readonly property var info: win.currentPage && win.currentPage.credit ? win.currentPage.credit : null
                readonly property color spotInk: Theme.inkAt(creditFrost.origin.x, creditFrost.origin.y,
                                                              creditFrost.width + 28, creditFrost.height + 28, "#000000", 0) || Theme.groundInk
                readonly property color ink: Theme.liquid ? spotInk : Theme.fgIn(statusBar)
                visible: info !== null && !autoConvertMode.visible
                         && statusText.x + statusText.implicitWidth + 24 < x      // a long status keeps the line
                anchors.right: parent.right
                anchors.rightMargin: Theme.liquid ? 18 : 10
                anchors.verticalCenter: parent.verticalCenter
                Text {
                    text: Tr.t(credit.info ? credit.info.text + "  \u00b7  " : "")
                    color: Theme.liquid ? Theme.alpha(credit.ink, 0.92) : Theme.fgMutedIn(statusBar)
                    font.family: Theme.bodyFont
                    font.pixelSize: 12
                }
                Text {
                    objectName: "pageCreditLink"
                    text: Tr.t(credit.info ? credit.info.link : "")
                    color: credit.ink
                    font.family: Theme.bodyFont
                    font.pixelSize: 12
                    font.underline: true
                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: Qt.openUrlExternally(credit.info.url) }
                }
            }
        }

        // v1's tabbed Console window, a window of its own (user, 2026-09-30)
        ConsoleWindow {
            id: consoleWindow
            stageIndex: stage.current
            owner: zoomRoot
        }

        // notifications drop in at the top centre, under the stage tabs (user, 2026-10-05)
        ToastHost {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: tabs.y + tabs.height + 10
            height: 420
            z: 100
        }

        PromptDialog { id: prompt; objectName: "prompt" }

        // Settings > Studio > Check for Updates (updater.py; user, 2026-09-30)
        UpdateDialog {
            id: updateDlg
            jobRunning: win.runningStage !== null
            onInstallRefused: (why) => prompt.ask({ title: "Can't install the update", message: why,
                                                    buttons: [{ text: "OK", code: 1, kind: "filled" }] })
        }

        // Settings > Studio > Models (models_controller.py; user, 2026-10-20)
        ModelsDialog {
            id: modelsDlg
            jobRunning: win.runningStage !== null
            onAskSignOut: (opts) => prompt.ask(opts)
            onAskLicence: (opts) => prompt.ask(opts)
        }

        // Auto Convert's Cinema mode (user, 2026-11-16; studio/autoconvert/controller.py): the simple mode
        // over every stage -- setup, the run, the finished scenes; Advanced settings in its drawer. Leaving it
        // never stops a run. (It replaced the first window, AutoConvertDialog.qml, deleted 2026-11-19.)
        // the accent as frosted glass while Cinema mode shows (Theme.glassAccent)
        Binding { target: Theme; property: "glassAccent"; value: autoConvertMode.visible }
        Binding { target: Theme; property: "glassBackdrop"; value: autoConvertMode.visible ? autoConvertMode.backdrop : null }
        // nothing under Cinema mode takes a click while it shows (a click on its theme button reached the
        // VRAM pill beneath, 2026-11-16); each comes back as it was when the mode closes
        Binding { target: tabs; property: "enabled"; value: false; when: autoConvertMode.visible; restoreMode: Binding.RestoreBindingOrValue }
        Binding { target: themePicker; property: "enabled"; value: false; when: autoConvertMode.visible; restoreMode: Binding.RestoreBindingOrValue }
        Binding { target: beginnerSwitch; property: "enabled"; value: false; when: autoConvertMode.visible; restoreMode: Binding.RestoreBindingOrValue }
        Binding { target: settingsButton; property: "enabled"; value: false; when: autoConvertMode.visible; restoreMode: Binding.RestoreBindingOrValue }
        Binding { target: bell; property: "enabled"; value: false; when: autoConvertMode.visible; restoreMode: Binding.RestoreBindingOrValue }
        Binding { target: vramPill; property: "enabled"; value: false; when: autoConvertMode.visible; restoreMode: Binding.RestoreBindingOrValue }
        Binding { target: tabRule; property: "enabled"; value: false; when: autoConvertMode.visible; restoreMode: Binding.RestoreBindingOrValue }
        Binding { target: stage; property: "enabled"; value: false; when: autoConvertMode.visible; restoreMode: Binding.RestoreBindingOrValue }
        Binding { target: statusBar; property: "enabled"; value: false; when: autoConvertMode.visible; restoreMode: Binding.RestoreBindingOrValue }
        AutoConvertMode {
            id: autoConvertMode
            anchors.fill: parent
            z: 50
            visible: typeof AutoConvert !== "undefined" && AutoConvert.simpleMode
            prompt: prompt
            onOpenModels: (key) => { if (key) Theme.modelsRequested(key); else modelsDlg.open() }
        }

        // Settings > Studio's last part (user, 2026-10-30): an action for each mouse side button
        Component {
            id: mouseButtonsPanel
            ColumnLayout {
                objectName: "mouseButtonsPanel"
                spacing: 10
                Text {
                    text: Tr.t("Mouse Side Buttons")
                    color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                    font.family: Theme.buttonFont
                    font.pixelSize: Theme.headingSize + 2
                    font.weight: Font.Bold
                    font.capitalization: Font.AllUppercase
                    font.letterSpacing: 0.8
                    Layout.topMargin: 10
                }
                Text {
                    text: Tr.t("In Splatting, with a clip in the preview, each side button of your mouse runs the action "
                          + "picked here, as a click on its button would. None: the button does nothing.")
                    color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                    font.family: Theme.bodyFont
                    font.pixelSize: Theme.smallSize + 1
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
                Repeater {
                    model: [{ label: "Back button (the rear one)", key: "mouseBackAction", name: "mouseBackDrop" },
                            { label: "Forward button (the front one)", key: "mouseForwardAction", name: "mouseForwardDrop" }]
                    RowLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 12
                        Text {
                            text: Tr.t(parent.modelData.label)
                            color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                            font.family: Theme.bodyFont
                            font.pixelSize: Theme.bodySize
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                        }
                        Dropdown {
                            objectName: parent.modelData.name
                            store: Shell; key: parent.modelData.key
                            model: Shell.mouseActions
                            measure: true; boxWidth: fitWidth
                        }
                    }
                }
            }
        }
        SettingsDialog {
            id: settings
            window: win
            // the stage showing first (Extra: its tool's own), then Studio and GPU
            // (user, 2026-10-10: the stage's section at the top, Studio under it)
            // manual: where its "Open the manual" link goes ("" the contents)
            sections: (stage.current >= 0 ? [{ name: win.stageNames[stage.current],
                                               menus: stage.pages[stage.current].stageMenus || [],
                                               extra: stage.pages[stage.current].settingsExtra || null,
                                               manual: win.manualAt(stage.current),
                                               manualName: win.manualName(stage.current) }] : []).concat(
                [{ name: "Studio", menus: [studioMenu], extra: mouseButtonsPanel, manual: "", manualName: "" }])
        }
    }

    // ---- drag and drop (user, 2026-10-25) ----------------------------------------
    // A folder or a file dragged from Explorer: the window takes the drag, and the
    // page's (or an open dialog's) DropZones show where it can go -- see FileDrop.
    FileDropArea {
        objectName: "fileDropArea"
        anchors.fill: parent
    }

    // ---- film grain (grain.py; user, 2026-09-28) ---------------------------------
    // One static tile over everything, one grain per SCREEN pixel (outside the
    // UI Scale zoom), never taking the mouse. The previews stay clean: the
    // window minus each GrainHole's rectangle is cut into bands of plain
    // rectangles, each showing the same window-aligned tile clipped to itself
    // (no layers, no effect: nothing extra in video memory). Popups and dialogs
    // sit above it, clean too. Nothing animates: while a job runs the holes are
    // looked at every 2 s, and pieces are only rebuilt when a hole has moved.
    Item {
        id: grainLayer
        objectName: "grainLayer"
        anchors.fill: parent
        z: 1000
        enabled: false
        visible: Theme.grainSource !== ""
        readonly property real dpr: win.screen ? win.screen.devicePixelRatio : 1
        property var holes: []          // [{x, y, w, h}] in this item
        // the window minus the holes, as rectangles
        readonly property var pieces: {
            const W = Math.ceil(width), H = Math.ceil(height)
            if (!holes.length) return [{ x: 0, y: 0, w: W, h: H }]
            const ys = [0, H]
            for (const h of holes) ys.push(Math.max(0, Math.min(H, h.y)), Math.max(0, Math.min(H, h.y + h.h)))
            const cuts = Array.from(new Set(ys)).sort((a, b) => a - b)
            const out = []
            for (let i = 0; i + 1 < cuts.length; ++i) {
                const y0 = cuts[i], y1 = cuts[i + 1]
                if (y1 <= y0) continue
                const spans = holes.filter(h => h.y < y1 && h.y + h.h > y0)
                                   .map(h => [Math.max(0, h.x), Math.min(W, h.x + h.w)])
                                   .sort((a, b) => a[0] - b[0])
                let x = 0
                for (const sp of spans) {
                    if (sp[0] > x) out.push({ x: x, y: y0, w: sp[0] - x, h: y1 - y0 })
                    x = Math.max(x, sp[1])
                }
                if (x < W) out.push({ x: x, y: y0, w: W - x, h: y1 - y0 })
            }
            return out
        }
        function refreshHoles() {
            const out = []
            for (const h of Theme.grainHoles) {
                if (!h || !h.visible || h.width <= 0 || h.height <= 0) continue
                const p = h.mapToItem(grainLayer, 0, 0)
                const q = h.mapToItem(grainLayer, h.width, h.height)
                let x0 = p.x, y0 = p.y, x1 = q.x, y1 = q.y
                if (h.clipTo) {
                    const cp = h.clipTo.mapToItem(grainLayer, 0, 0)
                    const cq = h.clipTo.mapToItem(grainLayer, h.clipTo.width, h.clipTo.height)
                    x0 = Math.max(x0, cp.x); y0 = Math.max(y0, cp.y); x1 = Math.min(x1, cq.x); y1 = Math.min(y1, cq.y)
                }
                if (x1 - x0 < 1 || y1 - y0 < 1) continue
                out.push({ x: Math.round(x0), y: Math.round(y0), w: Math.round(x1 - x0), h: Math.round(y1 - y0) })
            }
            if (JSON.stringify(out) !== JSON.stringify(holes)) holes = out
        }
        Timer {
            interval: Theme.calm ? 2000 : 200
            repeat: true
            running: grainLayer.visible && win.visible
            triggeredOnStart: true
            onTriggered: grainLayer.refreshHoles()
        }
        Repeater {
            model: grainLayer.pieces
            Item {
                required property var modelData
                objectName: "grainPiece"
                x: modelData.x; y: modelData.y; width: modelData.w; height: modelData.h
                clip: true
                Image {
                    objectName: "grainImage"
                    x: -parent.x; y: -parent.y           // the tile stays put across pieces
                    width: grainLayer.width * grainLayer.dpr
                    height: grainLayer.height * grainLayer.dpr
                    scale: 1 / grainLayer.dpr
                    transformOrigin: Item.TopLeft
                    fillMode: Image.Tile
                    smooth: false
                    source: Theme.grainSource
                }
            }
        }
    }

    // Nothing behind a popout takes a click (user, 2026-12-04: "theme selection on inpainting page clicking in front
    // of m2s selected m2s. make sure nothing can be selected behind popout windows"): while a modal shows, a press
    // that its own controls only watched (a passive grab) and let fall through ends here, above every page --
    // the popouts are in the window's overlay, over this, and keep their own clicks
    MouseArea {
        objectName: "modalCatcher"
        anchors.fill: parent
        z: 1001
        enabled: Theme.modalOpen
        visible: enabled
        acceptedButtons: Qt.AllButtons
        onWheel: (w) => { w.accepted = true }
    }
}
