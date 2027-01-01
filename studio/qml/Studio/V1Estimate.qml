import QtQuick
import Studio

// Inpainting V1's estimate (V1Settings' dial; user, 2026-12-14: "add a similar vram estimation area too", after
// V2Estimate): the chunks, the tiles, and a ROUGH VRAM / time model fitted to what was measured on the 16 GB RTX
// 5060 Ti at 1408x768 an eye, 25-frame chunks, 2 x 2 tiles (.claude/HANDOFF.md, 2026-09-30 .. 2026-10-29):
//   VRAM peak  "model" offload ~8.5 GB, "none" ~10.6 GB reserved, TensorRT 11.8 GB (its UNet engine held, 2.8 GB)
//   time       one tile's step 1.68 s with SageAttention (100.7 s for 4 tiles x 15 steps), 0.83 s under TensorRT
//              (49.5 s); the chunk's decode 17.3 s / 7.7 s for 4 tiles; Torch Compile -13 % a step after a ~10-min
//              first chunk; without Sage +9.5 %; "none" ~6 % faster than "model". "sequential" is not measured:
//              guessed at 2.5x the time and the model mostly off the card.
// V1 cuts the frame as spatial_tiled_process does: a fixed 128 px overlap, the stride rounded up to 8 -- at 1408x768
// 2 x 2 that is 768x448, the reference tile. Not measured per setting.
// The finish after the chunks (user, 2026-12-14: "include the hires blend time in the eta when skip hi res blend is
// unselected"): the hi-res blend + encode a frame as Studio's runs learned it (ip.tailRates, config/inpainting_eta.json,
// by hi-res size; "lowres" with Skip Hi-Res Blend) -- the learned size nearest the clip's shape (the hi-res splat's own
// size isn't in the list), else 0.26 s a frame (measured 2026-10-28: 1920x1038, 127 s for 491 frames).
QtObject {
    id: c
    property var st: null
    property var ip: null
    property string clipSize: ""            // "1408x768", one panel: the clicked clip's ("" = none clicked)
    property int clipFrames: 0
    property var listSizes: []
    property var listFrames: []
    property var listSkip: []
    property int card: typeof Vram !== "undefined" && Vram && Vram.total > 0 ? Math.round(Vram.total) : 16
    // this PC's time against the 5060 Ti's the model was fitted on: learned from its jobs, else guessed from the card
    // (studio/inpaint_speed.py; user, 2026-12-31) -- `rough` until a job has run here
    property var speeds: typeof InpaintSpeed !== "undefined" && InpaintSpeed ? InpaintSpeed.scales : ({})
    readonly property var pcSpeed: speeds[trt ? "v1_tensorrt" : "v1"] || null
    readonly property real pcScale: pcSpeed ? Number(pcSpeed.scale) || 1 : 1
    readonly property bool rough: !!pcSpeed && !!pcSpeed.rough
    readonly property bool picked: clipFrames > 0 && /\d+\D+\d+/.test(clipSize)
    readonly property var res: String(picked ? clipSize : ip ? ip.clipResolution : "").match(/(\d+)\D+(\d+)/)
    readonly property int fw: res ? Number(res[1]) : 1408
    readonly property int fh: res ? Number(res[2]) : 768
    readonly property int length: Number(st.process_length) || -1
    function framesOf(n) { return length > 0 ? Math.min(n, length) : n }
    readonly property int nf: framesOf(picked ? clipFrames : Number(ip ? ip.clipFrames : 0) > 0 ? Number(ip.clipFrames) : 260)

    readonly property var modes: ip ? ip.choices.offload_type : ["model", "sequential", "none"]
    readonly property var modeHints: ({
        "model": "One part of the model on the GPU at a time: the default, about 8-9 GB at 2 × 2 tiles.",
        "sequential": "Streams the model in from RAM layer by layer: the least VRAM (8 GB cards), much slower.",
        "none": "All of the model stays on the GPU: a little faster (about 6 %), about 2 GB more."
    })
    readonly property string modeHint: modeHints[st.offload_type] || ""
    readonly property bool trt: !!st.use_tensorrt
    readonly property bool compiled: !!st.use_compile && !trt
    readonly property bool sage: st.use_sageattention === undefined || !!st.use_sageattention
    readonly property var weightsGb: ({ "model": 3.2, "none": 4.6, "sequential": 0.6 })
    readonly property var speed: ({ "model": 1.0, "none": 0.94, "sequential": 2.5 })

    readonly property int steps: Math.max(1, Number(st.num_inference_steps) || 1)
    readonly property int tiles: Math.max(1, Number(st.tile_num) || 1)
    readonly property int chunk: Math.max(1, Number(st.frames_chunk) || 25)
    readonly property int ov: Math.max(0, Math.min(chunk - 1, Number(st.frame_overlap) || 0))
    readonly property int chunks: chunksFor(nf)
    readonly property int tileW: tileSide(fw)
    readonly property int tileH: tileSide(fh)
    readonly property real tileArea: areaOf(fw, fh)

    // the dial's parts (VramDial reads `parts` when an estimate has them)
    readonly property real weights: (weightsGb[st.offload_type] || 3.2) + (trt ? 3.3 : 0)
    readonly property real act: 4.0 * (chunk / 25) * tileArea
    readonly property real decode: 1.3
    readonly property real total: weights + act + decode
    readonly property string fit: total <= card * 0.9 ? "fits" : total <= card ? "tight" : "over"
    readonly property var parts: [
        { name: "Model", gb: weights, shade: 1.0,
          tip: "Stable Video Diffusion's weights on the graphics card. CPU Offload decides how much stays there: "
               + "\"model\" brings one part in at a time, \"none\" keeps all of it, \"sequential\" streams it in "
               + "layer by layer. TensorRT adds its UNet engine (about 3 GB) on top." },
        { name: "Working", gb: act, shade: 0.68,
          tip: "What a chunk needs while it is denoised: its frames, one tile at a time, and the model's working "
               + "values for them. It grows with Frames / chunk and with the tile's size -- more tiles per axis "
               + "(smaller tiles) bring it down, at the cost of time." },
        { name: "Decoder", gb: decode, shade: 0.42,
          tip: "The VAE that turns each finished chunk back into frames, tile by tile." }
    ]

    readonly property bool hiresBlend: !st.skip_hires_blend
    readonly property var tailRates: ip && ip.tailRates ? ip.tailRates : ({})
    // the finish's seconds a frame for a clip of this shape
    function tailFor(w, h) {
        const rates = tailRates
        if (!hiresBlend) return Number(rates["lowres"]) > 0 ? Number(rates["lowres"]) : 0
        let best = -1, bestD = 1e9
        for (const k in rates) {
            const m = String(k).match(/^(\d+)x(\d+)$/)
            if (!m) continue
            const d = Math.abs(Math.log((Number(m[1]) / Number(m[2])) / (w / Math.max(1, h))))
            if (d < bestD - 1e-6 || (Math.abs(d - bestD) < 1e-6 && Number(rates[k]) > best)) { bestD = d; best = Number(rates[k]) }
        }
        return best > 0 ? best : 0.26
    }
    readonly property real tailRate: tailFor(fw, fh)
    readonly property real seconds: secondsFor(fw, fh, nf)
    readonly property string timeText: timeOf(seconds)
    readonly property string clipDetail: nf + " frames · " + chunks + (chunks === 1 ? " chunk × " : " chunks × ")
                                          + tiles * tiles + (tiles === 1 ? " tile × " : " tiles × ") + steps + " steps"

    // the whole list: each row priced at its own size and length; rows not read yet are left out and counted
    readonly property var listSum: {
        let sec = 0, n = 0, unknown = 0, frameSum = 0
        const sizes = listSizes || [], frames = listFrames || [], skip = listSkip || []
        for (let i = 0; i < frames.length; i++) {
            if (skip[i]) continue
            const m = String(sizes[i] || "").match(/(\d+)\D+(\d+)/), f = framesOf(Number(frames[i]) || 0)
            n++
            frameSum += f
            if (!m || f <= 0) { unknown++; continue }
            sec += secondsFor(Number(m[1]), Number(m[2]), f)
        }
        // Torch Compile's first chunk, once a run
        if (compiled && n > unknown) sec += 600
        return { seconds: sec, clips: n, unknown: unknown, frames: frameSum }
    }
    readonly property int listFrameTotal: listSum.frames
    readonly property real listSeconds: listSum.seconds
    readonly property int listClips: listSum.clips
    readonly property int listUnknown: listSum.unknown

    function chunksFor(n) { return n <= chunk ? 1 : Math.ceil((n - ov) / (chunk - ov)) }
    // spatial_tiled_process's tile: the stride rounded up to 8, plus the 128 px overlap
    function tileSide(side) {
        const stride = Math.max(8, Math.ceil(Math.ceil((side - 128) / tiles) / 8) * 8)
        return Math.min(side, stride + 128)
    }
    function areaOf(w, h) { return tileSide(w) * tileSide(h) / (768 * 448) }
    function secondsFor(w, h, n) {
        const step = (trt ? 0.83 : compiled ? 1.46 : sage ? 1.68 : 1.84) * (speed[st.offload_type] || 1)
        const dec = trt ? 1.9 : 4.3
        const chunkSec = tiles * tiles * (steps * step + dec) * areaOf(w, h) * (chunk / 25)
        return (30 + chunksFor(n) * chunkSec) * pcScale + n * tailFor(w, h)
    }
    function timeOf(sec) {
        const m = Math.round(sec / 60)
        return m < 60 ? "≈ " + Math.max(1, m) + " min" : "≈ " + Math.floor(m / 60) + " h " + String(m % 60).padStart(2, "0") + " min"
    }
}
