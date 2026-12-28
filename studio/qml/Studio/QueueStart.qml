import QtQuick
import Studio

// A stage's Start. While the stage before it runs (or waits its turn) it queues this one behind it instead, and
// queued, a click takes it out again (user, 2026-12-24; studio/stage_queue.py).
AccentButton {
    id: control
    property string stage: ""           // stage_queue's key
    property bool idle: true            // this stage isn't running
    property bool ready: true           // ...and its page has something to run
    property string tip: ""             // Start's own
    property var gate: (go) => go()     // asked before either (V2's missing LoRA)
    signal start()
    readonly property string queuedAfter: idle ? StageQueue.waiting[stage] || "" : ""
    readonly property string offered: idle && queuedAfter === "" ? StageQueue.offers[stage] || "" : ""

    text: queuedAfter !== "" ? "Queued after " + queuedAfter : offered !== "" ? "Queue after " + offered : "Start"
    kind: queuedAfter !== "" ? "tonal" : "filled"
    iconGlyph: Theme.icon.play
    enabled: idle && (ready || queuedAfter !== "")
    onClicked: queuedAfter !== "" ? StageQueue.unqueue(stage)
               : offered !== "" ? gate(() => StageQueue.queue(stage)) : gate(() => start())
    HoverTip {
        tip: control.queuedAfter !== "" ? "Starts by itself when " + control.queuedAfter + " has finished, on the clips it worked on and with this page's settings.\n"
                                          + "If that job is stopped or fails, this one doesn't start. Click to take it out of the queue."
           : control.offered !== "" ? "Start this stage by itself as soon as " + control.offered + " has finished, on the clips it worked on.\n"
                                      + "Until then you can still change this page's settings."
           : control.tip
    }
}
