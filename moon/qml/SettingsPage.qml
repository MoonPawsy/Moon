import QtQuick
import QtQuick.Layouts

PageScroll {
    id: page
    required property QtObject backend

    ColumnLayout {
        width: page.availableWidth
        spacing: 15
        PageHeader {
            Layout.fillWidth: true
            Layout.bottomMargin: 5
            title: "Настройки"
            description: "Выберите микрофон и модель распознавания русской речи."
        }

        Panel {
            Layout.fillWidth: true
            implicitHeight: microphone.implicitHeight + 38
            ColumnLayout {
                id: microphone
                anchors.fill: parent
                anchors.margins: 19
                spacing: 11
                RowLayout {
                    spacing: 8
                    Glyph { name: "mic"; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
                    Text { text: "Микрофон"; color: Theme.text; font.family: Theme.displayFont; font.pixelSize: 20; font.weight: Font.DemiBold }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    UiCombo {
                        id: deviceChoice
                        objectName: "deviceChoice"
                        Accessible.name: "Входное устройство"
                        Layout.fillWidth: true
                        model: page.backend.deviceOptions
                        currentIndex: Theme.indexFor(page.backend.deviceOptions, page.backend.selectedDevice)
                        enabled: page.backend.available && !page.backend.discovering
                        onActivated: page.backend.setDevice(currentValue)
                    }
                    UiButton {
                        text: "Обновить"
                        iconName: "refresh"
                        enabled: page.backend.available && !page.backend.discovering
                        onClicked: page.backend.refreshDevices()
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: page.backend.microphoneStatus
                    color: Theme.muted
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                }
            }
        }

        Panel {
            Layout.fillWidth: true
            implicitHeight: modelSettings.implicitHeight + 38
            ColumnLayout {
                id: modelSettings
                anchors.fill: parent
                anchors.margins: 19
                spacing: 11
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Glyph { name: "program"; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
                    Text { Layout.fillWidth: true; text: "Модель Faster Whisper"; color: Theme.text; font.family: Theme.displayFont; font.pixelSize: 20; font.weight: Font.DemiBold }
                    Badge { label: "CPU · INT8" }
                }
                UiCombo {
                    objectName: "modelChoice"
                    Accessible.name: "Модель распознавания"
                    Layout.fillWidth: true
                    model: page.backend.modelOptions
                    currentIndex: Theme.indexFor(page.backend.modelOptions, page.backend.selectedModel)
                    enabled: page.backend.available
                    onActivated: page.backend.setModel(currentValue)
                }
                Text {
                    Layout.fillWidth: true
                    text: page.backend.selectedModel === "small"
                          ? "Small быстрее и занимает меньше места на диске."
                          : "Medium требует больше памяти и времени на распознавание."
                    color: Theme.muted
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                }
                Text {
                    Layout.fillWidth: true
                    text: page.backend.modelStatus
                    color: Theme.lavender
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                }
            }
        }

        Panel {
            Layout.fillWidth: true
            implicitHeight: localData.implicitHeight + 38
            ColumnLayout {
                id: localData
                anchors.fill: parent
                anchors.margins: 19
                spacing: 9
                RowLayout {
                    spacing: 8
                    Glyph { name: "folder"; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
                    Text { text: "Папка данных"; color: Theme.text; font.family: Theme.displayFont; font.pixelSize: 20; font.weight: Font.DemiBold }
                }
                UiField {
                    Layout.fillWidth: true
                    Accessible.name: "Путь к папке данных"
                    text: page.backend.dataPath
                    readOnly: true
                    selectByMouse: true
                }
            }
        }
    }
}
