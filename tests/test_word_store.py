#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 단어장 CSV 읽기, 검토 상태 변경 테스트
# 파일 위치: tests/test_word_store.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import tempfile
import unittest
from pathlib import Path

from helpers import make_book
from word_store import WordFileError, load_word_csv, update_review_status


class WordStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "book.csv"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_loads_words_in_book_order_with_status(self) -> None:
        make_book(self.path, 3, reviewed=2)
        words = load_word_csv(self.path)
        self.assertEqual([word.english for word in words], ["word000", "word001", "word002"])
        self.assertEqual([word.is_reviewed for word in words], [True, True, False])
        self.assertEqual([word.position for word in words], [0, 1, 2])
        self.assertEqual(words[0].meanings, ["뜻000", "대체000"])

    def test_rejects_unknown_review_status(self) -> None:
        self.path.write_text("english,meanings,review_status\napple,사과,좋음\n", encoding="utf-8-sig")
        with self.assertRaises(WordFileError) as context:
            load_word_csv(self.path)
        self.assertIn("2번째 줄", str(context.exception))

    def test_rejects_duplicate_words(self) -> None:
        self.path.write_text("english,meanings\napple,사과\nApple,사과2\n", encoding="utf-8-sig")
        with self.assertRaises(WordFileError):
            load_word_csv(self.path)

    def test_update_changes_only_that_row(self) -> None:
        make_book(self.path, 3, reviewed=0)
        update_review_status(self.path, "word001", "검토 완료")
        words = load_word_csv(self.path)
        self.assertEqual([word.review_status for word in words], ["미검토", "검토 완료", "미검토"])
        self.assertEqual(words[1].meanings, ["뜻001", "대체001"])

    def test_update_makes_backup_first(self) -> None:
        # TC-06: 상태를 바꾸기 전에 백업이 생긴다 (NFR-03)
        make_book(self.path, 3, reviewed=0)
        backup = update_review_status(self.path, "word002", "검토 완료")
        self.assertTrue(backup.exists())
        self.assertEqual(backup.parent, self.path.parent)
        self.assertEqual([word.review_status for word in load_word_csv(backup)], ["미검토"] * 3)
        self.assertEqual(load_word_csv(self.path)[2].review_status, "검토 완료")

    def test_backup_is_overwritten_not_piled_up(self) -> None:
        # 2026-11-13: 여러 번 고쳐도 백업 파일은 하나만 남고, 바로 전 상태를 담는다
        make_book(self.path, 3, reviewed=0)
        update_review_status(self.path, "word000", "검토 완료")
        backup = update_review_status(self.path, "word001", "검토 완료")
        self.assertEqual(len(list(self.path.parent.glob("_backup_*"))), 1)
        self.assertEqual([word.review_status for word in load_word_csv(backup)], ["검토 완료", "미검토", "미검토"])

    def test_update_unknown_word_fails(self) -> None:
        make_book(self.path, 1)
        with self.assertRaises(WordFileError):
            update_review_status(self.path, "nothing", "검토 완료")


if __name__ == "__main__":
    unittest.main()
