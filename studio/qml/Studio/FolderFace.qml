import QtQuick
import QtQuick.Shapes
import QtQuick.Effects
import Studio

// A PathBox as a glass folder under Liquid Glass (user, 2026-12-07: "compact", after a "glass folders" picture,
// prototypes/folder_mock): two layers. The back sheet, with a tab rising on its right, is a frame of one of the
// folder's clips, sharp where it peeks out above the pocket; the pocket in front is frosted glass with a notch
// stepped into its top edge, the same frame blurred through it, a light line round its rim. Smoky in a dark look,
// milky in a light one. No clip (an empty folder, nothing chosen): the plain pocket over a plain sheet. Static:
// drawn once, again only when the frame, the size or the look changes.
Item {
    id: ff
    property string source: ""              // the frame (image://clipthumb/...), "" for none
    property bool milky: false
    property bool missing: false            // the folder isn't there: the frame dimmed
    property real r: 14                     // corner radius
    readonly property real tabH: 8          // the back sheet's tab rises this far above its shoulder
    readonly property real pT: 12           // the pocket's raised top-left
    readonly property real step: 5          // ...and how far its notch steps down
    readonly property real rise: 16         // the width of each S-shaped step
    readonly property real bodyTop: pT + step
    // a clip that can't be read comes back as clipthumb's 2x1 transparent blank, still "Ready": not a picture
    readonly property bool hasPic: source !== "" && pic.status === Image.Ready && pic.implicitWidth > 2

    function n(v) { return Math.round(v * 10) / 10 }
    function backPath(w, h) {
        const t = tabH, xa = w * 0.52, xb = xa + rise, k = rise * 0.55, rr = Math.min(r, (h - t) / 2)
        return "M 0 " + n(t + rr) + " A " + rr + " " + rr + " 0 0 1 " + rr + " " + t
             + " L " + n(xa) + " " + t + " C " + n(xa + k) + " " + t + " " + n(xb - k) + " 0 " + n(xb) + " 0"
             + " L " + n(w - rr) + " 0 A " + rr + " " + rr + " 0 0 1 " + w + " " + rr
             + " L " + w + " " + n(h - rr) + " A " + rr + " " + rr + " 0 0 1 " + n(w - rr) + " " + h
             + " L " + rr + " " + h + " A " + rr + " " + rr + " 0 0 1 0 " + n(h - rr) + " Z"
    }
    function pocketPath(w, h) {
        const xa = w * 0.40, xb = xa + rise, k = rise * 0.55, top = pT, low = pT + step
        const rr = Math.min(r, (h - low) / 2)
        return "M 0 " + n(top + rr) + " A " + rr + " " + rr + " 0 0 1 " + rr + " " + top
             + " L " + n(xa) + " " + top + " C " + n(xa + k) + " " + top + " " + n(xb - k) + " " + low + " " + n(xb) + " " + low
             + " L " + n(w - rr) + " " + low + " A " + rr + " " + rr + " 0 0 1 " + w + " " + n(low + rr)
             + " L " + w + " " + n(h - rr) + " A " + rr + " " + rr + " 0 0 1 " + n(w - rr) + " " + h
             + " L " + rr + " " + h + " A " + rr + " " + rr + " 0 0 1 0 " + n(h - rr) + " Z"
    }

    Image {
        id: pic
        anchors.fill: parent
        source: ff.source
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        visible: false
        smooth: true
    }

    // the soft shadow under the folder
    Rectangle { id: shadowSrc; x: 0; y: ff.tabH; width: ff.width; height: ff.height - ff.tabH; radius: ff.r; color: "black"; visible: false }
    MultiEffect {
        source: shadowSrc
        x: shadowSrc.x; y: shadowSrc.y; width: shadowSrc.width; height: shadowSrc.height
        shadowEnabled: true; shadowColor: "black"; shadowBlur: 0.8
        shadowOpacity: ff.milky ? 0.18 : 0.38; shadowVerticalOffset: 3
        autoPaddingEnabled: true
    }

    // ---- the back sheet: the frame, sharp, cut to the folder's back with its tab
    Item {
        id: backMask; anchors.fill: parent; visible: false; layer.enabled: true
        Shape {
            anchors.fill: parent; preferredRendererType: Shape.CurveRenderer
            ShapePath { fillColor: "white"; strokeColor: "transparent"; PathSvg { path: ff.backPath(ff.width, ff.height) } }
        }
    }
    Item {
        id: backContent; anchors.fill: parent; visible: false; layer.enabled: true
        // the plain sheet always UNDER the frame, never shown/hidden: a child of a hidden layer that turned visible
        // when its picture came in was never drawn into the layer -- every folder with a clip stayed black (2026-12-07)
        Rectangle { anchors.fill: parent; color: ff.milky ? "#d9dee5" : Qt.tint("#3a4450", Theme.alpha(Theme.accent, 0.35)) }
        Image { anchors.fill: parent; source: ff.source; fillMode: Image.PreserveAspectCrop; asynchronous: true }
        Rectangle { anchors.fill: parent; color: "black"; opacity: ff.missing ? 0.5 : 0.08 }
    }
    MultiEffect { anchors.fill: parent; source: backContent; maskEnabled: true; maskSource: backMask }
    Shape {
        anchors.fill: parent; preferredRendererType: Shape.CurveRenderer
        ShapePath { fillColor: "transparent"; strokeColor: ff.milky ? "#40ffffff" : "#30ffffff"; strokeWidth: 1
                    PathSvg { path: ff.backPath(ff.width, ff.height) } }
    }

    // ---- the pocket: the same frame blurred, frosted, cut with its notch
    Item {
        id: pocketMask; anchors.fill: parent; visible: false; layer.enabled: true
        Shape {
            anchors.fill: parent; preferredRendererType: Shape.CurveRenderer
            ShapePath { fillColor: "white"; strokeColor: "transparent"; PathSvg { path: ff.pocketPath(ff.width, ff.height) } }
        }
    }
    Item {
        id: pocketContent; anchors.fill: parent; visible: false; layer.enabled: true
        Rectangle { anchors.fill: parent; color: ff.milky ? "#e6eaef" : Qt.tint("#36404b", Theme.alpha(Theme.accent, 0.25)) }
        MultiEffect {                                          // always shown, over the plain pocket (see the sheet)
            anchors.fill: parent; source: pic
            blurEnabled: true; blur: 1.0; blurMax: 40; blurMultiplier: 0.6
            saturation: 0.45                                   // richer through the frost
            autoPaddingEnabled: false
        }
        // the frost: smoky or milky, a touch lighter toward the top edge where the light falls on it
        Rectangle { anchors.fill: parent; color: ff.milky ? "#f4f6f8" : "#0e1318"
                    opacity: ff.milky ? 0.58 : (ff.missing ? 0.65 : ff.hasPic ? 0.32 : 0.18) }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: ff.milky ? "#70ffffff" : "#2effffff" }
                GradientStop { position: 0.55; color: "#00ffffff" }
            }
        }
    }
    MultiEffect { anchors.fill: parent; source: pocketContent; maskEnabled: true; maskSource: pocketMask }
    Shape {
        anchors.fill: parent; preferredRendererType: Shape.CurveRenderer
        ShapePath { fillColor: "transparent"; strokeWidth: 1.2; strokeColor: ff.milky ? "#b0ffffff" : "#5cffffff"
                    PathSvg { path: ff.pocketPath(ff.width, ff.height) } }
    }
}
