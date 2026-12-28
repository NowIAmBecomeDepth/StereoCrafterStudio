import QtQuick
import Studio

// The Depth Map engines' estimate (user, 2026-12-21: "lets also add a vram estimator to dc, dvd, and vda"), with
// V1Estimate's and V2Estimate's interface for the Progress foot (CompactFoot). The figures are studio/depth_cost.py's
// (DepthCost): a rough model until a job has run at the settings, then what that job really took. `keys` are the
// settings it reads: each one's change prices the list again.
QtObject {
    id: c
    property string engine: ""                  // "depthcrafter" | "vda" | "dvd"
    property var st: null
    property var keys: []
    property var queue: null
    // who prices the list; an engine of its own may (H3), and then only its time, no VRAM: its parts are in seconds
    property var pricer: typeof DepthCost !== "undefined" ? DepthCost : null
    property bool timeOnly: false
    property bool busy: false                   // a job runs: the last figures stay, nothing is worked out
    readonly property int pickedIndex: queue && queue.pickedPath !== "" ? queue.paths.indexOf(queue.pickedPath) : -1
    readonly property int card: typeof Vram !== "undefined" && Vram && Vram.total > 0 ? Math.round(Vram.total) : 16
    readonly property var opts: {
        const o = ({})
        for (const k of keys) o[k] = st[k]
        return o
    }
    property var kept: ({})
    readonly property var fresh: {
        if (busy || !pricer || !queue) return null
        void pricer.revision
        return pricer.price(engine, opts, queue.sizes, queue.frameCounts, queue.archived, pickedIndex)
    }
    onFreshChanged: if (fresh) kept = fresh
    readonly property var e: fresh || kept || ({})

    readonly property var parts: e.parts || []
    readonly property real total: e.total || 0
    readonly property string fit: total <= card * 0.9 ? "fits" : total <= card ? "tight" : "over"
    readonly property bool rough: !!e.rough
    readonly property bool picked: !!e.picked
    readonly property int nf: e.nf || 0
    readonly property int chunks: e.chunks || 0
    readonly property real listSeconds: e.listSeconds || 0
    readonly property int listClips: e.listClips || 0
    readonly property int listUnknown: e.listUnknown || 0
    readonly property int listFrameTotal: e.listFrameTotal || 0
    readonly property string timeText: timeOf(e.seconds || 0)
    readonly property string clipDetail: nf + " frames" + (chunks > 0 ? " · " + chunks + (chunks === 1 ? " window" : " windows") : "")
    function shortTime(sec) { return sec < 60 ? Math.max(1, Math.round(sec)) + " s" : timeOf(sec).slice(2) }
    function timeOf(sec) {
        const m = Math.round(sec / 60)
        return m < 60 ? "≈ " + Math.max(1, m) + " min" : "≈ " + Math.floor(m / 60) + " h " + String(m % 60).padStart(2, "0") + " min"
    }
}
