import audioop
import logging
import multiprocessing
from pathlib import Path
from threading import Event
from time import monotonic

from .audio import PlaybackAttempt
from .dialogs import EMOTIONS, RATES, SAMPLE_RATE, VOICES, serve_dialogs


DEFAULT_VOICE = "dima"
PREVIEW = "Привет! Меня зовут Лукас. Как тебе мой голос?"
STOP_LOG = logging.getLogger("moon.interrupt")


class SpeechSynthesizer:
    def __init__(self, cache: Path):
        self.cache = cache
        self.process = None
        self.connection = None
        self.interrupted = None

    @property
    def model(self):
        return self.process if self.process is not None and self.process.is_alive() else None

    def load(self, interrupted):
        self.close()
        self.interrupted = interrupted
        context = multiprocessing.get_context("spawn")
        connection, child = context.Pipe()
        process = context.Process(
            target=serve_dialogs, args=(child, self.cache), name="Moon Dialogs-RU", daemon=True,
        )
        try:
            process.start()
        except BaseException:
            connection.close()
            raise
        finally:
            child.close()
        self.connection, self.process = connection, process
        try:
            self._receive(timeout=900)
        except Exception as exc:
            self.close(force=isinstance(exc, InterruptedError))
            raise

    def synthesize(self, text: str, voice: str, rate: str, volume: int, emotion="neutral") -> bytes:
        if voice not in VOICES or rate not in RATES or emotion not in EMOTIONS or not 0 <= volume <= 100:
            raise ValueError("Неверные настройки голоса, скорости или громкости.")
        try:
            self.connection.send((text, voice, rate, volume, emotion))
            return self._receive(timeout=120)
        except (EOFError, OSError) as exc:
            self.close(force=isinstance(exc, InterruptedError))
            raise

    def _receive(self, timeout):
        deadline = monotonic() + timeout
        while not self.interrupted():
            if self.connection.poll(0.1):
                try:
                    success, result = self.connection.recv()
                except EOFError as exc:
                    raise OSError("Процесс Dialogs-RU завершился.") from exc
                if success:
                    return result
                raise RuntimeError(result)
            if monotonic() >= deadline:
                raise TimeoutError("Dialogs-RU не ответил вовремя. Повторите попытку.")
        raise InterruptedError

    def close(self, *, force=False):
        connection, self.connection = self.connection, None
        process, self.process = self.process, None
        if connection is not None:
            connection.close()
        if process is not None:
            if not force:
                process.join(0.3)
            if process.is_alive():
                process.terminate()
                process.join(1)
            if not process.is_alive():
                process.close()


class DuplexUnavailable(RuntimeError):
    pass


def play_speech(pcm: bytes, interrupted, playback, *, attempt=None, duplex=None):
    import sounddevice as sd

    if not pcm or interrupted():
        return
    attempt = attempt if attempt is not None else PlaybackAttempt()
    reference = playback.prepare(pcm, SAMPLE_RATE)
    if duplex:
        audio_format, receive = duplex
        rate = audio_format.rate
        channels = audio_format.channels[1]
        attempt.mode = "duplex"
    else:
        rate = round(sd.query_devices(kind="output")["default_samplerate"])
        channels = 1
        try:
            sd.check_output_settings(channels=1, dtype="int16", samplerate=rate)
        except sd.PortAudioError:
            sd.check_output_settings(channels=2, dtype="int16", samplerate=rate)
            channels = 2
        attempt.mode = "output_only"
    if rate != SAMPLE_RATE:
        pcm, _ = audioop.ratecv(pcm, 2, 1, SAMPLE_RATE, rate, None)
    if channels == 2:
        pcm = audioop.tostereo(pcm, 2, 1, 1)
    finished = Event()
    offset = 0
    drain_at = None
    last_output = monotonic()

    def playback_finished():
        finished.set()
        return None

    def output(data, frames, timing, status):
        nonlocal offset, last_output, drain_at
        now = monotonic()
        last_output = now
        size = frames * channels * 2
        if interrupted():
            data[:] = bytes(size)
            raise sd.CallbackAbort
        delay = timing.outputBufferDacTime - timing.currentTime
        if not 0.0 <= delay <= 0.5:
            delay = 0.0
        if attempt.first_output_at is None:
            attempt.first_output_at = now
            playback.start(reference, now + delay)
        block = pcm[offset:offset + size]
        data[:] = block.ljust(size, b"\0")
        offset += len(block)
        if offset >= len(pcm):
            if not duplex:
                raise sd.CallbackStop
            if drain_at is None:
                drain_at = now + delay + frames / rate

    def exchange(indata, outdata, frames, timing, status):
        if not receive(indata, frames, timing, status) and attempt.first_output_at is None:
            outdata[:] = bytes(len(outdata))
            return
        output(outdata, frames, timing, status)

    STOP_LOG.info("playback_opening playback=%d mode=%s rate=%d channels=%d device=%s host=%s",
                  attempt.id, attempt.mode, rate, channels, audio_format.device if duplex else sd.default.device[1],
                  audio_format.host if duplex else None)
    logged_first = False
    try:
        blocksize = max(1, rate // 50)
        if duplex:
            audio_stream = sd.RawStream(device=audio_format.device, samplerate=rate, channels=audio_format.channels,
                                        dtype="int16", latency="low", blocksize=blocksize, callback=exchange,
                                        extra_settings=audio_format.extra_settings, finished_callback=playback_finished)
        else:
            audio_stream = sd.RawOutputStream(samplerate=rate, channels=channels, dtype="int16", latency="low",
                                              blocksize=blocksize, callback=output, finished_callback=playback_finished)
        try:
            audio_stream.start()
            ready_by = monotonic() + 1.5
            while True:
                if attempt.first_output_at is not None and not logged_first:
                    STOP_LOG.info("playback_started playback=%d mode=%s first_output_at=%.6f",
                                  attempt.id, attempt.mode, attempt.first_output_at)
                    logged_first = True
                if interrupted():
                    audio_stream.abort()
                    return
                now = monotonic()
                if drain_at is not None and now >= drain_at:
                    audio_stream.abort()
                    break
                if finished.is_set() or not audio_stream.active:
                    break
                if duplex and attempt.first_output_at is None and now >= ready_by:
                    raise RuntimeError("Дуплексный поток не получил кадры микрофона перед воспроизведением.")
                if now - last_output > 3:
                    raise RuntimeError("Устройство вывода перестало передавать кадры.")
                finished.wait(0.015)
            if offset < len(pcm) and not interrupted():
                raise RuntimeError("Устройство вывода остановило воспроизведение.")
        finally:
            audio_stream.close()
    except (sd.PortAudioError, RuntimeError) as exc:
        if duplex and attempt.first_output_at is None and not interrupted():
            raise DuplexUnavailable(str(exc)) from exc
        raise
    finally:
        STOP_LOG.info("playback_closed playback=%d mode=%s first_output_at=%s cancelled=%s",
                      attempt.id, attempt.mode, attempt.first_output_at, interrupted())
        playback.clear()
