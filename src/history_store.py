#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 암기·시험 이력 저장 (JSON Lines 누적), 기간별 조회
# 파일 위치: src/history_store.py

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

EVENT_STUDY = "study"
EVENT_QUIZ = "quiz"


def append_history(path: Path | str, record: dict) -> None:
    """이력 한 건을 파일 끝에 한 줄로 추가한다. 기존 줄은 건드리지 않는다."""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_history(path: Path | str) -> list[dict]:
    """이력 파일 전체를 읽는다. 파일이 없으면 빈 목록. 깨진 줄은 건너뛴다."""
    file_path = Path(path)
    if not file_path.exists():
        return []

    records = []
    for line in file_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records


def filter_period(records: list[dict], start: date, end: date) -> list[dict]:
    """시작일과 종료일(포함)에 해당하는 이력만 남긴다."""
    start_text, end_text = start.isoformat(), end.isoformat()
    return [record for record in records if start_text <= record["date"] <= end_text]
