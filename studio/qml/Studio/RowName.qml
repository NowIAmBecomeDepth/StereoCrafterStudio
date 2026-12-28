import QtQuick
import QtQuick.Layouts
import Studio

// A control's name
Text {
    property bool strong: true
    color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
    font.family: Theme.bodyFont
    font.pixelSize: Theme.bodySize + (strong ? 1 : 0)
    font.weight: strong ? Font.DemiBold : Font.Normal
    elide: Text.ElideRight
    // a longer word in another language gets a little smaller before it is cut
    fontSizeMode: Tr.on ? Text.HorizontalFit : Text.FixedSize
    minimumPixelSize: Theme.bodySize - 2
}
