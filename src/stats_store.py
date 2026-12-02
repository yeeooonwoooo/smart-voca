#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - 스마트보카 - 학습 진척 통계를 DB 이력에서 SQL로 계산 (VOCA-FR-031~034)
# 파일 위치: src/stats_store.py
#
# 화면에 값을 직접 쓰지 않고 study_days, study_day_words, quiz_sessions, quiz_items 테이블에서 계산한다 (VOCA-FR-034).
# 시험 통계는 끝까지 푼 회차(finished_at)만 센다.

from __future__ import annotations

from db import Database

REVIEWED = "검토 완료"
TOP_WRONG_CHOICES = (5, 10, 20)


def current_day_number(db: Database, user_id: int) -> int | None:
    """지금까지 공부한 마지막 일차 (VOCA-FR-031). 공부한 날이 없으면 None."""
    with db.connect() as conn:
        return conn.execute("SELECT MAX(day_number) FROM study_days WHERE user_id = ?", (user_id,)).fetchone()[0]


def memorized_progress(db: Database, user_id: int) -> dict:
    """암기한 단어 수 / 전체 (VOCA-FR-031).

    암기한 단어: 오늘의 단어에서 '외웠어요'로 표시해 둔 단어(날짜가 달라도 한 번으로 센다).
    전체: 출제 대상인 검토 완료 단어 수.
    """
    with db.connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM words WHERE review_status = ?", (REVIEWED,)).fetchone()[0]
        memorized = conn.execute(
            "SELECT COUNT(DISTINCT d.word_id) FROM study_day_words d JOIN words w ON w.id = d.word_id"
            " WHERE d.user_id = ? AND d.known = 1 AND w.review_status = ?",
            (user_id, REVIEWED),
        ).fetchone()[0]
    return {"memorized": memorized, "total": total, "rate": round(memorized * 100 / total) if total else 0}


def session_trend(db: Database, user_id: int, limit: int = 30) -> list[dict]:
    """회차별 정답률 (VOCA-FR-032). 끝까지 푼 회차를 푼 순서대로, 최근 limit개. number는 전체 회차 번호."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT day, kind, correct, total, finished_at FROM quiz_sessions"
            " WHERE user_id = ? AND finished_at IS NOT NULL ORDER BY finished_at",
            (user_id,),
        ).fetchall()
    trend = [
        {"number": index + 1, "date": row["day"], "kind": row["kind"], "correct": row["correct"], "total": row["total"],
         "rate": round(row["correct"] * 100 / row["total"]) if row["total"] else 0}
        for index, row in enumerate(rows)
    ]
    return trend[-limit:]


def daily_trend(db: Database, user_id: int, limit: int = 30) -> list[dict]:
    """날짜별 정답률 (VOCA-FR-032). 그날 끝까지 푼 회차의 문항을 모두 합쳐 계산, 최근 limit일."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT day, COUNT(*) AS sessions, SUM(correct) AS correct, SUM(total) AS total FROM quiz_sessions"
            " WHERE user_id = ? AND finished_at IS NOT NULL GROUP BY day ORDER BY day",
            (user_id,),
        ).fetchall()
    trend = [
        {"date": row["day"], "sessions": row["sessions"], "correct": row["correct"], "total": row["total"],
         "rate": round(row["correct"] * 100 / row["total"]) if row["total"] else 0}
        for row in rows
    ]
    return trend[-limit:]


def top_wrong_words(db: Database, user_id: int, limit: int = 10) -> list[dict]:
    """자주 틀리는 단어 상위 limit개 (VOCA-FR-033). 틀린 횟수가 많은 순, 같으면 정답률이 낮은 순.

    단어를 지워도 기록의 표제어(quiz_items.english)로 센다. 뜻은 지금 단어장에 있으면 붙인다.
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT i.english, SUM(1 - i.is_correct) AS wrong, COUNT(*) AS attempts, MAX(w.meanings) AS meanings"
            " FROM quiz_items i JOIN quiz_sessions s ON s.id = i.session_id"
            " LEFT JOIN words w ON w.id = i.word_id"
            " WHERE i.user_id = ? AND s.finished_at IS NOT NULL"
            " GROUP BY LOWER(i.english) HAVING wrong > 0"
            " ORDER BY wrong DESC, CAST(wrong AS REAL) / attempts DESC, LOWER(i.english) LIMIT ?",
            (user_id, limit),
        ).fetchall()
    return [
        {"english": row["english"], "wrong": row["wrong"], "attempts": row["attempts"],
         "meaning": ", ".join(part for part in (row["meanings"] or "").split("/") if part),
         "rate": round((row["attempts"] - row["wrong"]) * 100 / row["attempts"])}
        for row in rows
    ]


def leaderboard(db: Database, viewer_id: int) -> list[dict]:
    """순위표 (VOCA-FR-051): 이력을 공개한 계정과 나. 암기한 단어가 많은 순, 같으면 정답률이 높은 순.

    값은 모두 DB 이력에서 계산한다 (VOCA-FR-034). 공개하지 않은 다른 계정은 넣지 않는다 (VOCA-FR-052).
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT u.id, u.username, u.display_name, u.is_public,"
            " (SELECT MAX(day_number) FROM study_days d WHERE d.user_id = u.id) AS current_day,"
            " (SELECT COUNT(DISTINCT dw.word_id) FROM study_day_words dw JOIN words w ON w.id = dw.word_id"
            "   WHERE dw.user_id = u.id AND dw.known = 1 AND w.review_status = ?) AS memorized,"
            " (SELECT COUNT(*) FROM quiz_sessions s WHERE s.user_id = u.id AND s.finished_at IS NOT NULL) AS quizzes,"
            " (SELECT SUM(correct) FROM quiz_sessions s WHERE s.user_id = u.id AND s.finished_at IS NOT NULL) AS correct,"
            " (SELECT SUM(total) FROM quiz_sessions s WHERE s.user_id = u.id AND s.finished_at IS NOT NULL) AS total"
            " FROM users u WHERE u.is_public = 1 OR u.id = ?",
            (REVIEWED, viewer_id),
        ).fetchall()
    board = [
        {"username": row["username"], "display_name": row["display_name"], "is_me": row["id"] == viewer_id,
         "is_public": bool(row["is_public"]), "current_day": row["current_day"] or 0, "memorized": row["memorized"],
         "quizzes": row["quizzes"], "rate": round(row["correct"] * 100 / row["total"]) if row["total"] else None}
        for row in rows
    ]
    board.sort(key=lambda item: (-item["memorized"], -(item["rate"] or 0), item["username"]))
    for rank, item in enumerate(board, start=1):
        item["rank"] = rank
    return board
