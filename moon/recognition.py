import multiprocessing
from concurrent.futures import Future
from pathlib import Path
from threading import Event, Lock, Thread


MODELS = {"small": "Small", "medium": "Medium"}


class Recognizer:
    def __init__(self, cache: Path):
        self.cache = cache
        self.models = {}
        self.load_lock = Lock()
        self.closing = Event()

    def preload(self, name, status):
        future = self.models.get(name)
        if future is not None and (not future.done() or future.exception() is None):
            if future.done():
                status("ready")
            return future
        future = self.models[name] = Future()

        def load():
            try:
                with self.load_lock:
                    model = load_whisper(self.cache, name, status, self.closing.is_set)
            except Exception as exc:
                status("error")
                future.set_exception(exc)
            else:
                status("ready")
                future.set_result(model)

        status("checking")
        Thread(target=load, name=f"Moon Whisper {name}", daemon=True).start()
        return future

    def close(self):
        self.closing.set()
        self.models.clear()

    @staticmethod
    def transcribe(model, audio) -> str:
        segments, _ = model.transcribe(
            audio, language="ru", task="transcribe", beam_size=5,
            vad_filter=True, vad_parameters={"min_speech_duration_ms": 200},
            condition_on_previous_text=False,
        )
        return " ".join(segment.text.strip() for segment in segments if segment.text.strip())


def load_whisper(cache: Path, name: str, status, interrupted):
    if interrupted():
        raise InterruptedError
    from faster_whisper import WhisperModel
    from faster_whisper.utils import download_model
    from huggingface_hub.errors import LocalEntryNotFoundError

    cache.mkdir(parents=True, exist_ok=True)
    try:
        snapshot = Path(download_model(name, cache_dir=str(cache), local_files_only=True))
    except LocalEntryNotFoundError:
        snapshot = None
    if snapshot is None or not all((snapshot / file).is_file() for file in (
        "model.bin", "config.json", "tokenizer.json",
    )):
        status("downloading")
        snapshot = Path(download_whisper(cache, name, interrupted))
    if interrupted():
        raise InterruptedError
    status("loading")
    return WhisperModel(str(snapshot), device="cpu", compute_type="int8", cpu_threads=4)


def _serve_download(sender, cache, name):
    from faster_whisper.utils import download_model

    with sender:
        try:
            path = download_model(name, cache_dir=str(cache))
        except Exception as exc:
            sender.send((False, str(exc)))
        else:
            sender.send((True, path))


def download_whisper(cache, name, interrupted):
    # Hugging Face runs downloads in its own thread pool. Keep that pool out of Moon's shutdown path.
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=_serve_download, args=(sender, cache, name),
                              name=f"Moon Whisper download {name}", daemon=True)
    try:
        process.start()
        sender.close()
        while not interrupted():
            if receiver.poll(0.05):
                try:
                    success, result = receiver.recv()
                except EOFError as exc:
                    raise OSError("Процесс скачивания Faster Whisper завершился.") from exc
                if not success:
                    raise RuntimeError(result)
                return result
        raise InterruptedError
    finally:
        receiver.close()
        sender.close()
        if process.pid is not None:
            process.join(0.15)
            if process.is_alive():
                process.terminate()
                process.join(1)
            if not process.is_alive():
                process.close()
