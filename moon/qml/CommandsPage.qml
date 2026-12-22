import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

PageScroll {
    id: page
    required property QtObject backend

    CommandEditor { id: editor; backend: page.backend }
    Dialog {
        id: confirmation
        property var command
        property string failure: ""
        anchors.centerIn: Overlay.overlay
        width: 420
        padding: 22
        modal: true
        closePolicy: Popup.CloseOnEscape
        background: Panel { color: "#201a2c"; border.color: "#473958" }
        contentItem: ColumnLayout {
            spacing: 15
            Text { text: "Удалить команду?"; color: Theme.text; font.family: Theme.displayFont; font.pixelSize: 24; font.weight: Font.DemiBold }
            Text {
                Layout.fillWidth: true
                text: confirmation.command ? "Команда «" + confirmation.command.name + "» и её фразы будут удалены." : ""
                color: Theme.muted
                wrapMode: Text.Wrap
                font.pixelSize: 14
            }
            Text {
                Layout.fillWidth: true
                visible: confirmation.failure.length > 0
                text: confirmation.failure
                color: Theme.red
                wrapMode: Text.Wrap
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                UiButton { text: "Отмена"; onClicked: confirmation.close() }
                UiButton {
                    objectName: "confirmDelete"
                    text: "Удалить"
                    variant: "danger"
                    onClicked: {
                        confirmation.failure = page.backend.deleteCommand(confirmation.command.id)
                        if (!confirmation.failure) confirmation.close()
                    }
                }
            }
        }
    }

    ColumnLayout {
        width: page.availableWidth
        spacing: 14
        RowLayout {
            Layout.fillWidth: true
            Layout.bottomMargin: 6
            PageHeader {
                Layout.fillWidth: true
                title: "Команды"
                description: "Свяжите голосовую фразу с одним действием или их последовательностью."
            }
            UiButton {
                objectName: "newCommand"
                text: "Новая команда"
                iconName: "plus"
                variant: "primary"
                onClicked: editor.edit(null)
            }
        }

        Panel {
            Layout.fillWidth: true
            visible: page.backend.commands.length === 0
            implicitHeight: emptyState.implicitHeight + 56
            ColumnLayout {
                id: emptyState
                anchors.fill: parent
                anchors.margins: 28
                spacing: 10
                Glyph { name: "commands"; Layout.preferredWidth: 29; Layout.preferredHeight: 29 }
                Text {
                    text: "Пока нет команд"
                    color: Theme.text
                    font.family: Theme.displayFont
                    font.pixelSize: 22
                    font.weight: Font.DemiBold
                }
                Text {
                    Layout.fillWidth: true
                    text: "Создайте команду и добавьте к ней фразы, которые будете произносить."
                    color: Theme.muted
                    font.family: Theme.bodyFont
                    font.pixelSize: 14
                    wrapMode: Text.Wrap
                }
            }
        }

        Repeater {
            model: page.backend.commands
            delegate: Panel {
                required property var modelData
                id: card
                Layout.fillWidth: true
                implicitHeight: details.implicitHeight + 32
                ColumnLayout {
                    id: details
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 10
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        Rectangle {
                            Layout.preferredWidth: 39
                            Layout.preferredHeight: 39
                            radius: 10; color: "#2c2240"
                            Glyph {
                                anchors.centerIn: parent
                                name: card.modelData.actions.length > 1 ? "commands" : card.modelData.kind
                                width: 19
                                height: 19
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                Layout.fillWidth: true
                                text: card.modelData.name
                                elide: Text.ElideRight
                                color: Theme.text
                                font.pixelSize: 19
                                font.weight: Font.DemiBold
                            }
                            Text { text: card.modelData.action; color: Theme.lavender; font.pixelSize: 12 }
                        }
                        Switch {
                            objectName: "commandSwitch"
                            checked: card.modelData.enabled
                            Accessible.name: "Включить команду " + card.modelData.name
                            onToggled: page.backend.setCommandEnabled(card.modelData.id, checked)
                        }
                        UiButton {
                            objectName: "editCommand"
                            text: "Изменить"
                            buttonHeight: 34
                            onClicked: editor.edit(card.modelData)
                        }
                        UiButton {
                            objectName: "deleteCommand"
                            text: "Удалить"
                            buttonHeight: 34
                            variant: "danger"
                            onClicked: {
                                confirmation.command = card.modelData
                                confirmation.failure = ""
                                confirmation.open()
                            }
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: card.modelData.target
                        color: Theme.muted
                        font.pixelSize: 13
                        wrapMode: Text.WrapAnywhere
                    }
                    Text {
                        Layout.fillWidth: true
                        text: card.modelData.phrases.map(phrase => "«" + phrase + "»").join("  ·  ")
                        color: Theme.text
                        font.pixelSize: 14
                        wrapMode: Text.Wrap
                    }
                }
            }
        }
    }
}
