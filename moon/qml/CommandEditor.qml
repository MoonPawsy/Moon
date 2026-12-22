import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs as Native
import QtQuick.Layouts

Dialog {
    id: editor
    objectName: "commandEditor"
    required property QtObject backend
    property int commandId: 0
    property string failure: ""
    property var actions: []
    property int editedIndex: -1
    property bool recordingHotkey: false
    readonly property string kind: actionType.currentValue || "program"
    readonly property bool needsPath: ["program", "website", "file", "folder"].includes(kind)
    readonly property bool needsPercent: ["set", "up", "down"].includes(volumeMode.currentValue)
    readonly property bool canSetDelay: editedIndex > 0 || (editedIndex === -1 && actions.length > 0)
    modal: true
    focus: true
    width: Math.min(600, Overlay.overlay ? Overlay.overlay.width - 32 : 600)
    height: Math.min(720, Overlay.overlay ? Overlay.overlay.height - 36 : 720)
    padding: 22
    anchors.centerIn: Overlay.overlay
    closePolicy: Popup.CloseOnEscape

    function resetDraft() {
        recordingHotkey = false
        editedIndex = -1
        target.text = ""
        volumeMode.currentIndex = 0
        volumeValue.text = "50"
        mediaMode.currentIndex = 0
        pause.text = ""
        failure = ""
    }

    function edit(command) {
        commandId = command ? command.id : 0
        commandName.text = command ? command.name : ""
        actions = command ? command.actions.slice() : []
        actionType.currentIndex = 0
        phrases.text = command ? command.phrases.join("\n") : ""
        spokenResponse.text = command ? command.response : ""
        enabledBox.checked = command ? command.enabled : true
        resetDraft()
        scroll.contentItem.contentY = 0
        open()
    }

    function editAction(index) {
        const item = actions[index]
        resetDraft()
        editedIndex = index
        actionType.currentIndex = Theme.indexFor(backend.actionOptions, item.kind)
        pause.text = item.delay_ms ? String(item.delay_ms) : ""
        if (item.kind === "volume") {
            const options = item.target.split(":")
            volumeMode.currentIndex = Theme.indexFor(backend.volumeActions, options[0])
            volumeValue.text = options.length > 1 ? options[1] : "50"
        } else if (item.kind === "media") {
            mediaMode.currentIndex = Theme.indexFor(backend.mediaActions, item.target)
        } else {
            target.text = item.target
        }
        Qt.callLater(() => {
            const viewport = scroll.contentItem
            viewport.contentY = Math.min(Math.max(0, actionType.y - 10),
                                        Math.max(0, viewport.contentHeight - viewport.height))
            actionType.forceActiveFocus()
        })
    }

    function applyDraft() {
        if (canSetDelay && pause.text && !pause.acceptableInput) {
            failure = "Укажите паузу от 0 до " + backend.maxActionDelay + " мс."
            return false
        }
        let value = target.text
        if (kind === "media") value = mediaMode.currentValue
        if (kind === "volume") value = volumeMode.currentValue + (needsPercent ? ":" + volumeValue.text : "")
        const item = backend.validateCommandAction(kind, value, canSetDelay ? Number(pause.text) : 0)
        if (item.error) {
            failure = item.error
            return false
        }
        const list = actions.slice()
        if (editedIndex < 0) list.push(item)
        else list[editedIndex] = item
        actions = list
        resetDraft()
        return true
    }

    function removeAction(index) {
        const list = actions.slice()
        list.splice(index, 1)
        if (index === 0 && list.length) list[0] = Object.assign({}, list[0], { delay_ms: 0 })
        actions = list
        failure = ""
    }

    function moveAction(from, to) {
        const list = actions.slice()
        list[from] = Object.assign({}, actions[to], { delay_ms: actions[from].delay_ms })
        list[to] = Object.assign({}, actions[from], { delay_ms: actions[to].delay_ms })
        actions = list
        failure = ""
    }

    onOpened: commandName.forceActiveFocus()
    onClosed: recordingHotkey = false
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
        spacing: 10
        Accessible.name: editor.commandId ? "Редактирование команды" : "Новая команда"
        Text {
            Layout.fillWidth: true
            text: editor.commandId ? "Редактирование команды" : "Новая команда"
            color: Theme.text
            font.family: Theme.displayFont
            font.pixelSize: 26
            font.weight: Font.DemiBold
        }
        ScrollView {
            id: scroll
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: actionFields.width
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ScrollBar.vertical.policy: scroll.contentHeight > scroll.availableHeight ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff

            ColumnLayout {
                id: actionFields
                width: Math.max(0, scroll.availableWidth - (scroll.ScrollBar.vertical.visible ? scroll.ScrollBar.vertical.width + 8 : 0))
                spacing: 8
                Label { text: "Название"; color: Theme.muted }
                UiField {
                    id: commandName
                    objectName: "commandName"
                    Layout.fillWidth: true
                    Accessible.name: "Название команды"
                    placeholderText: "Например, Музыка"
                }
                Label { Layout.topMargin: 3; text: "Действия"; color: Theme.muted }
                Repeater {
                    model: editor.actions
                    delegate: Panel {
                        id: actionRow
                        required property int index
                        required property var modelData
                        Layout.fillWidth: true
                        implicitHeight: row.implicitHeight + 14
                        border.color: editor.editedIndex === index ? Theme.lavender : Theme.border
                        RowLayout {
                            id: row
                            anchors.fill: parent
                            anchors.margins: 7
                            spacing: 5
                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.leftMargin: 5
                                spacing: 3
                                Text {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: (actionRow.index + 1) + ". " + actionRow.modelData.label
                                    color: Theme.text
                                    font.pixelSize: 14
                                    elide: Text.ElideRight
                                }
                                Text {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: actionRow.modelData.detail
                                          + (actionRow.modelData.delay_ms ? " · пауза " + actionRow.modelData.delay_ms + " мс" : "")
                                    color: Theme.muted
                                    font.pixelSize: 12
                                    elide: Text.ElideRight
                                }
                            }
                            UiButton {
                                text: "↑"
                                buttonHeight: 32
                                Layout.preferredWidth: 36
                                Accessible.name: "Переместить действие вверх"
                                enabled: editor.editedIndex < 0 && actionRow.index > 0
                                onClicked: editor.moveAction(actionRow.index, actionRow.index - 1)
                            }
                            UiButton {
                                text: "↓"
                                buttonHeight: 32
                                Layout.preferredWidth: 36
                                Accessible.name: "Переместить действие вниз"
                                enabled: editor.editedIndex < 0 && actionRow.index < editor.actions.length - 1
                                onClicked: editor.moveAction(actionRow.index, actionRow.index + 1)
                            }
                            UiButton {
                                objectName: "editAction"
                                text: "Изменить"
                                buttonHeight: 32
                                enabled: editor.editedIndex < 0
                                onClicked: editor.editAction(actionRow.index)
                            }
                            UiButton {
                                objectName: "removeAction"
                                iconName: "close"
                                variant: "danger"
                                buttonHeight: 32
                                Accessible.name: "Удалить действие"
                                enabled: editor.editedIndex < 0
                                onClicked: editor.removeAction(actionRow.index)
                            }
                        }
                    }
                }
                UiCombo {
                    id: actionType
                    objectName: "actionType"
                    Layout.fillWidth: true
                    Accessible.name: "Действие"
                    model: editor.backend.actionOptions
                    onActivated: {
                        editor.recordingHotkey = false
                        target.text = ""
                        editor.failure = ""
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: editor.needsPath
                    UiField {
                        id: target
                        objectName: "commandTarget"
                        Layout.fillWidth: true
                        Accessible.name: editor.kind === "website" ? "Адрес сайта"
                                         : editor.kind === "hotkey" ? "Комбинация клавиш" : "Полный путь"
                        placeholderText: editor.kind === "website" ? "https://example.org"
                                         : editor.kind === "hotkey" ? "Ctrl+Shift+S"
                                         : editor.kind === "program" ? "C:\\Windows\\System32\\notepad.exe" : "Полный путь"
                    }
                    UiButton {
                        visible: editor.needsPath && editor.kind !== "website"
                        text: "Выбрать…"
                        onClicked: editor.kind === "folder" ? folderPicker.open() : filePicker.open()
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: editor.kind === "hotkey"
                    spacing: 8
                    UiField {
                        id: hotkeyField
                        objectName: "hotkeyField"
                        Layout.fillWidth: true
                        readOnly: true
                        text: target.text
                        Accessible.name: "Записанная комбинация клавиш"
                        placeholderText: editor.recordingHotkey ? "Нажмите комбинацию клавиш" : "Комбинация не записана"
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        UiButton {
                            objectName: "recordHotkey"
                            text: editor.recordingHotkey ? "Ожидание клавиш…" : "Записать комбинацию"
                            enabled: !editor.recordingHotkey
                            onClicked: {
                                editor.failure = ""
                                editor.recordingHotkey = true
                                keyCapture.forceActiveFocus()
                            }
                        }
                        UiButton {
                            objectName: "cancelHotkey"
                            text: "Отменить запись"
                            visible: editor.recordingHotkey
                            onClicked: { editor.recordingHotkey = false; hotkeyField.forceActiveFocus() }
                        }
                        UiButton {
                            objectName: "clearHotkey"
                            text: "Очистить"
                            enabled: !editor.recordingHotkey && target.text.length > 0
                            onClicked: { target.text = ""; editor.failure = "" }
                        }
                        Item { Layout.fillWidth: true }
                    }
                    Item {
                        id: keyCapture
                        objectName: "keyCapture"
                        width: 0; height: 0
                        onActiveFocusChanged: if (!activeFocus && editor.recordingHotkey) editor.recordingHotkey = false
                        Keys.onShortcutOverride: event => { if (editor.recordingHotkey) event.accepted = true }
                        Keys.onPressed: event => {
                            if (!editor.recordingHotkey) return
                            event.accepted = true
                            if (event.isAutoRepeat) return
                            const captured = editor.backend.captureHotkey(event.key, event.modifiers, event.nativeScanCode)
                            if (captured.error) { editor.failure = captured.error; return }
                            if (captured.value) {
                                target.text = captured.value
                                editor.recordingHotkey = false
                                editor.failure = ""
                                hotkeyField.forceActiveFocus()
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: editor.kind === "volume"
                    UiCombo {
                        id: volumeMode
                        objectName: "volumeMode"
                        Layout.fillWidth: true
                        Accessible.name: "Действие с громкостью"
                        model: editor.backend.volumeActions
                    }
                    UiField {
                        id: volumeValue
                        objectName: "volumeValue"
                        visible: editor.needsPercent
                        Layout.preferredWidth: 90
                        Accessible.name: "Проценты"
                        inputMethodHints: Qt.ImhDigitsOnly
                        validator: IntValidator { bottom: volumeMode.currentValue === "set" ? 0 : 1; top: 100 }
                    }
                    Label { visible: editor.needsPercent; text: "%"; color: Theme.muted }
                }
                UiCombo {
                    id: mediaMode
                    objectName: "mediaMode"
                    Layout.fillWidth: true
                    visible: editor.kind === "media"
                    Accessible.name: "Действие для плеера"
                    model: editor.backend.mediaActions
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: editor.canSetDelay
                    Label {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: "Пауза перед действием, мс"
                        color: Theme.muted
                        wrapMode: Text.WordWrap
                    }
                    UiField {
                        id: pause
                        objectName: "actionDelay"
                        Layout.preferredWidth: 90
                        Accessible.name: "Пауза перед действием в миллисекундах"
                        inputMethodHints: Qt.ImhDigitsOnly
                        placeholderText: "0"
                        validator: IntValidator { bottom: 0; top: editor.backend.maxActionDelay }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Item { Layout.fillWidth: true }
                    UiButton { visible: editor.editedIndex >= 0; text: "Отменить"; onClicked: editor.resetDraft() }
                    UiButton {
                        objectName: "addAction"
                        text: editor.editedIndex < 0 ? "Добавить действие" : "Сохранить действие"
                        iconName: editor.editedIndex < 0 ? "plus" : ""
                        onClicked: editor.applyDraft()
                    }
                }
                Label { Layout.topMargin: 3; text: "Голосовые фразы · по одной на строку"; color: Theme.muted }
                ScrollView {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 92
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
                        placeholderText: "Включи музыку\nЗапусти музыку"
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
            }
        }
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
            Item { Layout.fillWidth: true }
            UiButton { text: "Отмена"; onClicked: editor.close() }
            UiButton {
                objectName: "saveCommand"
                text: "Сохранить"
                variant: "primary"
                onClicked: {
                    if (editor.editedIndex >= 0 && !editor.applyDraft()) return
                    editor.failure = editor.backend.saveCommandActions(editor.commandId, commandName.text, editor.actions,
                                                                       phrases.text, enabledBox.checked, spokenResponse.text)
                    if (!editor.failure) editor.close()
                }
            }
        }
    }
}
