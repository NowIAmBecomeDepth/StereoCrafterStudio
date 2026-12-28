import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects
import Studio

// The workhorse button. Four things move:
//   * scale      -- springs up on hover, squashes on press, overshoots back
//   * glow       -- a coloured drop shadow that blooms on hover (filled kinds)
//   * ripple     -- expands from the exact press point, masked to the corners
//   * colour     -- fills and outlines cross-fade instead of snapping
AbstractButton {
    id: control
    property string kind: "filled"      // filled | tonal | outline | ghost | danger
    property string iconGlyph: ""
    // the icon after the text ("Next" + a chevron) instead of before it
    property bool iconAfter: false
    // the icon alone: `text` still names it (its tip, the checks), but isn't drawn (the compact pages, 2026-12-21)
    property bool iconOnly: false
    // drawn instead of `text`, which still names the button (ImportButton)
    property string label: text
    property color iconTint: "transparent"      // the icon's own colour; unset = the label's
    // capitals in every look, the Apple one too (Stereo Projection's tools, user 2026-12-03)
    property bool caps: false
    // Under Liquid Glass an outline / tonal / ghost button takes the accent lifted toward the text's colour:
    // the glass under it is kept dark under light text (or light under dark), and a mid accent -- Warm
    // Carbon's amber on blue glass -- had no contrast with it (user, 2026-12-03)
    property color tint: kind === "danger" ? Theme.danger
                       : Theme.liquid && !solid ? Theme.mix(Theme.accent, Theme.fgIn(typeof parent !== "undefined" ? parent : null), 0.7) : Theme.accent
    readonly property bool solid: kind === "filled" || kind === "danger"

    implicitHeight: 30
    implicitWidth: iconOnly ? 36 : Math.max(80, content.implicitWidth + 30)
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    // v1 app_fonts: buttons are Cal Sans, caps, 13, never bold (one heavy weight).
    font.family: Theme.buttonFont
    font.pixelSize: Theme.buttonSize
    font.letterSpacing: glassCaps ? 0.8 : 0
    font.weight: glassCaps ? Font.DemiBold : Font.Normal      // bolder there too (user, 2026-12-13)
    opacity: enabled ? 1 : Theme.dim(0.4)

    readonly property bool glass: Theme.glassAccent && kind === "filled"
    // Liquid Glass (user, 2026-11-29): a filled / danger button is a slab of refractive glass in its colour
    readonly property bool liquid: Theme.liquid && solid && !glass
    // ...and only where its glass is drawn: not inside a popup (Settings' buttons), where it keeps its fill
    readonly property bool liquidOn: liquid && btnGlass.visible
    // an outline / tonal / ghost button on a glass capsule of its own under Liquid Glass (user, 2026-12-05: "make the
    // hide folders/chapter dropdown glass"): the raised frosted glass of the fields in a sunk section, no outline
    // ...and every tonal one (user, 2026-12-14: an armed "Stopping After Clip" turned flat), its glass tinted with the accent
    readonly property bool tonalFace: kind === "tonal"
    property bool glassFace: kind === "outline" || tonalFace   // every outline button (user, 2026-12-05: "replace these simple
                                                  // outline buttons with glass like we did hide/change folders")
    // in a glass popup (the folder browser): its glass bends the window's picture, as the tooltips' (2026-12-05)
    property bool windowGlass: false
    readonly property bool faceOn: Theme.liquid && glassFace && !solid && faceGlass.visible
    // on either glass, capitals a little spaced (user, 2026-12-13: kept from the ice-cube try, prototypes/ice_buttons,
    // when the capsules came back -- "keep the caps lock")
    readonly property bool glassCaps: liquidOn || faceOn
    // ...its text white or near-black by what lies under it, its glass tinted darker under white text (user,
    // 2026-12-05: "the import hide and chapter dropdown to be darker with white text on this color"); not in a
    // popup (its glass maps onto the window's picture there, not the backdrop)
    readonly property string localInk: faceInk
    readonly property string faceInk: faceOn && !windowGlass && !faceGlass.viaWindow
        ? Theme.inkAt(faceGlass.origin.x, faceGlass.origin.y, width, height, tonalFace ? Theme.accent : "#000000", tonalFace ? 0.32 : 0, faceGlass.target) : ""
    // an owner's own label colour (the Stereo Projection buttons' white, user 2026-12-05); its glass guards it
    property color labelSet: "transparent"
    readonly property color labelColor: {
        if (labelSet.a > 0) return labelSet
        if (faceInk !== "") return faceInk
        if (glass) return "#ffffff"
        if (kind === "filled") return Theme.accentFg
        if (kind === "danger") return "#ffffff"
        if (kind === "ghost") return Theme.fgIn(typeof parent !== "undefined" ? parent : null)
        return Theme.liquid ? control.tint : Theme.accentInk
    }

    // on glass a press lifts it (the stage key's lift, below) instead of squashing it
    scale: pressed && !(liquidOn || faceOn) ? 0.94 : (hovered || pressed ? 1.03 : 1.0)
    // held: 0 -> 1 quickly, as the stage key's (StageTabBar); 0 at once under Theme.calm
    property real lift: (pressed || pull.active) && !Theme.calm ? 1 : 0
    Behavior on lift { NumberAnimation { duration: Theme.dur(120); easing.type: Easing.OutCubic } }
    // a glass button gives a little under a drag too, then springs back (GlassPull, user 2026-12-07): the drag
    // takes the press over, so a pulled button isn't clicked
    GlassPull { id: pull; reach: 8; glass: btnGlass.visible ? btnGlass : faceGlass.visible ? faceGlass : null }
    transform: Translate { x: pull.pullX; y: pull.pullY }
    Behavior on scale { enabled: !Theme.calm; SpringAnimation { spring: 5; damping: 0.26; epsilon: 0.0005 } }

    background: Item {
        implicitHeight: 30

        Rectangle {
            id: bg
            anchors.fill: parent
            // on glass the capsule's own corners, so a focus ring or highlight drawn here lines up with the glass
            // (user, 2026-12-05: "highlight shape doesnt align when clicked" -- 10 px corners round a capsule)
            radius: control.faceOn || control.liquidOn ? height / 2 : 10
            color: {
                if (control.glass || control.liquidOn || control.faceOn) return "transparent"
                if (control.solid) return control.tint
                if (control.kind === "tonal") return Theme.alpha(control.tint, control.hovered ? 0.26 : 0.16)
                return control.hovered ? Theme.alpha(control.tint, 0.10) : "transparent"
            }
            border.width: control.faceOn ? (control.visualFocus ? 2 : 0)
                          : control.kind === "outline" ? 1.5 : (control.visualFocus ? 2 : 0)
            border.color: control.visualFocus ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : (control.hovered ? control.tint : Theme.alpha(control.tint, 0.55))
            Behavior on color { ColorAnimation { duration: Theme.dur(180) } }
            Behavior on border.color { ColorAnimation { duration: Theme.dur(180) } }

            GlassFill { visible: control.glass; radius: parent.radius; tint: control.tint; strength: control.pressed ? 0.6 : 0.46 }
            LiquidGlass {
                id: btnGlass
                active: control.liquid
                useWindow: control.windowGlass
                variant: "accent"
                radius: height / 2                                         // a capsule (Apple's)
                margin: 10
                tint: control.tint
                ink: control.labelColor
                // flat as the stage key at rest -- no dome, no lens, no sheen, its thin rim -- and held it lifts as
                // the key does: the rim 3x wider, a lens curve, the colour fringes up (user, 2026-12-14: "too round,
                // lets give them a flatter glass look like the stage and sub stage tabs ... a click makes them appear
                // to lift up and be more round"; StageTabBar's pill)
                magnify: 0
                sheenSet: 0
                refraction: look.refraction * Theme.liquidBend * (1 - 0.3 * control.lift)
                bevel: look.bevel + 24 * control.lift
                curve: 0.45 * control.lift * Theme.liquidBend
                dispersion: look.dispersion + 0.3 * control.lift
            }
            LiquidGlass {
                id: faceGlass
                objectName: "buttonFaceGlass"
                useWindow: control.windowGlass
                inkGuard: control.faceInk !== "" ? 0 : 1
                tint: control.tonalFace ? Theme.accent
                      : control.faceInk === "#f4f4f4" ? "#000000" : control.faceInk === "#141414" ? "#ffffff" : Theme.liquidNeutral
                tintAmount: control.tonalFace ? 0.32 : control.faceInk !== "" ? 0.24 : look.tintAmount
                active: Theme.liquid && control.glassFace && !control.solid
                variant: "fieldRaised"
                capsule: true
                margin: 8
                ink: control.labelColor
                // flat as the stage key at rest -- no dome, no lens, no sheen, its thin rim -- and held it lifts as
                // the key does: the rim 3x wider, a lens curve, the colour fringes up (user, 2026-12-14: "too round,
                // lets give them a flatter glass look like the stage and sub stage tabs ... a click makes them appear
                // to lift up and be more round"; StageTabBar's pill)
                magnify: 0
                sheenSet: 0
                refraction: look.refraction * Theme.liquidBend * (1 - 0.3 * control.lift)
                bevel: look.bevel + 24 * control.lift
                curve: 0.45 * control.lift * Theme.liquidBend
                dispersion: look.dispersion + 0.3 * control.lift
            }

            // Brighten solid buttons on hover, without recomputing the tint (the glass lights itself).
            Rectangle {
                anchors.fill: parent
                radius: parent.radius
                color: "#ffffff"
                opacity: control.solid && !control.liquidOn && control.hovered && !control.pressed ? 0.13 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.dur(160) } }
            }

            // never switched while the button lives (a popup's is known when it is placed): the headset's controls lend a
            // button to a window without glass, and this layer coming and going between two windows left its effect
            // with the other window's texture -- the face gone, back on the page (user, 2026-12-28)
            layer.enabled: control.solid && (!control.liquid || btnGlass.inPopup)
            layer.effect: MultiEffect {
                shadowEnabled: true
                shadowColor: control.tint
                shadowBlur: control.hovered ? 1.0 : 0.45
                shadowOpacity: control.hovered ? 0.85 : 0.35
                shadowVerticalOffset: control.hovered ? 5 : 2
                shadowScale: control.hovered ? 1.02 : 0.98
                Behavior on shadowBlur { NumberAnimation { duration: Theme.dur(260); easing.type: Easing.OutCubic } }
                Behavior on shadowOpacity { NumberAnimation { duration: Theme.dur(260) } }
                Behavior on shadowVerticalOffset { NumberAnimation { duration: Theme.dur(260); easing.type: Easing.OutCubic } }
                Behavior on shadowScale { NumberAnimation { duration: Theme.dur(260) } }
            }
        }

        // Ripple, clipped to the rounded corners by an alpha mask. Its two
        // offscreen layers and the mask effect exist only while it plays
        // (Studio audit 2026-09-28, PERF: ~140 buttons each kept them for good,
        // built at startup, for half a second of ripple after a press).
        Item {
            id: rippleLayer
            anchors.fill: parent
            visible: false
            layer.enabled: rippleAnim.running
            Rectangle {
                id: ripple
                property real cx: 0
                property real cy: 0
                x: cx - width / 2
                y: cy - height / 2
                width: 0
                height: width
                radius: width / 2
                color: control.solid ? "#ffffff" : control.tint
                opacity: 0
            }
        }
        Rectangle {
            id: rippleMask
            anchors.fill: parent
            radius: bg.radius
            visible: false
            layer.enabled: rippleAnim.running
        }
        Loader {
            anchors.fill: parent
            active: rippleAnim.running
            sourceComponent: MultiEffect {
                source: rippleLayer
                maskEnabled: true
                maskSource: rippleMask
                maskThresholdMin: 0.5
                maskSpreadAtMin: 1.0
            }
        }
    }

    ParallelAnimation {
        id: rippleAnim
        NumberAnimation {
            target: ripple; property: "width"; from: 0
            to: Math.hypot(control.width, control.height) * 2.1
            duration: Theme.dur(560); easing.type: Easing.OutCubic
        }
        NumberAnimation {
            target: ripple; property: "opacity"; from: 0.38; to: 0
            duration: Theme.dur(640); easing.type: Easing.InQuad
        }
    }
    onPressed: {
        ripple.cx = pressX
        ripple.cy = pressY
        rippleAnim.restart()
    }

    contentItem: Item {
        implicitWidth: content.implicitWidth
        implicitHeight: content.implicitHeight
        Row {
            id: content
            anchors.centerIn: parent
            spacing: 8
            layoutDirection: control.iconAfter ? Qt.RightToLeft : Qt.LeftToRight
            Icon {
                glyph: control.iconGlyph
                visible: glyph.length > 0
                size: 15
                color: control.iconTint.a > 0 ? control.iconTint : control.labelColor
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                visible: control.label.length > 0 && !control.iconOnly
                text: Tr.t(control.caps || control.glassCaps ? Theme.buttonText(control.label).toUpperCase() : Theme.buttonText(control.label))
                font: control.font
                color: control.labelColor
                anchors.verticalCenter: parent.verticalCenter
                Behavior on color { ColorAnimation { duration: Theme.dur(180) } }
            }
        }
    }
}
