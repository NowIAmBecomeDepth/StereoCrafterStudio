import QtQuick
import Studio

// The glass sections' pull (user, 2026-12-07, "just for fun ... to show off the glass bending effect"): grab a
// floating glass section on its glass -- not a control on it, those take the press first -- and it follows the
// pointer a handful of pixels, stiffer the further it goes, the backdrop sliding and bending under its rim;
// let go and it springs back. The owner moves itself by pullX / pullY (a Translate: the layout never sees it)
// and presses its glass while `active`. Off under Theme.calm (a job running): it snaps home and takes nothing.
// It keeps a drag it has started from the page's Flickable (grabPermissions): on the glass a drag pulls the
// card; the wheel and the scroll bar still scroll.
DragHandler {
    id: pull
    objectName: "glassPull"
    property Item glass: null              // the owner's LiquidGlass; null: it stays put
    property real reach: 10                // the farthest it goes, in pixels
    target: null
    // nor while a drop-down or a popup is open (user, 2026-12-12: a drag to scroll the chapter list "grabs the clip
    // list glass behind it instead" -- it takes over from anything, the open list's own drag too)
    readonly property bool popupOpen: Theme.glassPopups > 0 || Theme.modalOpen || Theme.menusOpen > 0
    enabled: !!glass && glass.visible && !glass.viaWindow && !Theme.calm && (active || !popupOpen)
    // a press on text that can be selected (a text box, on any section) keeps its drag, to highlight the text (user,
    // 2026-12-21: "dont let a drag move the glass panel"). Looked up as the press comes, before any drag can start;
    // the next press decides again
    property bool onText: false
    function textUnder(it, x, y) {
        const kids = it.children
        for (let i = kids.length - 1; i >= 0; --i) {
            const k = kids[i]
            if (!k.visible) continue
            const p = it.mapToItem(k, x, y)
            const inside = p.x >= 0 && p.y >= 0 && p.x <= k.width && p.y <= k.height
            if (inside && k.cursorPosition !== undefined && k.selectByMouse === true) return true
            if ((inside || k.width <= 0 || k.height <= 0) && textUnder(k, p.x, p.y)) return true
        }
        return false
    }
    onGrabChanged: (transition, point) => {
        if (transition !== PointerDevice.GrabPassive) return
        const p = parent.mapFromItem(null, point.scenePosition.x, point.scenePosition.y)
        onText = textUnder(parent, p.x, p.y)
    }
    // never far enough to start one there -- not a grab rule: a press that only closes a menu leaves the drag to nobody
    dragThreshold: onText ? 32000 : Qt.styleHints.startDragDistance
    grabPermissions: PointerHandler.CanTakeOverFromAnything
    function ease(d) { return reach * Math.tanh(d / (reach * 4)) }
    // set straight from the pointer while held (user, 2026-12-07: "a bit laggy" -- a spring on the drag itself
    // made the card trail the pointer); the spring only takes it home after the release
    property real pullX: 0
    property real pullY: 0
    onActiveTranslationChanged: if (active) { pull.home.stop(); pullX = ease(activeTranslation.x); pullY = ease(activeTranslation.y) }
    onActiveChanged: {
        if (active) { pull.home.stop(); return }
        if (Theme.calm) { pullX = 0; pullY = 0 } else pull.home.restart()
    }
    onEnabledChanged: if (!enabled) { pull.home.stop(); pullX = 0; pullY = 0 }
    // a handler takes no children: the spring sits in a property of its own
    property ParallelAnimation home: ParallelAnimation {
        SpringAnimation { target: pull; property: "pullX"; to: 0; spring: 4.5; damping: 0.2; epsilon: 0.05 }
        SpringAnimation { target: pull; property: "pullY"; to: 0; spring: 4.5; damping: 0.2; epsilon: 0.05 }
    }
}
