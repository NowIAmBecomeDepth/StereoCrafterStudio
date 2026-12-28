import QtQuick
import QtQuick.Layouts
import Studio

// − value + : a glass pill holding a big number, stepping by `step` within [from, to]
RowLayout {
    id: sp
    property var st: null
    property string key: ""
    property int from: 0
    property int to: 100
    property int step: 1
    property int base: from          // values are base + n * step (Frames / chunk: 4n+1)
    property string suffix: ""
    property int valueWidth: 64
    spacing: 4
    readonly property int value: {
        const v = parseInt(st && key ? st[key] : from)
        return isNaN(v) ? from : Math.max(from, Math.min(to, v))
    }
    function write(v) {
        v = Math.round((v - base) / step) * step + base
        st[key] = Math.max(from, Math.min(to, v))
    }
    AccentButton {
        text: "−"; kind: "tonal"; implicitWidth: 34
        enabled: sp.value > sp.from
        onClicked: sp.write(sp.value - sp.step)
    }
    Text {
        Layout.preferredWidth: sp.valueWidth
        horizontalAlignment: Text.AlignHCenter
        text: Tr.t(sp.value + sp.suffix)
        color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.headingFont
        font.pixelSize: 22
        font.weight: Font.DemiBold
        WheelHandler { onWheel: (e) => sp.write(sp.value + (e.angleDelta.y > 0 ? sp.step : -sp.step)) }
    }
    AccentButton {
        text: "+"; kind: "tonal"; implicitWidth: 34
        enabled: sp.value < sp.to
        onClicked: sp.write(sp.value + sp.step)
    }
}
