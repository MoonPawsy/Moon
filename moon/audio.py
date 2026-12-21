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


class Recorder:
    def __init__(self, device_id: str, interrupted):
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
        self.rate = round(info["default_samplerate"])
        self.channels = 1
        try:
            sd.check_input_settings(device=index, channels=1, dtype="int16", samplerate=self.rate)
        except sd.PortAudioError:
            self.channels = min(2, info["max_input_channels"])

        self.blocks = []
        self.byte_limit = self.rate * self.channels * 2 * MAX_RECORDING_SECONDS
        self.byte_count = 0
        self.overflow = False

        def finished():
            interrupted()
            return None

        self.stream = sd.RawInputStream(
            device=index, samplerate=self.rate, channels=self.channels, dtype="int16",
            callback=self._receive, finished_callback=finished,
        )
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
        audio = io.BytesIO()
        with wave.open(audio, "wb") as output:
            output.setnchannels(self.channels)
            output.setsampwidth(2)
            output.setframerate(self.rate)
            output.writeframes(b"".join(self.blocks))
        audio.seek(0)
        return audio

    def close(self):
        self.stream.abort()
        self.stream.close(ignore_errors=False)
