import logging
from concurrent.futures import Future, TimeoutError
from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from .audio import PlaybackAttempt
from .echo import PlaybackReference
from .performance import measure
from .tts import PlaybackUnavailable, SpeechSynthesizer, play_speech


STOP_LOG = logging.getLogger("moon.interrupt")


class SpeechWorker(QObject):
    phase = Signal(str)
    tts_changed = Signal(str, str)
    tts_done = Signal(str)
    stopped = Signal()
    playback_devices = Signal(object)
    playback_route = Signal(object, object, object, bool)

    def __init__(self, cache: Path, playback: PlaybackReference):
        super().__init__()
        self.speech = SpeechSynthesizer(cache / "dialogs-ru")
        self.playback = playback
        self.cancel_speech = Event()
        self.speech.interrupted = self.cancel_speech.is_set
        self.speech.status = lambda state: self.tts_changed.emit(state, "")
        self.preload_timer = QTimer(self, interval=80)
        self.preload_timer.timeout.connect(self._poll_preload)

    @Slot()
    def preload(self):
        try:
            self.speech.start_loading()
        except Exception as exc:
            self.tts_changed.emit("error", f"Не удалось загрузить Dialogs-RU. {exc}")
        else:
            if self.speech.model is None:
                self.preload_timer.start()

    @Slot()
    def _poll_preload(self):
        try:
            if not self.speech.poll_loading():
                return
        except Exception as exc:
            self.tts_changed.emit("error", f"Не удалось загрузить Dialogs-RU. {exc}")
        self.preload_timer.stop()

    @Slot(str, str, str, int, str)
    def speak(self, text, voice, rate, volume, emotion):
        interrupted = self.cancel_speech.is_set
        error = ""
        self.preload_timer.stop()
        try:
            if interrupted():
                raise InterruptedError
            if self.speech.model is None:
                self.phase.emit("tts_loading")
                self.speech.load(interrupted)
            if interrupted():
                raise InterruptedError
            self.tts_changed.emit("ready", "")
            self.phase.emit("synthesizing")
            with measure("synthesis_finished", "dialogs-ru"):
                pcm = self.speech.synthesize(text, voice, rate, volume, emotion)
            if not interrupted():
                try:
                    self._play(pcm, interrupted)
                except Exception as exc:
                    raise RuntimeError(f"Не удалось воспроизвести звук. {exc}") from exc
        except InterruptedError:
            if self.speech.model is not None:
                self.tts_changed.emit("ready", "")
            elif self.speech.process is not None:
                self.preload_timer.start()
            else:
                self.tts_changed.emit("unloaded", "")
        except Exception as exc:
            if not interrupted():
                error = f"Не удалось озвучить ответ. {exc}"
                self.tts_changed.emit("error", error)
        self.tts_done.emit(error)

    def _play(self, pcm, interrupted):
        attempt = PlaybackAttempt()
        try:
            result = Future()
            self.playback_devices.emit(result)
            outputs = self._wait_result(result, interrupted)
            if interrupted():
                return
            self.phase.emit("speaking")
            error = "Системное устройство вывода недоступно."
            for device in outputs:
                duplex = self._route(attempt, device, interrupted, prefer_duplex=True)
                while not interrupted():
                    try:
                        play_speech(pcm, interrupted, self.playback, device=device, attempt=attempt, duplex=duplex)
                    except PlaybackUnavailable as exc:
                        error = str(exc)
                        STOP_LOG.warning("playback_backend_failed playback=%d host=%s mode=%s played_bytes=%d detail=%s",
                                         attempt.id, device.host, attempt.mode, exc.played_bytes, error)
                        pcm = pcm[exc.played_bytes:]
                        if not pcm:
                            return
                        attempt.first_output_at = None
                        if duplex is None:
                            break
                        duplex = self._route(attempt, device, interrupted, prefer_duplex=False)
                    else:
                        return
                if interrupted():
                    return
            raise RuntimeError(error)
        finally:
            attempt.active = False

    def _route(self, attempt, device, interrupted, *, prefer_duplex):
        result = Future()
        self.playback_route.emit(attempt, result, device, prefer_duplex)
        return self._wait_result(result, interrupted)

    @staticmethod
    def _wait_result(result, interrupted):
        while not interrupted():
            try:
                return result.result(timeout=0.015)
            except TimeoutError:
                if result.done():
                    return result.result()
        return None

    @Slot()
    def shutdown(self):
        self.preload_timer.stop()
        self.speech.close()
        self.stopped.emit()
