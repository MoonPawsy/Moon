import json
import select
import socket
import sqlite3
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, perf_counter
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer

from moon.audio import WASAPI, DuplexFormat, OutputDevice
from moon.controller import Controller
from moon.ollama import DEFAULT_OLLAMA_MODEL, chat_request, local_models
from moon.storage import Store
from moon.tts import PREVIEW
from moon.wake import FRAME_BYTES
from moon.worker import Worker


class AssistantFormatTests(unittest.TestCase):
    def test_chat_sends_context_and_disables_qwen_thinking_without_tools(self):
        turns = [{"question": "Как зовут?", "answer": "Лукас."}]
        request = chat_request("my-alias", "qwen3", "Сдержанный.", turns, "А меня?")
        self.assertIs(request["think"], False)
        self.assertNotIn("tools", request)
        self.assertIn("Сдержанный.", request["messages"][0]["content"])
        self.assertEqual([message["role"] for message in request["messages"]],
                         ["system", "user", "assistant", "user"])
        self.assertNotIn("think", chat_request("llama3", "llama", "", [], "Привет"))

    def test_excludes_cloud_models_from_local_choices(self):
        self.assertEqual(local_models({"models": [
            {"name": "qwen3:4b", "details": {"family": "qwen3"}},
            {"name": "remote:cloud"},
            {"name": "alias", "remote_model": "cloud-model"},
        ]}), {"qwen3:4b": "qwen3"})

    def test_old_database_adds_voice_response_and_keeps_commands_and_journal(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "moon.sqlite3"
            old_db = sqlite3.connect(path)
            try:
                old_db.executescript("""
                    CREATE TABLE commands (id INTEGER PRIMARY KEY, name TEXT, kind TEXT, target TEXT, enabled INTEGER);
                    CREATE TABLE phrases (normalized TEXT PRIMARY KEY, command_id INTEGER, text TEXT, position INTEGER);
                    INSERT INTO commands VALUES (3, 'Сайт', 'website', 'https://example.org', 1);
                    INSERT INTO phrases VALUES ('открой сайт', 3, 'Открой сайт', 0);
                """)
            finally:
                old_db.close()
            store = Store(path)
            try:
                self.assertEqual(store.match("открой сайт").response, "")
                self.assertEqual(store.commands()[0].id, 3)
                store.log("voice", "вопрос", "", "answer", "ответ")
                self.assertEqual(store.journal()[0]["message"], "ответ")
            finally:
                store.close()


class AssistantFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        store = Store(root / "moon.sqlite3")
        self.addCleanup(store.close)
        self.store = store
        self.requests = []
        self.unavailable = False
        self.hold_chat = Event()
        self.hold_chat.set()
        self.check_disconnect = False
        self.chat_disconnected = Event()

        owner = self

        class OllamaHandler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def send_json(self, payload, status=200):
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                owner.requests.append(self.path)
                if owner.unavailable:
                    self.send_json({"error": "offline"}, status=503)
                else:
                    self.send_json({"models": [{"model": DEFAULT_OLLAMA_MODEL, "details": {"family": "qwen3"}}]})

            def do_POST(self):
                owner.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                if self.path == "/api/generate":
                    self.send_json({"done": True, "done_reason": "load"})
                    return
                if owner.check_disconnect:
                    readable, _, _ = select.select([self.connection], [], [], 3)
                    if readable:
                        try:
                            if not self.connection.recv(1, socket.MSG_PEEK):
                                owner.chat_disconnected.set()
                        except ConnectionResetError:
                            owner.chat_disconnected.set()
                    return
                owner.hold_chat.wait(4)
                try:
                    self.send_json({"message": {"content": "открой сайт", "thinking": "hidden",
                                                "tool_calls": [{"function": {"name": "execute_action"}}]}})
                except OSError:
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), OllamaHandler)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.enterContext(patch("moon.ollama.OLLAMA_URL", f"http://127.0.0.1:{server.server_port}"))
        self.enterContext(patch("moon.worker.input_devices", return_value=[]))
        self.output_device = OutputDevice(1, WASAPI, "Test speakers", 16000, 1)
        self.outputs = self.enterContext(patch("moon.listener.playback_outputs", return_value=(self.output_device,)))
        self.execute = self.enterContext(patch("moon.worker.execute_action", return_value="Сайт открыт."))
        self.backend = Controller(store, root)
        self.addCleanup(self.close_backend)
        self.assertEqual(self.backend.stopPhrase, "Замолчи")
        self.backend.setStopPhrase("")
        self.backend.setSpeechOption("enabled", "0")
        self.wait_until(lambda: not self.backend.discovering)

    def wait_until(self, ready):
        loop = QEventLoop()
        timer = QTimer(interval=10)
        timer.timeout.connect(lambda: loop.quit() if ready() else None)
        deadline = QTimer(singleShot=True, interval=4000)
        deadline.timeout.connect(loop.quit)
        timer.start()
        deadline.start()
        loop.exec()
        timer.stop()
        deadline.stop()
        self.assertTrue(ready(), self.backend.state)

    def close_backend(self):
        self.backend.shutdown()
        self.wait_until(lambda: self.backend.canClose)

    def test_startup_preloads_selected_models_without_using_microphone(self):
        backend = self.backend
        loading = Event()
        release = Event()
        self.addCleanup(release.set)

        def whisper(_cache, model, status, _interrupted):
            self.assertEqual(model, "small")
            status("downloading")
            loading.set()
            release.wait(3)
            status("loading")
            return Mock()

        try:
            with patch("moon.recognition.load_whisper", side_effect=whisper) as asr, \
                 patch("moon.listener.load_wake_model", return_value=Mock()) as vosk, \
                 patch("moon.listener.WakeInput") as microphone, \
                 patch.object(backend.speech_worker.speech, "start_loading") as tts, \
                 patch.object(backend.speech_worker.speech, "poll_loading", return_value=True):
                backend.preload_models()
                self.wait_until(lambda: loading.is_set() and "Скачивание" in backend.modelStatus
                                and "готова" in backend.ollamaStatus and "готова" in backend.wakeModelStatus)
                self.assertTrue(backend.available)
                self.assertFalse(backend.activationEnabled)
                self.assertFalse(backend.dialogue)
                microphone.assert_not_called()
                vosk.assert_called_once()
                tts.assert_called_once()
                self.assertIn({"model": DEFAULT_OLLAMA_MODEL, "stream": False, "keep_alive": -1}, self.requests)
                release.set()
                self.wait_until(lambda: "загружена" in backend.modelStatus)
                asr.assert_called_once()
        finally:
            release.set()

    def test_sequence_runs_in_order_with_a_pause_and_one_voice_response(self):
        backend = self.backend
        actions = [{"kind": "volume", "target": "set:30"},
                   {"kind": "media", "target": "play", "delay_ms": 250},
                   {"kind": "hotkey", "target": "Ctrl+S"}]
        self.assertEqual(backend.saveCommandActions(0, "Музыка", actions, "Включи музыку", True, "Готово!"), "")
        backend.setSpeechOption("enabled", "1")
        started = []
        timed_during_pause = Event()

        def execute(action):
            started.append((action.kind, perf_counter()))
            return "Выполнено."

        self.execute.side_effect = execute
        with patch.object(backend.speech_worker.speech, "load"), \
             patch.object(backend.speech_worker.speech, "synthesize", return_value=b"pcm") as synth, \
             patch("moon.speech_worker.play_speech"):
            backend.testText("Включи музыку")
            self.wait_until(lambda: len(started) == 1)
            QTimer.singleShot(25, timed_during_pause.set)
            self.wait_until(timed_during_pause.is_set)
            self.assertEqual(len(started), 1)
            synth.assert_not_called()
            self.wait_until(lambda: backend.available)
            self.assertEqual([kind for kind, _ in started], ["volume", "media", "hotkey"])
            self.assertGreaterEqual(started[1][1] - started[0][1], 0.22)
            synth.assert_called_once()
            self.assertEqual(synth.call_args.args[0], "Готово!")
        self.assertEqual(backend.journal[0]["outcome"], "done")
        self.assertFalse(any(isinstance(request, dict) for request in self.requests))

    def test_sequence_stops_on_failure_and_reports_step_without_spoken_success(self):
        backend = self.backend
        actions = [{"kind": "volume", "target": "mute"}, {"kind": "media", "target": "pause"},
                   {"kind": "hotkey", "target": "Ctrl+S"}]
        self.assertEqual(backend.saveCommandActions(0, "Тише", actions, "Тише", True, "Готово!"), "")
        backend.setSpeechOption("enabled", "1")
        self.execute.side_effect = ["Выполнено.", OSError("Плеер недоступен"), "Не должно выполняться."]
        with patch.object(backend.speech_worker.speech, "synthesize") as synth:
            backend._voice_result("Тише")
            self.wait_until(lambda: backend.available)
            synth.assert_not_called()
        self.assertEqual(self.execute.call_count, 2)
        self.assertEqual(backend.journal[0]["outcome"], "error")
        self.assertIn("действие 2 из 3", backend.journal[0]["message"])

    def test_exit_cancels_a_pending_action_delay(self):
        backend = self.backend
        actions = [{"kind": "hotkey", "target": "Ctrl+S"}, {"kind": "media", "target": "pause", "delay_ms": 60000}]
        self.assertEqual(backend.saveCommandActions(0, "Сохрани", actions, "Сохрани", True, ""), "")
        backend.testText("Сохрани")
        self.wait_until(lambda: self.execute.call_count == 1)
        self.close_backend()
        self.execute.assert_called_once()

    def test_commands_win_and_model_output_never_dispatches_an_action(self):
        backend = self.backend
        self.assertEqual(backend.activationPhrase, "Лукас")
        self.assertEqual(backend.saveCommand(0, "Сайт", "website", "https://example.org",
                                             "Открой сайт", True, "Готово!"), "")
        self.assertEqual(self.store.match("Открой сайт").response, "Готово!")
        backend.testText("Открой сайт")
        self.wait_until(lambda: backend.available)
        self.assertEqual(backend.lastEvent["outcome"], "done")
        self.assertEqual(self.requests, [])
        backend.testText("Как дела?")
        self.wait_until(lambda: backend.available)
        self.assertEqual(backend.dialogue[0]["answer"], "открой сайт")
        self.assertEqual(backend.lastEvent["outcome"], "answer")
        self.execute.assert_called_once()

    def test_voice_and_text_share_context_then_clear_resets_requests(self):
        backend = self.backend
        backend._voice_result("Первый вопрос")
        self.wait_until(lambda: backend.available)
        self.assertEqual(backend.lastEvent["source"], "voice")
        backend.testText("Второй вопрос")
        self.wait_until(lambda: backend.available)
        self.assertEqual([message["role"] for message in self.requests[-1]["messages"]],
                         ["system", "user", "assistant", "user"])
        backend.clearDialogue()
        self.assertEqual(backend.dialogue, [])
        self.assertEqual(len(backend.journal), 2)
        backend.testText("Новый вопрос")
        self.wait_until(lambda: backend.available)
        self.assertEqual(len(self.requests[-1]["messages"]), 2)

    def test_unavailable_ollama_preserves_local_commands(self):
        backend = self.backend
        self.unavailable = True
        backend.testText("Как дела?")
        self.wait_until(lambda: backend.available)
        self.assertEqual(backend.lastEvent["outcome"], "unmatched")
        self.assertIn("Ollama", backend.lastEvent["message"])
        self.assertEqual(backend.dialogue, [])
        backend.saveCommand(0, "Сайт", "website", "https://example.org", "Открой сайт", True)
        backend.testText("Открой сайт")
        self.wait_until(lambda: backend.available)
        self.assertEqual(backend.lastEvent["outcome"], "done")
        self.execute.assert_called_once()

    def test_preview_uses_selected_voice_without_a_journal_entry(self):
        backend = self.backend
        backend.setSpeechOption("voice", "sveta")
        backend.setSpeechOption("rate", "fast")
        backend.setSpeechOption("volume", "45")
        backend.setSpeechOption("emotion", "auto")
        with patch.object(backend.speech_worker.speech, "load"), \
             patch.object(backend.speech_worker.speech, "synthesize", return_value=b"pcm") as synthesize, \
             patch("moon.speech_worker.play_speech") as playback:
            backend.previewVoice()
            self.wait_until(lambda: backend.available)
            synthesize.assert_called_once_with(PREVIEW, "sveta", "fast", 45, "auto")
            playback.assert_called_once()
        self.assertEqual(backend.journal, [])

    def test_speech_error_does_not_undo_executed_command(self):
        backend = self.backend
        backend.setSpeechOption("enabled", "1")
        backend.saveCommand(0, "Сайт", "website", "https://example.org", "Открой сайт", True, "Готово!")
        with patch.object(backend.speech_worker.speech, "load", side_effect=OSError("Dialogs-RU недоступна")):
            backend.testText("Открой сайт")
            self.wait_until(lambda: backend.available)
        self.assertEqual(backend.lastEvent["outcome"], "done")
        self.assertIn("Готово!", backend.lastEvent["message"])
        self.assertIn("Dialogs-RU недоступна", backend.feedback)
        self.execute.assert_called_once()

    def test_old_silero_settings_are_reused_with_dima(self):
        self.backend.shutdown()
        self.wait_until(lambda: self.backend.canClose)
        self.store.set_setting("tts_voice", "eugene")
        self.store.set_setting("tts_rate", "slow")
        self.store.set_setting("tts_volume", "46")
        root = self.backend.directory
        self.backend = Controller(self.store, root)
        self.assertEqual(self.backend.speechVoice, "dima")
        self.assertEqual(self.store.setting("tts_voice", ""), "dima")
        self.assertEqual((self.backend.speechRate, self.backend.speechVolume, self.backend.speechEnabled),
                         ("slow", 46, False))

    def test_playback_error_returns_to_idle(self):
        backend = self.backend
        with patch.object(backend.speech_worker.speech, "load"), \
             patch.object(backend.speech_worker.speech, "synthesize", return_value=b"pcm"), \
             patch("moon.speech_worker.play_speech", side_effect=OSError("Устройство отключено")):
            backend.previewVoice()
            self.wait_until(lambda: backend.available)
            self.assertIn("Не удалось воспроизвести звук", backend.feedback)
            self.assertIn("Устройство отключено", backend.speechStatus)

    def test_voice_answer_releases_microphone_until_playback_finishes(self):
        backend = self.backend
        backend.setSpeechOption("enabled", "1")
        backend.setFollowupEnabled(True)
        streams = []
        played = Event()

        def microphone(_device):
            stream = Mock(interrupted=Event(), overflow=Event())
            stream.read.return_value = None
            streams.append(stream)
            return stream

        def playback(_pcm, _interrupted, _reference, **_route):
            streams[0].close.assert_called_once_with()
            self.assertEqual(len(streams), 1)
            played.set()

        with patch("moon.listener.load_wake_model", return_value=Mock()), \
             patch("moon.listener.WakeDetector"), patch("moon.listener.WakeInput", side_effect=microphone), \
             patch.object(backend.speech_worker.speech, "load"), \
             patch.object(backend.speech_worker.speech, "synthesize", return_value=b"pcm"), \
             patch("moon.speech_worker.play_speech", side_effect=playback):
            backend.setActivationEnabled(True)
            self.wait_until(lambda: backend.state == "listening")
            backend._voice_result("Продолжим разговор?")
            self.wait_until(lambda: backend.state == "followup")
            self.assertTrue(played.is_set())
            self.assertEqual(len(streams), 2)
            backend.setActivationEnabled(False)
            self.wait_until(lambda: backend.activationStatus == "Прослушивание выключено")
            streams[1].close.assert_called_once_with()

    def test_stop_button_aborts_active_chat_and_keeps_next_turn_usable(self):
        backend = self.backend
        self.check_disconnect = True
        try:
            backend.testText("Длинный ответ")
            self.wait_until(lambda: any(isinstance(request, dict) for request in self.requests))
            backend.stopResponse()
            self.wait_until(lambda: backend.available)
            self.wait_until(self.chat_disconnected.is_set)
            self.assertEqual(backend.dialogue, [])
            self.assertEqual(backend.journal, [])
        finally:
            self.check_disconnect = False
        backend.testText("Следующий вопрос")
        self.wait_until(lambda: backend.available)
        self.assertEqual(backend.dialogue[0]["question"], "Следующий вопрос")

    def test_voice_stop_during_chat_uses_only_the_saved_phrase_without_wake(self):
        backend = self.backend
        backend.setStopPhrase("Закончи")
        self.assertEqual(self.store.setting("stop_phrase", ""), "Закончи")
        stream = Mock(interrupted=Event(), overflow=Event(), captured_at=monotonic())
        stream.read.return_value = bytes(2880)
        detected = Event()
        self.hold_chat.clear()
        try:
            with patch("moon.listener.load_wake_model", return_value=Mock()), \
                 patch("moon.listener.WakeInput", return_value=stream), \
                 patch("moon.listener.WakeDetector") as detector:
                detector.return_value.feed.side_effect = lambda _: detected.is_set()
                backend.testText("Длинный ответ")
                self.wait_until(lambda: backend.stopListening)
                self.assertFalse(backend.activationEnabled)
                detector.assert_called_once_with(ANY, "Закончи", early=True)
                detected.set()
                self.wait_until(lambda: backend.available)
                stream.close.assert_called_once_with()
            self.assertEqual(backend.dialogue, [])
        finally:
            self.hold_chat.set()

    def test_voice_stop_cancels_playback_without_entering_followup(self):
        import sounddevice as sd

        backend = self.backend
        backend.setStopPhrase("Замолчи")
        backend.setSpeechOption("enabled", "1")
        backend.setFollowupEnabled(True)
        playing, released, say_stop, allow_playback = Event(), Event(), Event(), Event()
        inputs, threads = [], []
        status = SimpleNamespace(input_underflow=False, input_overflow=False)
        timing = SimpleNamespace(inputBufferAdcTime=0, outputBufferDacTime=0, currentTime=0)
        near_end = b"\x21\x00" * 320
        fallback = OutputDevice(2, "Windows DirectSound", self.output_device.name, 16000, 1)
        self.outputs.return_value = (self.output_device, fallback)

        def duplex_format(_device, output):
            return DuplexFormat((0, output.index), 16000, (1, 1))

        def microphone(_device, receive, _interrupted, **_options):
            stream = Mock()
            stream.start.side_effect = lambda: receive(bytes(640), 320, timing, status)
            inputs.append(stream)
            return stream, 16000, 1

        def duplex_stream(**options):
            stream = Mock(active=True)
            callback = options["callback"]
            if options["device"][1] == self.output_device.index:
                stream.start.side_effect = sd.PortAudioError("WASAPI duplex is unavailable")
                return stream

            def exchange():
                while not released.wait(0.01):
                    # The fake driver starves capture if the old input stream is still open.
                    data = near_end if say_stop.is_set() else bytes(640)
                    status.input_underflow = not inputs or not inputs[-1].close.called
                    output = bytearray(640)
                    try:
                        callback(data, output, 320, timing, status)
                    except sd.CallbackAbort:
                        break
                    if any(output):
                        playing.set()

            def start():
                thread = Thread(target=exchange, daemon=True)
                threads.append(thread)
                thread.start()

            def close():
                released.set()
                threads[0].join(1)

            stream.start.side_effect = start
            stream.close.side_effect = close
            return stream

        def synthesize(*_args):
            if not allow_playback.wait(3):
                raise RuntimeError("The stop listener did not start during synthesis")
            return b"\x62\x00" * 22050 * 6

        with patch("moon.listener.load_wake_model", return_value=Mock()), \
             patch("moon.listener.open_input", side_effect=microphone), \
             patch("moon.listener.duplex_format", side_effect=duplex_format), \
             patch("moon.listener.WakeDetector") as detector, \
             patch.object(backend.speech_worker.speech, "load"), \
             patch.object(backend.speech_worker.speech, "synthesize", side_effect=synthesize), \
             patch("moon.tts.PLAYBACK_START_TIMEOUT", 0.2), patch("sounddevice.check_output_settings"), \
             self.assertLogs("moon.interrupt", level="WARNING") as diagnostics, \
             patch("sounddevice.RawOutputStream") as output, patch("sounddevice.RawStream", side_effect=duplex_stream) as duplex:
            detector.return_value.feed.side_effect = lambda pcm: pcm == near_end
            backend._voice_result("Начни отвечать")
            self.wait_until(lambda: backend.stopListening)
            allow_playback.set()
            self.wait_until(lambda: playing.is_set() and backend.stopListening)
            say_stop.set()
            self.wait_until(lambda: backend.available)
            self.assertTrue(released.is_set())
            self.assertEqual([call.kwargs["device"] for call in duplex.call_args_list], [(0, 1), (0, 2)])
            output.assert_called_once()
            output.return_value.close.assert_called_once_with()
            inputs[0].close.assert_called_once_with(ignore_errors=False)
            inputs[1].close.assert_called_once_with(ignore_errors=False)
            detector.return_value.feed.assert_any_call(near_end)
            self.assertTrue(any("playback_start_timeout" in entry and "callbacks=0" in entry
                                for entry in diagnostics.output))
        self.assertEqual(backend.state, "idle")

    def test_stop_during_synthesis_skips_playback_and_followup(self):
        backend = self.backend
        backend.setSpeechOption("enabled", "1")
        backend.setFollowupEnabled(True)
        stream = Mock(interrupted=Event(), overflow=Event())
        stream.read.return_value = None
        synth = Event()

        def synthesize(*_):
            synth.set()
            if not backend.speech_worker.cancel_speech.wait(3):
                raise RuntimeError("Synthesis was not cancelled")
            raise InterruptedError

        with patch("moon.listener.load_wake_model", return_value=Mock()), \
             patch("moon.listener.WakeInput", return_value=stream), patch("moon.listener.WakeDetector"), \
             patch.object(backend.speech_worker.speech, "load"), \
             patch.object(backend.speech_worker.speech, "synthesize", side_effect=synthesize), \
             patch("moon.speech_worker.play_speech") as output:
            backend.setActivationEnabled(True)
            self.wait_until(lambda: backend.state == "listening")
            backend._voice_result("Начни отвечать")
            self.wait_until(synth.is_set)
            backend.stopResponse()
            self.wait_until(lambda: backend.state == "listening")
            output.assert_not_called()
            backend.setActivationEnabled(False)
            self.wait_until(lambda: backend.activationStatus == "Прослушивание выключено")
        self.assertEqual(backend.state, "idle")

    def test_followup_expires_and_restores_wake_without_an_empty_journal_event(self):
        worker = Worker(Path("."))
        with patch("moon.listener.WakeInput") as microphone, patch.object(worker.wake, "_begin_loading") as load:
            worker.wake.configure(True, True, "Лукас", "", 1, True)
            load.assert_not_called()
            self.assertTrue(worker.wake.followup)
            captures = []
            worker.wake.captured.connect(lambda revision, audio: captures.append(audio))
            for _ in range(267):
                worker.wake._capture_block(bytes(FRAME_BYTES))
            self.assertFalse(worker.wake.followup)
            self.assertEqual(captures, [])
            microphone.return_value.close.assert_called_once()
            load.assert_called_once()
            worker.shutdown()
