import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from .commands import MEDIA_LABELS, Action, Command, CommandError
from .windows_actions import change_volume, control_media, normalize_hotkey, press_hotkey


# File associations may execute code for scripts, installers and shortcuts.
DOCUMENT_EXTENSIONS = frozenset("""
    .txt .md .rtf .pdf .csv .tsv .log .json .xml .yaml .yml
    .docx .xlsx .pptx .odt .ods .odp .epub
    .png .jpg .jpeg .gif .webp .bmp .tif .tiff .ico .heic
    .mp3 .wav .flac .m4a .ogg .opus .aac .mp4 .mkv .mov .webm .avi .wmv
    .zip .7z .rar .tar .gz
""".split())


def validate_target(kind: str, target: str) -> str:
    if not target:
        raise CommandError("Запишите комбинацию клавиш." if kind == "hotkey" else
                           "Укажите настройки действия.")
    if any(ord(char) < 32 or ord(char) == 127 for char in target):
        raise CommandError("Настройки действия содержат управляющие символы.")
    if kind == "volume":
        mode, separator, value = target.partition(":")
        if mode in {"mute", "unmute"} and not separator:
            return mode
        if (mode in {"set", "up", "down"} and re.fullmatch(r"[0-9]{1,3}", value)
                and (0 if mode == "set" else 1) <= int(value) <= 100):
            return f"{mode}:{int(value)}"
        raise CommandError("Укажите уровень от 0 до 100% или шаг от 1 до 100%.")
    if kind == "media":
        if target not in MEDIA_LABELS:
            raise CommandError("Выберите действие для плеера.")
        return target
    if kind == "hotkey":
        return normalize_hotkey(target)
    if kind == "website":
        try:
            url = urlsplit(target)
            valid = (url.scheme in {"http", "https"} and url.hostname
                     and url.username is None and url.password is None
                     and url.port != 0)
        except ValueError:
            valid = False
        if not valid or any(char.isspace() or char in '\\<>"`' for char in target):
            raise CommandError("Укажите полный адрес http:// или https:// без учётных данных.")
        return target

    path = Path(target)
    if not path.is_absolute() or (os.name == "nt" and (
        len(path.drive) != 2 or path.drive[1] != ":" or ":" in target[2:]
    )):
        raise CommandError("Укажите полный путь на локальном диске.")
    if kind == "program" and path.suffix.lower() != ".exe":
        raise CommandError("Выберите исполняемый файл .exe без аргументов.")
    if kind == "file" and path.suffix.lower() not in DOCUMENT_EXTENSIONS:
        raise CommandError("Выберите документ, изображение, медиафайл или архив поддерживаемого формата.")
    if kind not in {"program", "file", "folder"}:
        raise CommandError("Неизвестное действие команды.")
    return str(path)


def execute_action(command: Command | Action) -> str:
    target = validate_target(command.kind, command.target)
    if command.kind == "volume":
        mode, _, value = target.partition(":")
        level = change_volume(mode, int(value) if value else None)
        if level is not None:
            return f"Системная громкость {level}%."
        return "Системный звук выключен." if mode == "mute" else "Системный звук включён."
    if command.kind == "media":
        control_media(target)
        return f"Плеер принял действие «{MEDIA_LABELS[target]}»."
    if command.kind == "hotkey":
        press_hotkey(target)
        return f"Нажата комбинация {target}."
    if command.kind != "website":
        try:
            path = Path(target).resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise CommandError("Не удалось найти файл или папку по указанному пути.") from exc
        target = validate_target(command.kind, str(path))
        if command.kind == "folder" and not path.is_dir():
            raise CommandError("Указанный путь должен вести к папке.")
        if command.kind != "folder" and not path.is_file():
            raise CommandError("Указанный путь должен вести к файлу.")

    if command.kind == "program":
        subprocess.Popen([target], executable=target, shell=False, cwd=str(path.parent))
        return "Программа запущена."

    startfile = getattr(os, "startfile", None)
    if startfile is None:
        raise OSError("Открытие через системное приложение доступно на Windows.")
    startfile(target, "open")
    return {
        "website": "Сайт передан браузеру.",
        "file": "Файл передан системному приложению.",
        "folder": "Папка передана Проводнику.",
    }[command.kind]
