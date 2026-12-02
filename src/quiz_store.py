#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - 스마트보카 - 시험 회차와 문항 이력 저장 (VOCA-FR-026, 데이터 설계 v2.0 §3.8·3.9, ADR-11 재검토)
# 파일 위치: src/quiz_store.py
#
# 진행 중인 시험을 서버 메모리 대신 quiz_sessions 테이블에 둔다. 그래서 서버를 다시 켜거나
# gunicorn 워커가 여러 개여도 같은 시험을 이어서 풀 수 있다.
# progress_json에는 문항 목록(Question), 단어별 실제 뜻, 틀린 문항 요약을 담는다.
# 답한 문항은 한 개씩 quiz_items에 추가한다 (INV-05: 이력은 추가만).

from __future__ import annotations

import json
import uuid
from dataclasses import asdict
from datetime import date

from config import now_text
from db import Database
from quiz import Question


def create_session(
    db: Database, user_id: int, day: date, kind: str, mode: str, questions: list[Question], meanings: dict[str, str]
) -> str:
    """새 시험 회차를 만들고 id를 돌려준다."""
    session_id = uuid.uuid4().hex
    progress = {"questions": [asdict(question) for question in questions], "meanings": meanings, "wrong": []}
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO quiz_sessions (id, user_id, day, kind, mode, total, progress_json, started_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, user_id, day.isoformat(), kind, mode, len(questions),
             json.dumps(progress, ensure_ascii=False), now_text()),
        )
    return session_id


def load_session(db: Database, user_id: int, session_id: str) -> dict | None:
    """진행 상태를 읽는다. 다른 사람의 회차이거나 없으면 None."""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM quiz_sessions WHERE id = ? AND user_id = ?", (session_id, user_id)
        ).fetchone()
    if row is None:
        return None
    progress = json.loads(row["progress_json"])
    return {
        "id": row["id"],
        "kind": row["kind"],
        "mode": row["mode"],
        "date": date.fromisoformat(row["day"]),
        "questions": [Question(**item) for item in progress["questions"]],
        "meanings": progress["meanings"],
        "wrong": progress["wrong"],
        "index": row["answered"],
        "finished": row["finished_at"] is not None,
    }


def record_answer(
    db: Database, user_id: int, session: dict, question: Question, user_answer: str, correct: bool
) -> None:
    """답 한 개를 문항 이력에 추가하고 회차 진행 상태를 한 칸 넘긴다. 마지막 문항이면 끝난 시각을 적는다.

    같은 문항에 두 번 답이 들어오면(빠른 연속 클릭) answered 값이 맞지 않아 아무것도 바꾸지 않는다.
    """
    answered_at = now_text()
    position = session["index"]
    finished = position + 1 >= len(session["questions"])
    progress = {
        "questions": [asdict(item) for item in session["questions"]],
        "meanings": session["meanings"],
        "wrong": session["wrong"],
    }
    with db.connect() as conn:
        word = conn.execute("SELECT id FROM words WHERE english_key = ?", (question.word_key,)).fetchone()
        moved = conn.execute(
            "UPDATE quiz_sessions SET answered = answered + 1, correct = correct + ?, progress_json = ?,"
            " finished_at = ? WHERE id = ? AND user_id = ? AND answered = ?",
            (int(correct), json.dumps(progress, ensure_ascii=False), answered_at if finished else None,
             session["id"], user_id, position),
        ).rowcount
        if not moved:
            raise StaleAnswerError("이미 답한 문항입니다.")
        conn.execute(
            "INSERT INTO quiz_items (session_id, user_id, position, word_id, english, qtype, prompt, user_answer,"
            " correct_answer, is_correct, answered_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (session["id"], user_id, position, word["id"] if word else None, question.english, question.qtype,
             question.prompt, user_answer, question.correct_answer, int(correct), answered_at),
        )
    session["index"] = position + 1
    session["finished"] = finished


class StaleAnswerError(ValueError):
    """이미 넘어간 문항에 다시 답한 경우."""
