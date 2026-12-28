import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Effects
import QtQuick.Layouts
import Studio

// The look, one click away (user, 2026-09-27; as the Qt showcase's palette
// picker): a header button showing the current palette -- its two tones and
// its name -- left of Beginner Mode. Its popup grows out of the button with two pages, one per look (user,
// 2026-12-07): Liquid Glass (the accent, the gradients, the light streaks, the textures, the glass's dials) and
// Minimalist (the classic palettes, outlines, film grain, Frosted Glass). UI Scale and the app icon are in
// Settings > Appearance.
Item {
    id: root
    objectName: "themePicker"
    property var window: null            // Main: setGlass(), autoZoom
    // the page is the look (user, 2026-12-07): 0 Liquid Glass, 1 Minimalist (the classic palettes)
    property int page: Shell.liquidGlass ? 0 : 1
    function pick(i) {
        Shell.liquidGlass = i === 0
        page = Qt.binding(() => Shell.liquidGlass ? 0 : 1)
    }
    function pickPicture() { liquidImageDlg.open() }
    // six accents worked out from the background in use (user, 2026-12-07: "a color picker that calculates
    // complimentary colors for the theme, maybe 6 at once"): its main hue -- the stops' hues averaged round the
    // wheel, the strongest weighing most -- then the complement, the split complements, the triad, and the
    // background's own strongest colour, all at an accent's strength (lighter on dark, deeper on light)
    readonly property var accentIdeaNames: ["Complement", "Split, warm side", "Split, cool side", "Triad",
                                            "Triad, other side", "From the background"]
    readonly property var accentIdeas: {
        const stops = Shell.liquidTexture === "picture" ? [] : Theme.liquidGradientColors(Shell.liquidGradient)
        let x = 0, y = 0, w = 0, own = -1, ownW = -1
        for (const s of stops) {
            const c = Qt.color(s)
            if (c.hsvHue < 0) continue
            const wt = c.hsvSaturation * c.hsvValue
            x += Math.cos(c.hsvHue * 2 * Math.PI) * wt
            y += Math.sin(c.hsvHue * 2 * Math.PI) * wt
            w += wt
            if (wt > ownW) { ownW = wt; own = c.hsvHue }
        }
        if (w < 0.05) return accentPresets.slice(0, 6)        // grey, or your own picture: the themes' own
        let h = Math.atan2(y, x) / (2 * Math.PI)
        if (h < 0) h += 1
        const v = Theme.isDark ? 0.95 : 0.68
        const hex = (hh, s) => String(Qt.hsva(((hh % 1) + 1) % 1, s, v, 1)).slice(0, 7)
        return [hex(h + 0.5, 0.62), hex(h + 0.5 - 1 / 12, 0.58), hex(h + 0.5 + 1 / 12, 0.58),
                hex(h + 1 / 3, 0.56), hex(h + 2 / 3, 0.56), hex(own, 0.66)]
    }
    // Under Liquid Glass the Themes page is a colour wheel for the accent (user, 2026-12-04: "instead of selecting
    // the non glass themes while glass is active, change them to just selecting the accent color the user wants
    // with a color wheel"): the theme then gives only dark or light. Brightness is the wheel's slider.
    QtObject {
        id: accentKnobs
        property real value: 1.0
        property bool syncing: false
        onValueChanged: if (!syncing && Theme.ownAccent) root.setAccent(Qt.hsva(Math.max(0, Theme.accent.hsvHue),
                                                                              Theme.accent.hsvSaturation, value, 1))
    }
    function setAccent(c) { Shell.liquidAccent = String(Qt.color(c)).slice(0, 7) }
    // the preset being named (the PRESETS row's Save Current…)
    property bool presetNaming: false
    function savePreset(name) {           // the name from the box (its id is not in scope up here)
        const n = String(name).trim()
        if (n === "") return
        Shell.saveGlassPreset(n)
        presetNaming = false
    }
    function syncAccentKnobs() {
        accentKnobs.syncing = true
        accentKnobs.value = Math.max(0.2, Theme.accent.hsvValue)
        accentKnobs.syncing = false
    }
    // the theme's own accents, one of each, as quick picks beside the wheel
    readonly property var accentPresets: {
        const seen = {}, out = []
        for (const p of Theme.palettes) {
            const c = String(Qt.color(p.accent)).slice(0, 7).toLowerCase()
            if (!seen[c]) { seen[c] = true; out.push(c) }
        }
        return out.slice(0, 14)
    }
    property bool made: false            // its pages exist (bodyLoader)
    // its pages made in the background (Main, once Studio has started), a piece per frame
    function prebuild() { if (!made) { bodyLoader.asynchronous = true; made = true } }
    implicitWidth: button.width
    implicitHeight: 30
    readonly property alias opened: popup.opened
    function open() { popup.open() }
    function close() { popup.close() }

    // the palette's two tones: its ground, its accent as the dot
    component Swatch: Rectangle {
        property var p
        property int size: 28
        width: size; height: size; radius: size / 2
        color: p ? p.bg : "black"
        border.width: 1
        border.color: Theme.borderStrong
        Rectangle {
            anchors.centerIn: parent
            width: parent.width * 0.5; height: width; radius: width / 2
            color: parent.p ? parent.p.accent : "white"
            border.width: 1
            border.color: Theme.alpha("#000000", 0.25)
        }
    }
    // the popout's dials (user, 2026-12-20): a dial, not a slider, for the room; the scroll wheel never turns one
    component GDial: DialField {
        store: Shell
        wheel: false
        size: 56
    }
    component Heading: Text {
        color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.tabFont
        font.pixelSize: Theme.smallSize
        font.letterSpacing: 1.2
        Layout.topMargin: 4
    }

    // a 1 x 1 texture for the tiles' `picture` sampler: they never draw the picture, but the shader declares it
    Rectangle { id: texStub; width: 1; height: 1; color: "black"; visible: false; layer.enabled: true }
    FileDialog {
        id: liquidImageDlg
        title: Tr.t("A picture for Liquid Glass to bend")
        nameFilters: ["Pictures (*.png *.jpg *.jpeg *.webp *.bmp)", "All files (*)"]
        onAccepted: {
            Shell.liquidImage = Shell.urlToPath(selectedFile)
            Shell.liquidOwnImage = Shell.liquidImage       // kept apart from the light streak pictures (2026-12-08)
            Shell.liquidTexture = "picture"
        }
    }

    Rectangle {
        id: button
        objectName: "themeButton"
        width: row.implicitWidth + 22
        height: 30
        radius: 15
        // under Liquid Glass the stage key's glass as it looks held (user, 2026-12-06); the glass answers the hover
        color: themeKeyGlass.visible ? "transparent" : hover.hovered || popup.opened ? Theme.hover : "transparent"
        border.width: themeKeyGlass.visible ? 0 : 1
        border.color: Theme.liquid ? Theme.alpha(Theme.groundInk, 0.28) : Theme.border
        KeyGlass { id: themeKeyGlass; objectName: "themeButtonGlass"; held: themeTap.pressed }
        Behavior on color { ColorAnimation { duration: Theme.dur(160) } }
        Row {
            id: row
            anchors.centerIn: parent
            spacing: 8
            // (under glass: the ground's neutral and the accent in use, the wheel's if one is picked)
            Swatch { anchors.verticalCenter: parent.verticalCenter; size: 16
                     p: Theme.liquid ? ({ bg: Theme.liquidOwnNeutral, accent: Theme.accent }) : Theme.p }
            MorphLabel {
                anchors.verticalCenter: parent.verticalCenter
                // under Liquid Glass the theme gives only dark / light and the accent: the look's name instead
                // (user, 2026-12-04: "instead of the non glass theme name, it should say Liquid Glass")
                text: Theme.liquid ? "Liquid Glass" : Theme.p ? Theme.p.name : ""
                // on the caption's bare ground under Liquid Glass: its ink, as the window's name (user, 2026-12-05:
                // "theme picker is drowning in dark colors" -- it took the theme's text colour, dark there)
                color: Theme.liquid ? Theme.groundInk : Theme.fgIn(button)
                pixelSize: Theme.smallSize + 1
                family: Theme.bodyFont
            }
            Icon {
                anchors.verticalCenter: parent.verticalCenter
                glyph: Theme.icon.down
                size: 9
                color: Theme.liquid ? Theme.alpha(Theme.groundInk, 0.7) : Theme.fgMutedIn(button)
                rotation: popup.opened ? 180 : 0
                Behavior on rotation { NumberAnimation { duration: Theme.dur(300); easing.type: Easing.OutBack } }
            }
        }
        HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor; enabled: !Theme.modalOpen || popup.opened }
        TapHandler { id: themeTap; enabled: !Theme.modalOpen || popup.opened; onTapped: popup.opened ? popup.close() : popup.open() }
        HoverTip { tip: popup.opened ? "" : "The look: Liquid Glass or Minimalist, its colours and backgrounds." }
    }

    Popup {
        id: popup
        objectName: "themePopup"
        y: button.height + 8
        x: button.width - width + 60
        width: 460
        // never past the window's bottom: the rest scrolls (the overlay is
        // laid out at 1.00, as zoomRoot is)
        readonly property Item ov: root.Overlay.overlay
        height: ov ? Math.min(implicitHeight, ov.height - button.mapToItem(ov, 0, button.height).y - 24) : implicitHeight
        padding: 14
        rightPadding: 2                  // the scroll bar's room, right of the page (user, 2026-12-28)
        modal: true
        focus: true                      // so Esc closes it
        // counted while shown: the page under it ignores clicks (Theme.modalOpen)
        // clear glass at 95% frost under Liquid Glass (user, 2026-12-03): the window's picture while it shows
        onVisibleChanged: {
            Theme.modals = Math.max(0, Theme.modals + (visible ? 1 : -1))
            Theme.glassPopups = Math.max(0, Theme.glassPopups + (visible ? 1 : -1))
        }
        Overlay.modal: Item {}
        // opened before the background made them: made now (and a load under way finished at once)
        onAboutToShow: { bodyLoader.asynchronous = false; root.made = true; root.syncAccentKnobs() }
        transformOrigin: Popup.Top
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        enter: PopIn {}
        exit: PopOut {}

        background: Rectangle {
            PopupGrain { radius: 14; visible: !themeGlass.visible }   // the window's film grain
            radius: themeGlass.visible ? 24 : 14
            color: themeGlass.visible ? "transparent" : Theme.field
            border.width: themeGlass.visible ? 0 : 1
            border.color: Theme.borderStrong
            LiquidGlass { id: themeGlass; objectName: "themePopupGlass"; z: -1; variant: "clear"; useWindow: true
                          frostSet: 1; radius: parent.radius; margin: 10; hoverable: false; inkGuard: 0
                          // the page's text under it calmed (user, 2026-12-07: "the text behind liquid glass is competing")
                          tint: Theme.liquidNeutral; tintAmount: 0.45 }
            layer.enabled: !themeGlass.visible
            layer.effect: MultiEffect {
                shadowEnabled: true
                shadowColor: "#000000"
                shadowBlur: 1.0
                shadowOpacity: Theme.isDark ? 0.6 : 0.2
                shadowVerticalOffset: 8
            }
        }

        contentItem: Flickable {
            id: flick
            implicitHeight: bodyLoader.implicitHeight
            contentHeight: bodyLoader.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: SlimScrollBar { objectName: "themeScrollBar"; alwaysShow: true }
            // the pages are made on the first opening, or quietly once Studio has started (prebuild(), from
            // Main) -- not with the window: ~200 ms of the start (user, 2026-12-04: "make ... startup faster")
            Loader {
                id: bodyLoader
                objectName: "themeBody"
                width: flick.width - 12
                active: root.made
                sourceComponent: Component {
            ColumnLayout {
                id: body
                spacing: 8

                // Two pages, two looks (user, 2026-12-07: "i just want 2 pages. liquid glass and minimalist. the top
                // will have a glass grabber like the stages"): the grabber IS the look -- Liquid Glass on, or the
                // classic palettes. Dragged or clicked, the page follows.
                SegmentedControl {
                    objectName: "themeTabs"
                    Layout.alignment: Qt.AlignHCenter
                    Layout.bottomMargin: 4
                    controlled: true
                    windowGlass: true
                    clearThumb: true
                    model: ["Liquid Glass", "Minimalist"]
                    currentIndex: root.page
                    onActivated: (i) => root.pick(i)
                }

                // ---------------- Liquid Glass ----------------
                ColumnLayout {
                    objectName: "glassPage"
                    visible: root.page === 0
                    Layout.fillWidth: true
                    spacing: 8

                    // the accent: six colours worked out from the background in use, the wheel a click away (user,
                    // 2026-12-07: "a color picker that calculates complimentary colors for the theme, maybe 6 at once.
                    // and a button that opens a separate color picker that has the wheel"); the theme gives only
                    // dark or light under Liquid Glass
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Heading { text: Tr.t("ACCENT"); Layout.topMargin: 0; Layout.fillWidth: true }
                        SegmentedControl {
                            objectName: "liquidDarkLight"
                            compact: true
                            controlled: true
                            fontSize: 12
                            windowGlass: true
                            clearThumb: true                           // the grabber's glass (user, 2026-12-07)
                            model: ["Dark", "Light"]
                            currentIndex: Theme.p.isDark ? 0 : 1
                            onActivated: (i) => {
                                const dark = i === 0
                                if (!!Theme.p.isDark === dark) return
                                const at = Theme.palettes.findIndex(p => !!p.isDark === dark)
                                if (at >= 0) Theme.setPalette(at)
                            }
                        }
                    }
                    RowLayout {
                        objectName: "accentPicker"
                        Layout.fillWidth: true
                        spacing: 8
                        Repeater {
                            model: root.accentIdeas
                            Rectangle {
                                required property string modelData
                                required property int index
                                readonly property bool current: Qt.colorEqual(Theme.accent, modelData)
                                objectName: "accentIdea"
                                width: 30; height: 30; radius: 15
                                color: modelData
                                border.width: current ? 2 : 1
                                border.color: current ? Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                                                      : Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.2)
                                scale: ideaHover.hovered ? 1.12 : 1
                                Behavior on scale { NumberAnimation { duration: Theme.dur(140); easing.type: Easing.OutBack } }
                                HoverHandler { id: ideaHover; cursorShape: Qt.PointingHandCursor }
                                HoverTip { tip: root.accentIdeaNames[index] + " -- " + String(parent.modelData).toUpperCase() }
                                TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds
                                             onTapped: { root.setAccent(parent.modelData); root.syncAccentKnobs() } }
                            }
                        }
                        Item { Layout.fillWidth: true }
                        AccentButton {
                            objectName: "accentMore"
                            kind: "outline"
                            text: "More…"
                            onClicked: accentPopup.open()
                            HoverTip { tip: "Any colour: a colour wheel with brightness, the themes' own accents, "
                                            + "or back to the theme's own." }
                        }
                    }

                    // saved looks (user, 2026-12-07: "a way to save presets of the glass themes"): a click puts one
                    // back whole (background, texture, dials, accent, dark/light, film grain); x on hover deletes it
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Heading { text: Tr.t("PRESETS"); Layout.fillWidth: true }
                        AccentButton {
                            objectName: "glassPresetSaveOpen"
                            kind: "outline"
                            text: root.presetNaming ? "Cancel" : "Save Current…"
                            onClicked: {
                                root.presetNaming = !root.presetNaming
                                if (root.presetNaming) { presetName.text = ""; presetName.forceActiveFocus() }
                            }
                            HoverTip { tip: "Keep this whole look under a name: the background, its texture and dials, "
                                            + "the glass dials, the accent, dark or light and film grain." }
                        }
                    }
                    RowLayout {
                        objectName: "glassPresetNaming"
                        visible: root.presetNaming
                        Layout.fillWidth: true
                        spacing: 8
                        TextBox {
                            id: presetName
                            objectName: "glassPresetName"
                            numeric: false
                            Layout.fillWidth: true
                            placeholderText: Tr.t("Preset name")
                            maximumLength: 40
                            onAccepted: root.savePreset(text)
                        }
                        AccentButton {
                            objectName: "glassPresetSave"
                            text: Shell.glassPresets.some(p => p.name.toLowerCase() === presetName.text.trim().toLowerCase())
                                  ? "Replace" : "Save"
                            enabled: presetName.text.trim() !== ""
                            onClicked: root.savePreset(presetName.text)
                        }
                    }
                    Text {
                        visible: Shell.glassPresets.length === 0 && !root.presetNaming
                        text: Tr.t("None saved yet.")
                        color: Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                        font.family: Theme.bodyFont
                        font.pixelSize: Theme.smallSize
                    }
                    Flow {
                        objectName: "glassPresetList"
                        visible: Shell.glassPresets.length > 0
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: Shell.glassPresets
                            Rectangle {
                                id: chip
                                required property var modelData
                                readonly property var vals: modelData.values
                                readonly property var stops: Theme.liquidGradientColors(vals.liquidGradient || "")
                                objectName: "glassPreset"
                                width: chipRow.implicitWidth + 20
                                height: 30
                                radius: 15
                                color: chipHover.hovered ? Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.10)
                                                         : Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.05)
                                border.width: 1
                                border.color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.18)
                                Row {
                                    id: chipRow
                                    anchors.verticalCenter: parent.verticalCenter
                                    x: 6
                                    spacing: 7
                                    // its background's colours, the accent as a dot on them
                                    Rectangle {
                                        width: 20; height: 20; radius: 10
                                        anchors.verticalCenter: parent.verticalCenter
                                        gradient: Gradient {
                                            GradientStop { position: 0.0; color: chip.stops[0] }
                                            GradientStop { position: 0.5; color: chip.stops[2] }
                                            GradientStop { position: 1.0; color: chip.stops[4] }
                                        }
                                        Rectangle {
                                            visible: !!chip.vals.liquidAccent
                                            width: 8; height: 8; radius: 4
                                            anchors.right: parent.right; anchors.bottom: parent.bottom
                                            color: chip.vals.liquidAccent || "transparent"
                                            border.width: 1; border.color: "#20000000"
                                        }
                                    }
                                    Text {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: Tr.t(chip.modelData.name)
                                        color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                                        font.family: Theme.bodyFont
                                        font.pixelSize: Theme.bodySize
                                    }
                                    Text {
                                        id: chipX
                                        objectName: "glassPresetDelete"
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "\u2715"
                                        opacity: chipHover.hovered ? (xArea.containsMouse ? 1 : 0.55) : 0
                                        color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                                        font.pixelSize: Theme.smallSize
                                        // a MouseArea, not a TapHandler: it takes the press, so the chip's own tap
                                        // (put the look back) never fires as well -- with a handler it did, and
                                        // nothing was deleted
                                        MouseArea {
                                            id: xArea
                                            anchors.fill: parent
                                            anchors.margins: -5
                                            hoverEnabled: true
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: Shell.deleteGlassPreset(chip.modelData.name)
                                        }
                                    }
                                }
                                HoverHandler { id: chipHover; cursorShape: Qt.PointingHandCursor }
                                HoverTip { tip: "Put back " + chip.modelData.name + " -- the x deletes it" }
                                TapHandler {
                                    gesturePolicy: TapHandler.ReleaseWithinBounds
                                    onTapped: { Shell.applyGlassPreset(chip.modelData.name); root.syncAccentKnobs() }
                                }
                            }
                        }
                    }

                    // the background: a gradient OR a light streak (or your own picture), one at a time; the texture
                    // over it apart, on or off (user, 2026-12-07)
                    Heading { text: Tr.t("GRADIENTS") }
                    TileRow {
                        objectName: "liquidGradients"
                        model: 21                                      // the twenty cards, then your own picture
                        delegate: BackTile { required property int index; at: index; isPicture: index === 20 }
                    }
                    Heading { text: Tr.t("LIGHT STREAKS") }
                    TileRow {
                        objectName: "liquidStreaks"
                        // the light leaks (the last presets), then the light streak pictures (2026-12-08)
                        model: Theme.liquidGradients.length - 20 + Theme.liquidStreakPictures.length
                        delegate: BackTile {
                            required property int index
                            readonly property int leaks: Theme.liquidGradients.length - 20
                            at: index < leaks ? 20 + index : 0
                            streakKey: index < leaks ? "" : Theme.liquidStreakPictures[index - leaks].key
                        }
                    }
                    Heading { text: Tr.t("TEXTURES") }
                    TileRow {
                        objectName: "liquidPatterns"
                        tileH: 44
                        model: Theme.liquidPatterns.length
                        delegate: Rectangle {
                            id: ptile
                            required property int index
                            readonly property string key: Theme.liquidPatterns[index].key
                            readonly property string label: Theme.liquidPatterns[index].name
                            readonly property string bgKey: Shell.liquidTexture === "picture" ? "picture" : Shell.liquidGradient
                            // the texture in use (Built-in, as saved before: the background's own) shows as picked
                            readonly property bool current: Theme.liquidPatternIndex(bgKey, Shell.liquidPattern) === index
                            objectName: "liquidPatternTile"
                            width: 56; height: 44
                            radius: 8
                            clip: true
                            color: Theme.field
                            border.width: current ? 2 : 1
                            border.color: current ? Theme.accent : Theme.borderStrong
                            ShaderEffect {
                                anchors.fill: parent
                                anchors.margins: 2
                                property size size: Qt.size(width, height)
                                property real mode: 8
                                property real shift: 0
                                property real scale: 0.6
                                property color ground: Theme.bg
                                property color accent: Theme.accent
                                property color paper: "#ececec"
                                // the texture alone, on a plain mid grey (user, 2026-12-07: "show just the raw
                                // texture in the texture preview"), at the Texture Brightness set below
                                property color c0: "#6e6e6e"
                                property color c1: "#6e6e6e"
                                property color c2: "#6e6e6e"
                                property color c3: "#6e6e6e"
                                property color c4: "#6e6e6e"
                                property real effect: 0
                                property real dpr: Screen.devicePixelRatio
                                property real bgKind: 0
                                property real leak: 0
                                property real pattern: ptile.index
                                property real texLevel: Shell.liquidTextureLevel
                                property var picture: texStub
                                property size picSize: Qt.size(0, 0)
                                property real rimBand: 0             // the window's glass rim is Main's alone: an unset uniform isn't 0 (the X in the tiles, 2026-12-17)
                                property real rimRadius: 0
                                property real rimLight: 0
                                fragmentShader: "shaders/liquid_backdrop.frag.qsb"
                            }
                            HoverTip { tip: ptile.label + (ptile.current ? " -- click again to take it off" : "") }
                            TapHandler {
                                gesturePolicy: TapHandler.ReleaseWithinBounds
                                onTapped: Shell.liquidPattern = ptile.current ? "none" : ptile.key
                            }
                            HoverHandler { cursorShape: Qt.PointingHandCursor }
                        }
                    }

                    GroupCard {
                        objectName: "glassGrainCard"
                        Layout.topMargin: 4
                        // the film grain on both pages (user, 2026-12-07)
                        SwitchRow {
                            objectName: "glassGrainSwitch"
                            text: "Film Grain"
                            tip: "A fine film grain over the window, tuned for each theme. The previews are "
                                 + "always kept clean, so it is never mistaken for grain in the video."
                            enabled: Theme.grain.enabled && Theme.grain.amount > 0
                            on: Shell.filmGrain
                            onFlipped: (v) => Shell.filmGrain = v
                        }
                    }

                    // the dials, always out: one page that scrolls (user, 2026-12-28: a drop-down was "a bit redundant ...
                    // with no new information showing without scrolling")
                    Heading { objectName: "glassDialsHeading"; text: Tr.t("ADJUST GLASS") }
                    // the dials in three groups (user, 2026-12-07: "redesign the sliders section to be cleaner and more
                    // organized"), dials side by side since 2026-12-20 ("change the sliders to dials to save space"),
                    // the wheel off ("remove the ability to use the scroll wheel to move sliders the mouse hovers over")
                    ColumnLayout {
                        objectName: "glassDialsCard"
                        Layout.fillWidth: true
                        spacing: 6
                        Heading { text: Tr.t("TEXTURE"); Layout.topMargin: 0; font.letterSpacing: 1.0; opacity: 0.8 }
                        GroupCard {
                            objectName: "glassDialsTexture"
                            spacing: 10
                            RowLayout {
                                Layout.alignment: Qt.AlignHCenter
                                spacing: 18
                                GDial {
                                    objectName: "liquidTextureSize"
                                    key: "liquidTextureScale"
                                    label: "Size"
                                    help: "How big the backdrop's texture is drawn -- its dots, lines and letters -- from 30 % "
                                          + "to 200 % of the card's own size. Double-click for 100 %."
                                    from: 0.3; to: 2.0; step: 0.05; decimals: 2
                                    defaultValue: 1.0
                                }
                                GDial {
                                    objectName: "liquidTextureLevel"
                                    key: "liquidTextureLevel"
                                    label: "Brightness"
                                    help: "How light or dark the texture's dots, lines and letters are drawn: left darker, "
                                          + "right lighter, the middle as made. Double-click for the middle."
                                    from: -1.0; to: 1.0; step: 0.05; decimals: 2
                                    defaultValue: 0.0
                                    fillFrom: 0
                                }
                            }
                        }
                        Heading { text: Tr.t("GLASS"); Layout.topMargin: 4; font.letterSpacing: 1.0; opacity: 0.8 }
                        GroupCard {
                            objectName: "glassDialsGlass"
                            spacing: 10
                            RowLayout {
                                Layout.alignment: Qt.AlignHCenter
                                spacing: 18
                                GDial {
                                    objectName: "liquidFrost"
                                    key: "liquidFrost"
                                    label: "Frost"
                                    help: "How frosted the sections' glass is: 0 % is clear, the backdrop sharp through it; 100 % "
                                          + "is fully blurred. Double-click for 15 %."
                                    from: 0; to: 1; step: 0.05; decimals: 2
                                    defaultValue: 0.15
                                }
                                GDial {
                                    objectName: "liquidTint"
                                    key: "liquidTint"
                                    label: "Tint"
                                    help: "Darkens or lightens the sections' glass: left of centre darker, right of centre "
                                          + "lighter. At the centre (0) the glass is clear, the very shade behind it. "
                                          + "Double-click for 0."
                                    from: -1; to: 1; step: 0.05; decimals: 2
                                    defaultValue: 0.0
                                    fillFrom: 0
                                }
                                GDial {
                                    objectName: "liquidBend"
                                    key: "liquidBend"
                                    label: "Bend"
                                    help: "How much the glass bends the picture behind it: the rim's bend on every piece of glass, "
                                          + "and the lens and magnify a section shows while it is held and dragged. 0 % "
                                          + "no bend, 100 % the look's own, up to 300 %. Double-click for 100 %."
                                    from: 0; to: 3; step: 0.05; decimals: 2
                                    defaultValue: 1.0
                                }
                            }
                        }
                        Heading { text: Tr.t("TEXT"); Layout.topMargin: 4; font.letterSpacing: 1.0; opacity: 0.8 }
                        GroupCard {
                            objectName: "glassDialsText"
                            spacing: 10
                            SwitchRow {
                                objectName: "liquidAutoInk"
                                text: "Auto Text Colour"
                                tip: "Studio looks at how light the backdrop is behind the sections and picks the text to "
                                     + "match: dark text on light glass over a light backdrop, light text over a dark one. "
                                     + "Off, the text keeps the theme's own colour."
                                on: Shell.liquidAutoInk
                                onFlipped: (v) => Shell.liquidAutoInk = v
                            }
                            RowLayout {
                                Layout.alignment: Qt.AlignHCenter
                                spacing: 18
                                GDial {
                                    objectName: "liquidInkGuard"
                                    key: "liquidInkGuard"
                                    label: "Text Guard"
                                    help: "How much the sections' glass darkens a light backdrop (or lightens a dark one) so "
                                          + "their text stays readable. 0 % leaves the backdrop as it is -- with Tint at 0 the "
                                          + "glass is then untinted, but text over a light patch may be hard to read. "
                                          + "Double-click for 0 % (off: the glass the very shade behind it)."
                                    from: 0; to: 1; step: 0.05; decimals: 2
                                    defaultValue: 0.0
                                }
                                // the text backing (user, 2026-12-11: "a slider in the theme settings will decide the strength")
                                GDial {
                                    objectName: "liquidTextBacking"
                                    key: "liquidTextBacking"
                                    label: "Text Backing"
                                    help: "A soft, plain wash of the colour the glass shows, under the text on Inpainting V2's "
                                          + "Parameters, as the stage tabs have: it fades out just past the words, so the "
                                          + "backdrop's pattern goes quiet behind them. Double-click for 0 % (off)."
                                    from: 0; to: 1; step: 0.05; decimals: 2
                                    defaultValue: 0.5
                                }
                                GDial {
                                    objectName: "liquidFieldFrost"
                                    key: "liquidFieldFrost"
                                    label: "Text Box Frost"
                                    help: "How frosted the text boxes are: 100 % is fully blurred, lower lets the backdrop "
                                          + "show through. Their text stays readable either way. Double-click for 95 %."
                                    from: 0; to: 1; step: 0.05; decimals: 2
                                    defaultValue: 0.95
                                }
                            }
                        }
                    }
                }

                // ---------------- Minimalist ----------------
                // the classic palettes (user, 2026-12-07: "the minimalist page will just have the classic style
                // picker"), the section outlines, the film grain, and Frosted Glass (the desktop behind the window)
                ColumnLayout {
                    objectName: "themesPage"
                    visible: root.page === 1
                    Layout.fillWidth: true
                    spacing: 8
                    Heading { text: Tr.t("DARK THEMES"); Layout.topMargin: 0 }
                    PaletteGrid { objectName: "darkPalettes"; dark: true }
                    Heading { text: Tr.t("LIGHT THEMES") }
                    PaletteGrid { objectName: "lightPalettes"; dark: false }
                    GroupCard {
                        objectName: "windowCard"
                        Layout.topMargin: 4
                        spacing: 10
                        SwitchRow {
                            objectName: "outlinesSwitch"
                            text: "Section Outlines"
                            tip: "A thin outline around each section, in the theme's outline colour."
                            on: Shell.sectionOutlines
                            onFlipped: (v) => Shell.sectionOutlines = v
                        }
                        SwitchRow {
                            objectName: "grainSwitch"
                            text: "Film Grain"
                            tip: "A fine film grain over the window, tuned for each theme. The previews are "
                                 + "always kept clean, so it is never mistaken for grain in the video."
                            enabled: Theme.grain.enabled && Theme.grain.amount > 0
                            on: Shell.filmGrain
                            onFlipped: (v) => Shell.filmGrain = v
                        }
                    }
                    GroupCard {
                        objectName: "frostedGlassCard"
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 14
                            SwitchRow {
                                objectName: "glassSwitch"
                                Layout.alignment: Qt.AlignVCenter
                                text: "Frosted Glass"
                                tip: "The desktop shows through, blurred, behind the window. The Opacity knob sets how "
                                     + "much of the theme's colour stays over it: lower is more see-through; double-click "
                                     + "it for Auto."
                                enabled: typeof Backdrop !== "undefined" && Backdrop.supported && !Shell.liquidGlass
                                on: Shell.glass !== "none"
                                onFlipped: (v) => { if (root.window) root.window.setGlass(v ? "acrylic" : "none", true) }
                            }
                            // Shell.glassOpacity is "auto" or one of 0.9 ... 0.3; the knob shows
                            // percent, Auto as the palette's own default (Theme.defaultKeep).
                            QtObject {
                                id: glassKnobStore
                                readonly property real autoPct: Math.round(Theme.defaultKeep * 100)
                                property real pct: Shell.glassOpacity === "auto" ? autoPct : Math.round(Number(Shell.glassOpacity) * 100)
                                function apply(v) {
                                    Shell.glassOpacity = Math.round(v) === autoPct ? "auto" : (Math.round(v) / 100).toFixed(1)
                                    pct = Qt.binding(() => Shell.glassOpacity === "auto" ? autoPct
                                                                                        : Math.round(Number(Shell.glassOpacity) * 100))
                                }
                            }
                            DialField {
                                objectName: "glassOpacityKnob"
                                store: glassKnobStore; key: "pct"
                                label: Shell.glassOpacity === "auto" ? "Opacity · Auto" : "Opacity"
                                size: 50; captionLines: 1
                                Layout.preferredWidth: 92          // room for "Opacity · Auto"
                                from: 30; to: 90; step: 10; decimals: 0
                                defaultValue: glassKnobStore.autoPct
                                enabled: Shell.glass !== "none"
                                opacity: enabled ? 1 : Theme.dim(0.5)
                                Layout.alignment: Qt.AlignTop
                                onMoved: (v) => glassKnobStore.apply(v)
                                onReleased: (v) => glassKnobStore.apply(v)
                                help: "Glass Opacity: how much of the theme's colour stays over the glass, 30-90%. "
                                      + "Lower is more see-through. Double-click (or right-click) for Auto, this theme's own "
                                      + "setting (" + glassKnobStore.autoPct + "%)."
                            }
                        }
                    }
                }
            }
                }
            }
        }
    }

    // any accent: the wheel, its brightness, the themes' own accents, or back to the theme's own (user, 2026-12-07:
    // "a button that opens a separate color picker that has the wheel")
    Popup {
        id: accentPopup
        objectName: "accentPopup"
        // beside the theme popout, to its left, level with the accent row
        parent: popup.contentItem
        width: 500
        x: -width - 16 - popup.padding
        y: 40
        padding: 16
        modal: false
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        enter: PopIn {}
        exit: PopOut {}
        onAboutToShow: root.syncAccentKnobs()
        background: GlassPopupBack { shown: accentPopup.visible; glassName: "accentPopupGlass"; frost: 1; calm: 0.45 }
        contentItem: RowLayout {
            spacing: 18
            ColorWheel {
                id: accentWheel
                Layout.preferredWidth: 168
                Layout.preferredHeight: 168
                color: Theme.accent
                value: accentKnobs.value
                onPicked: (c) => root.setAccent(c)
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: 260         // the presets wrap here (a Flow asks for one long row)
                spacing: 10
                RowLayout {
                    spacing: 10
                    Rectangle {
                        objectName: "accentSwatch"
                        width: 34; height: 34; radius: 17
                        color: Theme.accent
                        border.width: 1
                        border.color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.2)
                    }
                    ColumnLayout {
                        spacing: 0
                        Text {
                            text: Tr.t(Theme.ownAccent ? "Your own" : "The theme's own")
                            color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                            font.family: Theme.bodyFont
                            font.pixelSize: Theme.bodySize
                        }
                        Text {
                            text: Tr.t(String(Theme.accent).slice(0, 7).toUpperCase())
                            color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                            font.family: Theme.bodyFont
                            font.pixelSize: Theme.smallSize
                            font.features: { "tnum": 1 }
                        }
                    }
                }
                GDial {
                    objectName: "accentBrightness"
                    store: accentKnobs
                    key: "value"
                    label: "Brightness"
                    inline: true
                    labelWidth: 78
                    size: 44
                    help: "How bright the accent is: the wheel picks its colour and how strong it is, "
                          + "this how light. Double-click for 100 %."
                    from: 0.2; to: 1; step: 0.01; decimals: 2
                    defaultValue: 1.0
                }
                // the themes' own accents, one tap each
                Flow {
                    objectName: "accentPresets"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 260
                    spacing: 6
                    Repeater {
                        model: root.accentPresets
                        Rectangle {
                            required property string modelData
                            objectName: "accentPreset"
                            width: 20; height: 20; radius: 10
                            color: modelData
                            border.width: Qt.colorEqual(Theme.accent, modelData) ? 2 : 1
                            border.color: Qt.colorEqual(Theme.accent, modelData) ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.2)
                            scale: presetHover.hovered ? 1.15 : 1
                            Behavior on scale { NumberAnimation { duration: Theme.dur(140); easing.type: Easing.OutBack } }
                            HoverHandler { id: presetHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: { root.setAccent(parent.modelData); root.syncAccentKnobs() } }
                        }
                    }
                }
                AccentButton {
                    objectName: "accentThemeOwn"
                    kind: "outline"
                    text: "Use the Theme's Own"
                    enabled: Theme.ownAccent
                    onClicked: { Shell.liquidAccent = ""; root.syncAccentKnobs() }
                }
            }
        }
    }

    // a row of tiles that scrolls sideways (the wheel turns it too)
    component TileRow: ListView {
        id: tileRow
        property real tileH: 64
        Layout.fillWidth: true
        // its scroll bar under the tiles, never over them (user, 2026-12-28)
        Layout.preferredHeight: tileH + (contentWidth > width + 1 ? 12 : 0)
        ScrollBar.horizontal: SlimScrollBar { objectName: "tileRowBar"; alwaysShow: true }
        orientation: ListView.Horizontal
        spacing: 4
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        cacheBuffer: 2000                           // every tile made once: they're still pictures
    }

    // a background tile: a gradient card or a light streak (`at`, its place in Theme.liquidGradients), a light streak
    // picture (`streakKey`, Theme.liquidStreakPictures), or your own picture
    component BackTile: Rectangle {
        id: tile
        property int at: 0
        property bool isPicture: false
        property string streakKey: ""
        readonly property bool isStreakPic: streakKey !== ""
        readonly property string streakPath: isStreakPic ? Theme.liquidStreakPath(streakKey) : ""
        // your own picture: the one you chose (kept while a streak picture is in use), else an older saved picture
        readonly property string ownImage: Shell.liquidOwnImage !== "" ? Shell.liquidOwnImage
                                         : Theme.isLiquidStreakPicture(Shell.liquidImage) ? "" : Shell.liquidImage
        readonly property bool streakInUse: Shell.liquidTexture === "picture" && Theme.isLiquidStreakPicture(Shell.liquidImage)
        readonly property var card: isPicture || isStreakPic ? null : Theme.liquidGradients[at]
        readonly property bool current: isStreakPic ? streakInUse && Shell.liquidImage.replace(/\\/g, "/").toLowerCase()
                                                                    .endsWith("/streaks/" + streakKey + ".jpg")
                                      : isPicture ? Shell.liquidTexture === "picture" && !streakInUse
                                      : Shell.liquidTexture !== "picture" && Theme.liquidGradientIndex(Shell.liquidGradient) === at
        objectName: "liquidTile"
        width: 52; height: 64
        radius: 8
        clip: true
        color: Theme.field
        border.width: current ? 2 : 1
        border.color: current ? Theme.accent : Theme.borderStrong
        ShaderEffect {
            anchors.fill: parent
            anchors.margins: 2
            visible: !tile.isPicture && !tile.isStreakPic
            property size size: Qt.size(width, height)
            property real mode: 8
            property real shift: 0
            property real scale: 0.6                       // the texture finer in a tile
            property color ground: Theme.bg
            property color accent: Theme.accent
            property color paper: "#ececec"
            readonly property var cols: tile.card ? tile.card.stops : ["#000000", "#000000", "#000000", "#000000", "#000000"]
            property color c0: cols[0]
            property color c1: cols[1]
            property color c2: cols[2]
            property color c3: cols[3]
            property color c4: cols[4]
            property real effect: tile.at
            property real dpr: Screen.devicePixelRatio      // the light leaks' grain: one screen pixel
            // each background with the texture chosen below
            property real bgKind: tile.at >= 20 ? 1 : 0
            property real leak: Math.max(0, tile.at - 20)
            property real pattern: tile.card ? Theme.liquidPatternIndex(tile.card.key, Shell.liquidPattern) : -1
            property var picture: texStub
            property size picSize: Qt.size(0, 0)
            property real rimBand: 0             // the window's glass rim is Main's alone: an unset uniform isn't 0 (the X in the tiles, 2026-12-17)
            property real rimRadius: 0
            property real rimLight: 0
            fragmentShader: "shaders/liquid_backdrop.frag.qsb"
        }
        Image {
            anchors.fill: parent
            anchors.margins: 2
            visible: (tile.isPicture && tile.ownImage !== "") || tile.isStreakPic
            source: !visible ? "" : "file:///" + (tile.isStreakPic ? tile.streakPath : tile.ownImage).replace(/\\/g, "/")
            sourceSize: Qt.size(96, 96)
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
        }
        Text {
            anchors.centerIn: parent
            visible: tile.isPicture && tile.ownImage === ""
            text: Theme.icon.picture
            color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.iconFont
            font.pixelSize: 18
        }
        HoverTip { tip: tile.isStreakPic ? Theme.liquidStreakPictures.find(c => c.key === tile.streakKey).name
                      : tile.isPicture ? (tile.ownImage === "" ? "Your own picture -- click to choose one"
                                          : tile.current ? "Your own picture -- click to choose another"
                                          : "Your own picture -- " + tile.ownImage.replace(/^.*[\\/]/, ""))
                                       : tile.card.name }
        TapHandler {
            gesturePolicy: TapHandler.ReleaseWithinBounds   // keeps the click (not the row's drag)
            onTapped: {
                if (tile.isStreakPic) {
                    // your own picture kept for its tile (a config from before Shell.liquidOwnImage)
                    if (Shell.liquidOwnImage === "" && tile.ownImage !== "") Shell.liquidOwnImage = tile.ownImage
                    Shell.liquidImage = tile.streakPath
                    Shell.liquidTexture = "picture"
                } else if (tile.isPicture) {
                    if (tile.ownImage === "" || tile.current) root.pickPicture()
                    else { Shell.liquidImage = tile.ownImage; Shell.liquidTexture = "picture" }
                } else {
                    Shell.liquidGradient = tile.card.key
                    Shell.liquidTexture = "gradient"
                }
            }
        }
        HoverHandler { cursorShape: Qt.PointingHandCursor }
    }

    // a label with a switch at the right, its description a tooltip
    component SwitchRow: RowLayout {
        id: sr
        property string text: ""
        property string tip: ""
        property bool on: false
        signal flipped(bool value)
        Layout.fillWidth: true
        spacing: 10
        Text {
            text: Tr.t(sr.text)
            color: sr.enabled ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: Theme.bodySize
            Layout.fillWidth: true
            elide: Text.ElideRight
            HoverTip { tip: sr.tip }
        }
        Toggle {
            objectName: "settingsSwitch"
            checked: sr.on
            onClicked: { const v = checked; checked = Qt.binding(() => sr.on); sr.flipped(v) }
        }
    }

    // a Grid, not a Flow: a Flow in a layout reports its height a pass late
    // (an empty row was left under the dark palettes)
    component PaletteGrid: Grid {
        id: grid
        property bool dark: true
        columns: 4
        spacing: 4
        Repeater {
            // keep each palette's own index: that is what Theme.setPalette takes
            model: Theme.palettes.map((p, i) => ({ p: p, i: i })).filter(x => !!x.p.isDark === grid.dark)
            Rectangle {
                id: cell
                required property var modelData
                required property int index
                readonly property int paletteIndex: modelData.i
                readonly property var pal: modelData.p
                readonly property bool current: paletteIndex === Theme.index
                function pick() { Theme.setPalette(paletteIndex) }
                objectName: "paletteSwatch"
                width: (flick.width - 3 * grid.spacing) / 4; height: 66
                radius: 10
                color: cellHover.hovered ? Theme.hover : "transparent"
                border.width: current ? 1.5 : 0
                border.color: Theme.accent
                // the cascade: each swatch a little after the last (not while a job runs)
                opacity: 1
                scale: 1
                SequentialAnimation {
                    id: cascade
                    PauseAnimation { duration: Theme.dur(16 * (cell.index + (grid.dark ? 0 : 8))) }
                    ParallelAnimation {
                        NumberAnimation { target: cell; property: "opacity"; to: 1; duration: Theme.dur(180) }
                        NumberAnimation { target: cell; property: "scale"; to: 1; duration: Theme.dur(340); easing.type: Easing.OutBack }
                    }
                }
                Connections {
                    target: popup
                    function onAboutToShow() {
                        if (Theme.calm) { cell.opacity = 1; cell.scale = 1; return }
                        cell.opacity = 0; cell.scale = 0.6; cascade.restart()
                    }
                }
                Swatch {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 8
                    p: cell.pal
                    size: 28
                    scale: cellHover.hovered ? 1.15 : 1
                    Behavior on scale { NumberAnimation { duration: Theme.dur(180); easing.type: Easing.OutBack } }
                }
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 42
                    width: parent.width - 6
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideRight
                    text: Tr.t(cell.pal.name)
                    color: cell.current ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                    font.family: Theme.bodyFont
                    font.pixelSize: Theme.smallSize
                }
                HoverHandler { id: cellHover; cursorShape: Qt.PointingHandCursor }
                TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: cell.pick() }
            }
        }
    }
}
