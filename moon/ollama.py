import json

from PySide6.QtCore import QByteArray, QObject, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest


OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "qwen3:4b-instruct"
DEFAULT_PERSONALITY = "Дружелюбный, спокойный и внимательный. Говоришь живо, без канцелярита."
MAX_TURNS = 8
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
    payload = {"model": model, "messages": messages, "stream": False,
               "options": {"num_predict": 320}}
    if model.lower().rsplit("/", 1)[-1].startswith("qwen3") or family.lower().startswith("qwen3"):
        payload["think"] = False
    return payload


class OllamaClient(QObject):
    models_found = Signal(list, str)
    answered = Signal(str, str)
    cancelled = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.manager = None
        self.replies = {}
        self.closing = False
        self.chat_reply = None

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

    @Slot(str, str, list, str)
    def ask(self, model, personality, history, question):
        def pick(models, error):
            if error:
                self.answered.emit("", error)
            elif model not in models:
                self.answered.emit("", f"Локальная модель «{model}» не найдена. Загрузите или выберите модель.")
            else:
                payload = chat_request(model, models[model], personality, history, question)
                self.chat_reply = self._request("/api/chat", self._answer, payload=payload, timeout=120000)

        self.chat_reply = self._get_models(pick)

    @Slot()
    def cancel_chat(self):
        reply, self.chat_reply = self.chat_reply, None
        if reply is not None:
            self.replies.pop(reply, None)
            reply.abort()
        self.cancelled.emit()

    def _answer(self, data, error):
        if error:
            self.answered.emit("", error)
            return
        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            self.answered.emit("", "Ollama не вернула текст ответа.")
        else:
            self.answered.emit(content.strip(), "")

    def close(self):
        self.closing = True
        for reply in tuple(self.replies):
            reply.abort()
