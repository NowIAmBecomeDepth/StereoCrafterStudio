import QtQuick
import QtQuick.Controls.Basic
import Studio

// Switch whose knob springs across and stretches while held, like iOS.
AbstractButton {
    id: control
    checkable: true
    hoverEnabled: true
    implicitWidth: track.width + (text.length ? label.implicitWidth + 12 : 0)
    implicitHeight: 28
    property string onGlyph: ""
    property string offGlyph: ""

    contentItem: Item {
        Rectangle {
            id: track
            width: 46; height: 26; radius: 13
            anchors.verticalCenter: parent.verticalCenter
            color: control.checked ? (Theme.glassAccent ? "transparent" : Theme.accent) : Theme.trough
            border.width: 1
            border.color: control.checked ? (Theme.glassAccent ? "transparent" : Theme.accent) : Theme.borderStrong
            GlassFill { visible: Theme.glassAccent && control.checked; radius: parent.radius; strength: 0.5 }
            Behavior on color { ColorAnimation { duration: Theme.dur(220) } }
            Behavior on border.color { ColorAnimation { duration: Theme.dur(220) } }
        }
        // Under Liquid Glass (user, 2026-12-03): the knob a drop of clear glass magnifying the track under it
        ShaderEffectSource {
            id: trackSrc
            sourceItem: Theme.liquid ? track : null
            hideSource: false
            visible: false
        }
        Rectangle {
                id: knob
                readonly property real stretch: control.pressed ? 6 : 0
                readonly property bool lens: knobGlass.visible
                width: 20 + stretch
                height: 20
                radius: 10
                y: track.y + 3
                x: track.x + (control.checked ? track.width - width - 3 : 3)
                // a light accent (white) under it: the dark ink, or the knob vanishes
                color: lens ? "transparent" : control.checked && Theme.accentLight ? Theme.accentFg : Theme.knob
                LiquidGlass {
                    id: knobGlass
                    objectName: "toggleKnobGlass"
                    bendScale: 1            // over the track's text: the Bend dial leaves it
                    z: -1
                    variant: "clear"
                    capsule: true
                    veilSet: 0          // clear glass while held (user, 2026-12-04: "not tinted")
                    inkGuard: 0
                    margin: 5
                    hoverable: false
                    pressed: control.pressed
                    magnify: 0.3
                    overlaySource: Theme.liquid ? trackSrc : null
                    overlayItem: Theme.liquid ? track : null
                }
                // a solid knob at rest; pressed, it clears to the lens as it slides across, then comes back
                Rectangle {
                    objectName: "toggleKnobFace"
                    visible: knob.lens
                    anchors.fill: parent
                    radius: height / 2
                    color: control.checked && Theme.accentLight ? Theme.accentFg : Theme.knob
                    opacity: control.pressed ? 0 : 1
                    Behavior on opacity { NumberAnimation { duration: Theme.dur(opacity < 0.5 ? 620 : 120); easing.type: Easing.InQuint } }
                }
                Behavior on x { enabled: !Theme.calm; SpringAnimation { spring: 4.5; damping: 0.32; epsilon: 0.05 } }
                Behavior on width { NumberAnimation { duration: Theme.dur(160); easing.type: Easing.OutCubic } }
                // held under Liquid Glass, the lens swells off the track (user, 2026-12-07, after
                // liquidglass.onemorethink.dev: their switch knob is a lens 1.55x its size while it moves; 1.4 here
                // keeps it in the row) and settles back on release
                scale: Theme.liquid && control.pressed ? 1.4 : 1
                Behavior on scale { NumberAnimation { duration: Theme.dur(control.pressed ? 160 : 260); easing.type: Easing.OutBack; easing.overshoot: 1.6 } }

                Icon {
                    anchors.centerIn: parent
                    glyph: control.checked ? control.onGlyph : control.offGlyph
                    visible: glyph.length > 0
                    size: 11
                    color: control.checked ? Theme.accent : Theme.trough
                    rotation: control.checked ? 0 : -180
                    Behavior on rotation { NumberAnimation { duration: Theme.dur(420); easing.type: Easing.OutBack } }
                }
        }
        Text {
            id: label
            x: track.width + 12
            anchors.verticalCenter: parent.verticalCenter
            text: Tr.t(control.text)
            color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.bodyFont
            font.pixelSize: 14
        }
    }
    background: null
}
