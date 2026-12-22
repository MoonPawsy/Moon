import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: window
    required property QtObject backend
    property int selectedPage: 0
    property bool closeToTray: false
    title: "Moon " + Qt.application.version
    width: 1160
    height: 760
    minimumWidth: 900
    minimumHeight: 640
    visible: true
    color: Theme.window
    font.family: Theme.bodyFont
    font.pixelSize: 14
    palette.window: Theme.window
    palette.base: Theme.inset
    palette.text: Theme.text
    palette.windowText: Theme.text
    palette.button: "#292238"
    palette.buttonText: Theme.text
    palette.highlight: Theme.purple
    palette.highlightedText: "white"
    palette.mid: Theme.border
    palette.dark: "#413754"

    onClosing: function(close) {
        close.accepted = backend.canClose
        if (!close.accepted) {
            if (closeToTray && backend.state !== "closing") hide()
            else backend.shutdown()
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0
        Rectangle {
            Layout.fillHeight: true
            Layout.preferredWidth: 206
            color: Theme.sidebar
            Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.border }

            ColumnLayout {
                anchors.fill: parent
                anchors.leftMargin: 17
                anchors.rightMargin: 17
                anchors.topMargin: 25
                anchors.bottomMargin: 20
                spacing: 7
                RowLayout {
                    Layout.leftMargin: 7
                    Layout.bottomMargin: 24
                    spacing: 11
                    Rectangle {
                        Layout.preferredWidth: 40
                        Layout.preferredHeight: 40
                        radius: 12
                        gradient: Gradient {
                            GradientStop { position: 0; color: "#956cf9" }
                            GradientStop { position: 1; color: "#6042b4" }
                        }
                        Glyph { anchors.centerIn: parent; name: "moon"; ink: "white"; width: 25; height: 25 }
                    }
                    Text {
                        text: "Moon"
                        color: Theme.text
                        font.family: Theme.displayFont
                        font.pixelSize: 28
                        font.weight: Font.DemiBold
                    }
                }
                Repeater {
                    model: [
                        {label: "Главная", icon: "home"}, {label: "Команды", icon: "commands"},
                        {label: "Журнал", icon: "journal"}, {label: "Настройки", icon: "settings"}
                    ]
                    delegate: Button {
                        id: nav
                        required property int index
                        required property var modelData
                        readonly property bool selected: window.selectedPage === index
                        objectName: "nav" + index
                        Layout.fillWidth: true
                        Layout.preferredHeight: 46
                        text: modelData.label
                        hoverEnabled: true
                        onClicked: window.selectedPage = index
                        contentItem: RowLayout {
                            spacing: 11
                            Glyph {
                                name: nav.modelData.icon
                                ink: nav.selected ? Theme.lavender : Theme.muted
                                Layout.preferredWidth: 19
                                Layout.preferredHeight: 19
                            }
                            Text {
                                Layout.fillWidth: true
                                text: nav.text
                                color: nav.selected ? Theme.text : Theme.muted
                                font.pixelSize: 15
                                font.weight: nav.selected ? Font.DemiBold : Font.Normal
                                elide: Text.ElideRight
                            }
                        }
                        background: Rectangle {
                            radius: 10
                            color: nav.selected ? "#2c2241" : nav.hovered ? "#211b2e" : "transparent"
                            border.color: nav.visualFocus ? Theme.lavender : nav.selected ? "#45345e" : "transparent"
                            Behavior on color { ColorAnimation { duration: 150 } }
                        }
                    }
                }
                Item { Layout.fillHeight: true }
                Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.border }
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 9
                    Layout.leftMargin: 6
                    spacing: 7
                    Rectangle {
                        width: 7; height: 7; radius: 4
                        color: window.backend.state === "error" ? Theme.red : Theme.lavender
                    }
                    Text {
                        Layout.fillWidth: true
                        text: window.title
                        color: Theme.muted
                        font.pixelSize: 13
                    }
                }
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent
                anchors.topMargin: 30
                anchors.leftMargin: 28
                anchors.rightMargin: 19
                anchors.bottomMargin: 19
                spacing: 12
                Loader {
                    id: section
                    objectName: "section"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    sourceComponent: [dashboard, commands, journal, settings][window.selectedPage]
                    onLoaded: fade.restart()
                    NumberAnimation on opacity { id: fade; from: 0.5; to: 1; duration: 190; easing.type: Easing.OutCubic; running: false }
                }
                Panel {
                    visible: window.backend.feedback.length > 0 || window.backend.state === "closing"
                    Layout.fillWidth: true
                    Layout.preferredHeight: feedbackRow.implicitHeight + 14
                    color: "#312032"
                    border.color: "#654056"
                    RowLayout {
                        id: feedbackRow
                        anchors.fill: parent
                        anchors.margins: 7
                        Text {
                            Layout.fillWidth: true
                            Layout.leftMargin: 6
                            text: window.backend.state === "closing" ? "Завершение работы. Дождитесь текущей операции." : window.backend.feedback
                            textFormat: Text.PlainText
                            color: Theme.text
                            wrapMode: Text.Wrap
                        }
                        UiButton {
                            visible: window.backend.state !== "closing"
                            text: "Закрыть"
                            buttonHeight: 32
                            onClicked: window.backend.clearFeedback()
                        }
                    }
                }
            }
        }
    }

    Component { id: dashboard; Home { backend: window.backend; onOpenJournal: window.selectedPage = 2 } }
    Component { id: commands; CommandsPage { backend: window.backend } }
    Component { id: journal; JournalPage { backend: window.backend } }
    Component { id: settings; SettingsPage { backend: window.backend } }
}
