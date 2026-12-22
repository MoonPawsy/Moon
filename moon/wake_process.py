import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal, Slot


class ProcessWakeDetector(QObject):
    ready = Signal()
    failed = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.activated = False
        self.decision = None
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._exited)
        self.process.errorOccurred.connect(self._error)
        self.timeout = QTimer(self, singleShot=True, interval=15000)
        self.timeout.timeout.connect(self._timed_out)

    def start(self, directory: Path, phrase: str, *, early=False):
        env = QProcessEnvironment.systemEnvironment()
        root = str(Path(__file__).resolve().parent.parent)
        existing = env.value("PYTHONPATH")
        env.insert("PYTHONPATH", os.pathsep.join([root, existing]) if existing else root)
        self.process.setProcessEnvironment(env)
        self.process.setWorkingDirectory(str(directory))
        command = "from moon.wake import serve_wake; import sys; serve_wake(sys.argv[1], sys.argv[2] == '1')"
        self.timeout.start()
        self.process.start(sys.executable, ["-u", "-c", command, phrase, "1" if early else "0"])

    def feed(self, pcm: bytes) -> bool:
        if self.activated:
            return True
        if self.process.bytesToWrite() > 64000 or self.process.write(pcm) != len(pcm):
            raise RuntimeError("Не удалось передать звук модели Vosk.")
        return False

    @Slot()
    def _read(self):
        while self.process.canReadLine():
            try:
                message = json.loads(bytes(self.process.readLine()))
            except ValueError:
                self.failed.emit("Не удалось прочитать ответ Vosk.")
                return
            if message.get("ready"):
                self.timeout.stop()
                self.ready.emit()
            elif message.get("activated"):
                self.activated = True
            elif decision := message.get("decision"):
                self.decision = tuple(decision)
            elif message.get("error"):
                self.failed.emit(message["error"])
                return

    def _exited(self):
        self.failed.emit("Процесс Vosk завершился.")

    def _error(self):
        self.failed.emit(self.process.errorString())

    @Slot()
    def _timed_out(self):
        self.failed.emit("Vosk не успел загрузить модель.")

    def close(self):
        self.timeout.stop()
        self.process.blockSignals(True)
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.closeWriteChannel()
            if not self.process.waitForFinished(300):
                self.process.kill()
                self.process.waitForFinished(500)
        self.deleteLater()
