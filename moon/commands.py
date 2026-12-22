import re
import unicodedata
from dataclasses import dataclass


ACTION_LABELS = {
    "program": "Запуск программы",
    "website": "Открытие сайта",
    "file": "Открытие файла",
    "folder": "Открытие папки",
    "volume": "Системная громкость",
    "media": "Управление плеером",
    "hotkey": "Комбинация клавиш",
}
VOLUME_LABELS = {"set": "Установить", "up": "Увеличить", "down": "Уменьшить",
                 "mute": "Выключить звук", "unmute": "Включить звук"}
MEDIA_LABELS = {"play": "Воспроизвести", "pause": "Пауза", "next": "Следующий трек", "previous": "Предыдущий трек"}
MAX_DELAY_MS = 60000


class CommandError(ValueError):
    """An invalid command or action target."""


def normalize_phrase(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    return " ".join(re.findall(r"[^\W_]+", text))


@dataclass(frozen=True)
class Action:
    kind: str
    target: str
    delay_ms: int = 0

    def __post_init__(self):
        if self.kind not in ACTION_LABELS:
            raise CommandError("Выберите действие команды.")
        if not isinstance(self.target, str) or not self.target.strip():
            raise CommandError("Заполните настройки действия.")
        if type(self.delay_ms) is not int or not 0 <= self.delay_ms <= MAX_DELAY_MS:
            raise CommandError(f"Укажите паузу целым числом от 0 до {MAX_DELAY_MS} мс.")

    @property
    def detail(self) -> str:
        if self.kind == "volume":
            mode, _, percent = self.target.partition(":")
            label = VOLUME_LABELS.get(mode, mode)
            return f"{label} {'до' if mode == 'set' else 'на'} {percent}%" if percent else label
        if self.kind == "media":
            return MEDIA_LABELS.get(self.target, self.target)
        return self.target


@dataclass(frozen=True)
class Command:
    id: int | None
    name: str
    kind: str
    target: str
    phrases: tuple[str, ...]
    enabled: bool = True
    response: str = ""
    additional_actions: tuple[Action, ...] = ()

    @property
    def actions(self) -> tuple[Action, ...]:
        return (Action(self.kind, self.target), *self.additional_actions)

    @classmethod
    def from_actions(cls, command_id, name, actions, phrases, enabled=True, response=""):
        if not actions:
            raise CommandError("Добавьте хотя бы одно действие.")
        first, *rest = actions
        if first.delay_ms:
            raise CommandError("Пауза задаётся между действиями.")
        return cls(command_id, name, first.kind, first.target, phrases, enabled, response, tuple(rest))

    def __post_init__(self):
        if not self.name.strip():
            raise CommandError("Введите название команды.")
        Action(self.kind, self.target)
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
