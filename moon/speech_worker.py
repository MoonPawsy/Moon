import logging
from concurrent.futures import Future, TimeoutError
from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, Signal, Slot

from .audio import PlaybackAttempt
from .echo import PlaybackReference
from .tts import DuplexUnavailable, SpeechSynthesizer, play_speech


class SpeechWorker(QObject):
    phase = Signal(str)
    tts_changed = Signal(str, str)
    tts_done = Signal(str)
    stopped = Signal()
    playback_route = Signal(object, object, bool)

    def __init__(self, cache: Path, playback: PlaybackReference):
        super().__init__()
        self.speech = SpeechSynthesizer(cache / "dialogs-ru")
        self.playback = playback
        self.cancel_speech = Event()

    @Slot(str, str, str, int, str)
    def speak(self, text, voice, rate, volume, emotion):
        interrupted = self.cancel_speech.is_set
        error = ""
        try:
            if interrupted():
                raise InterruptedError
            if self.speech.model is None:
                self.phase.emit("tts_loading")
                self.tts_changed.emit("loading", "")
                self.speech.load(interrupted)
            if interrupted():
                raise InterruptedError
            self.tts_changed.emit("ready", "")
            self.phase.emit("synthesizing")
            pcm = self.speech.synthesize(text, voice, rate, volume, emotion)
            if not interrupted():
                try:
                    self._play(pcm, interrupted)
                except Exception as exc:
                    raise RuntimeError(f"Не удалось воспроизвести звук. {exc}") from exc
        except InterruptedError:
            self.tts_changed.emit("ready" if self.speech.model is not None else "unloaded", "")
        except Exception as exc:
            if not interrupted():
                error = f"Не удалось озвучить ответ. {exc}"
                self.tts_changed.emit("error", error)
        self.tts_done.emit(error)

    def _play(self, pcm, interrupted):
        attempt = PlaybackAttempt()
        try:
            duplex = self._route(attempt, interrupted)
            if interrupted():
                return
            self.phase.emit("speaking")
            try:
                play_speech(pcm, interrupted, self.playback, attempt=attempt, duplex=duplex)
            except DuplexUnavailable as exc:
                logging.getLogger("moon.interrupt").warning(
                    "playback_duplex_failed playback=%d detail=%s", attempt.id, exc,
                )
                self._route(attempt, interrupted, fallback=True)
                if not interrupted():
                    play_speech(pcm, interrupted, self.playback, attempt=attempt)
        finally:
            attempt.active = False

    def _route(self, attempt, interrupted, *, fallback=False):
        result = Future()
        self.playback_route.emit(attempt, result, fallback)
        while not interrupted():
            try:
                return result.result(timeout=0.015)
            except TimeoutError:
                continue
        return None

    @Slot()
    def shutdown(self):
        self.speech.close()
        self.stopped.emit()
