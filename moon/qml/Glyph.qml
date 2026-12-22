import QtQuick

Canvas {
    id: glyph
    property string name: "moon"
    property color ink: Theme.lavender
    implicitWidth: 20
    implicitHeight: 20
    onNameChanged: requestPaint()
    onInkChanged: requestPaint()
    onPaint: {
        const c = getContext("2d")
        c.reset()
        c.scale(width / 24, height / 24)
        c.strokeStyle = ink
        c.fillStyle = ink
        c.lineWidth = 1.65
        c.lineCap = "round"
        c.lineJoin = "round"
        function path(points) {
            c.beginPath()
            c.moveTo(points[0], points[1])
            for (let i = 2; i < points.length; i += 2) c.lineTo(points[i], points[i + 1])
            c.stroke()
        }
        function arc(x, y, r, a, b) {
            c.beginPath()
            c.arc(x, y, r, a, b)
            c.stroke()
        }
        switch (name) {
        case "moon":
            c.beginPath()
            c.moveTo(13, 3.2)
            c.bezierCurveTo(6, 2.8, 2.7, 7.5, 4.1, 13.4)
            c.bezierCurveTo(5.6, 20.2, 14.8, 22.8, 19.2, 16.3)
            c.bezierCurveTo(12, 17.1, 8.9, 9.8, 13, 3.2)
            c.stroke()
            path([18, 4, 18, 10]); path([15, 7, 21, 7])
            break
        case "home":
            path([3, 10.5, 12, 3, 21, 10.5, 19, 10.5, 19, 21, 14, 21, 14, 15, 10, 15, 10, 21, 5, 21, 5, 10.5, 3, 10.5])
            break
        case "commands":
            path([8, 4, 3, 4, 3, 20, 21, 20, 21, 4, 16, 4]); path([8, 4, 8, 8, 16, 8, 16, 4, 8, 4])
            path([7, 12, 17, 12]); path([7, 16, 14, 16])
            break
        case "journal":
            arc(12, 12, 8.5, 0, Math.PI * 2)
            path([12, 7, 12, 12, 15.5, 14.3])
            break
        case "settings":
            path([4, 6, 20, 6]); path([4, 12, 20, 12]); path([4, 18, 20, 18])
            c.fillRect(8, 3.8, 2.4, 4.4); c.fillRect(15, 9.8, 2.4, 4.4); c.fillRect(10, 15.8, 2.4, 4.4)
            break
        case "mic":
            c.beginPath()
            c.roundedRect(9, 3, 6, 12, 3, 3)
            c.stroke()
            arc(12, 12, 6.5, 0, Math.PI)
            path([12, 18.5, 12, 22]); path([9, 22, 15, 22])
            break
        case "stop":
            c.beginPath(); c.roundedRect(6, 6, 12, 12, 2, 2); c.fill()
            break
        case "text":
            c.strokeRect(3, 5, 18, 14)
            path([7, 9, 7, 9.2]); path([12, 9, 12, 9.2]); path([17, 9, 17, 9.2]); path([7, 14.5, 17, 14.5])
            break
        case "hotkey":
            path([3, 5, 21, 5, 21, 19, 3, 19, 3, 5]); path([7, 9, 7, 10]); path([12, 9, 12, 10]); path([17, 9, 17, 10])
            path([8, 14.5, 16, 14.5])
            break
        case "volume":
            path([3, 9, 7, 9, 12, 5, 12, 19, 7, 15, 3, 15, 3, 9]); path([16, 9, 18, 12, 16, 15]); path([19, 6, 22, 12, 19, 18])
            break
        case "media": path([7, 4, 20, 12, 7, 20, 7, 4]); break
        case "arrow": path([4, 12, 19, 12]); path([14, 7, 19, 12, 14, 17]); break
        case "chevron": path([7, 10, 12, 15, 17, 10]); break
        case "plus": path([5, 12, 19, 12]); path([12, 5, 12, 19]); break
        case "close": path([6, 6, 18, 18]); path([18, 6, 6, 18]); break
        case "folder": path([3, 6, 10, 6, 13, 9, 21, 9, 21, 19, 3, 19, 3, 6]); break
        case "file": path([6, 3, 14, 3, 18, 7, 18, 21, 6, 21, 6, 3]); path([14, 3, 14, 7, 18, 7]); break
        case "program": c.strokeRect(3.5, 5, 17, 14); path([3.5, 9, 20.5, 9]); break
        case "website": arc(12, 12, 8.5, 0, Math.PI * 2); path([4, 12, 20, 12]);
                        c.beginPath(); c.ellipse(8, 3.5, 8, 17); c.stroke(); break
        case "refresh": arc(12, 12, 7.5, 0.3, Math.PI * 1.91); path([19.5, 4, 19.5, 10, 13.5, 10]); break
        }
    }
}
