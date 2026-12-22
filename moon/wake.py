import json
from base64 import b64decode
import os
import re
import sys
from collections import deque
from pathlib import Path, PurePosixPath
from shutil import copyfileobj
from tempfile import TemporaryDirectory, TemporaryFile
from urllib.request import urlopen
from zipfile import ZipFile

from .audio import MAX_RECORDING_SECONDS, wav_buffer


DEFAULT_WAKE_PHRASE = "Лукас"
DEFAULT_STOP_PHRASE = "Замолчи"
MODEL_NAME = "vosk-model-small-ru-0.22"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000 * 2


def parse_wake_phrase(text: str) -> str:
    text = " ".join(text.split())
    if len(text) > 60 or not re.fullmatch(r"[а-яёА-ЯЁ]+(?: [а-яёА-ЯЁ]+){0,4}", text):
        raise ValueError("Введите от одного до пяти русских слов, всего до 60 букв и пробелов.")
    return text


def load_wake_model(cache: Path, status=lambda _: None):
    model_dir = cache / MODEL_NAME
    if not model_dir.is_dir():
        status("downloading")
        cache.mkdir(parents=True, exist_ok=True)
        with TemporaryFile(dir=cache) as archive:
            with urlopen(MODEL_URL, timeout=20) as response:
                copyfileobj(response, archive, length=1024 * 1024)
            with ZipFile(archive) as model_zip, TemporaryDirectory(dir=cache) as temp:
                staging = Path(temp)
                for member in model_zip.infolist():
                    parts = PurePosixPath(member.filename).parts
                    if not parts or parts[0] != MODEL_NAME or ".." in parts or "\\" in member.filename:
                        raise ValueError("Архив Vosk имеет неожиданную структуру.")
                model_zip.extractall(staging)
                try:
                    (staging / MODEL_NAME).rename(model_dir)
                except FileExistsError:
                    if not model_dir.is_dir():
                        raise
    status("loading")
    if os.name == "nt" and not str(model_dir).isascii():
        # The Windows Vosk build cannot reliably open Unicode paths.
        return model_dir
    return open_wake_model(model_dir)


def open_wake_model(path: Path):
    from vosk import Model, SetLogLevel

    SetLogLevel(-1)
    return Model(str(path))


class WakeDetector:
    def __init__(self, model, phrase: str, *, early=False):
        from vosk import KaldiRecognizer

        words = []
        for word in phrase.lower().split():
            if model.vosk_model_find_word(word) < 0:
                word = word.replace("ё", "е")
            if model.vosk_model_find_word(word) < 0:
                raise ValueError(f"Слова «{word}» нет в словаре Vosk. Выберите другую фразу.")
            words.append(word)
        self.phrase = " ".join(words)
        self.word_count = len(words)
        self.early = early
        self.stable = 0
        self.decision = None
        grammar = json.dumps([self.phrase, "[unk]"], ensure_ascii=False)
        self.recognizer = KaldiRecognizer(model, SAMPLE_RATE, grammar)
        self.recognizer.SetWords(True)
        if self.early:
            self.recognizer.SetPartialWords(True)

    def feed(self, audio: bytes) -> bool:
        if self.recognizer.AcceptWaveform(audio):
            self.stable = 0
            result = json.loads(self.recognizer.Result())
            reason, score = self._assess(result.get("text"), result.get("result", []), 0.80)
            if self.early:
                self.decision = ("final", reason, score, 0.80)
            return reason == "accepted"
        if self.early:
            partial = json.loads(self.recognizer.PartialResult())
            reason, score = self._assess(partial.get("partial"), partial.get("partial_result", []), 0.90)
            self.stable = self.stable + 1 if reason == "accepted" else 0
            if self.stable == 1:
                reason = "waiting_for_stable_partial"
            self.decision = ("partial", reason, score, 0.90)
            return reason == "accepted"
        return False

    def _assess(self, text, words, confidence):
        if not text:
            return "no_candidate", None
        if text != self.phrase:
            return "different_phrase", None
        if len(words) != self.word_count:
            return "missing_word_confidence", None
        score = min(word.get("conf", 0) for word in words)
        return ("low_confidence" if score < confidence else "accepted"), score


def serve_wake():
    """Run Vosk from its model directory when the absolute path is incompatible."""
    try:
        model = open_wake_model(Path("."))
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), flush=True)
        return
    print('{"loaded": true}', flush=True)
    detector, session, last_decision = None, None, None
    pending = bytearray()
    for line in sys.stdin.buffer:
        message = json.loads(line)
        if "phrase" in message:
            session, detector, last_decision = message["session"], None, None
            pending.clear()
            try:
                detector = WakeDetector(model, message["phrase"], early=message["early"])
            except Exception as exc:
                print(json.dumps({"session": session, "error": str(exc)}), flush=True)
            else:
                print(json.dumps({"session": session, "ready": True}), flush=True)
        elif detector is not None and message["session"] == session:
            pending.extend(b64decode(message["pcm"]))
            while len(pending) >= FRAME_BYTES * 3:
                pcm = bytes(pending[:FRAME_BYTES * 3])
                del pending[:FRAME_BYTES * 3]
                matched = detector.feed(pcm)
                decision = detector.decision
                if decision is not None and decision[:2] != last_decision:
                    print(json.dumps({"session": session, "decision": decision}), flush=True)
                    last_decision = decision[:2]
                if matched:
                    print(json.dumps({"session": session, "activated": True}), flush=True)


class CommandCapture:
    """Collect a command from fixed 30 ms mono PCM frames."""

    def __init__(self, wait_seconds: int = 5):
        from webrtcvad import Vad

        self.vad = Vad(2)
        self.wait_ms = wait_seconds * 1000
        self.frames = 0
        self.voiced = 0
        self.silence = 0
        self.pre_roll = deque(maxlen=10)
        self.blocks = []
        self.speaking = False

    def feed(self, frame: bytes) -> bool:
        self.frames += 1
        speech = self.vad.is_speech(frame, SAMPLE_RATE)
        if not self.speaking:
            self.pre_roll.append(frame)
            self.voiced = self.voiced + 1 if speech else 0
            if self.voiced >= 3:
                self.speaking = True
                self.blocks.extend(self.pre_roll)
                self.pre_roll.clear()
            return not self.speaking and self.frames * FRAME_MS >= self.wait_ms

        self.blocks.append(frame)
        self.silence = 0 if speech else self.silence + 1
        return self.silence * FRAME_MS >= 900 or self.frames * FRAME_MS >= MAX_RECORDING_SECONDS * 1000

    def audio(self):
        return wav_buffer(self.blocks, SAMPLE_RATE, 1) if self.speaking else None
