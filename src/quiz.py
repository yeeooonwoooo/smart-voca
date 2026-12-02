#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 시험 문항 생성(한→영, 영→한, OX, 빈칸)과 채점 (ADR-05, ADR-06)
# 2026-11-26 - 유형을 골라서 볼 수 있게 (build_quiz의 qtypes, QUIZ_MODES)
# 2026-12-02 - 예문 있는 단어가 모자라면 빈칸은 가능한 만큼만, 나머지는 함께 고른 다른 유형으로 채운다 (ADR-17)
# 2026-12-02 - 4지선다·한→영 OX 유형, 방향×형식 조합(custom_qtypes), 가중치 출제(question_weight, weighted_order)
#              (VOCA-FR-022 가중치, VOCA-FR-023 방향, VOCA-FR-024 형식, ADR-18)
# 파일 위치: src/quiz.py

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import date

from word_store import Word

QTYPE_KO_TO_EN = "ko2en"
QTYPE_EN_TO_KO = "en2ko"
QTYPE_OX = "ox"
QTYPE_BLANK = "blank"
QTYPE_OX_KO_TO_EN = "ox_ko2en"
QTYPE_CHOICE_EN_TO_KO = "choice_en2ko"
QTYPE_CHOICE_KO_TO_EN = "choice_ko2en"
# 일일·주간 시험의 '랜덤'은 처음부터 있던 4가지를 섞는다
QTYPES = (QTYPE_KO_TO_EN, QTYPE_EN_TO_KO, QTYPE_OX, QTYPE_BLANK)
ALL_QTYPES = QTYPES + (QTYPE_OX_KO_TO_EN, QTYPE_CHOICE_EN_TO_KO, QTYPE_CHOICE_KO_TO_EN)
OX_QTYPES = (QTYPE_OX, QTYPE_OX_KO_TO_EN)
CHOICE_QTYPES = (QTYPE_CHOICE_EN_TO_KO, QTYPE_CHOICE_KO_TO_EN)
QTYPE_LABELS = {
    QTYPE_KO_TO_EN: "한→영 (뜻을 보고 영어를 입력)",
    QTYPE_EN_TO_KO: "영→한 (영어를 보고 뜻을 입력)",
    QTYPE_OX: "OX (짝이 맞는지 고르기)",
    QTYPE_BLANK: "빈칸 (예문의 빈칸에 영어를 입력)",
    QTYPE_OX_KO_TO_EN: "OX 한→영 (뜻과 영어의 짝이 맞는지 고르기)",
    QTYPE_CHOICE_EN_TO_KO: "4지선다 영→한 (영어에 맞는 뜻 고르기)",
    QTYPE_CHOICE_KO_TO_EN: "4지선다 한→영 (뜻에 맞는 영어 고르기)",
}
QTYPE_SHORT_LABELS = {
    QTYPE_KO_TO_EN: "한→영",
    QTYPE_EN_TO_KO: "영→한",
    QTYPE_OX: "OX",
    QTYPE_BLANK: "빈칸",
    QTYPE_OX_KO_TO_EN: "OX 한→영",
    QTYPE_CHOICE_EN_TO_KO: "4지선다 영→한",
    QTYPE_CHOICE_KO_TO_EN: "4지선다 한→영",
}

# 직접 설정 시험: 방향 × 형식 → 문항 유형 (VOCA-FR-023, VOCA-FR-024)
DIRECTION_EN_TO_KO = "en2ko"
DIRECTION_KO_TO_EN = "ko2en"
DIRECTION_MIXED = "mixed"
DIRECTION_LABELS = {DIRECTION_EN_TO_KO: "영→한", DIRECTION_KO_TO_EN: "한→영", DIRECTION_MIXED: "섞기"}
FORMAT_SHORT = "short"
FORMAT_CHOICE = "choice"
FORMAT_OX = "ox"
FORMAT_BLANK = "blank"
FORMAT_LABELS = {FORMAT_SHORT: "단답", FORMAT_CHOICE: "4지선다", FORMAT_OX: "OX", FORMAT_BLANK: "빈칸"}
_FORMAT_QTYPES = {
    FORMAT_SHORT: {DIRECTION_EN_TO_KO: QTYPE_EN_TO_KO, DIRECTION_KO_TO_EN: QTYPE_KO_TO_EN},
    FORMAT_CHOICE: {DIRECTION_EN_TO_KO: QTYPE_CHOICE_EN_TO_KO, DIRECTION_KO_TO_EN: QTYPE_CHOICE_KO_TO_EN},
    FORMAT_OX: {DIRECTION_EN_TO_KO: QTYPE_OX, DIRECTION_KO_TO_EN: QTYPE_OX_KO_TO_EN},
}
CHOICE_COUNT = 4
# 가중치 출제 (VOCA-FR-022)
UNSEEN_WEIGHT = 4.0
STALE_DAYS = 7
STALE_MAX = 2.0
WRONG_MAX = 3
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
    choices: list[str] = field(default_factory=list)  # 4지선다 보기 (2026-12-02)


def supports_blank(word: Word) -> bool:
    """빈칸 문항은 예문 안에 표제어가 그대로 있어야 만들 수 있다."""
    return bool(word.example) and _blank_pattern(word.english).search(word.example) is not None


def custom_qtypes(direction: str, formats: list[str]) -> tuple[str, ...]:
    """직접 설정 시험의 방향과 형식(하나 이상)을 문항 유형 목록으로 바꾼다. 섞기는 두 방향을 모두 넣는다.

    빈칸은 예문에 영어를 써넣는 형식이라 방향과 상관없이 한 가지다.
    """
    if direction not in DIRECTION_LABELS:
        raise QuizError("시험 방향이 올바르지 않습니다.")
    chosen = [item for item in FORMAT_LABELS if item in formats]
    if not chosen or len(chosen) != len(set(formats)):
        raise QuizError("시험 형식을 하나 이상 골라 주세요.")
    directions = (DIRECTION_EN_TO_KO, DIRECTION_KO_TO_EN) if direction == DIRECTION_MIXED else (direction,)
    qtypes: list[str] = []
    for item in chosen:
        if item == FORMAT_BLANK:
            qtypes.append(QTYPE_BLANK)
        else:
            qtypes.extend(_FORMAT_QTYPES[item][way] for way in directions)
    return tuple(qtypes)


def question_weight(last_seen: date | None, wrong: int, today: date) -> float:
    """출제 가중치 (VOCA-FR-022, ADR-18). 클수록 잘 뽑힌다.

    - 한 번도 안 본 단어(오늘의 단어로도, 시험으로도): 4
    - 본 단어: 1 + 오래된 정도(마지막으로 본 뒤 지난 날 ÷ 7, 최대 2) + 틀린 횟수(최대 3)
    """
    if last_seen is None:
        return UNSEEN_WEIGHT
    stale = min(max((today - last_seen).days, 0) / STALE_DAYS, STALE_MAX)
    return 1.0 + stale + min(wrong, WRONG_MAX)


def weighted_order(pool: list[Word], weights: dict[str, float], rng: random.Random) -> list[Word]:
    """가중치에 비례해 뽑힌 순서대로 단어를 늘어놓는다 (중복 없는 가중 무작위, Efraimidis-Spirakis).

    단어마다 u^(1/w)(u는 0~1 난수)를 계산해 큰 순서로 정렬한다. 앞쪽에서 필요한 만큼 가져가면
    가중치에 비례한 무작위 추출과 같다. 가중치가 없는 단어는 1로 본다.
    """
    keyed = [(rng.random() ** (1.0 / max(weights.get(word.key, 1.0), 1e-6)), index, word) for index, word in enumerate(pool)]
    keyed.sort(key=lambda item: (-item[0], item[1]))
    return [word for _, _, word in keyed]


def build_quiz(
    pool: list[Word],
    rng: random.Random,
    size: int = 20,
    qtypes: tuple[str, ...] = QTYPES,
    weights: dict[str, float] | None = None,
) -> list[Question]:
    """pool에서 중복 없이 size개 단어를 골라, 고른 유형(qtypes)에 고르게 나눠 문항을 만든다. 순서는 무작위다.

    qtypes를 하나만 주면 모든 문항이 그 유형이다. 나누어떨어지지 않으면 앞 유형부터 한 문항씩 더 낸다.
    빈칸 문항은 예문에 표제어가 든 단어로만 만들 수 있다. 그런 단어가 모자라면 빈칸은 만들 수 있는 만큼만 내고,
    모자란 수만큼 함께 고른 다른 유형(빈칸 제외)으로 돌아가며 채운다 (ADR-17). 빈칸만 고른 시험은 채울 유형이
    없으므로 예전처럼 오류를 낸다.
    weights를 주면 단어를 가중치에 비례해 뽑는다 (VOCA-FR-022). 없으면 모두 같은 확률이다.
    """
    if not qtypes or any(qtype not in ALL_QTYPES for qtype in qtypes):
        raise QuizError("시험 유형이 올바르지 않습니다.")
    if len(pool) < size:
        raise QuizError(f"시험 문항을 만들 단어가 부족합니다. (필요 {size}개, 현재 {len(pool)}개)")

    base, extra = divmod(size, len(qtypes))
    if weights:
        order = weighted_order(pool, weights, rng)
    else:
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
    """정답 판정. 단답형은 공백과 대소문자를 무시하고, OX는 O 또는 X를 기대한다. 4지선다는 고른 보기 글자로 판정한다."""
    answer = _normalize(user_answer)
    if question.qtype in OX_QTYPES:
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
    if qtype == QTYPE_OX_KO_TO_EN:
        # 뜻을 보여 주고, 짝지은 영어가 맞는지 고른다
        truth = ox_truth or len(pool) < 2
        shown = word.english if truth else rng.choice([item for item in pool if item.key != word.key]).english
        answer = OX_TRUE if truth else OX_FALSE
        return Question(
            qtype=qtype, word_key=word.key, english=word.english, prompt=word.meaning_text, hint=shown,
            accepted=[answer], correct_answer=answer,
        )
    if qtype in CHOICE_QTYPES:
        # 정답 하나 + 다른 단어에서 고른 오답 셋. 보기 글자가 겹치지 않게 고른다
        to_korean = qtype == QTYPE_CHOICE_EN_TO_KO
        correct = word.meaning_text if to_korean else word.english
        options = [correct]
        others = [item for item in pool if item.key != word.key]
        rng.shuffle(others)
        for other in others:
            if len(options) >= CHOICE_COUNT:
                break
            text = other.meaning_text if to_korean else other.english
            if _normalize(text) not in {_normalize(option) for option in options}:
                options.append(text)
        rng.shuffle(options)
        return Question(
            qtype=qtype, word_key=word.key, english=word.english,
            prompt=word.english if to_korean else word.meaning_text, hint="",
            accepted=[correct], correct_answer=correct, choices=options,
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
