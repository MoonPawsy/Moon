import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QObject

from moon.audio import WASAPI, OutputDevice, duplex_format, playback_outputs
from moon.echo import PlaybackReference
from moon.listener import WakeListener
from moon.speech_worker import SpeechWorker
from moon.tts import PlaybackUnavailable


def device(name, host, *, input_channels=0, output_channels=2):
    return {"name": name, "hostapi": host, "default_samplerate": 48000,
            "max_input_channels": input_channels, "max_output_channels": output_channels}


class PlaybackDeviceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_rechecks_live_default_endpoint_with_duplicate_names(self):
        hosts = [{"name": "MME", "devices": [0, 5], "default_output_device": 5},
                 {"name": WASAPI, "devices": [1, 2, 3], "default_output_device": 1},
                 {"name": "Windows DirectSound", "devices": [4, 6], "default_output_device": 4}]
        devices = [device("Sound Mapper - Output", 0), device("Speakers", 1), device("Speakers", 1),
                   device("Headset", 1), device("Primary Sound Driver", 2), device("Speakers", 0), device("Headset", 2)]
        with patch("moon.audio.sys.platform", "win32"), \
             patch("sounddevice.query_hostapis", return_value=hosts), patch("sounddevice.query_devices", return_value=devices), \
             patch("moon.audio.wasapi_endpoint_id", side_effect=lambda index: {1: "a", 2: "b", 3: "c"}[index]), \
             patch("moon.audio.system_audio_device", side_effect=[("b", "Speakers"), ("c", "Headset")]) as windows:
            self.assertEqual([output.index for output in playback_outputs()], [2, 4, 0])
            self.assertEqual([output.index for output in playback_outputs()], [3, 6, 0])
            self.assertEqual(windows.call_count, 2)

    def test_moves_the_selected_microphone_to_the_same_wasapi_endpoint(self):
        name = "Microphone (Device)"
        devices = [device(name, 0, input_channels=1, output_channels=0),
                   device("Headphones", 1), device(name, 1, input_channels=1, output_channels=0)]
        output = OutputDevice(1, WASAPI, "Headphones", 48000, 2)
        with patch("moon.audio._input_index", return_value=0), patch("sounddevice.query_devices", return_value=devices), \
             patch("sounddevice.query_hostapis", side_effect=[{"name": WASAPI, "devices": [1, 2]},
                                                              {"name": "MME", "devices": [0]}]), \
             patch("sounddevice.check_input_settings"), patch("sounddevice.check_output_settings"), \
             patch("sounddevice.WasapiSettings") as shared:
            route = duplex_format("selected", output)
            self.assertEqual(route.device, (2, 1))
            self.assertEqual(shared.call_count, 2)
            shared.assert_called_with(exclusive=False, auto_convert=True)

    def test_refreshes_portaudio_only_after_releasing_microphone(self):
        parent = QObject()
        listener = WakeListener(Path("."), parent, PlaybackReference())
        old_input = Mock()
        listener.input = old_input
        output = OutputDevice(4, WASAPI, "New device", 48000, 2)
        result = Future()

        def refresh():
            old_input.close.assert_called_once_with()

        with patch("moon.listener.sys.platform", "win32"), \
             patch("moon.listener.playback_outputs", side_effect=[(), (output,)]), \
             patch("moon.listener.refresh_portaudio", side_effect=refresh) as refresh_devices, \
             patch.object(listener, "_open_microphone") as restore:
            listener.playback_devices(result)
        refresh_devices.assert_called_once_with()
        restore.assert_called_once_with()
        self.assertEqual(result.result(), (output,))

    def test_fallback_resumes_after_the_samples_already_played(self):
        worker = SpeechWorker(Path("."), PlaybackReference())
        first = OutputDevice(4, WASAPI, "Headphones", 48000, 2)
        second = OutputDevice(9, "Windows DirectSound", "Headphones", 48000, 2)
        worker.playback_devices.connect(lambda result: result.set_result((first, second)))
        worker.playback_route.connect(lambda _attempt, result, _device, _duplex: result.set_result(None))
        pcm = b"\0\0\x01\x00\x02\x00"
        with patch("moon.speech_worker.play_speech", side_effect=[PlaybackUnavailable("stalled", 4), None]) as play, \
             self.assertLogs("moon.interrupt", level="WARNING"):
            worker._play(pcm, lambda: False)
        self.assertEqual([call.kwargs["device"] for call in play.call_args_list], [first, second])
        self.assertEqual([call.args[0] for call in play.call_args_list], [pcm, pcm[4:]])
