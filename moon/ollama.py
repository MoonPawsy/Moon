import json
from time import perf_counter

from PySide6.QtCore import QByteArray, QObject, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from .performance import LOG, elapsed_ms


OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "qwen3:4b-instruct"
DEFAULT_PERSONALITY = "Дружелюбный, спокойный и внимательный. Говоришь живо, без канцелярита."
MAX_TURNS = 8
KEEP_ALIVE = -1
BASE_PROMPT = (
    "Тебя зовут Лукас. Отвечай на русском, естественно и кратко, обычно в двух-трёх предложениях. "
    "Используй обычный текст без Markdown. Уместно выражай эмоции словами и знаками препинания. "
    "Числа по возможности пиши словами, ответ может быть прочитан вслух. "
    "У тебя нет доступа к системным командам, программам и файлам. Не утверждай, что выполнил действие."
)


def local_models(data: dict) -> dict[str, str]:
    models = {}
    for entry in data["models"]:
        name = entry.get("model") or entry.get("name")
        if (isinstance(name, str) and name and not name.lower().endswith(("-cloud", ":cloud"))
                and not entry.get("remote_host") and not entry.get("remote_model")):
            models[name] = (entry.get("details") or {}).get("family") or ""
    return models


def chat_request(model: str, family: str, personality: str, history: list, question: str) -> dict:
    prompt = BASE_PROMPT + (" Описание личности. " + personality if personality else "")
    messages = [{"role": "system", "content": prompt}]
    budget = 6000
    turns = []
    for turn in reversed(history[-MAX_TURNS:]):
        size = len(turn["question"]) + len(turn["answer"])
        if size > budget:
            break
        budget -= size
        turns.append(turn)
    for turn in reversed(turns):
        messages.extend((
            {"role": "user", "content": turn["question"]},
            {"role": "assistant", "content": turn["answer"]},
        ))
    messages.append({"role": "user", "content": question})
    payload = {"model": model, "messages": messages, "stream": False, "keep_alive": KEEP_ALIVE,
               "options": {"num_predict": 320}}
    if model.lower().rsplit("/", 1)[-1].startswith("qwen3") or family.lower().startswith("qwen3"):
        payload["think"] = False
    return payload


class OllamaClient(QObject):
    models_found = Signal(list, str)
    answered = Signal(str, str)
    cancelled = Signal()
    warm_changed = Signal(str, str, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.manager = None
        self.replies = {}
        self.closing = False
        self.chat_reply = None
        self.chat_started = None
        self.chat_model = None
        self.warm_reply = None

    def _request(self, path, callback, *, payload=None, timeout=3000):
        if self.manager is None:
            self.manager = QNetworkAccessManager(self)
            self.manager.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
            self.manager.finished.connect(self._finished)
        request = QNetworkRequest(QUrl(OLLAMA_URL + path))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setTransferTimeout(timeout)
        if payload is None:
            reply = self.manager.get(request)
        else:
            request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
            reply = self.manager.post(request, QByteArray(json.dumps(payload).encode("utf-8")))
        self.replies[reply] = callback
        return reply

    @Slot(QNetworkReply)
    def _finished(self, reply):
        callback = self.replies.pop(reply, None)
        if self.chat_reply is reply:
            self.chat_reply = None
        if self.warm_reply is reply:
            self.warm_reply = None
        try:
            if self.closing or callback is None:
                return
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            if status is None:
                if reply.error() == QNetworkReply.NetworkError.TimeoutError:
                    callback(None, "Ollama не ответила вовремя.")
                else:
                    callback(None, "Ollama недоступна. Запустите Ollama и повторите запрос.")
            elif status != 200:
                callback(None, f"Ollama вернула ошибку HTTP {status}.")
            else:
                try:
                    data = json.loads(bytes(reply.readAll()))
                    if not isinstance(data, dict):
                        raise ValueError
                except ValueError:
                    callback(None, "Ollama вернула ответ в неожиданном формате.")
                else:
                    callback(data, "")
        finally:
            reply.deleteLater()

    def _get_models(self, callback):
        def done(data, error):
            if error:
                callback({}, error)
                return
            try:
                models = local_models(data)
            except (AttributeError, KeyError, TypeError):
                callback({}, "Не удалось прочитать список моделей Ollama.")
            else:
                callback(models, "")

        return self._request("/api/tags", done)

    @Slot()
    def list_models(self):
        self._get_models(lambda models, error: self.models_found.emit(sorted(models), error))

    @Slot(str)
    def preload(self, model):
        self._abort(self.warm_reply)
        self.warm_changed.emit(model, "loading", "")

        def pick(models, error):
            self.models_found.emit(sorted(models), error)
            if error or model not in models:
                self.warm_changed.emit(model, "error", error or f"Локальная модель «{model}» не найдена.")
                return
            def loaded(data, error):
                if not error and not data.get("done"):
                    error = "Ollama не подтвердила загрузку модели."
                self.warm_changed.emit(model, "error" if error else "ready", error)

            payload = {"model": model, "stream": False, "keep_alive": KEEP_ALIVE}
            self.warm_reply = self._request("/api/generate", loaded, payload=payload, timeout=120000)

        self.warm_reply = self._get_models(pick)

    @Slot(str, str, list, str)
    def ask(self, model, personality, history, question):
        self.chat_started, self.chat_model = perf_counter(), model

        def pick(models, error):
            if error:
                self._trace_generation("error")
                self.warm_changed.emit(model, "error", error)
                self.answered.emit("", error)
            elif model not in models:
                error = f"Локальная модель «{model}» не найдена. Загрузите или выберите модель."
                self._trace_generation("error")
                self.warm_changed.emit(model, "error", error)
                self.answered.emit("", error)
            else:
                payload = chat_request(model, models[model], personality, history, question)
                self.chat_reply = self._request("/api/chat", self._answer, payload=payload, timeout=120000)

        self.chat_reply = self._get_models(pick)

    @Slot()
    def cancel_chat(self):
        reply, self.chat_reply = self.chat_reply, None
        self._abort(reply)
        self._trace_generation("cancelled")
        self.cancelled.emit()

    def _abort(self, reply):
        if reply is not None:
            self.replies.pop(reply, None)
            reply.abort()

    def _trace_generation(self, outcome, data=None):
        if self.chat_started is None:
            return
        data = data or {}
        load, inference = data.get("load_duration"), data.get("eval_duration")
        LOG.info("generation_finished model=%s duration_ms=%.1f outcome=%s load_ms=%s eval_ms=%s",
                 self.chat_model, elapsed_ms(self.chat_started), outcome,
                 round(load / 1e6, 1) if isinstance(load, int) else None,
                 round(inference / 1e6, 1) if isinstance(inference, int) else None)
        self.chat_started = None

    def _answer(self, data, error):
        if error:
            self._trace_generation("error")
            self.warm_changed.emit(self.chat_model, "error", error)
            self.answered.emit("", error)
            return
        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            self._trace_generation("error", data)
            self.answered.emit("", "Ollama не вернула текст ответа.")
        else:
            self._trace_generation("ok", data)
            self.warm_changed.emit(self.chat_model, "ready", "")
            self.answered.emit(content.strip(), "")

    def close(self):
        self.closing = True
        self._trace_generation("cancelled")
        for reply in tuple(self.replies):
            reply.abort()
