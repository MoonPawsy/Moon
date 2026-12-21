import unittest

from moon.commands import Command, CommandError, normalize_phrase


class PhraseTests(unittest.TestCase):
    def test_normalizes_russian_case_yo_punctuation_and_spacing(self):
        self.assertEqual(normalize_phrase("  ОТКРОЙ,\tЁлку!  "), "открой елку")

    def test_preserves_word_boundaries_and_numbers(self):
        self.assertEqual(normalize_phrase("Тест-3__готов"), "тест 3 готов")
        self.assertNotEqual(normalize_phrase("найди мир"), normalize_phrase("найди мирный"))

    def test_ignores_punctuation_only(self):
        self.assertEqual(normalize_phrase(" ...?!_ "), "")

    def test_rejects_repeated_phrases_in_one_command(self):
        with self.assertRaisesRegex(CommandError, "повторяется"):
            Command(None, "Ёлка", "website", "https://example.org", ("Ёлка!", "елка"))

    def test_rejects_missing_or_empty_phrase(self):
        for phrases in ((), ("???",)):
            with self.subTest(phrases=phrases), self.assertRaises(CommandError):
                Command(None, "Ёлка", "website", "https://example.org", phrases)

    def test_rejects_blank_name_and_unknown_kind(self):
        with self.assertRaises(CommandError):
            Command(None, "  ", "website", "https://example.org", ("елка",))
        with self.assertRaises(CommandError):
            Command(None, "Ёлка", "unknown", "https://example.org", ("елка",))
