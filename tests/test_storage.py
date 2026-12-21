import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from moon.commands import Command, CommandError
from moon.storage import Store, data_directory


class StorageTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "Moon" / "moon.sqlite3"
        self.store = Store(self.path)
        self.addCleanup(self.close_store)
        self.command = Command(None, "Сайт 'Moon'", "website", "https://example.org", ("Открой сайт", "Запусти сайт"))

    def close_store(self):
        self.store.close()

    def reopen(self):
        self.store.close()
        self.store = Store(self.path)

    def test_data_directory_is_local_app_data(self):
        with patch.dict("os.environ", {"LOCALAPPDATA": str(self.path.parent.parent)}):
            self.assertEqual(data_directory(), self.path.parent)

    def test_multiple_phrases_match_exactly_after_normalization(self):
        command_id = self.store.save(self.command)
        for phrase in ("ОТКРОЙ  САЙТ!", "запусти, сайт"):
            with self.subTest(phrase=phrase):
                self.assertEqual(self.store.match(phrase), replace(self.command, id=command_id))
        self.assertIsNone(self.store.match("пожалуйста открой сайт"))
        self.assertIsNone(self.store.match("сайт"))

    def test_updates_and_removes_old_phrases(self):
        command_id = self.store.save(self.command)
        changed = replace(self.command, id=command_id, name="Обновлено", phrases=("Покажи Moon",))
        self.store.save(changed)
        self.assertIsNone(self.store.match("открой сайт"))
        self.assertEqual(self.store.match("покажи moon"), changed)

    def test_disabled_state_persists_and_reenable_restores_matching(self):
        command_id = self.store.save(self.command)
        self.store.set_enabled(command_id, False)
        self.reopen()
        self.assertFalse(self.store.commands()[0].enabled)
        self.assertIsNone(self.store.match("открой сайт"))
        self.store.set_enabled(command_id, True)
        self.assertEqual(self.store.match("открой сайт").id, command_id)

    def test_removing_command_releases_phrases(self):
        entry = self.store.save(self.command)
        self.store.delete(entry)
        self.assertEqual(self.store.commands(), [])
        self.assertIsNone(self.store.match("открой сайт"))
        replacement = self.store.save(self.command)
        self.assertEqual(self.store.match("запусти сайт").id, replacement)

    def test_duplicate_phrase_rolls_back_new_command_even_with_disabled_conflict(self):
        original = replace(self.command, enabled=False)
        command_id = self.store.save(original)
        duplicate = replace(self.command, phrases=("Новая фраза", "открой сайт!"))
        with self.assertRaisesRegex(CommandError, "уже используется"):
            self.store.save(duplicate)
        self.assertEqual(self.store.commands(), [replace(original, id=command_id)])
        self.assertIsNone(self.store.match("Новая фраза"))

    def test_duplicate_on_edit_restores_previous_command_and_phrases(self):
        command_id = self.store.save(self.command)
        self.store.save(replace(self.command, phrases=("Другая команда",)))
        duplicate = replace(self.command, id=command_id, name="Новое имя", phrases=("Другая команда",))
        with self.assertRaises(CommandError):
            self.store.save(duplicate)
        self.assertEqual(self.store.match("открой сайт"), replace(self.command, id=command_id))

    def test_persists_commands_settings_and_journal(self):
        command_id = self.store.save(self.command)
        self.assertEqual(self.store.setting("model", "small"), "small")
        self.store.set_setting("model", "medium")
        self.store.set_setting("microphone", "Выбранный микрофон")
        self.store.log("voice", "открой сайт", self.command.name, "done", "Запущено")
        self.reopen()
        self.assertEqual(self.store.commands(), [replace(self.command, id=command_id)])
        self.assertEqual(self.store.setting("model", "small"), "medium")
        self.assertEqual(self.store.setting("microphone", ""), "Выбранный микрофон")
        event = self.store.journal()[0]
        self.assertEqual((event["source"], event["text"], event["command_name"], event["outcome"]),
                         ("voice", "открой сайт", self.command.name, "done"))

    def test_journal_paginates_in_descending_order(self):
        for attempt in range(4):
            self.store.log("text", str(attempt), "", "unmatched", "Нет совпадения")
        first = self.store.journal(2)
        second = self.store.journal(2, first[-1]["id"])
        self.assertEqual([event["text"] for event in first + second], ["3", "2", "1", "0"])
