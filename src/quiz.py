#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 시험 문항 생성(방향·유형별)과 채점 (ADR-05, ADR-06)
# 파일 위치: src/quiz.py

from __future__ import annotations

import random
from dataclasses import dataclass

from study_rules import is_correct_answer
from word_store import Word

DIRECTION_KO_TO_EN = "ko2en"
DIRECTION_EN_TO_KO = "en2ko"
KIND_SHORT = "short"
KIND_CHOICE = "choice"
KIND_OX = "ox"

DIRECTION_LABELS = {
    DIRECTION_KO_TO_EN: "한→영 (뜻을 보고 영어를 답함)",
    DIRECTION_EN_TO_KO: "영→한 (영어를 보고 뜻을 답함)",
}
KIND_LABELS = {
    KIND_SHORT: "단답형",
    KIND_CHOICE: "4지선다형",
    KIND_OX: "OX형",
}
OX_TRUE = "O"
OX_FALSE = "X"
CHOICE_OPTION_COUNT = 4


@dataclass(frozen=True)
class Question:
    """시험 문항 한 개.

    prompt: 화면에 보여 줄 문제 (단답형·4지선다형은 한쪽 말, OX형은 짝지은 영어와 뜻)
    options: 4지선다형 보기 또는 OX형의 "O", "X". 단답형은 빈 목록.
    accepted: 정답으로 인정하는 답 목록
    """

    word: Word
    direction: str
    kind: str
    prompt: str
    options: list[str]
    accepted: list[str]


def prompt_text(word: Word, direction: str) -> str:
    """문제로 보여 주는 쪽. 영→한이면 영어, 한→영이면 뜻."""
    return word.english if direction == DIRECTION_EN_TO_KO else word.meaning_text


def answer_text(word: Word, direction: str) -> str:
    """답으로 맞혀야 하는 쪽을 한 줄로 만든 값. 영→한이면 뜻, 한→영이면 영어."""
    return word.meaning_text if direction == DIRECTION_EN_TO_KO else word.english


def build_questions(
    book: list[Word],
    pool: list[Word],
    count: int,
    direction: str,
    kind: str,
    rng: random.Random | None = None,
) -> list[Question]:
    """풀(pool)에서 문항을 뽑고 방향과 유형에 맞게 만든다. 풀이 count보다 작으면 풀 전체를 쓴다.

    오답 보기와 OX의 잘못된 짝은 book(같은 단어장)에서 뽑는다 (ADR-06).
    """
    random_source = rng or random.Random()
    chosen = random_source.sample(pool, min(count, len(pool)))

    # OX형은 O와 X가 대략 절반씩 나오도록 정답 여부를 미리 섞어 정한다
    truths = [index % 2 == 0 for index in range(len(chosen))]
    random_source.shuffle(truths)

    questions = []
    for index, word in enumerate(chosen):
        if kind == KIND_CHOICE:
            questions.append(_make_choice_question(word, book, direction, random_source))
        elif kind == KIND_OX:
            questions.append(_make_ox_question(word, book, direction, truths[index], random_source))
        else:
            questions.append(
                Question(word, direction, KIND_SHORT, prompt_text(word, direction), [], _accepted_short(word, direction))
            )
    return questions


def grade(question: Question, user_answer: str) -> bool:
    """정답 판정. 단답형은 공백·대소문자를 무시하고, 보기형은 고른 답이 정답과 같아야 한다."""
    return is_correct_answer(user_answer, question.accepted)


def _accepted_short(word: Word, direction: str) -> list[str]:
    # 영→한 단답형은 뜻 중 하나만 맞아도 정답으로 본다
    return list(word.meanings) if direction == DIRECTION_EN_TO_KO else [word.english]


def _make_choice_question(
    word: Word,
    book: list[Word],
    direction: str,
    rng: random.Random,
) -> Question:
    correct_text = answer_text(word, direction)
    distractors = [
        answer_text(other, direction)
        for other in _pick_distractor_words(word, book, direction, CHOICE_OPTION_COUNT - 1, rng)
    ]
    options = [correct_text, *distractors]
    rng.shuffle(options)
    return Question(word, direction, KIND_CHOICE, prompt_text(word, direction), options, [correct_text])


def _make_ox_question(
    word: Word,
    book: list[Word],
    direction: str,
    is_true_pair: bool,
    rng: random.Random,
) -> Question:
    shown_answer = answer_text(word, direction)
    if not is_true_pair:
        others = _pick_distractor_words(word, book, direction, 1, rng)
        if others:
            shown_answer = answer_text(others[0], direction)
        else:
            # 짝을 바꿀 단어가 없으면 실제 짝을 그대로 보여 주고 O로 채점한다
            is_true_pair = True

    if direction == DIRECTION_EN_TO_KO:
        prompt = f"{word.english}  =  {shown_answer}"
    else:
        prompt = f"{shown_answer}  =  {word.english}"
    accepted = [OX_TRUE if is_true_pair else OX_FALSE]
    return Question(word, direction, KIND_OX, prompt, [OX_TRUE, OX_FALSE], accepted)


def _pick_distractor_words(
    word: Word,
    book: list[Word],
    direction: str,
    count: int,
    rng: random.Random,
) -> list[Word]:
    """정답과 겹치지 않는 단어를 같은 단어장에서 고른다. 단어장이 작으면 있는 만큼만 고른다."""
    candidates = [other for other in book if not _conflicts(word, other)]
    rng.shuffle(candidates)

    picked: list[Word] = []
    used_answers = {answer_text(word, direction)}
    for candidate in candidates:
        answer = answer_text(candidate, direction)
        if answer in used_answers:
            continue
        used_answers.add(answer)
        picked.append(candidate)
        if len(picked) == count:
            break
    return picked


def _conflicts(word: Word, other: Word) -> bool:
    """같은 단어이거나 뜻이 하나라도 겹치면 오답 보기로 쓰지 않는다."""
    if other.english.casefold() == word.english.casefold():
        return True
    return bool(set(other.meanings) & set(word.meanings))
