import QtQuick
import QtQuick.Controls.Basic
import Studio

// A switch in liquid glass (user, 2026-12-11: "make them liquid glass"; after liquidglass.onemorethink.dev): the
// track a sunk, frosted glass capsule that fills with the accent when on; the knob a bead of clear glass with a
// light haze, magnifying the track under it, that swells while held. Off Liquid Glass: Studio's own Toggle look.
AbstractButton {
    id: control
    checkable: true
    hoverEnabled: true
    implicitWidth: 52
    implicitHeight: 30
    readonly property bool glassy: Theme.liquid

    contentItem: Item {
        Item {
            id: track
            width: 52; height: 30
            anchors.verticalCenter: parent.verticalCenter
            LiquidGlass {
                id: trackGlass
                visible: control.glassy
                variant: "field"
                radius: 15
                capsule: true
                hoverable: false
            }
            // a hairline round the sunk track, so an off switch never vanishes on a plain backdrop
            Rectangle {
                visible: control.glassy
                anchors.fill: parent
                radius: 15
                color: "transparent"
                border.width: 1
                border.color: Qt.rgba(1, 1, 1, 0.16)
            }
            Rectangle {
                anchors.fill: parent
                radius: 15
                color: control.glassy ? Theme.accent : (control.checked ? Theme.accent : Theme.trough)
                opacity: control.glassy ? (control.checked ? 0.78 : 0) : 1
                border.width: control.glassy ? 0 : 1
                border.color: control.checked ? Theme.accent : Theme.borderStrong
                Behavior on opacity { NumberAnimation { duration: Theme.dur(220) } }
            }
        }
        ShaderEffectSource {
            id: trackSrc
            sourceItem: control.glassy ? track : null
            hideSource: false
            visible: false
        }
        Item {
            id: knob
            readonly property real stretch: control.pressed ? 8 : 0
            width: 32 + stretch
            height: 24
            y: track.y + 3
            x: track.x + (control.checked ? track.width - width - 3 : 3)
            Behavior on x { enabled: !Theme.calm; SpringAnimation { spring: 4.5; damping: 0.32; epsilon: 0.05 } }
            Behavior on width { NumberAnimation { duration: Theme.dur(160); easing.type: Easing.OutCubic } }
            scale: control.glassy && control.pressed ? 1.3 : 1
            Behavior on scale { NumberAnimation { duration: Theme.dur(control.pressed ? 160 : 260); easing.type: Easing.OutBack; easing.overshoot: 1.6 } }
            LiquidGlass {
                visible: control.glassy
                objectName: "glassSwitchKnob"
                bendScale: 1
                variant: "clear"
                capsule: true
                radius: 12
                margin: 5
                hoverable: false
                inkGuard: 0
                pressed: control.pressed
                magnify: 0.3
                veilSet: control.pressed ? 0 : 0.32        // a white bead at rest, clear while held
                sheenSet: 0.9
                overlaySource: control.glassy ? trackSrc : null
                overlayItem: control.glassy ? track : null
            }
            Rectangle {
                visible: !control.glassy
                anchors.fill: parent
                radius: height / 2
                color: control.checked && Theme.accentLight ? Theme.accentFg : Theme.knob
            }
        }
    }
    background: null
}
