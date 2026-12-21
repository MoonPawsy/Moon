import os
from pathlib import Path


MODELS = {"small": "Small", "medium": "Medium"}


class Recognizer:
    def __init__(self, cache: Path):
        self.cache = cache
        self.name = None
        self.model = None

    def select(self, name: str):
        if name != self.name:
            self.model = None
            self.name = name

    def load(self):
        if self.model is None:
            os.environ.setdefault("HF_HOME", str(self.cache))
            from faster_whisper import WhisperModel

            self.cache.mkdir(parents=True, exist_ok=True)
            self.model = WhisperModel(
                self.name, device="cpu", compute_type="int8", download_root=str(self.cache),
            )

    def transcribe(self, audio) -> str:
        segments, _ = self.model.transcribe(
            audio, language="ru", task="transcribe", beam_size=5,
            vad_filter=True, vad_parameters={"min_speech_duration_ms": 200},
            condition_on_previous_text=False,
        )
        return " ".join(segment.text.strip() for segment in segments if segment.text.strip())
