import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from moon.actions import execute_action, validate_target
from moon.commands import Command, CommandError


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
