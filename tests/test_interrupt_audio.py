import json
import unittest
from concurrent.futures import Future
from pathlib import Path
from threading import Event
from time import monotonic
from unittest.mock import Mock, patch

import numpy as np
import sounddevice as sd
from PySide6.QtCore import QCoreApplication, QObject

from moon.audio import WASAPI, DuplexFormat, OutputDevice, PlaybackAttempt
from moon.echo import PlaybackReference
from moon.listener import WakeListener
from moon.tts import PlaybackUnavailable, play_speech
from moon.wake import SAMPLE_RATE, WakeDetector


class InterruptAudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_delayed_playback_is_suppressed_but_near_end_speech_remains(self):
        rng = np.random.default_rng(13)
        playback = rng.integers(-10000, 10000, SAMPLE_RATE * 2, dtype=np.int16)
        voice = rng.integers(-2200, 2200, 1440, dtype=np.int16)
        reference = PlaybackReference()
        reference.start(reference.prepare(playback.tobytes(), SAMPLE_RATE), 5.0)
        delay_samples = 1850
        start = 9800
        time = 5.0 + (start + delay_samples) / SAMPLE_RATE
        echo = (playback[start:start + voice.size].astype(np.float32) * 0.5).astype("<i2")
        quiet = reference.suppress(echo.tobytes(), time)
        self.assertLess(np.abs(np.frombuffer(quiet, dtype="<i2")).max(), 5)
        mixture = echo + voice
        filtered = np.frombuffer(reference.suppress(mixture.tobytes(), time), dtype="<i2")
        self.assertGreater(np.corrcoef(filtered, voice)[0, 1], 0.98)

    def test_muted_playback_keeps_quiet_microphone_speech_for_vosk(self):
        parent = QObject()
        rng = np.random.default_rng(21)
        playback = rng.integers(-16000, 16000, SAMPLE_RATE * 2, dtype=np.int16)
        quiet_speech = rng.integers(-85, 85, 1440, dtype=np.int16).astype("<i2").tobytes()
        reference = PlaybackReference()
        captured_at = monotonic()
        reference.start(reference.prepare(playback.tobytes(), SAMPLE_RATE), captured_at - 0.5)
        listener = WakeListener(Path("."), parent, reference)
        listener.model = Mock()
        stream = Mock(rate=48000, channels=1, captured_at=captured_at,
                      interrupted=Event(), overflow=Event())
        stream.read.return_value = quiet_speech
        interrupts = []
        listener.interrupted.connect(interrupts.append)

        def recognize(pcm):
            self.assertEqual(pcm, quiet_speech)
            return True

        with patch("moon.listener.WakeInput", return_value=stream), \
             patch("moon.listener.WakeDetector") as detector, \
             self.assertLogs("moon.interrupt", "INFO") as diagnostic:
            detector.return_value.feed.side_effect = recognize
            detector.return_value.decision = ("final", "accepted", 0.99, 0.80)
            listener.configure(False, False, "Лукас", "", 1, False, "Замолчи")
            listener._process_audio()

        stream.close.assert_called_once()
        self.assertEqual(interrupts, [1])
        self.assertIn("samples=1440", "\n".join(diagnostic.output))
        self.assertIn("playback_reference=True filtered=False", "\n".join(diagnostic.output))
        self.assertIn("reason=accepted", "\n".join(diagnostic.output))

    def test_quiet_echo_can_still_be_removed_when_it_matches_playback(self):
        rng = np.random.default_rng(22)
        playback = rng.integers(-10000, 10000, SAMPLE_RATE * 2, dtype=np.int16)
        reference = PlaybackReference()
        reference.start(reference.prepare(playback.tobytes(), SAMPLE_RATE), 5.0)
        echo = (playback[4000:5440].astype(np.float32) * 0.01).astype("<i2")
        pcm = reference.suppress(echo.tobytes(), 5 + (4000 + 1850) / SAMPLE_RATE)
        self.assertLess(np.abs(np.frombuffer(pcm, dtype="<i2")).max(), 3)

    def test_early_detection_requires_stable_confident_exact_partial(self):
        model = Mock()
        model.vosk_model_find_word.return_value = 1
        with patch("vosk.KaldiRecognizer") as recognizer:
            vosk = recognizer.return_value
            vosk.AcceptWaveform.return_value = False
            detector = WakeDetector(model, "Замолчи", early=True)
            def partial(text, confidence):
                return json.dumps({"partial": text, "partial_result": [{"conf": confidence}]})
            vosk.PartialResult.side_effect = [
                partial("замолчи", 0.7), partial("[unk] замолчи", 0.98),
                partial("замолчи", 0.98), partial("замолчи", 0.98),
            ]
            for expected, reason in (
                (False, "low_confidence"), (False, "different_phrase"),
                (False, "waiting_for_stable_partial"), (True, "accepted"),
            ):
                self.assertIs(detector.feed(b"audio"), expected)
                self.assertEqual(detector.decision[1], reason)

    def test_final_diagnostic_distinguishes_missing_word_confidence(self):
        model = Mock()
        model.vosk_model_find_word.return_value = 1
        with patch("vosk.KaldiRecognizer") as recognizer:
            detector = WakeDetector(model, "Замолчи", early=True)
            recognizer.return_value.AcceptWaveform.return_value = True
            recognizer.return_value.Result.return_value = json.dumps({"text": "замолчи"})
            self.assertFalse(detector.feed(b"audio"))
            self.assertEqual(detector.decision, ("final", "missing_word_confidence", None, 0.80))

    def test_playback_aborts_output_stream_when_stop_is_requested(self):
        cancelled = Event()
        reference = PlaybackReference()
        device = OutputDevice(7, WASAPI, "Speakers", 22050, 2)
        with patch("sounddevice.check_output_settings"), patch("sounddevice.RawOutputStream") as output, \
             patch("sounddevice.WasapiSettings") as settings:
            stream = output.return_value

            def start():
                cancelled.set()

            stream.start.side_effect = start
            play_speech(bytes(44100), cancelled.is_set, reference, device=device)
            self.assertEqual(output.call_args.kwargs["device"], device.index)
            settings.assert_called_once_with(exclusive=False, auto_convert=True)
            stream.abort.assert_called_once_with()
            stream.close.assert_called_once_with()

    def test_duplex_start_failure_closes_stream_before_restoring_microphone(self):
        parent = QObject()
        listener = WakeListener(Path("."), parent, PlaybackReference())
        audio_format = DuplexFormat((0, 1), 16000, (1, 1))
        output = OutputDevice(1, "MME", "Speakers", 16000, 1)
        attempt = PlaybackAttempt()
        attempt_route, restore_route = Future(), Future()
        first, restored = Mock(), Mock()
        with patch("moon.listener.open_input", side_effect=[(first, 16000, 1), (restored, 16000, 1)]), \
             patch("moon.listener.duplex_format", return_value=audio_format), patch("moon.listener.WakeDetector"), \
             patch("sounddevice.RawStream") as native:
            listener.model = Mock()
            listener.configure(False, False, "Лукас", "mic", 7, stop_phrase="Замолчи")
            try:
                listener.prepare_playback(attempt, attempt_route, output, True)
                native.return_value.start.side_effect = sd.PortAudioError("driver rejected duplex")
                with self.assertRaises(PlaybackUnavailable):
                    play_speech(bytes(44100), lambda: False, listener.playback,
                                device=output, attempt=attempt, duplex=attempt_route.result())
                first.close.assert_called_once_with(ignore_errors=False)
                native.return_value.close.assert_called_once_with()
                listener.prepare_playback(attempt, restore_route, output, False)
                self.assertIsNone(restore_route.result())
                restored.start.assert_called_once_with()
                self.assertIs(listener.input.stream, restored)
            finally:
                listener.stop()

    def test_missing_frames_reports_native_and_playback_timestamps(self):
        parent = QObject()
        listener = WakeListener(Path("."), parent, PlaybackReference())
        attempt, result = PlaybackAttempt(), Future()
        audio_format = DuplexFormat((0, 1), 16000, (1, 1))
        output = OutputDevice(1, "MME", "Speakers", 16000, 1)
        with patch("moon.listener.open_input", return_value=(Mock(), 16000, 1)), \
             patch("moon.listener.duplex_format", return_value=audio_format), patch("moon.listener.WakeDetector"), \
             patch("moon.listener.monotonic", return_value=20.0):
            listener.model = Mock()
            listener.configure(False, False, "Лукас", "mic", 7, stop_phrase="Замолчи")
            listener.prepare_playback(attempt, result, output, True)
            attempt.mode = "duplex"
            attempt.first_output_at = 16.0
            listener.last_data = 16.2
            listener.input.last_callback = (16.1, 320)
            with self.assertLogs("moon.interrupt", level="WARNING") as diagnostics:
                listener._poll()
            entry = diagnostics.output[0]
            self.assertIn(f"microphone_no_frames session=7 playback={attempt.id} mode=duplex", entry)
            self.assertIn("first_output_at=16.0 last_frame_at=16.1 callback_gap_s=3.900", entry)
            self.assertIn("delivery_gap_s=3.800 frames=320", entry)
