import QtQuick
import Studio

// V2's estimate (V2Settings' dial): the chunks, the tiles, and a ROUGH VRAM / time model -- fitted to known points
// (16 GB fine at defaults, Tiles 1 out of memory at 81 frames, 12 GB clean at defaults, 8 GB with Tiles 3, FP8
// resident ~20 GB, None ~28 GB), not measured per setting (prototypes/v2_params_mock/README.md).
// Time: refitted 2026-12-14 to the user's batch (5 clips at 1408x768 an eye -- 66, 177, 44, 34, 30 frames -- Frames /
// chunk 93, overlap 10, 2 x 2 tiles at 96 px, 3 steps, MMGP + FP8 Math, LightVAE Pro: 31 min 26 s; the old model said
// 40). Each clip runs the engine's own chunk plan (plan_next_chunk, ported below: 177 frames = 93 + 53 + 53); a tile's
// step grows with the chunk's latent frames T = (F - 1) / 4 + 1: 0.5 + 1.09 T s at a 752x432 tile (10.3 s at 33
// frames .. 26.7 s at 93), x the tile's area; each tile's prep 0.155 s a frame; the chunk's decode + save 0.25 s a
// frame (1408x768; Lite x0.4); ~5 s a clip; ~165 s once a batch (models, prompt, the first step's warm-up). Replayed
// on that batch the model gives 31.4 min, every clip within 15 s. Reads the real V2 settings (st). The clip it prices: the one clicked in
// Upcoming Jobs (clipSize / clipFrames, user 2026-12-11), else Current Clip Info's (wan), else a typical clip; and
// the whole list's time from each row's size and frames (listSizes / listFrames, listSkip = Show Finished's rows).
QtObject {
    id: c
    property var st: null
    property var wan: null
    property string clipSize: ""            // "1184x640", one panel: the clicked clip's ("" = none clicked)
    property int clipFrames: 0
    property var listSizes: []
    property var listFrames: []
    property var listSkip: []
    property int card: typeof Vram !== "undefined" && Vram && Vram.total > 0 ? Math.round(Vram.total) : 16
    // this PC's time against the 5060 Ti's the model was fitted on: learned from its jobs, else guessed from the card
    // (studio/inpaint_speed.py; user, 2026-12-31) -- `rough` until a job has run here
    property var speeds: typeof InpaintSpeed !== "undefined" && InpaintSpeed ? InpaintSpeed.scales : ({})
    readonly property var pcSpeed: speeds["v2"] || null
    readonly property real pcScale: pcSpeed ? Number(pcSpeed.scale) || 1 : 1
    readonly property bool rough: !!pcSpeed && !!pcSpeed.rough
    readonly property bool picked: clipFrames > 0 && /\d+\D+\d+/.test(clipSize)
    readonly property var res: String(picked ? clipSize : wan ? wan.clipResolution : "").match(/(\d+)\D+(\d+)/)
    readonly property int fw: res ? Number(res[1]) : 1184
    readonly property int fh: res ? Number(res[2]) : 640
    // a clip's facts are in (else a typical clip)
    readonly property bool known: picked || Number(wan ? wan.clipFrames : 0) > 0
    readonly property int nf: picked ? clipFrames : Number(wan ? wan.clipFrames : 0) > 0 ? Number(wan.clipFrames) : 260
    readonly property var modes: wan ? wan.offloadModes : []
    readonly property var modeHints: ({
        "None": "All on the GPU. Fastest; needs about 28 GB.",
        "Transformer only": "The transformer streams from RAM. 24 GB cards and up.",
        "Group offload": "Everything streams from RAM. Low VRAM, slow, about 28 GB of RAM.",
        "Group offload (disk)": "Streams from disk. Lowest RAM, slowest: keep its cache on an NVMe.",
        "FP8 resident": "An 8-bit copy, all on the GPU. Fastest when it fits (about 20 GB).",
        "MMGP streaming (int8)": "8-bit, streamed from RAM. Best for 8-16 GB cards with 32 GB of RAM."
    })
    readonly property var weightsGb: ({ "None": 20, "Transformer only": 14, "Group offload": 4,
                                        "Group offload (disk)": 3.5, "FP8 resident": 14, "MMGP streaming (int8)": 3.5 })
    readonly property var speed: ({ "None": 0.6, "Transformer only": 0.8, "Group offload": 1.4,
                                    "Group offload (disk)": 2.0, "FP8 resident": 0.55, "MMGP streaming (int8)": 1.0 })
    readonly property string modeHint: modeHints[st.offload_mode] || ""
    readonly property bool mmgp: String(st.offload_mode).toLowerCase().indexOf("mmgp") === 0
    readonly property bool eightBit: wan && wan.eightBitMath === "int8" ? !!st.use_int8_matmul : !!st.use_fp8_matmul
    readonly property int chunk: Math.max(5, Number(st.frames_chunk) || 81)
    readonly property int ov: Math.max(0, Math.min(chunk - 1, Number(st.frames_overlap) || 0))
    readonly property int chunks: chunksFor(nf)
    readonly property int steps: Math.max(1, Number(st.inference_steps) || 1)
    readonly property int tiles: Math.max(1, Number(st.tile_num) || 1)
    readonly property int tov: tiles > 1 ? Number(st.tile_overlap) || 0 : 0
    readonly property int tileW: tileSide(fw)
    readonly property int tileH: tileSide(fh)
    readonly property real tileArea: tileW * tileH / (656 * 384)
    readonly property real weights: weightsGb[st.offload_mode] || 4
    readonly property real act: 6.0 * (chunk / 81) * tileArea
    readonly property real decode: 1.5
    readonly property real total: weights + act + decode
    // the dial's and the foot's parts
    readonly property var parts: [
        { name: "Model", gb: weights, shade: 1.0,
          tip: "The model's weights on the graphics card. Offload mode decides how much of the 14B model stays there: "
               + "MMGP streaming keeps about " + weightsGb["MMGP streaming (int8)"] + " GB and streams the rest "
               + "from RAM as each layer runs; FP8 resident and None hold all of it, which is faster but needs "
               + "a 20-32 GB card." },
        { name: "Working", gb: act, shade: 0.68,
          tip: "What a chunk needs while it is denoised: its frames, one tile at a time, and the model's working "
               + "values for them. It grows with Frames / chunk and with the tile's size -- more tiles per axis "
               + "(smaller tiles) bring it down, at the cost of time." },
        { name: "Decoder", gb: decode, shade: 0.42,
          tip: "The VAE that turns each finished chunk back into frames, loaded once the chunk is denoised. LightVAE "
               + "Pro takes about a third of Wan's own decoder." }
    ]
    readonly property string fit: total <= card * 0.9 ? "fits" : total <= card ? "tight" : "over"
    readonly property real stepSec: stepSecFor(fw, fh, round4(Math.min(chunk, Math.max(1, nf))))   // one tile's step, a full chunk
    readonly property real batchSec: 165                       // once a batch: the models, the prompt, the first step's warm-up
    readonly property real seconds: secondsFor(fw, fh, nf)
    readonly property string timeText: timeOf(seconds)
    readonly property string clipDetail: nf + " frames · " + chunks + (chunks === 1 ? " chunk × " : " chunks × ")
                                          + steps + " steps"

    // the whole list: each row priced at its own size and length; rows not read yet are left out and counted
    readonly property var listSum: {
        let sec = 0, n = 0, unknown = 0, frameSum = 0
        const sizes = listSizes || [], frames = listFrames || [], skip = listSkip || []
        for (let i = 0; i < frames.length; i++) {
            if (skip[i]) continue
            const m = String(sizes[i] || "").match(/(\d+)\D+(\d+)/), f = Number(frames[i]) || 0
            n++
            frameSum += f
            if (!m || f <= 0) { unknown++; continue }
            sec += secondsFor(Number(m[1]), Number(m[2]), f)
        }
        if (n > unknown) sec += batchSec
        return { seconds: sec, clips: n, unknown: unknown, frames: frameSum }
    }
    readonly property int listFrameTotal: listSum.frames      // every listed clip's frames counted so far
    readonly property real listSeconds: listSum.seconds
    readonly property int listClips: listSum.clips
    readonly property int listUnknown: listSum.unknown

    // the engine's chunk plan (engine.plan_next_chunk, 2026-11-22), as it is: the chunk lengths a clip of n frames runs
    function round4(n) { return Math.floor((n - 1) / 4) * 4 + 1 }
    function planNext(done, total) {
        const vsft = 4
        const roundUp = (n) => Math.floor((Math.max(n, 1) - 1 + vsft - 1) / vsft) * vsft + 1
        const limit = round4(chunk)
        const minTail = Math.min(limit, Math.max(4 * vsft, Math.floor(chunk / 4)))
        let want = done > 0 ? Math.max(0, done - ov) : 0
        let remaining = total - want
        if (remaining <= limit) {
            const start = Math.max(0, Math.min(want, total - minTail))
            return [start, roundUp(total - start)]
        }
        if (remaining - limit < minTail && remaining + ov <= 2 * limit) {
            const half = roundUp(Math.ceil((remaining + ov) / 2))
            if (ov + vsft < half && half <= limit) return [want, half]
        }
        if (done === 0) return [0, round4(Math.min(chunk, total))]
        want = done - ov
        remaining = total - want
        if (remaining > chunk) return [want, round4(chunk)]
        const maxLen = Math.min(chunk, total)
        let length = round4(Math.min(total - done + ov, maxLen))
        let start = Math.min(Math.max(0, total - length), done)
        length = round4(total - start)
        const smallest = round4(vsft + 1)
        if (length < smallest) {
            const cand = Math.max(0, total - Math.min(smallest, round4(maxLen)))
            if (cand <= done) { start = cand; length = round4(total - start) }
        }
        return [start, length]
    }
    function chunkLengths(n) {
        const out = []
        let done = 0
        while (done < n && out.length < 1000) {
            const p = planNext(done, n)
            const made = Math.min(p[0] + p[1], n) - done
            if (made <= 0) break
            out.push(p[1])
            done += made
        }
        return out
    }
    function chunksFor(n) { return chunkLengths(Math.max(1, n)).length }
    // the engine's tile: (side + overlap) / tiles rounded up to 16 (the VAE's 8 x the patch's 2)
    function tileSide(side) { return Math.ceil((side + (tiles - 1) * tov) / tiles / 16) * 16 }
    function areaOf(w, h) { return tileSide(w) * tileSide(h) / (656 * 384) }
    // one tile's step on a chunk of F frames (fitted at a 752x432 tile; the FP8 / Int8 Math and the offload mode scale it)
    function stepSecFor(w, h, F) {
        const T = Math.floor((F - 1) / 4) + 1
        const ar = tileSide(w) * tileSide(h) / (752 * 432)
        return (0.5 + 1.09 * T * ar) * (mmgp && eightBit ? 1 : 22.3 / 19.0) * (speed[st.offload_mode] || 1)
    }
    function secondsFor(w, h, n) {
        const ar = tileSide(w) * tileSide(h) / (752 * 432)
        const full = w * h / (1408 * 768)
        let sec = 5
        for (const F of chunkLengths(Math.max(1, n)))
            sec += tiles * tiles * (steps * stepSecFor(w, h, F) + 0.155 * F * ar) + 0.25 * F * full
        return sec * pcScale
    }
    function timeOf(sec) {
        const m = Math.round(sec / 60)
        return m < 60 ? "≈ " + Math.max(1, m) + " min" : "≈ " + Math.floor(m / 60) + " h " + String(m % 60).padStart(2, "0") + " min"
    }
}
