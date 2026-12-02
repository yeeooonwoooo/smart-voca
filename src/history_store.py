#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 암기·시험 이력 저장 (JSON Lines 누적), 기간별 조회
# 2026-12-02 - 저장소를 history.jsonl에서 SQLite study_log, quiz_items 테이블로 전환
#              (VOCA-FR-014 암기 이력, VOCA-FR-026 문항 이력, VOCA-FR-034 DB 이력으로 통계, 데이터 설계 v2.0 §3.7·3.9)
# 파일 위치: src/history_store.py
#
# read_history는 예전 이력 줄과 같은 모양의 dict 목록을 돌려준다. 결과·캘린더·보고서가 이 모양을 그대로 쓴다.
#   공부: {"event": "study", "date", "word"}
#   시험: {"event": "quiz", "date", "session", "kind", "type", "word", "prompt", "correct", "user_answer", "correct_answer"}

from __future__ import annotations

from datetime import date

from config import now_text
from db import Database

EVENT_STUDY = "study"
EVENT_QUIZ = "quiz"
ACTION_STUDY = "study"
ACTION_KNOWN = "known"
ACTION_UNKNOWN = "unknown"


def record_study(db: Database, user_id: int, day: date, day_number: int, word_keys: list[str]) -> None:
    """공부 완료: 그날의 단어마다 암기 이력 한 줄씩 남긴다 (INV-04는 호출한 쪽의 study_done 가드로 지킨다)."""
    _log(db, user_id, day, day_number, word_keys, ACTION_STUDY)


def record_known(db: Database, user_id: int, day: date, day_number: int, word_key: str, known: bool) -> None:
    """'외웠어요' 표시·해제를 암기 이력에 남긴다."""
    _log(db, user_id, day, day_number, [word_key], ACTION_KNOWN if known else ACTION_UNKNOWN)


def read_history(db: Database, user_id: int) -> list[dict]:
    """한 사용자의 이력 전체를 시간 순서로 돌려준다. 시험은 끝까지 푼 회차의 문항만 넣는다 (중단한 시험 제외)."""
    records: list[tuple[str, dict]] = []
    with db.connect() as conn:
        for row in conn.execute(
            "SELECT day, english, created_at FROM study_log WHERE user_id = ? AND action = ? ORDER BY id",
            (user_id, ACTION_STUDY),
        ):
            records.append((row["created_at"], {"event": EVENT_STUDY, "date": row["day"], "word": row["english"]}))
        for row in conn.execute(
            "SELECT s.id AS session, s.day, s.kind, i.qtype, i.english, i.prompt, i.is_correct, i.user_answer,"
            " i.correct_answer, i.answered_at FROM quiz_items i JOIN quiz_sessions s ON s.id = i.session_id"
            " WHERE i.user_id = ? AND s.finished_at IS NOT NULL ORDER BY s.started_at, i.position",
            (user_id,),
        ):
            records.append(
                (
                    row["answered_at"],
                    {
                        "event": EVENT_QUIZ,
                        "date": row["day"],
                        "session": row["session"],
                        "kind": row["kind"],
                        "type": row["qtype"],
                        "word": row["english"],
                        "prompt": row["prompt"],
                        "correct": bool(row["is_correct"]),
                        "user_answer": row["user_answer"],
                        "correct_answer": row["correct_answer"],
                    },
                )
            )
    # 같은 시각이면 원래 순서를 지킨다 (sort는 안정 정렬)
    records.sort(key=lambda item: item[0])
    return [record for _, record in records]


def wrong_counts(db: Database, user_id: int) -> dict[str, int]:
    """단어별 틀린 횟수 (끝까지 푼 시험만, 지금 단어장에 있는 단어만). 키는 영어 키(casefold).

    복습 단어 고르기(VOCA-FR-013)와 자주 틀리는 단어 통계(VOCA-FR-033)가 같이 쓴다.
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT w.english_key, COUNT(*) AS wrong FROM quiz_items i"
            " JOIN quiz_sessions s ON s.id = i.session_id JOIN words w ON w.id = i.word_id"
            " WHERE i.user_id = ? AND i.is_correct = 0 AND s.finished_at IS NOT NULL GROUP BY w.english_key",
            (user_id,),
        ).fetchall()
    return {row["english_key"]: row["wrong"] for row in rows}


def last_seen_days(db: Database, user_id: int) -> dict[str, date]:
    """단어별로 마지막으로 본 날 (오늘의 단어로 받은 날, 시험에 나온 날 중 늦은 날). 한 번도 안 본 단어는 없다.

    가중치 출제(VOCA-FR-022)에서 '안 본 단어'와 '오래된 단어'를 가리는 데 쓴다.
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT english_key, MAX(day) AS last_day FROM ("
            " SELECT w.english_key, d.day FROM study_day_words d JOIN words w ON w.id = d.word_id WHERE d.user_id = ?"
            " UNION ALL"
            " SELECT w.english_key, s.day FROM quiz_items i JOIN quiz_sessions s ON s.id = i.session_id"
            " JOIN words w ON w.id = i.word_id WHERE i.user_id = ?"
            ") GROUP BY english_key",
            (user_id, user_id),
        ).fetchall()
    return {row["english_key"]: date.fromisoformat(row["last_day"]) for row in rows}


def filter_period(records: list[dict], start: date, end: date) -> list[dict]:
    """시작일과 종료일(포함)에 해당하는 이력만 남긴다."""
    start_text, end_text = start.isoformat(), end.isoformat()
    return [record for record in records if start_text <= record["date"] <= end_text]


def _log(db: Database, user_id: int, day: date, day_number: int, word_keys: list[str], action: str) -> None:
    created = now_text()
    with db.connect() as conn:
        found = {
            row["english_key"]: (row["id"], row["english"])
            for row in conn.execute(
                f"SELECT id, english_key, english FROM words WHERE english_key IN ({','.join('?' * len(word_keys))})",
                word_keys,
            )
        } if word_keys else {}
        conn.executemany(
            "INSERT INTO study_log (user_id, word_id, english, day, day_number, action, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(user_id, *found[key], day.isoformat(), day_number, action, created) for key in word_keys if key in found],
        )
