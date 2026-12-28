pragma Singleton
import QtQuick

// Text in the picked language (studio/i18n.py). Every Text item draws its text
// through t(); tools/i18n_mark.py puts the calls in. Reading `code` makes each
// binding follow a language switch (`on` alone doesn't change between two translations). In English nothing is looked up.
QtObject {
    readonly property string code: typeof Lang !== "undefined" && Lang ? Lang.code : "en"
    readonly property bool on: code !== "en"
    // languages the themes' own fonts have no letters for
    readonly property bool needsInter: code === "ru"
    // a console line: its own, larger set of texts
    function log(s) { return code !== "en" && typeof s === "string" && s !== "" ? Lang.log(s) : s }
    function t(s) { return code !== "en" && typeof s === "string" && s !== "" ? Lang.text(s) : s }
}
