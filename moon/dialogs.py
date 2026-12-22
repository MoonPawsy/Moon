import os
import re
import sys
from pathlib import Path


MODEL_REPO = "frappuccino/dialogs-ru-vits2"
MODEL_REVISION = "72b3253b8e3dabc75fcaf1efcce1b83c2b4c52bb"
MODEL_FILES = (
    "S_monotonic_align.py", "attentions.py", "averaged_G_615000.pth", "commons.py",
    "config.json", "models.py", "modules.py", "pqmf.py", "stft.py", "transforms.py",
    "tts.py", "text/__init__.py", "text/cleaners.py", "text/rutextnorm.py", "text/symbols.py",
)
VOICES = {"dima": "Дима", "masha": "Маша", "sveta": "Света"}
SPEAKER_IDS = {"dima": 2, "masha": 0, "sveta": 1}
RATES = {"slow": "Медленнее", "medium": "Обычная", "fast": "Быстрее"}
LENGTH_SCALES = {"slow": 1.2, "medium": 1.0, "fast": 0.85}
EMOTIONS = {"neutral": "Нейтральная", "auto": "Автоматическая"}
SAMPLE_RATE = 22050

PAUSE_MS = {",": 150, ".": 350, "…": 350, "?": 400, "!": 400}
PUNCTUATION = re.compile(r"""[,.…?!]+[»”"'\)\]]*""")
PROTECTED = re.compile(
    r"(?<=\d)[.,](?=\d)"
    r"|(?<=\w)\.(?=[a-zа-яё])"
    r"|\b(?:т\.\s*[дпекноч]\.|и\.\s*о\.|н\.\s*э\.)"
    r"|\b(?:гг?|ул|просп|корп|кв|тел|стр|рис|мин|сек|см|мм|км|руб|коп|тыс|млн|млрд|им|др|проч)\.",
    re.IGNORECASE,
)
INITIALS = re.compile(r"\b(?:[А-ЯЁA-Z]\.\s*){1,3}(?=[А-ЯЁA-Z][а-яёa-z])")
EMOTION_CUES = {
    1: re.compile(r"^(?:поздравляю\b|отличные новости\b|какая радость\b|"
                  r"(?:я )?(?:очень )?рад(?:а)? за (?:вас|тебя)\b|"
                  r"(?:ура|здорово|прекрасно)[!,.]|у нас получилось\b)"),
    2: re.compile(r"^(?:вот это да\b|ух ты\b|какая неожиданность\b|"
                  r"(?:я )?(?:совсем )?не ожидал(?:а)?\b)"),
    10: re.compile(r"^(?:мне (?:очень )?жаль\b|сочувствую\b|"
                   r"прими(?:те)? (?:мои )?соболезнования\b|какая печальная новость\b)"),
}


def response_emotion(text: str) -> int:
    evidence = set()
    for sentence in re.split(r"[.!?…]+\s+|\n+", text.lower()):
        sentence = sentence.lstrip(" \t—–*")
        evidence.update(emotion for emotion, cue in EMOTION_CUES.items() if cue.search(sentence))
    return evidence.pop() if len(evidence) == 1 else 0


def speech_segments(text: str) -> list[tuple[str, int]]:
    text = re.sub(r"\[([^\]\n]+)\]\(https?://[^)]+\)", r"\1", text)
    protected = set()
    for pattern in (PROTECTED, INITIALS):
        for token in pattern.finditer(text):
            protected.update(range(token.start(), token.end()))
    for address in re.finditer(r"https?://[^\s<>()]+", text):
        protected.update(range(address.start(), address.start() + len(address[0].rstrip(".,?!»"))))

    segments = []
    start = 0
    for match in PUNCTUATION.finditer(text):
        pause = max((PAUSE_MS.get(char, 0) for pos, char in enumerate(match[0], match.start())
                     if pos not in protected), default=0)
        if pause:
            segment = text[start:match.end()].strip()
            if any(char.isalnum() for char in segment):
                segments.append((segment, pause))
            start = match.end()
    tail = text[start:].strip()
    if any(char.isalnum() for char in tail):
        segments.append((tail, 0))
    return segments


def _trim_padding(audio):
    import numpy as np

    frame = round(SAMPLE_RATE * 0.005)
    levels = np.abs(audio.astype(np.int32))
    peaks = np.maximum.reduceat(levels, np.arange(0, levels.size, frame))
    active = np.flatnonzero(peaks >= max(130, peaks.max() * 0.012))
    if not active.size:
        return audio[:0]
    return audio[active[0] * frame:min((active[-1] + 1) * frame, audio.size)]


def render_speech(model, text, voice, rate, volume, emotion_mode="neutral") -> bytes:
    chunks = []
    sentence = []
    for segment, pause in speech_segments(text):
        sentence.append((segment, pause))
        if pause == PAUSE_MS[","]:
            continue
        _render_sentence(model, sentence, voice, rate, volume, emotion_mode, chunks)
        sentence.clear()
    if sentence:
        _render_sentence(model, sentence, voice, rate, volume, emotion_mode, chunks)
    if not chunks:
        raise ValueError("В ответе нет текста для озвучивания.")
    return b"".join(chunks)


def _render_sentence(model, sentence, voice, rate, volume, emotion_mode, chunks):
    import numpy as np

    emotion = response_emotion(" ".join(part for part, _ in sentence)) if emotion_mode == "auto" else 0
    for segment, pause in sentence:
        sample_rate, audio, _ = model.synthesize(
            segment, speaker_id=SPEAKER_IDS[voice], emotion_id=emotion, length_scale=LENGTH_SCALES[rate],
        )
        if sample_rate != SAMPLE_RATE or not audio.size:
            raise ValueError("Dialogs-RU вернул звук в неожиданном формате.")
        audio = _trim_padding(audio).astype(np.float32)
        if audio.size:
            fade = min(round(SAMPLE_RATE * 0.008), audio.size // 2)
            if fade:
                ramp = np.linspace(0, 1, fade, dtype=np.float32)
                audio[:fade] *= ramp
                audio[-fade:] *= ramp[::-1]
            chunks.append((audio * (volume / 100)).astype("<i2").tobytes())
            if pause:
                chunks.append(bytes(round(SAMPLE_RATE * pause / 1000) * 2))


def load_dialogs(cache: Path, status=lambda _: None):
    os.environ["HF_HOME"] = str(cache)
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    options = dict(repo_id=MODEL_REPO, revision=MODEL_REVISION, cache_dir=cache, allow_patterns=MODEL_FILES)
    try:
        snapshot = Path(snapshot_download(**options, local_files_only=True))
    except LocalEntryNotFoundError:
        snapshot = None
    if snapshot is None or not all((snapshot / name).is_file() for name in MODEL_FILES):
        status("downloading")
        snapshot = Path(snapshot_download(**options))

    status("loading")
    import torch

    # Upstream uses top-level imports. Its search path and model settings stay in this process.
    sys.path.insert(0, str(snapshot))
    os.environ["DIALOGS_LOCAL_CKPT"] = str(snapshot)
    os.environ["TORCH_FORCE_WEIGHTS_ONLY_LOAD"] = "1"
    torch.set_num_threads(4)
    from tts import DialogsTTS

    return DialogsTTS()


def serve_dialogs(connection, cache: Path):
    with connection:
        try:
            model = load_dialogs(cache, lambda state: connection.send((None, state)))
        except Exception as exc:
            connection.send((False, f"Не удалось загрузить Dialogs-RU. {exc}"))
            return
        connection.send((True, None))
        while True:
            try:
                request = connection.recv()
            except EOFError:
                return
            try:
                result = render_speech(model, *request)
            except Exception as exc:
                connection.send((False, str(exc)))
            else:
                connection.send((True, result))
