#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 시험 문항 생성(4가지 유형), 중복 방지, 채점 테스트
# 파일 위치: tests/test_quiz.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import random
import unittest
from datetime import date, timedelta

from helpers import make_book  # noqa: F401  (경로 설정)
from quiz import (
    QTYPE_BLANK, QTYPE_EN_TO_KO, QTYPE_KO_TO_EN, QTYPE_OX, QTYPES, QUIZ_MODE_MIXED, QUIZ_MODES,
    QuizError, build_quiz, grade, supports_blank,
    QTYPE_CHOICE_EN_TO_KO, QTYPE_CHOICE_KO_TO_EN, QTYPE_OX_KO_TO_EN, custom_qtypes, question_weight, weighted_order,
)
from word_store import Word


def sample_pool(count: int) -> list[Word]:
    words = []
    for index in range(count):
        english = f"word{index:03d}"
        words.append(
            Word(
                english=english,
                meanings=[f"뜻{index}", f"대체{index}"],
                example=f"The {english} is here.",
                review_status="검토 완료",
                position=index,
            )
        )
    return words


class BuildQuizTest(unittest.TestCase):
    def test_makes_twenty_questions_with_five_per_type(self) -> None:
        questions = build_quiz(sample_pool(50), random.Random(1), 20)
        self.assertEqual(len(questions), 20)
        counts = {qtype: 0 for qtype in (QTYPE_KO_TO_EN, QTYPE_EN_TO_KO, QTYPE_OX, QTYPE_BLANK)}
        for question in questions:
            counts[question.qtype] += 1
        self.assertEqual(set(counts.values()), {5})

    def test_no_word_repeats_within_one_quiz(self) -> None:
        questions = build_quiz(sample_pool(50), random.Random(2), 20)
        keys = [question.word_key for question in questions]
        self.assertEqual(len(keys), len(set(keys)))

    def test_ox_answers_are_balanced(self) -> None:
        questions = build_quiz(sample_pool(50), random.Random(3), 20)
        answers = [question.correct_answer for question in questions if question.qtype == QTYPE_OX]
        self.assertEqual(len(answers), 5)
        self.assertGreaterEqual(answers.count("O"), 2)
        self.assertGreaterEqual(answers.count("X"), 2)

    def test_too_few_words_is_an_error(self) -> None:
        with self.assertRaises(QuizError):
            build_quiz(sample_pool(19), random.Random(4), 20)

    def test_blank_question_hides_the_word(self) -> None:
        questions = build_quiz(sample_pool(50), random.Random(5), 20)
        for question in questions:
            if question.qtype == QTYPE_BLANK:
                self.assertIn("____", question.prompt)
                self.assertNotIn(question.english, question.prompt)


class BlankSupportTest(unittest.TestCase):
    def test_word_must_appear_in_example(self) -> None:
        self.assertTrue(supports_blank(Word("live", ["살다"], example="Ants live in large colonies.")))
        # 활용형(colonies, fled)만 있으면 빈칸 문항을 만들 수 없다 (12장 점검 결과)
        self.assertFalse(supports_blank(Word("colony", ["집단"], example="Ants live in large colonies.")))
        self.assertFalse(supports_blank(Word("flee", ["달아나다"], example="The people fled from the fire.")))

    def test_match_is_whole_word_only(self) -> None:
        self.assertFalse(supports_blank(Word("art", ["미술"], example="The artist paints.")))


class GradeTest(unittest.TestCase):
    def test_short_answer_ignores_case_and_spaces(self) -> None:
        questions = build_quiz(sample_pool(50), random.Random(6), 20)
        question = next(q for q in questions if q.qtype == QTYPE_KO_TO_EN)
        self.assertTrue(grade(question, f"  {question.english.upper()} "))
        self.assertFalse(grade(question, "wrong"))

    def test_english_to_korean_accepts_any_meaning(self) -> None:
        pool = sample_pool(50)
        questions = build_quiz(pool, random.Random(7), 20)
        for question in questions:
            if question.qtype == QTYPE_EN_TO_KO:
                word = next(w for w in pool if w.key == question.word_key)
                self.assertTrue(grade(question, word.meanings[1]))
                self.assertFalse(grade(question, "틀린 뜻"))

    def test_ox_expects_o_or_x(self) -> None:
        questions = build_quiz(sample_pool(50), random.Random(8), 20)
        for question in questions:
            if question.qtype == QTYPE_OX:
                self.assertTrue(grade(question, question.correct_answer.lower()))
                wrong = "X" if question.correct_answer == "O" else "O"
                self.assertFalse(grade(question, wrong))


    def test_single_type_mode_uses_only_that_type(self) -> None:
        # 2026-11-26: 유형 하나만 고르면 20문항이 모두 그 유형이다
        for qtype in QTYPES:
            questions = build_quiz(sample_pool(50), random.Random(9), 20, (qtype,))
            self.assertEqual(len(questions), 20)
            self.assertEqual({q.qtype for q in questions}, {qtype})
            self.assertEqual(len({q.word_key for q in questions}), 20)

    def test_mixed_mode_is_every_type_and_bad_type_is_refused(self) -> None:
        questions = build_quiz(sample_pool(50), random.Random(10), 20, QUIZ_MODES[QUIZ_MODE_MIXED])
        self.assertEqual({q.qtype for q in questions}, set(QTYPES))
        with self.assertRaises(QuizError):
            build_quiz(sample_pool(50), random.Random(10), 20, ("essay",))


    # --- 빈칸 대체 (ADR-17, 2026-12-02) ---

    def test_blank_shortfall_is_filled_with_other_types(self) -> None:
        # 예문 있는 단어가 3개뿐이면 빈칸은 3문항만, 모자란 2문항은 다른 유형으로 채워 20문항을 맞춘다
        pool = [Word(f"w{index:02d}", [f"뜻{index}"]) for index in range(27)]
        pool += [Word(f"ex{index}", [f"예{index}"], example=f"I like ex{index} a lot.") for index in range(3)]
        questions = build_quiz(pool, random.Random(5), 20, QUIZ_MODES[QUIZ_MODE_MIXED])
        self.assertEqual(len(questions), 20)
        self.assertEqual(len({question.word_key for question in questions}), 20)
        counts = {qtype: sum(1 for question in questions if question.qtype == qtype) for qtype in QTYPES}
        self.assertEqual(counts[QTYPE_BLANK], 3)
        self.assertEqual(sum(counts.values()), 20)
        self.assertTrue(all(counts[qtype] >= 5 for qtype in (QTYPE_KO_TO_EN, QTYPE_EN_TO_KO, QTYPE_OX)))

    def test_no_examples_at_all_still_makes_mixed_quiz(self) -> None:
        pool = [Word(f"w{index:02d}", [f"뜻{index}"]) for index in range(30)]
        questions = build_quiz(pool, random.Random(1), 20, QUIZ_MODES[QUIZ_MODE_MIXED])
        self.assertEqual(len(questions), 20)
        self.assertNotIn(QTYPE_BLANK, {question.qtype for question in questions})

    def test_blank_only_quiz_still_refused_without_examples(self) -> None:
        pool = [Word(f"w{index:02d}", [f"뜻{index}"]) for index in range(30)]
        with self.assertRaises(QuizError) as context:
            build_quiz(pool, random.Random(1), 20, QUIZ_MODES[QTYPE_BLANK])
        self.assertIn("예문", str(context.exception))


class CustomQuizTest(unittest.TestCase):
    """직접 설정 시험의 방향·형식, 4지선다, 가중치 출제 (VOCA-FR-021~024, ADR-18, 2026-12-02)."""

    def pool(self, count: int = 40) -> list[Word]:
        return [Word(f"w{index:02d}", [f"뜻{index}"], example=f"A w{index:02d} is here.") for index in range(count)]

    def test_direction_and_formats_to_qtypes(self) -> None:
        self.assertEqual(custom_qtypes("en2ko", ["short", "choice"]), ("en2ko", QTYPE_CHOICE_EN_TO_KO))
        self.assertEqual(custom_qtypes("ko2en", ["ox"]), (QTYPE_OX_KO_TO_EN,))
        self.assertEqual(
            custom_qtypes("mixed", ["choice", "blank"]), (QTYPE_CHOICE_EN_TO_KO, QTYPE_CHOICE_KO_TO_EN, "blank")
        )
        with self.assertRaises(QuizError):
            custom_qtypes("mixed", [])
        with self.assertRaises(QuizError):
            custom_qtypes("sideways", ["short"])

    def test_choice_question_has_four_distinct_options_with_answer(self) -> None:
        questions = build_quiz(self.pool(), random.Random(3), 10, (QTYPE_CHOICE_EN_TO_KO, QTYPE_CHOICE_KO_TO_EN))
        for question in questions:
            self.assertEqual(len(question.choices), 4)
            self.assertEqual(len(set(question.choices)), 4)
            self.assertIn(question.correct_answer, question.choices)
            self.assertTrue(grade(question, question.correct_answer))
            wrong = next(choice for choice in question.choices if choice != question.correct_answer)
            self.assertFalse(grade(question, wrong))

    def test_ox_korean_to_english(self) -> None:
        question = build_quiz(self.pool(), random.Random(1), 1, (QTYPE_OX_KO_TO_EN,))[0]
        self.assertTrue(question.prompt.startswith("뜻"))
        self.assertTrue(question.hint.startswith("w"))
        self.assertTrue(grade(question, question.correct_answer.lower()))

    def test_question_weight_rule(self) -> None:
        today = date(2026, 12, 2)
        self.assertEqual(question_weight(None, 0, today), 4.0)
        self.assertEqual(question_weight(today, 0, today), 1.0)
        self.assertEqual(question_weight(today - timedelta(days=7), 0, today), 2.0)
        self.assertEqual(question_weight(today - timedelta(days=60), 0, today), 3.0)
        self.assertEqual(question_weight(today, 10, today), 4.0)

    def test_heavier_words_come_first_more_often(self) -> None:
        pool = self.pool(40)
        weights = {word.key: (4.0 if index < 20 else 1.0) for index, word in enumerate(pool)}
        heavy = sum(
            1 for seed in range(300) for word in weighted_order(pool, weights, random.Random(seed))[:10]
            if weights[word.key] == 4.0
        )
        # 같은 확률이면 절반(1500)쯤, 가중치 4배면 훨씬 많아야 한다
        self.assertGreater(heavy, 2300)


if __name__ == "__main__":
    unittest.main()
