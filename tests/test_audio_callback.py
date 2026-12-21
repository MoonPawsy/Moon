import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication

from moon.audio import Recorder
from moon.worker import Worker


class FinishedCallbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_callback_returns_none_and_interruption_is_queued(self):
        worker = Worker(Path("."))
        failures = []
        worker.speech_failed.connect(failures.append)
        device = {"default_samplerate": 16000, "max_input_channels": 1}

        with patch("moon.audio.input_devices", return_value=[{"id": "mic", "index": 0}]), \
             patch("sounddevice.query_devices", return_value=device), \
             patch("sounddevice.check_input_settings"), \
             patch("sounddevice.RawInputStream") as stream:
            worker.start("mic")
            callback = stream.call_args.kwargs["finished_callback"]
            self.assertIsNone(callback())
            self.assertIsNotNone(worker.recorder)
            self.assertEqual(failures, [])
            self.app.processEvents()
            self.assertIsNone(worker.recorder)
            self.assertEqual(len(failures), 1)

    def test_callback_discards_handler_return_value(self):
        device = {"default_samplerate": 16000, "max_input_channels": 1}
        interrupted = Mock(return_value=True)
        with patch("moon.audio.input_devices", return_value=[{"id": "mic", "index": 0}]), \
             patch("sounddevice.query_devices", return_value=device), \
             patch("sounddevice.check_input_settings"), \
             patch("sounddevice.RawInputStream") as stream:
            Recorder("mic", interrupted)
            callback = stream.call_args.kwargs["finished_callback"]
            self.assertIsNone(callback())
            interrupted.assert_called_once_with()
