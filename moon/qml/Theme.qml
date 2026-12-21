pragma Singleton
import QtQuick

QtObject {
    readonly property color window: "#111017"
    readonly property color sidebar: "#15131d"
    readonly property color panel: "#191722"
    readonly property color inset: "#13121b"
    readonly property color border: "#2e293d"
    readonly property color text: "#f4f0fc"
    readonly property color muted: "#aea6c1"
    readonly property color lavender: "#c9b5ff"
    readonly property color purple: "#7951e4"
    readonly property color green: "#8ae6bb"
    readonly property color amber: "#f0c38d"
    readonly property color red: "#ff9da9"
    readonly property string displayFont: "Segoe UI Variable"
    readonly property string bodyFont: "Segoe UI"

    function outcomeColor(outcome) {
        if (outcome === "done") return green
        if (outcome === "error") return red
        if (outcome === "unmatched") return amber
        return muted
    }

    function indexFor(options, value) {
        for (let i = 0; i < options.length; i++) {
            if (options[i].id === value) return i
        }
        return 0
    }
}
