import logging
import sqlite3
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QObject, Property, QThread, QTimer, QUrl, Signal, Slot

from .actions import validate_target
from .audio import MAX_RECORDING_SECONDS
from .commands import ACTION_LABELS, MAX_DELAY_MS, MEDIA_LABELS, VOLUME_LABELS, Action, Command, CommandError, normalize_phrase
from .dialogs import EMOTIONS
from .echo import PlaybackReference
from .ollama import DEFAULT_OLLAMA_MODEL, DEFAULT_PERSONALITY, MAX_TURNS
from .recognition import MODELS
from .storage import Store
from .speech_worker import SpeechWorker
from .tts import DEFAULT_VOICE, PREVIEW, RATES, VOICES
from .wake import DEFAULT_STOP_PHRASE, DEFAULT_WAKE_PHRASE, parse_wake_phrase
from .worker import Worker
from .windows_actions import captured_hotkey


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
    "asking": "Лукас готовит ответ",
    "tts_loading": "Загрузка Dialogs-RU",
    "synthesizing": "Подготовка озвучивания",
    "speaking": "Лукас отвечает",
    "stopping": "Останавливаем ответ",
    "followup": "Диалог продолжается",
}
OUTCOME_LABELS = {
    "done": "Выполнено", "unmatched": "Нет совпадения",
    "empty": "Нет речи", "error": "Ошибка", "answer": "Ответ Лукаса",
}
PAGE_SIZE = 50
RESPONSE_STATES = {"asking", "tts_loading", "synthesizing", "speaking"}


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
    dialogueChanged = Signal()
    ollamaChanged = Signal()
    speechSettingsChanged = Signal()
    speechStatusChanged = Signal()

    _discover = Signal()
    _start = Signal(str)
    _finish = Signal(str)
    _select_model = Signal(str)
    _execute = Signal(object)
    _wake_config = Signal(bool, bool, str, str, int, bool, str)
    _transcribe = Signal(object, str)
    _get_ollama_models = Signal()
    _preload_ollama = Signal(str)
    _preload_speech = Signal()
    _preload_wake = Signal()
    _ask = Signal(str, str, list, str)
    _speak = Signal(str, str, str, int, str)
    _cancel_chat = Signal()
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
        self._stop_phrase = store.setting("stop_phrase", DEFAULT_STOP_PHRASE)
        self._wake_revision = 0
        self._wake_state = "off"
        self._wake_message = ""
        self._wake_model_state = "unloaded"
        self._ollama_model = store.setting("ollama_model", DEFAULT_OLLAMA_MODEL)
        self._personality = store.setting("personality", DEFAULT_PERSONALITY)
        self._ollama_models = []
        self._ollama_loading = False
        self._ollama_error = ""
        self._ollama_warm = "unloaded"
        self._dialogue = []
        self._question = None
        self._followup_enabled = store.setting("followup", "0") == "1"
        self._followup_next = False
        self._following = False
        stored_voice = store.setting("tts_voice", DEFAULT_VOICE)
        voice = stored_voice if stored_voice in VOICES else DEFAULT_VOICE
        if voice != stored_voice:
            store.set_setting("tts_voice", voice)
        self._speech_settings = {
            "enabled": store.setting("tts_enabled", "1"),
            "voice": voice,
            "rate": store.setting("tts_rate", "medium"),
            "volume": store.setting("tts_volume", "85"),
            "emotion": store.setting("tts_emotion", "neutral"),
        }
        self._tts_state = "unloaded"
        self._tts_error = ""
        self._after_speech = None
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

        playback = PlaybackReference()
        self._workers_left = 2
        self.thread = QThread(self)
        self.speech_thread = QThread(self)
        self.worker = Worker(directory / "models", playback)
        self.speech_worker = SpeechWorker(directory / "models", playback)
        self.worker.moveToThread(self.thread)
        self.speech_worker.moveToThread(self.speech_thread)
        self._discover.connect(self.worker.discover)
        self._start.connect(self.worker.start)
        self._finish.connect(self.worker.finish)
        self._select_model.connect(self.worker.select_model)
        self._execute.connect(self.worker.execute)
        self._wake_config.connect(self.worker.wake.configure)
        self._transcribe.connect(self.worker.transcribe)
        self._get_ollama_models.connect(self.worker.ollama.list_models)
        self._preload_ollama.connect(self.worker.ollama.preload)
        self._preload_speech.connect(self.speech_worker.preload)
        self._preload_wake.connect(self.worker.wake.preload)
        self._ask.connect(self.worker.ollama.ask)
        self._cancel_chat.connect(self.worker.ollama.cancel_chat)
        self._speak.connect(self.worker.queue_speech)
        self.worker.speech_requested.connect(self.speech_worker.speak)
        self.speech_worker.playback_devices.connect(self.worker.wake.playback_devices)
        self.speech_worker.playback_route.connect(self.worker.wake.prepare_playback)
        self._shutdown.connect(self.worker.shutdown)
        self._shutdown.connect(self.speech_worker.shutdown)
        self.worker.phase.connect(self._set_state)
        self.worker.devices_found.connect(self._update_devices)
        self.worker.model_changed.connect(self._update_model)
        self.worker.recognized.connect(self._voice_result)
        self.worker.speech_failed.connect(self._voice_error)
        self.worker.action_done.connect(self._action_result)
        self.worker.wake.status.connect(self._update_wake)
        self.worker.wake.model_status.connect(self._update_wake_model)
        self.worker.wake.captured.connect(self._wake_captured)
        self.worker.wake.interrupted.connect(self._voice_interrupt)
        self.worker.ollama.models_found.connect(self._update_ollama_models)
        self.worker.ollama.warm_changed.connect(self._update_ollama_warm)
        self.worker.ollama.answered.connect(self._ollama_answer)
        self.worker.ollama.cancelled.connect(self._chat_cancelled)
        self.speech_worker.phase.connect(self._speech_phase)
        self.speech_worker.tts_changed.connect(self._update_tts)
        self.speech_worker.tts_done.connect(self._speech_done)
        self.worker.stopped.connect(self.thread.quit)
        self.thread.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self._closed)
        self.speech_worker.stopped.connect(self.speech_thread.quit)
        self.speech_thread.finished.connect(self.speech_worker.deleteLater)
        self.speech_thread.finished.connect(self._closed)
        self.thread.start()
        self.speech_thread.start()
        self.refreshDevices()

    def preload_models(self):
        self._preload_wake.emit()
        self._select_model.emit(self._preferences_model)
        self._preload_speech.emit()
        self._preload_ollama.emit(self._ollama_model)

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

    @Property(str, notify=activationChanged)
    def stopPhrase(self):
        return self._stop_phrase

    @Property(bool, notify=statusChanged)
    def canStopResponse(self):
        return self._state in RESPONSE_STATES

    @Property(bool, notify=statusChanged)
    def stopListening(self):
        return self.canStopResponse and self._wake_state == "stop_listening"

    @Property(str, notify=activationStatusChanged)
    def activationStatus(self):
        if self._wake_message:
            return self._wake_message
        return {
            "off": "Прослушивание выключено",
            "paused": "Прослушивание приостановлено",
            "wake_loading": self.wakeModelStatus,
            "wake_starting": "Подключение микрофона",
            "listening": "Микрофон включён. Ожидание фразы активации.",
            "wake_prompt": "Фраза активации распознана",
            "auto_recording": "Запись команды. Пауза в речи завершает запись.",
            "followup": "Микрофон включён. Можно продолжить без фразы активации.",
            "wake_error": "Прослушивание прервано",
            "stop_loading": self.wakeModelStatus,
            "stop_starting": "Подключение микрофона для голосовой остановки.",
            "stop_listening": "Микрофон распознаёт только фразу остановки.",
            "stop_error": "Голосовая остановка временно недоступна.",
        }[self._wake_state]

    @Property(str, notify=activationStatusChanged)
    def wakeModelStatus(self):
        return {
            "unloaded": "Модель Vosk ожидает подготовки.",
            "checking": "Проверка кэша Vosk…",
            "downloading": "Скачивание модели Vosk…",
            "loading": "Загрузка модели Vosk в память…",
            "ready": "Модель Vosk готова.",
            "error": "Не удалось загрузить модель Vosk.",
        }[self._wake_model_state]

    @Slot(str)
    def _update_wake_model(self, state):
        self._wake_model_state = state
        self.activationStatusChanged.emit()

    def _sync_wake(self):
        active = self.available and not self._discovering
        followup = self._followup_next and active and self._wake_enabled
        self._followup_next = False
        if followup:
            self._following = True
        stop_phrase = self._stop_phrase if self.canStopResponse and not self._discovering else ""
        self._wake_config.emit(self._wake_enabled, active, self._wake_phrase, self._device_id,
                               self._wake_revision, followup, stop_phrase)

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
            self._following = False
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

    @Slot(str, result=str)
    def setStopPhrase(self, phrase):
        try:
            phrase = parse_wake_phrase(phrase) if phrase.strip() else ""
            self.store.set_setting("stop_phrase", phrase)
        except ValueError as exc:
            return str(exc)
        except sqlite3.Error as exc:
            return f"Не удалось сохранить фразу остановки. {exc}"
        if phrase != self._stop_phrase:
            self._stop_phrase = phrase
            self._wake_revision += 1
            self.activationChanged.emit()
            self._sync_wake()
        return ""

    @Slot(int)
    def _voice_interrupt(self, revision):
        logger = logging.getLogger("moon.interrupt")
        if revision != self._wake_revision or not self.canStopResponse:
            logger.info("stop_phrase_ignored session=%d current_session=%d state=%s",
                        revision, self._wake_revision, self._state)
        else:
            logger.info("stop_phrase_accepted session=%d state=%s", revision, self._state)
            self.stopResponse()

    @Slot()
    def stopResponse(self):
        if not self.canStopResponse:
            return
        chat = self._state == "asking"
        self._question = None
        self._followup_next = False
        self.speech_worker.cancel_speech.set()
        self._set_state("stopping")
        if chat:
            self._cancel_chat.emit()

    @Slot()
    def _chat_cancelled(self):
        if self._state == "stopping":
            self._finish_turn("idle")

    @Slot(int, str, str)
    def _update_wake(self, revision, state, message):
        if revision == self._wake_revision and self._state != "closing":
            if state in {"off", "listening", "wake_error"}:
                self._following = False
            self._wake_state, self._wake_message = state, message
            self.activationStatusChanged.emit()
            self.statusChanged.emit()

    @Slot(int, object)
    def _wake_captured(self, revision, audio):
        if (revision != self._wake_revision or not self._wake_enabled or
                not self.available or self._discovering):
            return
        self._following = False
        self._set_state("finishing")
        if audio is None:
            self._voice_result("")
        else:
            self._transcribe.emit(audio, self._preferences_model)

    @Property("QVariantList", notify=dialogueChanged)
    def dialogue(self):
        return self._dialogue

    @Property("QVariantList", notify=ollamaChanged)
    def ollamaOptions(self):
        names = list(self._ollama_models)
        if self._ollama_model not in names:
            names.insert(0, self._ollama_model)
        return [{"id": name, "label": name} for name in names]

    @Property(str, notify=ollamaChanged)
    def ollamaModel(self):
        return self._ollama_model

    @Property(str, notify=ollamaChanged)
    def ollamaStatus(self):
        if self._ollama_loading:
            return "Проверка локальных моделей…"
        if self._ollama_error:
            return self._ollama_error
        if self._ollama_warm == "loading":
            return "Загрузка модели Ollama в память…"
        if self._ollama_warm == "ready":
            return "Модель Ollama готова."
        if self._ollama_model not in self._ollama_models:
            return "Загрузите модель в Ollama и обновите список."
        return "Локальная модель готова к запросу."

    @Property(bool, notify=ollamaChanged)
    def ollamaLoading(self):
        return self._ollama_loading

    @Property(str, notify=ollamaChanged)
    def personality(self):
        return self._personality

    @Property(bool, notify=ollamaChanged)
    def followupEnabled(self):
        return self._followup_enabled

    def _save_preference(self, key, value):
        try:
            self.store.set_setting(key, value)
        except sqlite3.Error as exc:
            self._set_feedback(f"Не удалось сохранить настройку. {exc}")
            return False
        return True

    @Slot()
    def refreshOllamaModels(self):
        if not self._ollama_loading and self._state != "closing":
            self._ollama_loading = True
            self.ollamaChanged.emit()
            self._get_ollama_models.emit()

    @Slot(list, str)
    def _update_ollama_models(self, models, error):
        self._ollama_loading = False
        self._ollama_models = models
        self._ollama_error = error
        self.ollamaChanged.emit()

    @Slot(str, str, str)
    def _update_ollama_warm(self, model, state, error):
        if model == self._ollama_model:
            self._ollama_warm = state
            self._ollama_error = error
            self.ollamaChanged.emit()

    @Slot(str)
    def setOllamaModel(self, model):
        if (self.available and model != self._ollama_model and model in self._ollama_models
                and self._save_preference("ollama_model", model)):
            self._ollama_model = model
            self._ollama_error = ""
            self._ollama_warm = "loading"
            self._preload_ollama.emit(model)
        self.ollamaChanged.emit()

    @Slot(str, result=bool)
    def setPersonality(self, text):
        text = text.strip()
        if len(text) > 1000 or not self._save_preference("personality", text):
            return False
        self._personality = text
        self.ollamaChanged.emit()
        return True

    def _cancel_followup(self):
        self._followup_next = False
        if self._following:
            self._following = False
            self._wake_revision += 1
            self._sync_wake()

    @Slot(bool)
    def setFollowupEnabled(self, enabled):
        if self._save_preference("followup", "1" if enabled else "0"):
            self._followup_enabled = enabled
            if not enabled:
                self._cancel_followup()
        self.ollamaChanged.emit()

    @Slot()
    def clearDialogue(self):
        if self.available:
            self._dialogue = []
            self._cancel_followup()
            self.dialogueChanged.emit()

    @Property("QVariantList", constant=True)
    def voiceOptions(self):
        return [{"id": key, "label": label} for key, label in VOICES.items()]

    @Property("QVariantList", constant=True)
    def speechRateOptions(self):
        return [{"id": key, "label": label} for key, label in RATES.items()]

    @Property("QVariantList", constant=True)
    def speechEmotionOptions(self):
        return [{"id": key, "label": label} for key, label in EMOTIONS.items()]

    @Property(str, notify=speechSettingsChanged)
    def speechEmotion(self):
        return self._speech_settings["emotion"]

    @Property(str, notify=speechSettingsChanged)
    def speechVoice(self):
        return self._speech_settings["voice"]

    @Property(str, notify=speechSettingsChanged)
    def speechRate(self):
        return self._speech_settings["rate"]

    @Property(int, notify=speechSettingsChanged)
    def speechVolume(self):
        return int(self._speech_settings["volume"])

    @Property(bool, notify=speechSettingsChanged)
    def speechEnabled(self):
        return self._speech_settings["enabled"] == "1"

    @Property(str, notify=speechStatusChanged)
    def speechStatus(self):
        return self._tts_error or {
            "unloaded": "Модель Dialogs-RU ожидает подготовки.",
            "checking": "Проверка кэша Dialogs-RU…",
            "downloading": "Скачивание модели Dialogs-RU VITS2…",
            "loading": "Загрузка модели Dialogs-RU VITS2 в память…",
            "ready": "Модель Dialogs-RU готова.",
            "error": "Ошибка озвучивания.",
        }[self._tts_state]

    @Slot(str, str)
    def setSpeechOption(self, key, value):
        allowed = {"enabled": {"0", "1"}, "voice": VOICES, "rate": RATES, "emotion": EMOTIONS,
                   "volume": {str(number) for number in range(101)}}
        if value in allowed.get(key, ()) and self._save_preference("tts_" + key, value):
            self._speech_settings[key] = value
            if key == "enabled" and value == "0":
                self.speech_worker.cancel_speech.set()
        self.speechSettingsChanged.emit()

    @Slot()
    def previewVoice(self):
        if self.available and not self._discovering and self.speechVolume:
            self.clearFeedback()
            self._begin_speech(PREVIEW, "idle", False)

    def _begin_speech(self, text, end_state, followup):
        self._after_speech = (end_state, followup)
        self.speech_worker.cancel_speech.clear()
        self._set_state("synthesizing")
        self._speak.emit(text, self.speechVoice, self.speechRate, self.speechVolume, self.speechEmotion)

    @Slot(str)
    def _speech_phase(self, phase):
        if self.canStopResponse:
            self._set_state(phase)

    @Slot(str, str)
    def _update_tts(self, state, error):
        self._tts_state, self._tts_error = state, error
        self.speechStatusChanged.emit()

    @Slot(str)
    def _speech_done(self, error):
        end_state, followup = self._after_speech
        self._after_speech = None
        if self._state == "closing":
            return
        if self._state == "stopping":
            self._finish_turn("idle")
            return
        if error:
            self._set_feedback(error)
        self._finish_turn(end_state, followup)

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
    def volumeActions(self):
        return [{"id": key, "label": value} for key, value in VOLUME_LABELS.items()]

    @Property("QVariantList", constant=True)
    def mediaActions(self):
        return [{"id": key, "label": value} for key, value in MEDIA_LABELS.items()]

    @Property(int, constant=True)
    def maxActionDelay(self):
        return MAX_DELAY_MS

    @Property("QVariantList", constant=True)
    def modelOptions(self):
        return [{"id": key, "label": value} for key, value in MODELS.items()]

    @Property(str, notify=settingsChanged)
    def selectedModel(self):
        return self._preferences_model

    @Property(str, notify=settingsChanged)
    def modelStatus(self):
        return {
            "unloaded": "Модель ожидает подготовки",
            "checking": "Проверка кэша Faster Whisper…",
            "downloading": "Скачивание модели Faster Whisper…",
            "loading": "Загрузка модели Faster Whisper в память…",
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
        was_stoppable = self.canStopResponse
        self._state = state
        if not self.available:
            self._following = False
        if state == "recording":
            self._seconds = 0
            self.secondsChanged.emit()
            self._clock.start()
            self._timer.start()
        else:
            self._timer.stop()
        if was_stoppable != self.canStopResponse:
            self._wake_revision += 1
        if self.available != was_available or was_stoppable != self.canStopResponse:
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
        self._commands = []
        for command in self.store.commands():
            actions = [self._action_fields(action) for action in command.actions]
            action = actions[0]["label"] if len(actions) == 1 else f"Последовательность · {len(actions)}"
            target = actions[0]["detail"] if len(actions) == 1 else " → ".join(item["label"] for item in actions)
            self._commands.append({"id": command.id, "name": command.name, "kind": command.kind,
                                   "action": action, "enabled": command.enabled, "target": target,
                                   "actions": actions, "phrases": list(command.phrases), "response": command.response})
        self.commandsChanged.emit()

    @staticmethod
    def _action_fields(action):
        return {"kind": action.kind, "target": action.target, "delay_ms": action.delay_ms,
                "label": ACTION_LABELS[action.kind], "detail": action.detail}

    @staticmethod
    def _validated_action(kind, target, delay):
        return Action(kind, validate_target(kind, target.strip()), delay)

    @Slot(str, str, int, result="QVariantMap")
    def validateCommandAction(self, kind, target, delay):
        try:
            return self._action_fields(self._validated_action(kind, target, delay))
        except CommandError as exc:
            return {"error": str(exc)}

    @Slot(int, int, int, result="QVariantMap")
    def captureHotkey(self, key, modifiers, scan):
        try:
            return {"value": captured_hotkey(key, modifiers, scan)}
        except CommandError as exc:
            return {"error": str(exc)}

    @Slot(int, str, str, str, str, bool, result=str)
    @Slot(int, str, str, str, str, bool, str, result=str)
    def saveCommand(self, command_id, name, kind, target, phrases, enabled, response=""):
        return self.saveCommandActions(command_id, name, [{"kind": kind, "target": target}], phrases, enabled, response)

    @Slot(int, str, "QVariantList", str, bool, str, result=str)
    def saveCommandActions(self, command_id, name, actions, phrases, enabled, response):
        try:
            entries = tuple(self._validated_action(item["kind"], item["target"], item.get("delay_ms", 0))
                            for item in actions)
            command = Command.from_actions(
                command_id or None, name.strip(), entries,
                tuple(line.strip() for line in phrases.splitlines() if line.strip()), enabled, response.strip(),
            )
            self.store.save(command)
            self._refresh_commands()
        except CommandError as exc:
            return str(exc)
        except (AttributeError, KeyError, TypeError):
            return "Проверьте настройки действий команды."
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

    def _finish_turn(self, state, followup=False):
        self._followup_next = followup and self._followup_enabled and self._wake_enabled
        self._set_state(state)

    def _complete(self, source, text, name, outcome, message, *, spoken="", followup=False):
        end_state = "error" if outcome == "error" else "idle"
        try:
            self.store.log(source, text, name, outcome, message)
            self._refresh_journal()
        except sqlite3.Error as exc:
            self._set_feedback(f"{message} Не удалось обновить журнал. {exc}")
            end_state = "error"
        if spoken and self.speechEnabled and self.speechVolume and self._state != "closing":
            self._begin_speech(spoken, end_state, followup)
        else:
            self._finish_turn(end_state, followup)

    def _dispatch(self, source, text):
        try:
            command = self.store.match(text)
        except (sqlite3.Error, CommandError) as exc:
            self._complete(source, text, "", "error", f"Не удалось найти команду. {exc}")
            return
        if command is None:
            self._question = (source, text)
            self._set_state("asking")
            self._ask.emit(self._ollama_model, self._personality, self._dialogue, text)
            return
        self._pending = (source, text, command.name, command.response)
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
        if self._state == "closing" or self._pending is None:
            return
        source, text, name, response = self._pending
        self._pending = None
        spoken = response if succeeded else ""
        if spoken:
            message = f"{message} {spoken}"
        self._complete(source, text, name, "done" if succeeded else "error", message, spoken=spoken)

    @Slot(str, str)
    def _ollama_answer(self, answer, error):
        if self._state != "asking" or self._question is None:
            return
        source, question = self._question
        self._question = None
        self._ollama_error = error
        self.ollamaChanged.emit()
        if error:
            self._complete(source, question, "", "unmatched", f"Команда не найдена. {error}")
            return
        self._dialogue = [*self._dialogue, {"question": question, "answer": answer}][-MAX_TURNS:]
        self.dialogueChanged.emit()
        self._complete(source, question, "", "answer", answer, spoken=answer, followup=source == "voice")

    @Slot()
    def shutdown(self):
        if self._state != "closing":
            self.speech_worker.cancel_speech.set()
            self._set_state("closing")
            self._shutdown.emit()

    @Slot()
    def _closed(self):
        self._workers_left -= 1
        if not self._workers_left:
            self._can_close = True
            self.closeReady.emit()
