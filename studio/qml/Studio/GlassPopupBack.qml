import QtQuick
import QtQuick.Effects
import Studio

// A popup's card as Liquid Glass (user, 2026-12-04: "add liquid glass to ... explorer style folder/file
// picker, encoding options, toast notifications, ... center screen popup error notifications, blur left
// mix splat dropdown"): clear glass at 95 % frost over the window as drawn, like Settings and the bell.
// Without Liquid Glass, or while a job runs (no window picture then), the old card: the theme's field
// colour, its border, film grain and shadow.
// The popup binds `shown` to its visible: counted in Theme.glassPopups while shown, which is what makes
// the window's picture (Main's pageSharp) that the glass bends.
Rectangle {
    id: bg
    property bool shown: false
    property real plainRadius: 14
    property real glassRadius: 24
    property string glassName: ""
    property string variant: "clear"
    property real frost: 0.95
    property real calm: -1                 // the page under it toned down by the neutral (0..1); -1 the look's own tint
    property real margin: 14
    property bool shadow: true
    property real shadowOffset: 10
    readonly property bool glassy: glass.visible

    property bool counted: false
    function count(on) {
        if (on === counted) return
        counted = on
        Theme.glassPopups = Math.max(0, Theme.glassPopups + (on ? 1 : -1))
    }
    onShownChanged: count(shown)
    Component.onCompleted: count(shown)
    Component.onDestruction: count(false)

    radius: glassy ? glassRadius : plainRadius
    color: glassy ? "transparent" : Theme.field
    border.width: glassy ? 0 : 1
    border.color: Theme.borderStrong
    PopupGrain { radius: bg.plainRadius; visible: !bg.glassy }   // the window's film grain
    LiquidGlass { id: glass; objectName: bg.glassName; z: -1; variant: bg.variant; useWindow: true
                  frostSet: bg.frost; radius: bg.radius; margin: bg.margin; hoverable: false; inkGuard: 0
                  tint: bg.calm >= 0 ? Theme.liquidNeutral : (look.white ? "#ffffff" : Theme.liquidNeutral)
                  tintAmount: bg.calm >= 0 ? bg.calm : look.tintAmount }
    layer.enabled: bg.shadow && !bg.glassy
    layer.effect: MultiEffect {
        shadowEnabled: true
        shadowColor: "#000000"
        shadowBlur: 1.0
        shadowOpacity: Theme.isDark ? 0.6 : 0.25
        shadowVerticalOffset: bg.shadowOffset
    }
}
