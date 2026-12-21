import audioop
from concurrent.futures import Future
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread
from time import monotonic

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from .audio import open_input
from .wake import CommandCapture, FRAME_BYTES, SAMPLE_RATE, WakeDetector, load_wake_model
from .wake_process import ProcessWakeDetector


class WakeInput:
    def __init__(self, device: str):
        self.blocks = Queue(maxsize=12)
        self.interrupted = Event()
        self.overflow = Event()
        self.resampling = None
        self.stream, self.rate, self.channels = open_input(
            device, self._receive, self.interrupted.set, block_ms=90,
        )
        try:
            self.stream.start()
        except BaseException:
            self.stream.close()
            raise

    def _receive(self, data, frames, timing, status):
        if status.input_overflow:
            self.overflow.set()
        try:
            self.blocks.put_nowait(bytes(data))
        except Full:
            self.overflow.set()

    def read(self) -> bytes | None:
        try:
            pcm = self.blocks.get_nowait()
        except Empty:
            return None
        if self.channels == 2:
            pcm = audioop.tomono(pcm, 2, 0.5, 0.5)
        if self.rate != SAMPLE_RATE:
            pcm, self.resampling = audioop.ratecv(pcm, 2, 1, self.rate, SAMPLE_RATE, self.resampling)
        return pcm

    def close(self):
        self.stream.abort()
        self.stream.close(ignore_errors=False)


def play_activation_sound():
    import winsound

    try:
        winsound.Beep(880, 120)
    except RuntimeError:
        winsound.MessageBeep()


class WakeListener(QObject):
    status = Signal(int, str, str)
    captured = Signal(int, object)

    def __init__(self, cache: Path, parent: QObject):
        super().__init__(parent)
        self.cache = cache
        self.revision = -1
        self.device = ""
        self.phrase = ""
        self.failed = False
        self.model = None
        self.loading = None
        self.input = None
        self.detector = None
        self.capture = None
        self.pcm = bytearray()
        self.rearm_at = 0.0
        self.capture_after = 0.0
        self.last_data = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)

    @Slot(bool, bool, str, str, int)
    def configure(self, enabled, active, phrase, device, revision):
        if revision != self.revision:
            self.stop()
            self.revision = revision
            self.phrase, self.device = phrase, device
            self.failed = False
            if self.loading is not None and self.loading.done() and self.loading.exception():
                self.loading = None
        if not active or not enabled:
            self.stop()
            if not self.failed:
                self._report("paused" if enabled else "off")
        elif not self.failed and self.detector is None and not self.timer.isActive():
            if self.model is None:
                if self.loading is None:
                    self._begin_loading()
                self._report("wake_loading")
                self.timer.start(100)
            else:
                self._start_input()

    def _begin_loading(self):
        future = Future()
        cache = self.cache

        def load():
            try:
                future.set_result(load_wake_model(cache))
            except Exception as exc:
                future.set_exception(exc)

        self.loading = future
        Thread(target=load, name="Moon Vosk loader", daemon=True).start()

    def _start_input(self):
        self._report("wake_starting")
        if isinstance(self.model, Path):
            self.detector = ProcessWakeDetector(self)
            self.detector.ready.connect(self._open_microphone)
            self.detector.failed.connect(self._detector_failed)
            self.detector.start(self.model, self.phrase)
            return
        try:
            self.detector = WakeDetector(self.model, self.phrase)
        except Exception as exc:
            self._detector_failed(str(exc))
            return
        self._open_microphone()

    @Slot(str)
    def _detector_failed(self, message):
        self._fail(f"Не удалось запустить Vosk. {message}")

    @Slot()
    def _open_microphone(self):
        try:
            self.input = WakeInput(self.device)
        except Exception as exc:
            self._fail(f"Не удалось начать прослушивание. {exc}")
            return
        self.last_data = monotonic()
        self._report("listening")
        self.timer.start(45)

    @Slot()
    def _poll(self):
        if self.input is None:
            if self.loading is None or not self.loading.done():
                return
            future, self.loading = self.loading, None
            try:
                self.model = future.result()
            except Exception as exc:
                self._fail(f"Не удалось загрузить Vosk. Проверьте интернет и свободное место. {exc}")
            else:
                self._start_input()
            return

        try:
            self._process_audio()
        except Exception as exc:
            self._fail(f"Прослушивание прервано. {exc}")

    def _process_audio(self):
        if self.input.interrupted.is_set() or monotonic() - self.last_data > 3:
            raise RuntimeError("Проверьте подключение микрофона.")
        if self.input.overflow.is_set():
            raise RuntimeError("Часть записи потеряна. Проверьте устройство ввода.")
        for _ in range(4):
            block = self.input.read()
            if block is None:
                break
            self.last_data = monotonic()
            if self.last_data < max(self.rearm_at, self.capture_after):
                continue
            if self.capture is None:
                if self.detector.feed(block):
                    self._activate()
                    break
            elif self._capture_block(block):
                break

    def _activate(self):
        self._report("wake_prompt")
        try:
            play_activation_sound()
        except RuntimeError:
            pass
        while self.input.read() is not None:
            pass
        self.capture_after = monotonic() + 0.12
        self.capture = CommandCapture()
        self._report("auto_recording")

    def _capture_block(self, block):
        self.pcm.extend(block)
        while len(self.pcm) >= FRAME_BYTES:
            frame = bytes(self.pcm[:FRAME_BYTES])
            del self.pcm[:FRAME_BYTES]
            if self.capture.feed(frame):
                audio = self.capture.audio()
                self.rearm_at = monotonic() + 1.2
                if self.stop():
                    self.captured.emit(self.revision, audio)
                return True
        return False

    def _report(self, state, message=""):
        self.status.emit(self.revision, state, message)

    def _fail(self, message):
        if self.stop():
            self.failed = True
            self._report("wake_error", message)

    def stop(self):
        self.timer.stop()
        detector, self.detector = self.detector, None
        self.capture = None
        self.capture_after = 0.0
        self.pcm.clear()
        device, self.input = self.input, None
        try:
            if device is not None:
                device.close()
        except Exception as exc:
            self.failed = True
            self._report("wake_error", f"Не удалось закрыть микрофон. {exc}")
            return False
        finally:
            if isinstance(detector, ProcessWakeDetector):
                detector.close()
        return True
