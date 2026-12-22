import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, call, patch

from moon.actions import execute_action, validate_target
from moon.commands import Command, CommandError
from moon.windows_actions import _media_request, captured_hotkey, change_volume, press_hotkey
from PySide6.QtCore import Qt


class ActionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name).resolve()

    def action(self, kind, target):
        return execute_action(Command(None, "Пример", kind, str(target), ("открой пример",)))

    def test_starts_program_with_one_literal_argument_and_no_shell(self):
        program = self.directory / "Моя программа & файл.exe"
        program.touch()
        with patch("moon.actions.subprocess.Popen") as spawn:
            self.action("program", program)
        spawn.assert_called_once_with([str(program)], executable=str(program), shell=False,
                                      cwd=str(self.directory))

    def test_opens_web_address_without_shell_command(self):
        address = "https://example.org/test?x=1&y=2#section"
        with patch("moon.actions.os.startfile", create=True) as open_default:
            self.action("website", address)
        open_default.assert_called_once_with(address, "open")

    def test_opens_document_and_folder_using_default_handlers(self):
        document = self.directory / "Мой файл.PDF"
        document.touch()
        with patch("moon.actions.os.startfile", create=True) as open_default:
            self.action("file", document)
            self.action("folder", self.directory)
        self.assertEqual([call.args for call in open_default.call_args_list],
                         [(str(document), "open"), (str(self.directory), "open")])

    def test_rejects_unsafe_or_incomplete_addresses(self):
        for address in ("ms-settings:privacy-microphone", "file:///C:/a.txt", "javascript:alert(1)",
                        "example.org", "https:///bad", "https://x@other.example/",
                        "https://example.org:abc", "https://example.org\n", "https://a\\b/c"):
            with self.subTest(address=address), self.assertRaises(CommandError):
                validate_target("website", address)

    def test_rejects_non_executable_paths_and_command_line_arguments(self):
        for target in ("notepad.exe", self.directory / "launch.cmd", f"{self.directory / 'app.exe'} -arg"):
            with self.subTest(target=target), self.assertRaises(CommandError):
                self.action("program", target)

    def test_open_file_rejects_scripts_executables_installers_and_shortcuts(self):
        for extension in (".exe", ".bat", ".ps1", ".cmd", ".lnk", ".url", ".msi", ".docm"):
            path = self.directory / ("файл" + extension)
            path.touch()
            with self.subTest(extension=extension), self.assertRaises(CommandError):
                self.action("file", path)

    @unittest.skipUnless(os.name == "nt", "Windows path syntax")
    def test_rejects_unc_device_and_alternate_data_stream_paths(self):
        for target in (r"\\server\share\app.exe", r"\\?\C:\app.exe", r"C:\other.txt:app.exe"):
            with self.subTest(target=target), self.assertRaises(CommandError):
                validate_target("program", target)

    def test_missing_and_wrong_target_types_never_dispatch(self):
        document = self.directory / "report.pdf"
        document.touch()
        misleading_directory = self.directory / "archive.pdf"
        misleading_directory.mkdir()
        with patch("moon.actions.os.startfile", create=True) as open_default:
            for kind, target in (("folder", document), ("file", misleading_directory),
                                 ("folder", self.directory / "missing")):
                with self.subTest(kind=kind, target=target), self.assertRaises(CommandError):
                    self.action(kind, target)
        open_default.assert_not_called()

    def test_volume_media_and_hotkey_dispatch_to_windows_apis(self):
        with patch("moon.actions.change_volume", side_effect=[42, None]) as volume, \
             patch("moon.actions.control_media") as media, patch("moon.actions.press_hotkey") as keyboard:
            self.assertIn("42%", self.action("volume", "up:12"))
            self.assertIn("выключен", self.action("volume", "mute"))
            for target in ("play", "pause", "next", "previous"):
                self.action("media", target)
            self.action("hotkey", "shift + ctrl + s")
        self.assertEqual(volume.call_args_list, [call("up", 12), call("mute", None)])
        self.assertEqual(media.call_args_list, [call("play"), call("pause"), call("next"), call("previous")])
        keyboard.assert_called_once_with("Ctrl+Shift+S")

    def test_invalid_windows_actions_are_rejected(self):
        for kind, target in (("volume", "set:101"), ("volume", "down:0"), ("volume", "up:-5"),
                             ("volume", "mute:1"), ("media", "toggle"), ("hotkey", "Ctrl+Ctrl+A"),
                             ("hotkey", "Ctrl+A+B"), ("hotkey", "Ctrl+SomeScript"), ("hotkey", "Ctrl")):
            with self.subTest(kind=kind, target=target), self.assertRaises(CommandError):
                validate_target(kind, target)

    def test_hotkey_releases_pressed_keys_if_windows_sends_only_part_of_the_chord(self):
        with patch("moon.windows_actions._require_windows"), \
             patch("moon.windows_actions._send_key_events", side_effect=[2, 2]) as send:
            with self.assertRaisesRegex(OSError, "комбинацию"):
                press_hotkey("Ctrl+Shift+S")
        self.assertEqual(send.call_args_list, [
            call([("Ctrl", False), ("Shift", False), ("S", False), ("S", True), ("Shift", True), ("Ctrl", True)]),
            call([("Shift", True), ("Ctrl", True)]),
        ])

    def test_captured_keys_match_saved_hotkey_format(self):
        modifiers = (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier).value
        self.assertEqual(captured_hotkey(Qt.Key.Key_S, modifiers, 0), "Ctrl+Shift+S")
        self.assertEqual(captured_hotkey(Qt.Key.Key_F12, 0, 0), "F12")
        self.assertEqual(captured_hotkey(Qt.Key.Key_Shift, modifiers, 0), "")
        with self.assertRaisesRegex(CommandError, "не поддерживается"):
            captured_hotkey(Qt.Key.Key_unknown, 0, 0)


@unittest.skipUnless(os.name == "nt", "Windows media sessions")
class WindowsMediaTests(unittest.IsolatedAsyncioTestCase):
    async def test_play_and_pause_are_distinct_and_controls_report_refusal(self):
        session = Mock(try_play_async=AsyncMock(return_value=True), try_pause_async=AsyncMock(return_value=False))
        manager = Mock(get_current_session=Mock(return_value=session))
        with patch("winrt.windows.media.control.GlobalSystemMediaTransportControlsSessionManager",
                   request_async=AsyncMock(return_value=manager)):
            await _media_request("try_play_async")
            with self.assertRaisesRegex(CommandError, "отклонил"):
                await _media_request("try_pause_async")
            manager.get_current_session.return_value = None
            with self.assertRaisesRegex(CommandError, "не нашла активный плеер"):
                await _media_request("try_play_async")
        session.try_play_async.assert_awaited_once()
        session.try_pause_async.assert_awaited_once()


@unittest.skipUnless(os.name == "nt", "Windows endpoint volume")
class WindowsVolumeTests(unittest.TestCase):
    def test_volume_clamps_steps_and_controls_mute_on_the_default_endpoint(self):
        endpoint = Mock()
        endpoint.GetMasterVolumeLevelScalar.side_effect = [0.92, 1.0, 0.05, 0.0]
        with patch("pycaw.pycaw.AudioUtilities.GetSpeakers", return_value=Mock(EndpointVolume=endpoint)):
            self.assertEqual(change_volume("up", 20), 100)
            self.assertEqual(change_volume("down", 20), 0)
            self.assertIsNone(change_volume("mute"))
            self.assertIsNone(change_volume("unmute"))
        self.assertEqual(endpoint.SetMasterVolumeLevelScalar.call_args_list, [call(1.0, None), call(0.0, None)])
        self.assertEqual(endpoint.SetMute.call_args_list, [call(True, None), call(False, None)])
