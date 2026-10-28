#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 단어장 CSV 입출력, 진도 저장, 이력 저장, 보고서 생성 테스트
# 파일 위치: tests/test_word_store.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from history_store import EVENT_QUIZ, EVENT_STUDY, append_history, filter_period, read_history  # noqa: E402
from report import build_report  # noqa: E402
from word_store import (  # noqa: E402
    Progress,
    Word,
    WordFileError,
    apply_progress,
    load_word_csv,
    read_progress,
    save_word_csv,
    sync_progress,
    write_progress,
)

START = date(2026, 10, 1)
PROJECT_BOOK = Path(__file__).resolve().parents[1] / "data" / "books" / "주요영단어2000.csv"


class CsvTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_text(self, name, text):
        path = self.dir / name
        path.write_text(text, encoding="utf-8-sig")
        return path

    def test_loads_meanings_split_by_slash_and_examples(self):
        path = self.write_text("book.csv", "english,meanings,example1,example2\napple,사과/과일,An apple.,\n")
        words = load_word_csv(path)
        self.assertEqual(words[0].meanings, ["사과", "과일"])
        self.assertEqual(words[0].examples, ["An apple."])

    def test_missing_meaning_reports_line_number(self):
        path = self.write_text("bad.csv", "english,meanings\napple,사과\npear,\n")
        with self.assertRaises(WordFileError) as context:
            load_word_csv(path)
        self.assertIn("3번째 줄", str(context.exception))

    def test_duplicate_word_is_rejected(self):
        path = self.write_text("dup.csv", "english,meanings\napple,사과\nApple,과일\n")
        with self.assertRaises(WordFileError):
            load_word_csv(path)

    def test_save_then_load_round_trip(self):
        words = [Word("apple", ["사과", "과일"], ["An apple.", "Second."]), Word("pear", ["배"])]
        path = self.dir / "out.csv"
        save_word_csv(path, words)
        loaded = load_word_csv(path)
        self.assertEqual([word.english for word in loaded], ["apple", "pear"])
        self.assertEqual(loaded[0].meanings, ["사과", "과일"])
        self.assertEqual(loaded[1].examples, [])

    def test_project_book_has_two_thousand_plus_unique_words(self):
        words = load_word_csv(PROJECT_BOOK)
        self.assertGreaterEqual(len(words), 2000)
        self.assertTrue(all(word.meanings for word in words))


class ProgressTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "progress.json"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_missing_file_starts_today(self):
        progress = read_progress(self.path, START)
        self.assertEqual(progress.start_date, START)
        self.assertEqual(progress.entries, {})

    def test_sync_keeps_records_of_words_not_in_current_book(self):
        progress = Progress(start_date=START, entries={"pear": (START, START)})
        word = Word("apple", ["사과"], learned_on=START, last_studied_on=START)
        sync_progress(progress, [word])
        self.assertIn("pear", progress.entries)
        self.assertIn("apple", progress.entries)

    def test_write_and_read_then_apply(self):
        words = [Word("Apple", ["사과"])]
        progress = Progress(start_date=START)
        words[0].learned_on = START
        words[0].last_studied_on = date(2026, 10, 5)
        sync_progress(progress, words)
        write_progress(self.path, progress)

        restored = read_progress(self.path, date(2026, 12, 1))
        fresh = [Word("apple", ["사과"])]
        apply_progress(fresh, restored)
        self.assertEqual(restored.start_date, START)
        self.assertEqual(fresh[0].learned_on, START)
        self.assertEqual(fresh[0].last_studied_on, date(2026, 10, 5))


class HistoryAndReportTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_history_appends_lines_and_filters_by_period(self):
        path = self.dir / "history.jsonl"
        append_history(path, {"date": "2026-10-01", "event": EVENT_STUDY, "word": "apple"})
        append_history(path, {"date": "2026-10-09", "event": EVENT_STUDY, "word": "pear"})
        records = read_history(path)
        self.assertEqual(len(records), 2)
        in_period = filter_period(records, date(2026, 10, 1), date(2026, 10, 7))
        self.assertEqual([record["word"] for record in in_period], ["apple"])

    def test_broken_history_line_is_skipped(self):
        path = self.dir / "history.jsonl"
        path.write_text('{"date": "2026-10-01", "event": "study", "word": "a"}\n{broken\n', encoding="utf-8")
        self.assertEqual(len(read_history(path)), 1)

    def test_report_is_written_as_pdf(self):
        records = [
            {"date": "2026-10-01", "event": EVENT_STUDY, "word": "apple"},
            {
                "date": "2026-10-02",
                "event": EVENT_QUIZ,
                "session": "s1",
                "word": "apple",
                "direction": "ko2en",
                "type": "short",
                "correct": False,
                "answer": "배",
            },
        ]
        output = self.dir / "report.pdf"
        build_report(output, date(2026, 10, 1), date(2026, 10, 7), records, {"apple": "사과"})
        self.assertTrue(output.read_bytes().startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
