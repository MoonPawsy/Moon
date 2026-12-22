from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal, Slot

from .actions import execute_action
from .audio import Recorder, input_devices
from .echo import PlaybackReference
from .listener import WakeListener
from .ollama import OllamaClient
from .recognition import Recognizer


class Worker(QObject):
    devices_found = Signal(list, str)
    phase = Signal(str)
    model_changed = Signal(str, str)
    recognized = Signal(str)
    speech_failed = Signal(str)
    action_done = Signal(bool, str)
    stream_finished = Signal(int)
    stopped = Signal()
    speech_requested = Signal(str, str, str, int, str)

    def __init__(self, cache: Path, playback: PlaybackReference | None = None):
        super().__init__()
        self.recorder = None
        self.recording_id = 0
        self.discovered = False
        self.recognizer = Recognizer(cache)
        self.wake = WakeListener(cache, self, playback if playback is not None else PlaybackReference())
        self.ollama = OllamaClient(self)
        self.stream_finished.connect(self._stream_finished, Qt.ConnectionType.QueuedConnection)

    @Slot()
    def discover(self):
        try:
            self.devices_found.emit(input_devices(refresh=self.discovered), "")
        except Exception as exc:
            self.devices_found.emit([], f"Не удалось получить список микрофонов. {exc}")
        finally:
            self.discovered = True

    @Slot(str)
    def start(self, device_id: str):
        if not self.wake.stop():
            self.speech_failed.emit("Не удалось освободить микрофон для ручной записи.")
            return
        self.recording_id += 1
        recording_id = self.recording_id
        try:
            self.recorder = Recorder(device_id, lambda: self.stream_finished.emit(recording_id))
        except Exception as exc:
            self.speech_failed.emit(f"Не удалось начать запись. {exc}")
        else:
            self.phase.emit("recording")

    @Slot(int)
    def _stream_finished(self, recording_id: int):
        if self.recorder is None or recording_id != self.recording_id:
            return
        self._discard_recording()
        self.speech_failed.emit("Микрофон прервал запись. Проверьте подключение и попробуйте снова.")

    @Slot(str)
    def finish(self, model: str):
        if self.recorder is None:
            return
        recorder, self.recorder = self.recorder, None
        try:
            audio = recorder.finish()
        except Exception as exc:
            self.speech_failed.emit(f"Не удалось получить запись. {exc}")
            return
        if audio is None:
            self.recognized.emit("")
            return
        self.transcribe(audio, model)

    @Slot(object, str)
    def transcribe(self, audio, model: str):
        self.select_model(model)
        if self.recognizer.model is None:
            self.phase.emit("loading")
            self.model_changed.emit(model, "loading")
        try:
            self.recognizer.load()
        except Exception as exc:
            self.model_changed.emit(model, "error")
            self.speech_failed.emit(f"Не удалось загрузить модель. Проверьте интернет и свободное место. {exc}")
            return
        self.model_changed.emit(model, "ready")
        self.phase.emit("recognizing")
        try:
            text = self.recognizer.transcribe(audio)
        except Exception as exc:
            self.speech_failed.emit(f"Ошибка распознавания. {exc}")
        else:
            self.recognized.emit(text)

    @Slot(str)
    def select_model(self, model: str):
        self.recognizer.select(model)

    @Slot(object)
    def execute(self, command):
        try:
            message = execute_action(command)
        except (OSError, ValueError) as exc:
            self.action_done.emit(False, f"Не удалось выполнить действие. {exc}")
        else:
            self.action_done.emit(True, message)

    @Slot(str, str, str, int, str)
    def queue_speech(self, text, voice, rate, volume, emotion):
        self.speech_requested.emit(text, voice, rate, volume, emotion)

    def _discard_recording(self):
        if self.recorder is not None:
            recorder, self.recorder = self.recorder, None
            try:
                recorder.close()
            except Exception:
                pass

    @Slot()
    def shutdown(self):
        self.ollama.close()
        self.wake.stop()
        self._discard_recording()
        self.stopped.emit()
