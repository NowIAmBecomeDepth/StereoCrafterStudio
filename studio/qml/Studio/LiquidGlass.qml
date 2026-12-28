import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window
import Studio

// Liquid Glass (user, 2026-11-29; built in prototypes/liquid_glass_lab): one slab of refractive glass, filling
// its parent, over the backdrop Studio draws under Liquid Glass (Theme.liquidBackdrop). Its rim bends what is
// behind like a convex lens, the whole top bows lines a little, red and blue split at the rim, a blurred copy
// frosts it, and the theme's tint lies over the middle so text on it reads (shaders/liquid_glass.frag).
//
// It reacts to the pointer -- a highlight follows it round the rim; a press (`pressed`, the owner's) bends
// harder and springs back -- but only while no job runs: under Theme.calm it is still, follows nothing and
// asks for no frame of its own. Where it sits on the backdrop is read just before each frame Qt draws anyway
// (afterAnimating), so a sliding page or a reflowing layout keeps it in register without extra frames.
Item {
    id: g
    objectName: "liquidGlass"
    anchors.fill: parent
    property bool active: true
    // useWindow: bend the window as drawn (Theme.liquidPage*) instead of the backdrop -- the tooltips, which float
    // over sections; and they live in popups by nature, so the popup rule below is not theirs
    property bool useWindow: false
    // a tool window's own backdrop (GlassBackdrop, the window's `glassBackdrop`): Fill Reach, Detect Text and
    // Grain Match are windows of their own, and Main's backdrop isn't behind them
    // ...or one handed in (user, 2026-12-14: Auto Mode's panels bend the movie's frame, Liquid Glass or not): an
    // item with `sharp` and `soft` copies of itself, as GlassBackdrop has; the glass shows with Theme.liquid off too
    property Item backdropItem: null
    readonly property Item ownBackdrop: backdropItem ? backdropItem
                                        : g.Window.window && g.Window.window.glassBackdrop !== undefined
                                        ? g.Window.window.glassBackdrop : null
    // A control in a popup whose card is glass itself (GlassPopupBack: Encoding Settings, the folder browser, a
    // prompt; user, 2026-12-05: "encoding options still looks flat ... the dropdowns and buttons"): its glass bends
    // the window's picture, as the card's own -- found when it is placed, as inPopup
    property bool inGlassPopup: false
    readonly property bool viaWindow: useWindow || inGlassPopup
    // ...the window's picture is Studio's own: in another window (the controls window, Fill Reach, Detect Text) it
    // can't be drawn and came out black (user, 2026-12-26: "popups and dropdowns are black"). Popups there bend that
    // window's own backdrop; with none, no glass: the owner's solid card shows
    readonly property bool elsewhere: viaWindow && !!Theme.liquidPageItem && !!g.Window.window
                                      && Theme.liquidPageItem.Window.window !== g.Window.window
    readonly property bool viaPage: viaWindow && !elsewhere
    readonly property Item target: viaPage ? Theme.liquidPageItem : ownBackdrop ? ownBackdrop : elsewhere ? null : Theme.liquidBackdrop
    // a window that wants none (the headset's controls: its copy lies on a pane of glass there)
    readonly property bool plain: !!g.Window.window && g.Window.window.plainGlass === true
    visible: active && !plain && (Theme.liquid || !!backdropItem)
             && (viaPage ? !!Theme.liquidPageSharp : ownBackdrop ? !!ownBackdrop.sharp : !elsewhere && !!Theme.liquidSharp)
             && (viaWindow || !inPopup)
    // Inside a popup (Settings, Encoding Options, a dropdown's list): no glass -- it would show the window's
    // backdrop through the popup's solid face. Found the first time it is placed (a popup's items join the
    // window's overlay when it opens); the owner shows its solid colour then (it reads `visible`).
    property bool inPopup: false
    function underOverlay() {
        const ov = g.Overlay.overlay
        for (let p = g.parent; p; p = p.parent) if (p === ov) return true
        return false
    }

    // which kind of glass: "regular" (a section), "clear" (the stage key), "accent" (a filled button) --
    // Theme.liquidLookFor gives its numbers for the look picked (Lab / Apple)
    property string variant: "regular"
    // a field inside a sunk section (Section.sunk, the folder sections; user, 2026-12-04) is raised instead
    readonly property bool inWell: {
        if (variant !== "field") return false
        for (let p = g.parent; p; p = p.parent) if (p.sunk === true) return true
        return false
    }
    readonly property var look: Theme.liquidLookFor(inWell ? "fieldRaised" : variant)
    property real radius: 12
    // lifted (user, 2026-12-20): a look with lift numbers (the sections') is flat at rest and, while its owner holds
    // it (`pressed`: a GlassPull drag), eases to the lifted rim, lens and magnify -- 120 ms, none under Theme.calm
    readonly property bool liftable: look.liftCurve !== undefined
    property real liftAmt: liftable && pressed && !Theme.calm ? 1 : 0
    Behavior on liftAmt { NumberAnimation { duration: Theme.dur(120); easing.type: Easing.OutCubic } }
    property real bevel: liftable ? look.bevel + (look.liftBevel - look.bevel) * liftAmt : look.bevel
    // the Glass page's Bend dial scales every glass's bend; its Tint dial + colour tint the sections. Not the
    // thumbs and knobs that slide over text (user, 2026-12-07: "the i and 10 bit preset slider glass heavily
    // distorts the text when the bend setting is turned up ... bend but still be readable"): they set bendScale 1
    property real bendScale: Theme.liquidBend
    property real refraction: look.refraction * bendScale
    property real curve: (look.curve + (liftable ? look.liftCurve * liftAmt : 0)) * bendScale
    property real magnify: (look.magnify + (liftable ? look.liftMagnify * liftAmt : 0)) * bendScale
    property real dispersion: look.dispersion   // red / blue split at the rim (an owner's own: a key's fringes)
    // the sunk folder sections are sections too: the dials' tint, frost and text guard, no dimmer than the rest
    readonly property bool sectionGlass: variant === "regular" || variant === "well"
    // the sections: the Tint dial, left of centre toward black, right toward white
    property color tint: sectionGlass ? (Theme.liquidTint < 0 ? "#000000" : Theme.liquidTint > 0 ? "#ffffff"
                                         : Theme.liquidNeutral)
                         : look.white ? "#ffffff" : Theme.liquidNeutral     // the theme gives only the accent
    property real tintAmount: sectionGlass ? Math.abs(Theme.liquidTint) : look.tintAmount
    property real light: look.light
    property real recess: look.recess !== undefined ? look.recess : 0   // sunk in (the fields), not raised
    // a capsule: the ends fully round, whatever the look's corners (the floating action bar)
    property bool capsule: false
    // text never fights the backdrop: the flat top calmed under it, kept dark under light text and light
    // under dark text (the look's calmText; none in the Apple look -- its Calm Behind Text switch went with the
    // Lab look, 2026-12-03)
    property real calmText: look.calmText
    property real frostSet: -1             // an owner's own frost (0..1), over the look's and the dials
    property color ink: Theme.fgIn(typeof parent !== "undefined" ? parent : null)                       // the text on this glass
    // the glass kept dark under light text, light under dark text, whatever the backdrop (user, 2026-12-03)
    property real inkGuard: sectionGlass ? Theme.liquidInkGuard : 1   // the sections': the Glass page's Text Guard
    readonly property bool inkLight: 0.2126 * ink.r + 0.7152 * ink.g + 0.0722 * ink.b > 0.5
    property real margin: 0                // room round it for its shadow; 0 (none) where the owner clips
    property real shadowSet: -1            // an owner's own shadow strength (0..1), over the look's
    property real veilSet: -1              // an owner's own white haze (0..0.4), over the look's
    property real sheenSet: -1             // an owner's own rim sheen (0..1), over the look's
    property bool hoverable: true          // a highlight follows the pointer
    property bool pressed: false           // the owner's press (a button): bends harder
    readonly property alias hovered: hov.hovered

    property real hoverAmt: hoverable && hov.hovered && !Theme.calm ? 1 : 0
    Behavior on hoverAmt { NumberAnimation { duration: Theme.dur(260); easing.type: Easing.OutCubic } }
    property real pressAmt: pressed && !Theme.calm ? 1 : 0
    Behavior on pressAmt { enabled: !Theme.calm; SpringAnimation { spring: 4.0; damping: 0.22; epsilon: 0.005 } }
    property point mouse: Qt.point(-9999, -9999)
    // something on the backdrop under this glass to bend with it (the stage key: the tab labels): the
    // ShaderEffectSource of it, and the item itself (where it sits)
    property var overlaySource: null
    property real overlayBend: 1           // how much it bends with the backdrop (a key: its motion, 0 at rest)
    property Item overlayItem: null
    property point overlayOrigin: Qt.point(0, 0)
    property size overlaySize: Qt.size(1, 1)
    // a look may round the corners its own way (the Apple look's sections: 35); owners that set a capsule keep it
    property real cornerSet: -1            // an owner's own corners, over the look's (the folder browser's slabs)
    readonly property real shapeRadius: capsule ? height / 2 : cornerSet >= 0 ? cornerSet
                                        : look.cornerRadius !== undefined ? look.cornerRadius : radius

    // where it sits on the backdrop, and at what scale (UI Scale, a button's own spring)
    property point origin: Qt.point(0, 0)
    property real pscale: 1
    function place() {
        const b = g.target
        if (!b || !visible) return
        if (!useWindow && !inGlassPopup && underOverlay()) {
            // the popup's own item (the overlay's child): a GlassPopupBack among its children is a glass card
            const ov = g.Overlay.overlay
            let pi = g.parent
            while (pi && pi.parent && pi.parent !== ov) pi = pi.parent
            const glassCard = !!pi && pi.children.some(c => c !== g && c.glassName !== undefined && c.glassy !== undefined)
            if (glassCard) inGlassPopup = true
            else { inPopup = true; return }
        }
        const o = fx.mapToItem(b, 0, 0), e = fx.mapToItem(b, 1, 0)
        const s = Math.hypot(e.x - o.x, e.y - o.y)
        if (o.x !== origin.x || o.y !== origin.y) origin = Qt.point(o.x, o.y)
        if (Math.abs(s - pscale) > 1e-4) pscale = s
        if (overlayItem) {
            const a = overlayItem.mapToItem(b, 0, 0), c = overlayItem.mapToItem(b, overlayItem.width, overlayItem.height)
            if (a.x !== overlayOrigin.x || a.y !== overlayOrigin.y) overlayOrigin = Qt.point(a.x, a.y)
            const w = c.x - a.x, h = c.y - a.y
            if (w !== overlaySize.width || h !== overlaySize.height) overlaySize = Qt.size(w, h)
        }
    }
    Connections {
        // switched by `enabled`, never by the target: the target set again inside a visibility change crashed Qt
        // (QQmlConnections::connectSignalsToMethods, glass turned on over the Depth Map Editor; 2026-12-28)
        target: g.Window.window
        enabled: g.visible
        function onAfterAnimating() { g.place() }
    }
    onVisibleChanged: place()
    Component.onCompleted: place()

    ShaderEffect {
        id: fx
        x: -g.margin
        y: -g.margin
        width: g.width + 2 * g.margin
        height: g.height + 2 * g.margin
        property var source: g.viaPage ? Theme.liquidPageSharp : g.ownBackdrop ? g.ownBackdrop.sharp : Theme.liquidSharp
        property var blurred: g.viaPage ? Theme.liquidPageSoft : g.ownBackdrop ? g.ownBackdrop.soft : Theme.liquidSoft
        property size itemSize: Qt.size(width, height)
        property point srcOrigin: g.origin
        property size srcSize: g.target ? Qt.size(Math.max(1, g.target.width), Math.max(1, g.target.height))
                                        : Qt.size(1, 1)
        property point mouse: Qt.point(g.mouse.x + g.margin, g.mouse.y + g.margin)
        property real pscale: g.pscale
        property real margin: g.margin
        property real radius: g.shapeRadius
        property var overlay: g.overlaySource || (g.viaPage ? Theme.liquidPageSharp : g.ownBackdrop ? g.ownBackdrop.sharp : Theme.liquidSharp)
        property point overlayOrigin: g.overlayOrigin
        property size overlaySize: g.overlaySize
        property real overlayOn: g.overlaySource ? 1 : 0
        property real overlayBend: g.overlayBend
        property real inkGuard: g.inkGuard
        property real recess: g.recess
        property real recessDim: g.look.recessDim !== undefined ? g.look.recessDim : 1
        property real sheen: g.sheenSet >= 0 ? g.sheenSet : g.look.sheen !== undefined ? g.look.sheen : 0
        property real bevel: g.bevel
        property real refraction: g.refraction
        property real dispersion: g.dispersion
        // the sections and preview panels: the Glass page's Frost dial; the key and buttons keep their look's
        property real frost: g.frostSet >= 0 ? g.frostSet
                             : g.sectionGlass ? Theme.liquidFrost
                             : g.look.frost
        property real lightAngle: g.look.lightAngle
        property real light: g.light
        property real tintAmount: g.tintAmount
        property real shadow: g.margin > 0 ? (g.shadowSet >= 0 ? g.shadowSet : g.look.shadow) : 0
        property real hover: g.hoverAmt
        property real press: g.pressAmt
        property real curve: g.curve
        property real magnify: g.magnify
        property real calmText: g.calmText
        property real rimPower: g.look.rimPower
        property real rimGather: g.look.rimGather
        property real shade: g.look.shade
        property real veil: g.veilSet >= 0 ? g.veilSet : g.look.veil
        property real inkLight: g.inkLight ? 1 : 0
        property color tint: g.tint
        property real vibrance: Theme.liquidVibrance
        property real edgeByTone: Theme.liquidEdgeByTone
        fragmentShader: "shaders/liquid_glass.frag.qsb"
    }

    // on the owner, not on this item: the glass lies under the owner's controls, and a control under the
    // pointer keeps hover from items below it -- the owner, their parent, still gets it (anchors.fill: the
    // owner's points are this item's)
    HoverHandler {
        id: hov
        parent: g.parent
        enabled: g.hoverable && g.visible
        onPointChanged: if (!Theme.calm) g.mouse = point.position
    }
}
