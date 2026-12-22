import audioop
import logging
import sys
from concurrent.futures import Future
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread
from time import monotonic

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from .audio import WASAPI, duplex_format, open_input, playback_outputs, refresh_portaudio
from .echo import PlaybackReference
from .wake import CommandCapture, FRAME_BYTES, SAMPLE_RATE, WakeDetector, load_wake_model
from .wake_process import ProcessWakeDetector


STOP_LOG = logging.getLogger("moon.interrupt")


class WakeInput:
    def __init__(self, device: str, duplex=None):
        self.blocks = None if duplex else Queue(maxsize=12)
        self.interrupted = Event()
        self.overflow = Event()
        self.resampling = None
        self.captured_at = 0.0
        self.last_callback = (None, 0)
        self.input_underflows = 0
        self.stream = None
        if duplex:
            self.rate, self.channels = duplex.rate, duplex.channels[0]
            return
        self.stream, self.rate, self.channels = open_input(
            device, self.receive, self.interrupted.set, block_ms=90,
        )
        try:
            self.stream.start()
        except BaseException:
            self.stream.close()
            raise

    def receive(self, data, frames, timing, status):
        if not frames:
            return False
        if status.input_underflow:
            self.input_underflows += 1
            return False
        now = monotonic()
        self.last_callback = (now, self.last_callback[1] + frames)
        blocks = self.blocks
        if blocks is None:
            return True
        if status.input_overflow:
            self.overflow.set()
        try:
            adc_offset = timing.inputBufferAdcTime - timing.currentTime
            if not -0.5 <= adc_offset <= 0.0:
                adc_offset = -frames / self.rate
            blocks.put_nowait((bytes(data), now + adc_offset))
        except Full:
            self.overflow.set()
        return True

    def read(self) -> bytes | None:
        try:
            pcm, self.captured_at = self.blocks.get_nowait()
        except Empty:
            return None
        if self.channels == 2:
            pcm = audioop.tomono(pcm, 2, 0.5, 0.5)
        if self.rate != SAMPLE_RATE:
            pcm, self.resampling = audioop.ratecv(pcm, 2, 1, self.rate, SAMPLE_RATE, self.resampling)
        return pcm

    def close(self):
        self.blocks = None
        if self.stream is not None:
            try:
                self.stream.abort()
            finally:
                self.stream.close(ignore_errors=False)

    def attach(self):
        """Start buffering input from the duplex stream owned by speech playback."""
        self.resampling = None
        self.overflow.clear()
        self.blocks = Queue(maxsize=48)


def play_activation_sound():
    import winsound

    try:
        winsound.Beep(880, 120)
    except RuntimeError:
        winsound.MessageBeep()


class WakeListener(QObject):
    status = Signal(int, str, str)
    model_status = Signal(str)
    captured = Signal(int, object)
    interrupted = Signal(int)

    def __init__(self, cache: Path, parent: QObject, playback: PlaybackReference):
        super().__init__(parent)
        self.cache = cache
        self.playback = playback
        self.revision = -1
        self.device = ""
        self.phrase = ""
        self.failed = False
        self.model = None
        self.process_model = None
        self.loading = None
        self.listen_requested = False
        self.input = None
        self.detector = None
        self.capture = None
        self.followup = False
        self.stop_only = False
        self.pcm = bytearray()
        self.rearm_at = 0.0
        self.capture_after = 0.0
        self.last_data = 0.0
        self._stop_logged_at = None
        self._stop_samples = 0
        self._stop_decision = None
        self._playback_attempt = None
        self._duplex_capture = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.model_timer = QTimer(self, interval=50)
        self.model_timer.timeout.connect(self._poll_model)

    @Slot(bool, bool, str, str, int, bool, str)
    def configure(self, enabled, active, phrase, device, revision, followup=False, stop_phrase=""):
        was_stop_only = self.stop_only
        self.stop_only = bool(stop_phrase)
        if was_stop_only and not self.stop_only:
            self.rearm_at = max(self.rearm_at, monotonic() + 0.3)
        if revision != self.revision:
            self.stop()
            self.revision = revision
            self.phrase, self.device = stop_phrase or phrase, device
            self.failed = False
        self.listen_requested = self.stop_only or (active and enabled)
        if not self.listen_requested:
            self.stop()
            if not self.failed:
                self._report("paused" if enabled else "off")
        elif not self.failed and self.detector is None and not self.timer.isActive():
            if followup:
                self.followup = True
                self.capture = CommandCapture(wait_seconds=8)
                self.capture_after = monotonic() + 0.25
                self._report("wake_starting")
                self._open_microphone()
            elif self.model is None:
                self._report("stop_loading" if self.stop_only else "wake_loading")
                self._begin_loading()
            else:
                self._start_input()

    @Slot()
    def preload(self):
        self._begin_loading()

    def _begin_loading(self):
        if self.model is not None or self.loading is not None or self.process_model is not None:
            return
        future = Future()
        cache = self.cache
        self.model_status.emit("checking")

        def status(state):
            try:
                self.model_status.emit(state)
            except RuntimeError:
                pass

        def load():
            try:
                future.set_result(load_wake_model(cache, status))
            except Exception as exc:
                future.set_exception(exc)

        self.loading = future
        self.model_timer.start()
        Thread(target=load, name="Moon Vosk loader", daemon=True).start()

    @Slot()
    def _poll_model(self):
        if not self.loading.done():
            return
        self.model_timer.stop()
        future, self.loading = self.loading, None
        try:
            model = future.result()
        except Exception as exc:
            self._model_failed(str(exc))
            return
        if isinstance(model, Path):
            process = self.process_model = ProcessWakeDetector(self)
            process.loaded.connect(self._process_model_ready)
            process.model_failed.connect(self._model_failed)
            process.ready.connect(self._open_microphone)
            process.failed.connect(self._detector_failed)
            process.start(model)
        else:
            self.model = model
            self._model_ready()

    @Slot()
    def _process_model_ready(self):
        self.model = self.process_model
        self._model_ready()

    def _model_ready(self):
        self.model_status.emit("ready")
        if self.listen_requested and self.input is None and self.detector is None:
            self._start_input()

    @Slot(str)
    def _model_failed(self, message):
        self.model_status.emit("error")
        if self.listen_requested:
            self._fail(f"Не удалось загрузить Vosk. {message}")
        process, self.process_model = self.process_model, None
        self.model = None
        if process is not None:
            process.close()

    def _start_input(self):
        self._report("stop_starting" if self.stop_only else "wake_starting")
        if isinstance(self.model, ProcessWakeDetector):
            self.detector = self.model
            self.detector.configure(self.phrase, early=self.stop_only)
            return
        try:
            self.detector = WakeDetector(self.model, self.phrase, early=self.stop_only)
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
            if self.stop_only and self._duplex_capture is not None and self._playback_attempt.active:
                self.input = self._duplex_capture
                self.input.attach()
            else:
                self.input = WakeInput(self.device)
        except Exception as exc:
            self._fail(f"Не удалось начать прослушивание. {exc}")
            return
        self.last_data = monotonic()
        if self.stop_only:
            self._stop_logged_at = self.last_data - 1
            self._stop_samples = 0
            self._stop_decision = None
            STOP_LOG.info("microphone_open session=%d capture_hz=%s channels=%s vosk_hz=%d",
                          self.revision, self.input.rate, self.input.channels, SAMPLE_RATE)
        self._report("stop_listening" if self.stop_only else "followup" if self.followup else "listening")
        self.timer.start(45)

    @Slot(object)
    def playback_devices(self, result):
        try:
            outputs = playback_outputs()
            if sys.platform == "win32" and not any(output.host == WASAPI for output in outputs):
                # A newly connected default endpoint may be missing from PortAudio's snapshot.
                previous, self.input = self.input, None
                try:
                    if previous is not None:
                        previous.close()
                    refresh_portaudio()
                    outputs = playback_outputs()
                finally:
                    if previous is not None:
                        self._open_microphone()
            result.set_result(outputs)
        except Exception as exc:
            result.set_exception(exc)

    @Slot(object, object, object, bool)
    def prepare_playback(self, attempt, result, output, prefer_duplex):
        if not attempt.active:
            result.set_result(None)
            return
        if self.input is not None and self.input is self._duplex_capture:
            self.input.close()
            self.input = None
            self._duplex_capture = None
            self._open_microphone()
        self._playback_attempt = attempt
        self._duplex_capture = None
        if not prefer_duplex or not self.stop_only or self.failed:
            result.set_result(None)
            return
        previous = None
        try:
            audio_format = duplex_format(self.device, output)
            capture = WakeInput(self.device, duplex=audio_format)
            if self.input is not None:
                last_frame, frames = self.input.last_callback
                STOP_LOG.info("microphone_handoff session=%d playback=%d last_frame_at=%s frames=%d",
                              self.revision, attempt.id, last_frame, frames)
                previous, self.input = self.input, None
                previous.close()
                self.input = capture
                self.input.attach()
                self.last_data = monotonic()
            self._duplex_capture = capture
        except Exception as exc:
            STOP_LOG.info("playback_duplex_unavailable playback=%d host=%s detail=%s", attempt.id, output.host, exc)
            if self.input is None and previous is not None:
                self._open_microphone()
            result.set_result(None)
        else:
            result.set_result((audio_format, capture.receive))

    @Slot()
    def _poll(self):
        if self.input is None:
            return

        try:
            self._process_audio()
        except Exception as exc:
            self._fail(f"Прослушивание прервано. {exc}")

    def _process_audio(self):
        if self.input.interrupted.is_set():
            if self.stop_only:
                STOP_LOG.warning("microphone_interrupted session=%d", self.revision)
            raise RuntimeError("Проверьте подключение микрофона.")
        if self.input.overflow.is_set():
            if self.stop_only:
                STOP_LOG.warning("microphone_overflow session=%d", self.revision)
            raise RuntimeError("Часть записи потеряна. Проверьте устройство ввода.")
        batch_size = 8 if self.input is self._duplex_capture else 4
        for _ in range(batch_size):
            block = self.input.read()
            if block is None:
                break
            self.last_data = monotonic()
            if self.last_data < self.capture_after:
                continue
            if self.stop_only:
                pcm = self.playback.suppress(block, self.input.captured_at)
                matched = self.detector.feed(pcm)
                self._trace_stop_audio(block, pcm, matched)
                if matched:
                    self.interrupted.emit(self.revision)
                    self.stop()
                    break
            elif self.capture is None:
                if self.last_data < self.rearm_at:
                    continue
                if self.detector.feed(block):
                    self._activate()
                    break
            elif self._capture_block(block):
                break
        now = monotonic()
        if self.input is not None and now - self.last_data > 3:
            attempt = self._playback_attempt
            if self.input is self._duplex_capture and attempt.active and attempt.first_output_at is None:
                # Playback owns startup recovery and will restore capture after closing the stream.
                return
            if self.stop_only:
                frame_at, frames = self.input.last_callback
                started = attempt.first_output_at if attempt else None
                STOP_LOG.warning(
                    "microphone_no_frames session=%d playback=%s mode=%s first_output_at=%s "
                    "last_frame_at=%s callback_gap_s=%.3f delivery_gap_s=%.3f frames=%d input_underflows=%d",
                    self.revision, attempt.id if attempt else None, attempt.mode if attempt else None,
                    started, frame_at, now - frame_at if frame_at is not None else -1,
                    now - self.last_data, frames, self.input.input_underflows,
                )
            raise RuntimeError("Проверьте подключение микрофона.")

    def _trace_stop_audio(self, raw: bytes, pcm: bytes, matched: bool):
        self._stop_samples += len(pcm) // 2
        decision = self.detector.decision
        if isinstance(decision, tuple) and decision[:2] != self._stop_decision:
            stage, reason, confidence, threshold = decision
            STOP_LOG.info("vosk_decision session=%d stage=%s reason=%s confidence=%s threshold=%.2f",
                          self.revision, stage, reason, confidence, threshold)
            self._stop_decision = decision[:2]
        if matched or self.last_data - self._stop_logged_at >= 1:
            STOP_LOG.info(
                "audio_to_vosk session=%d samples=%d microphone_rms=%d vosk_rms=%d playback_reference=%s filtered=%s",
                self.revision, self._stop_samples, audioop.rms(raw, 2), audioop.rms(pcm, 2),
                self.playback.active, pcm != raw,
            )
            self._stop_logged_at = self.last_data
        if matched:
            STOP_LOG.info("stop_phrase_detected session=%d", self.revision)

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
                expired = self.followup and audio is None
                self.rearm_at = monotonic() + 1.2
                if self.stop():
                    if expired:
                        self.configure(True, True, self.phrase, self.device, self.revision)
                    else:
                        self.captured.emit(self.revision, audio)
                return True
        return False

    def _report(self, state, message=""):
        self.status.emit(self.revision, state, message)

    def _fail(self, message):
        if self.stop_only:
            STOP_LOG.warning("stop_listener_failed session=%d detail=%s", self.revision, message)
        if self.stop():
            self.failed = True
            self._report("stop_error" if self.stop_only else "wake_error", message)

    def stop(self):
        self.listen_requested = False
        self.timer.stop()
        detector, self.detector = self.detector, None
        self.capture = None
        self.followup = False
        self.capture_after = 0.0
        self.pcm.clear()
        device, self.input = self.input, None
        traced = self._stop_logged_at is not None
        self._stop_logged_at = None
        try:
            if device is not None:
                device.close()
                if traced:
                    event = "microphone_detached" if device is self._duplex_capture else "microphone_closed"
                    STOP_LOG.info("%s session=%d samples_to_vosk=%d", event, self.revision, self._stop_samples)
        except Exception as exc:
            if traced:
                STOP_LOG.warning("microphone_close_failed session=%d detail=%s", self.revision, exc)
            self.failed = True
            self._report("wake_error", f"Не удалось закрыть микрофон. {exc}")
            return False
        finally:
            if isinstance(detector, ProcessWakeDetector):
                detector.reset()
        return True

    def shutdown(self):
        self.model_timer.stop()
        self.stop()
        if self.process_model is not None:
            self.process_model.close()
            self.process_model = None
        self.model = None
