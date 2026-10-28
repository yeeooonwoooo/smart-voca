#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 시험 문항 생성과 채점 테스트 (방향·유형, OX 균형, 오답 보기 규칙)
# 파일 위치: tests/test_quiz.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quiz import (  # noqa: E402
    DIRECTION_EN_TO_KO,
    DIRECTION_KO_TO_EN,
    KIND_CHOICE,
    KIND_OX,
    KIND_SHORT,
    OX_FALSE,
    OX_TRUE,
    build_questions,
    grade,
)
from word_store import Word  # noqa: E402


def make_book():
    return [
        Word("apple", ["사과"]),
        Word("pear", ["배"]),
        Word("grape", ["포도"]),
        Word("melon", ["멜론", "참외"]),
        Word("lemon", ["레몬"]),
        Word("mango", ["망고"]),
    ]


class ShortAnswerTest(unittest.TestCase):
    def test_en_to_ko_accepts_any_meaning(self):
        book = make_book()
        questions = build_questions(book, book[3:4], 1, DIRECTION_EN_TO_KO, KIND_SHORT, random.Random(1))
        question = questions[0]
        self.assertEqual(question.prompt, "melon")
        self.assertTrue(grade(question, "참외"))
        self.assertTrue(grade(question, "멜론"))
        self.assertFalse(grade(question, "배"))

    def test_ko_to_en_asks_for_english(self):
        book = make_book()
        question = build_questions(book, book[:1], 1, DIRECTION_KO_TO_EN, KIND_SHORT, random.Random(1))[0]
        self.assertEqual(question.prompt, "사과")
        self.assertEqual(question.accepted, ["apple"])
        self.assertTrue(grade(question, "  Apple "))


class ChoiceTest(unittest.TestCase):
    def test_four_choices_include_correct_answer_once(self):
        book = make_book()
        questions = build_questions(book, book, 6, DIRECTION_KO_TO_EN, KIND_CHOICE, random.Random(3))
        for question in questions:
            self.assertEqual(len(question.options), 4)
            self.assertEqual(len(set(question.options)), 4)
            self.assertIn(question.accepted[0], question.options)

    def test_distractors_never_share_meaning_with_answer(self):
        book = make_book()
        questions = build_questions(book, book, 6, DIRECTION_EN_TO_KO, KIND_CHOICE, random.Random(5))
        for question in questions:
            correct = question.accepted[0]
            for option in question.options:
                if option != correct:
                    self.assertNotIn(option, correct.split(", "))

    def test_small_book_reduces_option_count(self):
        book = [Word("apple", ["사과"]), Word("pear", ["배"])]
        question = build_questions(book, book, 1, DIRECTION_KO_TO_EN, KIND_CHOICE, random.Random(1))[0]
        self.assertEqual(sorted(question.options), ["apple", "pear"])

    def test_wrong_choice_is_graded_wrong(self):
        book = make_book()
        question = build_questions(book, book[:1], 1, DIRECTION_EN_TO_KO, KIND_CHOICE, random.Random(1))[0]
        wrong = next(option for option in question.options if option != question.accepted[0])
        self.assertFalse(grade(question, wrong))
        self.assertTrue(grade(question, question.accepted[0]))


class OxTest(unittest.TestCase):
    def test_true_and_false_pairs_are_about_half_each(self):
        book = make_book() * 5
        pool = book[:30]
        questions = build_questions(book, pool, 30, DIRECTION_EN_TO_KO, KIND_OX, random.Random(7))
        truths = sum(1 for question in questions if question.accepted == [OX_TRUE])
        self.assertEqual(truths, 15)

    def test_true_pair_shows_own_meaning_and_false_pair_shows_other(self):
        book = make_book()
        questions = build_questions(book, book, 6, DIRECTION_EN_TO_KO, KIND_OX, random.Random(2))
        for question in questions:
            if question.accepted == [OX_TRUE]:
                self.assertIn(question.word.meaning_text, question.prompt)
            else:
                self.assertNotIn(question.word.meaning_text, question.prompt)
            self.assertEqual(question.options, [OX_TRUE, OX_FALSE])

    def test_ox_grading(self):
        book = make_book()
        questions = build_questions(book, book, 6, DIRECTION_EN_TO_KO, KIND_OX, random.Random(2))
        for question in questions:
            right = question.accepted[0]
            wrong = OX_FALSE if right == OX_TRUE else OX_TRUE
            self.assertTrue(grade(question, right))
            self.assertFalse(grade(question, wrong))


class PoolTest(unittest.TestCase):
    def test_questions_come_from_pool_only(self):
        book = make_book()
        pool = book[:2]
        questions = build_questions(book, pool, 10, DIRECTION_KO_TO_EN, KIND_SHORT, random.Random(1))
        self.assertEqual({question.word.english for question in questions}, {"apple", "pear"})
        self.assertEqual(len(questions), 2)


if __name__ == "__main__":
    unittest.main()
