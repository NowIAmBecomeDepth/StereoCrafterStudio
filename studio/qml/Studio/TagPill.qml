import QtQuick
import Studio

// A few letters in a small pill (V2, VDA, DVD, REV on a clip's row), the same gap all round them (user, 2026-12-21:
// "center the text and give an equal gap all around the circle"). Placed by the letters' own outline, measured at 100 px
// and scaled down: at 7 px the font's metrics are whole pixels, a sixth of the letters' height each.
Rectangle {
    id: pill
    property string text: ""
    property color ink: Theme.accentInk
    property real size: 7
    property string family: Theme.buttonFont
    readonly property real k: size / 100
    readonly property real inkW: big.tightBoundingRect.width * k
    // the ends are round: the outer letters' corners come nearer to them than their sides, so a little more there
    readonly property real sideGap: 5
    width: Math.round(inkW + 2 * sideGap)
    height: 12
    radius: height / 2
    color: "transparent"
    border.width: 1.2
    border.color: ink
    TextMetrics { id: big; text: Tr.t(pill.text); font.family: pill.family; font.weight: Font.Bold; font.pixelSize: 100
                  font.hintingPreference: Font.PreferNoHinting }
    Text {
        id: letters
        objectName: "tagLetters"
        text: Tr.t(pill.text)
        color: pill.ink
        font.family: pill.family
        font.weight: Font.Bold
        font.pixelSize: pill.size
        font.hintingPreference: Font.PreferNoHinting
        renderType: Text.QtRendering              // drawn where it is put, not on the nearest whole pixel
        x: (pill.width - pill.inkW) / 2 - big.tightBoundingRect.x * pill.k
        y: pill.height / 2 - (big.tightBoundingRect.y + big.tightBoundingRect.height / 2) * pill.k - baselineOffset
    }
}
