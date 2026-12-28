import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects
import QtQuick.Layouts
import Studio
import "tips.js" as Tips

// Auto Convert's Cinema mode (user, 2026-11-16; studio/autoconvert/controller.py): Studio's simple mode.
// The stages and their settings are out of sight; the movie fills the window.
//   setup     Split: the movie's frame sharp on the left, its title on a frosted caption; a tall frosted panel
//             right -- For, Quality, Depth (Auto: the Auto 3D range), Convergence (Auto: Average / Hybrid /
//             Peak), Convert to 3D; every other setting in Advanced settings, a panel in the middle over the
//             blurred window
//   running   the scene being worked on fills the window: the progress, one line of words, the whole film
//             as a scene strip (a click opens a scene's card), Pause / Resume; a problem opens a sheet
//   finished  scenes in 3D on their own page, a carousel, reached by "View finished 3D scenes"
// Nothing moves on its own: values change only when the run's do (a redraw during a job costs it).
Item {
    id: page
    objectName: "autoConvertMode"
    property var ac: (typeof AutoConvert !== "undefined") ? AutoConvert : null
    property var prompt: null                   // Main's PromptDialog (Start Over asks first)
    signal openModels(string key)

    readonly property var o: ac ? ac.options : ({})
    readonly property bool running: !!ac && ac.view === "progress"
    readonly property string runState: ac ? ac.state : "idle"
    // no tips from the page while Advanced settings covers it (HoverTip.hostOff)
    readonly property bool tipsOff: advanced.visible || failedPop.visible
    // scenes failed and the movie isn't joined yet: asked about, once the page shows (user, 2026-12-27)
    readonly property bool askFailed: !!ac && ac.askFailed
    readonly property bool askNow: askFailed && visible
    onAskNowChanged: if (askNow) failedPop.open(); else failedPop.close()
    readonly property var facts: ac ? ac.runFacts : ({})
    // what the glass accent blurs (Theme.glassBackdrop): the frame behind everything
    readonly property Item backdrop: frame
    readonly property var scenes: ac ? ac.scenes : []
    readonly property bool trial: !!ac && ac.trialRun          // a test run on the page (its own folder, no join)
    property bool showFinished: false
    // Advanced settings open: everything here blurred, only a touch darker (user, 2026-11-16); the panel sits
    // in the window's overlay, over it, sharp. A still picture: drawn again only when something here changes.
    layer.enabled: advanced.visible || failedPop.visible
    layer.effect: MultiEffect {
        autoPaddingEnabled: false
        blurEnabled: true
        blurMax: 48
        blur: 0.9
        brightness: -0.06
    }
    onRunningChanged: if (!running) showFinished = false

    // the clicks, wheel and hover stop here: the stages under it are out of reach. A click that lands here -- on the
    // frame, nothing else taking it -- closes a scene's card (user, 2026-12-19: only the bar closed it); one on the
    // card's own empty parts leaves it open
    MouseArea {
        objectName: "sceneCardAway"
        anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.AllButtons
        onWheel: (w) => w.accepted = true
        onClicked: (m) => {
            if (page.picked < 0) return
            const p = card.mapFromItem(page, m.x, m.y)
            if (!card.visible || !card.contains(Qt.point(p.x, p.y))) page.picked = -1
        }
    }

    // ---- the keyboard (user, 2026-11-17): Space pauses / resumes, Esc closes what's open, the arrows walk the
    // strip (and the finished scenes), Enter converts. A text box being typed in keeps its keys.
    readonly property bool typing: {
        const f = page.Window.activeFocusItem
        return !!f && f.cursorPosition !== undefined && f.selectByMouse !== undefined
    }
    readonly property bool keysOn: page.visible && !page.typing
    Shortcut {
        objectName: "simpleKeySpace"
        sequences: ["Space"]
        enabled: page.keysOn && page.running && Theme.modals === 0
        onActivated: {
            if (page.runState === "running" || page.runState === "starting") page.ac.pause()
            else if (page.runState === "paused" || page.runState === "stopped") page.ac.resume()
        }
    }
    Shortcut {
        objectName: "simpleKeyEnter"
        sequences: ["Return", "Enter"]
        enabled: page.keysOn && !page.running && Theme.modals === 0 && convertButton.enabled
        onActivated: page.ac.convert()
    }
    Shortcut {
        objectName: "simpleKeyEscape"
        sequences: ["Escape"]
        enabled: page.visible
        onActivated: page.closeTop()
    }
    Shortcut {
        objectName: "simpleKeyLeft"
        sequences: ["Left"]
        enabled: page.keysOn && page.running && Theme.modals === 0
        onActivated: page.step(-1)
    }
    Shortcut {
        objectName: "simpleKeyRight"
        sequences: ["Right"]
        enabled: page.keysOn && page.running && Theme.modals === 0
        onActivated: page.step(1)
    }
    // the topmost thing open, closed: a menu or popup, the scene's card, the finished page, the blockers
    function closeTop() {
        for (const p of [moreMenu, recentPop, framePop, advanced].concat(page.popRefs))
            if (p && p.opened) { p.close(); return }
        if (page.picked >= 0) { page.picked = -1; return }
        if (page.showFinished) { page.showFinished = false; return }
        if (page.ac && page.ac.blockers.length) page.ac.dismissBlockers()
    }
    // the arrows: scene by scene along the strip, or through the finished scenes
    function step(by) {
        if (page.showFinished) {
            if (by < 0) carousel.decrementCurrentIndex(); else carousel.incrementCurrentIndex()
            return
        }
        const n = page.scenes.length
        if (!n) return
        if (page.picked < 0) {
            const now = page.scenes.findIndex(s => s.state === "now")
            page.picked = now >= 0 ? now : (by > 0 ? 0 : n - 1)
        } else {
            page.picked = Math.max(0, Math.min(n - 1, page.picked + by))
        }
    }
    // popups inside the pieces made more than once (the theme pill, the poster's menu), for Esc
    property var popRefs: []

    Connections {
        target: page.ac
        // the run's "needs you" is the page's own problem sheet here, not a toast as well
        function onMessage(kind, title, text) { if (page.visible && title !== "Auto Convert needs you") Theme.toast(kind, title, text) }
        function onOpenModels(key) { if (page.visible) page.openModels(key) }
        function onChooseFolder() { if (page.visible) projectPick.open() }
    }

    FolderPicker {
        id: moviePick
        objectName: "simpleMoviePicker"
        title: "The movie to convert"
        allowFiles: true
        fileTypes: ["mp4", "mkv", "mov", "avi", "m2ts", "ts", "webm"]
        currentFolder: page.o.source || ""
        onAccepted: page.ac.setOption("source", selectedPath.replace(/\\/g, "/"))
    }
    FolderPicker {
        id: posterPick
        objectName: "simplePosterPicker"
        title: "A picture for the movie's poster (Studio keeps its own copy)"
        allowFiles: true
        fileTypes: ["jpg", "jpeg", "png", "webp", "bmp"]
        currentFolder: page.o.source ? page.o.source.replace(/[^\/\\]*$/, "") : ""
        onAccepted: page.ac.choosePoster(selectedPath.replace(/\\/g, "/"))
    }
    FolderPicker {
        id: projectPick
        objectName: "simpleProjectPicker"
        title: "Project folder for the conversion"
        currentFolder: page.o.project_dir || ""
        onAccepted: page.ac.setOption("project_dir", selectedPath.replace(/\\/g, "/"))
    }

    // ---- pieces ----
    component Faint: Text { color: Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.bodyFont; font.pixelSize: 11 }
    component Body: Text { color: Theme.fgIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.bodyFont; font.pixelSize: 13 }
    component Strong: Text { color: Theme.fgIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.bodyFont; font.pixelSize: 13; font.weight: Font.DemiBold }
    component OnPicture: Text { color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 13 }
    // a panel of light frosted glass (user, 2026-11-16: "lighten up the back window behind the controls"):
    // the picture behind it blurred, a thin tint of the palette's surface over it so the words stay readable
    component Frost: Rectangle {
        id: frost
        property real glass: 0.5               // how much of the surface tint shows
        radius: 20
        color: "transparent"
        border.width: 1
        border.color: Qt.rgba(1, 1, 1, 0.12)
        // a medium blur, more than the frame's light one: the words never fight the picture (user, 2026-11-16)
        GlassFill { visible: !frostGlass.visible; radius: frost.radius; tint: Theme.surface; strength: frost.glass; blurAmount: 1.0; blurMax: 48 }   // medium
        // ...or Liquid Glass over the frame (Auto Mode's default, 2026-12-14): the same tint, half frosted
        LiquidGlass {
            id: frostGlass
            active: page.liquidOn
            backdropItem: page.liquidOn ? glassBack : null
            cornerSet: frost.radius
            tint: Theme.surface; tintAmount: frost.glass
            frostSet: 0.6
            z: -1
        }
    }

    // ======== backdrop: the movie's frame (soft behind the setup), the scene being worked on ========
    // the picture behind everything, in one item: what Auto Mode's Liquid Glass bends (glassBack)
    Item {
        id: backLayer
        objectName: "simpleBackLayer"
        anchors.fill: parent
        // the frame's colour as light behind the setup panel (2026-12-14, idea 2): the glass over it picks it up
        Rectangle {
            objectName: "simpleGlow"
            z: 10
            anchors.fill: parent
            visible: page.glow.a > 0.01 && !page.running
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.45; color: "transparent" }
                GradientStop { position: 1.0; color: Theme.alpha(page.glow, 0.32) }
            }
        }
        Rectangle { anchors.fill: parent; color: "#000000" }
        // The frame behind everything, lightly blurred always (user, 2026-11-16): the movie's in the setup, while
        // running the scene being worked on, the last one kept between scenes. The one before fades out over the new
        // one inside the same holder, so the fade is blurred too (Theme.dur: no fade while a stage is busy).
        Item {
            id: frameBox
            // the setup's frame is centred on the part the panel leaves (Split): it runs on under the panel, which
            // shows it blurred
            readonly property real shift: page.running ? 0 : setupPanel.width + 32
            x: -shift; y: 0
            width: page.width + shift; height: page.height
            Image {
                id: frame
                anchors.fill: parent
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
                cache: true
                readonly property string path: page.running && page.ac && page.ac.nowSource ? page.ac.nowSource : (page.o.source || "")
                // the most watchable frame once it's picked (frames.py, on a worker), the one 40 % in until then;
                // the setup's is sharp and large, so taller
                readonly property var picks: page.ac ? page.ac.backdropFrames : ({})
                readonly property int pickedFrame: path && picks[path] !== undefined ? picks[path] : -1
                // the setup page's slideshow (user, 2026-12-14: "animate the background frames in the setup page since no
                // job will be running there"): the picked frame first, then the movie's other best ones in turn, each
                // drifting -- a slow zoom toward a corner that changes every slide. Still (the picked frame, unzoomed)
                // whenever page.motionOn is off: a stage running, a run showing, Advanced open, the switch off.
                readonly property var slideFrames: {
                    const c = (page.ac && path ? page.ac.backdropChoices[path] : null) || []
                    return pickedFrame >= 0 ? [pickedFrame].concat(c.filter(f => f !== pickedFrame)) : c
                }
                property int slide: 0
                onPathChanged: slide = 0
                readonly property bool sliding: page.motionOn && slideFrames.length > 1
                readonly property int shownFrame: sliding ? slideFrames[slide % slideFrames.length] : pickedFrame
                source: path ? "image://clipthumb/h" + (page.running ? 720 : 1080) + "/" + (shownFrame >= 0 ? "f" + shownFrame + "/" : "")
                               + encodeURIComponent(path) : ""
                property url shown: ""
                readonly property var corners: [Item.TopLeft, Item.BottomRight, Item.TopRight, Item.BottomLeft, Item.Center]
                onStatusChanged: if (status === Image.Ready) {
                    if (shown.toString() && shown !== source) {
                        fadeOut.source = shown
                        fadeOut.transformOrigin = frame.transformOrigin
                        fadeOut.scale = frame.scale
                        fadeOut.opacity = 1
                        fadeAnim.restart()
                    }
                    fadeOut.depthUrl = page.depthUrls[String(frame.readyFrame)] || ""
                    shown = source
                    readyFrame = shownFrame
                    frame.drift()
                }
                property int readyFrame: -1          // the frame on screen (shownFrame is the one asked for)
                Parallax { objectName: "simpleParallax"; depthUrl: page.depthUrls[String(frame.readyFrame)] || "" }
                onSlidingChanged: drift()
                function drift() {
                    driftAnim.stop()
                    transformOrigin = corners[slide % corners.length]
                    scale = 1.0
                    if (sliding && !Theme.calm) driftAnim.start()
                }
                NumberAnimation on scale {
                    id: driftAnim
                    running: false
                    from: 1.0; to: 1.09
                    duration: 12000                  // a little past the slide's 9 s: never still before the next fades in
                    easing.type: Easing.InOutSine
                }
                Timer {
                    objectName: "simpleSlideTimer"
                    interval: 9000
                    repeat: true
                    running: frame.sliding
                    onTriggered: frame.slide++
                }
            }
            Image {
                id: fadeOut
                property url depthUrl: ""
                Parallax { depthUrl: fadeOut.depthUrl }
                anchors.fill: parent
                fillMode: Image.PreserveAspectCrop
                cache: true
                opacity: 0
                visible: opacity > 0
                // a slide fades in slower than a run's scene changes
                NumberAnimation { id: fadeAnim; target: fadeOut; property: "opacity"; to: 0; duration: Theme.dur(frame.sliding ? 1800 : 700); easing.type: Easing.InOutQuad }
            }
        }
        MultiEffect {
            anchors.fill: frameBox
            source: frameBox
            visible: frame.status === Image.Ready
            autoPaddingEnabled: false
            blurEnabled: true
            blurMax: 32
            blur: page.running ? 0.4 : 0.0           // light while running; the setup's frame is sharp (Split)
            brightness: page.running ? (page.showFinished ? -0.55 : 0) : 0
        }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                // the top shade helps white title text; over a bright top the text turns black and the shade goes
                GradientStop { position: 0.0; color: Qt.rgba(0, 0, 0, page.ac && page.ac.headerDark ? 0.0 : 0.55) }
                GradientStop { position: 0.3; color: "transparent" }
                GradientStop { position: 0.55; color: "transparent" }
                GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, page.running ? 0.88 : 0.3) }   // the setup's glass bar needs little
            }
        }
    }
    // Auto Mode's Liquid Glass (user, 2026-12-14: the default, even in Minimalist): sharp and soft copies of the
    // picture behind, as GlassBackdrop has, for the panels (LiquidGlass.backdropItem) and the big titles (GlassInk).
    // Drawn again only when the picture changes -- a scene a stage finishes, not a frame of a job.
    readonly property bool liquidOn: typeof Shell !== "undefined" && Shell.autoLiquidGlass
    // the setup page's moving frames (user, 2026-12-14): only while nothing runs -- no stage busy (Theme.calm), no run
    // on the page, Advanced (which blurs the page as a layer) shut
    readonly property bool motionOn: typeof Shell !== "undefined" && Shell.autoBackdropMotion && page.visible
                                     && !page.running && !page.showFinished && !Theme.calm && !advanced.visible
    onMotionOnChanged: if (page.ac) page.ac.setBackdropMotion(motionOn)
    // ---- the setup page's extras (user, 2026-12-14: "do 1, 2, 3, and 5"), all still unless motionOn ----
    // 1 depth parallax: each slideshow frame's depth (parallax.py), the pointer (smoothed) and a slow sway move it
    readonly property var depthUrls: page.ac && frame.path ? (page.ac.backdropDepths[frame.path] || ({})) : ({})
    HoverHandler { id: pagePointer; enabled: page.motionOn }
    property real px: pagePointer.hovered && width > 0 ? pagePointer.point.position.x / width : 0.5
    property real py: pagePointer.hovered && height > 0 ? pagePointer.point.position.y / height : 0.5
    Behavior on px { enabled: page.motionOn; SmoothedAnimation { velocity: 0.35 } }
    Behavior on py { enabled: page.motionOn; SmoothedAnimation { velocity: 0.35 } }
    property real sway: 0
    NumberAnimation on sway { from: 0; to: 6.2831853; duration: 20000; loops: Animation.Infinite; running: page.motionOn }
    readonly property vector2d parallax: page.motionOn
        ? Qt.vector2d((page.px - 0.5) * 0.018 + 0.005 * Math.sin(page.sway), (page.py - 0.5) * 0.010 + 0.0035 * Math.sin(2 * page.sway + 1))
        : Qt.vector2d(0, 0)
    // 2 colour glow: the shown frame's main colour (parallax.colours), fading from slide to slide; transparent = none
    readonly property color frameColor: {
        const m = page.ac && frame.path ? (page.ac.backdropColors[frame.path] || ({})) : ({})
        const c = m[String(frame.readyFrame)]
        return c && !page.running ? c : "transparent"
    }
    property color glow: frameColor
    Behavior on glow { ColorAnimation { duration: Theme.dur(1800) } }
    // 3 entrances: the panel slides in, the caption rises, the title's letters close up, the cards settle in turn --
    // when the page opens and when another movie comes in
    property int intro: 0
    onVisibleChanged: if (visible && !running) intro++
    property string introFor: ""
    Connections {
        target: frame
        function onPathChanged() { if (!page.running && frame.path && frame.path !== page.introFor) { page.introFor = frame.path; page.intro++ } }
    }
    onIntroChanged: { panelIntro.restart(); captionIntro.restart(); titleIntro.restart() }
    // the depth-shifted picture over a backdrop image (parallax.frag)
    component Parallax: ShaderEffect {
        property Item img: parent
        property url depthUrl: ""
        anchors.fill: parent
        visible: page.motionOn && depthImg.status === Image.Ready && img.status === Image.Ready && String(depthUrl) !== ""
        property var source: img
        property var depth: depthImg
        property vector2d offset: page.parallax
        property vector2d crop: {
            const iw = img.implicitWidth, ih = img.implicitHeight
            if (!(iw > 0 && ih > 0 && img.width > 0 && img.height > 0)) return Qt.vector2d(1, 1)
            const ra = (img.width / img.height) / (iw / ih)
            return ra < 1 ? Qt.vector2d(ra, 1) : Qt.vector2d(1, 1 / ra)
        }
        property real still: 0.3
        fragmentShader: "shaders/parallax.frag.qsb"
        Image { id: depthImg; visible: false; source: parent.depthUrl; asynchronous: true; cache: true }
    }
    Item {
        id: glassBack
        objectName: "simpleGlassBack"
        anchors.fill: parent
        readonly property alias sharp: glassSharp
        readonly property alias soft: glassSoft
        ShaderEffectSource { id: glassSharp; sourceItem: page.liquidOn ? backLayer : null; hideSource: false; visible: false }
        MultiEffect {
            id: glassBlur
            anchors.fill: parent
            visible: false
            source: page.liquidOn ? glassSharp : null
            blurEnabled: true; blur: 1.0; blurMax: 48
            autoPaddingEnabled: false
        }
        ShaderEffectSource {
            id: glassSoft
            sourceItem: page.liquidOn ? glassBlur : null
            hideSource: false; visible: false
            textureSize: Qt.size(Math.max(1, glassBack.width / 2), Math.max(1, glassBack.height / 2))
        }
    }

    // ======== Split (user, 2026-11-16; prototypes/autoconvert_mode/DesignSplit.qml): a film's page -- the
    // movie's frame sharp across the left, its title on a frosted caption, one tall frosted panel on the right
    // with every simple control and Convert. While a run shows, a glass bar on top instead (the name, the
    // movie, the colours, Enter Studio Mode). ========
    readonly property color barTint: "#1a1715"      // a dark glass in every palette: the words on it are white
    // ...with the frame's colour through it (idea 2, 2026-12-14): still dark, the words still white
    readonly property color barTintNow: page.glow.a > 0.01 ? Qt.tint(barTint, Theme.alpha(Qt.darker(page.glow, 2.2), 0.55)) : barTint
    component GlassBar: Item {
        property real radius: 22
        property real tintStrength: 0.26
        GlassFill { visible: !barGlass.visible; radius: parent.radius; tint: page.barTintNow; strength: parent.tintStrength; blurAmount: 1.0; blurMax: 48 }
        // Liquid Glass over the frame (Auto Mode's default, 2026-12-14): the bar's dark tint, its words white
        LiquidGlass {
            id: barGlass
            active: page.liquidOn
            backdropItem: page.liquidOn ? glassBack : null
            cornerSet: parent.radius
            tint: page.barTintNow; tintAmount: parent.tintStrength
            frostSet: 0.5
            ink: "#ffffff"
        }
        Rectangle { visible: !barGlass.visible; anchors.fill: parent; radius: parent.radius; color: "transparent"; border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.16) }
    }
    // Studio Mode's flat button glass (AccentButton's faceGlass; user, 2026-12-14: "make the pill shaped buttons the
    // same flat glass as we did in studio mode, same for the square settings buttons"), over Auto Mode's own backdrop:
    // frosted, no dome, no lens, no sheen, a thin rim; held, it lifts as the stage key does (the rim wider, a lens
    // curve, the fringes up). The picked card's glass is tinted with the accent, as a tonal button's.
    component FlatGlass: LiquidGlass {
        property bool held: false
        property bool lit: false
        property bool hot: false            // the pointer on it (the cards): part of the lift, and a shadow
        property real lift: Theme.calm ? 0 : held ? 1 : hot ? 0.35 : 0
        shadowSet: hot && !Theme.calm ? 0.42 : -1
        Behavior on lift { NumberAnimation { duration: Theme.dur(120); easing.type: Easing.OutCubic } }
        active: page.liquidOn
        backdropItem: page.liquidOn ? glassBack : null
        variant: "fieldRaised"
        margin: 8
        z: -1
        inkGuard: 0
        ink: "#ffffff"
        // the picked one a deeper accent (the theme's own over a bright frame washed its white words out)
        tint: lit ? Qt.darker(Theme.accent, 1.6) : "#000000"
        tintAmount: lit ? 0.55 : 0.24
        magnify: 0
        sheenSet: 0
        refraction: look.refraction * Theme.liquidBend * (1 - 0.3 * lift)
        bevel: look.bevel + 24 * lift
        curve: 0.45 * lift * Theme.liquidBend
        dispersion: look.dispersion + 0.3 * lift
    }
    component GlassPill: Rectangle {          // a small button on the glass
        id: gp
        property string text: ""
        property string glyph: ""
        signal clicked()
        implicitWidth: gpRow.implicitWidth + 26; implicitHeight: 30; radius: 15
        color: gpFace.visible ? "transparent" : gpTap.pressed ? Qt.rgba(1, 1, 1, 0.2) : gpHover.hovered ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(1, 1, 1, 0.08)
        border.width: gpFace.visible ? 0 : 1; border.color: Qt.rgba(1, 1, 1, gpHover.hovered ? 0.45 : 0.28)
        Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
        FlatGlass { id: gpFace; objectName: "simplePillGlass"; capsule: true; held: gpTap.pressed }
        Row {
            id: gpRow
            anchors.centerIn: parent
            spacing: 7
            Icon { visible: gp.glyph !== ""; anchors.verticalCenter: parent.verticalCenter; glyph: gp.glyph; size: 13; color: "#ffffff" }
            Text { anchors.verticalCenter: parent.verticalCenter; text: Tr.t(gp.text); color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 12 }
        }
        HoverHandler { id: gpHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { id: gpTap; onTapped: gp.clicked() }
    }
    // a checkbox on the glass
    component GlassCheck: Row {
        id: glassChk
        property string text: ""
        property bool checked: false
        signal toggled(bool on)
        spacing: 7
        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            width: 16; height: 16; radius: 4
            color: glassChk.checked ? Theme.alpha(Theme.accent, 0.85) : Qt.rgba(1, 1, 1, 0.08)
            border.width: 1; border.color: glassChk.checked ? Theme.alpha(Theme.accent, 1) : Qt.rgba(1, 1, 1, 0.45)
            Icon { anchors.centerIn: parent; visible: glassChk.checked; glyph: Theme.icon.check; size: 10; color: "#ffffff" }
        }
        Text { anchors.verticalCenter: parent.verticalCenter; text: Tr.t(glassChk.text); color: Qt.rgba(1, 1, 1, 0.9); font.family: Theme.bodyFont; font.pixelSize: 12 }
        HoverHandler { cursorShape: Qt.PointingHandCursor }
        TapHandler { onTapped: glassChk.toggled(!glassChk.checked) }
    }
    // a segmented choice on the glass
    component GlassSeg: Rectangle {
        id: gs
        property var model: []
        property int currentIndex: 0
        property var names: []                  // the segments' objectNames, if wanted
        signal activated(int index)
        implicitHeight: 32; radius: 16
        color: Qt.rgba(1, 1, 1, 0.07); border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.2)
        Row {
            x: 3; anchors.verticalCenter: parent.verticalCenter
            Repeater {
                model: gs.model
                Rectangle {
                    required property string modelData
                    required property int index
                    objectName: gs.names[index] || ""
                    readonly property bool on: index === gs.currentIndex
                    width: (gs.width - 6) / Math.max(1, gs.model.length); height: 26; radius: 13
                    color: on ? Theme.alpha(Theme.accent, 0.62) : segHover.hovered ? Qt.rgba(1, 1, 1, 0.1) : "transparent"
                    border.width: on ? 1 : 0; border.color: Theme.alpha(Theme.accent, 0.95)
                    Text { anchors.centerIn: parent; text: Tr.t(parent.modelData); color: "#ffffff"
                           font.family: Theme.bodyFont; font.pixelSize: 12; font.weight: parent.on ? Font.DemiBold : Font.Normal }
                    HoverHandler { id: segHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: gs.activated(index) }
                }
            }
        }
    }

    // ---- the colours: a simplified theme picker, without going to Studio mode (user, 2026-11-16) ----
    component Swatch: Rectangle {
        property var p
        property int size: 26
        width: size; height: size; radius: size / 2
        color: p ? p.bg : "black"
        border.width: 1
        border.color: Qt.rgba(1, 1, 1, 0.3)
        Rectangle {
            anchors.centerIn: parent
            width: parent.width * 0.5; height: width; radius: width / 2
            color: parent.p ? parent.p.accent : "white"
            border.width: 1
            border.color: Qt.rgba(0, 0, 0, 0.25)
        }
    }
    component ThemePill: Rectangle {
        id: themeButton
        objectName: "simpleTheme"
        // a small round button: the theme's swatch only, its accent circle inside (user, 2026-11-19: no name)
        width: 30; height: 30; radius: 15
        color: themeHover.hovered || themePop.opened ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(1, 1, 1, 0.08)
        border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.22)
        Swatch { anchors.centerIn: parent; p: Theme.p; size: 20 }
        HoverHandler { id: themeHover; cursorShape: Qt.PointingHandCursor }
        MouseArea { anchors.fill: parent; onClicked: themePop.opened ? themePop.close() : themePop.open() }
        // none while the swatches are open: the tip sits over their first row and took the click (2026-11-16)
        HoverTip { tip: themePop.opened ? "" : "The colours of the whole window. Every palette is here; Studio Mode's own picker has the glass and grain settings." }

        Component.onCompleted: page.popRefs = page.popRefs.concat([themePop])
        Popup {
            id: themePop
            objectName: "simpleThemePopup"
            // counted as a modal while open, as Studio's other popups are: the pages' own click handlers under
            // the mode (the VRAM pill's) stand down, so a click on a swatch never reaches them
            onVisibleChanged: Theme.modals = Math.max(0, Theme.modals + (visible ? 1 : -1))
            y: themeButton.height + 10
            x: themeButton.width - width
            padding: 16
            transformOrigin: Popup.TopRight
            enter: PopIn {}
            exit: PopOut {}
            background: Rectangle {
                PopupGrain { radius: 16 }
                radius: 16
                color: Theme.alpha(Theme.surface, 0.94)
                border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.14)
            }
            contentItem: Column {
                spacing: 10
                // Auto Mode's own Liquid Glass (user, 2026-12-14: on by default, whatever Studio Mode's look)
                Toggle {
                    objectName: "simpleLiquidGlass"
                    text: "Liquid Glass"
                    checked: page.liquidOn
                    onClicked: { const v = checked; checked = Qt.binding(() => page.liquidOn); Shell.autoLiquidGlass = v }
                    HoverTip { tip: "Auto Mode's panels as liquid glass over the movie, and its big titles as glass letters. On by default, in Minimalist too." }
                }
                Toggle {
                    objectName: "simpleBackdropMotion"
                    text: "Moving frames"
                    checked: typeof Shell !== "undefined" && Shell.autoBackdropMotion
                    onClicked: { const v = checked; checked = Qt.binding(() => typeof Shell !== "undefined" && Shell.autoBackdropMotion); Shell.autoBackdropMotion = v }
                    HoverTip { tip: "Before a conversion, the movie's best frames in turn behind the setup, each drifting slowly. Always still while a stage or a conversion is running." }
                }
                Repeater {
                    model: [{ title: "Dark", dark: true }, { title: "Light", dark: false }]
                    Column {
                        id: group
                        required property var modelData
                        readonly property var items: Theme.palettes.map((p, i) => ({ p: p, i: i })).filter(x => !!x.p.isDark === group.modelData.dark)
                        visible: items.length > 0
                        spacing: 6
                        Text { text: Tr.t(group.modelData.title); color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.bodyFont; font.pixelSize: 11 }
                        Flow {
                            width: Math.min(8, group.items.length) * 38
                            spacing: 8
                            Repeater {
                                model: group.items
                                Item {
                                    id: pick
                                    required property var modelData
                                    readonly property bool current: modelData.i === Theme.index
                                    objectName: "simpleThemeSwatch_" + modelData.i
                                    width: 30; height: 30
                                    Rectangle {
                                        anchors.centerIn: parent
                                        width: 32; height: 32; radius: 16
                                        color: "transparent"
                                        border.width: pick.current ? 2 : 0
                                        border.color: Theme.accent
                                    }
                                    Swatch { anchors.centerIn: parent; p: pick.modelData.p; size: 26 }
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: Theme.setPalette(pick.modelData.i)
                                    }
                                    HoverTip { tip: pick.modelData.p.name }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    component StudioModePill: GlassPill {
        objectName: "simpleStudioMode"
        text: "Enter Studio Mode"
        onClicked: page.ac.setSimpleMode(false)
        HoverTip { tip: "Back to Studio: every stage and setting. A run goes on; Switch to Auto Mode (top right) brings you back to it." }
    }

    // ---- while a run shows: the top bar ----
    // no glass bar any more (user, 2026-11-17): the name, Auto Mode's tips and the pills straight on the film,
    // over the frame's top shade
    Item {
        id: topBar
        objectName: "simpleTopBar"
        visible: page.running
        x: 16; y: 44
        width: page.width - 32; height: 96
        Text {
            id: runName
            objectName: "simpleName"
            x: 24; anchors.verticalCenter: parent.verticalCenter
            text: Tr.t("STEREOCRAFTER STUDIO 2")       // the 2 (user, 2026-12-14), as the caption's
            // black over a light top of the frame, as the window's caption (user, 2026-12-19)
            color: page.ac && page.ac.titleDark ? "#141414" : "#ffffff"
            font.family: Theme.headingFont; font.pixelSize: 15; font.letterSpacing: 3; font.weight: Font.DemiBold
            Behavior on color { ColorAnimation { duration: Theme.dur(400) } }
        }
        // Auto Mode's tips, one at a time, where the title was (user, 2026-11-17): small, held a minute while a
        // stage works (TipTicker: one redraw a minute then)
        TipTicker {
            id: runTips
            objectName: "simpleTips"
            visible: typeof Shell === "undefined" || Shell.showTips
            // the space between the name and the pills, the tip centred in it; a long one on two lines
            readonly property real freeLeft: runName.x + runName.width + 28
            readonly property real freeRight: topRight.x - 28
            readonly property real room: Math.max(120, freeRight - freeLeft)
            width: Math.min(room, contentWidth + 2)
            x: freeLeft + (room - width) / 2
            anchors.verticalCenter: parent.verticalCenter
            wrap: true
            tips: Tips.forStage("autoconvert")
            textColor: Qt.rgba(1, 1, 1, 0.82)
            badgeColor: Theme.accentInk
            textSize: 12
            outline: true
            backing: true
        }
        Row {
            id: topRight
            anchors.right: parent.right; anchors.rightMargin: 20
            anchors.verticalCenter: parent.verticalCenter
            spacing: 12
            // no theme picker while a run shows (user, 2026-11-17): it's on the setup page
            StudioModePill { anchors.verticalCenter: parent.verticalCenter }
        }
    }

    // ======================================== 1. setup ========================================
    readonly property bool resumable: !!ac && ac.canResume && (ac.resumeSummary.state || "") !== "finished"
    // the convergence mode Auto goes back to when it's ticked again
    property string lastAutoMode: "Hybrid"
    Connections {
        target: page.ac
        function onOptionsChanged() {
            if (page.o.convergence_mode && page.o.convergence_mode !== "Fixed") page.lastAutoMode = page.o.convergence_mode
            page.syncRange()
        }
    }
    // the Auto 3D range follows the options: assigned on each change, so a drag never fights a binding
    function syncRange() {
        if (!ac) return
        range.setValues(Number(o.auto_min), Number(o.auto_max))
    }
    Component.onCompleted: syncRange()

    // the name, top left over the picture
    Text {
        objectName: "simpleName"
        visible: !page.running
        x: 26; y: 13
        text: Tr.t("STEREOCRAFTER STUDIO 2")           // the 2 (user, 2026-12-14), as the caption's
        // black over a light top of the frame, as the window's caption (user, 2026-12-19)
        color: page.ac && page.ac.titleDark ? "#141414" : "#ffffff"
        font.family: Theme.headingFont; font.pixelSize: 13; font.letterSpacing: 3; font.weight: Font.DemiBold
        Behavior on color { ColorAnimation { duration: Theme.dur(400) } }
    }

    // ---- the caption over the frame: the movie ----
    GlassBar {
        id: captionBox
        objectName: "simpleCaption"
        visible: !page.running
        transform: Translate { id: captionIn }
        SequentialAnimation {
            id: captionIntro
            PropertyAction { target: captionBox; property: "opacity"; value: Theme.calm ? 1 : 0 }
            PropertyAction { target: captionIn; property: "y"; value: Theme.calm ? 0 : 40 }
            PauseAnimation { duration: Theme.dur(140) }
            ParallelAnimation {
                NumberAnimation { target: captionBox; property: "opacity"; to: 1; duration: Theme.dur(600); easing.type: Easing.OutCubic }
                NumberAnimation { target: captionIn; property: "y"; to: 0; duration: Theme.dur(800); easing.type: Easing.OutCubic }
            }
        }
        radius: 20
        tintStrength: 0.3
        x: 24; width: setupPanel.x - 48
        height: captionRow.implicitHeight + 48
        y: page.height - 24 - height
        readonly property var info: page.ac ? page.ac.movieInfo : ({})
        RowLayout {
            id: captionRow
            x: 24; y: 24; width: parent.width - 48
            spacing: 22

        // ---- the poster: Studio's own copy (the file's cover art, or the user's picture) ----
        Item {
            id: posterBox
            objectName: "simplePoster"
            visible: !!page.o.source
            Layout.alignment: Qt.AlignTop
            implicitWidth: 132; implicitHeight: 198
            Rectangle {
                anchors.fill: parent; radius: 10
                visible: !captionBox.info.poster
                color: posterHover.hovered ? Qt.rgba(1, 1, 1, 0.12) : Qt.rgba(1, 1, 1, 0.06)
                border.width: 1; border.color: Qt.rgba(1, 1, 1, posterHover.hovered ? 0.5 : 0.24)
                Column {
                    anchors.centerIn: parent; spacing: 8
                    Icon { anchors.horizontalCenter: parent.horizontalCenter; glyph: Theme.icon.add; size: 18; color: "#ffffff" }
                    Text { anchors.horizontalCenter: parent.horizontalCenter; text: Tr.t("Add a poster"); color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 12 }
                }
            }
            Image {
                objectName: "simplePosterImage"
                anchors.fill: parent
                visible: !!captionBox.info.poster
                source: captionBox.info.poster || ""
                fillMode: Image.PreserveAspectCrop
                asynchronous: true; cache: false
            }
            Rectangle {              // its frame, and "Change" while hovered
                anchors.fill: parent; radius: 2; color: "transparent"
                visible: !!captionBox.info.poster
                border.width: 1; border.color: Qt.rgba(1, 1, 1, posterHover.hovered ? 0.6 : 0.2)
                Rectangle {
                    visible: posterHover.hovered
                    anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 1 }
                    height: 28; color: Qt.rgba(0, 0, 0, 0.6)
                    Text { anchors.centerIn: parent; text: Tr.t("Change"); color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 12 }
                }
            }
            HoverHandler { id: posterHover; cursorShape: Qt.PointingHandCursor }
            TapHandler { onTapped: captionBox.info.poster || captionBox.info.fileHasPoster ? posterMenu.open() : posterPick.open() }
            HoverTip { tip: "The movie's poster. Studio keeps its own copy, so it stays even if the picture or the movie file moves." }

            Component.onCompleted: page.popRefs = page.popRefs.concat([posterMenu])
            Popup {
                id: posterMenu
                objectName: "simplePosterMenu"
                onVisibleChanged: Theme.modals = Math.max(0, Theme.modals + (visible ? 1 : -1))
                x: 0; y: -height - 10
                padding: 8
                background: Item {
                    GlassFill { radius: 14; tint: page.barTint; strength: 0.6; blurAmount: 1.0; blurMax: 48 }
                    Rectangle { anchors.fill: parent; radius: 14; color: "transparent"; border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.2) }
                }
                contentItem: Column {
                    spacing: 2
                    Repeater {
                        model: [
                            { text: "Choose a picture…", on: true, act: "choose" },
                            { text: "Use the one in the movie file", on: !!captionBox.info.fileHasPoster && captionBox.info.posterFrom !== "file", act: "file" },
                            { text: "Remove poster", on: !!captionBox.info.poster, act: "remove" }
                        ]
                        Rectangle {
                            required property var modelData
                            visible: modelData.on
                            width: 230; height: visible ? 32 : 0; radius: 8
                            color: rowHover.hovered ? Qt.rgba(1, 1, 1, 0.12) : "transparent"
                            Text { x: 12; anchors.verticalCenter: parent.verticalCenter; text: Tr.t(parent.modelData.text)
                                   color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 13 }
                            HoverHandler { id: rowHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler {
                                onTapped: {
                                    posterMenu.close()
                                    if (parent.modelData.act === "choose") posterPick.open()
                                    else if (parent.modelData.act === "file") page.ac.usePosterFromFile()
                                    else page.ac.removePoster()
                                }
                            }
                        }
                    }
                }
            }
        }

        ColumnLayout {
            id: captionCol
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            spacing: 4
            Text {
                text: Tr.t(!page.o.source ? "Drop a video here, or choose one: Studio finds its scenes and does the rest."
                      : page.resumable ? "Paused part-way" : "Ready to convert to 3D")
                color: Qt.rgba(1, 1, 1, 0.82); font.family: Theme.bodyFont; font.pixelSize: 12
            }
            // a long title fits at the smallest window too (user, 2026-11-17): Qt's fontSizeMode gives way to elide,
            // so the size is worked out here -- one line, shrunk as far as TITLE_ONE; then two lines at the size that
            // fits them (down to TITLE_TWO); "…" only past that
            TextMetrics {
                id: titleMetrics
                font.family: Theme.bodyFont; font.weight: Font.DemiBold; font.pixelSize: 100; font.letterSpacing: 0.6
                text: Tr.t(title.text.toUpperCase())
            }
            Text {
                id: title
                objectName: "simpleTitle"
                Layout.fillWidth: true
                // the room it has, from the caption's own width (its own width follows its size: a binding loop)
                readonly property real room: captionRow.width - (posterBox.visible ? posterBox.implicitWidth + captionRow.spacing : 0)
                readonly property real base: Math.max(26, Math.min(40, room / 14))
                // the title's width on one line at 1 px (the metrics are taken at 100 px); a little room kept
                readonly property real perPx: titleMetrics.advanceWidth / 100 * 1.04
                readonly property real oneLine: perPx > 0 ? Math.min(base, room / perPx) : base
                readonly property bool twoLines: oneLine < 24
                // two lines hold about twice the width, less what a word that won't split leaves at the end
                readonly property real twoLine: perPx > 0 ? Math.min(base, 2 * room * 0.88 / perPx) : base
                text: Tr.t(page.ac && page.ac.movieTitle ? page.ac.movieTitle : "Choose a movie")
                color: "#ffffff"; font.family: Theme.bodyFont; font.weight: Font.DemiBold
                font.pixelSize: Math.floor(twoLines ? Math.max(20, twoLine) : oneLine)
                font.letterSpacing: 0.6
                font.capitalization: Font.AllUppercase
                wrapMode: twoLines ? Text.WordWrap : Text.NoWrap
                maximumLineCount: 2
                lineHeight: 1.05
                elide: Text.ElideRight
                // glass letters over the frame (user, 2026-12-14: the big text as liquid glass)
                layer.enabled: page.liquidOn
                layer.effect: GlassInk { backdrop: backLayer }
                // 3: the letters close up as they fade in
                SequentialAnimation {
                    id: titleIntro
                    PropertyAction { target: title; property: "opacity"; value: Theme.calm ? 1 : 0 }
                    PropertyAction { target: title; property: "font.letterSpacing"; value: Theme.calm ? 0.6 : 9 }
                    PauseAnimation { duration: Theme.dur(300) }
                    ParallelAnimation {
                        NumberAnimation { target: title; property: "opacity"; to: 1; duration: Theme.dur(700); easing.type: Easing.OutCubic }
                        NumberAnimation { target: title; property: "font.letterSpacing"; to: 0.6; duration: Theme.dur(1100); easing.type: Easing.OutQuart }
                    }
                }
            }
            Text {
                objectName: "simpleFacts"
                Layout.fillWidth: true
                elide: Text.ElideRight
                visible: !!page.o.source
                text: Tr.t(!page.o.source ? " "
                      : page.ac.shapesState === "looking" ? "Looking through the movie…"
                      : (page.ac.movieFacts || " "))
                color: Qt.rgba(1, 1, 1, 0.75); font.family: Theme.bodyFont; font.pixelSize: 12
            }
            // a light description from Wikipedia (user, 2026-11-16), and the credit its licence asks for
            Text {
                objectName: "simpleDescription"
                visible: text !== ""
                Layout.fillWidth: true; Layout.topMargin: 8
                wrapMode: Text.Wrap; maximumLineCount: 4; elide: Text.ElideRight
                text: Tr.t(captionBox.info.description || "")
                color: Qt.rgba(1, 1, 1, 0.88); font.family: Theme.bodyFont; font.pixelSize: 13; lineHeight: 1.15
            }
            Text {
                objectName: "simpleWikiCredit"
                visible: !!captionBox.info.url || !!captionBox.info.looking
                text: Tr.t(captionBox.info.looking ? "Looking the movie up…" : "From Wikipedia (CC BY-SA)")
                color: Qt.rgba(1, 1, 1, wikiHover.hovered ? 0.95 : 0.55); font.family: Theme.bodyFont; font.pixelSize: 11
                font.underline: !captionBox.info.looking
                HoverHandler { id: wikiHover; enabled: !!captionBox.info.url; cursorShape: Qt.PointingHandCursor }
                TapHandler { enabled: !!captionBox.info.url; onTapped: Qt.openUrlExternally(captionBox.info.url) }
            }
            RowLayout {
                Layout.topMargin: 10
                Layout.fillWidth: true
                spacing: 10
                GlassPill {
                    objectName: "simpleChooseMovie"
                    glyph: Theme.icon.folder
                    text: page.o.source ? "Change movie" : "Choose a movie…"
                    onClicked: moviePick.open()
                }
                // the movies picked lately (user, 2026-11-17)
                GlassPill {
                    id: recentPill
                    objectName: "simpleRecent"
                    visible: page.otherRecent.length > 0
                    glyph: Theme.icon.file
                    text: "Recent"
                    onClicked: recentPop.opened ? recentPop.close() : recentPop.open()
                }
                GlassPill {
                    objectName: "simplePlayOriginal"
                    visible: !!page.o.source
                    glyph: Theme.icon.play
                    text: "Play the original"
                    onClicked: page.ac.openPath(page.o.source)
                }
                Item { Layout.fillWidth: true }
                // the backdrop's other good frames, to switch to (user, 2026-11-16); a quiet pill (2026-11-17)
                GlassPill {
                    id: frameTip
                    objectName: "simpleOtherFrames"
                    visible: !!page.o.source
                    glyph: Theme.icon.picture
                    text: "Other frames"
                    onClicked: framePop.opened ? framePop.close() : framePop.open()
                    HoverTip { tip: framePop.opened ? "" : "Don't like this frame? Pick another good one from the movie." }
                }
            }
        }
        }

        // ---- the movies picked lately: a click takes one (user, 2026-11-17) ----
        Popup {
            id: recentPop
            objectName: "simpleRecentPopup"
            onVisibleChanged: Theme.modals = Math.max(0, Theme.modals + (visible ? 1 : -1))
            x: 0
            y: -height - 12
            width: 420
            padding: 10
            background: Item {
                GlassFill { radius: 16; tint: page.barTint; strength: 0.6; blurAmount: 1.0; blurMax: 48 }
                Rectangle { anchors.fill: parent; radius: 16; color: "transparent"; border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.2) }
            }
            contentItem: Column {
                spacing: 2
                Text { leftPadding: 8; bottomPadding: 4; text: Tr.t("Recent movies"); color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 13; font.weight: Font.DemiBold }
                Repeater {
                    model: recentPop.opened ? page.otherRecent : []
                    Rectangle {
                        required property var modelData
                        required property int index
                        objectName: "simpleRecent_" + index
                        width: 400; height: 46; radius: 10
                        color: rowHover.hovered && modelData.here ? Qt.rgba(1, 1, 1, 0.12) : "transparent"
                        Column {
                            x: 10; width: parent.width - 46; anchors.verticalCenter: parent.verticalCenter
                            Text { width: parent.width; elide: Text.ElideRight; text: Tr.t(modelData.title)
                                   color: Qt.rgba(1, 1, 1, modelData.here ? 1 : 0.5); font.family: Theme.bodyFont; font.pixelSize: 13 }
                            Text { width: parent.width; elide: Text.ElideMiddle
                                   text: Tr.t(modelData.here ? modelData.path : "Not there any more  ·  " + modelData.path)
                                   color: Qt.rgba(1, 1, 1, 0.55); font.family: Theme.bodyFont; font.pixelSize: 11 }
                        }
                        HoverHandler { id: rowHover; cursorShape: modelData.here ? Qt.PointingHandCursor : Qt.ArrowCursor }
                        TapHandler { enabled: modelData.here; onTapped: { page.ac.setOption("source", modelData.path); recentPop.close() } }
                        IconButton {
                            anchors.right: parent.right; anchors.rightMargin: 6; anchors.verticalCenter: parent.verticalCenter
                            iconGlyph: Theme.icon.close; size: 24
                            onClicked: page.ac.forgetRecent(modelData.path)
                            HoverTip { tip: "Take it off this list" }
                        }
                    }
                }
            }
        }

        // ---- the movie's other good frames: a click puts one behind everything ----
        Popup {
            id: framePop
            objectName: "simpleFramePopup"
            onVisibleChanged: Theme.modals = Math.max(0, Theme.modals + (visible ? 1 : -1))
            onOpened: if (choices.length === 0 && page.ac) page.ac.pickBackdrop()   // none yet: look now
            readonly property string path: page.o.source || ""
            readonly property var choices: page.ac && path ? (page.ac.backdropChoices[path] || []) : []
            x: captionBox.width - width
            y: -height - 12
            padding: 16
            transformOrigin: Popup.BottomRight
            enter: PopIn {}
            exit: PopOut {}
            background: Item {
                GlassFill { radius: 18; tint: page.barTint; strength: 0.55; blurAmount: 1.0; blurMax: 48 }
                Rectangle { anchors.fill: parent; radius: 18; color: "transparent"; border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.2) }
            }
            contentItem: Column {
                spacing: 10
                Text { text: Tr.t("Other frames from the movie"); color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 13; font.weight: Font.DemiBold }
                Text {
                    visible: framePop.choices.length === 0
                    text: Tr.t("Looking for good frames…")
                    color: Qt.rgba(1, 1, 1, 0.7); font.family: Theme.bodyFont; font.pixelSize: 12
                }
                Grid {
                    columns: 3; spacing: 10
                    Repeater {
                        model: framePop.opened ? framePop.choices : []
                        Rectangle {
                            id: tile
                            required property var modelData
                            required property int index
                            objectName: "simpleFrameChoice_" + index
                            readonly property bool current: modelData === frame.pickedFrame
                            width: 192; height: 108; radius: 10; clip: true
                            color: Qt.rgba(0, 0, 0, 0.4)
                            border.width: current ? 2 : 1
                            border.color: current ? Theme.accent : Qt.rgba(1, 1, 1, tileHover.hovered ? 0.6 : 0.2)
                            Image {
                                anchors.fill: parent; anchors.margins: tile.current ? 2 : 1
                                fillMode: Image.PreserveAspectCrop; asynchronous: true; cache: true
                                source: "image://clipthumb/h180/f" + tile.modelData + "/" + encodeURIComponent(framePop.path)
                            }
                            Text {
                                visible: tile.index === 0
                                anchors { left: parent.left; bottom: parent.bottom; margins: 6 }
                                text: Tr.t("Studio's pick"); color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 11
                                style: Text.Outline; styleColor: Qt.rgba(0, 0, 0, 0.6)
                            }
                            HoverHandler { id: tileHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: { page.ac.chooseBackdrop(framePop.path, tile.modelData); framePop.close() } }
                        }
                    }
                }
            }
        }
    }

    // ---- the panel: every simple control ----
    component Heading: Text { color: Qt.rgba(1, 1, 1, 0.92); font.family: Theme.bodyFont; font.pixelSize: 13; font.weight: Font.DemiBold }
    component Small: Text { color: Qt.rgba(1, 1, 1, 0.66); font.family: Theme.bodyFont; font.pixelSize: 11 }
    // a VR headset, drawn: the visor with its two lenses and the nose cut, the strap out to the sides
    component VRIcon: Item {
        width: 34; height: 20
        Rectangle { x: 0; y: 7; width: 34; height: 3; radius: 1.5; color: Qt.rgba(1, 1, 1, 0.55) }
        Rectangle {
            x: 4; y: 1; width: 26; height: 18; radius: 6; color: "#ffffff"
            Rectangle { x: 4; y: 5; width: 7; height: 7; radius: 3.5; color: "#3a3532" }
            Rectangle { x: 15; y: 5; width: 7; height: 7; radius: 3.5; color: "#3a3532" }
            Rectangle { x: 10; y: 13; width: 6; height: 6; radius: 1; rotation: 45; color: "#3a3532" }
        }
    }
    component Meter: Row {
        property int level: 1
        spacing: 3
        Repeater { model: 3; Rectangle { required property int index; width: 6; height: 14; radius: 2
                   color: index < parent.level ? "#ffffff" : Qt.rgba(1, 1, 1, 0.25) } }
    }
    // a small card: a name and a line under it (the 3D output choices)
    // The Convergence and Depth popups' picture (relief.py; user, 2026-11-17: "have the convergence and depth
    // strength be connected"): the frame in 3D at `depth` (the two relief.DEPTH_LEVELS pictures either side of it,
    // blended in the shader) with the glass SCREEN at `conv` -- the plane slides through the relief as deep as the
    // Depth setting, and the relief deepens about the plane where Convergence puts it. Only uniforms change.
    component ReliefView: Item {
        id: rv
        property var info: ({})
        property real depth: 30            // disparity
        property real conv: 0.5
        readonly property var levels: info.depths || []
        readonly property bool ready: info.state === "ready" && levels.length > 1
                                      && (info.quads || []).length === levels.length
        // `depth` as a place among the levels: 2.4 = 40 % of the way from the third to the fourth
        readonly property real at: {
            const l = levels
            if (l.length < 2 || depth <= l[0]) return 0
            for (let i = 1; i < l.length; ++i)
                if (depth <= l[i]) return i - 1 + (depth - l[i - 1]) / (l[i] - l[i - 1])
            return l.length - 1
        }
        readonly property int lo: Math.max(0, Math.min(levels.length - 2, Math.floor(at)))
        readonly property real blend: Math.max(0, Math.min(1, at - lo))
        // the provider's address of picture `kind` at level `n`: "" until the pictures are there (a binding
        // may run while `ready` and the key disagree: never ask for a bare "depth/6")
        function src(kind, n) { return ready && info.key ? "image://relief/" + info.key + "/" + kind + "/" + n : "" }
        // a plane corner at `conv` in level `n`'s quads (STEPS x 4 x (x, y), 0..1 of the picture)
        function cornerIn(n, k) {
            const q = info.quads[n]
            const steps = q.length / 8, f = Math.max(0, Math.min(1, conv)) * (steps - 1)
            const a = Math.floor(f), b = Math.min(steps - 1, a + 1), t = f - a
            return Qt.point(q[a * 8 + k * 2] * (1 - t) + q[b * 8 + k * 2] * t,
                            q[a * 8 + k * 2 + 1] * (1 - t) + q[b * 8 + k * 2 + 1] * t)
        }
        // ...and between the two levels, as the pictures are
        function corner(k) {
            if (!ready) return Qt.point(0, 0)
            const a = cornerIn(lo, k), b = cornerIn(lo + 1, k)
            return Qt.point(a.x + (b.x - a.x) * blend, a.y + (b.y - a.y) * blend)
        }
        Image { id: rvColorA; visible: false; smooth: true; source: rv.src("depth", rv.lo) }
        Image { id: rvLevelA; visible: false; smooth: false; source: rv.src("level", rv.lo) }
        Image { id: rvColorB; visible: false; smooth: true; source: rv.src("depth", (rv.lo + 1)) }
        Image { id: rvLevelB; visible: false; smooth: false; source: rv.src("level", (rv.lo + 1)) }
        ShaderEffect {
            objectName: "reliefShader"
            anchors.fill: parent
            visible: rv.ready
            property variant colorA: rvColorA
            property variant levelA: rvLevelA
            property variant colorB: rvColorB
            property variant levelB: rvLevelB
            property real conv: rv.conv
            property real blend: rv.blend
            property point texel: Qt.point(1 / 720, 1 / 400)
            property vector4d accent: Qt.vector4d(Theme.accent.r, Theme.accent.g, Theme.accent.b, 1)
            property vector4d glass: Qt.vector4d(0.88, 0.91, 0.95, 0.30)
            property point q0: rv.corner(0)
            property point q1: rv.corner(1)
            property point q2: rv.corner(2)
            property point q3: rv.corner(3)
            fragmentShader: "shaders/relief.frag.qsb"
        }
        Text {
            visible: rv.ready
            readonly property point at: rv.corner(0)
            x: at.x * rv.width + 6; y: at.y * rv.height - height - 2
            text: Tr.t("SCREEN"); color: "#ffffff"; opacity: 0.85
            font.family: Theme.headingFont; font.pixelSize: 11; font.letterSpacing: 1; font.weight: Font.DemiBold
        }
        Text {
            visible: !rv.ready
            anchors.centerIn: parent; width: parent.width - 40
            horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap
            text: Tr.t(rv.info.note || "The 3D picture comes with a movie.")
            color: Qt.rgba(1, 1, 1, 0.7); font.family: Theme.bodyFont; font.pixelSize: 13
        }
    }
    component SmallCard: Rectangle {
        id: smallCard
        property string title: ""
        property string sub: ""
        property bool on: false
        property bool open: false          // a group whose formats show under it: an accent line along its foot
        signal picked()
        implicitWidth: 80
        height: 36; radius: 10
        color: smallFace.visible ? "transparent" : on ? Theme.alpha(Theme.accent, 0.45) : smallHover.hovered ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(1, 1, 1, 0.08)
        border.width: smallFace.visible ? (on ? 1.5 : 0) : 1; border.color: on ? Theme.alpha(Theme.accent, 0.95) : Qt.rgba(1, 1, 1, smallHover.hovered ? 0.35 : 0.16)
        Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
        FlatGlass { id: smallFace; objectName: "simpleCardGlass"; cornerSet: smallCard.radius; lit: smallCard.on; held: smallTap.pressed; hot: smallCard.hot }
        Column {
            anchors.centerIn: parent; spacing: 0
            Text { anchors.horizontalCenter: parent.horizontalCenter; text: Tr.t(smallCard.title); color: "#ffffff"
                   font.family: Theme.bodyFont; font.pixelSize: 12; font.weight: Font.DemiBold }
            Text { anchors.horizontalCenter: parent.horizontalCenter; text: Tr.t(smallCard.sub); color: Qt.rgba(1, 1, 1, 0.68)
                   font.family: Theme.bodyFont; font.pixelSize: 11 }
        }
        Rectangle {
            visible: smallCard.open
            anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 4
            width: parent.width * 0.4; height: 2; radius: 1; color: Theme.alpha(Theme.accent, 0.95)
        }
        HoverHandler { id: smallHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { id: smallTap; onTapped: smallCard.picked() }
        // 5: on hover it rises a little and leans toward the pointer (still under Theme.calm)
        readonly property bool hot: smallHover.hovered && !Theme.calm
        scale: hot ? 1.035 : 1.0
        Behavior on scale { enabled: !Theme.calm; SpringAnimation { spring: 4.5; damping: 0.32; epsilon: 0.0005 } }
        transform: [
            Translate { id: smallCardIn },
            Translate {
                x: smallCard.hot ? (smallHover.point.position.x / Math.max(1, smallCard.width) - 0.5) * 6 : 0
                y: smallCard.hot ? (smallHover.point.position.y / Math.max(1, smallCard.height) - 0.5) * 4 : 0
                Behavior on x { enabled: !Theme.calm; SmoothedAnimation { velocity: 60 } }
                Behavior on y { enabled: !Theme.calm; SmoothedAnimation { velocity: 60 } }
            }
        ]
        // 3: settles in after the panel, top to bottom, left to right
        property int introDelay: 0
        Connections {
            target: page
            function onIntroChanged() {
                const p = smallCard.mapToItem(setupPanel, 0, 0)
                smallCard.introDelay = 260 + Math.max(0, p.y) * 0.45 + Math.max(0, p.x) * 0.25
                smallCardIntro.restart()
            }
        }
        SequentialAnimation {
            id: smallCardIntro
            PropertyAction { target: smallCard; property: "opacity"; value: Theme.calm ? 1 : 0 }
            PropertyAction { target: smallCardIn; property: "y"; value: Theme.calm ? 0 : 16 }
            PauseAnimation { duration: Theme.dur(smallCard.introDelay) }
            ParallelAnimation {
                NumberAnimation { target: smallCard; property: "opacity"; to: 1; duration: Theme.dur(420); easing.type: Easing.OutCubic }
                NumberAnimation { target: smallCardIn; property: "y"; to: 0; duration: Theme.dur(520); easing.type: Easing.OutBack }
            }
        }
    }
    // a card: a figure, a name, a line under it; the chosen one lit in the accent
    component Card: Rectangle {
        id: cardItem
        property string title: ""
        property string sub: ""
        property bool on: false
        property Component art: null
        signal picked()
        height: 48; radius: 12
        color: cardFace.visible ? "transparent" : on ? Theme.alpha(Theme.accent, 0.45) : cardHover.hovered ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(1, 1, 1, 0.08)
        border.width: cardFace.visible ? (on ? 1.5 : 0) : 1; border.color: on ? Theme.alpha(Theme.accent, 0.95) : Qt.rgba(1, 1, 1, cardHover.hovered ? 0.35 : 0.16)
        Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
        FlatGlass { id: cardFace; objectName: "simpleCardGlass"; cornerSet: cardItem.radius; lit: cardItem.on; held: cardTap.pressed; hot: cardItem.hot }
        // the meter beside the words, not over them (user, 2026-12-14: the setup fits the default window unscrolled)
        Row {
            anchors.centerIn: parent; spacing: 9
            Loader { anchors.verticalCenter: parent.verticalCenter; sourceComponent: cardItem.art }
            Column {
                anchors.verticalCenter: parent.verticalCenter; spacing: 1
                Text { text: Tr.t(cardItem.title); color: "#ffffff"
                       font.family: Theme.bodyFont; font.pixelSize: 14; font.weight: Font.DemiBold }
                Text { text: Tr.t(cardItem.sub); color: Qt.rgba(1, 1, 1, 0.72)
                       font.family: Theme.bodyFont; font.pixelSize: 11 }
            }
        }
        HoverHandler { id: cardHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { id: cardTap; onTapped: cardItem.picked() }
        // 5: on hover it rises a little and leans toward the pointer (still under Theme.calm)
        readonly property bool hot: cardHover.hovered && !Theme.calm
        scale: hot ? 1.035 : 1.0
        Behavior on scale { enabled: !Theme.calm; SpringAnimation { spring: 4.5; damping: 0.32; epsilon: 0.0005 } }
        transform: [
            Translate { id: cardItemIn },
            Translate {
                x: cardItem.hot ? (cardHover.point.position.x / Math.max(1, cardItem.width) - 0.5) * 6 : 0
                y: cardItem.hot ? (cardHover.point.position.y / Math.max(1, cardItem.height) - 0.5) * 4 : 0
                Behavior on x { enabled: !Theme.calm; SmoothedAnimation { velocity: 60 } }
                Behavior on y { enabled: !Theme.calm; SmoothedAnimation { velocity: 60 } }
            }
        ]
        // 3: settles in after the panel, top to bottom, left to right
        property int introDelay: 0
        Connections {
            target: page
            function onIntroChanged() {
                const p = cardItem.mapToItem(setupPanel, 0, 0)
                cardItem.introDelay = 260 + Math.max(0, p.y) * 0.45 + Math.max(0, p.x) * 0.25
                cardItemIntro.restart()
            }
        }
        SequentialAnimation {
            id: cardItemIntro
            PropertyAction { target: cardItem; property: "opacity"; value: Theme.calm ? 1 : 0 }
            PropertyAction { target: cardItemIn; property: "y"; value: Theme.calm ? 0 : 16 }
            PauseAnimation { duration: Theme.dur(cardItem.introDelay) }
            ParallelAnimation {
                NumberAnimation { target: cardItem; property: "opacity"; to: 1; duration: Theme.dur(420); easing.type: Easing.OutCubic }
                NumberAnimation { target: cardItemIn; property: "y"; to: 0; duration: Theme.dur(520); easing.type: Easing.OutBack }
            }
        }
    }

    // ---- Depth's 3D picture (user, 2026-11-17: "a similar thing but for the depth slider? so we see the image get
    // deeper as it slides"): the same frame drawn at each of relief.DEPTH_LEVELS, stretched about its average
    // depth; the two either side of the value are blended, so it deepens smoothly as the slider moves. What the
    // Depth controls ask for (pointer on the slider / the range, dragging, a moment after) and the value they show;
    // the picture itself is reliefPop, the one both Depth and Convergence bring up.
    Item {
        id: depthPop
        objectName: "simpleDepthPop"
        readonly property var info: page.ac ? page.ac.reliefInfo : ({})
        readonly property bool autoOn: page.o.strength_mode === "auto"
        // which value it shows: the handle being dragged, else Mid (Auto) or the one depth (off)
        readonly property string what: !autoOn ? "Depth" : range.first.pressed ? "Min" : range.second.pressed ? "Max" : "Mid"
        readonly property real target: !autoOn ? Number(page.o.disparity || 0)
                                      : what === "Min" ? range.first.value : what === "Max" ? range.second.value
                                      : Number(page.o.auto_mid || 0)
        readonly property bool dragging: depthSlider.pressed || range.first.pressed || range.second.pressed
        property bool hold: false
        readonly property bool wanted: setupPanel.visible && !page.running
                                       && (dragging || hold || (autoOn ? depthRangeHover.hovered : depthSliderHover.hovered))
        property real shown: target
        Behavior on shown { enabled: !depthPop.dragging; NumberAnimation { duration: Theme.dur(520); easing.type: Easing.OutCubic } }
        function showAWhile() { hold = true; depthHoldTimer.restart() }
        Timer { id: depthHoldTimer; interval: 2200; onTriggered: depthPop.hold = false }
        onWantedChanged: if (wanted && page.ac) page.ac.wantRelief()
        onDraggingChanged: if (!dragging) showAWhile()

        visible: false                 // what it decides, the one picture (reliefPop) shows
    }

    // ---- Gamma's 3D picture (user, 2026-11-19: "the gamma animation applied to the animation we already use for
    // depth strength and convergence"): the frame at the Depth in hand drawn at each relief.GAMMA_LEVELS, the two
    // either side of the slider blended -- the back deepens as Gamma goes up, the front as it comes down. What the
    // Gamma slider asks for; the picture itself is reliefPop.
    Item {
        id: gammaPop
        objectName: "simpleGammaPop"
        readonly property var info: page.ac ? page.ac.gammaReliefInfo : ({})
        readonly property bool ready: info.state === "ready"
        readonly property real target: gammaBox.g
        property bool hold: false
        readonly property bool wanted: setupPanel.visible && !page.running && gammaBox.visible
                                       && (gammaSlider.pressed || hold || gammaHover.hovered)
        property real shown: target
        Behavior on shown { enabled: !gammaSlider.pressed; NumberAnimation { duration: Theme.dur(520); easing.type: Easing.OutCubic } }
        function ask() { if (wanted && page.ac) { page.ac.wantRelief(); page.ac.wantGammaRelief(depthPop.target) } }
        onWantedChanged: ask()
        Connections {
            target: page.ac
            function onReliefChanged() { gammaPop.ask() }       // the Depth pictures came (or were redrawn)
        }
        Timer { id: gammaHoldTimer; interval: 2200; onTriggered: gammaPop.hold = false }
        Connections {
            target: gammaSlider
            function onPressedChanged() {
                if (page.ac) page.ac.holdRegamma(gammaSlider.pressed)   // the Depth pictures redrawn once it's let go
                if (!gammaSlider.pressed) { gammaPop.hold = true; gammaHoldTimer.restart() }
            }
        }

        visible: false                 // what it decides, the one picture (reliefPop) shows
    }

    // ---- Convergence's 3D picture (user, 2026-11-16 mockup; built 2026-11-17: "the convergence slider
    // animation"): the frame lifted by its own depth, seen at an angle, the glass SCREEN gliding through it to
    // where the slider (or Average / Hybrid / Peak) puts it, through the relief as deep as the Depth setting.
    // What the Convergence controls ask for (pointer on the slider or the modes, dragging, a moment after a pick)
    // and where the plane goes; the picture itself is reliefPop.
    Item {
        id: convPop
        objectName: "simpleConvPop"
        readonly property var info: page.ac ? page.ac.reliefInfo : ({})
        readonly property bool ready: info.state === "ready"
        readonly property bool fixed: page.o.convergence_mode === "Fixed"
        readonly property real average: info.average !== undefined ? info.average : 0.4
        readonly property real peak: info.peak !== undefined ? info.peak : 0.8
        // where the plane goes: the slider's value, or this frame's level for the mode
        readonly property real target: fixed ? Number(page.o.convergence || 0)
                                      : page.o.convergence_mode === "Peak" ? peak
                                      : page.o.convergence_mode === "Average" ? average : (average + peak) / 2
        property bool hold: false
        readonly property bool wanted: setupPanel.visible && !page.running
                                       && (convSlider.pressed || hold
                                           || (fixed ? convSliderHover.hovered : convSegHover.hovered))
        // glides to a new place; follows the drag at once
        property real plane: target
        Behavior on plane { enabled: !convSlider.pressed; NumberAnimation { duration: Theme.dur(520); easing.type: Easing.OutCubic } }
        function showAWhile() { hold = true; holdTimer.restart() }
        Timer { id: holdTimer; interval: 2200; onTriggered: convPop.hold = false }
        onWantedChanged: if (wanted && page.ac) page.ac.wantRelief()

        visible: false                 // what it decides, the one picture (reliefPop) shows
    }

    // ---- the one 3D picture for Depth AND Convergence (user, 2026-11-17: "they double up how about they both draw
    // the same pop up so whether the mouse is on either one still pulls the exact same one up"): the frame as deep
    // as Depth says, the screen where Convergence puts it; brought up by either's controls, in one place left of
    // the panel between the two, so it never jumps from one to the other. Each value glides as before (depthPop /
    // convPop decide it); the one being worked is lit in the line under the picture.
    Item {
        id: reliefPop
        objectName: "simpleReliefPop"
        readonly property bool wanted: depthPop.wanted || convPop.wanted || gammaPop.wanted
        // the setting being worked: lit under the picture
        readonly property string lead: gammaPop.wanted && !depthPop.wanted && !convPop.wanted ? "gamma"
                                       : depthPop.wanted && !convPop.wanted ? "depth"
                                       : convPop.wanted && !depthPop.wanted ? "conv" : lastLead
        property string lastLead: "conv"
        onLeadChanged: lastLead = lead
        width: 380; height: 274
        x: setupPanel.x - width - 18
        y: {
            panelFlick.contentY; setupPanel.y; setupPanel.height        // follows the panel's scroll
            const mid = (depthHead.mapToItem(page, 0, 0).y + convHead.mapToItem(page, 0, 0).y) / 2
            return Math.max(48, Math.min(page.height - height - 16, mid - height / 2 + 30))
        }
        opacity: wanted ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.dur(180) } }
        scale: wanted ? 1 : 0.97
        Behavior on scale { NumberAnimation { duration: Theme.dur(180); easing.type: Easing.OutCubic } }

        Rectangle {
            anchors.fill: parent; radius: 18
            color: Qt.rgba(0.102, 0.090, 0.082, 0.94)
            border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.18)
        }
        ReliefView {
            objectName: "simpleRelief"
            x: 10; y: 10; width: 360; height: 200
            // Gamma leading: its pictures (the frame at the Depth in hand, at each gamma) once they're drawn
            readonly property bool gammaView: reliefPop.lead === "gamma" && gammaPop.ready
            info: gammaView ? gammaPop.info : convPop.info
            depth: gammaView ? gammaPop.shown : depthPop.shown
            conv: convPop.plane
        }
        ColumnLayout {
            x: 16; width: parent.width - 32
            anchors.bottom: parent.bottom; anchors.bottomMargin: 12
            spacing: 6
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Rectangle { width: 10; height: 10; radius: 5; color: Theme.accent }
                Text { text: Tr.t("Comes out at you"); color: Qt.rgba(1, 1, 1, 0.8); font.family: Theme.bodyFont; font.pixelSize: 12 }
                Item { Layout.preferredWidth: 10 }
                Rectangle { width: 10; height: 10; radius: 3; color: Qt.rgba(0.88, 0.91, 0.95, 0.4); border.width: 1; border.color: "#ffffff" }
                Text { text: Tr.t("Behind the screen"); color: Qt.rgba(1, 1, 1, 0.8); font.family: Theme.bodyFont; font.pixelSize: 12 }
                Item { Layout.fillWidth: true }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Text {
                    objectName: "simpleDepthPopValue"
                    text: Tr.t(depthPop.what + " " + Math.round(depthPop.target))
                    color: reliefPop.lead === "depth" ? "#ffffff" : Qt.rgba(1, 1, 1, 0.55)
                    font.family: Theme.bodyFont; font.pixelSize: 12
                    font.weight: reliefPop.lead === "depth" ? Font.DemiBold : Font.Normal
                }
                Rectangle {          // how deep, of the most there is
                    Layout.preferredWidth: 70; height: 4; radius: 2; color: Qt.rgba(1, 1, 1, 0.18)
                    Rectangle {
                        width: parent.width * Math.max(0, Math.min(1, depthPop.shown / 50)); height: parent.height; radius: 2
                        color: Theme.accent
                    }
                }
                Text {
                    objectName: "simpleGammaPopValue"
                    visible: gammaBox.visible
                    text: Tr.t("Gamma " + Number(gammaPop.target).toFixed(2))
                    color: reliefPop.lead === "gamma" ? "#ffffff" : Qt.rgba(1, 1, 1, 0.55)
                    font.family: Theme.bodyFont; font.pixelSize: 12
                    font.weight: reliefPop.lead === "gamma" ? Font.DemiBold : Font.Normal
                }
                Item { Layout.fillWidth: true }
                Text {
                    objectName: "simpleConvPopValue"
                    text: Tr.t("Convergence " + (convPop.fixed ? Number(convPop.target).toFixed(2) : page.o.convergence_mode))
                    color: reliefPop.lead === "conv" ? "#ffffff" : Qt.rgba(1, 1, 1, 0.55)
                    font.family: Theme.bodyFont; font.pixelSize: 12
                    font.weight: reliefPop.lead === "conv" ? Font.DemiBold : Font.Normal
                }
            }
        }
    }

    GlassBar {
        id: setupPanel
        objectName: "simpleSetup"
        visible: !page.running
        transform: Translate { id: panelIn }
        SequentialAnimation {
            id: panelIntro
            PropertyAction { target: setupPanel; property: "opacity"; value: Theme.calm ? 1 : 0 }
            PropertyAction { target: panelIn; property: "x"; value: Theme.calm ? 0 : 80 }
            ParallelAnimation {
                NumberAnimation { target: setupPanel; property: "opacity"; to: 1; duration: Theme.dur(600); easing.type: Easing.OutCubic }
                NumberAnimation { target: panelIn; property: "x"; to: 0; duration: Theme.dur(850); easing.type: Easing.OutCubic }
            }
        }
        radius: 24
        tintStrength: 0.38                     // holds the most words: a little denser than the caption
        width: Math.round(Math.min(508, Math.max(430, page.width * 0.38)))
        // below the window's own buttons (32 high), not under them (user, 2026-11-16: they overlapped)
        x: page.width - width - 16; y: 40
        height: page.height - y - 16

        Flickable {
            id: panelFlick
            objectName: "simplePanelScroll"
            anchors { left: parent.left; right: parent.right; top: parent.top; bottom: panelFoot.top }
            anchors.topMargin: 8
            anchors.bottomMargin: 6
            clip: true
            contentWidth: width
            contentHeight: panelCol.implicitHeight + 14
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: SlimScrollBar { policy: panelFlick.contentHeight > panelFlick.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }

            ColumnLayout {
                id: panelCol
                x: 32; width: panelFlick.width - 64
                spacing: 6

                // the panel's top row, centred over it (user, 2026-11-19): Advanced settings, the theme, Studio Mode
                Row {
                    objectName: "simpleTopRow"
                    Layout.alignment: Qt.AlignHCenter
                    Layout.topMargin: 0
                    spacing: 10
                    GlassPill {
                        objectName: "simpleAdvanced"
                        anchors.verticalCenter: parent.verticalCenter
                        glyph: Theme.icon.settings
                        text: "Advanced settings"
                        onClicked: advanced.open()
                        HoverTip { tip: "Every other setting: folders, part of the movie, sizes, order, encoding." }
                    }
                    ThemePill {}
                    StudioModePill {}
                }

                // ---- 3D output: the finished movie's format (user, 2026-11-16), in four groups (user, 2026-11-17:
                // "only sbs, tb, anaglyph, and extra. clicking on one opens the related ones"): a click on a group
                // shows its formats under the groups and hides the others'; a click on the open one folds it away.
                // The group holding the format in use is lit, and open until another is clicked.
                Heading { text: Tr.t("3D output"); Layout.topMargin: 4 }
                ColumnLayout {
                    id: outputBox
                    objectName: "simpleOutput"
                    Layout.fillWidth: true
                    spacing: 7
                    // [group, what it's for, [[layout, name, what it's for, tip], ...]]
                    readonly property var groups: [
                        ["SBS", "Side by Side", [
                            ["Full SBS", "Full SBS", "VR & AR", "One picture per eye, side by side at full width: VR headsets and AR glasses."],
                            ["Half SBS", "Half SBS", "3D TV", "Both eyes squeezed side by side into one frame: most 3D TVs and projectors."]]],
                        ["TB", "Top & Bottom", [
                            ["Full TB", "Full TB", "Full Height", "One picture per eye, one above the other at full height."],
                            ["Half TB", "Half TB", "3D TV", "Both eyes squeezed one above the other into one frame."]]],
                        ["Anaglyph", "Coloured Glasses", [
                            ["Anaglyph Dubois", "Red/Cyan", "Red & Cyan Glasses", "Red/cyan glasses, Dubois colours: truer colour and less ghosting than plain red/cyan."],
                            ["Anaglyph Amber-Blue", "Amber/Blue", "Amber & Blue Glasses", "Amber/blue glasses (ColorCode 3-D), Dubois colours: closest to the film's own colours."]]],
                        ["Extra", "More Ways", [
                            ["Full SBS Cross-eye", "Cross-eye", "No Glasses", "The right eye on the left: free-viewing by crossing your eyes."],
                            ["L and R files", "Split L/R", "Two Files", "A file for each eye, full size: good for importing into DaVinci Resolve (its Stereoscopic 3D tools pair them) or another editor."]]]]
                    function groupOf(layout) {
                        for (const g of groups)
                            for (const f of g[2]) if (f[0] === layout) return g[0]
                        return ""
                    }
                    function nameOf(layout) {
                        for (const g of groups)
                            for (const f of g[2]) if (f[0] === layout) return f[1]
                        return ""
                    }
                    // the group clicked open ("none": folded); until a click, the one holding the format in use
                    property string clicked: ""
                    readonly property string openGroup: clicked !== "" ? clicked : groupOf(page.o.final_layout)
                    readonly property var openFormats: {
                        for (const g of groups) if (g[0] === openGroup) return g[2]
                        return []
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 7
                        Repeater {
                            model: outputBox.groups
                            SmallCard {
                                required property var modelData
                                objectName: "simpleOutputGroup_" + modelData[0]
                                Layout.fillWidth: true
                                readonly property bool holds: outputBox.groupOf(page.o.final_layout) === modelData[0]
                                title: modelData[0]
                                // the format in use under its group's name; the others say what they're for
                                sub: holds ? outputBox.nameOf(page.o.final_layout) : modelData[1]
                                on: holds
                                open: outputBox.openGroup === modelData[0]
                                onPicked: outputBox.clicked = outputBox.openGroup === modelData[0] ? "none" : modelData[0]
                            }
                        }
                    }
                    // the open group's formats, sliding open under the groups
                    Item {
                        objectName: "simpleOutputFormats"
                        Layout.fillWidth: true
                        Layout.preferredHeight: outputBox.openFormats.length ? 36 : 0
                        Behavior on Layout.preferredHeight { NumberAnimation { duration: Theme.dur(160); easing.type: Easing.OutCubic } }
                        clip: true
                        visible: Layout.preferredHeight > 0
                        RowLayout {
                            width: parent.width
                            spacing: 7
                            Repeater {
                                model: outputBox.openFormats
                                SmallCard {
                                    required property var modelData
                                    objectName: "simpleOutput_" + modelData[1]
                                    Layout.fillWidth: true
                                    title: modelData[1]; sub: modelData[2]
                                    on: page.o.final_layout === modelData[0]
                                    onPicked: page.ac.setOption("final_layout", modelData[0])
                                    HoverTip { tip: parent.modelData[3] }
                                }
                            }
                        }
                    }
                }

                // ---- Inpaint Quality (user, 2026-11-16: it sets only Inpainting's size) ----
                Heading { text: Tr.t("Inpaint Quality"); Layout.topMargin: 6 }
                RowLayout {
                    objectName: "simpleQuality"
                    readonly property int currentIndex: page.ac ? page.ac.qualities.indexOf(page.o.quality) : -1
                    Layout.fillWidth: true
                    spacing: 9
                    Repeater {
                        // "Fastest", not "Quick" (user, 2026-12-14: "it's not really quick either way"); the value stays "quick"
                        model: [["Fastest", "smallest fill", 1], ["Balanced", "recommended", 2], ["Best", "finest, slowest", 3]]
                        Card {
                            id: qCard
                            required property var modelData
                            required property int index
                            Layout.fillWidth: true
                            title: modelData[0]; sub: modelData[1]
                            on: parent.currentIndex === index
                            art: Component { Meter { level: qCard.modelData[2] } }
                            onPicked: page.ac.setOption("quality", page.ac.qualities[index])
                            HoverTip { tip: page.o.inpaint_engine === "v2"
                                ? "The size each scene's fill is made at (DepthCrafter is always 768 wide). With Inpainting V2: Fastest 480 high, Balanced 512, Best 640, at the movie's shape. A size set in Advanced settings wins."
                                : "The size each scene's fill is made at (DepthCrafter is always 768 wide): Fastest in the 500s high, Balanced the 600s, Best up to 768; a 2.39:1 movie 480, 528 and 656 high. A size set in Advanced settings wins." }
                        }
                    }
                }

                // ---- Inpaint engine (user, 2026-12-14): V2 as the higher-quality one, its steps and offload ----
                Heading { text: Tr.t("Inpaint Engine"); Layout.topMargin: 6 }
                RowLayout {
                    objectName: "simpleEngine"
                    Layout.fillWidth: true
                    spacing: 9
                    Repeater {
                        model: [["V1", "standard", "v1", 2], ["V2", "higher quality, slower", "v2", 3]]
                        Card {
                            id: eCard
                            required property var modelData
                            required property int index
                            objectName: "simpleEngine_" + modelData[2]
                            Layout.fillWidth: true
                            title: modelData[0]; sub: modelData[1]
                            on: page.o.inpaint_engine === modelData[2]
                            art: Component { Meter { level: eCard.modelData[3] } }
                            onPicked: page.ac.setOption("inpaint_engine", modelData[2])
                            HoverTip { tip: eCard.modelData[2] === "v1"
                                ? "Inpainting V1: the fill as Studio has always made it."
                                : "Inpainting V2 (Wan VACE): cleaner, steadier fills at the edges, and slower -- the time left counts it. Set up for this PC's graphics card by itself; the splats get at least 4.0 of X dilation for it." }
                        }
                    }
                }
                ColumnLayout {
                    objectName: "simpleV2Box"
                    visible: page.o.inpaint_engine === "v2"
                    Layout.fillWidth: true
                    spacing: 6
                    readonly property var plan: page.ac && visible ? page.ac.v2Plan : ({})
                    // the steps beside the offload, one row (user, 2026-12-14: the setup fits unscrolled)
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        GlassSeg {
                            objectName: "simpleV2Steps"
                            Layout.preferredWidth: 176
                            readonly property var steps: [4, 6]
                            model: ["4 steps", "6 steps"]
                            names: ["simpleV2Steps_4", "simpleV2Steps_6"]
                            currentIndex: Math.max(0, steps.indexOf(page.o.v2_steps))
                            onActivated: (i) => page.ac.setOption("v2_steps", steps[i])
                            HoverTip { tip: "4 steps a chunk: V2's usual quality. 6 steps: high quality, a finer fill, about half as long again." }
                        }
                        Item { Layout.fillWidth: true }
                        Dropdown {
                            objectName: "simpleV2Offload"
                            readonly property var values: page.ac ? page.ac.v2Offloads : []
                            model: values.map(v => v === "auto" ? "Auto (MMGP streaming)" : v)
                            boxWidth: 236
                            currentIndex: Math.max(0, values.indexOf(page.o.v2_offload))
                            onActivated: (i) => page.ac.setOption("v2_offload", values[i])
                            HoverTip { tip: "Offload: where V2's model lives while it runs. Auto streams it from RAM (MMGP), which suits every card. A bigger card can keep more on the card: None needs 28 GB, Transformer only 24 GB, FP8 resident 20 GB and its own download. A mode this card can't hold runs as MMGP streaming." }
                        }
                    }
                    Text {
                        objectName: "simpleV2Plan"
                        Layout.fillWidth: true; wrapMode: Text.Wrap
                        readonly property var p: parent.plan || ({})
                        text: Tr.t(!p.offload ? "" : (p.gb > 0 ? Math.round(p.gb) + " GB card: " : "")
                              + (p.offload === "MMGP streaming (int8)" ? "MMGP streaming" : p.offload) + ", "
                              + p.steps + " steps, " + p.tiles + " x " + p.tiles + " tiles"
                              + (p.note ? ". " + p.note : "")
                              + (p.ready === false ? " V2's weights aren't on this PC yet: Download V2 Weights on its page." : ""))
                        color: p.note || p.ready === false ? Theme.warning : Qt.rgba(1, 1, 1, 0.72)
                        font.family: Theme.bodyFont; font.pixelSize: 12
                    }
                }

                // ---- the end credits left as they are (user, 2026-12-27): looked for as soon as it's ticked, so the
                // time below leaves them out ----
                RowLayout {
                    Layout.fillWidth: true; Layout.topMargin: 8
                    Heading { text: Tr.t("End Credits"); Layout.fillWidth: true }
                    GlassCheck {
                        objectName: "simpleCredits2d"
                        text: "Keep in 2D"
                        checked: !!page.o.credits_2d
                        onToggled: (on) => page.ac.setOption("credits_2d", on)
                        HoverTip { tip: "Finds the end credits before the movie is cut and leaves them flat, the same in both eyes, so no time goes into converting them. A scene in the middle of the credits or after them is still converted, and so are credits that run over moving pictures." }
                    }
                }
                Small {
                    objectName: "simpleCreditsFound"
                    visible: text !== ""
                    Layout.fillWidth: true; wrapMode: Text.Wrap
                    text: Tr.t(page.ac ? page.ac.creditsText : "")
                }

                // ---- Depth: Auto (the Auto 3D range, Mid typed under it) or one depth for every scene ----
                RowLayout {
                    id: depthHead
                    Layout.fillWidth: true; Layout.topMargin: 8
                    Heading { text: Tr.t("Depth"); Layout.fillWidth: true }
                    GlassCheck {
                        objectName: "simpleAutoDepth"
                        text: "Auto"
                        checked: page.o.strength_mode === "auto"
                        onToggled: (on) => page.ac.setOption("strength_mode", on ? "auto" : "fixed")
                        HoverTip { tip: "Auto: each scene gets its own depth, inside the range below (Auto 3D). Off: one depth for every scene." }
                    }
                }
                Item {
                    objectName: "simpleRangeBox"
                    visible: page.o.strength_mode === "auto"
                    Layout.fillWidth: true
                    implicitHeight: 76
                    readonly property real rangeTop: 50          // plan.MAX_DISPARITY (user, 2026-11-16)
                    HoverHandler { id: depthRangeHover }
                    Text {
                        x: Math.max(0, Math.min(parent.width - width, range.leftPadding + range.first.visualPosition * range.availableWidth - width / 2)); y: 0
                        text: Tr.t("Min " + Math.round(range.first.value))
                        color: Theme.accentInk; font.family: Theme.bodyFont; font.pixelSize: 11; font.weight: Font.DemiBold
                    }
                    Text {
                        x: Math.max(0, Math.min(parent.width - width, range.leftPadding + range.second.visualPosition * range.availableWidth - width / 2)); y: 0
                        text: Tr.t("Max " + Math.round(range.second.value))
                        color: Theme.accentInk; font.family: Theme.bodyFont; font.pixelSize: 11; font.weight: Font.DemiBold
                    }
                    RangeSlider {
                        id: range
                        objectName: "simpleRange"
                        y: 14; width: parent.width; height: 26
                        from: 0; to: parent.rangeTop; stepSize: 1
                        first.onMoved: page.ac.setOption("auto_min", Math.round(first.value))
                        second.onMoved: page.ac.setOption("auto_max", Math.round(second.value))
                        background: Item {
                            x: range.leftPadding; y: range.topPadding + range.availableHeight / 2 - 2
                            width: range.availableWidth; height: 4
                            Rectangle { anchors.fill: parent; radius: 2; color: Qt.rgba(1, 1, 1, 0.22) }
                            Rectangle {
                                x: range.first.visualPosition * parent.width
                                width: (range.second.visualPosition - range.first.visualPosition) * parent.width
                                height: parent.height; radius: 2; color: Theme.alpha(Theme.accent, 0.95)
                            }
                            Rectangle {          // Mid: the disparity of an ordinary scene
                                x: Math.max(0, Math.min(1, Number(page.o.auto_mid) / range.to)) * parent.width - 1
                                y: -6; width: 2; height: 16; color: "#ffffff"
                            }
                        }
                        first.handle: Rectangle {
                            x: range.leftPadding + range.first.visualPosition * range.availableWidth - 8
                            y: range.topPadding + range.availableHeight / 2 - 8
                            width: 16; height: 16; radius: 8; color: "#ffffff"; border.width: 3; border.color: Theme.accent
                        }
                        second.handle: Rectangle {
                            x: range.leftPadding + range.second.visualPosition * range.availableWidth - 8
                            y: range.topPadding + range.availableHeight / 2 - 8
                            width: 16; height: 16; radius: 8; color: "#ffffff"; border.width: 3; border.color: Theme.accent
                        }
                    }
                    RowLayout {
                        y: 46; width: parent.width
                        spacing: 8
                        Text { text: Tr.t("Mid"); color: Qt.rgba(1, 1, 1, 0.75); font.family: Theme.bodyFont; font.pixelSize: 12 }
                        TextBox {
                            objectName: "simpleMid"
                            store: page.ac ? page.ac.store : null
                            owner: page.ac
                            key: "auto_mid"; boxWidth: 52
                            HoverTip { tip: "The depth of an ordinary scene; each scene gets its own between Min and Max." }
                        }
                        Small { Layout.fillWidth: true; elide: Text.ElideRight; text: Tr.t("an ordinary scene; each gets its own in the range") }
                    }
                }
                // Auto 3D's gamma, from the same shot closeness (user, 2026-11-16)
                RowLayout {
                    visible: page.o.strength_mode === "auto"
                    Layout.fillWidth: true
                    spacing: 10
                    GlassCheck {
                        objectName: "simpleAutoGamma"
                        text: "Auto gamma"
                        checked: !!page.o.auto_gamma
                        onToggled: (on) => page.ac.setOption("auto_gamma", on)
                        HoverTip { tip: "Each scene's depth gamma from how close its shot is, like its depth: far shots " + Number(page.o.gamma_min).toFixed(2) + ", over-the-shoulder dialogue " + Number(page.o.gamma_mid).toFixed(2) + ", a single subject " + Number(page.o.gamma_max).toFixed(2) + "." }
                    }
                    Small {
                        Layout.fillWidth: true; elide: Text.ElideRight
                        visible: !!page.o.auto_gamma
                        text: Tr.t(Number(page.o.gamma_min).toFixed(2) + " far  ·  " + Number(page.o.gamma_mid).toFixed(2) + " dialogue  ·  "
                              + Number(page.o.gamma_max).toFixed(2) + " close-up")
                    }
                }
                ColumnLayout {
                    visible: page.o.strength_mode !== "auto"
                    Layout.fillWidth: true
                    spacing: 0
                    HoverHandler { id: depthSliderHover }
                    SliderRow {
                        id: depthSlider
                        objectName: "simpleDepth"
                        Layout.fillWidth: true
                        store: page.ac ? page.ac.store : null; key: "disparity"
                        label: ""; labelWidth: 0; showValue: true; decimals: 0
                        from: 1; to: 50; step: 1                  // plan.MAX_DISPARITY (user, 2026-11-16)
                        help: "How deep the 3D looks: the same for every scene."
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Small { text: Tr.t("Subtle"); Layout.fillWidth: true }
                        Small { text: Tr.t("Deep") }
                    }
                }
                // one gamma for every scene when Auto gamma isn't on (user, 2026-11-19); what it does shows in the
                // Depth / Convergence picture (gammaPop): the frame reshaped as the slider moves
                ColumnLayout {
                    id: gammaBox
                    objectName: "simpleGammaBox"
                    visible: !(page.o.strength_mode === "auto" && page.o.auto_gamma)
                    Layout.fillWidth: true
                    spacing: 0
                    readonly property real g: Number(page.o.gamma) || 1.0
                    HoverHandler { id: gammaHover }
                    SliderRow {
                        id: gammaSlider
                        objectName: "simpleGamma"
                        Layout.fillWidth: true
                        store: page.ac ? page.ac.store : null; key: "gamma"
                        label: "Gamma"; labelWidth: 56; showValue: true; decimals: 2
                        from: 0.5; to: 2.5; step: 0.05                // plan.GAMMA_RANGE
                        help: "How the depth is shared out between the back and the front of every scene. 1.00 leaves it as it is; higher gives the background more depth and flattens the front a little, lower does the opposite."
                    }
                }

                // ---- Convergence: Auto (Average / Hybrid / Peak) or one screen position for every scene ----
                RowLayout {
                    id: convHead
                    Layout.fillWidth: true; Layout.topMargin: 8
                    Heading { text: Tr.t("Convergence"); Layout.fillWidth: true }
                    GlassCheck {
                        objectName: "simpleAutoConv"
                        text: "Auto"
                        checked: page.o.convergence_mode !== "Fixed"
                        onToggled: (on) => page.ac.setOption("convergence_mode", on ? page.lastAutoMode : "Fixed")
                        HoverTip { tip: "Auto: where the screen sits is found from each scene's depth. Off: one position for every scene." }
                    }
                }
                GlassSeg {
                    objectName: "simpleConvMode"
                    visible: page.o.convergence_mode !== "Fixed"
                    Layout.fillWidth: true
                    readonly property var modes: ["Average", "Hybrid", "Peak"]
                    model: modes
                    currentIndex: modes.indexOf(page.o.convergence_mode)
                    onActivated: (i) => { page.ac.setOption("convergence_mode", modes[i]); convPop.showAWhile() }
                    HoverHandler { id: convSegHover }
                }
                Small {
                    visible: page.o.convergence_mode !== "Fixed"
                    Layout.fillWidth: true; wrapMode: Text.Wrap
                    text: Tr.t(page.o.convergence_mode === "Average" ? "Average: the scene's average depth sits at the screen, so near things come out toward you."
                          : page.o.convergence_mode === "Peak" ? "Peak: the nearest subject sits at the screen; everything else is behind it."
                          : "Hybrid: between the scene's average depth and its nearest subject.")
                }
                ColumnLayout {
                    visible: page.o.convergence_mode === "Fixed"
                    Layout.fillWidth: true
                    spacing: 0
                    HoverHandler { id: convSliderHover }
                    SliderRow {
                        id: convSlider
                        objectName: "simpleConvergence"
                        onReleased: convPop.showAWhile()
                        Layout.fillWidth: true
                        store: page.ac ? page.ac.store : null; key: "convergence"
                        label: ""; labelWidth: 0; showValue: true; decimals: 2
                        from: 0; to: 1; step: 0.01
                        help: "0: the farthest depth at the screen, everything comes out. 1: the nearest at the screen, everything behind it."
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Small { text: Tr.t("Comes out at you"); Layout.fillWidth: true }
                        Small { text: Tr.t("Behind the screen") }
                    }
                }

            }
        }

        // Convert and Advanced settings pinned at the panel's foot (a short window scrolls only the controls)
        ColumnLayout {
            id: panelFoot
            objectName: "simplePanelFoot"
            x: 32; width: parent.width - 64
            anchors.bottom: parent.bottom; anchors.bottomMargin: 18
            spacing: 8
            // ---- what it takes, and Convert ----
            Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Qt.rgba(1, 1, 1, 0.16) }
            // how long it will take (user, 2026-12-14: "a time estimate ... before the conversion starts that adjusts
            // depending on the settings"; timing.py), the parts in its tip; the disk figure beside it
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                readonly property var est: page.ac ? page.ac.timeEstimate : ({})
                Text {
                    visible: timeLine.visible
                    text: "\uE823"                          // Segoe Fluent's clock
                    color: "#ffffff"; font.family: "Segoe Fluent Icons"; font.pixelSize: 15
                }
                Text {
                    id: timeLine
                    objectName: "simpleTimeEstimate"
                    visible: text !== ""
                    text: Tr.t(parent.est && parent.est.text ? parent.est.text : "")
                    color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 15; font.weight: Font.DemiBold
                    HoverTip { tip: timeLine.parent.est && timeLine.parent.est.tip ? timeLine.parent.est.tip : "" }
                }
                Item { Layout.fillWidth: true }
                Small {
                    objectName: "simpleDiskLine"
                    visible: text !== ""
                    horizontalAlignment: Text.AlignRight
                    wrapMode: Text.Wrap; font.pixelSize: 12
                    text: Tr.t(page.ac && page.ac.diskText ? page.ac.diskText : "")
                }
            }
            RowLayout {
                objectName: "simpleResume"
                visible: page.resumable
                Layout.fillWidth: true
                spacing: 10
                Text {
                    Layout.fillWidth: true; wrapMode: Text.Wrap
                    readonly property var r: page.ac ? page.ac.resumeSummary : ({})
                    text: Tr.t((r.clips_total > 0 ? "Paused with " + (r.clips_finished || 0) + " of " + r.clips_total + " scenes in 3D."
                                             : "Paused before the scenes were found."))
                    color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 12
                }
                GlassPill { objectName: "simpleStartOver"; text: "Start over"; onClicked: page.askStartOver() }
            }
            Text {
                objectName: "simpleNote"
                readonly property string problem: page.ac && page.ac.optionProblems.length && page.o.source ? page.ac.optionProblems[0] : ""
                visible: problem !== ""
                Layout.fillWidth: true; wrapMode: Text.Wrap
                text: Tr.t(problem)
                color: Theme.warning; font.family: Theme.bodyFont; font.pixelSize: 12
            }
            Rectangle {
                id: convertButton
                objectName: "simpleConvert"
                Layout.fillWidth: true; Layout.topMargin: 4
                implicitHeight: 48; radius: 24
                enabled: !!page.ac && !page.ac.checking && page.ac.optionProblems.length === 0
                opacity: enabled || (page.ac && page.ac.checking) ? 1 : 0.45
                color: convGlass.visible ? "transparent" : convTap.pressed ? Theme.alpha(Theme.accent, 0.9) : convHover.hovered ? Theme.alpha(Theme.accent, 0.8) : Theme.alpha(Theme.accent, 0.7)
                border.width: convGlass.visible ? 0 : 1; border.color: Qt.rgba(1, 1, 1, 0.3)
                Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
                // the pills' flat glass (user, 2026-12-14: "glass that too"), tinted with the accent: the main button
                FlatGlass {
                    id: convGlass
                    objectName: "simpleConvertGlass"
                    capsule: true
                    held: convTap.pressed
                    tint: page.glow.a > 0.01 ? Qt.tint(Qt.darker(Theme.accent, 1.25), Theme.alpha(page.glow, 0.35)) : Qt.darker(Theme.accent, 1.25)
                    tintAmount: 0.62
                }
                Row {
                    anchors.centerIn: parent
                    spacing: 10
                    Icon { visible: !(page.ac && page.ac.checking); anchors.verticalCenter: parent.verticalCenter; glyph: Theme.icon.play; size: 18; color: "#ffffff" }
                    Text {
                        objectName: "simpleConvertLabel"
                        anchors.verticalCenter: parent.verticalCenter
                        text: Tr.t(page.ac && page.ac.checking ? "Checking…" : page.resumable ? "Resume" : "Convert to 3D")
                        color: "#ffffff"; font.family: Theme.buttonFont; font.pixelSize: 17; font.weight: Font.DemiBold
                        font.capitalization: Font.AllUppercase
                    }
                }
                HoverHandler { id: convHover; cursorShape: Qt.PointingHandCursor }
                TapHandler { id: convTap; onTapped: page.ac.convert() }
                // how long a run takes, as Convert's tip (user, 2026-11-19: it was a paragraph above it)
                HoverTip {
                    tip: "Full movies can take days. Use Try " + (page.o.trial_scenes || 3) + " scenes first to see how the "
                         + "conversion will look before you commit. Progress is saved as it goes, so you can pause, close "
                         + "Studio or restart your computer and pick up from the last clip it was working on."
                }
            }
            RowLayout {
                Layout.alignment: Qt.AlignHCenter; Layout.topMargin: 4
                spacing: 10
                // a few scenes through every step first, then a pause to watch them (user, 2026-11-17)
                GlassPill {
                    objectName: "simpleTryScenes"
                    visible: !page.resumable
                    enabled: convertButton.enabled
                    opacity: enabled ? 1 : 0.45
                    glyph: Theme.icon.view
                    readonly property int n: page.o.trial_scenes || 3
                    text: "Try " + n + (n === 1 ? " scene" : " scenes") + " first"
                    onClicked: page.ac.tryScenes()
                    HoverTip { tip: "Cuts " + parent.n + " random " + (parent.n === 1 ? "scene" : "scenes") + " from across the movie (48 frames or longer where it can) and takes them through every step, in a test folder beside the project -- the whole movie isn't cut. Then Convert the whole movie when you like what you see." }
                }
                // the test scenes already made for this movie (user, 2026-12-14: "if the movie detects it had test
                // scenes done add a button to open the output folder of those test scenes")
                GlassPill {
                    objectName: "simpleOpenTests"
                    readonly property var t: page.ac ? page.ac.testScenes : ({})
                    visible: !!t.folder
                    glyph: Theme.icon.openFolder
                    text: "Open test scenes"
                    onClicked: page.ac.openTestScenes()
                    HoverTip { tip: "The " + (parent.t.scenes || "") + " finished 3D test " + (parent.t.scenes === 1 ? "scene" : "scenes")
                                    + " of the last test run, in Explorer:\n" + (parent.t.folder || "") }
                }
                // where the conversion goes, here as well as in Advanced settings (user, 2026-11-19: beside Try
                // scenes first, Advanced settings at the top)
                GlassPill {
                    objectName: "simpleOutputFolder"
                    visible: !!page.o.source
                    glyph: Theme.icon.openFolder
                    text: "Output folder"
                    onClicked: projectPick.open()
                    HoverTip { tip: "Where conversions go -- each movie in a folder of its own inside it, its scenes' files "
                                    + "and the finished movie together:\n" + (page.o.project_dir || "not set yet")
                                    + "\n\nClick to choose another folder." }
                }
            }
        }
    }

    // what stops the start (the checklist's problems only -- the rest never shows)
    Frost {
        id: blockSheet
        objectName: "simpleBlockers"
        visible: !page.running && !!page.ac && page.ac.blockers.length > 0
        x: 24 + Math.max(0, (setupPanel.x - 48 - width) / 2)
        anchors.bottom: captionBox.top; anchors.bottomMargin: 14
        width: Math.min(720, setupPanel.x - 48)
        height: blockCol.implicitHeight + 40
        border.color: Theme.alpha(Theme.danger, 0.6)
        Rectangle { width: 5; radius: 2; color: Theme.danger; anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: 14 } }
        ColumnLayout {
            id: blockCol
            x: 34; y: 20; width: parent.width - 54
            spacing: 8
            RowLayout {
                Layout.fillWidth: true
                Text { text: Tr.t("Before it can start"); color: Theme.fgIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.headingFont; font.pixelSize: 18; font.weight: Font.DemiBold }
                Item { Layout.fillWidth: true }
                IconButton { iconGlyph: Theme.icon.close; size: 26; onClicked: page.ac.dismissBlockers() }
            }
            Repeater {
                model: page.ac ? page.ac.blockers : []
                RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 12
                    Icon { glyph: Theme.icon.error; size: 15; color: Theme.danger; Layout.alignment: Qt.AlignTop; Layout.topMargin: 2 }
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 1
                        Strong { text: Tr.t(modelData.title) }
                        Faint { Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 12; color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null); text: Tr.t(modelData.detail) }
                    }
                    AccentButton {
                        visible: !!modelData.fix
                        text: (modelData.fix || "").indexOf("download:") === 0 ? "Download…" : modelData.fix === "choose_folder" ? "Choose folder…" : "Open models…"
                        kind: "outline"
                        onClicked: page.ac.fix(modelData.fix)
                    }
                }
            }
            RowLayout {
                Layout.topMargin: 4
                spacing: 8
                AccentButton { text: "Check again"; kind: "filled"; iconGlyph: Theme.icon.refresh; onClicked: page.ac.convert() }
                AccentButton { text: "Advanced settings"; kind: "ghost"; iconGlyph: Theme.icon.settings; onClicked: advanced.open() }
            }
        }
    }

    // ======================================== 2. running ========================================
    // the scene strip: a segment per scene, as long as the scene (equal until the lengths are read), with a
    // gap between (user, 2026-11-16). A film with more scenes than fit at 3 px each is drawn as runs instead:
    // neighbours of one state as one bar.
    readonly property bool perScene: scenes.length > 0 && scenes.length * 4 <= strip.width
    readonly property var edges: {                 // each scene's [start, end) as 0..1 of the strip
        const sc = page.scenes
        const lens = sc.map(s => s.len > 0 ? s.len : 0)
        const known = lens.filter(x => x > 0)
        const fill = known.length ? known.reduce((a, b) => a + b, 0) / known.length : 1
        const w = lens.map(x => x > 0 ? x : fill)
        const total = w.reduce((a, b) => a + b, 0) || 1
        const out = []
        let at = 0
        for (let i = 0; i < w.length; i++) { out.push([at / total, (at + w[i]) / total]); at += w[i] }
        return out
    }
    function sceneAt(fraction) {
        const e = page.edges
        for (let i = 0; i < e.length; i++) if (fraction < e[i][1]) return i
        return e.length - 1
    }
    readonly property var runs: {
        const out = []
        const sc = page.scenes
        for (let i = 0; i < sc.length; i++) {
            const st = sc[i].state, lv = sc[i].level || ""
            const last = out.length ? out[out.length - 1] : null
            if (last && last.state === st && last.level === lv && st !== "failed" && st !== "now")
                last.n += 1
            else
                out.push({ state: st, level: lv, first: i, n: 1 })
        }
        return out
    }
    function count(state) { return page.scenes.filter(s => s.state === state).length }
    // the legend: how many scenes have REACHED each stage (user, 2026-12-20: Depth map and Splatted fell to 0 once
    // every scene was inpainted, though their files are all there); Waiting alone counts the scenes not started
    readonly property var levelOrder: ["", "depth", "splat", "inpaint", "merge"]
    function countLevel(level) {
        const at = page.levelOrder.indexOf(level)
        return page.scenes.filter(s => s.state !== "failed" && (level === "" ? (s.level || "") === ""
                                   : page.levelOrder.indexOf(s.level || "") >= at)).length
    }
    // each scene in its stage's colour, done or running (user, 2026-11-16): nothing yet, then white for its
    // depth map, blue splatted, maroon inpainted, green merged. Kept in 2D: an empty segment, outlined red.
    readonly property var levelColors: ({ "": Theme.strip.waiting, "depth": Theme.strip.depth, "splat": Theme.strip.splat,
                                          "inpaint": Theme.strip.inpaint, "merge": Theme.strip.merge })
    function segColor(state, level) {
        return state === "failed" ? Qt.rgba(1, 1, 1, 0.06) : page.levelColors[level || ""]
    }
    function segBorder(state, picked) {
        return picked ? "#ffffff" : state === "failed" ? Theme.danger : state === "now" ? Theme.accentInk : "transparent"
    }
    property int picked: -1                    // the scene whose card is open
    // a scene's steps (Depth map, its 3D settings, Splat, Inpaint, Merge): how far one step moves its bar
    readonly property int stepsPerScene: ac ? Math.max(1, ac.clipStages.length) : 5
    // How far the stage in hand is through its scene (0..1), -1 when it doesn't say (Scene Cut, Prepare,
    // between steps, paused). Read from what the stage pages already show (JobStats, Splatting's own count):
    // nothing polled, and it moves only as the stage reports -- whole percents, so the text changes rarely.
    readonly property real sceneFrac: {
        if (!running || (runState !== "running" && runState !== "pausing")) return -1
        const st = facts.stage || ""
        const js = typeof JobStats !== "undefined" ? JobStats : null
        if ((st === "depthcrafter" || st === "inpainting") && js && js.stage === st) {
            if (js.phase === "render" && js.renderTotal > 0) return Math.min(1, js.renderDone / js.renderTotal)
            if (js.phase === "encode") return 1
            return js.fraction
        }
        if (st === "splatting" && typeof Splatting !== "undefined" && Splatting.busy && Splatting.progressTotal > 0)
            return Splatting.clipProgress          // hi-res the first half, low-res the second (2026-11-19)
        if (st === "merging" && js && js.stage === "merging")
            return js.mergePhase === "render" ? js.mergePercent / 100 : js.mergePhase === "split" ? 1 : 0
        return -1
    }
    onScenesChanged: if (picked >= scenes.length) picked = -1

    // ---- the time left, live (user, 2026-11-19: as Studio Mode's is) ----
    // DepthCrafter and Inpainting: the run's estimate with the step in hand's share replaced by the stage's own
    // live estimate for its clips (JobStats.batchEta), which moves as the stage reports -- a redraw a chunk, as
    // Studio Mode's. Other steps: the run's own words.
    readonly property var stats: typeof JobStats !== "undefined" ? JobStats : null
    readonly property bool statsLive: !!stats && running && (runState === "running" || runState === "pausing")
                                      && (facts.stage === "depthcrafter" || facts.stage === "inpainting")
                                      && stats.stage === facts.stage
    readonly property real liveLeft: {
        if (!statsLive || stats.batchEta < 0 || !(facts.left_s >= 0)) return -1
        return Math.max(0, facts.left_s - (facts.left_cur_s || 0) + stats.batchEta)
    }
    // ...and counting down between the run's own updates (user, 2026-12-14: "a live eta ... it should work with the
    // 3 test scene option too"): the last figure less the running time since it came. The run's figure starts from
    // the estimate (simple.remaining's prior), so it is there from Scene Cut on, a test run's too. One tick a
    // minute (the words change at most that often: no redraw to speak of during the job); held while paused.
    readonly property real baseLeft: liveLeft >= 0 ? liveLeft : facts.left_s >= 0 ? facts.left_s : -1
    property real sinceBase: 0                          // ms of running since baseLeft last came
    property real lastTick: 0
    onBaseLeftChanged: { sinceBase = 0; lastTick = Date.now() }
    onRunStateChanged: lastTick = Date.now()
    Timer {
        objectName: "simpleLeftTicker"
        interval: 60000; repeat: true
        running: page.running && page.runState === "running" && page.baseLeft >= 0 && page.visible
        onTriggered: { const n = Date.now(); page.sinceBase += Math.max(0, n - page.lastTick); page.lastTick = n }
    }
    readonly property real leftNow: baseLeft < 0 ? -1 : Math.max(0, baseLeft - sinceBase / 1000)
    function durationText(s) {
        s = Math.max(0, Math.floor(s))
        const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60)
        return h ? (m ? h + " h " + m + " min" : h + " h") : (m ? m + " min" : "under a minute")
    }
    function leftWords(s) {
        if (s < 60) return "less than a minute left"
        const when = new Date(Date.now() + s * 1000), now = new Date()
        const days = Math.round((new Date(when.getFullYear(), when.getMonth(), when.getDate())
                                 - new Date(now.getFullYear(), now.getMonth(), now.getDate())) / 86400000)
        const day = days === 0 ? "" : days === 1 ? "tomorrow " : Qt.formatDate(when, "ddd") + " "
        return "about " + durationText(s) + " left  ·  done " + day + "around " + Qt.formatTime(when, "hh:mm")
    }
    // the scene in hand's frames (DepthCrafter and Inpainting, user 2026-11-19): "120 of 343 frames"
    readonly property int clipFrames: !statsLive ? 0 : facts.stage === "depthcrafter" ? stats.dcFrames : stats.frames
    readonly property string frameWords: clipFrames <= 0 ? ""
        : (facts.stage === "depthcrafter" ? Math.round(Math.max(0, sceneFrac) * clipFrames)
                                          : Math.min(stats.framesDone, clipFrames)) + " of " + clipFrames + " frames"

    Item {
        id: runPage
        objectName: "simpleRunning"
        visible: page.running && !page.showFinished
        anchors.fill: parent

        ColumnLayout {
            id: runCol
            x: 48; width: parent.width - 96
            anchors.bottom: parent.bottom; anchors.bottomMargin: 26
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                ColumnLayout {
                    spacing: 0
                    // one big number, the whole movie's (user, 2026-11-17); how far the stage is through the scene
                    // in hand goes small beside the words
                    RowLayout {
                        spacing: 10
                        Text {
                            objectName: "simplePercent"
                            text: Tr.t(page.runState === "finished" ? (page.trial ? "The test scenes are complete." : page.ac.movieTitle + " is complete.")
                                  : Math.floor((page.facts.progress || 0) * 100) + "%")
                            color: "#ffffff"; font.family: Theme.headingFont; font.weight: Font.DemiBold
                            font.pixelSize: page.runState === "finished" ? 40 : 56
                        }
                        OnPicture {
                            objectName: "simplePercentLabel"
                            visible: page.runState !== "finished"
                            Layout.alignment: Qt.AlignBottom; Layout.bottomMargin: 12
                            // a test run: its scenes, not the movie (user, 2026-12-14)
                            readonly property int n: page.facts.scenes || page.o.trial_scenes || 3
                            text: Tr.t(!page.trial ? "the whole movie" : n === 1 ? "this test scene" : "these " + n + " test scenes")
                            font.pixelSize: 13; color: Qt.rgba(1, 1, 1, 0.7)
                        }
                    }
                    RowLayout {
                        spacing: 14
                        OnPicture {
                            objectName: "simpleDoing"
                            font.pixelSize: 16
                            color: Qt.rgba(1, 1, 1, 0.85)
                            readonly property string why: page.ac && page.ac.reason && page.ac.reason !== "Paused as you asked." ? page.ac.reason : ""
                            text: Tr.t(page.runState === "paused" ? (why ? why : "Paused" + (page.facts.scenes ? "  ·  " + page.count("done") + " of " + page.facts.scenes + " scenes in 3D" : ""))
                                  : page.runState === "attention" ? "Waiting for you"
                                  : page.runState === "finished" ? page.count("done") + (page.trial ? " test" : "") + " scenes in 3D" + (page.count("failed") ? "  ·  " + page.count("failed") + " kept in 2D" : "")
                                  : (page.trial && page.facts.stage === "scenecut" ? "Cutting the test scenes..." : (page.facts.doing || "Starting"))
                                    + (page.facts.scene ? "  ·  " + (page.trial ? "test " : "") + "scene " + page.facts.scene + " of " + page.facts.scenes : ""))
                        }
                        OnPicture {
                            objectName: "simpleScenePercent"
                            visible: page.sceneFrac >= 0 && page.runState !== "finished"
                            font.pixelSize: 13; color: Qt.rgba(1, 1, 1, 0.6)
                            text: Tr.t("this scene " + Math.floor(page.sceneFrac * 100) + "%"
                                  + (page.frameWords ? "  ·  " + page.frameWords : ""))
                        }
                    }
                }
                Item { Layout.fillWidth: true }
                // the movie's title, bottom right across from the number (user, 2026-11-17: out of the top bar)
                ColumnLayout {
                    objectName: "simpleRunTitleBox"
                    Layout.alignment: Qt.AlignBottom | Qt.AlignRight
                    Layout.maximumWidth: runCol.width * 0.5
                    Layout.bottomMargin: 2
                    spacing: 2
                    Text {
                        Layout.alignment: Qt.AlignRight
                        text: Tr.t(page.trial ? (page.runState === "finished" ? "Test scenes in 3D" : "Trying test scenes")
                              : page.runState === "finished" ? "In 3D"
                              : page.runState === "paused" ? "Paused" : page.runState === "attention" ? "Waiting for you" : "Converting to 3D")
                        color: Qt.rgba(1, 1, 1, 0.72); font.family: Theme.bodyFont; font.pixelSize: 12
                    }
                    Text {
                        objectName: "simpleRunTitle"
                        Layout.alignment: Qt.AlignRight
                        Layout.maximumWidth: runCol.width * 0.5
                        horizontalAlignment: Text.AlignRight
                        text: Tr.t(page.ac && page.ac.movieTitle ? page.ac.movieTitle : "StereoCrafter")
                        color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 24; font.weight: Font.DemiBold
                        font.capitalization: Font.AllUppercase; font.letterSpacing: 0.5
                        wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                        lineHeight: 1.05
                        layer.enabled: page.liquidOn
                        layer.effect: GlassInk { backdrop: backLayer }
                    }
                }
            }
            // a TensorRT engine being built: a little bar of its own while it lasts (user, 2026-11-16)
            ColumnLayout {
                objectName: "simpleEngine"
                readonly property var b: page.ac ? page.ac.engineBuild : ({})
                visible: !!b.label
                Layout.preferredWidth: Math.min(620, runCol.width)
                Layout.maximumWidth: 620
                spacing: 5
                OnPicture {
                    objectName: "simpleEngineText"
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                    font.pixelSize: 12
                    color: Qt.rgba(1, 1, 1, 0.85)
                    readonly property var b: parent.b
                    text: Tr.t(!b.label ? "" : "Building a TensorRT engine for the " + b.label + "  ·  " + (b.phase || "")
                          + (b.fraction >= 0 ? "  " + Math.round(b.fraction * 100) + "%" : "")
                          + (b.minutes > 0 ? "  ·  " + b.minutes + " min" : "") + "  ·  once for this size")
                }
                ShimmerBar {
                    Layout.fillWidth: true
                    implicitHeight: 4
                    value: parent.b.fraction > 0 ? parent.b.fraction : 0
                    shimmer: false
                    track: Qt.rgba(1, 1, 1, 0.18)
                }
            }
            // the whole film, a segment per scene
            Item {
                id: strip
                objectName: "simpleStrip"
                Layout.fillWidth: true
                implicitHeight: 26
                visible: page.scenes.length > 0
                readonly property real gap: page.runs.length > 1 ? 1 : 0
                readonly property real per: page.scenes.length ? (width - gap * (page.runs.length - 1)) / page.scenes.length : 0
                // a segment per scene
                // each scene its own bar (user, 2026-11-17: "make the clip bars load individually for their progress"):
                // the empty track, filled as far as its steps are done in the colour of the furthest, the scene in hand
                // on through its step as the stage reports (whole percents: a redraw a percent, one segment)
                Repeater {
                    model: page.perScene ? page.scenes.length : 0
                    Rectangle {
                        id: seg
                        required property int index
                        readonly property var sc: page.scenes[index]
                        readonly property bool tall: sc.state === "now" || sc.state === "failed"
                        // (user, 2026-11-19) each step fills the WHOLE bar in its colour, the next step's colour
                        // then filling over it the same way: full white for the depth map, blue over the white
                        // as it splats, ... -- not the share of all its steps (a finished map was a fifth)
                        readonly property string base: sc.state === "failed" ? "" : (sc.base || "")
                        readonly property real step: sc.state === "now" && page.sceneFrac > 0
                                                     ? Math.min(1, Math.floor(page.sceneFrac * 100) / 100) : 0
                        objectName: "simpleSeg_" + index
                        x: page.edges[index][0] * strip.width + 1
                        width: Math.max(2, (page.edges[index][1] - page.edges[index][0]) * strip.width - 2)
                        height: tall ? 26 : 18
                        y: 26 - height
                        radius: 3
                        clip: true
                        color: sc.state === "failed" ? page.segColor("failed", "") : page.levelColors[""]
                        Rectangle {          // the furthest step done: the whole bar
                            objectName: "simpleSegFill_" + seg.index
                            width: seg.width; height: seg.height
                            radius: seg.radius
                            visible: seg.base !== ""
                            color: page.levelColors[seg.base]
                        }
                        Rectangle {          // the step in hand, filling over it in its own colour
                            objectName: "simpleSegStep_" + seg.index
                            width: seg.width * seg.step; height: seg.height
                            radius: seg.radius
                            visible: seg.step > 0
                            color: page.levelColors[seg.sc.level || ""]
                        }
                        Rectangle {          // the outline over the fill
                            anchors.fill: parent; radius: parent.radius; color: "transparent"
                            border.width: page.picked === seg.index || seg.sc.state === "failed" || seg.sc.state === "now" ? 2 : 0
                            border.color: page.segBorder(seg.sc.state, page.picked === seg.index)
                        }
                    }
                }
                Row {
                    visible: !page.perScene
                    anchors.fill: parent
                    spacing: strip.gap
                    Repeater {
                        model: page.perScene ? [] : page.runs
                        Rectangle {
                            required property var modelData
                            readonly property bool tall: modelData.state === "now" || modelData.state === "failed"
                            width: Math.max(modelData.state === "failed" || modelData.state === "now" ? 3 : 1, strip.per * modelData.n)
                            height: tall ? 26 : 18
                            y: 26 - height
                            radius: 2
                            readonly property bool isPicked: page.picked >= modelData.first && page.picked < modelData.first + modelData.n
                            color: page.segColor(modelData.state, modelData.level)
                            border.width: isPicked || modelData.state === "failed" || modelData.state === "now" ? 2 : 0
                            border.color: page.segBorder(modelData.state, isPicked)
                        }
                    }
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: (m) => {
                        const i = page.perScene ? page.sceneAt(m.x / Math.max(1, width))
                                : Math.max(0, Math.min(page.scenes.length - 1, Math.floor(m.x / Math.max(1, width) * page.scenes.length)))
                        page.picked = page.picked === i ? -1 : i
                    }
                }
            }
            Rectangle {      // before the scenes are known (Scene Cut): one bar
                visible: page.scenes.length === 0
                Layout.fillWidth: true; implicitHeight: 6; radius: 3
                color: Qt.rgba(1, 1, 1, 0.16)
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 18
                // the legend: every colour, with how many scenes have reached it (user, 2026-11-16; 2026-12-20)
                Repeater {
                    objectName: "simpleLegend"
                    model: [["Waiting", "", ""], ["Depth map", "depth", ""], ["Splatted", "splat", ""],
                            ["Inpainted", "inpaint", ""], ["Merged", "merge", ""], ["Kept in 2D", "", "failed"],
                            ["Working on", "", "now"]]
                    RowLayout {
                        required property var modelData
                        readonly property int n: modelData[2] === "failed" ? page.count("failed")
                                                 : modelData[2] === "now" ? page.count("now") : page.countLevel(modelData[1])
                        objectName: "simpleLegend_" + (modelData[2] || modelData[1] || "waiting")
                        spacing: 6
                        Rectangle {
                            width: 12; height: modelData[2] === "now" ? 14 : 10; radius: 2
                            color: modelData[2] === "now" ? "transparent" : page.segColor(modelData[2], modelData[1])
                            border.width: modelData[2] ? 2 : 0
                            border.color: page.segBorder(modelData[2], false)
                        }
                        OnPicture {
                            text: Tr.t(modelData[0] + (modelData[2] === "now" ? "" : "  " + parent.n))
                            font.pixelSize: 12; color: Qt.rgba(1, 1, 1, parent.n > 0 || modelData[2] === "now" ? 0.8 : 0.4)
                        }
                    }
                }
                Item { Layout.fillWidth: true }
                OnPicture { visible: page.scenes.length > 0; text: Tr.t("Click a scene to see it"); font.pixelSize: 12; color: Qt.rgba(1, 1, 1, 0.45) }
            }
            // the time left, under the legend on the right (user, 2026-11-16)
            OnPicture {
                objectName: "simpleTimeLeft"
                Layout.alignment: Qt.AlignRight
                color: Qt.rgba(1, 1, 1, 0.75)
                visible: text.length > 0
                text: Tr.t(page.runState === "finished" ? "took " + (page.facts.elapsed || "")
                      : page.leftNow >= 0 ? page.leftWords(page.leftNow)
                      : [page.facts.left || "", page.facts.done_at || ""].filter(x => x).join("  ·  "))
            }
        }

        // the run's buttons, under the top bar on the right (user, 2026-11-16)
        RowLayout {
            id: runButtons
            objectName: "simpleRunButtons"
            anchors.right: parent.right; anchors.rightMargin: 16
            y: topBar.y + topBar.height + 14
            spacing: 8
            AccentButton {
                objectName: "simplePause"
                visible: page.runState === "running" || page.runState === "starting"
                text: "Pause after this scene"; kind: "tonal"; iconGlyph: Theme.icon.pause
                onClicked: page.ac.pause()
                HoverTip { tip: "Finishes the scene in hand, then pauses. Nothing is lost." }
            }
            AccentButton {
                objectName: "simplePausing"
                visible: page.runState === "pausing"
                enabled: false
                text: "Pausing after this scene…"; kind: "tonal"; iconGlyph: Theme.icon.pause
            }
            AccentButton {
                objectName: "simpleResumeRun"
                visible: page.runState === "paused" || page.runState === "stopped"
                text: "Resume"; kind: "filled"; iconGlyph: Theme.icon.play
                onClicked: page.ac.resume()
            }
            AccentButton {
                objectName: "simpleViewFinished"
                visible: page.count("done") > 0
                text: "View finished 3D scenes"
                kind: page.runState === "finished" ? "filled" : "outline"
                iconGlyph: Theme.icon.picture
                onClicked: { finishedPage.load(); page.showFinished = true }
            }
            // after the test scenes: the whole movie, in its own project (user, 2026-11-17)
            AccentButton {
                objectName: "simpleConvertWhole"
                visible: page.trial && page.runState === "finished"
                text: "Convert the whole movie"; kind: "filled"; iconGlyph: Theme.icon.play
                onClicked: page.ac.convertWhole()
            }
            AccentButton {
                objectName: "simpleConvertAnother"
                visible: page.runState === "finished" || page.runState === "stopped"
                text: page.runState === "finished" && !page.trial ? "Convert another" : "Back to setup"
                kind: "ghost"; iconGlyph: Theme.icon.add
                onClicked: page.ac.dismiss()
            }
            // the rest in a menu (user, 2026-11-17: one main action on the running page)
            IconButton {
                id: moreButton
                objectName: "simpleMore"
                iconGlyph: Theme.icon.more; size: 34
                onClicked: moreMenu.opened ? moreMenu.close() : moreMenu.open()
                HoverTip { tip: moreMenu.opened ? "" : "More: Pause now, open the folder" }
                Popup {
                    id: moreMenu
                    objectName: "simpleMoreMenu"
                    onVisibleChanged: Theme.modals = Math.max(0, Theme.modals + (visible ? 1 : -1))
                    x: moreButton.width - width
                    y: moreButton.height + 8
                    width: 340
                    padding: 8
                    background: Item {
                        GlassFill { radius: 14; tint: page.barTint; strength: 0.6; blurAmount: 1.0; blurMax: 48 }
                        Rectangle { anchors.fill: parent; radius: 14; color: "transparent"; border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.2) }
                    }
                    contentItem: Column {
                        spacing: 2
                        Repeater {
                            model: [
                                { name: "simplePauseNow", glyph: Theme.icon.stop, text: "Pause now",
                                  note: page.facts.pause_now || "Stops at once.",
                                  on: page.runState === "running" || page.runState === "starting" || page.runState === "pausing",
                                  act: () => page.ac.pauseNow() },
                                { name: "simpleOpenFolder", glyph: Theme.icon.openFolder, text: "Open the project folder",
                                  note: "Every scene's files and the finished movie.", on: true, act: () => page.ac.openProject() }
                            ]
                            Rectangle {
                                required property var modelData
                                objectName: modelData.name
                                visible: modelData.on
                                width: 324; height: menuCol.implicitHeight + 16; radius: 10
                                color: menuHover.hovered ? Qt.rgba(1, 1, 1, 0.12) : "transparent"
                                Icon { x: 10; y: 10; glyph: modelData.glyph; size: 15; color: "#ffffff" }
                                Column {
                                    id: menuCol
                                    x: 36; y: 8; width: parent.width - 46; spacing: 2
                                    Text { text: Tr.t(modelData.text); color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 13 }
                                    Text { width: parent.width; wrapMode: Text.Wrap; text: Tr.t(modelData.note)
                                           color: Qt.rgba(1, 1, 1, 0.62); font.family: Theme.bodyFont; font.pixelSize: 11 }
                                }
                                HoverHandler { id: menuHover; cursorShape: Qt.PointingHandCursor }
                                TapHandler { onTapped: { moreMenu.close(); modelData.act() } }
                            }
                        }
                    }
                }
            }
        }

        // a scene's card, over its segment
        Frost {
            id: card
            objectName: "simpleSceneCard"
            visible: page.picked >= 0 && page.picked < page.scenes.length
            readonly property var sc: visible ? page.scenes[page.picked] : ({})
            readonly property var files: visible && page.ac ? page.ac.sceneFiles(sc.clip || "") : ({})
            readonly property real at: runCol.x + (page.perScene && page.picked >= 0 && page.picked < page.edges.length
                                                   ? (page.edges[page.picked][0] + page.edges[page.picked][1]) / 2 * strip.width
                                                   : (page.picked + 0.5) * strip.width / Math.max(1, page.scenes.length))
            width: 420; height: 132; radius: 14
            glass: 0.78                                 // dense enough that the words under it don't show
            x: Math.max(16, Math.min(parent.width - width - 16, at - width / 2))
            y: runCol.y + strip.y - height - 14
            RowLayout {
                anchors.fill: parent; anchors.margins: 14; spacing: 14
                Rectangle {
                    implicitWidth: 160; Layout.fillHeight: true; radius: 8; clip: true; color: Theme.trough
                    Image {
                        anchors.fill: parent; fillMode: Image.PreserveAspectCrop; asynchronous: true
                        source: card.files.source ? "image://clipthumb/h180/" + encodeURIComponent(card.files.source) : ""
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true; spacing: 4
                    Strong {
                        text: Tr.t("Scene " + (page.picked + 1) + "  ·  " + ({ done: "in 3D", now: "working on it", failed: "kept in 2D",
                                                                        partial: "part done", waiting: "waiting" })[card.sc.state || "waiting"])
                    }
                    Faint {
                        Layout.fillWidth: true; wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
                        font.pixelSize: 12; color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                        text: Tr.t(card.sc.state === "failed" ? (card.sc.error || "It couldn't be converted.")
                              : card.sc.clip || "")
                    }
                    RowLayout {
                        spacing: 6
                        AccentButton {
                            visible: !!card.files.merged
                            text: "Play in 3D"; kind: "filled"; iconGlyph: Theme.icon.play
                            onClicked: page.ac.openPath(card.files.merged)
                        }
                        AccentButton {
                            visible: !card.files.merged && !!card.files.source
                            text: "Play"; kind: "ghost"; iconGlyph: Theme.icon.play
                            onClicked: page.ac.openPath(card.files.source)
                        }
                    }
                }
            }
            Rectangle { x: card.at - card.x - 7; y: card.height - 7; width: 14; height: 14; rotation: 45; color: card.color }
        }

        // a problem: the run waits for you
        Frost {
            objectName: "simpleProblem"
            visible: page.runState === "attention" && !failedPop.visible
            anchors.horizontalCenter: parent.horizontalCenter
            y: Math.max(runButtons.y + runButtons.height + 14, runCol.y - height - 24)
            width: Math.min(720, parent.width - 96)
            height: probCol.implicitHeight + 44
            border.color: Theme.alpha(Theme.danger, 0.6)
            Rectangle { width: 5; radius: 2; color: Theme.danger; anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: 14 } }
            ColumnLayout {
                id: probCol
                x: 34; y: 22; width: parent.width - 56
                spacing: 8
                Text { text: Tr.t("Paused: it needs you"); color: Theme.fgIn(typeof parent !== "undefined" ? parent : null); font.family: Theme.headingFont; font.pixelSize: 20; font.weight: Font.DemiBold }
                Body {
                    Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                    text: Tr.t((page.ac ? page.ac.reason : "") + "  Everything finished so far is safe.")
                }
                RowLayout {
                    Layout.topMargin: 6
                    spacing: 10
                    AccentButton { objectName: "simpleProblemResume"; visible: !page.askFailed; text: "Try again"; kind: "filled"; iconGlyph: Theme.icon.refresh; onClicked: page.ac.resume() }
                    AccentButton { objectName: "simpleProblemScenes"; visible: page.askFailed; text: "Show the scenes"; kind: "filled"; onClicked: failedPop.open() }
                    AccentButton { text: "Stop"; kind: "outline"; onClicked: page.ac.stop() }
                    Item { Layout.fillWidth: true }
                    AccentButton {
                        text: "Enter Studio Mode"; kind: "ghost"; iconGlyph: Theme.icon.layers
                        onClicked: page.ac.setSimpleMode(false)
                        HoverTip { tip: "Every stage and setting, to look into it. The run stays paused; Switch to Auto Mode (top right) brings you back." }
                    }
                }
            }
        }
    }

    // a scene has just failed: offered for two minutes, then left for the question before the join (user, 2026-12-27)
    Frost {
        id: offerCard
        objectName: "sceneOffer"
        readonly property var offers: page.ac ? page.ac.failedOffers : []
        readonly property var first: offers.length ? offers[0] : ({})
        readonly property bool waits: !!page.ac && page.ac.offerWaits
        property int secs: 0
        function count() {
            let t = 0
            for (const o of offers) t = Math.max(t, o.until_ms)
            const s = Math.max(0, Math.ceil((t - Date.now()) / 1000))
            secs = waits ? s : Math.ceil(s / 15) * 15
        }
        function numberOf(clip) {
            const list = page.scenes
            for (let i = 0; i < list.length; i++) if (list[i].clip === clip) return i + 1
            return 0
        }
        onOffersChanged: count()
        onWaitsChanged: count()
        // every second only while the run stands still; a stage at work is redrawn for every 15 s at most
        Timer { interval: offerCard.waits ? 1000 : 15000; repeat: true; running: offerCard.visible; onTriggered: offerCard.count() }
        visible: page.running && offers.length > 0
        z: 5                                        // over the finished scenes' page too
        glass: 0.78
        width: Math.min(560, parent.width - 96); height: offerRow.implicitHeight + 36
        anchors.horizontalCenter: parent.horizontalCenter
        y: runButtons.y + runButtons.height + 14
        border.color: Theme.alpha(Theme.danger, 0.6)
        RowLayout {
            id: offerRow
            x: 18; y: 18; width: parent.width - 36; spacing: 16
            Rectangle {
                Layout.preferredWidth: 150; Layout.preferredHeight: 84; Layout.alignment: Qt.AlignTop
                radius: 8; clip: true; color: Theme.trough
                Image {
                    anchors.fill: parent; fillMode: Image.PreserveAspectCrop; asynchronous: true
                    readonly property var files: offerCard.first.clip && page.ac ? page.ac.sceneFiles(offerCard.first.clip) : ({})
                    readonly property string file: files.source || files.source_failed || ""
                    source: file ? "image://clipthumb/h180/" + encodeURIComponent(file) : ""
                }
            }
            ColumnLayout {
                Layout.fillWidth: true; spacing: 5
                Strong {
                    objectName: "sceneOfferTitle"
                    Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 15
                    text: Tr.t(offerCard.offers.length > 1 ? offerCard.offers.length + " scenes couldn't be converted"
                               : "Scene " + offerCard.numberOf(offerCard.first.clip) + " couldn't be converted")
                }
                Faint {
                    Layout.fillWidth: true; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
                    font.pixelSize: 12; color: Theme.fgMutedIn(offerCard)
                    text: Tr.t(offerCard.first.error || "It couldn't be converted.")
                }
                Faint {
                    objectName: "sceneOfferTime"
                    Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 12; color: Theme.fgMutedIn(offerCard)
                    readonly property string clock: Math.floor(offerCard.secs / 60) + ":" + ("0" + offerCard.secs % 60).slice(-2)
                    text: Tr.t("With no answer in " + clock + ", you're asked again at the end.")
                }
                RowLayout {
                    Layout.topMargin: 4; spacing: 8
                    AccentButton {
                        objectName: "sceneOfferRedo"
                        text: offerCard.offers.length > 1 ? "Redo them" : "Redo it"; kind: "filled"; iconGlyph: Theme.icon.refresh
                        onClicked: page.ac.redoOffered()
                        HoverTip { tip: "Runs again as soon as the step in hand is done." }
                    }
                    AccentButton {
                        objectName: "sceneOfferLeave"
                        text: "Leave for the end"; kind: "ghost"
                        onClicked: page.ac.leaveOffered()
                    }
                }
            }
        }
    }

    // ======================================== 3. finished scenes ========================================
    Item {
        id: finishedPage
        objectName: "simpleFinished"
        visible: page.running && page.showFinished
        anchors.fill: parent
        property var items: []
        function load() { items = page.ac ? page.ac.finishedScenes() : [] }

        RowLayout {
            x: 48; y: topBar.y + topBar.height + 20; width: parent.width - 96
            AccentButton { objectName: "simpleBack"; text: "Back"; kind: "ghost"; iconGlyph: Theme.icon.left; onClicked: page.showFinished = false }
            Item { Layout.fillWidth: true }
        }
        ColumnLayout {
            anchors.horizontalCenter: parent.horizontalCenter
            y: topBar.y + topBar.height + 20; spacing: 4
            Text {
                Layout.alignment: Qt.AlignHCenter
                objectName: "simpleFinishedTitle"
                text: Tr.t("Finished 3D scenes")
                color: "#ffffff"; font.family: Theme.headingFont; font.pixelSize: 32; font.weight: Font.DemiBold
                layer.enabled: page.liquidOn
                layer.effect: GlassInk { backdrop: backLayer }
            }
            OnPicture {
                Layout.alignment: Qt.AlignHCenter
                color: Qt.rgba(1, 1, 1, 0.7); font.pixelSize: 14
                text: Tr.t(finishedPage.items.length + " of " + page.scenes.length + " scenes  ·  flick through them, click one to watch it")
            }
        }
        PathView {
            id: carousel
            objectName: "simpleCarousel"
            anchors.fill: parent
            anchors.topMargin: topBar.y + topBar.height + 110; anchors.bottomMargin: 130
            model: finishedPage.items
            pathItemCount: Math.min(7, count)
            preferredHighlightBegin: 0.5; preferredHighlightEnd: 0.5
            highlightMoveDuration: Theme.dur(300)
            snapMode: PathView.SnapToItem
            path: Path {
                startX: -60; startY: carousel.height * 0.6
                PathAttribute { name: "s"; value: 0.55 }
                PathAttribute { name: "o"; value: 0.75 }
                PathAttribute { name: "zz"; value: 0 }
                PathQuad { x: carousel.width / 2; y: carousel.height * 0.5; controlX: carousel.width / 4; controlY: carousel.height * 0.5 }
                PathAttribute { name: "s"; value: 1.0 }
                PathAttribute { name: "o"; value: 1.0 }
                PathAttribute { name: "zz"; value: 10 }
                PathQuad { x: carousel.width + 60; y: carousel.height * 0.6; controlX: carousel.width * 3 / 4; controlY: carousel.height * 0.5 }
                PathAttribute { name: "s"; value: 0.55 }
                PathAttribute { name: "o"; value: 0.75 }
                PathAttribute { name: "zz"; value: 0 }
            }
            delegate: Item {
                id: tile
                required property var modelData
                required property int index
                readonly property bool current: PathView.isCurrentItem
                width: Math.min(420, carousel.width * 0.36); height: width * 0.5625
                scale: PathView.s || 0.5
                opacity: PathView.o || 0.3
                z: PathView.zz || 0
                Rectangle {
                    anchors.fill: parent; radius: 14; clip: true; color: Theme.trough
                    border.width: tile.current ? 2 : 0; border.color: Theme.accent
                    Image {
                        anchors.fill: parent; anchors.margins: tile.current ? 2 : 0
                        // loaded in place: seven tiles at most, once, as the page opens (asynchronous
                        // loads on a PathView's tiles were seen never to land, 2026-11-16)
                        fillMode: Image.PreserveAspectCrop; asynchronous: false
                        source: tile.modelData.source ? "image://clipthumb/h360/" + encodeURIComponent(tile.modelData.source) : ""
                    }
                }
                Rectangle {
                    visible: tile.current
                    anchors.centerIn: parent; width: 64; height: 64; radius: 32
                    color: Qt.rgba(0, 0, 0, 0.55); border.width: 2; border.color: "#ffffff"
                    Icon { anchors.centerIn: parent; anchors.horizontalCenterOffset: 3; glyph: Theme.icon.play; size: 24; color: "#ffffff" }
                }
                Rectangle {
                    anchors { left: parent.left; bottom: parent.bottom; margins: 10 }
                    width: cap.implicitWidth + 14; height: 22; radius: 11; color: Qt.rgba(0, 0, 0, 0.65)
                    Text { id: cap; anchors.centerIn: parent; text: Tr.t(tile.modelData.clip); color: "#ffffff"; font.family: Theme.bodyFont; font.pixelSize: 11 }
                }
                TapHandler {
                    onTapped: tile.current ? page.ac.openPath(tile.modelData.merged) : (carousel.currentIndex = tile.index)
                }
            }
        }
        OnPicture {
            visible: finishedPage.items.length === 0
            anchors.centerIn: parent
            text: Tr.t("No scene is in 3D yet.")
            color: Qt.rgba(1, 1, 1, 0.7)
        }
        RowLayout {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom; anchors.bottomMargin: 52
            spacing: 12
            AccentButton {
                objectName: "simplePlayScene"
                visible: finishedPage.items.length > 0
                text: "Play this scene in 3D"; kind: "filled"; iconGlyph: Theme.icon.play; implicitHeight: 44
                onClicked: page.ac.openPath(finishedPage.items[carousel.currentIndex].merged)
            }
            AccentButton { text: "Open folder"; kind: "outline"; iconGlyph: Theme.icon.openFolder; implicitHeight: 44; onClicked: page.ac.openProject() }
        }
    }

    // ======================================== drop a movie (user, 2026-11-17) ========================================
    readonly property var otherRecent: page.ac ? page.ac.recentMovies.filter(r => !r.current) : []
    DropArea {
        id: dropZone
        objectName: "simpleDrop"
        anchors.fill: parent
        enabled: !page.running
        onEntered: (drag) => { if (drag.hasUrls) drag.accept(Qt.CopyAction) }
        onDropped: (drop) => {
            if (drop.hasUrls && drop.urls.length) {
                page.ac.dropMovie(drop.urls[0].toString())
                drop.accept(Qt.CopyAction)
            }
        }
    }
    Frost {
        objectName: "simpleDropHint"
        visible: dropZone.containsDrag
        anchors.fill: parent; anchors.margins: 24
        glass: 0.35
        border.width: 2; border.color: Theme.alpha(Theme.accent, 0.9)
        Column {
            anchors.centerIn: parent; spacing: 10
            Icon { anchors.horizontalCenter: parent.horizontalCenter; glyph: Theme.icon.video; size: 44; color: "#ffffff" }
            Text { anchors.horizontalCenter: parent.horizontalCenter; text: Tr.t("Drop the movie to convert it")
                   color: "#ffffff"; font.family: Theme.headingFont; font.pixelSize: 24; font.weight: Font.DemiBold
                   layer.enabled: page.liquidOn
                   layer.effect: GlassInk { backdrop: backLayer } }
        }
    }

    // ======================================== Advanced settings ========================================
    AutoConvertAdvanced {
        id: advanced
        ac: page.ac
        onChooseMovie: moviePick.open()
        onChooseProject: projectPick.open()
    }

    FailedScenesPopup { id: failedPop; ac: page.ac }

    // Start Over: asked first; the run file is renamed, never deleted
    function askStartOver() {
        if (!page.prompt) return
        page.prompt.ask({
            title: "Start this conversion over?",
            message: "The paused run in this project is set aside: its record is renamed and nothing else is touched, "
                     + "so the files it made stay where they are. The next Convert begins again from the scenes.",
            buttons: [{ text: "Start over", code: 1, kind: "danger" }, { text: "Cancel", code: 0, kind: "ghost" }],
            focusIndex: 1,
            onDone: (code) => { if (code === 1) page.ac.discardRun() }
        })
    }
}
