import json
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


DEFAULT_WAKE_PHRASE = "Луна"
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


def load_wake_model(cache: Path):
    model_dir = cache / MODEL_NAME
    if not model_dir.is_dir():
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
    if os.name == "nt" and not str(model_dir).isascii():
        # The Windows Vosk build cannot reliably open Unicode paths.
        return model_dir
    return open_wake_model(model_dir)


def open_wake_model(path: Path):
    from vosk import Model, SetLogLevel

    SetLogLevel(-1)
    return Model(str(path))


class WakeDetector:
    def __init__(self, model, phrase: str):
        from vosk import KaldiRecognizer

        words = []
        for word in phrase.lower().split():
            if model.vosk_model_find_word(word) < 0:
                word = word.replace("ё", "е")
            if model.vosk_model_find_word(word) < 0:
                raise ValueError(f"Слова «{word}» нет в словаре Vosk. Выберите другую фразу.")
            words.append(word)
        self.phrase = " ".join(words)
        grammar = json.dumps([self.phrase, "[unk]"], ensure_ascii=False)
        self.recognizer = KaldiRecognizer(model, SAMPLE_RATE, grammar)
        self.recognizer.SetWords(True)

    def feed(self, audio: bytes) -> bool:
        if not self.recognizer.AcceptWaveform(audio):
            return False
        result = json.loads(self.recognizer.Result())
        words = result.get("result", [])
        return (result.get("text") == self.phrase and len(words) == len(self.phrase.split())
                and all(word.get("conf", 0) >= 0.80 for word in words))


def serve_wake(phrase: str):
    """Run Vosk from its model directory when the absolute path is incompatible."""
    try:
        detector = WakeDetector(open_wake_model(Path(".")), phrase)
        print('{"ready": true}', flush=True)
        while pcm := sys.stdin.buffer.read(FRAME_BYTES * 3):
            if detector.feed(pcm):
                print('{"activated": true}', flush=True)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), flush=True)


class CommandCapture:
    """Collect a command from fixed 30 ms mono PCM frames."""

    def __init__(self):
        from webrtcvad import Vad

        self.vad = Vad(2)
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
            return not self.speaking and self.frames * FRAME_MS >= 5000

        self.blocks.append(frame)
        self.silence = 0 if speech else self.silence + 1
        return self.silence * FRAME_MS >= 900 or self.frames * FRAME_MS >= MAX_RECORDING_SECONDS * 1000

    def audio(self):
        return wav_buffer(self.blocks, SAMPLE_RATE, 1) if self.speaking else None
