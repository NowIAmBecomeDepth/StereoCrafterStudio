import QtQuick
import QtQuick.Controls.Basic
import Studio

// The window caption, drawn here so it takes the palette -- over glass too,
// where DWM can only draw a caption frosted OR coloured. Transparent: the
// window's tinted ground shows through, so the bar is the same frosted,
// palette-tinted sheet as the page.
//
// Dragging, double-click, snapping and the system menu stay Windows' own:
// WinFrame (platform_win.WindowFrame) reports this bar as HTCAPTION and the
// maximise button as HTMAXBUTTON, which is what brings up Windows 11's snap
// layouts. That button is non-client, so its hover/press come from WinFrame.
Item {
    id: bar
    objectName: "titleBar"
    property var window: null
    readonly property bool maximized: window && window.visibility === Window.Maximized
    readonly property bool windowActive: window ? window.active : true
    readonly property alias minButton: minBtn
    readonly property alias maxButton: maxBtn
    readonly property alias closeButton: closeBtn
    readonly property real buttonsWidth: buttons.width      // the window's three buttons (Main's VRAM pill sits left of them)
    // The WindowFrame that owns this caption: Main's, or the console window's own.
    property var frame: typeof WinFrame !== "undefined" ? WinFrame : null
    readonly property bool nativeFrame: frame !== null && frame.active
    // centred in the bar (Main: the movie's name, Shell.projectName)
    property string centerText: ""
    // Main (user, 2026-10-01): the name is a button that picks the project
    // folder; with none set it says so. Client area, not caption (Main hands
    // centerButton to WinFrame with the other buttons).
    property bool centerClickable: false
    signal centerClicked()
    readonly property alias centerButton: centre
    // Main (user, 2026-10-25): the app's name in the top-left corner opens the manual at its contents.
    // Client area too, when clickable (Main hands nameButton to WinFrame).
    property bool nameClickable: false
    signal nameClicked()
    readonly property alias nameButton: nameBtn
    // Main (2026-11-12): a chip right of the project name, the chapter every stage is on
    // (Shell.commonChapter); "" hides it, and so does a window too narrow for it (it gives
    // way before the name does). Client area too (Main hands chipButton to WinFrame).
    property string chipText: ""
    signal chipClicked()
    readonly property alias chipButton: chip
    // A button just right of the name (user, 2026-11-16: Auto Convert); "" hides it. `actionActive`
    // tints it (a still colour: a run is going).
    property string actionText: ""
    property string actionTip: ""
    property bool actionActive: false
    signal actionClicked()
    readonly property alias actionButton: action

    implicitHeight: 32 + roomAbove
    property real roomAbove: 0          // the main window's: more over its VRAM pill (user, 2026-12-21)

    function toggleMaximized() {
        if (!window) return
        if (maximized) window.showNormal()
        else window.showMaximized()
    }

    // the name as a button, behind it (as the project name's): its hover, press and tip
    Item {
        id: nameBtn
        objectName: "titleName"
        x: leftRow.x - 6
        width: leftRow.width + 10
        height: bar.height - 6
        anchors.verticalCenter: parent.verticalCenter
        anchors.verticalCenterOffset: leftRow.anchors.verticalCenterOffset
        Rectangle {
            anchors.fill: parent
            radius: 7
            visible: bar.nameClickable
            color: nameTap.pressed ? Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.12) : nameHover.hovered ? Theme.hover : "transparent"
            Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
        }
        HoverHandler { id: nameHover; enabled: bar.nameClickable; cursorShape: Qt.PointingHandCursor }
        TapHandler { id: nameTap; enabled: bar.nameClickable; onTapped: bar.nameClicked() }
        HoverTip { tip: bar.nameClickable ? "Open the manual" : "" }
    }
    // Auto Convert's Cinema mode (user, 2026-11-16): the name alone, letter-spaced, over the movie
    property bool cinema: false
    // ...set lower there, so the gap above its capitals matches the one to their left (user, 2026-11-16)
    // ...in the ink the frame behind it asks for: white, or black over a bright top (AutoConvert.headerDark)
    property color cinemaInk: "#ffffff"            // the name
    property color cinemaCaptionInk: "#ffffff"     // the action pill and the window's buttons, on the right
    Behavior on cinemaInk { ColorAnimation { duration: Theme.dur(400) } }
    Behavior on cinemaCaptionInk { ColorAnimation { duration: Theme.dur(400) } }
    property real cinemaDrop: 24                // capitals 33 px down, 33 px in (measured)

    // the caption's frosted band under Liquid Glass, as the stage strip's (user, 2026-12-04: "add the frosted blur
    // background to the very top project area"): across the whole bar, under the name, the project and the buttons
    FrostBand {
        objectName: "titleFrost"
        z: -1
        // the whole bar, up to the window's top edge (user, 2026-12-04: "the frost can go all the way to the top for
        // the title bar"): its fade above and at the sides falls outside the window, only the one below shows
        x: 0
        width: bar.width
        y: 0
        height: bar.height
        radius: 0
        fade: 18
        visible: Theme.liquid && !!Theme.liquidSoft && !!Theme.liquidBackdrop && !bar.cinema
    }

    Row {
        id: leftRow
        visible: !bar.cinema          // Cinema mode draws the name in its own glass bar (user, 2026-11-16)
        // no app icon before the name, and the name further in and lower (user, 2026-12-02: "a larger
        // diagonal gap like auto mode")
        x: bar.cinema ? 32 : 24
        anchors.verticalCenter: parent.verticalCenter
        anchors.verticalCenterOffset: bar.cinema ? bar.cinemaDrop : 4
        spacing: 8
        // the name letter-spaced in capitals, as Cinema mode's (user, 2026-11-16: "lets add that to regular
        // studio mode too"); a size smaller in the 32 px caption
        Text {
            objectName: "titleName"
            anchors.verticalCenter: parent.verticalCenter
            // Studio's own name with a 2 after it (user, 2026-12-14: "add a 2 to the sc studio title in the splash screen
            // and the top left corner of the window"); the window's title (taskbar, single-instance lookup) stays as it is
            text: Tr.t(!bar.window ? "" : bar.window.title.replace(/^StereoCrafter Studio/, "StereoCrafter Studio 2").toUpperCase())
            color: bar.cinema ? bar.cinemaInk : bar.windowActive ? Theme.groundInk : Theme.groundInkFaint
            font.family: Theme.headingFont
            font.pixelSize: bar.cinema ? 15 : 13
            font.letterSpacing: bar.cinema ? 3 : 2.5
            font.weight: Font.DemiBold
            Behavior on color { ColorAnimation { duration: Theme.dur(160) } }
        }
        // 3D glasses beside the name (user, 2026-09-28), in the caption's colour
        GlassesIcon {
            objectName: "titleGlasses"
            visible: !bar.cinema
            anchors.verticalCenter: parent.verticalCenter
            anchors.verticalCenterOffset: -1
            width: 26
            height: implicitHeight
            implicitWidth: 26
            color: bar.windowActive ? Theme.groundInk : Theme.groundInkFaint
            Behavior on color { ColorAnimation { duration: Theme.dur(160) } }
        }
    }

    component CaptionButton: Item {
        id: btn
        property string glyph: ""
        property bool danger: false
        readonly property bool hoverRaw: hover.hovered
        readonly property bool pressRaw: tap.pressed
        property bool hovered: hoverRaw
        property bool pressed: pressRaw
        signal clicked()
        width: 46
        height: bar.height

        Rectangle {
            anchors.fill: parent
            color: btn.danger && (btn.hovered || btn.pressed)
                   ? (btn.pressed ? "#b3251a" : "#c42b1c")
                   : (btn.pressed ? Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.12) : (btn.hovered ? Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.08) : "transparent"))
            Behavior on color { ColorAnimation { duration: Theme.dur(100) } }
        }
        Icon {
            anchors.centerIn: parent
            glyph: btn.glyph
            size: 10
            color: btn.danger && (btn.hovered || btn.pressed) ? "#ffffff"
                   : bar.cinema ? Theme.alpha(bar.cinemaCaptionInk, bar.windowActive ? 1 : 0.6)
                   : (bar.windowActive ? Theme.groundInk : Theme.groundInkFaint)
        }
        HoverHandler { id: hover }
        TapHandler { id: tap; onTapped: btn.clicked() }
    }

    // The movie, centred on the window; it gives way (elides) before it
    // would reach the name on the left or the caption buttons.
    Item {
        id: centre
        objectName: "titleCenter"
        readonly property bool empty: bar.centerText === ""
        readonly property string shown: empty ? "Select project folder…" : bar.centerText
        visible: !empty || bar.centerClickable
        readonly property real room: Math.max(0, Math.min(bar.width / 2 - leftRow.width - leftRow.x - 24,
                                                          bar.width / 2 - buttons.width - 24
                                                          - (action.visible ? action.width + 14 : 0)))
        readonly property real pad: bar.centerClickable ? 10 : 0
        readonly property real iconW: bar.centerClickable ? 13 + 7 : 0
        width: Math.min(centreText.implicitWidth + iconW + 2 * pad, 2 * room)
        height: bar.height - 6
        x: (bar.width - width) / 2
        anchors.verticalCenter: parent.verticalCenter

        Rectangle {
            anchors.fill: parent
            radius: 7
            visible: bar.centerClickable
            color: centreTap.pressed ? Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.12) : centreHover.hovered ? Theme.hover : "transparent"
            Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
        }
        Icon {
            id: centreIcon
            visible: bar.centerClickable
            x: centre.pad
            anchors.verticalCenter: parent.verticalCenter
            glyph: Theme.icon.project
            size: 13
            color: Theme.accentInk
        }
        Text {
            id: centreText
            x: centre.pad + centre.iconW
            width: centre.width - x - centre.pad
            anchors.verticalCenter: parent.verticalCenter
            text: Tr.t(centre.shown)
            elide: Text.ElideRight
            color: !bar.windowActive ? Theme.groundInkFaint : centre.empty ? Theme.alpha(Theme.groundInk, 0.7)
                                                                           : Theme.groundInk
            font.family: Theme.headingFont
            font.pixelSize: 13
            font.weight: Font.DemiBold
            font.letterSpacing: 0.4
            Behavior on color { ColorAnimation { duration: Theme.dur(160) } }
        }
        HoverHandler { id: centreHover; enabled: bar.centerClickable; cursorShape: Qt.PointingHandCursor }
        TapHandler { id: centreTap; enabled: bar.centerClickable; onTapped: bar.centerClicked() }
        HoverTip {
            tip: bar.centerClickable ? (centre.empty ? "Pick the project folder: a movie's, or a show's (its seasons and episodes are found inside)."
                                                     : "The project: click to pick another project folder.") : ""
        }
    }

    // The action button, beside the window's buttons (user, 2026-11-16: "move that button next to the windows
    // -OX buttons")
    Item {
        id: action
        objectName: "titleAction"
        readonly property real gap: 10
        visible: bar.actionText !== ""
        width: actionLabel.implicitWidth + 22
        height: 22
        x: buttons.x - width - gap
        anchors.verticalCenter: parent.verticalCenter

        Rectangle {
            anchors.fill: parent
            radius: height / 2
            readonly property color ink: bar.actionActive ? Theme.accent : bar.cinema ? bar.cinemaCaptionInk : Theme.groundInk
            color: actionTap.pressed ? Theme.alpha(ink, 0.22)
                   : actionHover.hovered ? Theme.alpha(ink, 0.14) : Theme.alpha(ink, bar.actionActive ? 0.1 : 0.05)
            border.width: 1
            border.color: Theme.alpha(ink, actionHover.hovered ? 0.6 : 0.3)
            Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
        }
        Text {
            id: actionLabel
            anchors.centerIn: parent
            text: Tr.t(bar.actionText)
            color: bar.cinema ? Theme.alpha(bar.cinemaCaptionInk, bar.windowActive ? 1 : 0.6)
                   : !bar.windowActive ? Theme.groundInkFaint : bar.actionActive ? Theme.accentInk : Theme.groundInk
            font.family: Theme.bodyFont
            font.pixelSize: 12
        }
        HoverHandler { id: actionHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { id: actionTap; onTapped: bar.actionClicked() }
        HoverTip { tip: bar.actionTip }
    }

    // The chapter chip, just right of the project name
    Item {
        id: chip
        objectName: "titleChapterChip"
        readonly property real gap: 6
        width: Math.min(chipLabel.implicitWidth + 22, 200)
        height: 22
        x: centre.x + centre.width + gap
        anchors.verticalCenter: parent.verticalCenter
        // shown only while it clears the caption buttons
        visible: bar.chipText !== "" && centre.visible && !centre.empty
                 && x + width <= bar.width - buttons.width - 16 - (action.visible ? action.width + action.gap : 0)

        Rectangle {
            anchors.fill: parent
            radius: height / 2
            color: chipTap.pressed ? Theme.alpha(Theme.accent, 0.26)
                   : chipHover.hovered ? Theme.alpha(Theme.accent, 0.18) : Theme.alpha(Theme.accent, 0.1)
            border.width: 1
            border.color: Theme.alpha(Theme.accent, chipHover.hovered ? 0.7 : 0.4)
            Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
        }
        Text {
            id: chipLabel
            anchors.centerIn: parent
            width: Math.min(implicitWidth, chip.width - 18)
            text: Tr.t(bar.chipText)
            elide: Text.ElideRight
            color: bar.windowActive ? Theme.accentInk : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: 12
            font.italic: bar.chipText === "Mixed"
        }
        HoverHandler { id: chipHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { id: chipTap; onTapped: bar.chipClicked() }
        HoverTip {
            tip: bar.chipText === "Mixed"
                 ? "The stages are on different chapters. Click to put every stage on one chapter; each stage's "
                   + "own chapter picker can still change just that stage."
                 : "One chapter for every stage. Click to pick another; each stage's own chapter picker can "
                   + "still change just that stage."
        }
    }

    Row {
        id: buttons
        anchors.right: parent.right
        height: parent.height
        CaptionButton {
            id: minBtn
            objectName: "captionMin"
            glyph: ""                          // ChromeMinimize
            onClicked: if (bar.window) bar.window.showMinimized()
        }
        CaptionButton {
            id: maxBtn
            objectName: "captionMax"
            glyph: bar.maximized ? "" : "" // ChromeRestore / ChromeMaximize
            // Non-client under WinFrame (for snap layouts): Qt sees no mouse here.
            hovered: bar.nativeFrame ? bar.frame.maxHovered : hoverRaw
            pressed: bar.nativeFrame ? bar.frame.maxPressed : pressRaw
            onClicked: if (!bar.nativeFrame) bar.toggleMaximized()
        }
        CaptionButton {
            id: closeBtn
            objectName: "captionClose"
            glyph: ""                          // ChromeClose
            danger: true
            onClicked: if (bar.window) bar.window.close()
        }
    }

    Connections {
        target: bar.nativeFrame ? bar.frame : null
        function onMaximizeClicked() { bar.toggleMaximized() }
    }
}
