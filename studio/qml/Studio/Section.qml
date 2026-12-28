import QtQuick
import QtQuick.Window
import QtQuick.Layouts
import Studio

// A titled settings group: v1's _section, heading in Bahnschrift SemiBold
// caps. `shown` folds the whole group away (height and opacity together)
// instead of popping it out of the layout. `headerRight` takes items to sit
// on the heading line, the way v1 seats the chapter picker and import button.
Rectangle {
    id: sec
    property string title
    property bool shown: true
    property bool bodyShown: true
    default property alias content: body.data
    // Under Liquid Glass, sunk into the backdrop instead of floating, and the fields in it raised (user,
    // 2026-12-04: the input/output folder sections; Theme.liquidLookFor "well" / "fieldRaised")
    property bool sunk: false
    // One slim row (user, 2026-12-21, the Depth Map and Inpainting folders): the body where the title was, the header's
    // items at its right; folded, the title comes back in its place
    property bool slim: false
    property alias headerRight: headerRow.data
    property alias spacing: body.spacing

    Layout.fillWidth: true
    property real reveal: shown ? 1 : 0
    Behavior on reveal { NumberAnimation { duration: Theme.dur(380); easing.type: Easing.InOutCubic } }
    implicitHeight: (column.implicitHeight + 2 * Theme.sectionPad) * reveal
    opacity: reveal
    visible: reveal > 0.001
    clip: reveal < 1

    radius: 12
    // under Liquid Glass the section is the glass (below), with its own rim for an outline
    // ...and see-through in the headset's controls (StereoControlsWindow seeThrough): the pane under it shows
    readonly property bool seeThrough: !!sec.Window.window && sec.Window.window.seeThrough === true
    color: secGlass.visible ? "transparent" : seeThrough ? Theme.alpha(Theme.panel, 0.42) : Theme.panel
    border.width: secGlass.visible ? 0 : Theme.outlineWidth
    border.color: Theme.outline
    Behavior on border.color { ColorAnimation { duration: Theme.dur(200) } }

    // none inside a popup (a dialog's sections). Floating (user, 2026-12-03): a soft shadow under the card,
    // drawn in the glass's own margin -- static, it redraws only when the card moves
    // the ink this section's spot asks for under Liquid Glass (Theme.inkAt; "" elsewhere): its text follows it
    // through Theme.fgIn (user, 2026-12-05)
    readonly property string localInk: secGlass.visible && !secGlass.viaWindow
        ? Theme.inkAt(secGlass.origin.x, secGlass.origin.y, sec.width, sec.height, secGlass.tint, secGlass.tintAmount, secGlass.target) : ""
    LiquidGlass {
        id: secGlass; z: -1; radius: sec.radius
        ink: sec.localInk !== "" ? sec.localInk : Theme.fgIn(typeof parent !== "undefined" ? parent : null)   // its guard (the Text Guard dial) works toward this ink
        variant: sec.sunk ? "well" : "regular"
        // sunk: no floating card's shadow under it
        margin: !sec.sunk && Theme.liquidLook.cardShadow !== undefined ? 16 : 0
        shadowSet: !sec.sunk && Theme.liquidLook.cardShadow !== undefined ? Theme.liquidLook.cardShadow : -1
        pressed: pull.active
    }
    // grab the floating glass and it gives a little, then springs back (GlassPull; the sunk wells stay put)
    GlassPull { id: pull; glass: sec.sunk ? null : secGlass }
    transform: Translate { x: pull.pullX; y: pull.pullY }
    // how far it is pulled: what an owner lays over the section follows it (user, 2026-12-11: "make the info and
    // text move with the glass panels" -- the Progress foot's column, V2's VRAM dial)
    readonly property real pullX: pull.pullX
    readonly property real pullY: pull.pullY

    GridLayout {
        id: column
        columns: 2
        x: Theme.sectionInset
        y: Theme.sectionPad
        width: parent.width - 2 * Theme.sectionInset
        rowSpacing: 6
        columnSpacing: 10

        RowLayout {
            Layout.fillWidth: !sec.slim || !drawer.visible
            Layout.row: 0
            Layout.column: sec.slim ? 1 : 0
            Layout.columnSpan: sec.slim ? 1 : 2
            spacing: 8
            // Liquid Glass sets the title to the right (Theme.sectionTitleRight): the stretch goes before it, and
            // it sits just left of any header items
            Item { Layout.fillWidth: true; visible: Theme.sectionTitleRight && (!sec.slim || !drawer.visible) }
            Text {
                objectName: "sectionTitle"
                visible: !sec.slim || !drawer.visible
                text: Tr.t(Theme.headingText(sec.title))
                // a sunk section's title white or near-black by what lies under it (user, 2026-12-05), as its boxes
                color: sec.localInk !== "" ? sec.localInk : Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.sectionTitleFont
                font.pixelSize: Theme.sectionTitleSize
                font.weight: Theme.sectionTitleWeight
                font.letterSpacing: Theme.sectionTitleSpacing
                font.variableAxes: Theme.sectionTitleAxes
                font.capitalization: Theme.sectionTitleCaps ? Font.AllUppercase : Font.MixedCase
                Layout.alignment: Qt.AlignVCenter
                Layout.rightMargin: Theme.sectionTitleRight ? Theme.sectionTitleInset : 0
                Layout.leftMargin: Theme.sectionTitleRight ? 0 : Theme.sectionTitleInset
            }
            Item { Layout.fillWidth: true; visible: !Theme.sectionTitleRight && (!sec.slim || !drawer.visible) }
            // May shrink (to its items' minimums) rather than run past the
            // section's edge in a narrow window: the chapter dropdown gives
            // way first (user, 2026-09-26).
            RowLayout {
                id: headerRow
                spacing: 8
                Layout.alignment: Qt.AlignVCenter
                Layout.fillWidth: true
                Layout.maximumWidth: implicitWidth
            }
        }
        // bodyShown false: just the heading line (a chapter's folders put
        // away on a page whose section holds nothing else). The body is a drawer (user, 2026-12-05: "animate the
        // input folders like a drawer when hide/change folders is selected"): it slides up under the heading line
        // as it folds and back down as it opens, the section's height easing with it (instant while a job runs).
        Item {
            id: drawer
            objectName: "sectionDrawer"
            Layout.row: sec.slim ? 0 : 1
            Layout.column: 0
            Layout.columnSpan: sec.slim ? 1 : 2
            Layout.fillWidth: true
            property real reveal: sec.bodyShown ? 1 : 0
            Behavior on reveal { NumberAnimation { duration: Theme.dur(320); easing.type: Easing.OutCubic } }
            implicitHeight: drawerCol.implicitHeight * reveal
            visible: reveal > 0.001
            clip: reveal < 1
            ColumnLayout {
                id: drawerCol
                width: parent.width
                y: -(1 - drawer.reveal) * implicitHeight
                opacity: 0.25 + 0.75 * drawer.reveal
                spacing: 6
                Rectangle {
                    visible: !sec.slim
                    Layout.fillWidth: true
                    implicitHeight: 1
                    color: Theme.border
                }
                ColumnLayout {
                    id: body
                    Layout.fillWidth: true
                    Layout.topMargin: sec.slim ? 0 : 2
                    spacing: Theme.rowGap
                }
            }
        }
    }
}
