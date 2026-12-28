import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects
import QtQuick.Dialogs
import QtQuick.Layouts
import Studio
import "tips.js" as Tips

// Settings, in place of the menu bar (user, 2026-09-27): the gear left of the
// VRAM pill opens it (Ctrl+,). Appearance is laid out by hand (the theme,
// glass, scale and outlines are the header's theme button, ThemePicker). The other sections are the old menus
// themselves (StudioMenu objects, still declared by Main and each page),
// drawn as rows: a checkable item is a switch, any other a button. A button
// closes Settings first, since most open a dialog or a prompt of their own.
Popup {
    id: dlg
    objectName: "settingsDialog"
    parent: Overlay.overlay
    modal: true
    // counted while shown: the page under it ignores clicks (Theme.modalOpen); and under Liquid Glass it is clear
    // glass at 95 % frost over the window (user, 2026-12-03: "make the settings page and the notifications liquid
    // glass"), which needs the window's picture while it shows
    onVisibleChanged: {
        Theme.modals = Math.max(0, Theme.modals + (visible ? 1 : -1))
        Theme.glassPopups = Math.max(0, Theme.glassPopups + (visible ? 1 : -1))
        if (visible) refreshTidy()
    }
    // ---- Tidy Finished Folders (user, 2026-12-10; Shell.tidyFinished, studio/tidy_finished.py) ----
    // A chapter's Source and Depth Maps clips, pushed into finished/finished/... by re-runs, back up into one
    // finished/ folder. The dry run is shown first; a copy put aside only ever goes to the Recycle Bin.
    property var tidyChapters: []
    property int tidyIndex: -1          // the chapter picked in the row (it sits in a Repeater's delegate)
    function refreshTidy() {
        tidyChapters = (Shell.listChapters() || []).filter(c => c.num >= 0)
        const on = Shell.stageChapter("splatting").num
        let i = 0
        for (let k = 0; k < tidyChapters.length; ++k) if (tidyChapters[k].num === on) i = k
        tidyIndex = tidyChapters.length ? i : -1
    }
    function askTidy(num) {
        const s = Shell.tidyFinishedScan(num)
        if (s.refused) { Theme.toast("warning", "Tidy Finished Folders", s.refused); return }
        if (s.moves + s.recycles === 0) {
            Theme.toast("success", "Nothing to tidy", (s.chapter || "This chapter") + ": nothing is below its first finished folder.")
            return
        }
        const lines = []
        for (const f of s.folders) {
            if (f.moves + f.recycles === 0) continue
            lines.push(f.role + ": " + f.moves + " item" + (f.moves === 1 ? "" : "s") + " from " + f.levels
                       + " finished levels up into\n    " + f.path + "/finished")
            for (const n of f.recycleNames) lines.push("    to the Recycle Bin: " + n)
            if (f.recycles > f.recycleNames.length)
                lines.push("    ...and " + (f.recycles - f.recycleNames.length) + " more to the Recycle Bin")
        }
        tidyAsk.ask({
            title: "Tidy " + s.chapter + "'s finished folders?",
            message: lines.join("\n") + "\n\nNothing is overwritten: of two files with one name, an identical copy "
                     + "goes to the Recycle Bin, else the older one does (a clip and its sidecar together). "
                     + "Clips not run yet stay where they are.",
            buttons: [{ text: "Tidy", code: 1, kind: "filled" }, { text: "Cancel", code: 0, kind: "ghost" }],
            onDone: code => { if (code === 1) Shell.tidyFinished(num) }
        })
    }
    PromptDialog { id: tidyAsk; objectName: "tidyFinishedAsk" }
    Connections {
        target: Shell
        function onTidyFinishedDone(r) {
            if (r.refused) { Theme.toast("warning", "Tidy Finished Folders", r.refused); return }
            const said = r.moved + " moved up" + (r.recycled ? ", " + r.recycled + " to the Recycle Bin" : "")
            if (r.kept.length)
                Theme.toast("warning", r.chapter + " tidied, " + r.kept.length + " left where they were",
                            said + ". In use or no Recycle Bin: " + r.kept.slice(0, 3).map(k => k[0].split(/[\\/]/).pop()).join(", ")
                            + (r.kept.length > 3 ? " ..." : "") + " (the console lists them)")
            else
                Theme.toast("success", r.chapter + " tidied", said + ".")
        }
    }
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    anchors.centerIn: parent
    width: Math.min(860, (parent ? parent.width : 900) - 60)
    height: Math.min(640, (parent ? parent.height : 700) - 60)
    padding: 0

    // [{ name, menus: [StudioMenu] }] after Appearance, in nav order
    property var sections: []
    // what the pages are built from: `sections` as it stood when the dialog last opened. Main's binding hands a
    // new list on every stage switch -- rebuilding every row of the stage's menus there, closed, made each switch
    // ~35 ms slower (user, 2026-12-04: "switching stages feels quite sluggish"); now only on opening, and only
    // when the stage is another than last time
    property var builtSections: []
    function sectionsKey(list) { return (list || []).map(s => s.name + "|" + (s.menus || []).length).join(",") }
    function syncBuilt() { if (sectionsKey(builtSections) !== sectionsKey(sections)) builtSections = sections }
    // and a look at DaVinci Resolve for the Import Markers row (a child process, a few seconds; never during a job)
    onAboutToShow: { syncBuilt(); if (!Theme.calm) Shell.markers.probe() }
    onSectionsChanged: if (visible) syncBuilt()
    property int current: 0
    // Appearance's place in the nav: right after Studio (user, 2026-10-10: the stage,
    // Studio, Appearance, Keyboard Shortcuts, GPU)
    readonly property int appearanceAt: {
        const i = sections.findIndex(s => s.name === "Studio")
        return i >= 0 ? i + 1 : Math.min(1, sections.length)
    }
    // ...and Keyboard Shortcuts right after it (user, 2026-10-02), then Tips (user, 2026-10-11)
    readonly property int shortcutsAt: appearanceAt + 1
    readonly property int tipsAt: appearanceAt + 2
    function navIndex(sectionIndex) { return sectionIndex < appearanceAt ? sectionIndex : sectionIndex + 3 }
    // Main's helpers
    property var window: null

    function openAt(i) { current = i; open() }

    // no dimming under the glass: the glass shows the window as drawn, undimmed, and would sit in it like a hole
    Overlay.modal: Rectangle {
        color: Theme.liquid ? "transparent" : Theme.alpha("#000000", Theme.isDark ? 0.55 : 0.3)
    }
    transformOrigin: Popup.TopRight      // toward the gear it opens from
    enter: PopIn { fromScale: 0.9 }
    exit: PopOut {}
    background: Rectangle {
        PopupGrain { radius: 14; visible: !settingsGlass.visible }   // the window's film grain
        radius: settingsGlass.visible ? 24 : 14
        color: settingsGlass.visible ? "transparent" : Theme.field
        border.width: settingsGlass.visible ? 0 : 1
        border.color: Theme.borderStrong
        LiquidGlass { id: settingsGlass; objectName: "settingsGlass"; z: -1; variant: "clear"; useWindow: true
                      frostSet: 0.95; radius: parent.radius; margin: 14; hoverable: false; inkGuard: 0 }
        layer.enabled: !settingsGlass.visible
        layer.effect: MultiEffect {
            shadowEnabled: true
            shadowColor: "#000000"
            shadowBlur: 1.0
            shadowOpacity: Theme.isDark ? 0.6 : 0.25
            shadowVerticalOffset: 10
        }
    }

    // ---- pieces ------------------------------------------------------------------
    // a group's title over its card (user, 2026-12-03: grouped rows, Apple's way -- was Cal Sans caps)
    component Heading: Text {
        objectName: "settingsHeading"
        color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
        font.weight: Font.DemiBold
        Layout.topMargin: 14
        Layout.bottomMargin: -2
        Layout.leftMargin: 16
    }
    component Note: Text {
        color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.smallSize + 1
        wrapMode: Text.WordWrap
        Layout.fillWidth: true
    }
    // a label with a switch at the right
    component SwitchRow: RowLayout {
        id: sr
        property string text: ""
        property string tip: ""
        property string note: ""
        property bool on: false
        signal flipped(bool value)
        Layout.fillWidth: true
        spacing: 12
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 0
            Text {
                text: Tr.t(sr.text)
                color: sr.enabled ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont
                font.pixelSize: Theme.bodySize
                Layout.fillWidth: true
                elide: Text.ElideRight
            }
            // the description is a tooltip, not a line under the title (user, 2026-09-27)
            HoverTip { tip: [sr.note, sr.tip].filter(t => t !== "").join("

") }
        }
        Toggle {
            objectName: "settingsSwitch"
            checked: sr.on
            onClicked: { const v = checked; checked = Qt.binding(() => sr.on); sr.flipped(v) }
        }
    }
    // a label with a number box at the right: a menu item carrying valueStore / valueKey (and valueOwner, the
    // controller that rejects a bad entry) -- Inpainting V2's LoRA strength (user, 2026-11-28)
    component ValueRow: RowLayout {
        id: vr
        property string text: ""
        property string tip: ""
        property var store: null
        property string key: ""
        property var owner: null
        Layout.fillWidth: true
        spacing: 12
        Text {
            text: Tr.t(vr.text)
            color: vr.enabled ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: Theme.bodySize
            Layout.fillWidth: true
            elide: Text.ElideRight
            HoverTip { tip: vr.tip }
        }
        TextBox { objectName: "settingsValue"; store: vr.store; key: vr.key; owner: vr.owner; boxWidth: 70; enabled: vr.enabled }
    }
    // a label with a button at the right
    // `ghost`: no label, the setting's own name on a ghost button (user: in
    // place of "Run"); otherwise the name, then an outline button
    component ActionRow: RowLayout {
        id: ar
        property string text: ""
        property string button: "Open"
        property string tip: ""
        // a keyboard shortcut, shown left of the button (user, 2026-10-01)
        property string shortcut: ""
        // a value shown left of the button, elided in the middle (a folder)
        property string detail: ""
        property bool ghost: false
        signal run()
        Layout.fillWidth: true
        spacing: 12
        AccentButton {
            objectName: "settingsGhost"
            // its text lines up with the labels above and below: sized to its
            // text (no 80 px minimum, so the shift is one padding for every
            // name), and the pane leaves room on the left for the part of the
            // button -- and its hover grow -- left of the text (user: they were
            // cut off at the pane's clip)
            implicitWidth: contentItem.implicitWidth + 30
            Layout.leftMargin: -15
            visible: ar.ghost
            text: ar.text
            kind: "ghost"
            enabled: ar.enabled
            onClicked: ar.run()
            HoverTip { tip: ar.tip }
        }
        Item { visible: ar.ghost; Layout.fillWidth: true }
        Text {
            visible: !ar.ghost
            text: Tr.t(ar.text)
            color: ar.enabled ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: Theme.bodySize
            Layout.fillWidth: true
            elide: Text.ElideRight
            HoverTip { tip: ar.tip }
        }
        Text {
            objectName: "settingsDetail"
            visible: !ar.ghost && ar.detail !== ""
            text: Tr.t(ar.detail)
            color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: Theme.smallSize + 1
            elide: Text.ElideMiddle
            Layout.maximumWidth: 280
        }
        Text {
            objectName: "settingsShortcut"
            visible: !ar.ghost && ar.shortcut !== ""
            text: Tr.t(ar.shortcut)
            color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: Theme.bodySize
        }
        AccentButton { visible: !ar.ghost; text: ar.button; kind: "outline"; enabled: ar.enabled; onClicked: ar.run() }
    }
    // one of the old menus, as rows
    component MenuRows: ColumnLayout {
        id: mr
        property var menu: null
        signal closeRequested()
        Layout.fillWidth: true
        spacing: 6
        Heading { visible: !!mr.menu && mr.menu.title !== ""; text: Tr.t(mr.menu ? mr.menu.title : "") }
        GroupCard {
            Repeater {
                model: mr.menu ? mr.menu.count : 0
                Loader {
                    id: row
                    required property int index
                    readonly property var item: mr.menu.itemAt(index)
                    // MenuItem has triggered(); a MenuSeparator has not
                    // (`absent`: an item this copy has no use for)
                    readonly property bool action: !!item && typeof item.triggered === "function" && !item.absent
                    visible: action                       // a separator: no row (the card has its own lines)
                    Layout.fillWidth: true
                    sourceComponent: !action ? gap : (item.valueKey ? valueRow : item.checkable ? switchRow : actionRow)
                    Component {
                        id: gap
                        Item { visible: false }      // the card draws a line between every row
                    }
                    Component {
                        id: valueRow
                        ValueRow {
                            objectName: "settingsItem"
                            text: row.item.text
                            tip: row.item.tip || ""
                            enabled: row.item.enabled
                            store: row.item.valueStore
                            key: row.item.valueKey
                            owner: row.item.valueOwner || null
                        }
                    }
                    Component {
                        id: switchRow
                        SwitchRow {
                            objectName: "settingsItem"
                            text: row.item.text
                            on: row.item.checked
                            tip: row.item.tip || ""
                            enabled: row.item.enabled
                            // as a checkable MenuItem does: flip, then triggered
                            onFlipped: (v) => { row.item.checked = v; row.item.triggered() }
                        }
                    }
                    Component {
                        id: actionRow
                        ActionRow {
                            objectName: "settingsItem"
                            text: row.item.text.replace(/(\.\.\.|…)$/, "")
                            // `button` on the item: a real button for it, not the ghost its name would be (Models; user, 2026-12-28)
                            button: row.item.button || "Open"
                            ghost: !row.item.button && !/(\.\.\.|…)$/.test(row.item.text)
                            tip: row.item.tip || ""
                            enabled: row.item.enabled
                            onRun: { const it = row.item; mr.closeRequested(); it.triggered() }
                        }
                    }
                }
            }
        }
    }

    // ---- the page ---------------------------------------------------------------
    contentItem: RowLayout {
        spacing: 0
        // the sections
        Rectangle {
            Layout.fillHeight: true
            Layout.preferredWidth: 190
            color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.03)
            radius: 14
            Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.border }
            Column {
                anchors.fill: parent
                anchors.margins: 14
                spacing: 4
                Text {
                    text: Tr.t("Settings")
                    color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                    font.family: Theme.headingFont
                    font.pixelSize: Theme.headingSize + 3
                    font.weight: Font.DemiBold
                    bottomPadding: 12
                    leftPadding: 8
                }
                Repeater {
                    model: { const n = dlg.builtSections.map(s => s.name); n.splice(dlg.appearanceAt, 0, "Appearance", "Keyboard Shortcuts", "Tips"); return n }
                    Rectangle {
                        required property int index
                        required property string modelData
                        objectName: "settingsNav"
                        width: parent.width
                        height: 34
                        radius: 8
                        color: dlg.current === index ? Theme.alpha(Theme.accent, 0.18)
                                                     : (navHover.hovered ? Theme.hover : "transparent")
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            x: 10
                            text: Tr.t(parent.modelData)
                            color: dlg.current === parent.index ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                            font.family: Theme.bodyFont
                            font.pixelSize: Theme.bodySize
                            font.weight: dlg.current === parent.index ? Font.DemiBold : Font.Normal
                        }
                        HoverHandler { id: navHover; cursorShape: Qt.PointingHandCursor }
                        TapHandler { onTapped: dlg.current = parent.index }
                    }
                }
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            IconButton {
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 10
                z: 2
                size: 32
                iconGlyph: Theme.icon.close
                onClicked: dlg.close()
            }
            Flickable {
                id: flick
                anchors.fill: parent
                anchors.margins: 24
                anchors.rightMargin: 16
                // 20 px of the left margin inside the clip: room for the ghost
                // buttons, which reach 15 px left of the labels (+ hover grow)
                anchors.leftMargin: 24 - ghostRoom
                readonly property int ghostRoom: 20
                contentHeight: body.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: SlimScrollBar {
                    objectName: "settingsScrollBar"; alwaysShow: true
                    // its track starts clear of the close button above it (user, 2026-10-11)
                    topPadding: 30
                }
                // more above / below (user, 2026-10-11: a long page didn't look scrollable)
                readonly property bool moreBelow: contentHeight - contentY - height > 4
                readonly property bool moreAbove: contentY > 4
                // one section showing at a time (a hidden one takes no room)
                ColumnLayout {
                    id: body
                    x: flick.ghostRoom
                    width: flick.width - 12 - flick.ghostRoom
                    spacing: 0
                    Connections { target: dlg; function onCurrentChanged() { flick.contentY = 0 } }

                    // ---- Appearance
                    ColumnLayout {
                        id: appearanceCol
                        objectName: "settingsAppearance"
                        visible: dlg.current === dlg.appearanceAt
                        Layout.fillWidth: true
                        spacing: 6
                        // the theme, glass and outlines are the header's theme button (ThemePicker, user 2026-09-27);
                        // UI Scale and the app icon came back here from its Window page (user, 2026-12-07)
                        Heading { text: Tr.t("Window"); Layout.topMargin: 0 }
                        GroupCard {
                            SwitchRow {
                                objectName: "tipsSwitch"
                                text: "Show Tips"
                                note: "The tips above each stage's progress bar."
                                on: Shell.showTips
                                onFlipped: (v) => Shell.showTips = v
                            }
                            ActionRow {
                                text: "Fit Window to Content"
                                button: "Fit"
                                shortcut: "Ctrl+0"
                                onRun: if (dlg.window) dlg.window.fitToContent()
                            }
                        }
                        Heading { text: Tr.t("Language") }
                        GroupCard {
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 14
                                Text {
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                    text: Tr.t("The language Studio's own text is shown in. The log file, the manual and saved files stay in English.")
                                    color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                                    font.family: Theme.bodyFont
                                    font.pixelSize: Theme.smallSize
                                }
                                Dropdown {
                                    objectName: "languageBox"
                                    boxWidth: 150
                                    model: Shell.languages.map(l => l.name)
                                    currentIndex: Shell.languages.findIndex(l => l.code === Shell.language)
                                    onActivated: (i) => Shell.language = Shell.languages[i].code
                                }
                            }
                            // a form in the browser: Studio itself sends nothing (user, 2026-12-26)
                            AccentButton {
                                objectName: "requestLanguage"
                                text: "Request a Language"
                                kind: "outline"
                                onClicked: Qt.openUrlExternally("https://docs.google.com/forms/d/e/1FAIpQLSfC03VBM4-GpwGf23AXdukAmdSIBrPG9B9S6yHdox886Unt8A/viewform")
                                HoverTip { tip: "Opens a short form in your browser, where you can ask for Studio in your language. Studio itself sends nothing." }
                            }
                        }
                        // UI Scale: 75-100%, double-click for Auto (by screen). The whole window rescales at each
                        // value, so it applies once the turning stops.
                        Heading { text: Tr.t("UI Scale") }
                        GroupCard {
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 14
                                Text {
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                    text: Tr.t("How large the whole window is drawn. Auto picks by the screen's height ("
                                          + scaleKnobStore.autoPct + " % here); double-click the knob for Auto.")
                                    color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                                    font.family: Theme.bodyFont
                                    font.pixelSize: Theme.smallSize
                                }
                                QtObject {
                                    id: scaleKnobStore
                                    readonly property real autoPct: Math.round((dlg.window ? dlg.window.autoZoom : 1) * 100)
                                    function current() { return Shell.uiScale === "auto" ? autoPct : Math.round(Number(Shell.uiScale) * 100) }
                                    property real pct: current()
                                    property real pending: -1
                                    function apply() {
                                        if (pending < 0) return
                                        const v = Math.round(pending); pending = -1
                                        Shell.uiScale = v === autoPct ? "auto" : String(v / 100)
                                        pct = Qt.binding(() => current())
                                    }
                                }
                                Timer { id: scaleApply; interval: 450; onTriggered: scaleKnobStore.apply() }
                                DialField {
                                    objectName: "uiScaleKnob"
                                    store: scaleKnobStore; key: "pct"
                                    label: Shell.uiScale === "auto" && scaleKnobStore.pending < 0 ? "Scale · Auto" : "UI Scale"
                                    size: 50; captionLines: 1
                                    Layout.preferredWidth: 80
                                    from: 75; to: 100; step: 5; decimals: 0
                                    defaultValue: scaleKnobStore.autoPct
                                    Layout.alignment: Qt.AlignTop
                                    onMoved: (v) => { scaleKnobStore.pending = v; scaleApply.restart() }
                                    onReleased: (v) => { scaleKnobStore.pending = v; scaleApply.restart() }
                                    help: "UI Scale: how large the whole window is drawn, 75-100%. Auto picks by the screen's "
                                          + "height (" + scaleKnobStore.autoPct + "% here). Double-click (or right-click) for Auto."
                                }
                            }
                        }
                        // The app icon (user, 2026-10-08): the window's, the taskbar's, the title bar's and the
                        // notifications'. Fifteen colourways, matte (with grain) or glossy, and the icon Studio had
                        // before as Classic.
                        RowLayout {
                            Layout.fillWidth: true
                            Heading { text: Tr.t("App Icon"); Layout.fillWidth: true }
                            SegmentedControl {
                                id: iconFinish
                                objectName: "iconFinish"
                                compact: true
                                controlled: true
                                fontSize: 12
                                model: ["Matte", "Glossy"]
                                // the finish shown: the current icon's; while it is Classic, the set picked
                                // (Matte at first). Never assigned: assigning broke the binding, and after
                                // Classic the switch and grid no longer followed the icon (bug sweep A1)
                                property string classicFinish: "matte"
                                readonly property string finish: Shell.appIcon.endsWith("_glossy") ? "glossy"
                                                                 : Shell.appIcon.endsWith("_matte") ? "matte" : classicFinish
                                currentIndex: finish === "glossy" ? 1 : 0
                                onActivated: (i) => {
                                    const want = i === 1 ? "glossy" : "matte"
                                    const cur = Shell.appIcon
                                    if (cur.endsWith("_matte") || cur.endsWith("_glossy"))
                                        Shell.appIcon = cur.replace(/_(matte|glossy)$/, "_" + want)  // the same colours, the other finish
                                    else
                                        classicFinish = want                                        // Classic: just show that set
                                }
                                HoverTip { tip: "Matte has a fine film grain and no sheen; Glossy is smooth with a soft highlight." }
                            }
                        }
                        Grid {
                            id: iconGrid
                            objectName: "appIconGrid"
                            columns: 8
                            spacing: 4
                            Repeater {
                                model: Shell.appIcons.filter(i => i.finish === iconFinish.finish || i.id === "classic")
                                Rectangle {
                                    id: iconCell
                                    required property var modelData
                                    readonly property bool current: modelData.id === Shell.appIcon
                                    objectName: "appIconCell"
                                    width: Math.min(64, (appearanceCol.width - 7 * iconGrid.spacing) / 8)
                                    height: width
                                    radius: 10
                                    color: iconHover.hovered ? Theme.hover : "transparent"
                                    border.width: current ? 1.5 : 0
                                    border.color: Theme.accent
                                    Image {
                                        anchors.centerIn: parent
                                        width: parent.width - 10; height: width
                                        source: iconCell.modelData.url
                                        sourceSize: Qt.size(128, 128)
                                        smooth: true
                                        mipmap: true
                                        scale: iconHover.hovered ? 1.08 : 1
                                        Behavior on scale { NumberAnimation { duration: Theme.dur(180); easing.type: Easing.OutBack } }
                                    }
                                    HoverHandler { id: iconHover; cursorShape: Qt.PointingHandCursor }
                                    TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: Shell.appIcon = iconCell.modelData.id }
                                    HoverTip { tip: iconCell.modelData.name + (iconCell.modelData.finish ? " (" + iconCell.modelData.finish + ")" : "") }
                                }
                            }
                        }
                    }

                    // ---- Keyboard Shortcuts (user, 2026-10-02): every shortcut, by where it works
                    ColumnLayout {
                        objectName: "settingsShortcuts"
                        visible: dlg.current === dlg.shortcutsAt
                        Layout.fillWidth: true
                        spacing: 6
                        Note { text: Tr.t("Shortcuts with a single letter or arrow work when you're not typing in a box.") }
                        Repeater {
                            model: [
                                { title: "Everywhere", rows: [
                                    ["Ctrl+1 … Ctrl+4", "Go to DepthCrafter, Splatting, Inpainting, Merging"],
                                    ["Ctrl+5", "Go to Extra"],
                                    ["Ctrl+Tab · Ctrl+Shift+Tab", "Next stage · the one before"],
                                    ["Ctrl+P", "Open the project list"],
                                    ["Ctrl+,", "Open or close Settings"],
                                    ["Ctrl+`", "Show or hide the console"],
                                    ["Ctrl+0", "Fit the window to the page"],
                                    ["Ctrl+= · Ctrl+-", "UI Scale up · down"],
                                    ["F1", "Open the manual at this stage"]] },
                                { title: "Previews (Splatting, Merging)", rows: [
                                    ["Left · Right", "One frame back · forward"],
                                    ["Shift+Left · Shift+Right", "Ten frames back · forward"],
                                    ["Home · End", "First · last frame"],
                                    ["Up · Down", "Previous · next clip (also Ctrl+Left · Ctrl+Right)"],
                                    ["Space", "Play or pause"],
                                    ["Shift+Space", "Fast forward"],
                                    ["F11", "Full Preview, full screen (Splatting, Merging); Escape or F11 closes it. Up · Down, Left · Right, Home · End and Space work there too"]] },
                                { title: "Splatting", rows: [
                                    ["Ctrl+S", "Create or update the clip's sidecar"],
                                    ["Ctrl+T", "Detect Text"],
                                    ["Ctrl+M", "Edit Depth Map: this clip in the Depth Map Editor"],
                                    ["S", "Add a static keyframe"],
                                    ["D", "Add a dynamic keyframe"],
                                    ["C", "Pick Convergence: then click the picture (C again cancels)"],
                                    ["Mouse side buttons", "The actions picked in Settings > Studio"]] },
                                { title: "Detect Text", rows: [
                                    ["Left · Right", "One frame (Shift: ten)"],
                                    ["Home · End", "First · last frame"],
                                    ["I · O", "Set From · Set To at this frame"]] },
                                { title: "Depth Map Editor", rows: [
                                    ["Left · Right", "One frame back · forward"],
                                    ["S · D", "Key the selected layer: static · dynamic"],
                                    ["Ctrl+Z", "Undo the last edit"],
                                    ["Ctrl+Y · Ctrl+Shift+Z", "Redo it"]] },
                                { title: "Console", rows: [
                                    ["Ctrl+C · Ctrl+A", "Copy the selected lines · select the whole tab"],
                                    ["Ctrl+Tab · Ctrl+Shift+Tab", "Next tab · the one before"]] }
                            ]
                            ColumnLayout {
                                id: group
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: 6
                                Heading { text: Tr.t(group.modelData.title) }
                                GroupCard {
                                    spacing: 12
                                    Repeater {
                                        model: group.modelData.rows
                                        RowLayout {
                                            id: keyRow
                                            required property var modelData
                                            objectName: "shortcutRow"
                                            Layout.fillWidth: true
                                            spacing: 14
                                            Rectangle {
                                                Layout.preferredWidth: 210
                                                Layout.alignment: Qt.AlignTop
                                                implicitHeight: keyText.implicitHeight + 8
                                                color: "transparent"
                                                Rectangle {
                                                    width: keyText.implicitWidth + 14
                                                    height: parent.height
                                                    radius: 6
                                                    color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.06)
                                                    border.width: 1
                                                    border.color: Theme.border
                                                    Text {
                                                        id: keyText
                                                        anchors.centerIn: parent
                                                        text: Tr.t(keyRow.modelData[0])
                                                        color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                                                        font.family: Theme.tabFont
                                                        font.pixelSize: Theme.smallSize + 1
                                                    }
                                                }
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                Layout.alignment: Qt.AlignVCenter
                                                text: Tr.t(keyRow.modelData[1])
                                                color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                                                font.family: Theme.bodyFont
                                                font.pixelSize: Theme.bodySize
                                                wrapMode: Text.WordWrap
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // ---- Tips (user, 2026-10-11): every tip in Studio, by what it's for -- the same
                    // lists the tip faders above the progress bars show (tips.js)
                    ColumnLayout {
                        objectName: "settingsTips"
                        visible: dlg.current === dlg.tipsAt
                        Layout.fillWidth: true
                        spacing: 6
                        Note { text: Tr.t("Every tip in Studio, by what it's for. Each stage shows its own, one at a time, above its progress bar.") }
                        Repeater {
                            model: Tips.GROUPS
                            ColumnLayout {
                                id: tipGroup
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: 6
                                Heading { text: Tr.t(tipGroup.modelData.title) }
                                GroupCard {
                                    spacing: 12
                                    Repeater {
                                        model: tipGroup.modelData.tips
                                        RowLayout {
                                            id: tipRow
                                            required property var modelData
                                            objectName: "tipRow"
                                            Layout.fillWidth: true
                                            spacing: 8
                                            Rectangle {
                                                Layout.alignment: Qt.AlignTop
                                                Layout.topMargin: Math.round(Theme.bodySize * 0.55)
                                                implicitWidth: 5; implicitHeight: 5; radius: 2.5
                                                color: Theme.accent
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                text: Tr.t(tipRow.modelData)
                                                color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                                                font.family: Theme.bodyFont
                                                font.pixelSize: Theme.bodySize
                                                wrapMode: Text.WordWrap
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // ---- the old menus: the stage's own, Studio, GPU
                    Repeater {
                        model: dlg.builtSections
                        ColumnLayout {
                            id: sec
                            required property var modelData
                            required property int index
                            objectName: "settingsSection"
                            visible: dlg.current === dlg.navIndex(index)
                            Layout.fillWidth: true
                            spacing: 8
                            // the manual (user, 2026-10-04): its contents from Studio, a
                            // stage's own section from the stage's
                            RowLayout {
                                objectName: "settingsManualRow"
                                visible: sec.modelData.manual !== undefined
                                Layout.fillWidth: true
                                // first in the section: clear of the close button in the corner
                                Layout.rightMargin: 40
                                spacing: 10
                                Text {
                                    text: Tr.t(sec.modelData.manualName
                                          ? "How " + sec.modelData.manualName + " works, step by step, with every setting explained."
                                          : "The StereoCrafter Studio manual: setup, every stage, and troubleshooting.")
                                    color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                                    font.family: Theme.bodyFont
                                    font.pixelSize: Theme.bodySize
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                                AccentButton {
                                    objectName: "settingsManualButton"
                                    text: sec.modelData.manualName ? "Open " + sec.modelData.manualName + " in the Manual"
                                                                   : "Open the Manual"
                                    kind: "outline"
                                    onClicked: {
                                        if (Shell.openManual(sec.modelData.manual || "")) dlg.close()
                                        else Theme.toast("warning", "Manual not found", "The manual isn't in this Studio folder (docs/manual).")
                                    }
                                    HoverTip { tip: "Opens the manual in your web browser" + (sec.modelData.manualName
                                                    ? ", at its " + sec.modelData.manualName + " section." : ".") + " F1 does the same from any page." }
                                }
                            }
                            Repeater {
                                model: sec.modelData.menus
                                MenuRows {
                                    required property var modelData
                                    menu: modelData
                                    onCloseRequested: dlg.close()
                                }
                            }
                            // Projects (user, 2026-12-05: "the whole projects section doesnt make sense in appearance
                            // and should go in the studio section"): on the Studio page, after its menus
                            ColumnLayout {
                                objectName: "settingsProjects"
                                visible: sec.modelData.name === "Studio"
                                Layout.fillWidth: true
                                spacing: 8
                                // the caption's project button lists this folder's projects (user, 2026-10-01)
                                Heading { text: Tr.t("Projects") }
                                GroupCard {
                                    ActionRow {
                                        objectName: "projectsRootRow"
                                        text: "Projects Folder"
                                        tip: "The folder that holds your projects, one folder per movie or show -- or Movies and "
                                             + "TV Shows folders holding them. The project button in the middle of the title bar "
                                             + "lists them. A show is a project with an Episode folder inside."
                                        detail: Shell.projectsRoot || "Not set"
                                        button: "Change…"
                                        onRun: projectsRootSettingsDlg.open()
                                    }
                                    // shows kept somewhere else (user, 2026-10-02)
                                    ActionRow {
                                        objectName: "showsRootRow"
                                        text: "TV Shows Folder"
                                        tip: "Optional: if your TV shows are kept apart from the movies, the folder holding them. "
                                             + "Every folder in it is listed under TV Shows. Not set, shows are found in the Projects Folder."
                                        detail: Shell.showsRoot || "Not set (optional)"
                                        button: "Change…"
                                        onRun: showsRootSettingsDlg.open()
                                    }
                                    ActionRow {
                                        objectName: "showsRootClear"
                                        visible: Shell.showsRoot !== ""
                                        text: "Use the Projects Folder for shows"
                                        button: "Clear"
                                        onRun: Shell.showsRoot = ""
                                    }
                                    // the clips marked in Resolve, by colour, above every stage's chapters (user, 2026-12-05)
                                    ActionRow {
                                        objectName: "resolveMarkersRow"
                                        text: "Import Markers from DaVinci Resolve"
                                        tip: "Reads the clip markers on the timeline open in DaVinci Resolve now, and changes "
                                             + "nothing there. Each colour then sits at the top of every stage's chapter list: "
                                             + "pick one and the stage works on just those clips, each in its own chapter's "
                                             + "folders. Without chapters, the clips are found by name in the stage's folders. "
                                             + "Import again after changing markers in Resolve."
                                        detail: Shell.markers.resolveText
                                        button: Shell.markers.importing ? "Importing…" : "Import"
                                        enabled: !Shell.markers.importing && Shell.markers.removing === ""
                                        onRun: Shell.markers.importFromResolve()
                                    }
                                    // a colour's clip markers off the open timeline in Resolve itself, each kept first
                                    // (user, 2026-12-10); a button per colour Resolve has now, asked before
                                    RowLayout {
                                        objectName: "resolveRemoveRow"
                                        visible: Shell.markers.removable.length > 0
                                        Layout.fillWidth: true
                                        spacing: 12
                                        Text {
                                            text: Tr.t(Shell.markers.removing !== "" ? "Removing " + Shell.markers.removing + " Markers…"
                                                                                 : "Remove Markers in DaVinci Resolve")
                                            color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                                            font.family: Theme.bodyFont
                                            font.pixelSize: Theme.bodySize
                                            Layout.fillWidth: true
                                            elide: Text.ElideRight
                                            HoverTip { tip: "Takes every clip marker of one colour off the timeline open in DaVinci "
                                                            + "Resolve -- in Resolve itself, asked first. A copy of each marker is kept "
                                                            + "first, in the project folder's .resolve_markers_removed folder, and the "
                                                            + "colour leaves every stage's chapter list." }
                                        }
                                        Flow {
                                            Layout.maximumWidth: 420
                                            spacing: 6
                                            layoutDirection: Qt.RightToLeft
                                            Repeater {
                                                model: Shell.markers.removable
                                                Row {
                                                    required property var modelData
                                                    spacing: 5
                                                    Rectangle {      // the colour, as Resolve shows it
                                                        width: 9; height: 9; radius: 4.5
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        color: Theme.markerColor(parent.modelData.color)
                                                    }
                                                    AccentButton {
                                                        objectName: "resolveRemove_" + parent.modelData.color
                                                        kind: "outline"
                                                        text: parent.modelData.color + " · " + parent.modelData.count
                                                        enabled: Shell.markers.removing === "" && !Shell.markers.importing
                                                        onClicked: Shell.markers.askToRemove(parent.modelData.color)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                GroupCard {
                                    objectName: "tidyFinishedCard"
                                    visible: dlg.tidyChapters.length > 0
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 12
                                        Text {
                                            text: Tr.t("Tidy Finished Folders")
                                            color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                                            font.family: Theme.bodyFont
                                            font.pixelSize: Theme.bodySize
                                            Layout.fillWidth: true
                                            elide: Text.ElideRight
                                            HoverTip {
                                                tip: "A re-run moves a chapter's clips one finished folder deeper each time. "
                                                     + "This brings the chapter's Source, Depth Maps and hi-res and lo-res Splats "
                                                     + "clips, sidecars and all, "
                                                     + "back up into one finished folder. You see what moves first."
                                            }
                                        }
                                        Dropdown {
                                            objectName: "tidyFinishedChapter"
                                            boxWidth: 240
                                            model: dlg.tidyChapters.map(c => c.name)
                                            currentIndex: dlg.tidyIndex
                                            onActivated: (i) => dlg.tidyIndex = i
                                        }
                                        AccentButton {
                                            objectName: "tidyFinishedButton"
                                            text: "Tidy…"
                                            kind: "outline"
                                            enabled: !Theme.calm && dlg.tidyIndex >= 0 && dlg.tidyIndex < dlg.tidyChapters.length
                                            onClicked: dlg.askTidy(dlg.tidyChapters[dlg.tidyIndex].num)
                                        }
                                    }
                                }
                            }
                            // a stage's own panel after its menus (DepthCrafter's custom
                            // resolution presets, user 2026-10-05): its page's settingsExtra
                            Loader {
                                objectName: "settingsExtra"
                                active: !!sec.modelData.extra
                                visible: active
                                sourceComponent: sec.modelData.extra || null
                                Layout.fillWidth: true
                            }
                            Note {
                                visible: sec.modelData.menus.length === 0 && !sec.modelData.extra
                                text: Tr.t("This stage has no settings of its own here.")
                            }
                        }
                    }
                }
            }
            // the page goes on: its edge fades, and a button says so (user, 2026-10-11).
            // They change only as the page scrolls -- nothing animates while it sits still.
            Rectangle {
                objectName: "settingsFadeTop"
                x: flick.x; y: flick.y
                width: flick.width - 12; height: 28
                opacity: flick.moreAbove ? 1 : 0
                visible: opacity > 0 && !settingsGlass.visible
                Behavior on opacity { NumberAnimation { duration: Theme.dur(160) } }
                gradient: Gradient {
                    GradientStop { position: 0; color: Theme.field }
                    GradientStop { position: 1; color: Theme.alpha(Theme.field, 0) }
                }
            }
            Rectangle {
                objectName: "settingsFadeBottom"
                x: flick.x; y: flick.y + flick.height - height
                width: flick.width - 12; height: 56
                opacity: flick.moreBelow ? 1 : 0
                visible: opacity > 0 && !settingsGlass.visible
                Behavior on opacity { NumberAnimation { duration: Theme.dur(160) } }
                gradient: Gradient {
                    GradientStop { position: 0; color: Theme.alpha(Theme.field, 0) }
                    GradientStop { position: 1; color: Theme.field }
                }
            }
            Rectangle {
                id: moreButton
                objectName: "settingsMoreBelow"
                anchors.horizontalCenter: flick.horizontalCenter
                y: flick.y + flick.height - height - 6
                width: moreRow.implicitWidth + 24; height: 28; radius: 14
                color: moreHover.hovered ? Theme.hover : Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.07)
                border.width: 1
                border.color: Theme.border
                opacity: flick.moreBelow ? 1 : 0
                visible: opacity > 0
                Behavior on opacity { NumberAnimation { duration: Theme.dur(160) } }
                Row {
                    id: moreRow
                    anchors.centerIn: parent
                    spacing: 6
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: Tr.t("More below")
                        color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                        font.family: Theme.bodyFont
                        font.pixelSize: Theme.smallSize
                    }
                    Icon { anchors.verticalCenter: parent.verticalCenter; glyph: Theme.icon.down; size: 9; color: Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null) }
                }
                HoverHandler { id: moreHover; cursorShape: Qt.PointingHandCursor }
                // a page's worth down (not to the end: the next setting stays in sight)
                TapHandler {
                    onTapped: flick.contentY = Math.min(flick.contentHeight - flick.height, flick.contentY + flick.height * 0.8)
                }
            }
        }
    }

    FolderPicker {
        id: projectsRootSettingsDlg
        title: "Projects folder (holds one folder per movie or show)"
        currentFolder: Shell.pathToUrl(Shell.projectsRoot || Shell.projectFolder)
        onAccepted: {
            Shell.projectsRoot = Shell.urlToPath(selectedFolder)
            Theme.toast("success", "Projects folder set", Shell.projectsRoot)
        }
    }
    FolderPicker {
        id: showsRootSettingsDlg
        title: "TV shows folder (holds one folder per show)"
        currentFolder: Shell.pathToUrl(Shell.showsRoot || Shell.projectsRoot || Shell.projectFolder)
        onAccepted: {
            Shell.showsRoot = Shell.urlToPath(selectedFolder)
            Theme.toast("success", "TV shows folder set", Shell.showsRoot)
        }
    }
}
