import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import Studio

// Draw Fill Line (user, 2026-12-03: "a manual line option to edge fill, i define where the mask line is for the
// inpainter to fill the rest to the edge"; core/removal/edge_fill.LINES). One eye of a clip at the frame picked
// below. A click puts a point, a drag moves one, a right-click takes one away. The fill reaches from the edge picked
// to the line on every row of every frame, in place of the splat mask's strip, and fades into the picture past it.
// The line is kept beside the clips (EdgeFill.setLine); this is only the window.
Window {
    id: win
    property var ef: null
    property string name: ""
    property string thumb: ""           // the file that shows the eye
    property string part: "whole"       // ...all of it, or a half of an SBS
    property string ver: "0"
    property string eye: "R"
    property int frames: 1
    property int frame: 0
    property string edge: "left"
    property var points: []             // [[x, y], ...]: fractions of the eye
    property real stripFrac: 0          // the splat mask's strip, for reference: a fraction of the eye's width
    property string stripEdge: "left"
    property int eyeWidth: 0            // the eye's width in pixels, for the cut's readout (0: not known)
    property bool had: false
    property int dragging: -1

    title: Tr.t("Draw Fill Line — " + name)
    width: 1400
    height: 900
    minimumWidth: 820
    minimumHeight: 560
    color: Theme.bg
    visible: false

    function openFor(o) {
        name = o.name
        thumb = o.thumb
        part = o.part || "whole"
        ver = String(o.ver || "0")
        eye = o.eye || "R"
        frames = Math.max(1, o.frames || 1)
        frame = o.frame >= 0 ? Math.min(o.frame, frames - 1) : Math.floor((frames - 1) * 0.4)
        stripFrac = o.stripFrac || 0
        stripEdge = o.stripEdge || (eye === "L" ? "right" : "left")
        eyeWidth = (ef && thumb ? ef.eyeWidthOf(thumb, part) : 0) || o.eyeWidth || 0
        const line = ef.lineOf(name)
        had = !!(line && line.points)
        edge = had ? line.edge : stripEdge
        points = had ? line.points.map(p => [p[0], p[1]]) : []
        dragging = -1
        show(); raise(); requestActivate()
    }
    function sorted(ps) { return ps.slice().sort((a, b) => a[1] - b[1]) }
    // how far in from the edge the line cuts, in the eye's pixels (user, 2026-12-12: "add a pixel amount too so
    // i know how many pixels wide i'm cutting it"): [narrowest, widest], or [] with no point / no width.
    // Rounded up, as the fill takes it.
    function cutPx(ps, side, w) {
        if (!ps.length || w <= 0) return []
        const d = ps.map(p => Math.ceil((side === "left" ? p[0] : 1 - p[0]) * w - 1e-6))   // 1 - 0.7 is a hair over 0.3
        return [Math.min.apply(null, d), Math.max.apply(null, d)]
    }
    readonly property var cut: cutPx(points, edge, eyeWidth)
    readonly property int stripPx: Math.round(stripFrac * eyeWidth)

    component Note: Text {
        color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
        wrapMode: Text.WordWrap
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 8

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#101010"
            Image {
                id: pic
                objectName: "efLinePicture"
                anchors.fill: parent
                fillMode: Image.PreserveAspectFit
                asynchronous: true
                cache: false
                source: win.visible && win.thumb ? "image://edgethumb/h1080/" + win.frame + "/" + win.part + "/" + win.ver
                                                   + "/" + encodeURIComponent(win.thumb) : ""
                readonly property real ox: (width - paintedWidth) / 2
                readonly property real oy: (height - paintedHeight) / 2
                function toScreen(p) { return Qt.point(ox + p[0] * paintedWidth, oy + p[1] * paintedHeight) }
                function toFrac(x, y) {
                    return [Math.max(0, Math.min(1, (x - ox) / Math.max(1, paintedWidth))),
                            Math.max(0, Math.min(1, (y - oy) / Math.max(1, paintedHeight)))]
                }
            }
            // the area the fill takes (edge to line), the line, its points, and the splat mask's strip in red
            Canvas {
                id: overlay
                objectName: "efLineOverlay"
                anchors.fill: parent
                readonly property var pts: win.sorted(win.points)
                onPtsChanged: requestPaint()
                onWidthChanged: requestPaint()
                onHeightChanged: requestPaint()
                Connections {
                    target: pic
                    function onPaintedWidthChanged() { overlay.requestPaint() }
                    function onStatusChanged() { overlay.requestPaint() }
                }
                Connections {
                    target: win
                    function onEdgeChanged() { overlay.requestPaint() }
                    function onStripFracChanged() { overlay.requestPaint() }
                }
                onPaint: {
                    const c = getContext("2d")
                    c.reset()
                    if (pic.status !== Image.Ready) return
                    const top = pic.oy, bottom = pic.oy + pic.paintedHeight
                    const side = win.edge === "left" ? pic.ox : pic.ox + pic.paintedWidth
                    if (win.stripFrac > 0) {                 // the splat mask's strip, for reference
                        const sx = win.stripEdge === "left" ? pic.ox + win.stripFrac * pic.paintedWidth
                                                            : pic.ox + (1 - win.stripFrac) * pic.paintedWidth
                        c.strokeStyle = Theme.danger
                        c.globalAlpha = 0.7
                        c.lineWidth = 1
                        c.setLineDash([6, 4])
                        c.beginPath(); c.moveTo(sx, top); c.lineTo(sx, bottom); c.stroke()
                        c.setLineDash([])
                    }
                    if (pts.length < 1) return
                    const s = pts.map(p => pic.toScreen(p))
                    if (pts.length >= 1) {
                        // held level above the first point and below the last, as the fill takes it
                        // (one point alone: a straight line down the whole frame)
                        c.globalAlpha = 0.28
                        c.fillStyle = Theme.accent
                        c.beginPath()
                        c.moveTo(side, top); c.lineTo(s[0].x, top)
                        for (let i = 0; i < s.length; i++) c.lineTo(s[i].x, s[i].y)
                        c.lineTo(s[s.length - 1].x, bottom); c.lineTo(side, bottom)
                        c.closePath(); c.fill()
                        c.globalAlpha = 1
                        c.strokeStyle = "#39e07a"
                        c.lineWidth = 2
                        c.beginPath()
                        c.moveTo(s[0].x, top)
                        for (let i = 0; i < s.length; i++) c.lineTo(s[i].x, s[i].y)
                        c.lineTo(s[s.length - 1].x, bottom)
                        c.stroke()
                    }
                    c.globalAlpha = 1
                    for (let i = 0; i < s.length; i++) {
                        c.fillStyle = "#ffdc28"
                        c.beginPath(); c.arc(s[i].x, s[i].y, 5, 0, 2 * Math.PI); c.fill()
                    }
                }
            }
            MouseArea {
                objectName: "efLineMouse"
                anchors.fill: parent
                acceptedButtons: Qt.LeftButton | Qt.RightButton
                cursorShape: Qt.CrossCursor
                enabled: pic.status === Image.Ready
                function hit(x, y) {
                    let best = -1, bd = 12
                    for (let i = 0; i < win.points.length; i++) {
                        const p = pic.toScreen(win.points[i])
                        const d = Math.hypot(p.x - x, p.y - y)
                        if (d < bd) { bd = d; best = i }
                    }
                    return best
                }
                onPressed: (m) => {
                    const i = hit(m.x, m.y)
                    if (m.button === Qt.RightButton) {
                        if (i >= 0) win.points = win.points.filter((_p, k) => k !== i)
                        return
                    }
                    if (i >= 0) { win.dragging = i; return }
                    win.points = win.points.concat([pic.toFrac(m.x, m.y)])
                    win.dragging = win.points.length - 1
                }
                onPositionChanged: (m) => {
                    if (win.dragging < 0) return
                    const ps = win.points.slice()
                    ps[win.dragging] = pic.toFrac(m.x, m.y)
                    win.points = ps
                }
                onReleased: win.dragging = -1
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Note { text: Tr.t("Frame " + win.frame + " / " + Math.max(0, win.frames - 1)); Layout.preferredWidth: 120 }
            Slider {
                objectName: "efLineFrame"
                Layout.fillWidth: true
                from: 0; to: Math.max(0, win.frames - 1); stepSize: 1
                value: win.frame
                enabled: win.frames > 1
                onMoved: win.frame = Math.round(value)
            }
        }

        Note {
            Layout.fillWidth: true
            opacity: 0.8
            text: Tr.t("Click to put a point (one point alone is a straight line down the whole frame; more bend it), "
                  + "drag a point to move it, right-click a point to take it away. The " + win.eye
                  + " eye's " + win.edge + " edge is filled out to the green line on every frame (held level above "
                  + "the top point and below the bottom one), in place of the splat mask's strip (dashed red), and "
                  + "fades into the picture past it. Black Bar and Zoom cover out to the line's widest point.")
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Note { text: Tr.t("Fill from:"); Layout.preferredWidth: 70 }
            AccentButton {
                objectName: "efLineEdgeLeft"
                text: "Left Edge"
                kind: win.edge === "left" ? "filled" : "outline"
                onClicked: win.edge = "left"
            }
            AccentButton {
                objectName: "efLineEdgeRight"
                text: "Right Edge"
                kind: win.edge === "right" ? "filled" : "outline"
                onClicked: win.edge = "right"
            }
            Note {
                objectName: "efLineCutPx"
                text: Tr.t(win.eyeWidth <= 0 ? ""
                      : (win.cut.length === 0 ? "Cut: no line yet"
                         : win.cut[0] === win.cut[1] ? "Cut: " + win.cut[1] + " px"
                         : "Cut: " + win.cut[0] + "\u2013" + win.cut[1] + " px (widest " + win.cut[1] + ")")
                        + (win.stripPx > 0 ? "   \u00b7   splat strip " + win.stripPx + " px" : "")
                        + "   of " + win.eyeWidth)
                visible: text !== ""
                HoverTip { tip: "How far in from the " + win.edge + " edge the line reaches, in the eye's pixels. "
                                + "Black Bar and Zoom cover out to the widest." }
            }
            AccentButton {
                objectName: "efLineClear"
                text: "Clear Points"
                kind: "ghost"
                enabled: win.points.length > 0
                onClicked: win.points = []
            }
            Item { Layout.fillWidth: true }
            AccentButton {
                objectName: "efLineRemove"
                text: "Remove Line"
                kind: "danger"
                visible: win.had
                enabled: win.ef && !win.ef.busy
                onClicked: { win.ef.clearLine(win.name); win.close() }
                HoverTip { tip: "Forgets this clip's line: it is filled to its splat mask's strip again." }
            }
            AccentButton {
                text: "Cancel"
                kind: "outline"
                onClicked: win.close()
            }
            AccentButton {
                objectName: "efLineSave"
                text: "Save Line"
                enabled: win.points.length >= 1 && win.ef && !win.ef.busy
                onClicked: { win.ef.setLine(win.name, win.eye, win.edge, win.sorted(win.points)); win.close() }
            }
        }
    }
}
