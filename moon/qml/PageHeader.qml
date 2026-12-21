import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: header
    property string title
    property string description
    spacing: 6
    Text {
        Layout.fillWidth: true
        text: header.title
        color: Theme.text
        font.family: Theme.displayFont
        font.pixelSize: 34
        font.weight: Font.DemiBold
        wrapMode: Text.Wrap
    }
    Text {
        Layout.fillWidth: true
        text: header.description
        visible: text.length > 0
        color: Theme.muted
        font.family: Theme.bodyFont
        font.pixelSize: 14
        wrapMode: Text.Wrap
    }
}
