import QtQuick
import QtQuick.Shapes
import Studio

// The accent's colour wheel (user, 2026-12-04: "change them to just selecting the accent color the user wants with
// a color wheel"): hue round the ring, saturation from the white centre out; `value` (brightness) is the owner's
// slider. Dragging sets `color` as it goes (picked(c)); its marker sits where the colour is.
Item {
    id: wheel
    objectName: "accentWheel"
    property color color: Theme.accent
    property real value: 1.0
    signal picked(color c)
    implicitWidth: 180
    implicitHeight: 180
    readonly property real r: Math.min(width, height) / 2
    // the colour's place on the wheel
    readonly property real hue: Math.max(0, color.hsvHue)
    readonly property real sat: color.hsvSaturation

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        // the hues, red at the top and clockwise (a conical gradient's stops run anticlockwise)
        ShapePath {
            strokeColor: "transparent"
            fillGradient: ConicalGradient {
                centerX: wheel.r; centerY: wheel.r
                angle: 90
                GradientStop { position: 0.0;   color: "#ff0000" }
                GradientStop { position: 0.167; color: "#ff00ff" }
                GradientStop { position: 0.333; color: "#0000ff" }
                GradientStop { position: 0.5;   color: "#00ffff" }
                GradientStop { position: 0.667; color: "#00ff00" }
                GradientStop { position: 0.833; color: "#ffff00" }
                GradientStop { position: 1.0;   color: "#ff0000" }
            }
            PathAngleArc { centerX: wheel.r; centerY: wheel.r; radiusX: wheel.r; radiusY: wheel.r; startAngle: 0; sweepAngle: 360 }
        }
        // white at the centre: no saturation
        ShapePath {
            strokeColor: "transparent"
            fillGradient: RadialGradient {
                centerX: wheel.r; centerY: wheel.r; centerRadius: wheel.r
                focalX: wheel.r; focalY: wheel.r
                GradientStop { position: 0.0; color: "#ffffffff" }
                GradientStop { position: 1.0; color: "#00ffffff" }
            }
            PathAngleArc { centerX: wheel.r; centerY: wheel.r; radiusX: wheel.r; radiusY: wheel.r; startAngle: 0; sweepAngle: 360 }
        }
        // the brightness: black over it as the value drops
        ShapePath {
            strokeColor: Theme.alpha(Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.25)
            strokeWidth: 1
            fillColor: Qt.rgba(0, 0, 0, 1 - wheel.value)
            PathAngleArc { centerX: wheel.r; centerY: wheel.r; radiusX: wheel.r - 0.5; radiusY: wheel.r - 0.5; startAngle: 0; sweepAngle: 360 }
        }
    }
    // the marker
    Rectangle {
        objectName: "accentWheelMarker"
        // hue 0 at the top, going clockwise as the gradient's stops do
        readonly property real a: (-90 + wheel.hue * 360) * Math.PI / 180
        x: wheel.r + wheel.sat * (wheel.r - 2) * Math.cos(a) - width / 2
        y: wheel.r + wheel.sat * (wheel.r - 2) * Math.sin(a) - height / 2
        width: area.pressed ? 22 : 16; height: width; radius: width / 2
        color: wheel.color
        border.width: 2.5
        border.color: "white"
        Behavior on width { NumberAnimation { duration: Theme.dur(120) } }
        Rectangle { anchors.fill: parent; anchors.margins: -1; radius: width / 2; color: "transparent"; border.width: 1; border.color: "#60000000" }
    }
    MouseArea {
        id: area
        anchors.fill: parent
        cursorShape: Qt.CrossCursor
        function pick(m) {
            const dx = m.x - wheel.r, dy = m.y - wheel.r
            const s = Math.min(1, Math.hypot(dx, dy) / wheel.r)
            let h = (Math.atan2(dy, dx) * 180 / Math.PI + 90) / 360    // clockwise from the top
            h = ((h % 1) + 1) % 1
            wheel.picked(Qt.hsva(h, s, wheel.value, 1))
        }
        onPressed: (m) => pick(m)
        onPositionChanged: (m) => { if (pressed) pick(m) }
    }
}
