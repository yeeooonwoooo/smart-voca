#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 학습 규칙 (주차별 목표, 신규 단어 선택, 학습 완료, 복습 판정, 정답 판정)
# 파일 위치: src/study_rules.py

from __future__ import annotations

import random
import re
from datetime import date, timedelta

from word_store import Word

BASE_DAILY_TARGET = 30
DAILY_TARGET_STEP = 20
WEEK_LENGTH_DAYS = 7
REVIEW_AFTER_DAYS = 7


def get_week_number(start_date: date, today: date) -> int:
    """시작일을 1일차로 보고 7일 단위로 주차를 센다. 1주차부터 시작."""
    elapsed_days = (today - start_date).days
    if elapsed_days < 0:
        raise ValueError("학습 시작일보다 이전 날짜는 주차를 계산할 수 없습니다.")
    return elapsed_days // WEEK_LENGTH_DAYS + 1


def get_daily_new_target(week_number: int) -> int:
    """주차별 하루 신규 단어 목표. 1주차 30, 2주차 50, 3주차 70 ..."""
    return BASE_DAILY_TARGET + DAILY_TARGET_STEP * (week_number - 1)


def count_learned(words: list[Word]) -> int:
    return sum(1 for word in words if word.is_learned)


def count_learned_on(words: list[Word], day: date) -> int:
    return sum(1 for word in words if word.learned_on == day)


def get_unlearned_words(words: list[Word]) -> list[Word]:
    return [word for word in words if not word.is_learned]


def pick_new_words(
    words: list[Word],
    remaining_target: int,
    rng: random.Random | None = None,
) -> list[Word]:
    """아직 학습하지 않은 단어를 무작위로 고른다. 남은 단어가 목표보다 적으면 남은 만큼만."""
    random_source = rng or random.Random()
    unlearned = get_unlearned_words(words)
    count = min(max(remaining_target, 0), len(unlearned))
    return random_source.sample(unlearned, count)


def mark_learned(word: Word, day: date) -> bool:
    """카드를 처음 넘겨 본 단어를 학습 완료로 기록한다. 이미 학습한 단어면 False를 돌려준다."""
    if word.is_learned:
        return False
    word.learned_on = day
    word.last_studied_on = day
    return True


def normalize_answer(text: str) -> str:
    """공백(띄어쓰기 포함)을 모두 지우고 대소문자를 무시하도록 바꾼다."""
    return re.sub(r"\s+", "", text).casefold()


def is_correct_answer(user_answer: str, accepted_answers: list[str]) -> bool:
    """입력이 정답 목록 중 하나와 같은지 본다 (ADR-05)."""
    normalized_answer = normalize_answer(user_answer)
    if not normalized_answer:
        return False
    return any(normalized_answer == normalize_answer(answer) for answer in accepted_answers)


def find_review_due_words(words: list[Word], today: date) -> list[Word]:
    """마지막 학습일로부터 7일 이상 지난 학습 완료 단어 (FR-07)."""
    due_limit = today - timedelta(days=REVIEW_AFTER_DAYS)
    return [
        word
        for word in words
        if word.is_learned and word.last_studied_on is not None and word.last_studied_on <= due_limit
    ]
