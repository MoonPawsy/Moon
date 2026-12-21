import QtQuick

Rectangle {
    id: badge
    property string label
    property color ink: Theme.lavender
    implicitWidth: badgeRow.implicitWidth + 20
    implicitHeight: 26
    radius: height / 2
    color: Qt.rgba(ink.r, ink.g, ink.b, 0.10)
    border.color: Qt.rgba(ink.r, ink.g, ink.b, 0.18)

    Row {
        id: badgeRow
        anchors.centerIn: parent
        spacing: 7
        Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 5; height: 5; radius: 3; color: badge.ink }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: badge.label
            color: badge.ink
            font.family: Theme.bodyFont
            font.pixelSize: 12
        }
    }
}
