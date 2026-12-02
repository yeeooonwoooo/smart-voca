#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-13 - 스마트보카 - 오늘의 단어 선택(무작위, 한 바퀴 안에서 중복 없음), 주간 주기와 풀 테스트
# 파일 위치: tests/test_daily.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import random
import unittest
from datetime import date, timedelta

from helpers import make_book  # noqa: F401  (경로 설정)
from daily import DAILY_SIZE, choose_review_keys, next_weekly_date, todays_words, weekly_due_date, weekly_pool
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


def keys_of(words: list[Word]) -> list[str]:
    return [word.english for word in words]


class DailyWordsTest(unittest.TestCase):
    def pick(self, state, words, day, reviewed=None, seed=7):
        reviewed = words if reviewed is None else reviewed
        return todays_words(state, reviewed, {w.key: w for w in words}, day, random.Random(seed))

    def test_first_day_takes_daily_size_random_words(self) -> None:
        # TC-02 (2026-11-13 변경): 단어장 순서가 아니라 무작위로 DAILY_SIZE개 (2026-11-26: 50 → 30)
        words = make_words(120, reviewed=120)
        chosen = keys_of(self.pick(empty_state(), words, date(2026, 11, 1)))
        self.assertEqual(len(chosen), DAILY_SIZE)
        self.assertEqual(len(set(chosen)), DAILY_SIZE)
        self.assertNotEqual(chosen, [f"w{i:03d}" for i in range(DAILY_SIZE)])
        self.assertNotEqual(chosen, sorted(chosen))  # 화면 순서도 알파벳 순이 아니다

    def test_next_days_do_not_repeat_until_cycle_ends(self) -> None:
        total = DAILY_SIZE * 2 + 20
        words = make_words(total, reviewed=total)
        state = empty_state()
        first = set(keys_of(self.pick(state, words, date(2026, 11, 1), seed=1)))
        second = set(keys_of(self.pick(state, words, date(2026, 11, 2), seed=2)))
        third = set(keys_of(self.pick(state, words, date(2026, 11, 3), seed=3)))
        self.assertEqual((len(first), len(second), len(third)), (DAILY_SIZE, DAILY_SIZE, 20))
        self.assertEqual(first | second | third, {w.english for w in words})

    def test_only_reviewed_words_are_chosen(self) -> None:
        words = make_words(10, reviewed=10)
        reviewed_only = [word for index, word in enumerate(words) if index % 2 == 0]
        chosen = self.pick(empty_state(), words, date(2026, 11, 1), reviewed=reviewed_only)
        self.assertEqual(sorted(keys_of(chosen)), ["w000", "w002", "w004", "w006", "w008"])

    def test_same_day_returns_same_list(self) -> None:
        words = make_words(60, reviewed=60)
        state = empty_state()
        first = self.pick(state, words, date(2026, 11, 1), seed=1)
        again = self.pick(state, words, date(2026, 11, 1), seed=99)
        self.assertEqual(keys_of(first), keys_of(again))

    def test_fewer_reviewed_words_gives_partial_list(self) -> None:
        words = make_words(120, reviewed=30)
        reviewed = [word for word in words if word.is_reviewed]
        self.assertEqual(len(self.pick(empty_state(), words, date(2026, 11, 1), reviewed=reviewed)), 30)

    def test_no_reviewed_words_gives_empty_list(self) -> None:
        words = make_words(10, reviewed=0)
        state = empty_state()
        self.assertEqual(self.pick(state, words, date(2026, 11, 1), reviewed=[]), [])
        self.assertEqual(state["days"], {})

    def test_wraps_around_after_full_cycle(self) -> None:
        total = DAILY_SIZE + 10
        words = make_words(total, reviewed=total)
        state = empty_state()
        first = set(keys_of(self.pick(state, words, date(2026, 11, 1), seed=1)))
        second = self.pick(state, words, date(2026, 11, 2), seed=2)
        self.assertEqual(len(second), 10)
        self.assertFalse(first & set(keys_of(second)))
        # 전체를 다 쓴 뒤 세 번째 날은 전체에서 다시 무작위로 DAILY_SIZE개를 고른다
        third = self.pick(state, words, date(2026, 11, 3), seed=3)
        self.assertEqual(len(set(keys_of(third))), DAILY_SIZE)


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


class ReviewWordsTest(unittest.TestCase):
    """복습 단어 섞기 (VOCA-FR-013, 2026-12-02)."""

    def setUp(self) -> None:
        self.words = make_words(200, reviewed=200)
        self.by_key = {w.key: w for w in self.words}
        self.usable = set(self.by_key)
        self.state = empty_state()
        todays_words(self.state, self.words, self.by_key, date(2026, 11, 1), random.Random(1), daily_size=10)

    def test_half_from_previous_day_half_from_wrong(self) -> None:
        yesterday = set(self.state["days"]["2026-11-01"]["words"])
        wrong = {"w150": 3, "w151": 5, "w152": 1, "w153": 4}
        keys = choose_review_keys(self.state, date(2026, 11, 2), 6, wrong, self.usable, random.Random(2))
        self.assertEqual(len(keys), 6)
        self.assertEqual(len([key for key in keys if key in yesterday]), 3)
        # 자주 틀린 단어는 틀린 횟수가 많은 순서로
        self.assertEqual([key for key in keys if key not in yesterday], ["w151", "w153", "w150"])

    def test_previous_day_is_last_study_day_not_calendar_yesterday(self) -> None:
        yesterday = set(self.state["days"]["2026-11-01"]["words"])
        keys = choose_review_keys(self.state, date(2026, 11, 5), 4, {}, self.usable, random.Random(2))
        self.assertEqual(len(keys), 4)
        self.assertTrue(set(keys) <= yesterday)

    def test_first_day_has_no_review(self) -> None:
        self.assertEqual(choose_review_keys(empty_state(), date(2026, 11, 1), 6, {}, self.usable, random.Random(1)), [])

    def test_review_words_are_appended_and_not_counted_as_shown(self) -> None:
        review = choose_review_keys(self.state, date(2026, 11, 2), 4, {}, self.usable, random.Random(3))
        todays = todays_words(self.state, self.words, self.by_key, date(2026, 11, 2), random.Random(4), 10, review)
        record = self.state["days"]["2026-11-02"]
        self.assertEqual(len(todays), 14)
        self.assertEqual(record["review"], review)
        self.assertEqual(record["words"][-4:], review)
        self.assertEqual(len(self.state["shown"]), 20)  # 새 단어만 출제 순환에 들어간다


if __name__ == "__main__":
    unittest.main()
