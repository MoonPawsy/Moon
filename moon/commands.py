import re
import unicodedata
from dataclasses import dataclass


ACTION_LABELS = {
    "program": "Запуск программы",
    "website": "Открытие сайта",
    "file": "Открытие файла",
    "folder": "Открытие папки",
}


class CommandError(ValueError):
    """An invalid command or action target."""


def normalize_phrase(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    return " ".join(re.findall(r"[^\W_]+", text))


@dataclass(frozen=True)
class Command:
    id: int | None
    name: str
    kind: str
    target: str
    phrases: tuple[str, ...]
    enabled: bool = True
    response: str = ""

    def __post_init__(self):
        if not self.name.strip():
            raise CommandError("Введите название команды.")
        if self.kind not in ACTION_LABELS:
            raise CommandError("Выберите действие команды.")
        if not self.target.strip():
            raise CommandError("Укажите адрес или путь для действия.")
        if not self.phrases:
            raise CommandError("Добавьте хотя бы одну голосовую фразу.")
        if len(self.response) > 500:
            raise CommandError("Голосовой ответ должен быть не длиннее 500 символов.")
        normalized = set()
        for phrase in self.phrases:
            key = normalize_phrase(phrase)
            if not key:
                raise CommandError("Фраза должна содержать буквы или цифры.")
            if key in normalized:
                raise CommandError(f'Фраза «{phrase}» повторяется.')
            normalized.add(key)
