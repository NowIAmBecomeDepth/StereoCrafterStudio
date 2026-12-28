import QtQuick
import Studio

// How a popup opens from the button that opened it (user, 2026-12-03: "popups spring open from their button"):
// it fades in and grows from fromScale with a small overshoot, out of the popup's transformOrigin -- set that to
// the side its button is on. One spring for every anchored popup, so they all open alike. Theme.dur: no motion
// while a stage is busy.
Transition {
    id: pop
    property real fromScale: 0.86
    property int ms: 320
    ParallelAnimation {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.dur(Math.round(pop.ms / 2)) }
        NumberAnimation { property: "scale"; from: pop.fromScale; to: 1; duration: Theme.dur(pop.ms)
                          easing.type: Easing.OutBack; easing.overshoot: 1.3 }
    }
}
