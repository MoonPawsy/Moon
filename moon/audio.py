import io
import json
import wave
from collections import Counter
from dataclasses import dataclass
from itertools import count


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


def _input_index(device_id: str):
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
    return index


def open_input(device_id: str, receive, interrupted, *, block_ms: int = 0):
    import sounddevice as sd

    index = _input_index(device_id)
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


@dataclass(frozen=True)
class DuplexFormat:
    device: tuple[int, int]
    rate: int
    channels: tuple[int, int]
    host: str
    extra_settings: tuple | None = None


class PlaybackAttempt:
    _ids = count(1)

    def __init__(self):
        self.id = next(self._ids)
        self.active = True
        self.first_output_at = None
        self.mode = "output_only"


def duplex_format(device_id: str) -> DuplexFormat:
    import sounddevice as sd

    input_index = _input_index(device_id)
    if input_index is None:
        input_index = sd.default.device[0]
    output_index = sd.default.device[1]
    microphone, speaker = sd.query_devices(input_index, "input"), sd.query_devices(output_index, "output")
    host_index = microphone["hostapi"]
    host = sd.query_hostapis(host_index)
    if speaker["hostapi"] != host_index:
        # Match the same Windows endpoint through the selected microphone's host API.
        alternatives = [index for index in host["devices"] if
                        (info := sd.query_devices(index))["max_output_channels"] and info["name"] == speaker["name"]]
        if len(alternatives) != 1:
            raise RuntimeError("У устройств ввода и вывода нет общего аудиоинтерфейса.")
        output_index = alternatives[0]
        speaker = sd.query_devices(output_index, "output")

    settings = None
    if host["name"] == "Windows WASAPI":
        settings = (sd.WasapiSettings(auto_convert=True), sd.WasapiSettings(auto_convert=True))

    def supported(check, device, count, rate, extra):
        for channels in range(1, min(2, count) + 1):
            try:
                check(device=device, channels=channels, dtype="int16", samplerate=rate, extra_settings=extra)
                return channels
            except sd.PortAudioError:
                continue
        return None

    for rate in dict.fromkeys(round(info["default_samplerate"]) for info in (microphone, speaker)):
        input_channels = supported(sd.check_input_settings, input_index, microphone["max_input_channels"],
                                   rate, settings[0] if settings else None)
        output_channels = supported(sd.check_output_settings, output_index, speaker["max_output_channels"],
                                    rate, settings[1] if settings else None)
        if input_channels and output_channels:
            return DuplexFormat((input_index, output_index), rate, (input_channels, output_channels),
                                host["name"], settings)
    raise RuntimeError("Устройства ввода и вывода не поддерживают общую частоту.")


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
