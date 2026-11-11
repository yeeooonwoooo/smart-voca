#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 오늘의 단어 선택(단어장 순서, 중복 없음), 주간 주기와 풀 테스트
# 파일 위치: tests/test_daily.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import unittest
from datetime import date, timedelta

from helpers import make_book  # noqa: F401  (경로 설정)
from daily import DAILY_SIZE, next_weekly_date, todays_words, weekly_due_date, weekly_pool
from progress_store import empty_state
from word_store import Word


def make_words(count: int, reviewed: int) -> list[Word]:
    return [
        Word(
            english=f"w{index:03d}",
            meanings=[f"뜻{index}"],
            review_status="검토 완료" if index < reviewed else "미검토",
            position=index,
        )
        for index in range(count)
    ]


class DailyWordsTest(unittest.TestCase):
    def test_takes_reviewed_words_in_book_order(self) -> None:
        words = make_words(120, reviewed=120)
        state = empty_state()
        chosen = todays_words(state, words, {w.key: w for w in words}, date(2026, 11, 1))
        self.assertEqual(len(chosen), DAILY_SIZE)
        self.assertEqual([w.english for w in chosen][:3], ["w000", "w001", "w002"])

    def test_next_day_continues_without_repeats(self) -> None:
        words = make_words(120, reviewed=120)
        by_key = {w.key: w for w in words}
        state = empty_state()
        first = todays_words(state, words, by_key, date(2026, 11, 1))
        second = todays_words(state, words, by_key, date(2026, 11, 2))
        self.assertEqual(second[0].english, "w050")
        self.assertFalse({w.key for w in first} & {w.key for w in second})

    def test_same_day_returns_same_list(self) -> None:
        words = make_words(60, reviewed=60)
        by_key = {w.key: w for w in words}
        state = empty_state()
        first = todays_words(state, words, by_key, date(2026, 11, 1))
        again = todays_words(state, words, by_key, date(2026, 11, 1))
        self.assertEqual([w.english for w in first], [w.english for w in again])

    def test_fewer_reviewed_words_gives_partial_list(self) -> None:
        words = make_words(120, reviewed=30)
        state = empty_state()
        chosen = todays_words(state, [w for w in words if w.is_reviewed], {w.key: w for w in words}, date(2026, 11, 1))
        self.assertEqual(len(chosen), 30)

    def test_no_reviewed_words_gives_empty_list(self) -> None:
        words = make_words(10, reviewed=0)
        state = empty_state()
        self.assertEqual(todays_words(state, [], {w.key: w for w in words}, date(2026, 11, 1)), [])
        self.assertEqual(state["days"], {})

    def test_wraps_around_after_full_cycle(self) -> None:
        words = make_words(60, reviewed=60)
        by_key = {w.key: w for w in words}
        state = empty_state()
        todays_words(state, words, by_key, date(2026, 11, 1))
        second = todays_words(state, words, by_key, date(2026, 11, 2))
        third = todays_words(state, words, by_key, date(2026, 11, 3))
        self.assertEqual(second[0].english, "w050")
        self.assertEqual(third[0].english, "w000")


class WeeklyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.state = empty_state()
        self.state["start_date"] = "2026-11-01"

    def test_due_every_seven_days_from_start(self) -> None:
        self.assertIsNone(weekly_due_date(self.state, date(2026, 11, 7)))
        self.assertEqual(weekly_due_date(self.state, date(2026, 11, 8)), date(2026, 11, 8))
        self.assertIsNone(weekly_due_date(self.state, date(2026, 11, 9)))
        self.assertEqual(weekly_due_date(self.state, date(2026, 11, 15)), date(2026, 11, 15))

    def test_next_weekly_date(self) -> None:
        self.assertEqual(next_weekly_date(self.state, date(2026, 11, 2)), date(2026, 11, 8))
        self.assertEqual(next_weekly_date(self.state, date(2026, 11, 8)), date(2026, 11, 8))
        self.assertEqual(next_weekly_date(self.state, date(2026, 11, 9)), date(2026, 11, 15))

    def test_pool_uses_previous_seven_days_without_duplicates(self) -> None:
        words = make_words(400, reviewed=400)
        by_key = {w.key: w for w in words}
        today = date(2026, 11, 8)
        for back in range(1, 8):
            day = today - timedelta(days=back)
            start = (8 - back) * 50
            self.state["days"][day.isoformat()] = {
                "words": [w.key for w in words[start : start + 50]],
                "study_done": False,
                "quiz_done": [],
            }
        pool = weekly_pool(self.state, by_key, today)
        self.assertEqual(len(pool), 350)
        self.assertEqual(len({w.key for w in pool}), 350)


if __name__ == "__main__":
    unittest.main()
