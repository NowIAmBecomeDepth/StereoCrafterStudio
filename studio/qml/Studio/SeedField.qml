import QtQuick
import QtQuick.Layouts
import Studio

// Seed: the number, and a button that rolls a new one
RowLayout {
    id: sb
    property var st: null
    spacing: 6
    TextBox { store: sb.st; key: "seed"; boxWidth: 110 }
    AccentButton {
        text: "Shuffle"; kind: "tonal"
        onClicked: sb.st.seed = Math.floor(Math.random() * 999999)
    }
}
