import io
import json
import sys
import wave
from collections import Counter
from dataclasses import dataclass
from itertools import count


MAX_RECORDING_SECONDS = 30
WASAPI = "Windows WASAPI"
DIRECTSOUND = "Windows DirectSound"
OUTPUT_HOSTS = (WASAPI, DIRECTSOUND, "MME")


def refresh_portaudio():
    import sounddevice as sd

    # Call only after closing the active streams. PortAudio snapshots devices at initialization.
    if sd._initialized:
        sd._terminate()
    sd._initialize()


def input_devices(refresh: bool = False) -> list[dict]:
    import sounddevice as sd

    if refresh:
        refresh_portaudio()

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
    extra_settings: tuple | None = None


@dataclass(frozen=True)
class OutputDevice:
    index: int
    host: str
    name: str
    rate: int
    channels: int


class PlaybackAttempt:
    _ids = count(1)

    def __init__(self):
        self.id = next(self._ids)
        self.active = True
        self.first_output_at = None
        self.mode = "output_only"


def system_audio_device(*, output):
    from PySide6.QtMultimedia import QMediaDevices

    device = QMediaDevices.defaultAudioOutput() if output else QMediaDevices.defaultAudioInput()
    return bytes(device.id()).decode("utf-8").casefold(), device.description()


def wasapi_endpoint_id(index):
    import ctypes as ct
    import sounddevice as sd

    try:
        get_device = ct.CDLL(sd._libname).PaWasapi_GetIMMDevice
    except (AttributeError, OSError):
        return ""
    ptr = ct.c_void_p
    get_device.argtypes = (ct.c_int, ct.POINTER(ptr))
    get_device.restype = ct.c_int
    device = ptr()
    if get_device(index, ct.byref(device)) != 0 or not device:
        return ""
    # The IMMDevice belongs to PortAudio. Only the string returned by IMMDevice::GetId is ours.
    table = ct.cast(device, ct.POINTER(ct.POINTER(ptr))).contents
    get_id = ct.WINFUNCTYPE(ct.c_long, ptr, ct.POINTER(ptr))(table[5])
    endpoint = ptr()
    if get_id(device, ct.byref(endpoint)) < 0 or not endpoint:
        return ""
    try:
        return ct.wstring_at(endpoint).casefold()
    finally:
        free = ct.windll.ole32.CoTaskMemFree
        free.argtypes = (ptr,)
        free.restype = None
        free(endpoint)


def _match_device(devices, indices, host, direction, endpoint, name, *, truncated=False):
    candidates = [index for index in indices if devices[index][f"max_{direction}_channels"]]
    endpoint_ids = {index: wasapi_endpoint_id(index) for index in candidates} if host == WASAPI and endpoint else {}
    if any(endpoint_ids.values()):
        matches = [index for index, value in endpoint_ids.items() if value == endpoint]
    else:
        # MME exposes the same names through a 31-character field.
        target = name.casefold()
        matches = [index for index in candidates if devices[index]["name"].casefold() == target]
        if not matches and (host == "MME" or truncated):
            matches = [index for index in candidates if devices[index]["name"][:31].casefold() == name[:31].casefold()]
    return matches[0] if len(matches) == 1 else None


def playback_outputs():
    import sounddevice as sd

    hosts, devices = sd.query_hostapis(), sd.query_devices()

    def output_device(index, host, name=None):
        info = devices[index]
        return OutputDevice(index, host, name or info["name"], round(info["default_samplerate"]),
                            info["max_output_channels"])

    if sys.platform != "win32":
        index = sd.default.device[1]
        return (output_device(index, hosts[devices[index]["hostapi"]]["name"]),) if index >= 0 else ()

    endpoint, name = system_audio_device(output=True)
    if not endpoint and not name:
        return ()
    by_name = {host["name"]: host for host in hosts}
    wasapi_indices = by_name.get(WASAPI, {}).get("devices", ())
    duplicate_name = sum(devices[index]["max_output_channels"] > 0 and devices[index]["name"] == name
                         for index in wasapi_indices) > 1
    outputs = []
    for host in OUTPUT_HOSTS:
        if host not in by_name:
            continue
        info = by_name[host]
        if host == DIRECTSOUND:
            index = None if duplicate_name else _match_device(devices, info["devices"], host, "output", "", name)
            if index is None and info["default_output_device"] >= 0:
                # A null DirectSound GUID follows the system default when names are ambiguous.
                index = info["default_output_device"]
        elif host == "MME":
            # PortAudio appends this suffix to WAVE_MAPPER, which follows the Windows default.
            mappers = [index for index in info["devices"] if devices[index]["max_output_channels"]
                       and devices[index]["name"].endswith(" - Output")]
            index = mappers[0] if len(mappers) == 1 else None
        else:
            index = _match_device(devices, info["devices"], host, "output", endpoint, name)
        if index is not None:
            outputs.append(output_device(index, host, name))
    return tuple(outputs)


def shared_audio_settings(host):
    import sounddevice as sd

    return sd.WasapiSettings(exclusive=False, auto_convert=True) if host == WASAPI else None


def _supported_channels(check, device, count, rate, extra):
    import sounddevice as sd

    for channels in range(1, min(2, count) + 1):
        try:
            check(device=device, channels=channels, dtype="int16", samplerate=rate, extra_settings=extra)
            return channels
        except sd.PortAudioError:
            continue
    return None


def output_channels(output, settings):
    import sounddevice as sd

    channels = _supported_channels(sd.check_output_settings, output.index, output.channels, output.rate, settings)
    if channels is None:
        raise RuntimeError("Выход не поддерживает проверенный формат воспроизведения.")
    return channels


def duplex_format(device_id: str, output: OutputDevice) -> DuplexFormat:
    import sounddevice as sd

    devices = sd.query_devices()
    host_index = devices[output.index]["hostapi"]
    host = sd.query_hostapis(host_index)
    input_index = _input_index(device_id)
    if input_index is None or devices[input_index]["hostapi"] != host_index:
        truncated = False
        if input_index is None and sys.platform == "win32":
            endpoint, name = system_audio_device(output=False)
        else:
            endpoint = ""
            source = devices[input_index if input_index is not None else sd.default.device[0]]
            name = source["name"]
            source_host = sd.query_hostapis(source["hostapi"])
            same_name = [index for index in source_host["devices"] if devices[index]["max_input_channels"]
                         and devices[index]["name"] == name]
            if len(same_name) != 1:
                raise RuntimeError("Не удалось однозначно сопоставить выбранный микрофон между аудиоинтерфейсами.")
            truncated = len(name) == 31 and source_host["name"] == "MME"
        input_index = _match_device(devices, host["devices"], output.host, "input", endpoint, name, truncated=truncated)
        if input_index is None:
            raise RuntimeError("Выбранный микрофон недоступен через аудиоинтерфейс выхода.")

    microphone = devices[input_index]
    settings = (shared_audio_settings(output.host), shared_audio_settings(output.host))
    for rate in dict.fromkeys((round(microphone["default_samplerate"]), output.rate)):
        input_channels = _supported_channels(sd.check_input_settings, input_index, microphone["max_input_channels"],
                                             rate, settings[0])
        speaker_channels = _supported_channels(sd.check_output_settings, output.index, output.channels,
                                               rate, settings[1])
        if input_channels and speaker_channels:
            return DuplexFormat((input_index, output.index), rate, (input_channels, speaker_channels),
                                settings if settings[0] is not None else None)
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
