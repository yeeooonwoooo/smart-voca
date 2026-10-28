#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-21 - 스마트보카 - 단어 저장/불러오기, 단어 추가 검증, 사전 응답 정리 테스트
# 파일 위치: tests/test_word_store.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dictionary_client import parse_dictionary_payload  # noqa: E402
from study_rules import mark_learned  # noqa: E402
from word_store import VocabularyData, add_word, load_data, remove_word, save_data  # noqa: E402

START = date(2026, 10, 1)


class AddWordTest(unittest.TestCase):
    def test_add_word_strips_and_stores_fields(self):
        data = VocabularyData(start_date=START)
        word = add_word(data, "  apple ", [" 사과 ", "", "과일"], ["An apple a day."], "")
        self.assertEqual(word.english, "apple")
        self.assertEqual(word.meanings, ["사과", "과일"])
        self.assertEqual(len(data.words), 1)

    def test_empty_english_or_meaning_is_rejected(self):
        data = VocabularyData(start_date=START)
        with self.assertRaises(ValueError):
            add_word(data, "  ", ["사과"])
        with self.assertRaises(ValueError):
            add_word(data, "apple", [" "])

    def test_more_than_two_examples_is_rejected(self):
        data = VocabularyData(start_date=START)
        with self.assertRaises(ValueError):
            add_word(data, "apple", ["사과"], ["a", "b", "c"])

    def test_duplicate_word_ignores_case(self):
        data = VocabularyData(start_date=START)
        add_word(data, "apple", ["사과"])
        with self.assertRaises(ValueError):
            add_word(data, "APPLE", ["사과"])

    def test_remove_word_returns_result(self):
        data = VocabularyData(start_date=START)
        add_word(data, "apple", ["사과"])
        self.assertTrue(remove_word(data, "Apple"))
        self.assertFalse(remove_word(data, "apple"))


class SaveLoadTest(unittest.TestCase):
    def test_round_trip_keeps_words_dates_and_stats(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "smart_voca.json"
            data = VocabularyData(start_date=START, quiz_total=4, quiz_correct=3)
            word = add_word(data, "apple", ["사과", "과일"], ["An apple a day."], "https://example.com/a.mp3")
            mark_learned(word, date(2026, 10, 2))
            save_data(path, data)

            loaded = load_data(path, date(2030, 1, 1))
            self.assertEqual(loaded.start_date, START)
            self.assertEqual((loaded.quiz_total, loaded.quiz_correct), (4, 3))
            loaded_word = loaded.find_word("apple")
            self.assertEqual(loaded_word.meanings, ["사과", "과일"])
            self.assertEqual(loaded_word.audio_url, "https://example.com/a.mp3")
            self.assertEqual(loaded_word.learned_on, date(2026, 10, 2))
            self.assertEqual(loaded_word.last_studied_on, date(2026, 10, 2))

    def test_missing_file_gives_empty_data_starting_today(self):
        with tempfile.TemporaryDirectory() as folder:
            loaded = load_data(Path(folder) / "none.json", START)
            self.assertEqual(loaded.start_date, START)
            self.assertEqual(loaded.words, [])
            self.assertEqual(loaded.target_total, 1000)


class DictionaryPayloadTest(unittest.TestCase):
    def test_takes_first_audio_and_up_to_two_examples(self):
        payload = [
            {
                "phonetics": [{"text": "/x/"}, {"audio": "https://example.com/apple.mp3"}],
                "meanings": [
                    {
                        "definitions": [
                            {"definition": "d1", "example": "Example one."},
                            {"definition": "d2", "example": ""},
                            {"definition": "d3", "example": "Example two."},
                            {"definition": "d4", "example": "Example three."},
                        ]
                    }
                ],
            }
        ]
        info = parse_dictionary_payload(payload)
        self.assertEqual(info["audio_url"], "https://example.com/apple.mp3")
        self.assertEqual(info["examples"], ["Example one.", "Example two."])

    def test_missing_audio_and_examples_become_empty(self):
        info = parse_dictionary_payload([{"phonetics": [{"text": "/x/"}], "meanings": []}])
        self.assertEqual(info, {"audio_url": "", "examples": []})


if __name__ == "__main__":
    unittest.main()
