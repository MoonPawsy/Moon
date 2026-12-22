import QtQuick
import QtQuick.Layouts

Panel {
    id: panel
    required property QtObject backend
    implicitHeight: content.implicitHeight + 36

    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: 18
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: "Диалог с Лукасом"
                color: Theme.text
                font.family: Theme.displayFont
                font.pixelSize: 20
                font.weight: Font.DemiBold
            }
            UiButton {
                objectName: "clearDialogue"
                text: "Очистить контекст"
                enabled: panel.backend.available
                onClicked: panel.backend.clearDialogue()
            }
        }
        Repeater {
            model: panel.backend.dialogue
            delegate: Panel {
                required property var modelData
                Layout.fillWidth: true
                implicitHeight: turn.implicitHeight + 24
                color: Theme.inset
                ColumnLayout {
                    id: turn
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 7
                    Text {
                        Layout.fillWidth: true
                        text: "Вы · " + modelData.question
                        textFormat: Text.PlainText
                        color: Theme.muted
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                    }
                    Text {
                        Layout.fillWidth: true
                        text: modelData.answer
                        textFormat: Text.PlainText
                        color: Theme.text
                        font.pixelSize: 15
                        wrapMode: Text.Wrap
                    }
                }
            }
        }
    }
}
