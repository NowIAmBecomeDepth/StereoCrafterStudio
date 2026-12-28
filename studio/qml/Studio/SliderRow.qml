import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Studio

// v1's labelled slider (core/ui/widgets.create_single_slider_with_label_updater):
// "Label:" right-aligned, the track, the value as text. Snaps to `step`, one
// step per wheel notch, right-click opens a box to type the value (ValueEntry;
// its Reset goes back to `defaultValue`, drawn as a tick on the track), and
// `fill` shades the track up to the knob.
//
// The value is written in the type the setting already holds: a v1 StringVar
// keeps a string ("23.0"), a DoubleVar/IntVar a number.
Item {
    id: row
    // The wheel turns this only while the page it sits on doesn't scroll, or
    // once it's been clicked (bug sweep 2026-10-09, A10): on a page taller
    // than the window, scrolling past it moved the value instead. Found once:
    // the main window's page scroller ("stageScroll") among its parents.
    property Item pageScroller: null
    readonly property bool wheelOk: !(pageScroller && pageScroller.scrollable)
    function findPageScroller() {
        for (var p = parent; p; p = p.parent)
            if (p.objectName === "stageScroll") return p
        return null
    }
    Component.onCompleted: pageScroller = findPageScroller()
    property var store: null
    property string key: ""
    property string label: ""
    property string help: ""
    property real from: 0
    property real to: 1
    property real step: 0.01
    // a value typed in the right-click box snaps to this instead (Window Size: the slider goes by 5, 97 can be typed)
    property real typedStep: step
    property int decimals: 2
    property real defaultValue: NaN
    property bool doubleClickResets: false   // a left double-click resets as well as the right-click
    property bool fill: true
    property real fillFrom: NaN       // the fill runs from this value to the knob (a centred dial: 0), else from the left
    property bool showValue: true     // off when an entry beside it shows the value
    property int labelWidth: 96
    property int valueWidth: 44
    // the name and value on a line of their own above a full-width slider (user, 2026-12-07: the theme popout's
    // dials were cut off -- "...re Brightness"): never elided, the slider as wide as the card
    property bool stacked: false
    readonly property real topLine: stacked ? Theme.bodySize + 8 : 0
    readonly property alias pressed: slider.pressed
    // Apple's wide oval knob under Liquid Glass (user, 2026-12-07, the theme popout's Adjust Glass: "a wide apple like
    // oval liquid glass style ... translucent the whole time but lift up and magnify more when grabbed and dragged like
    // the grabber for stages"), and the window's picture bent in a popup (no glass there otherwise)
    property bool ovalKnob: false
    property bool windowGlass: false
    signal moved(real value)          // every step of a drag
    signal released(real value)       // once, when let go

    readonly property var raw: store && key ? store[key] : undefined
    readonly property real value: {
        const v = Number(raw)
        return isNaN(v) ? from : Math.max(from, Math.min(to, v))
    }

    Layout.fillWidth: true
    implicitHeight: Theme.rowHeight + topLine
    implicitWidth: stacked ? 200 : labelWidth + 120 + valueWidth

    // Right-click: type the value (user, 2026-11-13); the box's Reset does what the
    // right-click did before.
    function snap(v, by) {
        const s = by || step
        return Math.max(from, Math.min(to, Math.round((v - from) / s) * s + from))
    }
    function openEntry() {
        entry.current = value
        entry.openAt(slider)
    }
    function setTyped(v) {
        v = snap(v, typedStep)
        write(v, typedStep)
        moved(v)
        released(v)
    }
    ValueEntry {
        id: entry
        from: row.from
        to: row.to
        decimals: row.decimals
        defaultValue: row.defaultValue
        onAccepted: (v) => row.setTyped(v)
        onResetAsked: { row.write(row.defaultValue); row.released(row.defaultValue) }
    }
    function write(v, by) {
        if (!store || !key) return
        v = snap(v, by)
        const text = Number(v.toFixed(Math.max(decimals, 6))).toString()
        if (typeof raw === "string") {
            // v1's StringVar held str(float): "23.0", not "23".
            store[key] = text.indexOf(".") < 0 && text.indexOf("e") < 0 ? text + ".0" : text
        } else {
            store[key] = decimals === 0 && step >= 1 ? Math.round(v) : Number(text)
        }
    }

    Text {
        id: lbl
        width: row.stacked ? row.width - row.valueWidth - 8 : row.labelWidth
        height: row.stacked ? row.topLine : parent.height
        horizontalAlignment: row.stacked ? Text.AlignLeft : Text.AlignRight
        verticalAlignment: Text.AlignVCenter
        text: Tr.t(row.label)
        color: row.enabled ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
        elide: Text.ElideLeft
    }

    Slider {
        id: slider
        x: row.stacked ? 0 : row.labelWidth + 8
        y: row.topLine
        width: row.stacked ? row.width : row.width - x - row.valueWidth - 8
        height: parent.height - row.topLine
        from: row.from
        to: row.to
        stepSize: row.step
        snapMode: Slider.SnapAlways
        wheelEnabled: row.wheelOk || activeFocus || pressed
        value: row.value
        onMoved: { row.write(value); row.moved(value) }
        // doubleClickResets (user, 2026-10-11: Preview Brightness): a second press within the
        // double-click time resets on its release. Watched here, not by a TapHandler -- the
        // slider's own grab of the press cancelled the handler's double tap.
        objectName: "rowSlider"
        property double lastPress: 0
        property bool resetOnRelease: false
        onPressedChanged: {
            if (pressed) {
                const now = Date.now()
                resetOnRelease = row.doubleClickResets && !isNaN(row.defaultValue)
                                 && now - lastPress <= Qt.styleHints.mouseDoubleClickInterval
                lastPress = resetOnRelease ? 0 : now
            } else if (resetOnRelease) {
                resetOnRelease = false
                row.write(row.defaultValue)
                row.released(row.defaultValue)
            } else {
                row.released(value)
            }
        }

        background: Item {
            id: trackItem
            x: slider.leftPadding
            // Under Liquid Glass (user, 2026-12-04: "add the glass textures to the theme sliders"): a groove of
            // glass sunk into the card -- shaded at its top, lit along its bottom lip -- and the fill a glass rod in
            // the accent, a bright line along its top and shade below (as the dials' arc)
            readonly property bool glassy: Theme.liquid
            y: slider.topPadding + slider.availableHeight / 2 - height / 2
            width: slider.availableWidth
            height: glassy ? 6 : 4
            Rectangle {
                objectName: "sliderTrough"
                anchors.fill: parent
                radius: height / 2
                color: trackItem.glassy ? Theme.alpha("#000000", Theme.isDark ? 0.32 : 0.14) : Theme.trough
                border.width: trackItem.glassy ? 1 : 0
                border.color: Theme.alpha("#ffffff", Theme.isDark ? 0.10 : 0.45)
                Rectangle {
                    objectName: "sliderTroughGlass"
                    visible: trackItem.glassy
                    anchors.fill: parent
                    radius: parent.radius
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: Theme.alpha("#000000", 0.35) }
                        GradientStop { position: 0.5; color: "transparent" }
                        GradientStop { position: 1.0; color: Theme.alpha("#ffffff", 0.12) }
                    }
                }
            }
            Rectangle {
                visible: row.fill
                readonly property real origin: isNaN(row.fillFrom) || row.to === row.from ? 0
                                               : Math.max(0, Math.min(1, (row.fillFrom - row.from) / (row.to - row.from)))
                x: Math.min(origin, slider.visualPosition) * parent.width
                width: Math.abs(slider.visualPosition - origin) * parent.width
                height: parent.height
                radius: height / 2
                color: !row.enabled ? Theme.alpha(Theme.accent, 0.4) : Theme.glassAccent ? "transparent" : Theme.accent
                GlassFill { visible: Theme.glassAccent && row.enabled; radius: parent.radius; strength: 0.7; blurred: false }   // too thin to show a blur
                Rectangle {
                    objectName: "sliderFillGlass"
                    visible: trackItem.glassy && row.enabled && !Theme.glassAccent
                    anchors.fill: parent
                    radius: parent.radius
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: Theme.alpha("#ffffff", 0.6) }
                        GradientStop { position: 0.35; color: Theme.alpha("#ffffff", 0.12) }
                        GradientStop { position: 0.6; color: "transparent" }
                        GradientStop { position: 1.0; color: Theme.alpha("#000000", 0.22) }
                    }
                }
                Behavior on width { enabled: !slider.pressed; NumberAnimation { duration: Theme.dur(140) } }
            }
            // The default, as v1 marks it: a small tick through the track.
            Rectangle {
                visible: !isNaN(row.defaultValue) && row.to !== row.from
                x: (row.defaultValue - row.from) / (row.to - row.from) * parent.width - 1
                y: -3
                width: 2
                height: parent.height + 6
                radius: 1
                color: Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
            }
        }
        // A tall, narrow knob (user's choice, like v1's) rather than a disc. Under Liquid Glass (user,
        // 2026-12-03) a small capsule of clear glass that magnifies the track under it -- the track drawn into
        // trackSrc and bent through it, as the stage key bends the tab labels; still unless it moves
        ShaderEffectSource {
            id: trackSrc
            sourceItem: Theme.liquid ? trackItem : null
            hideSource: false
            visible: false
        }
        handle: Rectangle {
            id: knob
            readonly property bool lens: knobGlass.visible
            readonly property bool oval: row.ovalKnob && lens
            // lifted the moment it is grabbed, as the stage key (eased in; none while a job runs)
            property real lift: oval && slider.pressed && !Theme.calm ? 1 : 0
            Behavior on lift { NumberAnimation { duration: Theme.dur(160); easing.type: Easing.OutCubic } }
            x: slider.leftPadding + slider.visualPosition * (slider.availableWidth - width)
            y: slider.topPadding + slider.availableHeight / 2 - height / 2
            width: oval ? 40 : lens ? 26 : 8
            height: oval ? 24 : lens ? 16 : 18
            radius: lens ? height / 2 : 3
            color: lens ? "transparent" : row.enabled ? Theme.knob : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
            border.width: lens ? 0 : 2
            border.color: row.enabled ? Theme.accent : Theme.border
            LiquidGlass {
                id: knobGlass
                objectName: "sliderKnobGlass"
                bendScale: 1                // over the track's text: the Bend dial leaves it
                z: -1
                variant: "clear"
                capsule: true
                // grabbed, it is clear glass: no white haze, no ink guard (user, 2026-12-04: "the grabbable glass
                // should be not tinted")
                veilSet: 0
                inkGuard: 0
                margin: 6
                hoverable: false
                pressed: slider.pressed && !knob.oval      // the oval lifts instead (the press bend flooded it with the fill)
                useWindow: row.windowGlass
                // the oval: a little frost at rest, see-through all the time; grabbed, it lifts -- a deeper shadow,
                // more magnify, a wider rounder rim with the stage key's colour fringes
                frostSet: knob.oval ? 0.2 : -1
                shadowSet: knob.oval ? 0.25 + 0.5 * knob.lift : -1
                magnify: (knob.oval ? 0.22 + 0.2 * knob.lift : 0.3)
                bevel: knob.oval ? look.bevel + 6 * knob.lift : look.bevel
                curve: knob.oval ? (look.curve + 0.3 * knob.lift) : look.curve
                dispersion: knob.oval ? look.dispersion + 0.08 * knob.lift : look.dispersion
                overlaySource: Theme.liquid ? trackSrc : null
                overlayItem: Theme.liquid ? trackItem : null
            }
            // the solid knob only off glass: under Liquid Glass the knob is the lens at rest too (user, 2026-12-05:
            // "make the sliders and dials glass always without grabbing it")
            Rectangle {
                objectName: "sliderKnobFace"
                visible: false
                anchors.fill: parent
                radius: height / 2
                color: row.enabled ? Theme.knob : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
                opacity: slider.pressed ? 0 : 1
                Behavior on opacity { NumberAnimation { duration: Theme.dur(opacity < 0.5 ? 520 : 120); easing.type: Easing.InQuint } }
            }
            scale: oval ? 1 + 0.25 * lift + (hh.hovered && !slider.pressed ? 0.04 : 0)
                        : slider.pressed ? 1.15 : (hh.hovered ? 1.08 : 1)
            Behavior on scale { NumberAnimation { duration: Theme.dur(120) } }
            // dragged under Liquid Glass, the lens stretches along the drag with its speed and eases back when it stops
            // (user, 2026-12-07, after liquidglass.onemorethink.dev: their slider's motionStretch); never during a job
            property real lastX: x
            property real speed: 0
            onXChanged: {
                // not the oval (user, 2026-12-07: "when i slide them back and forth they jump up and down" -- the speed
                // swung 0..1 with each jerk of the pointer, its height pumping); it lifts, as the stage key
                if (lens && !oval && slider.pressed && !Theme.calm) {
                    speed = Math.min(1, speed * 0.6 + Math.min(1, Math.abs(x - lastX) / 14) * 0.4)
                    settle.restart()
                }
                lastX = x
            }
            Timer { id: settle; interval: 80; onTriggered: knob.speed = 0 }
            Behavior on speed { NumberAnimation { duration: Theme.dur(110); easing.type: Easing.OutCubic } }
            // by the knob's id: `parent` inside a Scale is not the knob (it gave NaN -- the knob drawn nowhere)
            transform: Scale {
                origin.x: knob.width / 2; origin.y: knob.height / 2
                xScale: 1 + 0.35 * knob.speed; yScale: 1 - 0.08 * knob.speed
            }
            Behavior on x { enabled: !slider.pressed; NumberAnimation { duration: Theme.dur(140) } }
            HoverHandler { id: hh }
        }
        // a MouseArea, not a TapHandler: the Slider took the right press too and moved to it
        MouseArea {
            anchors.fill: parent
            z: 10
            acceptedButtons: Qt.RightButton
            onPressed: (m) => { m.accepted = true; row.openEntry() }
        }
    }

    // the label's painted text (right-aligned in its column), for the tooltip
    Item {
        id: lblHit
        x: row.stacked ? 0 : lbl.width - width
        width: Math.min(lbl.contentWidth, lbl.width)
        height: lbl.height
    }
    Text {
        id: valueText
        visible: row.showValue
        x: row.width - row.valueWidth
        width: row.valueWidth
        height: row.stacked ? row.topLine : parent.height
        verticalAlignment: Text.AlignVCenter
        horizontalAlignment: row.stacked ? Text.AlignRight : Text.AlignLeft
        text: Tr.t(row.value.toFixed(row.decimals))
        color: row.enabled ? Theme.fgIn(typeof parent !== "undefined" ? parent : null) : Theme.fgFaintIn(typeof parent !== "undefined" ? parent : null)
        font.family: Theme.bodyFont
        font.pixelSize: Theme.bodySize
        font.features: { "tnum": 1 }
    }

    HoverTip { tip: row.help; hotItems: [lblHit, slider, valueText]; held: slider.pressed }
}
