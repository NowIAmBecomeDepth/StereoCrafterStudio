import QtQuick
import Studio

// The drop-downs' wheel (user, 2026-12-12: "make the scroll wheel move the page faster on all the drop downs"):
// a notch moves the view `rows` rows (the default moved about one), gliding there; quick notches add up and the
// glide carries on to the sum. A touchpad's pixel deltas are followed as they come. Instant under Theme.calm.
// Put it inside the view: `FastWheel { view: theList }`.
WheelHandler {
    id: fw
    objectName: "fastWheel"
    property Flickable view: null
    property real rowHeight: 30          // the rows' height; the list's own delegates are about this
    property real rows: 4                // rows per notch
    property real wheelTarget: 0
    parent: view
    target: null
    enabled: !!view
    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
    function clampY(y) {
        const lo = view.originY
        return Math.max(lo, Math.min(Math.max(lo, lo + view.contentHeight - view.height), y))
    }
    property NumberAnimation glide: NumberAnimation {
        target: fw.view
        property: "contentY"
        duration: Theme.dur(180)
        easing.type: Easing.OutCubic
    }
    onWheel: (e) => {
        if (!view || view.contentHeight <= view.height) return
        e.accepted = true
        if (e.pixelDelta.y !== 0) {
            glide.stop()
            view.contentY = clampY(view.contentY - e.pixelDelta.y)
            return
        }
        const from = glide.running ? wheelTarget : view.contentY
        wheelTarget = clampY(from - e.angleDelta.y / 120 * rowHeight * rows)
        glide.stop()
        if (glide.duration <= 0) { view.contentY = wheelTarget; return }
        glide.from = view.contentY
        glide.to = wheelTarget
        glide.start()
    }
}
