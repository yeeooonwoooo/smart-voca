#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - 스마트보카 - 학습 진척 통계를 DB 이력에서 SQL로 계산 (VOCA-FR-031~034)
# 2026-12-07 - 학습 며칠째·연속 학습일(learning_days), 오답노트 목록(wrong_note) 추가
# 2026-12-08 - 지금까지 배운 단어 목록(learned_words): 기출 단어장이 전체 2000개 대신 이것만 보여 준다
# 파일 위치: src/stats_store.py
#
# 화면에 값을 직접 쓰지 않고 study_days, study_day_words, quiz_sessions, quiz_items 테이블에서 계산한다 (VOCA-FR-034).
# 시험 통계는 끝까지 푼 회차(finished_at)만 센다.

from __future__ import annotations

from datetime import date, timedelta

from db import Database

REVIEWED = "검토 완료"
TOP_WRONG_CHOICES = (5, 10, 20)


def current_day_number(db: Database, user_id: int) -> int | None:
    """지금까지 공부한 마지막 일차 (VOCA-FR-031). 공부한 날이 없으면 None."""
    with db.connect() as conn:
        return conn.execute("SELECT MAX(day_number) FROM study_days WHERE user_id = ?", (user_id,)).fetchone()[0]


def learning_days(db: Database, user_id: int, today: date) -> dict:
    """학습 며칠째인지와 연속 학습일 (VOCA-FR-035 후보).

    - since: 첫 공부일(study_progress.start_date)부터 오늘까지 며칠째인지 (첫날이 1일째). 시작 전이면 None.
    - studied: 실제로 공부한 날 수. '공부 완료'를 눌렀거나 시험을 끝까지 푼 날만 센다.
    - streak: 오늘(아직 안 했으면 어제)부터 거꾸로 하루도 빠짐없이 공부한 날 수.
    '현재 일차'(오늘의 단어를 받은 날 번호)와 달리 쉬는 날도 날짜로 센다.
    """
    with db.connect() as conn:
        row = conn.execute("SELECT start_date FROM study_progress WHERE user_id = ?", (user_id,)).fetchone()
        active = {
            item[0]
            for item in conn.execute(
                "SELECT day FROM study_days WHERE user_id = ? AND study_done = 1"
                " UNION SELECT day FROM quiz_sessions WHERE user_id = ? AND finished_at IS NOT NULL",
                (user_id, user_id),
            )
        }
    start = date.fromisoformat(row["start_date"]) if row and row["start_date"] else None
    since = (today - start).days + 1 if start and start <= today else None
    cursor = today if today.isoformat() in active else today - timedelta(days=1)
    streak = 0
    while cursor.isoformat() in active:
        streak += 1
        cursor -= timedelta(days=1)
    # 홈의 달력 띠: 오늘까지 최근 7일, 공부한 날 표시 (2026-12-07 라일락 디자인)
    week = [
        {"date": day.isoformat(), "day": day.day, "studied": day.isoformat() in active, "today": day == today,
         "weekday": "월화수목금토일"[day.weekday()]}
        for day in (today - timedelta(days=offset) for offset in range(6, -1, -1))
    ]
    return {
        "week": week,
        "since": since,
        "start_date": start.isoformat() if start else None,
        "studied": len(active),
        "streak": streak,
        "today_done": today.isoformat() in active,
    }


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


def learned_words(db: Database, user_id: int, today: date) -> list[dict]:
    """지금까지 '오늘의 단어'로 받은 단어 (오늘 포함, 같은 단어는 한 번만).

    단어마다 처음 배운 날과 그날의 일차, 외웠어요 표시 여부(어느 날이든 한 번이라도)를 돌려준다.
    정렬: 최근에 배운 단어 먼저, 같은 날 안에서는 그날 목록 순서.
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT w.english_key, MIN(dw.day) AS first_day, MIN(sd.day_number) AS day_number,"
            " MAX(dw.known) AS known, MIN(dw.position) AS position"
            " FROM study_day_words dw"
            " JOIN study_days sd ON sd.user_id = dw.user_id AND sd.day = dw.day"
            " JOIN words w ON w.id = dw.word_id"
            " WHERE dw.user_id = ? AND dw.day <= ?"
            " GROUP BY w.id ORDER BY first_day DESC, position",
            (user_id, today.isoformat()),
        ).fetchall()
    return [
        {"key": row["english_key"], "first_day": row["first_day"], "day_number": row["day_number"],
         "known": bool(row["known"])}
        for row in rows
    ]


def wrong_note(db: Database, user_id: int) -> list[dict]:
    """오답노트: 시험에서 한 번이라도 틀린 단어 (VOCA-FR-074 후보). 끝까지 푼 시험만, 지금 단어장에 있는 단어만.

    단어마다 틀린 횟수, 푼 횟수, 마지막으로 틀린 날, 가장 최근 결과(맞혔는지)를 돌려준다.
    resolved는 가장 최근에 다시 나왔을 때 맞힌 단어다. 오답 다시 풀기는 아직 못 맞힌 단어를 먼저 낸다.
    정렬: 아직 못 맞힌 단어 먼저, 그다음 마지막으로 틀린 날이 늦은 순, 틀린 횟수가 많은 순.
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT w.english, w.english_key, w.meanings, w.review_status,"
            " SUM(1 - i.is_correct) AS wrong, COUNT(*) AS attempts,"
            " MAX(CASE WHEN i.is_correct = 0 THEN s.day END) AS last_wrong,"
            " (SELECT i2.is_correct FROM quiz_items i2 JOIN quiz_sessions s2 ON s2.id = i2.session_id"
            "   WHERE i2.user_id = i.user_id AND i2.word_id = w.id AND s2.finished_at IS NOT NULL"
            "   ORDER BY i2.answered_at DESC, i2.id DESC LIMIT 1) AS last_correct"
            " FROM quiz_items i JOIN quiz_sessions s ON s.id = i.session_id JOIN words w ON w.id = i.word_id"
            " WHERE i.user_id = ? AND s.finished_at IS NOT NULL"
            " GROUP BY w.id HAVING wrong > 0",
            (user_id,),
        ).fetchall()
    note = [
        {"english": row["english"], "key": row["english_key"],
         "meaning": ", ".join(part for part in row["meanings"].split("/") if part),
         "reviewed": row["review_status"] == REVIEWED,
         "wrong": row["wrong"], "attempts": row["attempts"], "last_wrong": row["last_wrong"],
         "resolved": bool(row["last_correct"])}
        for row in rows
    ]
    note.sort(key=lambda item: (item["resolved"], -date.fromisoformat(item["last_wrong"]).toordinal(), -item["wrong"],
                               item["english"].casefold()))
    return note


def leaderboard(db: Database, viewer_id: int) -> list[dict]:
    """순위표 (VOCA-FR-051): 이력을 공개한 계정과 나. 암기한 단어가 많은 순, 같으면 정답률이 높은 순.

    값은 모두 DB 이력에서 계산한다 (VOCA-FR-034). 공개하지 않은 다른 계정은 넣지 않는다 (VOCA-FR-052).
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT u.id, u.username, u.display_name, u.is_public, u.avatar_color, u.avatar_text, u.bio,"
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
         "is_public": bool(row["is_public"]), "avatar_color": row["avatar_color"], "avatar_text": row["avatar_text"], "bio": row["bio"], "current_day": row["current_day"] or 0, "memorized": row["memorized"],
         "quizzes": row["quizzes"], "rate": round(row["correct"] * 100 / row["total"]) if row["total"] else None}
        for row in rows
    ]
    board.sort(key=lambda item: (-item["memorized"], -(item["rate"] or 0), item["username"]))
    for rank, item in enumerate(board, start=1):
        item["rank"] = rank
    return board
