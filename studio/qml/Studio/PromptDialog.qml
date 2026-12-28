import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects
import QtQuick.Layouts
import Studio

// The one modal dialog. It serves three jobs:
//   * the runner's Yes / No / Cancel prompts (resume segments, checkpoint...)
//   * confirmations before a destructive File-menu action
//   * plain information (help pages)
//
// ask({title, message, buttons: [{text, code, kind}], onDone: fn(code)}).
// Esc gives the last button's code, which callers make the safe choice.
// Also (H3's licence, user 2026-12-28): links: [{text, url}], buttons that open a page and leave the question up;
// thanks: {text, button, url}, who made the thing and where to support them, in a panel of its own at the top;
// tick: a sentence with a box, which a button with needsTick: true waits for.
Popup {
    id: dlg
    parent: Overlay.overlay
    modal: true
    // counted while shown: the page under it ignores clicks (Theme.modalOpen)
    property bool counted: false
    onVisibleChanged: {
        if (visible && !counted) { counted = true; Theme.modals = Theme.modals + 1 }
        else if (!visible && counted) { counted = false; Theme.modals = Math.max(0, Theme.modals - 1) }
    }
    // Its window hidden while it asks (Fill Reach, Subtitle Mask, Grain Match closed
    // with their X): un-counted at once -- a hidden window may never finish the
    // closing animation, and the main window's controls stayed dead (bug sweep
    // A10) -- and answered as Esc answers.
    Connections {
        target: dlg.parent ? dlg.parent.Window.window : null
        ignoreUnknownSignals: true
        function onVisibleChanged() {
            if (target && !target.visible && (dlg.visible || dlg.counted)) {
                if (dlg.counted) { dlg.counted = false; Theme.modals = Math.max(0, Theme.modals - 1) }
                dlg.close()
            }
        }
    }
    focus: true
    closePolicy: Popup.CloseOnEscape
    anchors.centerIn: parent
    width: Math.min(560, (parent ? parent.width : 800) - 80)
    padding: 22

    property string title: ""
    property string message: ""
    property var buttons: []
    property var onDone: null
    property int focusIndex: 0      // the button Enter presses
    property var links: []
    property var thanks: null
    property string tick: ""
    property bool ticked: false
    property bool answered: false
    // Questions asked while one is open wait their turn (audit 2026-09-28:
    // a second ask replaced the first's onDone, and its asker -- a worker
    // waiting on the answer -- was never answered).
    property var waiting: []
    property bool asking: false      // a question is up and not answered yet

    function ask(opts) {
        if (asking) {
            waiting = waiting.concat([opts])
            return
        }
        asking = true
        title = opts.title || ""
        message = opts.message || ""
        links = opts.links || []
        thanks = opts.thanks || null
        tick = opts.tick || ""
        ticked = false
        focusIndex = opts.focusIndex || 0   // before the buttons: their delegates read it
        buttons = opts.buttons || [{ text: "OK", code: 1, kind: "filled" }]
        onDone = opts.onDone || null
        answered = false
        open()
    }
    // A stage's Stop (audit #13, user 2026-09-29): asked first. "Stop now"
    // cuts the item in progress off and discards it; the safe choice, when
    // the stage has one, stops where the work can be picked up again (after
    // the segment / chunk / clip in progress). Enter picks the safe choice.
    // askStop({stage, detail, safeText, safeDetail, onYes, onSafe})
    function askStop(opts) {
        const safe = !!opts.onSafe
        const buttons = [{ text: "Stop now", code: 1, kind: "danger" }]
        if (safe) buttons.push({ text: opts.safeText, code: 2, kind: "tonal" })
        buttons.push({ text: "Keep running", code: 0, kind: "ghost" })
        ask({
            title: "Stop " + opts.stage + "?",
            message: "Stop now: " + (opts.detail || "the clip being processed is cut off and its output is discarded. "
                                                   + "Clips already finished are kept.")
                     + (safe ? "\n\n" + opts.safeText + ": " + opts.safeDetail : ""),
            buttons: buttons,
            focusIndex: safe ? 1 : buttons.length - 1,
            onDone: (code) => {
                if (code === 1 && opts.onYes) opts.onYes()
                else if (code === 2 && opts.onSafe) opts.onSafe()
            }
        })
    }
    function finish(code) {
        if (answered) return
        answered = true
        const cb = onDone
        close()
        if (cb) cb(code)
    }
    onOpened: { const b = btnRep.itemAt(focusIndex); if (b) b.forceActiveFocus() }
    onClosed: {
        if (!answered && buttons.length) finish(buttons[buttons.length - 1].code)
        // the next question once this one has fully closed -- opened during
        // the close, the popup's modal layer could stay over the page
        asking = false
        if (waiting.length) {
            const next = waiting[0]
            waiting = waiting.slice(1)
            Qt.callLater(() => ask(next))
        }
    }

    // no dimming under the glass: the glass shows the window as drawn and would sit in it like a hole
    Overlay.modal: Rectangle {
        color: Theme.liquid && !Theme.calm ? "transparent" : Theme.alpha("#000000", Theme.isDark ? 0.55 : 0.3)
        Behavior on opacity { NumberAnimation { duration: Theme.dur(160) } }
    }

    enter: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.dur(160) }
            NumberAnimation { property: "scale"; from: 0.92; to: 1; duration: Theme.dur(300); easing.type: Easing.OutBack }
        }
    }
    exit: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; to: 0; duration: Theme.dur(120) }
            NumberAnimation { property: "scale"; to: 0.96; duration: Theme.dur(120) }
        }
    }

    background: GlassPopupBack { shown: dlg.visible; glassName: "promptGlass" }

    contentItem: ColumnLayout {
        spacing: 14
        Text {
            text: Tr.t(Theme.headingText(dlg.title))
            color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
            font.family: Theme.headingFont
            font.pixelSize: Theme.headingSize
            font.weight: Font.DemiBold
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        Rectangle {
            visible: !!dlg.thanks
            Layout.fillWidth: true
            implicitHeight: thanksCol.implicitHeight + 24
            radius: 12
            color: Theme.alpha(Theme.accent, 0.14)
            border.width: 1
            border.color: Theme.alpha(Theme.accent, 0.45)
            ColumnLayout {
                id: thanksCol
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12 }
                spacing: 10
                Text {
                    objectName: "promptThanks"
                    text: Tr.t(dlg.thanks ? dlg.thanks.text : "")
                    color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                    font.family: Theme.bodyFont
                    font.pixelSize: Theme.bodySize
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
                AccentButton {
                    text: dlg.thanks ? dlg.thanks.button : ""
                    kind: "tonal"
                    onClicked: Qt.openUrlExternally(dlg.thanks.url)
                }
            }
        }
        Flickable {
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(msg.implicitHeight, 360)
            contentHeight: msg.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: SlimScrollBar {}
            TextEdit {
                id: msg
                width: parent.width
                text: Tr.t(dlg.message)
                readOnly: true
                selectByMouse: true
                wrapMode: TextEdit.Wrap
                color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                selectionColor: Theme.alpha(Theme.accent, 0.45)
                font.family: Theme.bodyFont
                font.pixelSize: Theme.bodySize
            }
        }
        Flow {
            visible: dlg.links.length > 0
            Layout.fillWidth: true
            spacing: 10
            Repeater {
                model: dlg.links
                AccentButton {
                    required property var modelData
                    text: modelData.text
                    kind: "tonal"
                    onClicked: Qt.openUrlExternally(modelData.url)
                }
            }
        }
        RowLayout {
            visible: dlg.tick !== ""
            Layout.fillWidth: true
            spacing: 10
            AnimCheck {
                objectName: "promptTick"
                Layout.alignment: Qt.AlignTop
                checked: dlg.ticked
                onToggled: dlg.ticked = checked
                Accessible.name: Tr.t(dlg.tick)
            }
            Text {
                text: Tr.t(dlg.tick)
                color: Theme.fgIn(typeof parent !== "undefined" ? parent : null)
                font.family: Theme.bodyFont
                font.pixelSize: Theme.bodySize
                font.weight: Font.Medium
                wrapMode: Text.Wrap
                Layout.fillWidth: true
                Layout.topMargin: 2
                TapHandler { onTapped: dlg.ticked = !dlg.ticked }
            }
        }
        RowLayout {
            Layout.alignment: Qt.AlignRight
            spacing: 10
            Repeater {
                id: btnRep
                model: dlg.buttons
                AccentButton {
                    required property var modelData
                    required property int index
                    text: modelData.text
                    kind: modelData.kind || "outline"
                    enabled: !modelData.needsTick || dlg.ticked
                    onClicked: dlg.finish(modelData.code)
                    Component.onCompleted: if (index === dlg.focusIndex) forceActiveFocus()
                }
            }
        }
    }
}
