import QtQuick
import QtQuick.Controls

Button {
    id: control
    property string iconName: ""
    property string variant: "secondary"
    property int buttonHeight: 42
    readonly property color foreground: variant === "primary" ? "#ffffff"
                                        : variant === "danger" ? Theme.red : Theme.text
    implicitWidth: Math.max(44, contents.implicitWidth + leftPadding + rightPadding)
    implicitHeight: buttonHeight
    leftPadding: 15
    rightPadding: 15
    hoverEnabled: true
    Accessible.name: text

    contentItem: Item {
        implicitWidth: contents.implicitWidth
        implicitHeight: contents.implicitHeight
        Row {
            id: contents
            anchors.centerIn: parent
            spacing: 8
            Glyph {
                visible: control.iconName.length > 0
                name: control.iconName
                ink: control.foreground
                width: 17; height: 17
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: control.text
                color: control.foreground
                font.family: Theme.bodyFont
                font.pixelSize: 14
                font.weight: Font.DemiBold
            }
        }
    }

    background: Rectangle {
        radius: 10
        color: {
            if (control.variant === "primary")
                return control.down ? "#6240bd" : control.hovered ? "#8b64ef" : Theme.purple
            if (control.variant === "danger")
                return control.hovered ? "#452538" : "#302031"
            return control.hovered ? "#302740" : "#231e31"
        }
        border.color: control.visualFocus ? Theme.lavender
                      : control.variant === "primary" ? "#9874f5" : "#3b314d"
        Behavior on color { ColorAnimation { duration: 130 } }
    }
    opacity: enabled ? 1 : 0.48
}
