import json
import os
import sys
from base64 import b64encode
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal, Slot


class ProcessWakeDetector(QObject):
    loaded = Signal()
    model_failed = Signal(str)
    ready = Signal()
    failed = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.activated = False
        self.decision = None
        self.session = 0
        self.model_ready = False
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._exited)
        self.process.errorOccurred.connect(self._error)
        self.timeout = QTimer(self, singleShot=True, interval=15000)
        self.timeout.timeout.connect(self._timed_out)

    def start(self, directory: Path):
        env = QProcessEnvironment.systemEnvironment()
        root = str(Path(__file__).resolve().parent.parent)
        existing = env.value("PYTHONPATH")
        env.insert("PYTHONPATH", os.pathsep.join([root, existing]) if existing else root)
        self.process.setProcessEnvironment(env)
        self.process.setWorkingDirectory(str(directory))
        command = "from moon.wake import serve_wake; serve_wake()"
        self.timeout.start()
        self.process.start(sys.executable, ["-u", "-c", command])

    def configure(self, phrase, *, early=False):
        self.reset()
        self.timeout.start()
        if not self._send(phrase=phrase, early=early):
            self.timeout.stop()
            self.failed.emit("Не удалось передать фразу модели Vosk.")

    def reset(self):
        self.session += 1
        self.activated = False
        self.decision = None
        if self.model_ready:
            self.timeout.stop()

    def _send(self, **message):
        payload = json.dumps({"session": self.session, **message}).encode("ascii") + b"\n"
        return self.process.write(payload) == len(payload)

    def feed(self, pcm: bytes) -> bool:
        if self.activated:
            return True
        if self.process.bytesToWrite() > 88000 or not self._send(pcm=b64encode(pcm).decode("ascii")):
            raise RuntimeError("Не удалось передать звук модели Vosk.")
        return False

    @Slot()
    def _read(self):
        while self.process.canReadLine():
            try:
                message = json.loads(bytes(self.process.readLine()))
            except ValueError:
                self.model_failed.emit("Не удалось прочитать ответ Vosk.")
                return
            if message.get("loaded"):
                self.model_ready = True
                self.timeout.stop()
                self.loaded.emit()
            elif not self.model_ready and message.get("error"):
                self.model_failed.emit(message["error"])
                return
            elif message.get("session") != self.session:
                continue
            elif message.get("ready"):
                self.timeout.stop()
                self.ready.emit()
            elif message.get("activated"):
                self.activated = True
            elif decision := message.get("decision"):
                self.decision = tuple(decision)
            elif message.get("error"):
                self.timeout.stop()
                self.failed.emit(message["error"])
                return

    def _exited(self):
        self.model_failed.emit("Процесс Vosk завершился.")

    def _error(self):
        self.model_failed.emit(self.process.errorString())

    @Slot()
    def _timed_out(self):
        if self.model_ready:
            self.failed.emit("Vosk не успел подготовить фразу.")
        else:
            self.model_failed.emit("Vosk не успел загрузить модель.")

    def close(self):
        self.timeout.stop()
        self.process.blockSignals(True)
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.closeWriteChannel()
            if not self.process.waitForFinished(300):
                self.process.kill()
                self.process.waitForFinished(500)
        self.deleteLater()
