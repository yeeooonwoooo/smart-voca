#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 날짜별 오늘의 단어 선택(단어장 순서, 중복 없음), 주간 주기와 풀 계산 (ADR-04, ADR-09)
# 파일 위치: src/daily.py

from __future__ import annotations

from datetime import date, timedelta

from progress_store import day_record, get_day
from word_store import Word

DAILY_SIZE = 50
QUIZ_SIZE = 20
WEEK_DAYS = 7


def todays_words(
    state: dict,
    reviewed: list[Word],
    all_words: dict[str, Word],
    day: date,
) -> list[Word]:
    """그날의 오늘의 단어 목록을 돌려준다.

    - 이미 정해진 날이면 저장된 목록을 그대로 돌려준다 (다시 열어도 같은 목록).
    - 처음이면 아직 나오지 않은 검토 완료 단어를 단어장 순서대로 앞에서부터 고른다 (ADR-09).
    - 한 바퀴를 다 쓰면 나온 목록을 비우고 처음부터 다시 고른다.
    - 고른 결과는 state에 기록한다. 호출한 쪽에서 write_state로 저장해야 한다.
    """
    record = get_day(state, day)
    if record and record["words"]:
        return [all_words[key] for key in record["words"] if key in all_words]

    shown = set(state["shown"])
    candidates = sorted((word for word in reviewed if word.key not in shown), key=lambda word: word.position)
    if reviewed and not candidates:
        state["shown"] = []
        candidates = sorted(reviewed, key=lambda word: word.position)

    chosen = candidates[:DAILY_SIZE]
    if not chosen:
        return []

    if state["start_date"] is None:
        state["start_date"] = day.isoformat()
    record = day_record(state, day)
    record["words"] = [word.key for word in chosen]
    state["shown"] = list(state["shown"]) + [word.key for word in chosen]
    return chosen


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
