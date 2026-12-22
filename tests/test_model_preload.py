import json
import sys
import unittest
from base64 import b64encode
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from huggingface_hub.errors import LocalEntryNotFoundError

from moon.recognition import Recognizer, download_whisper, load_whisper
from moon.tts import SpeechSynthesizer
from moon.wake import FRAME_BYTES, serve_wake


class ModelPreloadTests(unittest.TestCase):
    def test_whisper_reuses_loading_future_and_both_loaded_models(self):
        release = Event()
        started = Event()
        models = {name: object() for name in ("small", "medium")}

        def load(_cache, name, _status, _interrupted):
            started.set()
            if not release.wait(2):
                raise TimeoutError
            return models[name]

        recognizer = Recognizer(Path("."))
        status = Mock()
        with patch("moon.recognition.load_whisper", side_effect=load) as loader:
            warming = recognizer.preload("small", status)
            try:
                self.assertTrue(started.wait(1))
                self.assertIs(recognizer.preload("small", status), warming)
                self.assertFalse(warming.done())
            finally:
                release.set()
            self.assertIs(warming.result(2), models["small"])
            self.assertIs(recognizer.preload("medium", status).result(2), models["medium"])
            self.assertIs(recognizer.preload("small", status).result(2), models["small"])
            self.assertEqual(loader.call_count, 2)

    def test_whisper_prefers_complete_snapshot_and_reports_cache_miss(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for filename in ("model.bin", "config.json", "tokenizer.json"):
                (root / filename).touch()
            download, model = Mock(return_value=str(root)), Mock()
            package = Mock(WhisperModel=model)
            with patch.dict(sys.modules, {"faster_whisper": package, "faster_whisper.utils": Mock(download_model=download)}):
                statuses = []
                load_whisper(root, "small", statuses.append, lambda: False)
                self.assertEqual(statuses, ["loading"])
                download.assert_called_once_with("small", cache_dir=str(root), local_files_only=True)
                model.assert_called_once_with(str(root), device="cpu", compute_type="int8", cpu_threads=4)

                download.reset_mock(side_effect=True)
                download.side_effect = LocalEntryNotFoundError("missing")
                interrupted = lambda: False
                with patch("moon.recognition.download_whisper", return_value=str(root)) as fetch:
                    load_whisper(root, "medium", statuses.append, interrupted)
                fetch.assert_called_once_with(root, "medium", interrupted)
                self.assertEqual(statuses[-2:], ["downloading", "loading"])
                download.assert_called_once_with("medium", cache_dir=str(root), local_files_only=True)

    def test_cancelling_wait_for_dialogs_does_not_restart_preloading(self):
        speech = SpeechSynthesizer(Path("."))
        speech.process = Mock()
        speech.process.is_alive.return_value = True
        speech.connection = Mock()
        speech.load_deadline = float("inf")
        speech.status = Mock()
        with self.assertRaises(InterruptedError):
            speech.load(lambda: True)
        process = speech.process
        self.assertIsNotNone(process)
        process.terminate.assert_not_called()
        speech.connection.recv.side_effect = [(None, "downloading"), (None, "loading"), (True, None)]
        self.assertTrue(speech.poll_loading())
        self.assertIs(speech.model, process)
        self.assertEqual([call.args[0] for call in speech.status.call_args_list], ["downloading", "loading", "ready"])

    def test_whisper_download_process_is_terminated_if_moon_closes(self):
        context, read, write = Mock(), Mock(), Mock()
        context.Pipe.return_value = (read, write)
        process = context.Process.return_value
        process.pid = 123
        process.is_alive.side_effect = [True, False]
        with patch("moon.recognition.multiprocessing.get_context", return_value=context):
            with self.assertRaises(InterruptedError):
                download_whisper(Path("."), "small", lambda: True)
        process.terminate.assert_called_once_with()
        process.close.assert_called_once_with()
        read.close.assert_called_once_with()

    def test_vosk_child_reuses_model_with_new_grammar_and_rejects_stale_audio(self):
        frame = bytes(FRAME_BYTES * 3)
        encoded = b64encode(frame).decode("ascii")
        messages = [
            {"session": 1, "phrase": "Лукас", "early": False},
            {"session": 1, "pcm": encoded},
            {"session": 2, "phrase": "Замолчи", "early": True},
            {"session": 1, "pcm": encoded},
            {"session": 2, "pcm": encoded},
        ]
        child_input = BytesIO("".join(json.dumps(message) + "\n" for message in messages).encode("ascii"))
        child_output = StringIO()
        wake, stop = Mock(decision=None), Mock(decision=None)
        wake.feed.return_value = False
        stop.feed.return_value = True
        with patch("sys.stdin", Mock(buffer=child_input)), redirect_stdout(child_output), \
             patch("moon.wake.open_wake_model") as model, patch("moon.wake.WakeDetector", side_effect=[wake, stop]) as detector:
            serve_wake()
        model.assert_called_once()
        self.assertEqual(detector.call_count, 2)
        wake.feed.assert_called_once_with(frame)
        stop.feed.assert_called_once_with(frame)
        self.assertIn('{"session": 2, "activated": true}', child_output.getvalue())
