import QtQuick
import QtQuick.Layouts

PageScroll {
    id: page
    required property QtObject backend
    signal openJournal()
    readonly property bool recording: backend.state === "recording"
    readonly property bool autoRecording: backend.state === "auto_recording"
    readonly property var event: backend.lastEvent
    readonly property bool hasEvent: event.id !== undefined
    readonly property bool active: (!backend.available && !recording)
                                   || ["wake_loading", "wake_starting", "wake_prompt"].includes(backend.state)
    readonly property bool problem: ["error", "wake_error"].includes(backend.state)

    function guidance() {
        if (backend.stopListening)
            return "Для остановки скажите «" + backend.stopPhrase + "» или нажмите кнопку."
        switch (backend.state) {
        case "starting": return "Открываем выбранное устройство ввода."
        case "wake_starting": return "Подключаем микрофон для голосовой активации."
        case "wake_loading": return backend.activationStatus
        case "listening": return "Произнесите «" + backend.activationPhrase + "» и дождитесь звукового сигнала."
        case "wake_prompt": return "Дождитесь сигнала и произнесите команду."
        case "auto_recording": return "Произнесите команду. Пауза в речи завершит запись."
        case "wake_error": return backend.activationStatus
        case "recording": return "Произнесите команду и нажмите «Остановить запись»."
        case "finishing": return "Подготавливаем звук к распознаванию."
        case "loading": return "При первом запуске модель скачивается из интернета."
        case "recognizing": return "Преобразуем запись в текст."
        case "asking": return "Локальная модель Ollama обрабатывает ваш вопрос."
        case "tts_loading": return backend.speechStatus
        case "synthesizing": return "Готовим голосовой ответ."
        case "speaking": return "Прослушивание возобновится после ответа."
        case "stopping": return "Завершаем генерацию и воспроизведение."
        case "followup": return "Можно продолжить разговор без фразы активации. На ответ есть 8 секунд."
        case "executing": return "Запускаем действие для найденной команды."
        case "closing": return "Дожидаемся завершения текущей операции."
        case "error": return "Подробности доступны в последнем событии."
        default: return "Начните запись, чтобы произнести одну из сохранённых команд."
        }
    }

    ColumnLayout {
        width: page.availableWidth
        spacing: 20
        PageHeader {
            Layout.fillWidth: true
            title: "Голосовой помощник"
            description: "Записывайте фразы и запускайте свои команды."
        }

        Panel {
            Layout.fillWidth: true
            Layout.preferredHeight: 334
            color: "#1a1429"
            border.color: "#3f3056"
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: "#241936" }
                GradientStop { position: 1; color: "#191523" }
            }

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 14
                anchors.rightMargin: 28
                spacing: 14
                Orb {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumWidth: 260
                    Layout.preferredWidth: 400
                    activity: page.backend.state
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 312
                    Layout.minimumWidth: 224
                    Layout.alignment: Qt.AlignVCenter
                    spacing: 13
                    Badge {
                        label: page.recording || page.autoRecording || ["listening", "followup"].includes(page.backend.state)
                               ? "Микрофон включён" : page.active ? "В процессе" : page.problem ? "Ошибка" : "В ожидании"
                        ink: page.recording || page.autoRecording ? "#efa5fa" : page.problem ? Theme.red : Theme.lavender
                    }
                    Text {
                        Layout.fillWidth: true
                        text: page.backend.statusLabel
                        color: Theme.text
                        font.family: Theme.displayFont
                        font.pixelSize: 29
                        font.weight: Font.DemiBold
                        wrapMode: Text.Wrap
                    }
                    Text {
                        Layout.fillWidth: true
                        Layout.minimumHeight: 42
                        text: page.guidance()
                        color: Theme.muted
                        font.family: Theme.bodyFont
                        font.pixelSize: 15
                        wrapMode: Text.Wrap
                    }
                    UiButton {
                        objectName: "recordButton"
                        Layout.topMargin: 5
                        buttonHeight: 49
                        text: page.backend.canStopResponse ? "Остановить ответ"
                              : page.recording ? "Остановить запись" : page.autoRecording ? "Начать ручную запись" : "Начать запись"
                        iconName: page.recording || page.backend.canStopResponse ? "stop" : "mic"
                        variant: "primary"
                        enabled: (page.backend.available && !page.backend.discovering) || page.recording || page.backend.canStopResponse
                        onClicked: page.backend.canStopResponse ? page.backend.stopResponse() : page.backend.toggleRecording()
                    }
                    Text {
                        visible: !page.backend.canStopResponse && page.backend.state !== "stopping"
                        text: page.recording ? "00:" + String(page.backend.seconds).padStart(2, "0") + " / 00:30"
                                             : "До 30 секунд на запись"
                        color: Theme.muted
                        font.pixelSize: 12
                        font.family: Theme.bodyFont
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 16
            Panel {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Layout.fillHeight: true
                implicitHeight: textTest.implicitHeight + 36
                ColumnLayout {
                    id: textTest
                    anchors.fill: parent
                    anchors.margins: 18
                    spacing: 9
                    RowLayout {
                        spacing: 9
                        Glyph { name: "text"; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
                        Text { text: "Команда или вопрос"; color: Theme.text; font.family: Theme.displayFont; font.pixelSize: 19; font.weight: Font.DemiBold }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "Введите команду или напишите Лукасу."
                        color: Theme.muted
                        font.family: Theme.bodyFont
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.topMargin: 5
                        spacing: 8
                        UiField {
                            id: typed
                            objectName: "textCommand"
                            Layout.fillWidth: true
                            placeholderText: "Введите сообщение"
                            Accessible.name: "Команда или вопрос"
                            maximumLength: 2000
                            enabled: page.backend.available
                            onAccepted: if (text.trim().length > 0) page.backend.testText(text)
                        }
                        UiButton {
                            objectName: "testButton"
                            text: "Отправить"
                            enabled: page.backend.available && typed.text.trim().length > 0
                            onClicked: page.backend.testText(typed.text)
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
            }
            Panel {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Layout.fillHeight: true
                implicitHeight: recent.implicitHeight + 36
                ColumnLayout {
                    id: recent
                    anchors.fill: parent
                    anchors.margins: 18
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 9
                        Glyph { name: "journal"; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
                        Text { Layout.fillWidth: true; text: "Последнее событие"; color: Theme.text; font.family: Theme.displayFont; font.pixelSize: 19; font.weight: Font.DemiBold; elide: Text.ElideRight }
                    }
                    Badge {
                        visible: page.hasEvent
                        label: page.event.outcomeLabel || ""
                        ink: Theme.outcomeColor(page.event.outcome)
                    }
                    Text {
                        Layout.fillWidth: true
                        text: page.hasEvent ? (page.event.text ? "«" + page.event.text + "» · " : "") + page.event.message
                                            : "Здесь появится результат записи или проверки команды."
                        textFormat: Text.PlainText
                        color: Theme.muted
                        font.family: Theme.bodyFont
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                        maximumLineCount: 3
                        elide: Text.ElideRight
                    }
                    UiButton {
                        visible: page.hasEvent
                        text: page.event.outcome === "answer" && page.backend.dialogue.length ? "Открыть диалог" : "Открыть журнал"
                        iconName: "arrow"
                        buttonHeight: 34
                        onClicked: {
                            if (page.event.outcome === "answer" && page.backend.dialogue.length) {
                                page.contentItem.contentY = Math.max(0, Math.min(dialoguePanel.y,
                                                                                page.contentHeight - page.availableHeight))
                            } else {
                                page.openJournal()
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
            }
        }
        DialoguePanel {
            id: dialoguePanel
            Layout.fillWidth: true
            visible: page.backend.dialogue.length > 0
            backend: page.backend
        }
    }
}
