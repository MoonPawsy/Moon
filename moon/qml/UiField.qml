import QtQuick
import QtQuick.Controls

TextField {
    id: control
    implicitHeight: 43
    leftPadding: 12
    rightPadding: 12
    color: Theme.text
    placeholderTextColor: Theme.muted
    selectionColor: Theme.purple
    selectedTextColor: "white"
    font.family: Theme.bodyFont
    font.pixelSize: 14
    background: Rectangle {
        radius: 9
        color: Theme.inset
        border.color: control.activeFocus ? Theme.lavender : Theme.border
    }
}
