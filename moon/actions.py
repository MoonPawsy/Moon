import os
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from .commands import Command, CommandError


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
        raise CommandError("Укажите адрес или путь для действия.")
    if any(ord(char) < 32 or ord(char) == 127 for char in target):
        raise CommandError("Адрес или путь содержит управляющие символы.")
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


def execute_action(command: Command) -> str:
    target = validate_target(command.kind, command.target)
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
