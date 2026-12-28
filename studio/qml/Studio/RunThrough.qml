import QtQuick
import Studio

// The Depth Map pages' "..." item: the clips listed, through every stage to Merging (user, 2026-12-24;
// studio/stage_queue.py). While such a run is on, the same item calls the rest of it off.
QtObject {
    property string stage: ""
    property bool idle: true
    property int count: 0
    readonly property var actions: StageQueue.through
        ? [{ name: "runThroughCancel", text: "Stop After This Stage", run: () => StageQueue.cancelThrough(),
             tip: "The stage running now finishes; the ones after it don't start." }]
        : [{ name: "runThrough", text: "Run Through to Merging", enabled: idle && count > 0, run: () => StageQueue.runThrough(stage),
             tip: "Run every clip listed here through this stage, Splatting, " + StageQueue.inpaintName
                  + " (the Inpainting tab picked now) and Merging, one stage after the other.\nEach uses its own page's settings." }]
}
