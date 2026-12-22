import QtQuick

Canvas {
    id: orb
    property string activity: "idle"
    property real time: 0
    readonly property bool recording: ["recording", "auto_recording"].includes(activity)
    readonly property bool processing: ["starting", "finishing", "loading", "recognizing", "executing", "closing",
                                        "wake_loading", "wake_starting", "wake_prompt", "asking", "tts_loading",
                                        "synthesizing", "speaking", "stopping"].includes(activity)
    readonly property color accent: ["error", "wake_error"].includes(activity) ? "#fb819c"
                                    : recording ? "#ea91ff"
                                    : processing ? "#98abff" : "#a681ff"
    implicitWidth: 400
    implicitHeight: 310
    onActivityChanged: requestPaint()

    Timer {
        running: orb.visible && orb.width > 0 && orb.Window.window !== null
                 && orb.Window.window.visibility !== Window.Hidden && orb.Window.window.visibility !== Window.Minimized
        repeat: true
        interval: 33
        onTriggered: {
            orb.time += orb.recording ? 0.075 : orb.processing ? 0.053 : 0.027
            orb.requestPaint()
        }
    }

    onPaint: {
        const ctx = getContext("2d")
        ctx.reset()
        const scale = Math.min(width / 380, height / 290)
        ctx.translate(width / 2, height / 2)
        ctx.scale(scale, scale)
        const tau = 2 * Math.PI
        const t = time
        const pulse = Math.sin(t * 1.7)
        const radius = 74 + pulse * (recording ? 5 : processing ? 2.7 : 1.5)
        function tint(alpha) { return Qt.rgba(accent.r, accent.g, accent.b, alpha) }
        function circle(x, y, r) {
            ctx.beginPath()
            ctx.arc(x, y, r, 0, tau)
        }
        function ring(r, start, length, color, weight) {
            ctx.strokeStyle = color
            ctx.lineWidth = weight
            ctx.beginPath()
            ctx.arc(0, 0, r, start, start + length)
            ctx.stroke()
        }

        const aura = ctx.createRadialGradient(0, 0, 12, 0, 0, 146)
        aura.addColorStop(0, tint(0.27))
        aura.addColorStop(0.55, tint(recording ? 0.20 : 0.13))
        aura.addColorStop(1, tint(0))
        ctx.fillStyle = aura
        ctx.fillRect(-150, -146, 300, 292)

        for (let i = 0; i < 60; i++) {
            const angle = i / 60 * tau
            const r = i % 5 === 0 ? 128 : 130
            ctx.strokeStyle = tint(i % 5 === 0 ? 0.32 : 0.15)
            ctx.lineWidth = 1
            ctx.beginPath()
            ctx.moveTo(Math.cos(angle) * r, Math.sin(angle) * r)
            ctx.lineTo(Math.cos(angle) * 133, Math.sin(angle) * 133)
            ctx.stroke()
        }
        ring(119, 0, tau, tint(0.18), 1)
        ring(102, 0, tau, tint(0.20), 1)
        ring(119, t * 0.73 - 2.5, 1.45, tint(processing ? 0.87 : 0.47), 1.3)
        ring(102, -t * 0.52 + 0.3, 1.05, tint(0.63), 1.3)
        ring(87 + (pulse + 1) * 3, 0, tau, tint(recording ? 0.38 : 0.15), 1)

        ctx.save()
        circle(0, 0, radius)
        ctx.clip()
        const sphere = ctx.createRadialGradient(-27, -32, 1, -7, -11, radius * 1.3)
        sphere.addColorStop(0, "#eee2ff")
        sphere.addColorStop(0.19, tint(1))
        sphere.addColorStop(0.48, recording ? "#a643ce" : "#6334c3")
        sphere.addColorStop(0.77, "#342074")
        sphere.addColorStop(1, "#130e29")
        ctx.fillStyle = sphere
        ctx.fillRect(-radius, -radius, radius * 2, radius * 2)

        ctx.rotate(-0.55)
        for (let line = 0; line < 26; line++) {
            const y = line * 5.8 - 68
            ctx.beginPath()
            for (let x = -85; x <= 85; x += 3) {
                const wave = Math.sin(x * 0.047 + line * 0.21 + t) * (9 + line * 0.28)
                const drag = Math.cos(x * 0.028 - line * 0.13 - t * 1.1) * 11
                if (x === -85) ctx.moveTo(x, y + wave + drag)
                else ctx.lineTo(x, y + wave + drag)
            }
            ctx.strokeStyle = line % 4 === 0 ? "rgba(236,210,255,0.37)" : tint(0.25)
            ctx.lineWidth = line % 4 === 0 ? 1.2 : 0.8
            ctx.stroke()
        }
        ctx.restore()

        ring(radius, 0, tau, tint(0.80), 1.5)
        ring(radius - 1.3, 3.73, 1.24, "rgba(243,222,255,0.65)", 1.2)
        const angle = t * 0.73 - 1.05
        const x = Math.cos(angle) * 119
        const y = Math.sin(angle) * 119
        circle(x, y, 6)
        ctx.fillStyle = tint(0.2)
        ctx.fill()
        circle(x, y, 2.5)
        ctx.fillStyle = "#eee0ff"
        ctx.fill()
    }
}
