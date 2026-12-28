import QtQuick
import QtQuick.Effects
import Studio

// A tool window's own Liquid Glass backdrop (user, 2026-12-04: "add liquid glass to ... fill reach, text
// detect, grain preview"): Fill Reach, Detect Text and Grain Match are windows of their own, so the glass in
// them can't bend Main's backdrop (Theme.liquidBackdrop). This draws the same backdrop -- the gradient or the
// user's picture, the theme's ground over it -- filling the window, with its sharp and blurred copies.
// The window says `property Item glassBackdrop: <this>`; LiquidGlass and FrostBand in it find it there.
Item {
    id: bd
    objectName: "glassBackdrop"
    anchors.fill: parent
    z: -100
    visible: Theme.liquid
    readonly property bool picture: Shell.liquidTexture === "picture" && Shell.liquidImage !== ""
    readonly property alias sharp: sharpSrc
    readonly property alias soft: softSrc

    Item {
        id: art
        anchors.fill: parent
        ShaderEffect {
            anchors.fill: parent
            // the picture too, with the chosen texture over it (user, 2026-12-07), as Main's backdrop
            visible: !bd.picture || pic.status === Image.Ready
            property size size: Qt.size(width, height)
            property real mode: 8
            property real shift: 0
            property real scale: Shell.liquidTextureScale
            property color ground: Theme.p.bg
            property color accent: Theme.accent
            property color paper: "#ececec"
            readonly property var cols: Theme.liquidGradientColors(Shell.liquidGradient)
            property color c0: cols[0]
            property color c1: cols[1]
            property color c2: cols[2]
            property color c3: cols[3]
            property color c4: cols[4]
            property real effect: Theme.liquidGradientIndex(Shell.liquidGradient)
            property real dpr: Screen.devicePixelRatio
            property real bgKind: bd.picture ? 2 : Theme.liquidLeakIndex(Shell.liquidGradient) >= 0 ? 1 : 0
            property real leak: Math.max(0, Theme.liquidLeakIndex(Shell.liquidGradient))
            property real pattern: Theme.liquidPatternIndex(bd.picture ? "picture" : Shell.liquidGradient, Shell.liquidPattern)
            property real texLevel: Shell.liquidTextureLevel
            property var picture: pic
            property size picSize: pic.status === Image.Ready ? Qt.size(pic.implicitWidth, pic.implicitHeight) : Qt.size(0, 0)
            property real rimBand: 0             // the window's glass rim is Main's alone: an unset uniform isn't 0 (the X in the tiles, 2026-12-17)
            property real rimRadius: 0
            property real rimLight: 0
            fragmentShader: "shaders/liquid_backdrop.frag.qsb"
        }
        Image {
            id: pic
            anchors.fill: parent
            visible: false                                       // drawn by the shader above, with its texture
            source: bd.picture && Theme.liquid ? "file:///" + Shell.liquidImage.replace(/\\/g, "/") : ""
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            cache: false
        }
        Rectangle { anchors.fill: parent; color: Theme.ground }
    }
    ShaderEffectSource {
        id: sharpSrc
        sourceItem: Theme.liquid ? art : null
        hideSource: false
        visible: false
    }
    MultiEffect {
        id: blur
        anchors.fill: parent
        visible: Theme.liquid
        source: Theme.liquid ? sharpSrc : null
        blurEnabled: true
        blur: 1.0
        blurMax: 48
        autoPaddingEnabled: false
    }
    ShaderEffectSource {
        id: softSrc
        sourceItem: Theme.liquid ? blur : null
        hideSource: true
        visible: false
        textureSize: Qt.size(Math.max(1, bd.width / 2), Math.max(1, bd.height / 2))
    }
}
