import QtQuick
import QtQuick.Window
import QtQuick.Layouts
import QtQuick.Shapes
import Studio

// v1's collapsible section (splatting_gui._add_section_toggle): the heading
// carries a checkbox in its corner, and unticked the body folds away,
// leaving just the heading bar. `open` is the checkbox; bind it to the
// setting that remembers it, and use `toggled` for what the tick does
// (v1's Special FX cards reset their effect when unticked).
Rectangle {
    id: sec
    property string title
    property bool open: true
    property bool centred: false           // v1 centres the Special FX card titles
    // A wide "V" in the corner instead of the checkbox, pointing down while
    // folded and up while open; the whole heading toggles it (Merging's
    // Shadow fold, user 2026-09-26).
    property bool chevron: false
    property string help: ""
    default property alias content: body.data
    signal toggled(bool on)

    Layout.fillWidth: true
    property real reveal: open ? 1 : 0
    Behavior on reveal { NumberAnimation { duration: Theme.dur(320); easing.type: Easing.InOutCubic } }
    implicitHeight: header.height + 2 * Theme.sectionPad - 4
                    + (divider.height + 6 + body.implicitHeight + 2) * reveal

    radius: 12
    // under Liquid Glass the section is the glass (below), with its own rim for an outline
    // ...and see-through in the headset's controls, as Section
    readonly property bool seeThrough: !!sec.Window.window && sec.Window.window.seeThrough === true
    color: secGlass.visible ? "transparent" : seeThrough ? Theme.alpha(Theme.panel, 0.42) : Theme.panel
    border.width: secGlass.visible ? 0 : Theme.outlineWidth
    border.color: Theme.outline
    Behavior on border.color { ColorAnimation { duration: Theme.dur(200) } }
    // clipped only while it folds (2026-12-03): open or shut, the floating card's shadow shows round it
    clip: reveal > 0.001 && reveal < 0.999

    // the ink this section's spot asks for under Liquid Glass (Theme.inkAt, as Section's; user, 2026-12-10: "splat settings not seeing darker colors too. check all section glass panes" -- with no
    // localInk of its own its text took the theme's dark ink over a dark backdrop
    readonly property string localInk: secGlass.visible && !secGlass.viaWindow
        ? Theme.inkAt(secGlass.origin.x, secGlass.origin.y, sec.width, sec.height, secGlass.tint, secGlass.tintAmount, secGlass.target) : ""
    LiquidGlass {                                               // none inside a popup
        id: secGlass; z: -1; radius: sec.radius
        margin: Theme.liquidLook.cardShadow !== undefined ? 16 : 0
        shadowSet: Theme.liquidLook.cardShadow !== undefined ? Theme.liquidLook.cardShadow : -1
        pressed: pull.active
    }
    // grab the glass and it gives a little, then springs back (GlassPull)
    GlassPull { id: pull; glass: secGlass }
    transform: Translate { x: pull.pullX; y: pull.pullY }

    Item {
        id: header
        x: Theme.sectionInset
        y: Theme.sectionPad - 2
        width: parent.width - 2 * Theme.sectionInset
        height: 26
        Text {
            objectName: "sectionTitle"
            anchors.verticalCenter: parent.verticalCenter
            // centred, left, or (Liquid Glass) to the right, clear of the fold box / chevron there
            x: sec.centred ? (parent.width - width) / 2 - 12
             : Theme.sectionTitleRight ? parent.width - width - Theme.sectionTitleInset
                                         - (box.visible ? box.width : vee.width + vee.anchors.rightMargin) - 10
             : Theme.sectionTitleInset
            text: Tr.t(Theme.headingText(sec.title))
            color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.sectionTitleFont
            font.pixelSize: Theme.sectionTitleSize
            font.weight: Theme.sectionTitleWeight
            font.letterSpacing: Theme.sectionTitleSpacing
            font.variableAxes: Theme.sectionTitleAxes
            font.capitalization: Theme.sectionTitleCaps ? Font.AllUppercase : Font.MixedCase
        }
        AnimCheck {
            id: box
            visible: !sec.chevron
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: ""
            checked: sec.open
            // A click breaks the binding; put it back so the box keeps
            // following `open` when something else changes it.
            onToggled: { sec.toggled(checked); checked = Qt.binding(() => sec.open) }
        }
        Shape {
            id: vee
            objectName: "foldChevron"
            visible: sec.chevron
            anchors.right: parent.right
            anchors.rightMargin: 4
            anchors.verticalCenter: parent.verticalCenter
            width: 18
            height: 9
            preferredRendererType: Shape.CurveRenderer
            rotation: sec.open ? 180 : 0
            Behavior on rotation { NumberAnimation { duration: Theme.dur(260); easing.type: Easing.InOutCubic } }
            ShapePath {
                strokeColor: headHover.hovered ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
                strokeWidth: 2.2
                fillColor: "transparent"
                capStyle: ShapePath.RoundCap
                joinStyle: ShapePath.RoundJoin
                startX: 1; startY: 1
                PathLine { x: 9; y: 8 }
                PathLine { x: 17; y: 1 }
            }
        }
        HoverHandler {
            id: headHover
            enabled: sec.chevron
            cursorShape: Qt.PointingHandCursor
        }
        TapHandler {
            enabled: sec.chevron
            onTapped: sec.toggled(!sec.open)
        }
        HoverTip { tip: sec.help }
    }
    Rectangle {
        id: divider
        x: Theme.sectionInset
        y: header.y + header.height + 4
        width: parent.width - 2 * Theme.sectionInset
        height: 1
        color: Theme.border
        opacity: sec.reveal
    }
    ColumnLayout {
        id: body
        x: Theme.sectionInset
        y: divider.y + divider.height + 6
        width: parent.width - 2 * Theme.sectionInset
        spacing: Theme.rowGap
        opacity: sec.reveal
        visible: sec.reveal > 0.001
    }
}
