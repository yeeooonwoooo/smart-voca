#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-07 - 스마트보카 - 별표(어렵거나 중요한 단어) 저장과 조회 (VOCA-FR-071~073 후보)
# 파일 위치: src/star_store.py
#
# 별표는 사람마다 따로 단다. starred_words 테이블에 (user_id, word_id) 한 줄이 별표 하나다.
# 단어가 단어장에서 지워지면 별표도 같이 지워진다 (ON DELETE CASCADE).

from __future__ import annotations

from config import now_text
from db import Database


class StarError(ValueError):
    """별표를 달 수 없는 경우 (단어장에 없는 단어 등)."""


def starred_keys(db: Database, user_id: int) -> set[str]:
    """이 사용자가 별표한 단어의 영어 키(casefold) 집합. 화면에서 ★/☆를 고를 때 쓴다."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT w.english_key FROM starred_words s JOIN words w ON w.id = s.word_id WHERE s.user_id = ?",
            (user_id,),
        ).fetchall()
    return {row["english_key"] for row in rows}


def starred_order(db: Database, user_id: int) -> list[str]:
    """별표한 단어의 영어 키를 최근에 단 순서대로 돌려준다 (별표 단어장 목록 순서)."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT w.english_key FROM starred_words s JOIN words w ON w.id = s.word_id"
            " WHERE s.user_id = ? ORDER BY s.created_at DESC, s.rowid DESC",
            (user_id,),
        ).fetchall()
    return [row["english_key"] for row in rows]


def set_star(db: Database, user_id: int, english: str, starred: bool) -> int:
    """별표를 달거나 뗀다. 이미 그 상태면 아무 일도 하지 않는다. 바꾼 뒤 별표 단어 수를 돌려준다."""
    key = english.strip().casefold()
    with db.connect() as conn:
        row = conn.execute("SELECT id FROM words WHERE english_key = ?", (key,)).fetchone()
        if row is None:
            raise StarError("단어장에 없는 단어입니다.")
        if starred:
            conn.execute(
                "INSERT OR IGNORE INTO starred_words (user_id, word_id, created_at) VALUES (?, ?, ?)",
                (user_id, row["id"], now_text()),
            )
        else:
            conn.execute("DELETE FROM starred_words WHERE user_id = ? AND word_id = ?", (user_id, row["id"]))
        return conn.execute("SELECT COUNT(*) FROM starred_words WHERE user_id = ?", (user_id,)).fetchone()[0]
