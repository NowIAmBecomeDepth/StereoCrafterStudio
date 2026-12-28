import QtQuick
import Studio

// A plain TextField's background (the Depth Map Editor's, Scene Cut's, the key shaper's): under Liquid Glass the
// same frosted field glass as TextBox (user, 2026-12-04: "add liquid glass to ... DME preview and text boxes")
Rectangle {
    id: fb
    property bool focused: false
    radius: 6
    color: fieldGlass.visible ? "transparent" : Theme.field
    border.width: 1
    border.color: focused ? Theme.accent : Theme.border
    LiquidGlass { id: fieldGlass; objectName: "fieldBackGlass"; z: -1; variant: "field"; radius: fb.radius; hoverable: false }
}
