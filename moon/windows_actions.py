import asyncio
import ctypes as ct
import sys
from ctypes import wintypes as wt

from .commands import CommandError

if sys.platform == "win32":
    try:
        # comtypes initializes its first importing thread, which is Moon's main thread.
        import comtypes
    except (ImportError, OSError):
        comtypes = None
else:
    comtypes = None


MODIFIERS = {"Ctrl": 0x11, "Alt": 0x12, "Shift": 0x10, "Win": 0x5B}
KEYS = {
    **{key: ord(key) for key in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
    **{f"F{index}": 0x6F + index for index in range(1, 25)},
    "Backspace": 0x08, "Tab": 0x09, "Enter": 0x0D, "Esc": 0x1B, "Space": 0x20,
    "PageUp": 0x21, "PageDown": 0x22, "End": 0x23, "Home": 0x24,
    "Left": 0x25, "Up": 0x26, "Right": 0x27, "Down": 0x28, "Insert": 0x2D, "Delete": 0x2E,
}
EXTENDED_KEYS = {"Win", "PageUp", "PageDown", "End", "Home", "Left", "Up", "Right", "Down", "Insert", "Delete"}
VIRTUAL_KEYS = MODIFIERS | KEYS
KEY_NAMES = {key.casefold(): key for key in VIRTUAL_KEYS}
MEDIA_METHODS = {
    "play": "try_play_async", "pause": "try_pause_async",
    "next": "try_skip_next_async", "previous": "try_skip_previous_async",
}
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1


def normalize_hotkey(text: str) -> str:
    names = [KEY_NAMES.get(part.strip().casefold()) for part in text.split("+")]
    if not names or names[-1] not in KEYS or any(name not in MODIFIERS for name in names[:-1]):
        raise CommandError("Запишите комбинацию с одной основной клавишей, например Ctrl+Shift+S.")
    if len(names) != len(set(names)):
        raise CommandError("Клавиши в комбинации должны быть разными.")
    return "+".join([*(key for key in MODIFIERS if key in names), names[-1]])


def captured_hotkey(key, modifiers, scan):
    from PySide6.QtCore import Qt

    if key in (Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta):
        return ""
    special = {Qt.Key.Key_Backspace: "Backspace", Qt.Key.Key_Tab: "Tab", Qt.Key.Key_Return: "Enter",
               Qt.Key.Key_Enter: "Enter", Qt.Key.Key_Escape: "Esc", Qt.Key.Key_Space: "Space",
               Qt.Key.Key_PageUp: "PageUp", Qt.Key.Key_PageDown: "PageDown", Qt.Key.Key_End: "End",
               Qt.Key.Key_Home: "Home", Qt.Key.Key_Left: "Left", Qt.Key.Key_Up: "Up",
               Qt.Key.Key_Right: "Right", Qt.Key.Key_Down: "Down", Qt.Key.Key_Insert: "Insert",
               Qt.Key.Key_Delete: "Delete"}
    name = special.get(key)
    if name is None and Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
        name = f"F{key - Qt.Key.Key_F1 + 1}"
    if name is None and scan and sys.platform == "win32":
        vk = ct.windll.user32.MapVirtualKeyW(scan, 3)
        name = next((label for label, code in KEYS.items() if code == vk), None)
    if name is None and (ord("A") <= key <= ord("Z") or ord("0") <= key <= ord("9")):
        name = chr(key)
    if name is None:
        raise CommandError("Эта клавиша не поддерживается. Выберите букву, цифру, F1–F24 или клавишу навигации.")
    parts = [label for label, flag in (("Ctrl", Qt.KeyboardModifier.ControlModifier),
             ("Alt", Qt.KeyboardModifier.AltModifier), ("Shift", Qt.KeyboardModifier.ShiftModifier),
             ("Win", Qt.KeyboardModifier.MetaModifier)) if modifiers & flag.value]
    return normalize_hotkey("+".join([*parts, name]))


def _require_windows():
    if sys.platform != "win32":
        raise OSError("Это действие доступно на Windows.")


def change_volume(mode, percent=None) -> int | None:
    _require_windows()
    if comtypes is None:
        raise OSError("Установите зависимости для управления громкостью через setup.ps1.")
    try:
        from pycaw.pycaw import AudioUtilities
    except ImportError as exc:
        raise OSError("Установите зависимости для управления громкостью через setup.ps1.") from exc

    initialized = False
    device = volume = None
    try:
        try:
            comtypes.CoInitialize()
            initialized = True
        except OSError as exc:
            if getattr(exc, "winerror", None) != -2147417850:  # RPC_E_CHANGED_MODE
                raise
        device = AudioUtilities.GetSpeakers()
        if device is None:
            raise OSError("Windows не нашла системное устройство вывода.")
        volume = device.EndpointVolume
        if mode in {"mute", "unmute"}:
            volume.SetMute(mode == "mute", None)
            return None
        level = percent / 100
        if mode in {"up", "down"}:
            current = volume.GetMasterVolumeLevelScalar()
            level = max(0.0, min(1.0, current + (level if mode == "up" else -level)))
        volume.SetMasterVolumeLevelScalar(level, None)
        return round(volume.GetMasterVolumeLevelScalar() * 100)
    except comtypes.COMError as exc:
        raise OSError(f"Не удалось изменить громкость системного выхода Windows. {exc}") from exc
    finally:
        device = volume = None
        if initialized:
            comtypes.CoUninitialize()


async def _media_request(method):
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as SessionManager

    manager = await SessionManager.request_async()
    session = manager.get_current_session()
    if session is None:
        raise CommandError("Windows не нашла активный плеер. Откройте медиафайл в поддерживаемом приложении.")
    if not await getattr(session, method)():
        raise CommandError("Активный плеер не поддерживает это действие или отклонил его.")


def control_media(action):
    _require_windows()
    try:
        asyncio.run(asyncio.wait_for(_media_request(MEDIA_METHODS[action]), timeout=5))
    except ImportError as exc:
        raise OSError("Установите зависимости для управления плеером через setup.ps1.") from exc
    except TimeoutError as exc:
        raise OSError("Активный плеер не ответил вовремя.") from exc


class _KeyboardInput(ct.Structure):
    _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra_info", ct.c_size_t)]


class _MouseInput(ct.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG), ("data", wt.DWORD),
                ("flags", wt.DWORD), ("time", wt.DWORD), ("extra_info", ct.c_size_t)]


class _InputData(ct.Union):
    _fields_ = [("keyboard", _KeyboardInput), ("mouse", _MouseInput)]


class _Input(ct.Structure):
    _fields_ = [("type", wt.DWORD), ("data", _InputData)]


def _send_key_events(events):
    send = ct.WinDLL("user32", use_last_error=True).SendInput
    send.argtypes = (wt.UINT, ct.POINTER(_Input), ct.c_int)
    send.restype = wt.UINT
    inputs = (_Input * len(events))()
    for native, (key, release) in zip(inputs, events):
        flags = (KEYEVENTF_EXTENDEDKEY if key in EXTENDED_KEYS else 0) | (KEYEVENTF_KEYUP if release else 0)
        native.type = INPUT_KEYBOARD
        native.data.keyboard = _KeyboardInput(VIRTUAL_KEYS[key], 0, flags, 0, 0)
    return send(len(inputs), inputs, ct.sizeof(_Input))


def press_hotkey(text):
    _require_windows()
    keys = normalize_hotkey(text).split("+")
    events = [(key, False) for key in keys] + [(key, True) for key in reversed(keys)]
    sent = _send_key_events(events)
    if sent != len(events):
        held = []
        for key, released in events[:sent]:
            if released:
                held.remove(key)
            else:
                held.append(key)
        if held:
            _send_key_events([(key, True) for key in reversed(held)])
        raise OSError("Windows не передала комбинацию активному окну. Проверьте уровень прав приложения.")
