import QtQuick
import QtQuick.Layouts
import Studio

// The VRAM estimate as a glass dial, its ring cut by what uses the memory (user, 2026-12-11): the model's weights,
// the working memory of a chunk, the decoder. The ring's sweep is the card; each part takes its share. Hovering a
// part swells it, the centre says its name and size, and a tooltip says how V2 uses that memory. Painted only when
// the estimate or the hovered part changes (and through a swell's few frames; none while a job runs: Theme.dur).
Item {
    id: dial
    property var calc: null
    property int size: 150
    implicitWidth: size
    implicitHeight: size

    // an estimate may bring its own parts (V1Estimate: SVD's); else V2's
    readonly property var parts: calc.parts || []
    readonly property real scaleGb: calc.card                     // the ring's full sweep: the card
    readonly property bool over: calc.total > calc.card
    property int hovered: -1
    // each part its own tone of the state's colour: the model full, working lighter, the decoder deeper
    function partColor(i) {
        const b = dial.over ? Theme.danger : dial.stateColor
        return i === 1 ? Qt.lighter(b, 1.55) : i === 2 ? Qt.darker(b, 1.7) : b
    }
    readonly property color stateColor: calc.fit === "over" ? Theme.danger : calc.fit === "tight" ? Theme.warning : Theme.accent

    // each part's swell, eased (0 while a job runs: Theme.dur)
    property real g0: hovered === 0 ? 1 : 0
    property real g1: hovered === 1 ? 1 : 0
    property real g2: hovered === 2 ? 1 : 0
    Behavior on g0 { NumberAnimation { duration: Theme.dur(180); easing.type: Easing.OutCubic } }
    Behavior on g1 { NumberAnimation { duration: Theme.dur(180); easing.type: Easing.OutCubic } }
    Behavior on g2 { NumberAnimation { duration: Theme.dur(180); easing.type: Easing.OutCubic } }
    onG0Changed: cv.requestPaint()
    onG1Changed: cv.requestPaint()
    onG2Changed: cv.requestPaint()
    onPartsChanged: cv.requestPaint()
    onStateColorChanged: cv.requestPaint()

    readonly property real a0: Math.PI * 0.75          // where the ring starts (bottom left)
    readonly property real sweep: Math.PI * 1.5
    // the ring's band and the text scale with the dial (user, 2026-12-11: "the vram dial can be much smaller")
    readonly property real band: Math.max(5, size * 0.075)
    readonly property real ringR: size / 2 - band - 2
    readonly property bool small: size < 130
    readonly property real gap: 0.035                  // radians between parts
    // each part's [start, end] angle; past the card's size they are squeezed into the sweep
    readonly property var spans: {
        const tot = Math.max(scaleGb, calc.total), out = []
        let t = a0
        for (const p of parts) {
            const w = sweep * p.gb / tot
            out.push([t, t + w])
            t += w
        }
        return out
    }

    // the glass the dial sits in: a clear disc
    LiquidGlass {
        objectName: "vramDialGlass"
        anchors.fill: parent
        radius: width / 2
        capsule: true
        variant: "clear"
        // translucent (user, 2026-12-11): frosted, a light haze, the backdrop's colours showing through softly
        frostSet: 0.6
        veilSet: 0.12
        sheenSet: 0.8
        margin: 8
        hoverable: false
    }

    Canvas {
        id: cv
        anchors.fill: parent
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            const c = width / 2, r = dial.ringR
            ctx.lineCap = "butt"
            // the track: the whole card
            ctx.lineWidth = dial.band
            ctx.strokeStyle = Qt.rgba(0, 0, 0, 0.30)
            ctx.beginPath(); ctx.arc(c, c, r, dial.a0, dial.a0 + dial.sweep); ctx.stroke()
            const grow = [dial.g0, dial.g1, dial.g2]
            for (let i = 0; i < dial.spans.length; ++i) {
                const s = dial.spans[i], pc = dial.partColor(i)
                const a = s[0] + (i > 0 ? dial.gap / 2 : 0), b = s[1] - (i < dial.spans.length - 1 ? dial.gap / 2 : 0)
                if (b <= a) continue
                const w = dial.band * (1 + 0.7 * grow[i]), rr = r + dial.band * 0.25 * grow[i]
                ctx.lineWidth = w
                ctx.strokeStyle = Qt.rgba(pc.r, pc.g, pc.b, 0.92)
                ctx.beginPath(); ctx.arc(c, c, rr, a, b); ctx.stroke()
                // a glassy sheen along its outer edge
                ctx.lineWidth = Math.max(2, w * 0.22)
                ctx.strokeStyle = Qt.rgba(1, 1, 1, 0.22 + 0.18 * grow[i])
                ctx.beginPath(); ctx.arc(c, c, rr + w / 2 - ctx.lineWidth / 2, a, b); ctx.stroke()
            }
            // the card's end, a tick
            if (dial.over) {
                const e = dial.a0 + dial.sweep * dial.scaleGb / dial.calc.total
                ctx.lineWidth = 2
                ctx.strokeStyle = "#ffffff"
                ctx.beginPath(); ctx.moveTo(c + (r - dial.band) * Math.cos(e), c + (r - dial.band) * Math.sin(e))
                ctx.lineTo(c + (r + dial.band) * Math.cos(e), c + (r + dial.band) * Math.sin(e)); ctx.stroke()
            }
        }
    }

    // which part is under the pointer: by angle, on the ring's band only
    HoverHandler {
        id: hov
        onPointChanged: {
            const p = point.position, c = dial.width / 2
            const dx = p.x - c, dy = p.y - c, d = Math.sqrt(dx * dx + dy * dy)
            if (Math.abs(d - dial.ringR) > dial.band * 1.4) { dial.hovered = -1; return }
            let ang = Math.atan2(dy, dx)
            while (ang < dial.a0) ang += 2 * Math.PI
            let hit = -1
            for (let i = 0; i < dial.spans.length; ++i)
                if (ang >= dial.spans[i][0] && ang <= dial.spans[i][1]) hit = i
            dial.hovered = hit
        }
        onHoveredChanged: if (!hovered) dial.hovered = -1
    }
    HoverTip { tip: dial.hovered >= 0 ? dial.parts[dial.hovered].tip : "" }

    Column {
        anchors.centerIn: parent
        spacing: 0
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: Tr.t(dial.hovered >= 0 ? dial.parts[dial.hovered].gb.toFixed(1) : dial.calc.total.toFixed(1))
            color: dial.over && dial.hovered < 0 ? Theme.danger : Theme.fgIn(dial)
            font.family: Theme.headingFont; font.pixelSize: Math.round(dial.size * 0.23); font.weight: Font.DemiBold
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: Tr.t(dial.hovered >= 0 ? (dial.small ? dial.parts[dial.hovered].name : "GB · " + dial.parts[dial.hovered].name)
                                    : (dial.small ? "of " + dial.calc.card + " GB" : "GB of " + dial.calc.card + " GB"))
            color: Theme.fgMutedIn(dial)
            font.family: Theme.bodyFont; font.pixelSize: dial.small ? Theme.smallSize : Theme.bodySize
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            topPadding: 4
            visible: dial.hovered < 0 && !dial.small     // a small dial: the fit is said beside it
            text: Tr.t(dial.calc.fit === "over" ? "won't fit" : dial.calc.fit === "tight" ? "tight" : "fits")
            color: dial.stateColor
            font.family: Theme.bodyFont; font.pixelSize: Theme.smallSize + 1; font.weight: Font.DemiBold
            font.capitalization: Font.AllUppercase; font.letterSpacing: 1.2
        }
    }
}
