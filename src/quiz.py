#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 시험 문항 생성(한→영, 영→한, OX, 빈칸)과 채점 (ADR-05, ADR-06)
# 2026-11-26 - 유형을 골라서 볼 수 있게 (build_quiz의 qtypes, QUIZ_MODES)
# 2026-12-02 - 예문 있는 단어가 모자라면 빈칸은 가능한 만큼만, 나머지는 함께 고른 다른 유형으로 채운다 (ADR-17)
# 파일 위치: src/quiz.py

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

from word_store import Word

QTYPE_KO_TO_EN = "ko2en"
QTYPE_EN_TO_KO = "en2ko"
QTYPE_OX = "ox"
QTYPE_BLANK = "blank"
QTYPES = (QTYPE_KO_TO_EN, QTYPE_EN_TO_KO, QTYPE_OX, QTYPE_BLANK)
QTYPE_LABELS = {
    QTYPE_KO_TO_EN: "한→영 (뜻을 보고 영어를 입력)",
    QTYPE_EN_TO_KO: "영→한 (영어를 보고 뜻을 입력)",
    QTYPE_OX: "OX (짝이 맞는지 고르기)",
    QTYPE_BLANK: "빈칸 (예문의 빈칸에 영어를 입력)",
}
QTYPE_SHORT_LABELS = {
    QTYPE_KO_TO_EN: "한→영",
    QTYPE_EN_TO_KO: "영→한",
    QTYPE_OX: "OX",
    QTYPE_BLANK: "빈칸",
}
# 시험 화면에서 고르는 5가지 형식: 4가지 유형을 섞는 랜덤형 + 유형 하나만 보기
QUIZ_MODE_MIXED = "mixed"
QUIZ_MODES = {QUIZ_MODE_MIXED: QTYPES, **{qtype: (qtype,) for qtype in QTYPES}}
QUIZ_MODE_LABELS = {QUIZ_MODE_MIXED: "랜덤 (4가지 섞기)", **QTYPE_SHORT_LABELS}
OX_TRUE = "O"
OX_FALSE = "X"
BLANK_TOKEN = "____"


class QuizError(ValueError):
    """문항을 만들 수 없을 때 (단어 부족 등). 메시지는 화면에 그대로 보여 준다."""


@dataclass(frozen=True)
class Question:
    """시험 문항 한 개.

    prompt: 화면에 보여 줄 문제 (OX는 영어 단어, 빈칸은 빈칸이 든 예문)
    hint: 보조 정보 (OX는 짝지은 뜻, 빈칸은 단어 뜻, 나머지는 빈 값)
    accepted: 정답으로 인정하는 답 목록
    correct_answer: 틀렸을 때 보여 줄 정답 한 줄
    """

    qtype: str
    word_key: str
    english: str
    prompt: str
    hint: str
    accepted: list[str] = field(default_factory=list)
    correct_answer: str = ""


def supports_blank(word: Word) -> bool:
    """빈칸 문항은 예문 안에 표제어가 그대로 있어야 만들 수 있다."""
    return bool(word.example) and _blank_pattern(word.english).search(word.example) is not None


def build_quiz(
    pool: list[Word], rng: random.Random, size: int = 20, qtypes: tuple[str, ...] = QTYPES
) -> list[Question]:
    """pool에서 중복 없이 size개 단어를 골라, 고른 유형(qtypes)에 고르게 나눠 문항을 만든다. 순서는 무작위다.

    qtypes를 하나만 주면 모든 문항이 그 유형이다. 나누어떨어지지 않으면 앞 유형부터 한 문항씩 더 낸다.
    빈칸 문항은 예문에 표제어가 든 단어로만 만들 수 있다. 그런 단어가 모자라면 빈칸은 만들 수 있는 만큼만 내고,
    모자란 수만큼 함께 고른 다른 유형(빈칸 제외)으로 돌아가며 채운다 (ADR-17). 빈칸만 고른 시험은 채울 유형이
    없으므로 예전처럼 오류를 낸다.
    """
    if not qtypes or any(qtype not in QTYPES for qtype in qtypes):
        raise QuizError("시험 유형이 올바르지 않습니다.")
    if len(pool) < size:
        raise QuizError(f"시험 문항을 만들 단어가 부족합니다. (필요 {size}개, 현재 {len(pool)}개)")

    base, extra = divmod(size, len(qtypes))
    order = list(pool)
    rng.shuffle(order)
    used: set[str] = set()
    questions: list[Question] = []
    blank_shortfall = 0
    counts = {qtype: base + (1 if position < extra else 0) for position, qtype in enumerate(qtypes)}
    # 빈칸은 예문 있는 단어만 쓸 수 있으므로 먼저 고른다. 다른 유형이 그 단어를 먼저 가져가면 빈칸이 줄어든다
    for qtype in sorted(qtypes, key=lambda item: item != QTYPE_BLANK):
        per_type = counts[qtype]
        picked = 0
        for word in order:
            if picked == per_type:
                break
            if word.key in used:
                continue
            if qtype == QTYPE_BLANK and not supports_blank(word):
                continue
            used.add(word.key)
            picked += 1
            questions.append(_make_question(qtype, word, pool, rng, ox_truth=len(questions) % 2 == 0))
        if picked < per_type:
            if qtype != QTYPE_BLANK:
                raise QuizError(f"{QTYPE_LABELS[qtype]} 문항을 만들 단어가 부족합니다.")
            blank_shortfall += per_type - picked

    if blank_shortfall:
        fillers = [qtype for qtype in qtypes if qtype != QTYPE_BLANK]
        if not fillers:
            raise QuizError(f"{QTYPE_LABELS[QTYPE_BLANK]} 문항을 만들 단어가 부족합니다. (예문이 있는 단어가 모자라요)")
        # 남은 단어로 다른 유형을 돌아가며 채운다. pool이 size개 이상이므로 단어는 항상 충분하다
        remaining = (word for word in order if word.key not in used)
        for index in range(blank_shortfall):
            word = next(remaining)
            used.add(word.key)
            qtype = fillers[index % len(fillers)]
            questions.append(_make_question(qtype, word, pool, rng, ox_truth=len(questions) % 2 == 0))

    rng.shuffle(questions)
    return questions


def grade(question: Question, user_answer: str) -> bool:
    """정답 판정. 단답형은 공백과 대소문자를 무시하고, OX는 O 또는 X를 기대한다."""
    answer = _normalize(user_answer)
    if question.qtype == QTYPE_OX:
        return answer.upper() == question.accepted[0]
    return any(answer == _normalize(accepted) for accepted in question.accepted)


def _make_question(qtype: str, word: Word, pool: list[Word], rng: random.Random, ox_truth: bool) -> Question:
    if qtype == QTYPE_KO_TO_EN:
        return Question(
            qtype=qtype,
            word_key=word.key,
            english=word.english,
            prompt=word.meaning_text,
            hint="",
            accepted=[word.english],
            correct_answer=word.english,
        )
    if qtype == QTYPE_EN_TO_KO:
        return Question(
            qtype=qtype,
            word_key=word.key,
            english=word.english,
            prompt=word.english,
            hint="",
            accepted=list(word.meanings),
            correct_answer=word.meaning_text,
        )
    if qtype == QTYPE_OX:
        truth = ox_truth or len(pool) < 2
        if truth:
            shown_meaning = word.meaning_text
        else:
            other = rng.choice([candidate for candidate in pool if candidate.key != word.key])
            shown_meaning = other.meaning_text
        answer = OX_TRUE if truth else OX_FALSE
        return Question(
            qtype=qtype,
            word_key=word.key,
            english=word.english,
            prompt=word.english,
            hint=shown_meaning,
            accepted=[answer],
            correct_answer=answer,
        )
    # 빈칸
    blank_example = _blank_pattern(word.english).sub(BLANK_TOKEN, word.example, count=1)
    return Question(
        qtype=qtype,
        word_key=word.key,
        english=word.english,
        prompt=blank_example,
        hint=word.meaning_text,
        accepted=[word.english],
        correct_answer=word.english,
    )


def _blank_pattern(english: str) -> re.Pattern[str]:
    return re.compile(r"(?<![A-Za-z])" + re.escape(english) + r"(?![A-Za-z])", re.IGNORECASE)


def _normalize(text: str) -> str:
    return " ".join(text.split()).casefold()
