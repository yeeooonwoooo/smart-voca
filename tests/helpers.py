#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 테스트 공통 도우미 (임시 단어장 만들기, 경로 설정)
# 파일 위치: tests/helpers.py

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

HEADER = ["english", "meanings", "pronunciation", "example1", "review_status"]


def make_book(path: Path, count: int, reviewed: int | None = None, other: str = "미검토") -> None:
    """단어 count개짜리 단어장을 만든다. 앞에서 reviewed개만 검토 완료 상태다 (기본값은 전부)."""
    if reviewed is None:
        reviewed = count
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(HEADER)
        for index in range(count):
            status = "검토 완료" if index < reviewed else other
            english = f"word{index:03d}"
            writer.writerow(
                [english, f"뜻{index:03d}/대체{index:03d}", "", f"The {english} is in sentence {index}.", status]
            )
