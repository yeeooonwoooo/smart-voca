#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - 스마트보카 - 사용자 설정 읽기·쓰기 (하루 학습량, 복습 비율, 시험 기본값, VOCA-FR-061~062, 데이터 설계 §3.10)
# 파일 위치: src/settings_store.py
#
# 행이 없으면 기본값을 쓴다. 4단계(암기)·5단계(시험)는 읽기만 하고, 7단계 설정 화면에서 save_settings로 바꾼다.

from __future__ import annotations

from config import now_text
from db import Database

DEFAULTS = {"daily_size": 30, "review_ratio": 20, "quiz_size": 20, "quiz_mode": "mixed"}
LIMITS = {"daily_size": (5, 100), "review_ratio": (0, 50), "quiz_size": (5, 50)}


def get_settings(db: Database, user_id: int) -> dict:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT daily_size, review_ratio, quiz_size, quiz_mode FROM settings WHERE user_id = ?", (user_id,)
        ).fetchone()
    return dict(row) if row else dict(DEFAULTS)


def save_settings(db: Database, user_id: int, values: dict) -> dict:
    """설정을 검사해서 저장하고 저장된 값을 돌려준다. 범위를 벗어나면 ValueError."""
    merged = {**get_settings(db, user_id), **values}
    for key, (low, high) in LIMITS.items():
        merged[key] = int(merged[key])
        if not low <= merged[key] <= high:
            raise ValueError(f"{key}는 {low}~{high} 사이여야 합니다.")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO settings (user_id, daily_size, review_ratio, quiz_size, quiz_mode, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (user_id) DO UPDATE SET daily_size = excluded.daily_size,"
            " review_ratio = excluded.review_ratio, quiz_size = excluded.quiz_size, quiz_mode = excluded.quiz_mode,"
            " updated_at = excluded.updated_at",
            (user_id, merged["daily_size"], merged["review_ratio"], merged["quiz_size"], merged["quiz_mode"], now_text()),
        )
    return merged


def review_count(settings: dict) -> int:
    """하루에 섞을 복습 단어 수: 하루 학습량 × 복습 비율 (반올림)."""
    return round(settings["daily_size"] * settings["review_ratio"] / 100)
