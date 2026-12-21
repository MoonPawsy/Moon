import QtQuick
import QtQuick.Controls

ScrollView {
    id: view
    clip: true
    contentWidth: availableWidth
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    ScrollBar.vertical.policy: ScrollBar.AsNeeded
    rightPadding: 9
}
