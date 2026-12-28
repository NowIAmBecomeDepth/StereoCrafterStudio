import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Studio

// v1's chapter dropdown: point the stage at one chapter of the project and
// every path fills from the project's stage folders. "Manual paths" leaves
// the fields alone; editing a path by hand switches back to it.
ComboBox {
    id: box
    property var dc
    signal picked(int num)                 // a real pick, not a refresh
    // Scene Cut's extra entry (v1 _CHAPTER_WHOLE): the whole movie, its
    // scenes filed into chapter folders. The controller knows it as -2.
    property bool wholeMovie: false
    implicitWidth: 260
    // In a section header it gives way first when the window is narrow.
    Layout.fillWidth: true
    Layout.minimumWidth: 150
    Layout.maximumWidth: 260
    implicitHeight: Theme.rowHeight
    font.family: Theme.bodyFont
    font.pixelSize: Theme.bodySize
    hoverEnabled: true

    // DaVinci Resolve's marker colours (Shell.markers; user, 2026-12-05): listed by the stage above its chapters
    // ("marker": the colour); imported from Settings > Projects
    readonly property var entries: {
        const out = [{ num: -1, label: "Manual paths", marker: "" }]
        if (wholeMovie) out.push({ num: -2, label: "Whole Movie (all chapters)", marker: "" })
        for (const c of (dc ? dc.chapters : []))
            out.push({ num: c.num, label: c.name, marker: c.marker || "" })
        return out
    }
    model: entries.map(e => e.label)
    function indexFor(n) {
        for (let i = 0; i < entries.length; ++i)
            if (entries[i].num === n) return i
        return 0
    }
    currentIndex: indexFor(dc ? dc.chapterNum : -1)
    readonly property string currentMarker: (entries[currentIndex] || {}).marker || ""
    onActivated: (i) => {
        const num = entries[i].num
        dc.pickChapter(num)
        Shell.shareChapter(dc, num)        // the stage's other tabs too (user, 2026-12-26)
        picked(num)
    }
    // On the project with no chapter and no folders yet (project_memory, 2026-11-12):
    // it says so, in amber, until a chapter is picked or a folder set
    // (read on chapterChanged, not bound: reading it can settle the flag, which says
    // chapterChanged again -- a binding loop)
    property bool needs: false
    function lookNeeds() { needs = !!dc && !!dc.needsChapter }
    onDcChanged: lookNeeds()
    Component.onCompleted: lookNeeds()
    Connections {
        target: box.dc
        ignoreUnknownSignals: true
        function onChapterChanged() { Qt.callLater(box.lookNeeds) }
    }
    displayText: needs ? "Pick a chapter" : currentText

    // Studio's own tooltip (user, 2026-10-02: Qt's attached one was black, and could run off the window); not while the list is open
    HoverTip {
        tip: box.popup.visible ? "" : (box.needs ? "This stage has no folders in this project yet. Pick a chapter here, "
                                                   + "or set its folders by hand.\n\n" : "")
             + "Point this stage at one chapter of the movie. Studio finds the chapter's folder in each "
             + "stage folder of the project and fills Input and Output from them.\n\n"
             + "The stage's other tabs go to the same chapter. One at work goes there when it has finished.\n\n"
             + "\"Whole project\" is a project whose stage folders hold the clips directly, with no chapter folders.\n\n"
             + "\"Manual paths\" leaves the fields as you set them. Editing a path by hand switches back to it.\n\n"
             + "Marker colours (above the chapters) are the clips you marked in DaVinci Resolve, imported in Settings > "
             + "Projects: pick one and this stage works on just those clips, each in its own chapter's folders."
    }

    // the text white or near-black by what lies under it (Theme.inkAt; user, 2026-12-05), the theme's off glass
    readonly property string localInk: pickGlass.visible && !pickGlass.viaWindow
        ? Theme.inkAt(pickGlass.origin.x, pickGlass.origin.y, width, height, "#000000", 0, pickGlass.target) : ""
    readonly property color ink: localInk !== "" ? localInk : Theme.fgIn(typeof parent !== "undefined" ? parent : null)
    contentItem: Row {
        leftPadding: 10
        spacing: 8
        Icon { glyph: box.needs ? Theme.icon.warning : Theme.icon.project; size: 13; visible: !box.currentMarker
               color: box.needs ? Theme.warning : box.localInk !== "" ? box.ink : Theme.accentInk
               anchors.verticalCenter: parent.verticalCenter }
        Rectangle {                     // on a marker colour: its dot where the folder icon was
            visible: !!box.currentMarker
            width: 11; height: 11; radius: 5.5
            anchors.verticalCenter: parent.verticalCenter
            color: Theme.markerColor(box.currentMarker)
            border.width: 1; border.color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.25)
        }
        Text {
            objectName: "chapterPickerText"
            anchors.verticalCenter: parent.verticalCenter
            width: box.width - 64
            text: Tr.t(box.displayText)
            color: box.needs ? Theme.warning : box.ink
            font: box.font
            elide: Text.ElideRight
        }
    }
    indicator: Icon {
        x: box.width - width - 10
        y: (box.height - height) / 2
        glyph: Theme.icon.down
        size: 10
        color: box.localInk !== "" ? Theme.alpha(box.ink, 0.75) : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
        rotation: box.popup.visible ? 180 : 0
        Behavior on rotation { NumberAnimation { duration: Theme.dur(260); easing.type: Easing.OutBack } }
    }
    // held: lifts as the glass buttons beside it and the stage key (user, 2026-12-14)
    property real lift: pressed && !Theme.calm ? 1 : 0
    Behavior on lift { NumberAnimation { duration: Theme.dur(120); easing.type: Easing.OutCubic } }
    background: Rectangle {
        radius: 16
        readonly property color tone: box.needs ? Theme.warning : Theme.accent
        // under Liquid Glass a raised glass capsule (user, 2026-12-05: "make the hide folders/chapter dropdown
        // glass"); its edge only to ask for a chapter (the warning) or while its list is open
        readonly property bool onGlass: pickGlass.visible
        color: onGlass ? "transparent" : box.hovered ? Theme.alpha(tone, 0.16) : Theme.alpha(tone, 0.1)
        border.width: onGlass && !box.needs && !box.popup.visible ? 0 : 1
        border.color: Theme.alpha(tone, box.popup.visible ? 0.8 : box.needs ? 0.6 : 0.4)
        Behavior on color { ColorAnimation { duration: Theme.dur(140) } }
        LiquidGlass {
            id: pickGlass
            objectName: "chapterPickerGlass"
            z: -1
            variant: "fieldRaised"
            capsule: true
            margin: 8
            ink: box.ink
            // darker under white text, lighter under dark, no guard (user, 2026-12-05), as the glass buttons beside it
            inkGuard: box.localInk !== "" ? 0 : 1
            tint: box.localInk === "#f4f4f4" ? "#000000" : box.localInk === "#141414" ? "#ffffff" : Theme.liquidNeutral
            tintAmount: box.localInk !== "" ? 0.24 : look.tintAmount
            // flat as the stage key at rest -- no dome, no lens, no sheen, its thin rim -- and held it lifts as
            // the key does: the rim 3x wider, a lens curve, the colour fringes up (user, 2026-12-14: "too round,
            // lets give them a flatter glass look like the stage and sub stage tabs ... a click makes them appear
            // to lift up and be more round"; StageTabBar's pill)
            magnify: 0
            sheenSet: 0
            refraction: look.refraction * Theme.liquidBend * (1 - 0.3 * box.lift)
            bevel: look.bevel + 24 * box.lift
            curve: 0.45 * box.lift * Theme.liquidBend
            dispersion: look.dispersion + 0.3 * box.lift
        }
    }
    delegate: ItemDelegate {
        id: item
        required property int index
        required property var modelData
        width: ListView.view ? ListView.view.width : box.width
        height: 30
        highlighted: box.highlightedIndex === index
        readonly property var entry: box.entries[index] || {}
        contentItem: Row {
            spacing: 8
            Rectangle {
                visible: !!item.entry.marker
                width: 10; height: 10; radius: 5
                anchors.verticalCenter: parent.verticalCenter
                color: Theme.markerColor(item.entry.marker || "")
                border.width: 1; border.color: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.25)
            }
            Text {
                width: item.width - (item.entry.marker ? 46 : 28)
                anchors.verticalCenter: parent.verticalCenter
                text: Tr.t(item.modelData)
                color: item.index === box.currentIndex ? Theme.accentInk : Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont
                font.pixelSize: Theme.bodySize
                font.italic: item.index === 0
                elide: Text.ElideRight
            }
        }
        background: null
    }
    popup: Popup {
        y: box.height + 4
        width: Math.max(box.width, 300)
        implicitHeight: Math.min(list.contentHeight + 8, 420)
        padding: 4
        transformOrigin: Popup.Top
        enter: PopIn { fromScale: 0.9 }
        exit: PopOut {}
        contentItem: ListView {
            id: list
            clip: true
            implicitHeight: contentHeight
            model: box.popup.visible ? box.delegateModel : null
            currentIndex: box.highlightedIndex
            highlightMoveDuration: Theme.dur(140)
            highlight: Rectangle { radius: 6; color: Theme.alpha(Theme.accent, 0.16) }
            ScrollBar.vertical: SlimScrollBar {}
            FastWheel { view: list }
        }
        // under Liquid Glass the list is glass too, as the stage strip's drop-downs and the tooltips (user,
        // 2026-12-05: "lets make the actual chapter dropdown list glass")
        // GlassPopupBack counts it in Theme.glassPopups while open -- what makes the window's picture this glass
        // bends; a bare LiquidGlass here never got one and stayed the solid card (user, 2026-12-06)
        background: GlassPopupBack {
            shown: box.popup.visible
            glassName: "chapterListGlass"
            variant: "tip"
            plainRadius: 9
            glassRadius: 18
            margin: 10
            shadow: false
        }
    }
}
