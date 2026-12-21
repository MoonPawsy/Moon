import QtQuick
import QtQuick.Controls

ComboBox {
    id: control
    implicitHeight: 44
    leftPadding: 12
    rightPadding: 38
    textRole: "label"
    valueRole: "id"
    hoverEnabled: true

    contentItem: Text {
        text: control.displayText
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        color: Theme.text
        font.family: Theme.bodyFont
        font.pixelSize: 14
    }
    indicator: Glyph {
        width: 18; height: 18
        x: control.width - width - 12
        y: (control.height - height) / 2
        name: "chevron"
    }
    background: Rectangle {
        radius: 9
        color: control.hovered ? "#1d1829" : Theme.inset
        border.color: control.visualFocus ? Theme.lavender : Theme.border
    }
    delegate: ItemDelegate {
        required property int index
        required property var modelData
        width: control.width
        height: 39
        highlighted: control.highlightedIndex === index
        text: modelData.label
        contentItem: Text {
            text: modelData.label
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
            color: Theme.text
            font.family: Theme.bodyFont
            font.pixelSize: 14
        }
        background: Rectangle { color: highlighted || hovered ? "#302740" : "transparent"; radius: 6 }
    }
    popup: Popup {
        y: control.height + 4
        width: control.width
        padding: 4
        implicitHeight: Math.min(242, contentItem.implicitHeight + 8)
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            ScrollBar.vertical: ScrollBar {}
        }
        background: Rectangle { radius: 10; color: "#201a2c"; border.color: "#483a5e" }
    }
    opacity: enabled ? 1 : 0.55
}
