import io
import json
import wave
from collections import Counter


MAX_RECORDING_SECONDS = 30


def input_devices(refresh: bool = False) -> list[dict]:
    import sounddevice as sd

    if refresh:
        # PortAudio enumerates devices when it initializes. The worker owns all streams.
        if sd._initialized:
            sd._terminate()
        sd._initialize()

    devices = []
    hosts = sd.query_hostapis()
    occurrences = Counter()
    for index, info in enumerate(sd.query_devices()):
        if not info["max_input_channels"]:
            continue
        name = info["name"]
        host = hosts[info["hostapi"]]["name"]
        occurrences[name, host] += 1
        number = occurrences[name, host]
        devices.append({
            "id": json.dumps([name, host, number], ensure_ascii=False),
            "label": f"{' '.join(name.split())} · {host}" + (f" ({number})" if number > 1 else ""),
            "index": index,
        })
    return devices


def open_input(device_id: str, receive, interrupted, *, block_ms: int = 0):
    import sounddevice as sd

    devices = input_devices()
    if not devices:
        raise RuntimeError("Микрофоны не найдены. Подключите микрофон и проверьте разрешения Windows.")
    index = None
    if device_id:
        selected = next((device for device in devices if device["id"] == device_id), None)
        if selected is None:
            raise RuntimeError("Выбранный микрофон недоступен. Выберите другой в настройках.")
        index = selected["index"]
    try:
        info = sd.query_devices(index, "input")
    except sd.PortAudioError as exc:
        raise RuntimeError("Выберите доступный микрофон в настройках Moon.") from exc
    rate = round(info["default_samplerate"])
    channels = 1
    try:
        sd.check_input_settings(device=index, channels=1, dtype="int16", samplerate=rate)
    except sd.PortAudioError:
        channels = min(2, info["max_input_channels"])

    def finished():
        interrupted()
        return None

    stream = sd.RawInputStream(
        device=index, samplerate=rate, channels=channels, dtype="int16",
        blocksize=round(rate * block_ms / 1000), callback=receive, finished_callback=finished,
    )
    return stream, rate, channels


def wav_buffer(blocks: list[bytes], rate: int, channels: int) -> io.BytesIO:
    audio = io.BytesIO()
    with wave.open(audio, "wb") as output:
        output.setnchannels(channels)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(b"".join(blocks))
    audio.seek(0)
    return audio


class Recorder:
    def __init__(self, device_id: str, interrupted):
        self.stream, self.rate, self.channels = open_input(device_id, self._receive, interrupted)
        self.blocks = []
        self.byte_limit = self.rate * self.channels * 2 * MAX_RECORDING_SECONDS
        self.byte_count = 0
        self.overflow = False
        try:
            self.stream.start()
        except BaseException:
            self.stream.close()
            raise

    def _receive(self, data, frames, timing, status):
        if status.input_overflow:
            self.overflow = True
        remaining = self.byte_limit - self.byte_count
        if remaining > 0:
            block = bytes(data)[:remaining]
            self.blocks.append(block)
            self.byte_count += len(block)

    def finish(self) -> io.BytesIO | None:
        self.close()
        if self.overflow:
            raise RuntimeError("При записи потерялась часть звука. Попробуйте записать фразу ещё раз.")
        if self.byte_count < self.rate * self.channels * 2 // 4:
            return None
        return wav_buffer(self.blocks, self.rate, self.channels)

    def close(self):
        self.stream.abort()
        self.stream.close(ignore_errors=False)
