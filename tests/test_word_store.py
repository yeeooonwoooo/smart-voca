#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 단어장 CSV 읽기, 검토 상태 변경 테스트
# 2026-12-02 - 상태 변경·적재 테스트를 DB 기준으로 변경 (CSV 백업 테스트 삭제)
# 파일 위치: tests/test_word_store.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import tempfile
import unittest
from pathlib import Path

from helpers import make_book  # src 경로를 sys.path에 넣으므로 먼저 가져온다
from db import Database
from word_store import (
    Word, WordFileError, import_words, list_words, load_word_csv, save_word, seed_words, update_review_status,
)


class WordStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "book.csv"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def make_db(self) -> Database:
        db = Database(Path(self.temp.name) / "voca.db")
        db.init()
        seed_words(db, self.path)
        return db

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
        # 2026-12-02: 단어장은 DB에 있다. 상태를 바꾸면 그 단어만 바뀐다
        make_book(self.path, 3, reviewed=0)
        db = self.make_db()
        update_review_status(db, "word001", "검토 완료")
        words = list_words(db)
        self.assertEqual([word.review_status for word in words], ["미검토", "검토 완료", "미검토"])
        self.assertEqual(words[1].meanings, ["뜻001", "대체001"])

    def test_update_unknown_word_fails(self) -> None:
        make_book(self.path, 1)
        with self.assertRaises(WordFileError):
            update_review_status(self.make_db(), "nothing", "검토 완료")

    def test_import_skips_duplicates_case_insensitive(self) -> None:
        # 일괄 등록 중복 규칙: 같은 영단어(대소문자 무시)가 있으면 건너뛴다
        make_book(self.path, 3)
        db = self.make_db()
        added, skipped = import_words(db, [Word("WORD001", ["다른 뜻"]), Word("fresh", ["새 뜻"])])
        self.assertEqual((added, skipped), (1, 1))
        self.assertEqual([word.english for word in list_words(db)], ["word000", "word001", "word002", "fresh"])

    def test_seed_only_when_empty(self) -> None:
        make_book(self.path, 3)
        db = self.make_db()
        self.assertEqual(seed_words(db, self.path), 0)
        self.assertEqual(len(list_words(db)), 3)

    def test_save_word_rejects_duplicate_rename(self) -> None:
        make_book(self.path, 3)
        db = self.make_db()
        with self.assertRaises(WordFileError):
            save_word(db, "word000", {"english": "Word001", "meanings": "뜻"})
        save_word(db, "word000", {"english": "Word000", "meanings": "대문자로"})
        self.assertEqual(list_words(db)[0].english, "Word000")


if __name__ == "__main__":
    unittest.main()
