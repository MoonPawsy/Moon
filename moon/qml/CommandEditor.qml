import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs as Native
import QtQuick.Layouts

Dialog {
    id: editor
    required property QtObject backend
    property int commandId: 0
    property string failure: ""
    readonly property string kind: actionType.currentValue || "program"
    modal: true
    focus: true
    width: 540
    padding: 22
    anchors.centerIn: Overlay.overlay
    closePolicy: Popup.CloseOnEscape

    function edit(command) {
        commandId = command ? command.id : 0
        commandName.text = command ? command.name : ""
        actionType.currentIndex = Theme.indexFor(backend.actionOptions, command ? command.kind : "program")
        target.text = command ? command.target : ""
        phrases.text = command ? command.phrases.join("\n") : ""
        spokenResponse.text = command ? command.response : ""
        enabledBox.checked = command ? command.enabled : true
        failure = ""
        open()
    }

    onOpened: commandName.forceActiveFocus()
    background: Panel { color: "#201a2c"; border.color: "#473958" }

    Native.FileDialog {
        id: filePicker
        title: editor.kind === "program" ? "Выберите программу" : "Выберите файл"
        nameFilters: editor.kind === "program" ? ["Программы (*.exe)"] : ["Все файлы (*)"]
        onAccepted: target.text = editor.backend.localPath(selectedFile)
    }
    Native.FolderDialog {
        id: folderPicker
        title: "Выберите папку"
        onAccepted: target.text = editor.backend.localPath(selectedFolder)
    }

    contentItem: ColumnLayout {
        spacing: 8
        Accessible.name: editor.commandId ? "Редактирование команды" : "Новая команда"
        Text {
            Layout.fillWidth: true
            Layout.bottomMargin: 8
            text: editor.commandId ? "Редактирование команды" : "Новая команда"
            color: Theme.text
            font.family: Theme.displayFont
            font.pixelSize: 26
            font.weight: Font.DemiBold
        }
        Label { text: "Название"; color: Theme.muted }
        UiField {
            id: commandName
            objectName: "commandName"
            Layout.fillWidth: true
            Accessible.name: "Название команды"
            placeholderText: "Например, Блокнот"
        }
        Label { Layout.topMargin: 3; text: "Действие"; color: Theme.muted }
        UiCombo {
            id: actionType
            objectName: "actionType"
            Layout.fillWidth: true
            Accessible.name: "Действие"
            model: editor.backend.actionOptions
        }
        Label { Layout.topMargin: 3; text: editor.kind === "website" ? "Адрес сайта" : "Полный путь"; color: Theme.muted }
        RowLayout {
            Layout.fillWidth: true
            UiField {
                id: target
                objectName: "commandTarget"
                Layout.fillWidth: true
                Accessible.name: editor.kind === "website" ? "Адрес сайта" : "Полный путь"
                placeholderText: editor.kind === "website" ? "https://example.org"
                                 : editor.kind === "program" ? "C:\\Windows\\System32\\notepad.exe" : "C:\\Пользователи\\…"
            }
            UiButton {
                visible: editor.kind !== "website"
                text: "Выбрать…"
                onClicked: editor.kind === "folder" ? folderPicker.open() : filePicker.open()
            }
        }
        Label { Layout.topMargin: 3; text: "Голосовые фразы · по одной на строку"; color: Theme.muted }
        ScrollView {
            Layout.fillWidth: true
            Layout.preferredHeight: 105
            clip: true
            background: Rectangle {
                radius: 9
                color: Theme.inset
                border.color: phrases.activeFocus ? Theme.lavender : Theme.border
            }
            TextArea {
                id: phrases
                objectName: "commandPhrases"
                Accessible.name: "Голосовые фразы"
                padding: 11
                font.family: Theme.bodyFont
                font.pixelSize: 14
                color: Theme.text
                placeholderTextColor: Theme.muted
                selectionColor: Theme.purple
                wrapMode: TextEdit.Wrap
                placeholderText: "Открой блокнот\nЗапусти блокнот"
                background: null
            }
        }
        UiField {
            id: spokenResponse
            objectName: "commandResponse"
            Layout.fillWidth: true
            maximumLength: 500
            Accessible.name: "Голосовой ответ команды"
            placeholderText: "Голосовой ответ после выполнения (необязательно)"
        }
        CheckBox { id: enabledBox; text: "Команда включена" }
        Text {
            Layout.fillWidth: true
            visible: editor.failure.length > 0
            text: editor.failure
            color: Theme.red
            wrapMode: Text.Wrap
            font.pixelSize: 13
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 5
            Item { Layout.fillWidth: true }
            UiButton { text: "Отмена"; onClicked: editor.close() }
            UiButton {
                objectName: "saveCommand"
                text: "Сохранить"
                variant: "primary"
                onClicked: {
                    editor.failure = editor.backend.saveCommand(editor.commandId, commandName.text,
                                                                editor.kind, target.text, phrases.text,
                                                                enabledBox.checked, spokenResponse.text)
                    if (!editor.failure) editor.close()
                }
            }
        }
    }
}
