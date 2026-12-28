import QtQuick
import Studio

// PopIn's way out: a quick fade, shrinking a little back toward the button.
Transition {
    ParallelAnimation {
        NumberAnimation { property: "opacity"; to: 0; duration: Theme.dur(130) }
        NumberAnimation { property: "scale"; to: 0.94; duration: Theme.dur(130); easing.type: Easing.InCubic }
    }
}
