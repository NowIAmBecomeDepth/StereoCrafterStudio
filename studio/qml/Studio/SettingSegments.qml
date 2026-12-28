import QtQuick
import Studio

// Studio's SegmentedControl bound to one setting: `values` are what it stores, `model` what it shows
SegmentedControl {
    id: seg
    property var st: null
    property string key: ""
    property var values: model
    controlled: true
    currentIndex: st && key ? values.map(String).indexOf(String(st[key])) : -1
    onActivated: (i) => st[key] = values[i]
}
