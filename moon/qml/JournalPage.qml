import QtQuick
import QtQuick.Layouts

PageScroll {
    id: page
    required property QtObject backend

    ColumnLayout {
        width: page.availableWidth
        spacing: 13
        PageHeader {
            Layout.fillWidth: true
            Layout.bottomMargin: 7
            title: "Журнал"
            description: "История распознавания и выполнения команд."
        }
        Panel {
            Layout.fillWidth: true
            visible: page.backend.journal.length === 0
            implicitHeight: emptyState.implicitHeight + 56
            ColumnLayout {
                id: emptyState
                anchors.fill: parent
                anchors.margins: 28
                spacing: 10
                Glyph { name: "journal"; Layout.preferredWidth: 29; Layout.preferredHeight: 29 }
                Text {
                    text: "Журнал пуст"
                    color: Theme.text
                    font.family: Theme.displayFont
                    font.pixelSize: 22
                    font.weight: Font.DemiBold
                }
                Text {
                    Layout.fillWidth: true
                    text: "Запишите фразу или проверьте команду текстом на главной."
                    color: Theme.muted
                    font.pixelSize: 14
                    wrapMode: Text.Wrap
                }
            }
        }
        Repeater {
            model: page.backend.journal
            delegate: Panel {
                id: eventCard
                required property var modelData
                Layout.fillWidth: true
                implicitHeight: eventDetails.implicitHeight + 32
                ColumnLayout {
                    id: eventDetails
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 9
                        Glyph { name: eventCard.modelData.source === "voice" ? "mic" : "text"; Layout.preferredWidth: 17; Layout.preferredHeight: 17 }
                        Text {
                            Layout.fillWidth: true
                            text: eventCard.modelData.sourceLabel + "  ·  " + eventCard.modelData.time
                            color: Theme.muted
                            font.pixelSize: 13
                            elide: Text.ElideRight
                        }
                        Badge {
                            label: eventCard.modelData.outcomeLabel
                            ink: Theme.outcomeColor(eventCard.modelData.outcome)
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: text.length > 0
                        text: eventCard.modelData.text ? "«" + eventCard.modelData.text + "»" : ""
                        textFormat: Text.PlainText
                        color: Theme.text
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                        wrapMode: Text.Wrap
                    }
                    Text {
                        Layout.fillWidth: true
                        text: (eventCard.modelData.command_name ? eventCard.modelData.command_name + " · " : "") + eventCard.modelData.message
                        textFormat: Text.PlainText
                        color: Theme.muted
                        font.pixelSize: 14
                        wrapMode: Text.Wrap
                    }
                }
            }
        }
        UiButton {
            visible: page.backend.moreEvents
            Layout.alignment: Qt.AlignHCenter
            text: "Показать более ранние события"
            onClicked: page.backend.loadMoreEvents()
        }
    }
}
