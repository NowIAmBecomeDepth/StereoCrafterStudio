import QtQuick
import Studio

// Puts a TextVeil under every text in `root` (user, 2026-12-11: "a faded color matched patternless background behind
// all the text ... same exact way its done on the stage and substage tabs"). Walks the item tree once the page has
// settled and again every few seconds while nothing runs (lists fill, pages swap in) -- only texts without one get
// one. Skipped: text inside controls that carry their own glass or field (buttons, segments, drop-downs, text boxes,
// switches) and icon glyphs. Under Liquid Glass only; while a job runs (Theme.calm) the pass is slower.
Item {
    id: tv
    property Item root: null
    property int made: 0
    readonly property var skipTypes: /AccentButton|IconButton|SegmentedControl|SettingSegments_QML|Dropdown|ComboBox|TextBox|TextField|TextInput|Toggle|GlassSwitch|Switch|HoverTip|Popup|FullscreenButton|ChangeFoldersButton/
    Component { id: veilComp; TextVeil {} }

    // any Text, whatever its type is called (RowName, RowHint, a page's inline ones): by its properties, not its name
    function isText(it) {
        return it.contentWidth !== undefined && it.elide !== undefined && it.font !== undefined
            && it.textFormat !== undefined && it.cursorPosition === undefined
    }
    function hasVeil(t) {
        const kids = t.children
        for (let i = 0; i < kids.length; ++i) if (kids[i].objectName === "textVeil") return true
        return false
    }
    function walk(it, depth) {
        if (!it || depth > 60) return
        const name = String(it)
        if (tv.skipTypes.test(name)) return
        // by what it is, whatever its type is called (inline components): a drop-down, a button or switch, a field
        if (it.displayText !== undefined && it.popup !== undefined) return
        if (it.checkable !== undefined && it.pressed !== undefined && it.clicked !== undefined) return
        if (it.cursorPosition !== undefined) return
        if (tv.isText(it)) {
            if (it.font && it.font.family === Theme.iconFont) return
            if (!tv.hasVeil(it)) { veilComp.createObject(it); tv.made++ }
            return
        }
        const kids = it.children
        for (let i = 0; i < kids.length; ++i) walk(kids[i], depth + 1)
    }
    function scan() { if (root && Theme.liquid) walk(root, 0) }
    Timer { interval: 1200; running: true; onTriggered: tv.scan() }
    // rows made again (Current Clip Info's when the clip changes, the list's) get theirs on the next pass; during a job
    // a slower pass -- a walk of the tree, and a veil only where a new text appeared: nothing redraws on its own
    Timer { interval: Theme.calm ? 6000 : 2000; repeat: true; running: Theme.liquid && Theme.textBacking > 0.001; onTriggered: tv.scan() }
}
