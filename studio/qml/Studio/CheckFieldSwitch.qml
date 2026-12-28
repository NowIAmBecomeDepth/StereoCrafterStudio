import QtQuick
import QtQuick.Layouts
import Studio

// A setting's on / off as its name and a liquid glass switch (GlassSwitch) -- CheckField's own API (store, key,
// text, help, shown), so a page can swap one for the other (user, 2026-12-11: V2's Memory switches "liquid glass",
// their help as a tooltip on the name). `shown` false takes it out of its row (no room kept).
Item {
    id: cf
    property var store: null
    property string key: ""
    property string text: ""
    property string help: ""
    property bool shown: true
    property int gapAfter: 0            // room after the switch, so a Flow's lines can sit closer than its items
    property int nameWidth: 0           // > 0: the name takes this much, so switches under each other line up (user, 2026-12-21)
    property bool warnOn: false         // the name turns amber while it's on (LightVAE Lite: lower quality)
    // CheckField's: asked before it turns on; false keeps it off (TensorRT not installed: the Models window)
    property var guard: null
    visible: shown
    implicitWidth: row.implicitWidth + gapAfter
    implicitHeight: row.implicitHeight
    RowLayout {
        id: row
        anchors.fill: parent
        anchors.rightMargin: cf.gapAfter
        spacing: cf.nameWidth > 0 ? 10 : 12
        RowName {
            text: Tr.t(cf.text)
            Layout.preferredWidth: cf.nameWidth > 0 ? cf.nameWidth : implicitWidth
            Layout.maximumWidth: cf.nameWidth > 0 ? cf.nameWidth : Number.POSITIVE_INFINITY
            color: cf.warnOn && !!cf.store[cf.key] ? Theme.warning : Theme.fgIn(typeof parent !== "undefined" ? parent : null)
            HoverTip { tip: cf.help }
        }
        GlassSwitch {
            enabled: cf.enabled
            checked: !!(cf.store && cf.key && cf.store[cf.key])
            onToggled: {
                if (checked && cf.guard && !cf.guard()) {
                    checked = Qt.binding(() => !!(cf.store && cf.key && cf.store[cf.key]))
                    return
                }
                cf.store[cf.key] = checked; checked = Qt.binding(() => !!(cf.store && cf.key && cf.store[cf.key])) }
        }
    }
}
