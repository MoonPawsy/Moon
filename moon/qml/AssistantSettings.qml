import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: settings
    required property QtObject backend
    spacing: 15
    Component.onCompleted: backend.refreshOllamaModels()

    Panel {
        Layout.fillWidth: true
        implicitHeight: chat.implicitHeight + 38
        ColumnLayout {
            id: chat
            anchors.fill: parent
            anchors.margins: 19
            spacing: 10
            Text {
                text: "Диалог · Ollama"
                color: Theme.text
                font.family: Theme.displayFont
                font.pixelSize: 20
                font.weight: Font.DemiBold
            }
            RowLayout {
                Layout.fillWidth: true
                UiCombo {
                    objectName: "ollamaChoice"
                    Layout.fillWidth: true
                    Accessible.name: "Установленная модель Ollama"
                    model: settings.backend.ollamaOptions
                    currentIndex: Theme.indexFor(settings.backend.ollamaOptions, settings.backend.ollamaModel)
                    enabled: settings.backend.available && !settings.backend.ollamaLoading
                    onActivated: settings.backend.setOllamaModel(currentValue)
                }
                UiButton {
                    text: "Обновить"
                    iconName: "refresh"
                    enabled: !settings.backend.ollamaLoading && settings.backend.state !== "closing"
                    onClicked: settings.backend.refreshOllamaModels()
                }
            }
            Text {
                Layout.fillWidth: true
                text: settings.backend.ollamaStatus
                color: Theme.muted
                font.pixelSize: 13
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
            Label { text: "Личность Лукаса"; color: Theme.muted }
            ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: 82
                clip: true
                background: Rectangle { radius: 9; color: Theme.inset; border.color: Theme.border }
                TextArea {
                    id: personality
                    objectName: "personalityField"
                    Component.onCompleted: text = settings.backend.personality
                    color: Theme.text
                    font.pixelSize: 14
                    wrapMode: TextEdit.Wrap
                    padding: 11
                    background: null
                    Accessible.name: "Описание личности Лукаса"
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Switch {
                    Layout.fillWidth: true
                    text: "Продолжать голосовой диалог"
                    checked: settings.backend.followupEnabled
                    enabled: settings.backend.state !== "closing"
                    onToggled: settings.backend.setFollowupEnabled(checked)
                }
                UiButton {
                    text: "Сохранить описание"
                    enabled: personality.text !== settings.backend.personality && personality.text.length <= 1000
                    onClicked: if (settings.backend.setPersonality(personality.text)) personality.text = settings.backend.personality
                }
            }
            Text {
                Layout.fillWidth: true
                text: personality.text.length > 1000 ? "Описание вмещает до 1000 символов."
                      : "При включённом прослушивании можно ответить в течение 8 секунд."
                color: personality.text.length > 1000 ? Theme.red : Theme.muted
                font.pixelSize: 13
                wrapMode: Text.Wrap
            }
        }
    }

    Panel {
        Layout.fillWidth: true
        implicitHeight: speech.implicitHeight + 38
        ColumnLayout {
            id: speech
            anchors.fill: parent
            anchors.margins: 19
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: "Озвучивание · Dialogs-RU"
                    color: Theme.text
                    font.family: Theme.displayFont
                    font.pixelSize: 20
                    font.weight: Font.DemiBold
                }
                Switch {
                    text: "Озвучивать ответы"
                    checked: settings.backend.speechEnabled
                    enabled: settings.backend.state !== "closing"
                    onToggled: settings.backend.setSpeechOption("enabled", checked ? "1" : "0")
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Label { text: "Голос"; color: Theme.muted }
                UiCombo {
                    objectName: "voiceChoice"
                    Layout.fillWidth: true
                    Accessible.name: "Голос Лукаса"
                    model: settings.backend.voiceOptions
                    currentIndex: Theme.indexFor(settings.backend.voiceOptions, settings.backend.speechVoice)
                    onActivated: settings.backend.setSpeechOption("voice", currentValue)
                }
                UiButton {
                    objectName: "previewVoice"
                    text: settings.backend.canStopResponse ? "Остановить ответ" : "Прослушать"
                    enabled: settings.backend.canStopResponse ||
                             (settings.backend.available && !settings.backend.discovering && settings.backend.speechVolume > 0)
                    onClicked: settings.backend.canStopResponse ? settings.backend.stopResponse() : settings.backend.previewVoice()
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Label { text: "Скорость"; color: Theme.muted }
                UiCombo {
                    Layout.fillWidth: true
                    Accessible.name: "Скорость речи"
                    model: settings.backend.speechRateOptions
                    currentIndex: Theme.indexFor(settings.backend.speechRateOptions, settings.backend.speechRate)
                    onActivated: settings.backend.setSpeechOption("rate", currentValue)
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Label { text: "Интонация"; color: Theme.muted }
                UiCombo {
                    objectName: "emotionChoice"
                    Layout.fillWidth: true
                    Accessible.name: "Эмоциональная окраска речи"
                    model: settings.backend.speechEmotionOptions
                    currentIndex: Theme.indexFor(settings.backend.speechEmotionOptions, settings.backend.speechEmotion)
                    onActivated: settings.backend.setSpeechOption("emotion", currentValue)
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Label { text: "Громкость"; color: Theme.muted }
                Slider {
                    id: volume
                    Layout.fillWidth: true
                    Accessible.name: "Громкость речи"
                    from: 0
                    to: 100
                    stepSize: 1
                    value: settings.backend.speechVolume
                    onMoved: settings.backend.setSpeechOption("volume", String(Math.round(value)))
                }
                Label { text: Math.round(volume.visualPosition * 100) + "%"; color: Theme.muted }
            }
            Text {
                Layout.fillWidth: true
                text: settings.backend.speechStatus
                textFormat: Text.PlainText
                color: Theme.muted
                font.pixelSize: 13
                wrapMode: Text.Wrap
            }
        }
    }
}
