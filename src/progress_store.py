#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 진도 파일(날짜별 오늘의 단어, 외운 단어, 공부 완료, 시험 완료, 출제 순환 상태) 읽기·쓰기 (ADR-02)
# 2026-12-02 - 저장소를 progress.json에서 SQLite 테이블로 전환 (VOCA-NFR-002, VOCA-FR-011, 데이터 설계 v2.0 §3.3~3.6)
# 파일 위치: src/progress_store.py
#
# 진도 구조(state)는 예전 JSON과 같은 모양을 유지한다. 오늘의 단어 선택(daily.py)과 화면 로직이 이 모양을 쓰기 때문이다.
#   {"start_date": "2026-12-02" | None,
#    "shown": ["abandon", ...],                       ← study_cycle
#    "days": {"2026-12-02": {"words": [...],          ← study_day_words (position 순서)
#                            "known": [...],          ← study_day_words.known
#                            "review": [...],         ← study_day_words.is_review (복습으로 섞은 단어, VOCA-FR-013)
#                            "study_done": bool,      ← study_days.study_done
#                            "quiz_done": ["daily"],  ← quiz_sessions.finished_at에서 계산 (읽기 전용)
#                            "day_number": 1}}}       ← study_days.day_number (n일차)
# 단어는 영어 키(casefold)로 다루고, 테이블에는 words.id로 저장한다.

from __future__ import annotations

from datetime import date

from db import Database


def empty_state() -> dict:
    """진도 상태의 기본 형태. start_date는 첫 공부일이며 주간 시험 주기의 기준이다."""
    return {"start_date": None, "shown": [], "days": {}}


def new_day() -> dict:
    return {"words": [], "study_done": False, "quiz_done": [], "known": [], "review": [], "day_number": None}


def read_state(db: Database, user_id: int) -> dict:
    """한 사용자의 진도를 테이블에서 모아 돌려준다. 기록이 없으면 빈 상태."""
    state = empty_state()
    with db.connect() as conn:
        row = conn.execute("SELECT start_date FROM study_progress WHERE user_id = ?", (user_id,)).fetchone()
        if row:
            state["start_date"] = row["start_date"]
        state["shown"] = [
            row["english_key"]
            for row in conn.execute(
                "SELECT w.english_key FROM study_cycle c JOIN words w ON w.id = c.word_id"
                " WHERE c.user_id = ? ORDER BY c.seq",
                (user_id,),
            )
        ]
        for row in conn.execute(
            "SELECT day, day_number, study_done FROM study_days WHERE user_id = ? ORDER BY day", (user_id,)
        ):
            record = new_day()
            record["study_done"] = bool(row["study_done"])
            record["day_number"] = row["day_number"]
            state["days"][row["day"]] = record
        for row in conn.execute(
            "SELECT d.day, w.english_key, d.known, d.is_review FROM study_day_words d JOIN words w ON w.id = d.word_id"
            " WHERE d.user_id = ? ORDER BY d.day, d.position",
            (user_id,),
        ):
            record = state["days"].setdefault(row["day"], new_day())
            record["words"].append(row["english_key"])
            if row["known"]:
                record["known"].append(row["english_key"])
            if row["is_review"]:
                record["review"].append(row["english_key"])
        # 시험 완료는 끝까지 푼 회차(finished_at)로 계산한다. 같은 종류는 한 번만 (INV-03)
        for row in conn.execute(
            "SELECT day, kind, MIN(finished_at) AS first_done FROM quiz_sessions"
            " WHERE user_id = ? AND finished_at IS NOT NULL GROUP BY day, kind ORDER BY day, first_done",
            (user_id,),
        ):
            state["days"].setdefault(row["day"], new_day())["quiz_done"].append(row["kind"])
    return state


def write_state(db: Database, user_id: int, state: dict) -> None:
    """바뀐 부분만 테이블에 반영한다. quiz_done은 시험 회차 테이블이 기준이라 여기서 쓰지 않는다.

    - 그날의 단어는 처음 정해질 때 한 번만 넣는다 (INV-01: 정해진 목록은 바뀌지 않는다).
    - 외웠어요(known)와 공부 완료(study_done)는 값이 달라졌을 때만 고친다.
    """
    saved = read_state(db, user_id)
    with db.connect() as conn:
        ids = {row["english_key"]: row["id"] for row in conn.execute("SELECT id, english_key FROM words")}

        if state["start_date"] != saved["start_date"] or not _has_progress_row(conn, user_id):
            conn.execute(
                "INSERT INTO study_progress (user_id, start_date) VALUES (?, ?)"
                " ON CONFLICT (user_id) DO UPDATE SET start_date = excluded.start_date",
                (user_id, state["start_date"]),
            )

        if list(state["shown"]) != saved["shown"]:
            # 한 바퀴를 다 쓰면 목록이 비워지므로, 바뀌었을 때는 통째로 다시 쓴다
            conn.execute("DELETE FROM study_cycle WHERE user_id = ?", (user_id,))
            conn.executemany(
                "INSERT OR IGNORE INTO study_cycle (user_id, word_id, seq) VALUES (?, ?, ?)",
                [(user_id, ids[key], seq) for seq, key in enumerate(state["shown"]) if key in ids],
            )

        next_number = conn.execute(
            "SELECT COALESCE(MAX(day_number), 0) + 1 FROM study_days WHERE user_id = ?", (user_id,)
        ).fetchone()[0]
        for day, record in sorted(state["days"].items()):
            before = saved["days"].get(day)
            exists = before is not None and before.get("day_number") is not None
            if not exists:
                conn.execute(
                    "INSERT INTO study_days (user_id, day, day_number, study_done) VALUES (?, ?, ?, ?)",
                    (user_id, day, next_number, int(bool(record.get("study_done")))),
                )
                record["day_number"] = next_number
                next_number += 1
                before = new_day()
            elif bool(record.get("study_done")) != before["study_done"]:
                conn.execute(
                    "UPDATE study_days SET study_done = ? WHERE user_id = ? AND day = ?",
                    (int(bool(record.get("study_done"))), user_id, day),
                )

            known = set(record.get("known", []))
            review = set(record.get("review", []))
            if record["words"] and not before["words"]:
                conn.executemany(
                    "INSERT OR IGNORE INTO study_day_words (user_id, day, word_id, position, known, is_review)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    [(user_id, day, ids[key], position, int(key in known), int(key in review))
                     for position, key in enumerate(record["words"]) if key in ids],
                )
            elif known != set(before["known"]):
                for key in set(before["words"]):
                    if key in ids:
                        conn.execute(
                            "UPDATE study_day_words SET known = ? WHERE user_id = ? AND day = ? AND word_id = ?",
                            (int(key in known), user_id, day, ids[key]),
                        )


def day_record(state: dict, day: date) -> dict:
    """그날의 기록. 없으면 만들어서 돌려준다 (호출한 쪽에서 write_state로 저장해야 한다)."""
    key = day.isoformat()
    if key not in state["days"]:
        state["days"][key] = new_day()
    return state["days"][key]


def get_day(state: dict, day: date) -> dict | None:
    """그날의 기록이 있으면 돌려주고, 없으면 None을 돌려준다. 새로 만들지 않는다."""
    return state["days"].get(day.isoformat())


def day_number_for(state: dict, day: date) -> int:
    """그날이 몇 일차인지. 아직 저장되지 않은 날이면 다음 일차 번호를 돌려준다."""
    record = get_day(state, day)
    if record and record.get("day_number"):
        return record["day_number"]
    numbers = [item["day_number"] for item in state["days"].values() if item.get("day_number")]
    return (max(numbers) if numbers else 0) + 1


def _has_progress_row(conn, user_id: int) -> bool:
    return conn.execute("SELECT EXISTS (SELECT 1 FROM study_progress WHERE user_id = ?)", (user_id,)).fetchone()[0] == 1
