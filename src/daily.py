#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-13 - 스마트보카 - 날짜별 오늘의 단어 선택(무작위, 한 바퀴 안에서 중복 없음), 주간 주기와 풀 계산 (ADR-04, ADR-09 변경)
# 2026-12-02 - 하루 학습량을 인자로 받고, 복습 단어(전날 일부 + 자주 틀린 단어)를 뒤에 섞는다 (VOCA-FR-011, VOCA-FR-013)
# 파일 위치: src/daily.py

from __future__ import annotations

import random
from datetime import date, timedelta

from progress_store import day_record, get_day
from word_store import Word

DAILY_SIZE = 30  # 하루에 외울 단어 수 (2026-11-26: 50 → 30)
QUIZ_SIZE = 20
WEEK_DAYS = 7


def todays_words(
    state: dict,
    reviewed: list[Word],
    all_words: dict[str, Word],
    day: date,
    rng: random.Random | None = None,
    daily_size: int = DAILY_SIZE,
    review_keys: list[str] | None = None,
) -> list[Word]:
    """그날의 오늘의 단어 목록을 돌려준다.

    - daily_size: 새로 외울 단어 수 (사용자 설정, 기본 30)
    - review_keys: 처음 정할 때 뒤에 붙일 복습 단어 키 (choose_review_keys로 고른다). 새 단어와 겹치면 뺀다.
      복습 단어는 출제 순환(shown)에 넣지 않고, 그날 기록의 review 목록에 남긴다.

    - 이미 정해진 날이면 저장된 목록을 그대로 돌려준다 (다시 열어도 같은 목록).
    - 처음이면 아직 나오지 않은 검토 완료 단어 중에서 무작위로 고른다. 화면 순서도 고른 순서(무작위)다.
      (2026-11-13 변경: 단어장 순서대로 고르면 알파벳 순으로만 나와서 무작위로 바꿨다. ADR-09 갱신 필요)
    - 한 바퀴를 다 쓰면 나온 목록을 비우고 처음부터 다시 고른다.
    - 고른 결과는 state에 기록한다. 호출한 쪽에서 write_state로 저장해야 한다.
    """
    record = get_day(state, day)
    if record and record["words"]:
        return [all_words[key] for key in record["words"] if key in all_words]

    shown = set(state["shown"])
    candidates = [word for word in reviewed if word.key not in shown]
    if reviewed and not candidates:
        state["shown"] = []
        candidates = list(reviewed)

    picker = rng or random.Random()
    chosen = picker.sample(candidates, min(daily_size, len(candidates)))
    if not chosen:
        return []
    chosen_keys = {word.key for word in chosen}
    review = [all_words[key] for key in (review_keys or []) if key in all_words and key not in chosen_keys]

    if state["start_date"] is None:
        state["start_date"] = day.isoformat()
    record = day_record(state, day)
    record["words"] = [word.key for word in chosen] + [word.key for word in review]
    record["review"] = [word.key for word in review]
    state["shown"] = list(state["shown"]) + [word.key for word in chosen]
    return chosen + review


def previous_study_words(state: dict, day: date) -> list[str]:
    """그날 바로 전에 공부한 날(전 일차)의 단어 키. 없으면 빈 목록."""
    earlier = [key for key, record in state["days"].items() if key < day.isoformat() and record.get("words")]
    return list(state["days"][max(earlier)]["words"]) if earlier else []


def choose_review_keys(
    state: dict,
    day: date,
    total: int,
    wrong_counts: dict[str, int],
    usable: set[str],
    rng: random.Random,
) -> list[str]:
    """복습으로 섞을 단어를 고른다 (VOCA-FR-013).

    total개 중 절반(올림)은 전 일차 단어에서 무작위로, 나머지는 자주 틀린 단어(틀린 횟수 많은 순)에서 고른다.
    한쪽이 모자라면 다른 쪽에서 더 채운다. usable(검토 완료 단어)에 없는 단어는 쓰지 않는다.
    """
    if total <= 0:
        return []
    yesterday = [key for key in previous_study_words(state, day) if key in usable]
    rng.shuffle(yesterday)
    wrong = sorted((key for key in wrong_counts if key in usable), key=lambda key: (-wrong_counts[key], key))
    from_yesterday = yesterday[: (total + 1) // 2]
    picked = list(from_yesterday)
    for key in wrong:
        if len(picked) >= total:
            break
        if key not in picked:
            picked.append(key)
    for key in yesterday[len(from_yesterday):]:
        if len(picked) >= total:
            break
        if key not in picked:
            picked.append(key)
    return picked


def weekly_due_date(state: dict, today: date) -> date | None:
    """오늘이 주간 시험 날이면 오늘을, 아니면 None을 돌려준다. 첫 공부일로부터 7일마다다."""
    start_text = state.get("start_date")
    if not start_text:
        return None
    start = date.fromisoformat(start_text)
    if today < start + timedelta(days=WEEK_DAYS):
        return None
    if (today - start).days % WEEK_DAYS == 0:
        return today
    return None


def next_weekly_date(state: dict, today: date) -> date | None:
    """오늘 이후(오늘 포함) 가장 가까운 주간 시험 날짜. 첫 공부일이 없으면 None."""
    start_text = state.get("start_date")
    if not start_text:
        return None
    start = date.fromisoformat(start_text)
    first = start + timedelta(days=WEEK_DAYS)
    if today <= first:
        return first
    offset = (today - first).days % WEEK_DAYS
    return today if offset == 0 else today + timedelta(days=WEEK_DAYS - offset)


def weekly_pool(state: dict, all_words: dict[str, Word], day: date) -> list[Word]:
    """주간 시험 풀: 직전 7일(오늘 제외)의 오늘의 단어 목록을 날짜 순서대로 모은다. 같은 단어는 한 번만 넣는다."""
    pool: list[Word] = []
    seen: set[str] = set()
    for back in range(WEEK_DAYS, 0, -1):
        record = get_day(state, day - timedelta(days=back))
        if not record:
            continue
        for key in record["words"]:
            if key in all_words and key not in seen:
                seen.add(key)
                pool.append(all_words[key])
    return pool
