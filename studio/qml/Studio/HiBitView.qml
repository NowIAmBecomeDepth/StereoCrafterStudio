import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window
import Studio

// The 10-bit preview (user, 2026-12-12: "make the preview read and show 10 bit like the render";
// studio/hibit_display.py): tells the 10-bit window where the preview's picture is. Nothing here
// draws. The page's own (8-bit) picture stays underneath, so whatever hides the 10-bit window --
// the card turning over, a frame with no 10-bit copy, a job running and the picture moving --
// shows the 8-bit picture in its place. Put it in the picture's clip area.
Item {
    id: root
    property string stage: ""
    property var pv: null
    property Item picture: null      // the picture item: its visible part is drawn at 10 bits
    property Item area: null         // the clip around it
    property bool frames: false      // the page shows a source the engine renders in float (its frames wanted)
    property bool wanted: false      // ...and the picture is face up, to be covered now
    property var extraHoles: []      // the page's own controls over the picture

    readonly property bool hasHub: typeof HiBit !== "undefined" && HiBit !== null
    // always on where the monitor path is there (user, 2026-12-14: the 10-bit box cut the row off in a window --
    // "remove the 10 bit checkbox and just leave it on"; an 8-bit source shows its own values, unchanged)
    readonly property bool enabled10: hasHub && HiBit.available
    readonly property bool wantFrames: enabled10 && frames && !!pv && pv.loaded
    readonly property bool on: wantFrames && wanted && !!picture && picture.visible && picture.width > 0 && !!area
                               && !!Window.window && Window.window.visibility !== Window.Minimized
                               && Window.window.visibility !== Window.Hidden

    onWantFramesChanged: {
        if (!hasHub) return
        HiBit.want(stage, wantFrames)
        // the frame on the page came without a 10-bit copy: render it again, with one
        if (wantFrames && !HiBit.hasFrame(stage) && !pv.loading) pv.refresh()
    }
    onOnChanged: update()
    Component.onCompleted: {
        if (!hasHub) return
        HiBit.calm = Theme.calm
        if (wantFrames) HiBit.want(stage, true)
    }
    Component.onDestruction: if (hasHub) { HiBit.want(stage, false); HiBit.releaseFrom(stage, Window.window) }
    Connections {
        target: Theme
        function onCalmChanged() { if (root.hasHub) HiBit.calm = Theme.calm }
    }

    // Polled, as GlassesFreeView: an ancestor moving sends this item no signal. A placement that has
    // not changed is a no-op in Python; nothing redraws unless the frame or the placement changed.
    Timer {
        interval: Theme.calm ? 500 : 100
        running: root.on
        repeat: true
        onTriggered: root.update()
    }

    function holes(x0, y0, x1, y1) {
        const out = []
        const add = (item, h) => {
            if (!item || !item.visible || item.opacity < 0.01 || item.width <= 0) return
            const r = item.mapToItem(null, 0, 0, item.width, h === undefined ? item.height : h)
            if (r.x < x1 && r.y < y1 && r.x + r.width > x0 && r.y + r.height > y0) out.push(r)
        }
        const ov = root.Overlay.overlay
        if (ov) for (let i = 0; i < ov.children.length; ++i) add(ov.children[i])
        for (let i = 0; i < root.extraHoles.length; ++i) add(root.extraHoles[i])
        const th = Theme.toastHost
        if (th && th.stackHeight > 0 && th.Window.window === root.Window.window) add(th, th.stackHeight)
        return out
    }

    function update() {
        if (!hasHub) return
        if (!on) { HiBit.releaseFrom(stage, Window.window); return }
        const a = area.mapToItem(null, 0, 0, area.width, area.height)
        const p = picture.mapToItem(null, 0, 0, picture.width, picture.height)
        const x0 = Math.max(a.x, p.x), y0 = Math.max(a.y, p.y)
        const x1 = Math.min(a.x + a.width, p.x + p.width), y1 = Math.min(a.y + a.height, p.y + p.height)
        if (x1 - x0 < 8 || y1 - y0 < 8) { HiBit.releaseFrom(stage, Window.window); return }
        HiBit.place(stage, Window.window, Qt.rect(x0, y0, x1 - x0, y1 - y0),
                    [(x0 - p.x) / p.width, (y0 - p.y) / p.height, (x1 - p.x) / p.width, (y1 - p.y) / p.height],
                    holes(x0, y0, x1, y1))
    }
}
