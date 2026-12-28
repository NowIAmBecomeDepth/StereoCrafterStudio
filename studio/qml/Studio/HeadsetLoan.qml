import QtQuick

// Meta Quest (user, 2026-11-08: "most of the controls and clip list in the window ... including
// special fx"): lends one of a page's blocks -- a settings column, Special FX, the clip list -- to the
// Headset Controls while they show, so the real controls (keyframes, Beginner names, tips and all)
// are what the headset's panel shows; nothing is copied. Each Binding restores what it overrode
// (the block's parent, place and size bindings) the moment the loan ends. A block must have a height binding of its
// own on the page (`height: implicitHeight` will do): with none there is nothing to restore, and it would keep the
// loan's last height for good (user, 2026-12-26: Special FX's folds then opened over the clip list).
Item {
    id: loan
    visible: false
    property Item item: null
    // the window's column (StereoControlsWindow's slotA..D): a Flickable whose `slot` holds the block
    property Item column: null
    property bool on: false
    // as tall as the column at least (a clip list taking what is left), or its own height
    property bool fill: false
    // shown there whatever the page's own layout says (the clip list hides when the page is short)
    property bool forceVisible: false
    readonly property bool active: on && !!item && !!column && !!column.slot

    Binding { when: loan.active; target: loan.item; property: "parent"; value: loan.column ? loan.column.slot : null; restoreMode: Binding.RestoreBindingOrValue }
    Binding { when: loan.active; target: loan.item; property: "x"; value: 0; restoreMode: Binding.RestoreBindingOrValue }
    Binding { when: loan.active; target: loan.item; property: "y"; value: 0; restoreMode: Binding.RestoreBindingOrValue }
    Binding { when: loan.active; target: loan.item; property: "width"; value: loan.column ? loan.column.width : 0; restoreMode: Binding.RestoreBindingOrValue }
    Binding {
        when: loan.active; target: loan.item; property: "height"; restoreMode: Binding.RestoreBindingOrValue
        value: loan.item ? (loan.fill && loan.column ? Math.max(loan.item.implicitHeight, loan.column.height) : loan.item.implicitHeight) : 0
    }
    Binding { when: loan.active && loan.forceVisible; target: loan.item; property: "visible"; value: true; restoreMode: Binding.RestoreBindingOrValue }
}
