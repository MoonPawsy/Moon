import unittest
from unittest.mock import Mock

import numpy as np

from moon.dialogs import SAMPLE_RATE, render_speech, response_emotion, speech_segments


class DialogSpeechTests(unittest.TestCase):
    def test_breaks_follow_punctuation_and_keep_question_marks(self):
        self.assertEqual(
            speech_segments("Прив+ет, я Лукас. Как дела? Отлично!"),
            [("Прив+ет,", 150), ("я Лукас.", 350), ("Как дела?", 400), ("Отлично!", 400)],
        )

    def test_finishes_number_and_abbreviation_before_splitting(self):
        text = "А. С. Пушкин жил на ул. Ленина, в 2024 г. здесь было 7,5%, т. е. 12,30 руб. в день."
        self.assertEqual(speech_segments(text), [
            ("А. С. Пушкин жил на ул. Ленина,", 150),
            ("в 2024 г. здесь было 7,5%,", 150),
            ("т. е. 12,30 руб. в день.", 350),
        ])
        self.assertEqual(speech_segments("Версия 1.2.3. Правда?!"),
                         [("Версия 1.2.3.", 350), ("Правда?!", 400)])

    def test_neutral_fallback_for_no_cues_and_conflicting_emotions(self):
        self.assertEqual(response_emotion("Готово! Правда?"), 0)
        self.assertEqual(response_emotion("Отличные новости, всё получилось!"), 1)
        self.assertEqual(response_emotion("Ух ты! Вот это да."), 2)
        self.assertEqual(response_emotion("Мне очень жаль, что так вышло."), 10)
        self.assertEqual(response_emotion("Поздравляю! Мне жаль, что вы не смогли приехать."), 0)

    def test_pcm_has_exact_pauses_independent_of_model_speed(self):
        model = Mock()
        waveform = np.full(200, 12000, dtype=np.int16)
        model.synthesize.return_value = SAMPLE_RATE, waveform, ""
        text = "Поздравляю, вы справились. Продолжим?"
        fast = render_speech(model, text, "dima", "fast", 50, "auto")
        slow = render_speech(model, text, "dima", "slow", 50, "auto")
        self.assertEqual(fast, slow)
        kwargs = model.synthesize.call_args_list
        self.assertTrue(all(call.kwargs["speaker_id"] == 2 for call in kwargs))
        self.assertEqual([call.kwargs["emotion_id"] for call in kwargs], [1, 1, 0, 1, 1, 0])
        self.assertLess(kwargs[0].kwargs["length_scale"], kwargs[3].kwargs["length_scale"])
        pcm = np.frombuffer(fast, dtype="<i2")
        offset = 0
        for pause in (150, 350, 400):
            chunk = pcm[offset:offset + len(waveform)]
            self.assertEqual(chunk[0], 0)
            self.assertEqual(chunk[-1], 0)
            self.assertEqual(chunk.max(), 6000)
            offset += len(waveform)
            samples = round(pause * SAMPLE_RATE / 1000)
            self.assertTrue(np.all(pcm[offset:offset + samples] == 0))
            offset += samples
        self.assertEqual(offset, pcm.size)

    def test_neutral_mode_keeps_model_emotion_neutral_with_emotive_text(self):
        model = Mock()
        model.synthesize.return_value = SAMPLE_RATE, np.full(400, 12000, dtype=np.int16), ""
        render_speech(model, "Поздравляю! Прекрасно.", "dima", "medium", 85, "neutral")
        self.assertEqual([call.kwargs["emotion_id"] for call in model.synthesize.call_args_list], [0, 0])
