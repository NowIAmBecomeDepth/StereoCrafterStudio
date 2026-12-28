pragma Singleton
import QtQuick

// One palette and one type system for the whole window.
//
// Palettes are Studio's own (core/ui/theme_manager.THEMES, through Shell),
// and every colour eases to the next palette instead of snapping. Type
// follows v1's core/ui/app_fonts.py role for role: Bahnschrift SemiBold caps
// for headings, Poppins for body (v1: Oxanium; the user's pick for v2,
// 2026-09-26), Cal Sans caps for buttons, Bahnschrift caps
// for tabs.
Item {
    id: theme

    readonly property bool hasShell: typeof Shell !== "undefined" && Shell !== null
    readonly property var palettes: hasShell ? Shell.palettes : [fallback]
    readonly property var fallback: ({
        name: "Graphite", isDark: true, bg: "#2b2b2b", fg: "#ffffff", surface: "#3d3e40",
        field: "#3c3c3c", trough: "#28292b", accent: "#6ea8fe", accentInk: "#6ea8fe", accentFg: "#101010",
        outline: "#6ea8fe"
    })
    property int index: hasShell ? Shell.paletteIndex : 0
    function setPalette(i) { if (hasShell) Shell.paletteIndex = i; else index = i }
    readonly property var p: palettes[Math.max(0, Math.min(index, palettes.length - 1))]
    readonly property string name: p.name
    // Auto Text Colour (user, 2026-12-03: "if the background is too light studio should automatically change the
    // text to dark"): under Liquid Glass, a dark palette over a light backdrop takes dark text on light surfaces
    // (and a light palette over a dark one the reverse) -- `q` is the palette in use, `p` the one picked
    readonly property bool isDark: inkFlipped ? !p.isDark : p.isDark
    readonly property var lightInk: ({ bg: "#f3f3f5", fg: "#141414", surface: "#ffffff", field: "#ffffff", trough: "#e2e2e6" })
    readonly property var q: inkFlipped ? (p.isDark ? lightInk : fallback) : p

    // ---- motion -----------------------------------------------------------
    // Every animation's duration goes through here. Normal speed only: the
    // View > Motion menu (slow x5 / off) is gone (user, 2026-09-26).
    // While a job runs (calm) every transition is instant: a progress update
    // is then one redraw, not the ~20 a second its easing drew (the rolling
    // numbers, the sliding status line, the bar easing on). With the card full
    // each redraw makes Windows swap the window's video memory against the
    // job's: DepthCrafter ran 28% slower with the window up than minimised
    // (2026-09-27).
    function dur(ms) { return calm ? 0 : ms }
    // True while any stage runs a job (Main binds it). Qt Quick draws on the
    // GPU the job runs on, and Windows time-slices drawing against CUDA: the
    // busy indicators' continuous animation (a redraw every monitor refresh)
    // cost Inpainting 8% (2.82 -> 3.06 s/it, measured; v1's Tk draws on the
    // CPU). Calm, they tick a few times a second instead: 2.85 with none.
    property bool calm: false
    // The accent as frosted glass (GlassFill) instead of solid: Auto Convert's Cinema mode turns it on while
    // it shows (user, 2026-11-16); Studio's own pages keep the solid accent.
    property bool glassAccent: false
    // what that glass blurs: the item drawn behind everything (the mode's frame); null = the tint alone
    property Item glassBackdrop: null
    // The job running is Splatting's or Merging's (Main binds it): not heavy on
    // the GPU, so what the user moves by hand -- the clip lists' scroll glide --
    // may still animate (user, 2026-10-05). Everything else stays on dur().
    property bool lightJob: false
    function durLight(ms) { return calm && !lightJob ? 0 : ms }
    // Modal dialogs open (Settings, prompts, Encoding, text pages). Pointer
    // handlers on the page under them -- the previews' click-to-flip, their
    // wheel zoom, the clip lists' rows -- still received clicks THROUGH a
    // modal popup (user, 2026-09-27: picking a theme also flipped the
    // preview); they check modalOpen. Each modal popup counts itself in.
    property int modals: 0
    readonly property bool modalOpen: modals > 0
    // The toast stack (ToastHost sets it): Glasses-Free 3D cuts holes for toasts over the preview
    property Item toastHost: null
    readonly property int calmTickMs: 125

    // ---- type (v1 app_fonts roles) -----------------------------------------
    readonly property var fonts: hasShell ? Shell.fonts : ({})
    // Liquid Glass's Apple look sets everything in Apple-style type (user, 2026-11-29): Inter, or Segoe UI
    // Variable, in the words' own case -- no caps -- the way Apple's controls read
    readonly property bool appleType: liquid          // Liquid Glass's (Apple-style) type
    readonly property string headingFont: appleType ? (fonts.appleDisplay || "Segoe UI") : (fonts.heading || "Segoe UI")
    // Poppins, Cal Sans and Oxanium have no Cyrillic: Inter in those languages
    readonly property bool interType: appleType || Tr.needsInter
    readonly property string bodyFont: interType ? (fonts.apple || "Segoe UI") : (fonts.body || "Segoe UI")
    readonly property string buttonFont: interType ? (fonts.apple || "Segoe UI") : (fonts.button || "Segoe UI")
    readonly property string tabFont: appleType ? (fonts.apple || "Segoe UI") : (fonts.tab || "Segoe UI")
    // the stage and sub-stage tabs keep the face they have off Liquid Glass, in every look (user, 2026-12-03)
    readonly property string stageTabFont: fonts.tab || "Segoe UI"
    // the running job's numbers -- the ring and the rate -- in Inter in every look (user, 2026-11-29)
    readonly property string progressFont: fonts.progress || bodyFont
    readonly property string iconFont: fonts.icons || "Segoe MDL2 Assets"
    readonly property string monoFont: fonts.mono || "Consolas"
    readonly property int headingSize: 15
    // The sections' titles (Section, FoldSection). Under Liquid Glass (user, 2026-12-04, picked in
    // prototypes/font_tryout): Red Hat Display at its heaviest, 17 px, tracked 1.7, set to the right 8 px in;
    // the other looks keep the heading font as it was. wght set straight on the variable font.
    readonly property bool liquidTitles: liquid
    readonly property string sectionTitleFont: headingFont
    // Liquid Glass: the section titles as the caption's name (TitleBar's titleName) -- the heading face,
    // DemiBold, 13 px, tracked 2.5, in capitals, flush left with the divider (user, 2026-12-05, after Red Hat Display and
    // Darker Grotesque from prototypes/font_tryout didn't stay: "whats the font used on the stereocrafter studio
    // text ... lets try that"); Right puts it at the right, Inset in from that side
    readonly property int sectionTitleSize: liquidTitles ? 13 : headingSize
    readonly property int sectionTitleWeight: Font.DemiBold
    readonly property real sectionTitleSpacing: liquidTitles ? 2.5 : 0.4
    readonly property var sectionTitleAxes: ({})
    readonly property bool sectionTitleCaps: liquidTitles
    readonly property bool sectionTitleRight: false
    readonly property int sectionTitleInset: 0     // (user, 2026-12-05: "offset back to 0 so its aligned with the end of the divider line")
    readonly property int bodySize: 13
    readonly property int smallSize: 11
    readonly property int buttonSize: 13
    readonly property int tabSize: 13

    // ---- density ------------------------------------------------------------
    // Pages never scroll: every stage has to fit its settings in the window.
    // These are the numbers that budget is made of.
    readonly property int rowHeight: 28       // one setting (v1's entry height)
    readonly property int rowGap: 4           // between settings
    readonly property int sectionPad: 10      // inside a section, top/bottom
    // inside a section, left/right: further in under Liquid Glass's Apple look, whose corners are round
    // (35) -- the headings and the first column touched the curve (user, 2026-12-03)
    readonly property int sectionInset: liquid ? 24 : 14
    // a section's corners as drawn: Liquid Glass rounds them to 35 (the "regular" look's cornerRadius), else 12 --
    // what sits in a section rounds to match (the path boxes; user, 2026-12-03: "the mismatched corner shapes")
    readonly property int sectionRadius: liquid ? 35 : 12
    // between sections: wider under Liquid Glass, the backdrop showing between floating cards (user, 2026-12-03)
    readonly property int gap: liquid ? 14 : 10
    // what sits inside a section rounds concentrically with it (user, 2026-12-03: "corners that nest"): the
    // section's corner less its inset -- 11 under Liquid Glass; the fields' own 7 otherwise
    readonly property int innerRadius: liquid ? sectionRadius - sectionInset : 7

    function headingText(t) { return appleType ? Tr.t(String(t)) : Tr.t(String(t)).toUpperCase() }
    // stage + sub-tab names in capitals in every look, the Apple one too (user, 2026-12-03)
    function tabText(t) { return Tr.t(String(t)).toUpperCase() }
    // Caps with a double gap between words: in caps, and in a face as tight
    // as Cal Sans, one space let "BROWSE FOLDER" read as one word (v1).
    function buttonText(t) { return appleType ? Tr.t(String(t)) : Tr.t(String(t)).toUpperCase().split(" ").join("  ") }

    // ---- colour -----------------------------------------------------------
    readonly property int fadeMs: dur(520)

    property color bg: q.bg
    property color fg: q.fg
    property color surface: q.surface
    property color field: q.field
    property color trough: q.trough
    // under Liquid Glass the Themes page's colour wheel picks the accent (Shell.liquidAccent; "" the theme's own)
    property string liquidAccent: ""          // Main: Shell.liquidAccent
    readonly property bool ownAccent: liquid && /^#[0-9a-fA-F]{6}$/.test(liquidAccent)
    function lumaOf(c) { return 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b }
    property color accent: ownAccent ? liquidAccent : p.accent
    // the clip lists' row bars (Upcoming Jobs): fill and empty track -- True Black's own
    property color listFill: ownAccent ? liquidAccent : p.listFill || p.accent
    property color listTrack: inkFlipped ? q.trough : (p.listTrack || p.trough)
    property color accentInk: ownAccent ? liquidAccent : p.accentInk
    // what sits on the wheel's accent: dark ink on a light one, white on a dark one
    property color accentFg: ownAccent ? (lumaOf(Qt.color(liquidAccent)) > 0.5 ? "#101010" : "#ffffff") : p.accentFg
    // View > Show Section Outlines (v1): a 1px line round every section in
    // the palette's outline colour; off, none at all.
    readonly property bool outlines: hasShell ? Shell.sectionOutlines : true
    property color outline: ownAccent ? liquidAccent : p.outline || p.accent
    // One SCREEN pixel, in page units (user, 2026-09-27: thinner). 1 logical
    // px was 1.5 physical at 150% Windows scaling -- drawn as a soft 2 px
    // line. Main sets `hairline` from the screen's pixel ratio and the UI
    // Scale zoom; 1 until it does.
    property real hairline: 1
    readonly property real outlineWidth: outlines ? hairline : 0
    property color success: isDark ? "#3fb950" : "#1f883d"
    property color warning: isDark ? "#e3b341" : "#9a6700"
    property color danger: isDark ? "#f85149" : "#cf222e"
    // Auto Convert's scene strip, one colour a stage (user, 2026-11-16), always over the dark foot of a film
    // frame -- so the same in every palette. Corrected 2026-11-17: the maroon and the blue were too dark to
    // read on black (contrast under 2:1); each is now at least 4.5:1 against it and apart from the others.
    readonly property var strip: ({ waiting: Qt.rgba(1, 1, 1, 0.16), depth: "#e6e6e6", splat: "#5296f2",
                                    inpaint: "#e0708c", merge: "#4cc474" })

    Behavior on bg { ColorAnimation { duration: theme.fadeMs; easing.type: Easing.InOutQuad } }
    Behavior on fg { ColorAnimation { duration: theme.fadeMs; easing.type: Easing.InOutQuad } }
    Behavior on surface { ColorAnimation { duration: theme.fadeMs; easing.type: Easing.InOutQuad } }
    Behavior on field { ColorAnimation { duration: theme.fadeMs; easing.type: Easing.InOutQuad } }
    Behavior on trough { ColorAnimation { duration: theme.fadeMs; easing.type: Easing.InOutQuad } }
    Behavior on accent { ColorAnimation { duration: theme.fadeMs; easing.type: Easing.InOutQuad } }
    Behavior on accentInk { ColorAnimation { duration: theme.fadeMs; easing.type: Easing.InOutQuad } }
    Behavior on accentFg { ColorAnimation { duration: theme.fadeMs; easing.type: Easing.InOutQuad } }
    Behavior on outline { ColorAnimation { duration: theme.fadeMs; easing.type: Easing.InOutQuad } }
    Behavior on success { ColorAnimation { duration: theme.fadeMs } }
    Behavior on warning { ColorAnimation { duration: theme.fadeMs } }
    Behavior on danger { ColorAnimation { duration: theme.fadeMs } }

    // Light palettes over glass (user, 2026-10-01): muted / faint text was the
    // ink at 66% / 40% alpha, so below ~60% opacity the bright backdrop showed
    // through the letters and washed them out (grey letters with a thin light
    // rim). It is opaque ink mixed with the section colour instead -- the same
    // tone when solid -- and on light palettes darker the more backdrop shows
    // (seeThrough); disabled controls fade less with it (dim).
    readonly property real seeThrough: isDark ? 0 : glass * (1 - groundKeep)
    // Under Liquid Glass the section colour is not what lies under the text (the glass is), so muted and
    // faint ink is the text's own colour, thinned -- mixed with the surface it came out a dim brown on blue
    // glass (user, 2026-12-03: "hard to see here")
    // under Liquid Glass the secondary text takes a little of the backdrop's own hue, at the ink's lightness
    // (user, 2026-12-03: finishing touches -- "a faint tint from what's behind it, instead of a flat grey")
    readonly property color fgMuted: liquid ? alpha(mix(fg, vibrantFor(fg), 0.35), 0.78) : mix(surface, fg, 0.66 + 0.30 * seeThrough)
    readonly property color fgFaint: liquid ? alpha(mix(fg, vibrantFor(fg), 0.45), 0.55) : mix(surface, fg, 0.40 + 0.50 * seeThrough)
    // a disabled control's opacity `a`, raised on light glass
    // ...and a disabled control fades less there: at 40 % it was lost against the glass
    function dim(a) { return liquid ? a + (1 - a) * 0.35 : a + (1 - a) * 0.8 * seeThrough }
    readonly property color border: alpha(fg, 0.10)
    readonly property color borderStrong: alpha(fg, 0.24)
    readonly property color hover: alpha(fg, 0.06)
    readonly property color knob: isDark ? "#f2f2f2" : "#ffffff"
    // the accent is light (white): what sits on it takes the dark ink (accentFg)
    readonly property bool accentLight: ownAccent ? lumaOf(Qt.color(liquidAccent)) > 0.5 : Qt.colorEqual(p.accentFg, "#101010")
    // the unfilled arc of a round slider (DialField): grey on dark palettes,
    // where the trough is near black (user, 2026-09-27)
    readonly property color dialTrack: isDark ? alpha(fg, 0.2) : trough

    // ---- glass ------------------------------------------------------------
    // 0 = solid, 1 = over the Mica/Acrylic backdrop. Animated, so the tint
    // thins out and the material shows through gradually. Sections keep most
    // of their tint so text on them stays readable.
    property real glass: 0
    Behavior on glass { NumberAnimation { duration: theme.dur(520); easing.type: Easing.InOutQuad } }
    // How much of its tint the ground keeps over the glass: View > Glass
    // Opacity (Main binds it; -1 = the palette's default). Dark defaults to
    // 70%: over the system backdrop 75% matched v1's chroma-keyed glass and
    // the user settled on 60%; the accent acrylic (platform_win, which stays
    // frosted when inactive) is brighter, and 70% over it measures what 60%
    // did. Light defaults to 50%.
    property real glassKeep: -1
    readonly property real defaultKeep: isDark ? 0.7 : 0.5
    readonly property real groundKeep: glassKeep >= 0 ? glassKeep : defaultKeep
    // under Liquid Glass the PICKED palette's neutral (liquidOwnNeutral): the backdrop never changes with Auto Text
    // Colour's flip (user, 2026-12-03: "tint slider is affecting the background too and it shouldn't")
    readonly property color ground: alpha(liquid ? liquidOwnNeutral : bg, groundAlpha)
    readonly property color panel: alpha(surface, 1 - glass * 0.38)
    // Under text that sits on the bare ground -- the caption and tab strip,
    // tab bars, a stage's foot, the status bar (user, 2026-10-01): text over
    // glass thinner than a section's ~62% comes out with a light rim and
    // ragged edges (tested on the real acrylic). This tops the ground up to a
    // section's strength there; nothing when the ground is that solid already.
    // Under Liquid Glass the ground is the theme's colour thinned over Studio's own backdrop (liquidGroundKeep),
    // and text on bare ground gets a thicker bed: the backdrop is sharp, not the system's blur.
    readonly property real groundAlpha: liquid ? liquidGroundKeep : 1 - glass * (1 - groundKeep)
    readonly property real bedTarget: liquid ? 0.82 : 0.62
    readonly property real bedAlpha: Math.max(0, (bedTarget - groundAlpha) / Math.max(0.01, 1 - groundAlpha))
    readonly property color bed: alpha(liquid ? liquidOwnNeutral : bg, bedAlpha)

    // ---- liquid glass (user, 2026-11-29; prototypes/liquid_glass_lab) -------------
    // The sections, the stage key and the filled buttons as refractive glass (LiquidGlass.qml) over a
    // backdrop Studio draws itself (Main: liquidBackdrop). Main binds `liquid` to Shell.liquidGlass and
    // hands over the backdrop, sharp and blurred. Nothing redraws on its own: the glass follows the
    // pointer only while no job runs (calm), and is still otherwise. The look is the lab's defaults,
    // the ones the user settled on.
    property bool liquid: false
    // Under Liquid Glass the theme sets only the accent (user, 2026-12-03: "the theme colors in liquid glass mode
    // can just change the accent color on the buttons and loading bars and such"): the ground's haze, the glass's
    // tint, the backings under bare text are this neutral, dark or light as the theme is
    readonly property color liquidNeutral: isDark ? "#0c0d10" : "#f3f3f5"
    readonly property color liquidOwnNeutral: p.isDark ? "#0c0d10" : "#f3f3f5"   // the picked palette's, for the ground
    // Tooltips' frosted glass (user, 2026-12-03): the window as drawn (Main: made only while a tooltip shows and no
    // job runs), so a tip bends what is under it, sections and all, not only the backdrop
    property int tipsShowing: 0
    // glass popups that keep the window's picture on even as a modal (the theme popout, 2026-12-03)
    property int glassPopups: 0
    // other drop-downs open (the preset button's list): the glass sections' pull keeps off while one is
    property int menusOpen: 0
    property Item liquidPageItem: null
    property Item liquidPageSharp: null
    property Item liquidPageSoft: null
    property Item liquidBackdrop: null        // the backdrop item: what the glass maps itself onto
    property Item liquidSharp: null           // ShaderEffectSource of it
    property Item liquidSoft: null            // ...and of its blurred copy (frost)
    readonly property real liquidGroundKeep: 0.35
    // The look: Apple's (user, 2026-11-29: "a similar look" to Apple's WWDC25 Liquid Glass film) -- the only one
    // since 2026-12-03 (user: the Lab look, the lab's first defaults, "that's trash"; its Calm Behind Text switch
    // went with it, the Apple look calming nothing). Each part asks by variant: "regular" (sections), "clear"
    // (the stage key), "accent" (filled buttons), "field" (text boxes), "tip" (tooltips).
    property real liquidFrost: 0.15           // Main: Shell.liquidFrost -- the sections' frost (the Glass page's dial)
    property real liquidTint: 0.0             // Main: Shell.liquidTint -- the sections' tint, -1 darker .. +1 lighter
    property real textBacking: 0.5            // Main: Shell.liquidTextBacking -- the text backing's strength (TextVeil)
    property real liquidInkGuard: 0.0         // Main: Shell.liquidInkGuard -- the sections' text guard (Glass page)
    property real liquidFieldFrost: 0.95      // Main: Shell.liquidFieldFrost -- the text boxes' frost (Glass page)
    property real liquidBend: 1.0
    // Auto Text Colour: the raw backdrop's measured luminance (linear; -1 not yet), set by Main from a small grab
    // whenever the backdrop or the window's size changes -- never while a job runs
    property bool liquidAutoInk: true         // Main: Shell.liquidAutoInk
    property real liquidBackdropLum: -1
    // ...and its average colour ("transparent": not yet), set the same way: the hue the secondary text borrows
    property color liquidBackdropColor: "transparent"
    // the backdrop's hue, a little more saturated, at the lightness of `ink`: grey (no hue) gives the ink back
    function vibrantFor(ink) {
        const c = liquidBackdropColor
        if (c.a === 0 || c.hslHue < 0) return ink
        // pure white or black ink holds no hue: the lightness is kept off the ends, where a hue can show
        return Qt.hsla(c.hslHue, Math.min(1, c.hslSaturation * 1.4 + 0.1),
                       Math.min(0.86, Math.max(0.16, ink.hslLightness)), 1)
    }
    function linLum(c) {
        const f = (v) => v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)
        return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b)
    }
    // how light the sections look over it: the ground's veil of the PICKED palette's neutral (not the flipped
    // one: no feedback) and the Tint dial
    readonly property real liquidSeenLum: {
        if (liquidBackdropLum < 0) return -1
        const own = liquidOwnNeutral
        let y = liquidBackdropLum * (1 - liquidGroundKeep) + linLum(own) * liquidGroundKeep
        const tc = liquidTint < 0 ? 0 : 1          // darker: toward black, lighter: toward white
        y += (tc - y) * Math.abs(liquidTint) * 0.8
        return y                              // (no haze since 2026-12-03: the sections are clear)
    }
    // dark text reads better above ~0.18 luminance (where black and white text have the same contrast)
    readonly property bool liquidDarkInk: liquidSeenLum > 0.18
    // ...and spot by spot (user, 2026-12-05: the folder boxes' text "white ... some sort of local white/black
    // matching"): the grab's lightness in 16 x 16 blocks (Main), and the ink a rectangle of the backdrop asks for --
    // its blocks seen through the ground's veil, the Tint dial and a glass's own tint; "" before the first measure
    property var liquidLumGrid: []
    // `backdrop`: what x, y are measured on -- a tool window's own (GlassBackdrop: the same picture, at that window's size),
    // Main's without it (user, 2026-12-28: Detect Text's labels stayed dark on navy)
    function inkAt(x, y, w, h, glassTint, glassTintAmount, backdrop) {
        const b = backdrop || liquidBackdrop, g = liquidLumGrid
        if (!liquid || !b || g.length !== 256 || b.width < 1 || b.height < 1) return ""
        const c0 = Math.max(0, Math.min(15, Math.floor(x / b.width * 16))), c1 = Math.max(0, Math.min(15, Math.floor((x + w) / b.width * 16)))
        const r0 = Math.max(0, Math.min(15, Math.floor(y / b.height * 16))), r1 = Math.max(0, Math.min(15, Math.floor((y + h) / b.height * 16)))
        let t = 0, n = 0
        for (let r = r0; r <= r1; r++) for (let c = c0; c <= c1; c++) { t += g[r * 16 + c]; n++ }
        let lum = n ? t / n : 0
        lum = lum * (1 - liquidGroundKeep) + linLum(liquidOwnNeutral) * liquidGroundKeep
        const tc = liquidTint < 0 ? 0 : 1
        lum += (tc - lum) * Math.abs(liquidTint) * 0.8
        if (glassTintAmount > 0) lum += (linLum(glassTint) - lum) * glassTintAmount
        // white text down to a fairly light spot (user, 2026-12-05: "darker side of the gradient should have white
        // text" -- 0.18, the equal-contrast point, gave mid greens / olives dark text)
        return lum > 0.30 ? "#141414" : "#f4f4f4"
    }
    // The headset is worn (Meta Quest): its controls lie on dark glass, so Studio takes its dark side and white text
    // whatever theme it wears (user, 2026-12-28); nobody is looking at the rest of it then
    readonly property bool worn: typeof Quest !== "undefined" && Quest !== null && Quest.state === "on"
    readonly property bool inkFlipped: worn ? !p.isDark : liquid && liquidAutoInk && liquidSeenLum >= 0 && p.isDark === liquidDarkInk             // Main: Shell.liquidBend -- x every glass's bend (rim, lens, magnify)
    // No dark band under the caption and the stage tabs any more (user, 2026-12-02): their text takes the ink
    // the top of the backdrop asks for -- near-black over a light top, near-white over a dark one. Main works
    // out how light that top is (the backdrop with the ground's tint over it).
    property real liquidTopLuma: 0
    readonly property color groundInk: !liquid ? fg : liquidTopLuma > 0.45 ? "#141414" : "#f4f4f4"
    readonly property color groundInkFaint: !liquid ? fgFaint : alpha(mix(groundInk, vibrantFor(groundInk), 0.45), 0.55)
    // Touch-ups after liquidglass.onemorethink.dev (user, 2026-12-07): every glass shows its frosted backdrop a
    // little more saturated (x1.3 where fully frosted), and its rim hairline fades over a light backdrop
    readonly property real liquidVibrance: 0.3
    readonly property real liquidEdgeByTone: 1.0
    function liquidLookFor(variant) {
        // Text boxes (user, 2026-12-03: "all the text boxes in liquid glass style but always frosted so it's
        // always readable"): flat, heavily frosted whatever the Frost dial says,
        // tinted with the theme's field colour, calmed fully under their text
        // calmText 0 (user, 2026-12-03: "the solid box inside the text boxes"): on an 8 px rim the calm turned
        // on a few px in and drew a darker inner box; 95 % frost + the ink guard keep the text readable, evenly
        // Recessed (user, 2026-12-03: "two kinds of glass"): sunk into the section, so no bend at all and an
        // inner shadow in place of the raised rim's gloss (the shader's `recess`)
        // the frost from the Glass page's Text Box Frost slider (user, 2026-12-04), 95 % by default
        if (variant === "field")
            return { refraction: 0.0, bevel: 8, curve: 0.0, magnify: 0.0, dispersion: 0.0, frost: liquidFieldFrost,
                     tintAmount: 0.12, light: 0.4, lightAngle: 135, shadow: 0.0, white: false, calmText: 0.0,
                     rimPower: 8.9, rimGather: 0.6, shade: 0.0, veil: 0.03, recess: 1.0 }
        // The folder sections, swapped (user, 2026-12-04: "the box will go inward but the inputs/outputs will have
        // the raised glass look"): the section sunk in -- no bend, the inner shadow (`recess`), the sections' own
        // frost -- and the fields in it raised: a small version of the sections' glass, frosted as the text
        // boxes so their text still reads (Section.sunk; LiquidGlass turns "field" into "fieldRaised" inside one)
        if (variant === "well")
            return { refraction: 0.0, bevel: 16, curve: 0.0, magnify: 0.0, dispersion: 0.0, frost: 0.45,
                     tintAmount: 0.10, light: 0.34, lightAngle: 135, shadow: 0.0, white: false, calmText: 0.0,
                     rimPower: 8.9, rimGather: 0.6, shade: 0.0, veil: 0.03, recess: 1.0, recessDim: 0.0 }
        if (variant === "fieldRaised")
            return { refraction: 0.14, bevel: 10, curve: 0.45, magnify: 0.0, dispersion: 0.3, frost: liquidFieldFrost,
                     tintAmount: 0.12, light: 0.34, lightAngle: 135, shadow: 0.18, white: false, calmText: 0.0,
                     rimPower: 8.9, rimGather: 0.6, shade: 0.07, veil: 0.03, sheen: 0.5 }
        // tooltips + the stage strip's drop-downs: the sections' glass (the user's own lab
        // settings, as the sections') sized for a small shape -- no tint, a soft rim, a gently bowed top, a
        // little fringe, lit low from the upper right -- with NO calming and just 50 % frost (user, 2026-12-03:
        // "tooltip glass looks like the old glass style"; the owners round the corners and turn the ink guard off);
        // 95 % frost picked with the temporary Tooltip Frost dial (user, 2026-12-03), which went then
        if (variant === "tip")
            // 100 % frost and 15 % brighter (veil 0.05 -> 0.20; user, 2026-12-05: "100% frost on tooltips with a 15%
            // brightness increase")
            return { refraction: 0.14, bevel: 18, curve: 0.3, magnify: 0.0, dispersion: 0.25, frost: 1.0,
                     tintAmount: 0.0, light: 0.34, lightAngle: 135, shadow: 0.18, white: false, calmText: 0.0,
                     rimPower: 8.9, rimGather: 0.6, shade: 0.07, veil: 0.20, sheen: 0.4 }
        {
            const apple = {
                // retuned 2026-12-02 after the user's recording of iOS's glass folders ("not so uniformly
                // reflective and bubbly"): a thin crisp rim line gathered toward the light, no broad gloss,
                // no shading inside, a light white veil, no colour fringe, a narrow bevel, a gentle stretch
                // 2026-12-02, the user's own settings from the lab ("i like these settings"): no tint, a
                // deep soft rim, a bowed and slightly magnified top, a little colour fringe, half frost,
                // low light from the upper right, a thin gathered rim line, round corners (35)
                // flat at rest, as the stage key (user, 2026-12-20: "these glasses dont have a 3D roundness to them"):
                // a thin 12 px rim, no lens bow or magnify across the top, no sheen, no shading inside (it was rim 35,
                // curve 0.61, magnify 0.08, sheen 0.6, shade 0.07). Held and dragged (GlassPull) it lifts: the old
                // rim, lens and magnify come back -- "have the glass lift when dragged so it magnifies the texture"
                regular: { refraction: 0.14, bevel: 12, curve: 0.0, magnify: 0.0, dispersion: 0.43, frost: 0.45,
                           tintAmount: 0.0, light: 0.34, lightAngle: 135, shadow: 0.18, white: false, calmText: 0.0,
                           rimPower: 8.9, rimGather: 0.6, shade: 0.0, veil: 0.0, cornerRadius: 35,     // no haze: clear (2026-12-03)
                           cardShadow: 0.55, sheen: 0.0,   // a floating section's shadow (user, 2026-12-03: "floating cards")
                           liftBevel: 35, liftCurve: 0.61, liftMagnify: 0.08 },  // a floating section's shadow (user, 2026-12-03: "floating cards")
                // the stage key: the same glass as a small lens over the tab labels -- gentler than the
                // sections' numbers, which on a shape this small magnified the label past its ends and
                // split its ends into rainbows (grabbed 2026-12-02)
                clear:   { refraction: 0.12, bevel: 12, curve: 0.15, magnify: 0.04, dispersion: 0.15, frost: 0.1,
                           tintAmount: 0.0, light: 0.5, lightAngle: 135, shadow: 0.18, white: true, calmText: 0.0,
                           rimPower: 8.9, rimGather: 0.6, shade: 0.07, veil: 0.08, sheen: 0.4 },
                accent:  { refraction: 0.2, bevel: 12, curve: 0.4, magnify: 0.05, dispersion: 0.3, frost: 0.3,
                           tintAmount: 0.45, light: 0.45, lightAngle: 135, shadow: 0.18, white: false, calmText: 0.0,
                           rimPower: 8.9, rimGather: 0.6, shade: 0.07, veil: 0.05, sheen: 0.5 }
            }
            return apple[variant] || apple.regular
        }
    }
    readonly property var liquidLook: liquidLookFor("regular")
    // the backdrop's textures, in liquid_backdrop.frag's order, then the user's picture
    // Liquid Glass's backdrops (user, 2026-12-03: "remove the pattern backgrounds and just include all the
    // gradients and textures in that twitter post"): the twenty textured gradients of a set posted on X -- five
    // colour stops each, read off the cards, and the card's own effect, drawn by liquid_backdrop.frag (mode 8,
    // `effect` = the index here) -- and, beside them, the user's own picture.
    readonly property var liquidGradients: [
        { key: "indigo-hour", name: "Indigo Hour", effect: "Hatching", stops: ["#23284e", "#403c6e", "#826897", "#dca29e", "#f4c99e"] },
        { key: "cedar-smoke", name: "Cedar Smoke", effect: "Flow Lines", stops: ["#1e1a17", "#3a312a", "#685c50", "#a09486", "#cec6b9"] },
        { key: "moon-haze", name: "Moon Haze", effect: "Film Grain", stops: ["#3a404e", "#a19e99", "#e1d8c7", "#747883", "#222836"] },
        { key: "kyoto-dusk", name: "Kyoto Dusk", effect: "Digits", stops: ["#0b1634", "#1e3c6e", "#8294a8", "#ebae7f", "#e76c28"] },
        { key: "harbor-dawn", name: "Harbor Dawn", effect: "Ring Halftone", stops: ["#0f1a30", "#253952", "#61687b", "#b18886", "#d9ab9e"] },
        { key: "moss-light", name: "Moss Light", effect: "Engraving", stops: ["#dfe3d4", "#a7b79c", "#5e765e", "#223225", "#080d09"] },
        { key: "yuzu-grove", name: "Yuzu Grove", effect: "Triangle Dots", stops: ["#f3efd2", "#e8dea1", "#cec76f", "#99a455", "#5c6e3c"] },
        { key: "aurora-field", name: "Aurora Field", effect: "LED Matrix", stops: ["#89aedb", "#9ac79e", "#487f48", "#0f271a", "#060807"] },
        { key: "sage-horizon", name: "Sage Horizon", effect: "Hex Dots", stops: ["#0e1a32", "#2b4872", "#7ca0c4", "#9dbb87", "#6f9558"] },
        { key: "kelp-forest", name: "Kelp Forest", effect: "Fluted Glass", stops: ["#08130f", "#15342f", "#52664d", "#a5a46e", "#e3d7a3"] },
        { key: "low-tide", name: "Low Tide", effect: "Wave Lines", stops: ["#c9d5c7", "#87b1ad", "#3d767d", "#173d4a", "#091a24"] },
        { key: "fuji-morning", name: "Fuji Morning", effect: "Contour Bands", stops: ["#f4eae1", "#ecc8b8", "#c0b6be", "#7a89a8", "#3e4f7a"] },
        { key: "snow-country", name: "Snow Country", effect: "ASCII", stops: ["#d6d9de", "#c6cdd5", "#9ba2ac", "#595f6b", "#252932"] },
        { key: "lantern-dusk", name: "Lantern Dusk", effect: "Braille", stops: ["#28334f", "#656379", "#c1ac99", "#bea6a4", "#8f939e"] },
        { key: "tottori-dunes", name: "Tottori Dunes", effect: "Mezzotint", stops: ["#1a2b49", "#486285", "#b2b4af", "#cda371", "#a8733f"] },
        { key: "autumn-ridge", name: "Autumn Ridge", effect: "Diamond Dots", stops: ["#24150e", "#5d2e1c", "#a45630", "#d38d5c", "#eac18d"] },
        { key: "persimmon-haze", name: "Persimmon Haze", effect: "Bayer Dither", stops: ["#c3ccd3", "#d3bfb8", "#e0a690", "#e28157", "#d55530"] },
        { key: "plum-ember", name: "Plum Ember", effect: "Pixel Dither", stops: ["#290e15", "#8f302a", "#bc866c", "#8cbbc3", "#d9d3dd"] },
        { key: "shrine-gate", name: "Shrine Gate", effect: "CRT Scanlines", stops: ["#10121e", "#2d1827", "#7c2d32", "#c57b72", "#e2d3ce"] },
        { key: "red-horizon", name: "Red Horizon", effect: "Halftone", stops: ["#0b0b0b", "#7a2721", "#d7585f", "#eeb0bd", "#c2c7cd"] },
        // the light leaks (user, 2026-12-07, after Adam Fuhrer's light pieces): an indigo field crossed by prismatic
        // beams under heavy colour grain -- liquid_backdrop.frag's effects 20..22, in this order
        { key: "prism-leak", name: "Prism Leak", effect: "Light Leak", stops: ["#3a2fa6", "#2d29a2", "#22249c", "#1b2198", "#151c8c"] },
        { key: "coral-beam", name: "Coral Beam", effect: "Light Leak", stops: ["#3c35ba", "#3a34b6", "#3530ae", "#2f2aa6", "#28239c"] },
        { key: "violet-lines", name: "Violet Lines", effect: "Light Leak", stops: ["#615cdb", "#5a55d4", "#5b56d6", "#534ecd", "#4a45c2"] },
        // more light leaks in other colours (user, 2026-12-07: "different colors than more purple"; after the teal,
        // amber-burn, green, blue-orange and dark red-teal light leaks of stock overlay sets) -- the frag's leaks 3..7;
        // `texture`: its own texture (the first three have the three made with them, in order)
        { key: "teal-drift", name: "Teal Drift", effect: "Light Leak", texture: "dot-grid", stops: ["#0f4f57", "#0c434c", "#093741", "#062c35", "#042028"] },
        { key: "amber-burn", name: "Amber Burn", effect: "Light Leak", texture: "rings", stops: ["#3a1d0d", "#30180a", "#261208", "#1c0d06", "#120804"] },
        { key: "emerald-prism", name: "Emerald Prism", effect: "Light Leak", texture: "screen", stops: ["#114330", "#0e3a29", "#0b3022", "#08261b", "#051c13"] },
        { key: "ocean-ember", name: "Ocean Ember", effect: "Light Leak", texture: "rings", stops: ["#103063", "#0d2958", "#0b224d", "#081b42", "#061436"] },
        { key: "crimson-night", name: "Crimson Night", effect: "Light Leak", texture: "dot-grid", stops: ["#420c16", "#380a13", "#2e0810", "#24060c", "#1a0409"] },
        // dark purple gradients (user, 2026-12-14, after a "2027 dark purple gradients" set posted on X): a deep violet
        // field and one glowing curve under the grain -- the frag's leaks 8..12; no texture of their own, the grain only
        { key: "night-dune", name: "Night Dune", effect: "Light Leak", texture: "none", stops: ["#2a2a78", "#24236a", "#1d1b5a", "#16144a", "#0e0c36"] },
        { key: "orbit-rim", name: "Orbit Rim", effect: "Light Leak", texture: "none", stops: ["#3b3fa0", "#33378f", "#2b2e7e", "#22246a", "#181a52"] },
        { key: "silk-ribbon", name: "Silk Ribbon", effect: "Light Leak", texture: "none", stops: ["#1e1858", "#211c66", "#242074", "#1c1a60", "#121046"] },
        { key: "ember-arc", name: "Ember Arc", effect: "Light Leak", texture: "none", stops: ["#2f2f9a", "#2a2a8c", "#25257e", "#202070", "#1a1a60"] },
        { key: "violet-dawn", name: "Violet Dawn", effect: "Light Leak", texture: "none", stops: ["#1a1648", "#211c5a", "#2a226e", "#35288a", "#3f2ea0"] }
    ]
    // the light streak PICTURES (user, 2026-12-08: six prismatic light pieces "upscale/edit them to be sharp on a full
    // screen 4k panel"): cleaned of their grain, turned to landscape and drawn at 3840 x 2880 in streaks/; shown as the
    // picture background, the light leaks' grain added live on them, one screen pixel each (liquid_backdrop.frag)
    readonly property var liquidStreakPictures: [
        { key: "prism-fall", name: "Prism Fall" },
        { key: "solar-flare", name: "Solar Flare" },
        { key: "violet-tide", name: "Violet Tide" },
        { key: "spectrum-blade", name: "Spectrum Blade" },
        { key: "rainbow-veil", name: "Rainbow Veil" },
        { key: "crossbeam", name: "Crossbeam" }
    ]
    function liquidStreakPath(key) { return Shell.urlToPath(Qt.resolvedUrl("streaks/" + key + ".jpg")) }
    // is `path` one of those (not a picture of the user's)?
    function isLiquidStreakPicture(path) {
        return /\/Studio\/streaks\/[^\/]+\.jpg$/i.test(String(path || "").replace(/\\/g, "/"))
    }
    // The textures, chosen apart from the background (user, 2026-12-07: "rework the textures to work on any background
    // in studio"), in liquid_backdrop.frag's order: the twenty cards' effects, then the three made with the light leaks.
    // Shell.liquidPattern: "builtin" (the background's own: a card its effect, a light leak its texture, the picture
    // none), "none", or one of these keys.
    readonly property var liquidPatterns: [
        { key: "hatching", name: "Hatching" }, { key: "flow-lines", name: "Flow Lines" },
        { key: "film-grain", name: "Film Grain" }, { key: "digits", name: "Digits" },
        { key: "ring-halftone", name: "Ring Halftone" }, { key: "engraving", name: "Engraving" },
        { key: "triangle-dots", name: "Triangle Dots" }, { key: "led-matrix", name: "LED Matrix" },
        { key: "hex-dots", name: "Hex Dots" }, { key: "fluted-glass", name: "Fluted Glass" },
        { key: "wave-lines", name: "Wave Lines" }, { key: "contour-bands", name: "Contour Bands" },
        { key: "ascii", name: "ASCII" }, { key: "braille", name: "Braille" },
        { key: "mezzotint", name: "Mezzotint" }, { key: "diamond-dots", name: "Diamond Dots" },
        { key: "bayer-dither", name: "Bayer Dither" }, { key: "pixel-dither", name: "Pixel Dither" },
        { key: "crt-scanlines", name: "CRT Scanlines" }, { key: "halftone", name: "Halftone" },
        { key: "rings", name: "Rings" }, { key: "screen", name: "Screen" }, { key: "dot-grid", name: "Dot Grid" }
    ]
    // the shader's `pattern` for a background (a gradient key, or "picture") and a texture choice
    function liquidPatternIndex(bgKey, patKey) {
        if (patKey === "none") return -1
        if (patKey === "builtin" || patKey === "" || patKey === undefined) return builtinPatternIndex(bgKey)
        for (let i = 0; i < liquidPatterns.length; ++i) if (liquidPatterns[i].key === patKey) return i
        return builtinPatternIndex(bgKey)
    }
    // a background's own texture: a card its effect (same index), a light leak the `texture` it names (the first
    // three name none: theirs are the three after the cards' twenty, in order), the picture none
    function builtinPatternIndex(bgKey) {
        if (bgKey === "picture") return -1
        const g = liquidGradients[liquidGradientIndex(bgKey)]
        if (g.texture === "none") return -1                 // the dark purple gradients: the grain alone
        if (g.texture)
            for (let i = 0; i < liquidPatterns.length; ++i) if (liquidPatterns[i].key === g.texture) return i
        return liquidGradientIndex(bgKey)
    }
    // the shader's background kind and light leak for a gradient key: the leaks are the last three presets
    function liquidLeakIndex(bgKey) { const i = liquidGradientIndex(bgKey); return i >= 20 ? i - 20 : -1 }
    function liquidGradientIndex(key) {
        for (let i = 0; i < liquidGradients.length; ++i) if (liquidGradients[i].key === key) return i
        return 0
    }
    function liquidGradientColors(key) { return liquidGradients[liquidGradientIndex(key)].stops }

    function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }
    // ---- local ink (user, 2026-12-05: "do local color matching on all parts of studio for light/dark elements"):
    // the text colours as an item's spot asks for them -- the nearest item above it that knows its ink (`localInk`:
    // a glass section, a folder box, a glass button; Theme.inkAt) gives white or near-black, with the muted and
    // faint steps as that ink less opaque; nothing above it knows (a popup, the caption): the theme's own, as before
    // the ink for an item lying straight on a tool window's backdrop, no glass under it: its `localInk`
    function inkOn(it, backdrop) {
        if (!liquid || !backdrop || !it || it.width <= 0 || it.height <= 0) return ""
        for (let p = it, n = 0; p && n < 6; p = p.parent, n++) void (p.x + p.y)     // asked again when the layout moves it
        void (backdrop.width + backdrop.height)
        const o = it.mapToItem(backdrop, 0, 0), e = it.mapToItem(backdrop, it.width, it.height)
        return inkAt(o.x, o.y, e.x - o.x, e.y - o.y, "#000000", 0, backdrop)
    }
    function inkHolder(it) {
        for (let p = it, n = 0; p && n < 60; p = p.parent, n++)
            if (p.localInk !== undefined && p.localInk !== "") return p
        return null
    }
    function inkColor(s, a) { return s === "#f4f4f4" ? Qt.rgba(0.957, 0.957, 0.957, a) : Qt.rgba(0.078, 0.078, 0.078, a) }
    function fgIn(it) { const h = liquid && it ? inkHolder(it) : null; return h ? inkColor(h.localInk, 1) : fg }
    function fgMutedIn(it) { const h = liquid && it ? inkHolder(it) : null; return h ? inkColor(h.localInk, 0.7) : fgMuted }
    function fgFaintIn(it) { const h = liquid && it ? inkHolder(it) : null; return h ? inkColor(h.localInk, 0.46) : fgFaint }
    // DaVinci Resolve's marker colours, by its own names (the chapter lists' marker entries, 2026-12-05)
    readonly property var markerColors: ({
        Blue: "#3d7bff", Cyan: "#19c3d6", Green: "#35b552", Yellow: "#e6c31e", Red: "#e0393c",
        Pink: "#ff6fae", Purple: "#9b5de5", Fuchsia: "#d23ad2", Rose: "#ff8d9c", Lavender: "#b5a5ff",
        Sky: "#7cc4ff", Mint: "#6cdcb2", Lemon: "#eee86a", Sand: "#d6b47b", Cocoa: "#8c5c3d", Cream: "#f1e4c4"
    })
    function markerColor(name) { return markerColors[name] || fgMuted }
    function mix(a, b, t) {
        return Qt.rgba(a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t, a.a + (b.a - a.a) * t)
    }

    // ---- film grain (grain.py; user, 2026-09-28) ------------------------------
    // This theme's grain as the tuner saved it, the theme popout's switch, and
    // the previews kept clean (GrainHole registers itself here).
    readonly property var grain: hasShell ? (Shell.grainTable[name] || Shell.grainDefault) : ({})
    readonly property string grainSource: {
        if (!hasShell || !Shell.filmGrain || !grain.enabled || !(grain.amount > 0)) return ""
        return "image://grain/" + Number(grain.amount).toFixed(1) + "_" + Number(grain.light).toFixed(0)
               + "_" + Number(grain.size).toFixed(1) + "_1"
    }
    property var grainHoles: []

    // ---- toasts -----------------------------------------------------------
    signal toastRequested(string kind, string title, string message)
    function toast(kind, title, message) { toastRequested(kind, title, message) }

    // ---- SageAttention: 2, or 1 on an RTX 20 series card ---------------------
    // (an RTX 20 user, 2026-10-30: Sage 1 installed from Settings > Studio > Models in place of 2; the
    // switches say which is here, and Torch Compile hides while 1 is: its Triton 3.2 breaks it)
    readonly property bool sage1: typeof Models !== "undefined" && !!Models && Models.installed("sage1")
    readonly property string sageName: sage1 ? "SageAttention 1 (RTX 20 Series)"
                                             : "SageAttention 2 (RTX 30 Series and Up)"

    // ---- Settings > Studio > Models, opened at one row ---------------------
    // (user, 2026-10-29: a TensorRT box ticked without TensorRT goes there to install it)
    signal modelsRequested(string key)
    // true when model `key` is here; else says so, opens the Models window at its row, and false
    function needModel(key, title, message) {
        if (typeof Models === "undefined" || !Models || Models.installed(key)) return true
        toast("info", title, message)
        modelsRequested(key)
        return false
    }

    // Segoe Fluent Icons code points.
    readonly property var icon: ({
        play: "", pause: "", stop: "", settings: "", check: "",
        close: "", add: "", remove: "", del: "", folder: "", refresh: "",
        download: "", search: "", down: "", right: "", left: "", up: "",
        info: "", warning: "", error: "", save: "", edit: "",
        view: "", more: "", menu: "", sync: "", copy: "", paste: "",
        filter: "", layers: "", video: "", openFolder: "", file: "",
        console: "", help: "", merge: "", picture: "", undo: "", redo: "", toStart: "", toEnd: "",
        fullscreen: "\uE740", popOut: "\uE8A7", multiSelect: "\uE762", toFolder: "\uE8DE",
        fastForward: "\uEB9D", loop: "\uE8EE", calculator: "\uE8EF", shape: "\uE9E9",
        bell: "\uEA8F", brush: "\uE771", bolt: "\uE945", project: "", importIcon: ""
    })
}
