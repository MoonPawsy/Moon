import json
import os
import unittest
import wave
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication

from moon.wake import CommandCapture, FRAME_BYTES, MODEL_NAME, WakeDetector, load_wake_model, parse_wake_phrase
from moon.worker import Worker


class WakeDetectorTests(unittest.TestCase):
    def test_phrase_accepts_russian_words_and_normalizes_spacing(self):
        self.assertEqual(parse_wake_phrase("  Добрый   вечер "), "Добрый вечер")
        for phrase in ("", "Moon", "Луна!", "один два три четыре пять шесть"):
            with self.subTest(phrase=phrase), self.assertRaises(ValueError):
                parse_wake_phrase(phrase)

    def test_requires_a_final_exact_phrase_with_confident_words(self):
        model = Mock()
        model.vosk_model_find_word.return_value = 10
        with patch("vosk.KaldiRecognizer") as recognizer:
            detector = WakeDetector(model, "Луна")
            recognizer.return_value.AcceptWaveform.return_value = False
            self.assertFalse(detector.feed(b"pcm"))
            recognizer.return_value.Result.assert_not_called()
            recognizer.return_value.AcceptWaveform.return_value = True
            for text, confidence, expected in (
                ("[unk]", 1, False), ("луна [unk]", 1, False),
                ("луна", 0.6, False), ("луна", 0.95, True),
            ):
                with self.subTest(text=text, confidence=confidence):
                    recognizer.return_value.Result.return_value = json.dumps({
                        "text": text, "result": [{"word": text, "conf": confidence}],
                    })
                    self.assertEqual(detector.feed(b"pcm"), expected)

    def test_unknown_word_is_reported_instead_of_using_empty_grammar(self):
        model = Mock()
        model.vosk_model_find_word.return_value = -1
        with patch("vosk.KaldiRecognizer") as recognizer:
            with self.assertRaisesRegex(ValueError, "луна"):
                WakeDetector(model, "Луна")
            recognizer.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows Vosk path handling")
    def test_unicode_model_directory_is_passed_as_the_child_working_directory(self):
        with TemporaryDirectory() as directory:
            cache = Path(directory) / "Кэш моделей"
            model = cache / MODEL_NAME
            model.mkdir(parents=True)
            with patch("moon.wake.open_wake_model") as open_model:
                self.assertEqual(load_wake_model(cache), model)
                open_model.assert_not_called()


class CommandCaptureTests(unittest.TestCase):
    def setUp(self):
        self.frame = bytes(FRAME_BYTES)
        self.capture = CommandCapture()

    def test_no_speech_times_out_with_no_audio(self):
        for _ in range(166):
            self.assertFalse(self.capture.feed(self.frame))
        self.assertTrue(self.capture.feed(self.frame))
        self.assertIsNone(self.capture.audio())

    def test_short_pause_does_not_stop_command_and_long_pause_emits_wav(self):
        self.capture.vad = Mock()
        self.capture.vad.is_speech.side_effect = (
            [False] * 5 + [True] * 3 + [False] * 18 + [True] * 3 + [False] * 30
        )
        for _ in range(58):
            self.assertFalse(self.capture.feed(self.frame))
        self.assertTrue(self.capture.feed(self.frame))
        with wave.open(self.capture.audio(), "rb") as audio:
            self.assertEqual((audio.getframerate(), audio.getnchannels()), (16000, 1))
            self.assertEqual(audio.getnframes(), 59 * 480)

    def test_continuous_speech_is_limited_to_thirty_seconds(self):
        self.capture.vad = Mock()
        self.capture.vad.is_speech.return_value = True
        for _ in range(999):
            self.assertFalse(self.capture.feed(self.frame))
        self.assertTrue(self.capture.feed(self.frame))


class WakeMicrophoneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_disabled_listening_does_not_load_model_or_open_microphone(self):
        worker = Worker(Path("."))
        with patch("moon.listener.load_wake_model") as load, patch("moon.listener.WakeInput") as microphone:
            worker.wake.configure(False, True, "Луна", "", 1)
            self.assertIsNone(worker.wake.loading)
            load.assert_not_called()
            microphone.assert_not_called()

    def test_disabling_during_model_load_prevents_opening_microphone(self):
        worker = Worker(Path("."))
        with patch.object(worker.wake, "_begin_loading") as begin, \
             patch("moon.listener.WakeInput") as microphone:
            worker.wake.configure(True, True, "Луна", "", 1)
            begin.assert_called_once()
            worker.wake.loading = Future()
            worker.wake.configure(False, True, "Луна", "", 2)
            worker.wake.loading.set_result(Mock())
            self.app.processEvents()
            self.assertFalse(worker.wake.timer.isActive())
            microphone.assert_not_called()

    def test_manual_recording_closes_listener_then_allows_it_to_resume(self):
        worker = Worker(Path("."))
        worker.wake.model = Mock()
        with patch("moon.listener.WakeDetector"), patch("moon.listener.WakeInput") as microphone, \
             patch("moon.worker.Recorder") as recorder:
            worker.wake.configure(True, True, "Луна", "", 1)
            listening_stream = microphone.return_value

            def open_manual(*args):
                listening_stream.close.assert_called_once_with()
                return manual_stream

            manual_stream = Mock()
            manual_stream.finish.return_value = None
            recorder.side_effect = open_manual
            worker.start("")
            self.assertIs(worker.recorder, manual_stream)
            self.assertIsNone(worker.wake.input)
            worker.finish("small")
            worker.wake.configure(True, True, "Луна", "", 1)
            self.assertEqual(microphone.call_count, 2)
            worker.wake.configure(False, True, "Луна", "", 2)
            self.assertIsNone(worker.wake.input)
            self.assertEqual(listening_stream.close.call_count, 2)

    def test_shutdown_closes_listening_stream(self):
        worker = Worker(Path("."))
        worker.wake.model = Mock()
        with patch("moon.listener.WakeDetector"), patch("moon.listener.WakeInput") as microphone:
            worker.wake.configure(True, True, "Луна", "", 1)
            worker.shutdown()
            self.assertIsNone(worker.wake.input)
            microphone.return_value.close.assert_called_once_with()
