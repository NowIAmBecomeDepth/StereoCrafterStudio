import QtQuick
import QtQuick.Controls.Basic
import Studio

// Checkbox: the box fills and bounces, and the tick is wiped in left-to-right
// the way a pen would draw it.
AbstractButton {
    id: control
    checkable: true
    hoverEnabled: true
    implicitWidth: 22 + (text.length ? label.implicitWidth + 10 : 0)
    implicitHeight: 24
    property bool still: false          // a change shows at once (a list's row given another clip)
    property color textColor: Theme.fgIn(typeof parent !== "undefined" ? parent : null)      // Theme.groundInk on the bare ground (Splatting's Multi-Map)

    contentItem: Item {
        Rectangle {
            id: box
            width: 20; height: 20; radius: 6
            anchors.verticalCenter: parent.verticalCenter
            // under Liquid Glass a small glass cube (user, 2026-12-04: "they should look kinda like glass
            // cubes"): a deep rim that bends what is behind it, clear when off, filled with the accent when on
            readonly property bool cube: cubeGlass.visible
            color: cube ? "transparent" : control.checked ? Theme.accent : (control.hovered ? Theme.hover : "transparent")
            border.width: cube || control.checked ? 0 : 1.5
            border.color: control.hovered ? Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
            Behavior on color { enabled: !control.still; ColorAnimation { duration: Theme.dur(160) } }
            // held under Liquid Glass, the cube swells a little (user, 2026-12-07, after liquidglass.onemorethink.dev:
            // their checkbox swells 1.18x on a tap); the toggle's own bounce (scale, below) still plays on release
            transform: Scale {
                origin.x: box.width / 2; origin.y: box.height / 2
                xScale: box.swell; yScale: box.swell
            }
            property real swell: Theme.liquid && control.pressed ? 1.18 : 1
            Behavior on swell { NumberAnimation { duration: Theme.dur(control.pressed ? 140 : 240); easing.type: Easing.OutBack; easing.overshoot: 1.6 } }
            LiquidGlass {
                id: cubeGlass
                objectName: "checkCubeGlass"
                z: -1
                variant: "clear"
                radius: 6
                bevel: 8
                magnify: 0.12 * Theme.liquidBend
                margin: 4
                inkGuard: 0
                veilSet: control.checked ? 0 : 0.1
                tint: Theme.accent
                tintAmount: control.checked ? 0.85 : 0
                Behavior on tintAmount { enabled: !control.still; NumberAnimation { duration: Theme.dur(160) } }
                pressed: control.pressed
            }

            Item {
                id: wipe
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                height: parent.height
                width: control.checked ? parent.width : 0
                clip: true
                Behavior on width { enabled: !control.still; NumberAnimation { duration: Theme.dur(control.checked ? 300 : 120); easing.type: Easing.OutCubic } }
                Icon {
                    x: 0
                    width: box.width; height: box.height
                    glyph: Theme.icon.check
                    size: 13
                    color: Theme.accentFg
                }
            }
        }
        Text {
            id: label
            x: 30
            anchors.verticalCenter: parent.verticalCenter
            text: Tr.t(control.text)
            color: control.textColor
            font.family: Theme.bodyFont
            font.pixelSize: 14
        }
    }
    background: null

    SequentialAnimation {
        id: bounce
        NumberAnimation { target: box; property: "scale"; to: 0.78; duration: Theme.dur(80) }
        NumberAnimation { target: box; property: "scale"; to: 1; duration: Theme.dur(420); easing.type: Easing.OutBack; easing.overshoot: 3 }
    }
    onToggled: bounce.restart()
}
