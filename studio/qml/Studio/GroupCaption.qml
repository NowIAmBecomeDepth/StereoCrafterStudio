import QtQuick
import QtQuick.Layouts
import Studio

// Small caps over a group of rows
Text {
    Layout.topMargin: 10
    color: Theme.accent
    font.family: Theme.headingFont
    font.pixelSize: Theme.smallSize
    font.weight: Font.DemiBold
    font.letterSpacing: 1.6
    font.capitalization: Font.AllUppercase
}
