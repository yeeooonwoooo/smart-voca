#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 학습 규칙 단위 테스트 (주차, 목표, 신규 선택, 학습 완료, 정답 판정, 복습)
# 파일 위치: tests/test_study_rules.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import random
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from study_rules import (  # noqa: E402
    find_review_due_words,
    get_daily_new_target,
    get_week_number,
    is_correct_answer,
    mark_learned,
    normalize_answer,
    pick_new_words,
)
from word_store import Word  # noqa: E402

START = date(2026, 10, 1)


def make_word(english, meanings=("뜻",)):
    return Word(english=english, meanings=list(meanings))


class WeekAndTargetTest(unittest.TestCase):
    def test_week_number_starts_at_one_and_changes_every_seven_days(self):
        self.assertEqual(get_week_number(START, START), 1)
        self.assertEqual(get_week_number(START, START + timedelta(days=6)), 1)
        self.assertEqual(get_week_number(START, START + timedelta(days=7)), 2)
        self.assertEqual(get_week_number(START, START + timedelta(days=14)), 3)

    def test_week_before_start_raises(self):
        with self.assertRaises(ValueError):
            get_week_number(START, START - timedelta(days=1))

    def test_daily_target_grows_by_twenty_each_week(self):
        self.assertEqual(get_daily_new_target(1), 30)
        self.assertEqual(get_daily_new_target(2), 50)
        self.assertEqual(get_daily_new_target(3), 70)
        self.assertEqual(get_daily_new_target(4), 90)


class NewWordPickTest(unittest.TestCase):
    def test_picks_only_unlearned_words_up_to_remaining_target(self):
        words = [make_word(f"w{i}") for i in range(10)]
        mark_learned(words[0], START)
        picked = pick_new_words(words, 3, random.Random(1))
        self.assertEqual(len(picked), 3)
        self.assertTrue(all(not word.is_learned for word in picked))

    def test_last_day_returns_only_remaining_words(self):
        words = [make_word(f"w{i}") for i in range(5)]
        self.assertEqual(len(pick_new_words(words, 70, random.Random(1))), 5)

    def test_zero_remaining_target_returns_nothing(self):
        self.assertEqual(pick_new_words([make_word("apple")], 0), [])


class LearnAndAnswerTest(unittest.TestCase):
    def test_mark_learned_sets_both_dates_and_keeps_first_date(self):
        word = make_word("apple")
        self.assertTrue(mark_learned(word, START))
        self.assertFalse(mark_learned(word, START + timedelta(days=3)))
        self.assertEqual(word.learned_on, START)
        self.assertEqual(word.last_studied_on, START)

    def test_answer_ignores_case_and_spaces(self):
        self.assertEqual(normalize_answer(" Apple  Tree "), "appletree")
        self.assertTrue(is_correct_answer("사과 나무", ["사과나무"]))
        self.assertTrue(is_correct_answer("APPLE", ["apple"]))

    def test_answer_matches_any_accepted_answer(self):
        self.assertTrue(is_correct_answer("과일", ["사과", "과일"]))
        self.assertFalse(is_correct_answer("배", ["사과", "과일"]))

    def test_empty_answer_is_wrong(self):
        self.assertFalse(is_correct_answer("   ", ["사과"]))


class ReviewDueTest(unittest.TestCase):
    def test_word_is_due_exactly_seven_days_after_last_study(self):
        word = make_word("apple")
        mark_learned(word, START)
        self.assertEqual(find_review_due_words([word], START + timedelta(days=6)), [])
        self.assertEqual(find_review_due_words([word], START + timedelta(days=7)), [word])

    def test_unlearned_word_is_never_due(self):
        self.assertEqual(find_review_due_words([make_word("apple")], START + timedelta(days=30)), [])


if __name__ == "__main__":
    unittest.main()
