import sqlite3
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from .controller import Controller
from .storage import Store, data_directory
from .tray import Tray


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Moon")
    app.setApplicationVersion("1.1")
    app.setQuitOnLastWindowClosed(False)
    QQuickStyle.setStyle("Fusion")
    try:
        directory = data_directory()
        store = Store(directory / "moon.sqlite3")
    except (OSError, sqlite3.Error) as exc:
        QMessageBox.critical(None, "Moon", f"Не удалось открыть папку данных Moon.\n{exc}")
        return 1

    try:
        backend = Controller(store, directory)
    except (sqlite3.Error, ValueError) as exc:
        store.close()
        QMessageBox.critical(None, "Moon", f"Не удалось прочитать данные Moon.\n{exc}")
        return 1

    engine = QQmlApplicationEngine()
    has_tray = QSystemTrayIcon.isSystemTrayAvailable()
    backend.closeReady.connect(app.quit)
    engine.setInitialProperties({"backend": backend, "closeToTray": has_tray})
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parent / "qml" / "Main.qml")))
    loaded = bool(engine.rootObjects())
    tray = None
    if loaded and has_tray:
        tray = Tray(engine.rootObjects()[0], backend)
        tray.show()
    elif not loaded:
        backend.shutdown()
    try:
        exit_code = app.exec()
        return exit_code if loaded else 1
    finally:
        if tray is not None:
            tray.hide()
        del engine
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
