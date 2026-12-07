#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - 스마트보카 - SQLite 연결과 스키마 생성, 단어장 최초 적재 (VOCA-NFR-002, VOCA-NFR-003)
# 파일 위치: src/db.py
#
# 테이블 정의는 docs/설계_261202_데이터 설계 v2.0.md §3과 같다.
# 앱이 시작될 때 Database.init()이 CREATE TABLE IF NOT EXISTS로 테이블을 만들어서, 빈 DB에서도 시작할 수 있다.
# 2026-12-02 v2 - study_log에 english를 두고 word_id는 단어 삭제 시 NULL로 (단어를 지워도 암기 이력은 남게, VOCA-FR-002)
# 2026-12-02 v3 - study_day_words.is_review: 그날 단어 중 복습으로 섞은 단어 표시 (VOCA-FR-013)
# 2026-12-08 v7 - password_reset_requests에 code_hash·approved_at·used_at·attempts: 요청 코드로 본인이 새 비밀번호를 정한다 (_migrate_v6_to_v7)
# 2026-12-08 v6 - password_reset_requests: 비밀번호 초기화 요청 (사용자가 요청 → 관리자가 초기화). 새 테이블이라 CREATE IF NOT EXISTS로 올라간다
# 2026-12-08 v5 - users.avatar_color, avatar_text, bio: 프로필 꾸미기 (아바타 색·글자, 한 줄 소개). 예전 DB는 _migrate_v4_to_v5가 열을 더한다
# 2026-12-07 v4 - starred_words: 사람마다 별표한 단어 (어렵거나 중요한 단어 따로 보기). 새 테이블이라 CREATE IF NOT EXISTS만으로 올라간다

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_VERSION = 7

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    is_public INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    avatar_color TEXT NOT NULL DEFAULT 'lime',
    avatar_text TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS words (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    english TEXT NOT NULL,
    english_key TEXT NOT NULL UNIQUE,
    meanings TEXT NOT NULL,
    pronunciation TEXT NOT NULL DEFAULT '',
    example TEXT NOT NULL DEFAULT '',
    review_status TEXT NOT NULL DEFAULT '미검토',
    position INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS study_progress (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    start_date TEXT
);
CREATE TABLE IF NOT EXISTS study_cycle (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    PRIMARY KEY (user_id, word_id)
);
CREATE TABLE IF NOT EXISTS study_days (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    study_done INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day)
);
CREATE TABLE IF NOT EXISTS study_day_words (
    user_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    known INTEGER NOT NULL DEFAULT 0,
    is_review INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day, word_id),
    FOREIGN KEY (user_id, day) REFERENCES study_days(user_id, day) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS study_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    word_id INTEGER REFERENCES words(id) ON DELETE SET NULL,
    english TEXT NOT NULL,
    day TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('study', 'known', 'unknown')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quiz_sessions (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    mode TEXT NOT NULL,
    total INTEGER NOT NULL,
    answered INTEGER NOT NULL DEFAULT 0,
    correct INTEGER NOT NULL DEFAULT 0,
    progress_json TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS quiz_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES quiz_sessions(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    word_id INTEGER REFERENCES words(id) ON DELETE SET NULL,
    english TEXT NOT NULL,
    qtype TEXT NOT NULL,
    prompt TEXT NOT NULL,
    user_answer TEXT NOT NULL,
    correct_answer TEXT NOT NULL,
    is_correct INTEGER NOT NULL,
    answered_at TEXT NOT NULL,
    UNIQUE (session_id, position)
);
CREATE TABLE IF NOT EXISTS settings (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    daily_size INTEGER NOT NULL DEFAULT 30,
    review_ratio INTEGER NOT NULL DEFAULT 20,
    quiz_size INTEGER NOT NULL DEFAULT 20,
    quiz_mode TEXT NOT NULL DEFAULT 'mixed',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS starred_words (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, word_id)
);
CREATE TABLE IF NOT EXISTS password_reset_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    handled_at TEXT,
    code_hash TEXT NOT NULL DEFAULT '',
    approved_at TEXT,
    used_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_quiz_items_user_word ON quiz_items (user_id, word_id);
CREATE INDEX IF NOT EXISTS idx_quiz_sessions_user_day ON quiz_sessions (user_id, day);
CREATE INDEX IF NOT EXISTS idx_study_log_user_day ON study_log (user_id, day);
"""

TABLES = (
    "users", "words", "study_progress", "study_cycle", "study_days",
    "study_day_words", "study_log", "quiz_sessions", "quiz_items", "settings", "starred_words", "password_reset_requests",
)


class Database:
    """SQLite 파일 하나. 요청마다 connect()로 연결을 열고, 블록이 끝나면 커밋하고 닫는다.

    연결을 오래 들고 있지 않는 이유: gunicorn 스레드 여러 개가 동시에 들어와도 연결을 나눠 쓰지 않게 하려고.
    """

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def init(self) -> None:
        """폴더와 테이블을 만든다. 이미 있으면 그대로 두고, 예전 버전 스키마면 고친다 (VOCA-NFR-003)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version == 1:
                _migrate_v1_to_v2(conn)
            if 1 <= version < 3:
                _migrate_v2_to_v3(conn)
            if 1 <= version < 5:
                _migrate_v4_to_v5(conn)
            if 6 <= version < 7:
                _migrate_v6_to_v7(conn)
            conn.executescript(SCHEMA)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """연결 하나를 열어 준다. 블록이 정상으로 끝나면 커밋, 예외가 나면 롤백한다 (INV-06)."""
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def table_names(self) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall()
        return sorted(row["name"] for row in rows)


def _migrate_v1_to_v2(conn: sqlite3.Connection) -> None:
    """v1 study_log(word_id NOT NULL, english 없음)를 v2 모양으로 옮긴다. 기존 행은 그대로 보존한다."""
    columns = [row[1] for row in conn.execute("PRAGMA table_info(study_log)")]
    if "english" in columns:
        return
    conn.execute("ALTER TABLE study_log RENAME TO study_log_v1")
    conn.execute(SCHEMA.split("CREATE TABLE IF NOT EXISTS study_log", 1)[1].split(";", 1)[0].join(
        ["CREATE TABLE study_log", ""]))
    conn.execute(
        "INSERT INTO study_log (id, user_id, word_id, english, day, day_number, action, created_at)"
        " SELECT l.id, l.user_id, l.word_id, COALESCE(w.english, ''), l.day, l.day_number, l.action, l.created_at"
        " FROM study_log_v1 l LEFT JOIN words w ON w.id = l.word_id"
    )
    conn.execute("DROP TABLE study_log_v1")


def _migrate_v6_to_v7(conn: sqlite3.Connection) -> None:
    """초기화 요청 표에 요청 코드·승인·사용·시도 횟수 열을 더한다 (v6 표가 있을 때만)."""
    columns = [row[1] for row in conn.execute("PRAGMA table_info(password_reset_requests)")]
    for name, ddl in (("code_hash", "TEXT NOT NULL DEFAULT ''"), ("approved_at", "TEXT"), ("used_at", "TEXT"),
                      ("attempts", "INTEGER NOT NULL DEFAULT 0")):
        if columns and name not in columns:
            conn.execute(f"ALTER TABLE password_reset_requests ADD COLUMN {name} {ddl}")


def _migrate_v4_to_v5(conn: sqlite3.Connection) -> None:
    """users에 프로필 열(아바타 색·글자, 한 줄 소개)을 더한다. 이미 있으면 건너뛴다."""
    columns = [row[1] for row in conn.execute("PRAGMA table_info(users)")]
    for name, ddl in (("avatar_color", "TEXT NOT NULL DEFAULT 'lime'"), ("avatar_text", "TEXT NOT NULL DEFAULT ''"),
                      ("bio", "TEXT NOT NULL DEFAULT ''")):
        if name not in columns:
            conn.execute(f"ALTER TABLE users ADD COLUMN {name} {ddl}")


def _migrate_v2_to_v3(conn: sqlite3.Connection) -> None:
    """study_day_words에 is_review 열을 더한다. 기존 날의 단어는 모두 새 단어(0)로 본다."""
    columns = [row[1] for row in conn.execute("PRAGMA table_info(study_day_words)")]
    if "is_review" not in columns:
        conn.execute("ALTER TABLE study_day_words ADD COLUMN is_review INTEGER NOT NULL DEFAULT 0")
