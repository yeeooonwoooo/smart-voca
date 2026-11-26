#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 진도 파일(날짜별 오늘의 단어, 외운 단어, 공부 완료, 시험 완료, 출제 순환 상태) 읽기·쓰기 (ADR-02)
# 파일 위치: src/progress_store.py

from __future__ import annotations

import json
import os
import tempfile
from datetime import date
from pathlib import Path


def empty_state() -> dict:
    """진도 상태의 기본 형태. start_date는 첫 공부일이며 주간 시험 주기의 기준이다."""
    return {"start_date": None, "shown": [], "days": {}}


def read_state(path: Path | str) -> dict:
    """진도 파일을 읽는다. 파일이 없으면 빈 상태를 돌려준다."""
    file_path = Path(path)
    if not file_path.exists():
        return empty_state()
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    state = empty_state()
    state.update(raw)
    return state


def write_state(path: Path | str, state: dict) -> None:
    """임시 파일로 먼저 쓰고 교체한다. 쓰다가 실패해도 기존 파일은 남는다."""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temp_name = tempfile.mkstemp(dir=file_path.parent, suffix=".tmp")
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as file:
            json.dump(state, file, ensure_ascii=False, indent=2)
        os.replace(temp_name, file_path)
    except Exception:
        if os.path.exists(temp_name):
            os.remove(temp_name)
        raise


def day_record(state: dict, day: date) -> dict:
    """그날의 기록. 없으면 만들어서 돌려준다 (호출한 쪽에서 write_state로 저장해야 한다)."""
    key = day.isoformat()
    if key not in state["days"]:
        state["days"][key] = {"words": [], "study_done": False, "quiz_done": [], "known": []}
    return state["days"][key]


def get_day(state: dict, day: date) -> dict | None:
    """그날의 기록이 있으면 돌려주고, 없으면 None을 돌려준다. 새로 만들지 않는다."""
    return state["days"].get(day.isoformat())
