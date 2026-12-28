import QtQuick
import QtQuick.Layouts
import Studio

// A short helper line under a control: muted, wraps
Text {
    property bool warn: false
    Layout.fillWidth: true
    wrapMode: Text.WordWrap
    color: warn ? Theme.warning : Theme.fgMutedIn(typeof parent !== "undefined" ? parent : null)
    font.family: Theme.bodyFont
    font.pixelSize: Theme.smallSize + 1
    lineHeight: 1.1
}
