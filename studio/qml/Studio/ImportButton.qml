import QtQuick
import Studio

// "Import" on a one-row Folders section (user, 2026-12-21: "import button is too big, lets redesign it"): the same
// neutral glass as the fold button and the chapter dropdown beside it, only its icon in the accent. `text` still
// names the stage it reads from ("Import from Splatting"), for the tip and the checks; `about` is the tip's body.
AccentButton {
    id: btn
    property string about: ""
    label: "Import"
    kind: "outline"
    glassFace: true
    iconGlyph: Theme.icon.importIcon
    iconTint: Theme.accentInk
    implicitWidth: contentItem.implicitWidth + 24
    HoverTip { tip: btn.text + "\n\n" + btn.about }
}
