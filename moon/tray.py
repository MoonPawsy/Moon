from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def moon_icon() -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#8b65ee"))
    painter.drawEllipse(2, 2, 60, 60)
    painter.setBrush(QColor("#f4edff"))
    painter.drawEllipse(14, 14, 35, 36)
    painter.setBrush(QColor("#8b65ee"))
    painter.drawEllipse(24, 9, 34, 34)
    painter.end()
    return QIcon(pixmap)


class Tray(QSystemTrayIcon):
    def __init__(self, window, backend):
        super().__init__(moon_icon(), backend)
        self.window = window
        self.backend = backend
        window.setIcon(self.icon())
        self.menu = QMenu()
        self.open_action = self.menu.addAction("Открыть Moon")
        self.activation_action = self.menu.addAction("")
        self.exit_action = self.menu.addAction("Выход")
        self.setContextMenu(self.menu)
        self.open_action.triggered.connect(self.open_window)
        self.activation_action.triggered.connect(self.toggle_activation)
        self.exit_action.triggered.connect(backend.shutdown)
        self.activated.connect(self._activated)
        backend.statusChanged.connect(self.refresh)
        backend.activationChanged.connect(self.refresh)
        self.refresh()

    @Slot()
    def refresh(self):
        enabled = self.backend.activationEnabled
        self.activation_action.setText("Отключить прослушивание" if enabled else "Включить прослушивание")
        self.setToolTip(f"Moon · {self.backend.statusLabel}")
        self.activation_action.setEnabled(self.backend.state != "closing")

    @Slot()
    def toggle_activation(self):
        self.backend.setActivationEnabled(not self.backend.activationEnabled)

    @Slot()
    def open_window(self):
        if self.window.visibility() == self.window.Visibility.Minimized:
            self.window.showNormal()
        else:
            self.window.show()
        self.window.raise_()
        self.window.requestActivate()

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open_window()
