import sqlite3
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QObject, Property, QThread, QTimer, QUrl, Signal, Slot

from .actions import validate_target
from .audio import MAX_RECORDING_SECONDS
from .commands import ACTION_LABELS, Command, CommandError, normalize_phrase
from .recognition import MODELS
from .storage import Store
from .wake import DEFAULT_WAKE_PHRASE, parse_wake_phrase
from .worker import Worker


STATE_LABELS = {
    "idle": "Готов к записи",
    "starting": "Подключение микрофона",
    "recording": "Запись идёт",
    "finishing": "Подготовка записи",
    "loading": "Загрузка модели",
    "recognizing": "Распознавание речи",
    "executing": "Выполнение команды",
    "error": "Требуется внимание",
    "closing": "Завершение работы",
    "wake_loading": "Загрузка Vosk",
    "wake_starting": "Подключение микрофона",
    "listening": "Ожидание фразы активации",
    "wake_prompt": "Фраза активации распознана",
    "auto_recording": "Запись команды",
    "wake_error": "Прослушивание прервано",
}
OUTCOME_LABELS = {
    "done": "Выполнено", "unmatched": "Нет совпадения",
    "empty": "Нет речи", "error": "Ошибка",
}
PAGE_SIZE = 50


class Controller(QObject):
    statusChanged = Signal()
    commandsChanged = Signal()
    journalChanged = Signal()
    settingsChanged = Signal()
    feedbackChanged = Signal()
    secondsChanged = Signal()
    closeReady = Signal()
    activationChanged = Signal()
    activationStatusChanged = Signal()

    _discover = Signal()
    _start = Signal(str)
    _finish = Signal(str)
    _select_model = Signal(str)
    _execute = Signal(object)
    _wake_config = Signal(bool, bool, str, str, int)
    _transcribe = Signal(object, str)
    _shutdown = Signal()

    def __init__(self, store: Store, directory: Path):
        super().__init__()
        self.store = store
        self.directory = directory
        self._state = "idle"
        self._feedback = ""
        self._commands = []
        self._journal = []
        self._more_events = False
        self._preferences_model = store.setting("model", "small")
        if self._preferences_model not in MODELS:
            self._preferences_model = "small"
        self._device_id = store.setting("microphone", "")
        self._wake_enabled = store.setting("wake_enabled", "0") == "1"
        self._wake_phrase = store.setting("wake_phrase", DEFAULT_WAKE_PHRASE)
        self._wake_revision = 0
        self._wake_state = "off"
        self._wake_message = ""
        self._devices = []
        self._device_error = ""
        self._discovering = False
        self._model_state = "unloaded"
        self._seconds = 0
        self._can_close = False
        self._pending = None
        self._clock = QElapsedTimer()
        self._timer = QTimer(self, interval=100)
        self._timer.timeout.connect(self._update_recording)
        self._refresh_commands()
        self._refresh_journal()

        self.thread = QThread(self)
        self.worker = Worker(directory / "models")
        self.worker.moveToThread(self.thread)
        self._discover.connect(self.worker.discover)
        self._start.connect(self.worker.start)
        self._finish.connect(self.worker.finish)
        self._select_model.connect(self.worker.select_model)
        self._execute.connect(self.worker.execute)
        self._wake_config.connect(self.worker.wake.configure)
        self._transcribe.connect(self.worker.transcribe)
        self._shutdown.connect(self.worker.shutdown)
        self.worker.phase.connect(self._set_state)
        self.worker.devices_found.connect(self._update_devices)
        self.worker.model_changed.connect(self._update_model)
        self.worker.recognized.connect(self._voice_result)
        self.worker.speech_failed.connect(self._voice_error)
        self.worker.action_done.connect(self._action_result)
        self.worker.wake.status.connect(self._update_wake)
        self.worker.wake.captured.connect(self._wake_captured)
        self.worker.stopped.connect(self.thread.quit)
        self.thread.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self._closed)
        self.thread.start()
        self.refreshDevices()

    @Property(str, notify=statusChanged)
    def state(self):
        if self.available and self._wake_state in STATE_LABELS:
            return self._wake_state
        return self._state

    @Property(str, notify=statusChanged)
    def statusLabel(self):
        return STATE_LABELS[self.state]

    @Property(bool, notify=statusChanged)
    def available(self):
        return self._state in {"idle", "error"}

    @Property(bool, notify=activationChanged)
    def activationEnabled(self):
        return self._wake_enabled

    @Property(str, notify=activationChanged)
    def activationPhrase(self):
        return self._wake_phrase

    @Property(str, notify=activationStatusChanged)
    def activationStatus(self):
        if self._wake_message:
            return self._wake_message
        return {
            "off": "Прослушивание выключено",
            "paused": "Прослушивание приостановлено",
            "wake_loading": "Подготовка Vosk. При первом включении модель скачивается из интернета.",
            "wake_starting": "Подключение микрофона",
            "listening": "Микрофон включён. Ожидание фразы активации.",
            "wake_prompt": "Фраза активации распознана",
            "auto_recording": "Запись команды. Пауза в речи завершает запись.",
            "wake_error": "Прослушивание прервано",
        }[self._wake_state]

    def _sync_wake(self):
        self._wake_config.emit(self._wake_enabled, self.available and not self._discovering,
                               self._wake_phrase, self._device_id, self._wake_revision)

    @Slot(bool)
    def setActivationEnabled(self, enabled):
        if self._state == "closing" or enabled == self._wake_enabled:
            return
        try:
            self.store.set_setting("wake_enabled", "1" if enabled else "0")
        except sqlite3.Error as exc:
            self._set_feedback(f"Не удалось сохранить настройку активации. {exc}")
        else:
            self._wake_enabled = enabled
            self._wake_revision += 1
            self._sync_wake()
        self.activationChanged.emit()

    @Slot(str, result=str)
    def setActivationPhrase(self, phrase):
        try:
            phrase = parse_wake_phrase(phrase)
            if phrase == self._wake_phrase:
                return ""
            self.store.set_setting("wake_phrase", phrase)
        except ValueError as exc:
            return str(exc)
        except sqlite3.Error as exc:
            return f"Не удалось сохранить фразу активации. {exc}"
        self._wake_phrase = phrase
        self._wake_revision += 1
        self.activationChanged.emit()
        self._sync_wake()
        return ""

    @Slot(int, str, str)
    def _update_wake(self, revision, state, message):
        if revision == self._wake_revision and self._state != "closing":
            self._wake_state, self._wake_message = state, message
            self.activationStatusChanged.emit()
            self.statusChanged.emit()

    @Slot(int, object)
    def _wake_captured(self, revision, audio):
        if (revision != self._wake_revision or not self._wake_enabled or
                not self.available or self._discovering):
            return
        self._set_state("finishing")
        if audio is None:
            self._voice_result("")
        else:
            self._transcribe.emit(audio, self._preferences_model)

    @Property(int, notify=secondsChanged)
    def seconds(self):
        return self._seconds

    @Property(str, notify=feedbackChanged)
    def feedback(self):
        return self._feedback

    @Property("QVariantList", notify=commandsChanged)
    def commands(self):
        return self._commands

    @Property("QVariantList", notify=journalChanged)
    def journal(self):
        return self._journal

    @Property("QVariantMap", notify=journalChanged)
    def lastEvent(self):
        return self._journal[0] if self._journal else {}

    @Property(bool, notify=journalChanged)
    def moreEvents(self):
        return self._more_events

    @Property("QVariantList", constant=True)
    def actionOptions(self):
        return [{"id": key, "label": value} for key, value in ACTION_LABELS.items()]

    @Property("QVariantList", constant=True)
    def modelOptions(self):
        return [{"id": key, "label": value} for key, value in MODELS.items()]

    @Property(str, notify=settingsChanged)
    def selectedModel(self):
        return self._preferences_model

    @Property(str, notify=settingsChanged)
    def modelStatus(self):
        return {
            "unloaded": "Загрузится при первом распознавании",
            "loading": "Подготовка модели · первый запуск может занять больше времени",
            "ready": "Модель загружена",
            "error": "Ошибка загрузки · повторите запись для новой попытки",
        }[self._model_state]

    @Property(str, constant=True)
    def dataPath(self):
        return str(self.directory)

    @Property("QVariantList", notify=settingsChanged)
    def deviceOptions(self):
        options = [{"id": "", "label": "Системный микрофон"}, *self._devices]
        if self._device_id and not any(device["id"] == self._device_id for device in options):
            options.append({"id": self._device_id, "label": "Выбранный микрофон недоступен"})
        return options

    @Property(str, notify=settingsChanged)
    def selectedDevice(self):
        return self._device_id

    @Property(str, notify=settingsChanged)
    def microphoneStatus(self):
        if self._discovering:
            return "Поиск микрофонов…"
        if self._device_error:
            return self._device_error
        if not self._devices:
            return "Микрофоны не найдены. Проверьте подключение и разрешения Windows."
        if self._device_id and not any(device["id"] == self._device_id for device in self._devices):
            return "Выбранный микрофон недоступен. Выберите другое устройство."
        return "Устройство используется при следующей записи."

    @Property(bool, notify=settingsChanged)
    def discovering(self):
        return self._discovering

    @Property(bool, notify=closeReady)
    def canClose(self):
        return self._can_close

    @Slot()
    def clearFeedback(self):
        self._set_feedback("")

    def _set_feedback(self, text):
        self._feedback = text
        self.feedbackChanged.emit()

    @Slot(str)
    def _set_state(self, state):
        if self._state == "closing":
            return
        was_available = self.available
        self._state = state
        if state == "recording":
            self._seconds = 0
            self.secondsChanged.emit()
            self._clock.start()
            self._timer.start()
        else:
            self._timer.stop()
        if self.available != was_available:
            self._sync_wake()
        self.statusChanged.emit()

    def _update_recording(self):
        seconds = self._clock.elapsed() // 1000
        if seconds != self._seconds:
            self._seconds = seconds
            self.secondsChanged.emit()
        if seconds >= MAX_RECORDING_SECONDS:
            self.toggleRecording()

    @Slot()
    def toggleRecording(self):
        if self._state == "recording":
            self._set_state("finishing")
            self._finish.emit(self._preferences_model)
        elif self.available and not self._discovering:
            self.clearFeedback()
            self._set_state("starting")
            self._start.emit(self._device_id)

    @Slot()
    def refreshDevices(self):
        if self.available and not self._discovering:
            self._discovering = True
            self._wake_revision += 1
            self._sync_wake()
            self.settingsChanged.emit()
            self._discover.emit()

    @Slot(list, str)
    def _update_devices(self, devices, error):
        self._devices = [{"id": device["id"], "label": device["label"]} for device in devices]
        self._device_error = error
        self._discovering = False
        self.settingsChanged.emit()
        self._sync_wake()

    @Slot(str, str)
    def _update_model(self, name, status):
        if name == self._preferences_model:
            self._model_state = status
            self.settingsChanged.emit()

    @Slot(str)
    def setModel(self, name):
        if self.available and name in MODELS and name != self._preferences_model:
            try:
                self.store.set_setting("model", name)
            except sqlite3.Error as exc:
                self._set_feedback(f"Не удалось сохранить модель. {exc}")
            else:
                self._preferences_model = name
                self._model_state = "unloaded"
                self._select_model.emit(name)
            self.settingsChanged.emit()

    @Slot(str)
    def setDevice(self, device_id):
        if self.available and any(option["id"] == device_id for option in self.deviceOptions):
            try:
                self.store.set_setting("microphone", device_id)
            except sqlite3.Error as exc:
                self._set_feedback(f"Не удалось сохранить микрофон. {exc}")
            else:
                self._device_id = device_id
                self._wake_revision += 1
                self._sync_wake()
            self.settingsChanged.emit()

    @Slot(QUrl, result=str)
    def localPath(self, url):
        return str(Path(url.toLocalFile())) if url.isLocalFile() else ""

    def _refresh_commands(self):
        self._commands = [
            {"id": command.id, "name": command.name, "kind": command.kind,
             "action": ACTION_LABELS[command.kind], "enabled": command.enabled,
             "target": command.target, "phrases": list(command.phrases)}
            for command in self.store.commands()
        ]
        self.commandsChanged.emit()

    @Slot(int, str, str, str, str, bool, result=str)
    def saveCommand(self, command_id, name, kind, target, phrases, enabled):
        try:
            command = Command(
                command_id or None, name.strip(), kind, validate_target(kind, target.strip()),
                tuple(line.strip() for line in phrases.splitlines() if line.strip()), enabled,
            )
            self.store.save(command)
            self._refresh_commands()
        except CommandError as exc:
            return str(exc)
        except sqlite3.Error as exc:
            return f"Не удалось сохранить команду. {exc}"
        return ""

    @Slot(int, bool)
    def setCommandEnabled(self, command_id, enabled):
        try:
            self.store.set_enabled(command_id, enabled)
            self._refresh_commands()
        except sqlite3.Error as exc:
            self._set_feedback(f"Не удалось изменить команду. {exc}")
            self.commandsChanged.emit()

    @Slot(int, result=str)
    def deleteCommand(self, command_id):
        try:
            self.store.delete(command_id)
            self._refresh_commands()
        except sqlite3.Error as exc:
            return f"Не удалось удалить команду. {exc}"
        return ""

    def _refresh_journal(self, append=False):
        cursor = self._journal[-1]["id"] if append and self._journal else None
        rows = self.store.journal(PAGE_SIZE + 1, cursor)
        for row in rows[:PAGE_SIZE]:
            timestamp = datetime.fromisoformat(row["occurred_at"]).astimezone()
            row["time"] = timestamp.strftime("%d.%m.%Y · %H:%M:%S")
            row["sourceLabel"] = "Микрофон" if row["source"] == "voice" else "Текст"
            row["outcomeLabel"] = OUTCOME_LABELS[row["outcome"]]
        self._journal = (self._journal if append else []) + rows[:PAGE_SIZE]
        self._more_events = len(rows) > PAGE_SIZE
        self.journalChanged.emit()

    @Slot()
    def loadMoreEvents(self):
        if self._more_events:
            try:
                self._refresh_journal(append=True)
            except sqlite3.Error as exc:
                self._set_feedback(f"Не удалось загрузить журнал. {exc}")

    def _complete(self, source, text, name, outcome, message):
        try:
            self.store.log(source, text, name, outcome, message)
            self._refresh_journal()
        except sqlite3.Error as exc:
            self._set_feedback(f"{message} Не удалось обновить журнал. {exc}")
            self._set_state("error")
        else:
            self._set_state("error" if outcome == "error" else "idle")

    def _dispatch(self, source, text):
        try:
            command = self.store.match(text)
        except (sqlite3.Error, CommandError) as exc:
            self._complete(source, text, "", "error", f"Не удалось найти команду. {exc}")
            return
        if command is None:
            self._complete(source, text, "", "unmatched", "Среди включённых команд совпадений нет.")
            return
        self._pending = (source, text, command.name)
        self._set_state("executing")
        self._execute.emit(command)

    @Slot(str)
    def testText(self, text):
        if self.available and text.strip():
            self.clearFeedback()
            self._dispatch("text", text.strip())

    @Slot(str)
    def _voice_result(self, text):
        if self._state == "closing":
            return
        if normalize_phrase(text):
            self._dispatch("voice", text)
        else:
            self._complete("voice", "", "", "empty", "Речь не обнаружена. Попробуйте записать фразу ещё раз.")

    @Slot(str)
    def _voice_error(self, message):
        if self._state != "closing":
            self._complete("voice", "", "", "error", message)

    @Slot(bool, str)
    def _action_result(self, succeeded, message):
        source, text, name = self._pending
        self._pending = None
        self._complete(source, text, name, "done" if succeeded else "error", message)

    @Slot()
    def shutdown(self):
        if self._state != "closing":
            self._set_state("closing")
            self._shutdown.emit()

    @Slot()
    def _closed(self):
        self._can_close = True
        self.closeReady.emit()
