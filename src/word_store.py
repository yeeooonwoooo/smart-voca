#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 단어장 CSV 읽기, 검토 상태 변경 (ADR-02, ADR-03, FR-01, FR-09)
# 2026-12-02 - 단어장 저장소를 CSV 파일에서 SQLite words 테이블로 전환. CSV는 최초 적재·일괄 등록용으로만 읽는다
#              (VOCA-NFR-002, VOCA-FR-001~004, 데이터 설계 v2.0 §3.2)
# 파일 위치: src/word_store.py

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from config import now_text
from db import Database

CSV_ENCODING = "utf-8-sig"
MEANING_SEPARATOR = "/"
STATUS_UNREVIEWED = "미검토"
STATUS_REVIEWED = "검토 완료"
STATUS_NEEDS_FIX = "수정 필요"
REVIEW_STATUSES = (STATUS_UNREVIEWED, STATUS_REVIEWED, STATUS_NEEDS_FIX)


class WordFileError(ValueError):
    """단어장 CSV 형식 오류. 메시지에 줄 번호를 넣는다."""


@dataclass
class Word:
    """단어 한 개. 발음기호가 아직 없으면 빈 문자열이다."""

    english: str
    meanings: list[str]
    pronunciation: str = ""
    example: str = ""
    review_status: str = STATUS_UNREVIEWED
    position: int = 0  # 단어장에서의 순서 (0부터)
    id: int = 0  # words 테이블의 id (CSV에서 막 읽은 단어는 0)

    @property
    def key(self) -> str:
        return self.english.casefold()

    @property
    def meaning_text(self) -> str:
        return ", ".join(self.meanings)

    @property
    def is_reviewed(self) -> bool:
        return self.review_status == STATUS_REVIEWED


def load_word_csv(path: Path | str) -> list[Word]:
    """단어장 CSV를 읽는다. english, meanings 열은 필수이고 나머지 열은 없어도 된다."""
    file_path = Path(path)
    rows = _read_rows(file_path)
    if not rows:
        raise WordFileError("단어장 파일이 비어 있습니다.")

    header = [cell.strip().lower() for cell in rows[0]]
    if "english" not in header or "meanings" not in header:
        raise WordFileError("첫 줄에 english, meanings 열이 있어야 합니다.")
    index = {name: header.index(name) for name in header}
    example_index = index.get("example1")

    words: list[Word] = []
    seen: set[str] = set()
    for line_number, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        english = _cell(row, index["english"])
        meanings = [part.strip() for part in _cell(row, index["meanings"]).split(MEANING_SEPARATOR) if part.strip()]
        status = _cell(row, index["review_status"]) if "review_status" in index else ""
        status = status or STATUS_UNREVIEWED

        if not english:
            raise WordFileError(f"{line_number}번째 줄: 영어 단어가 비어 있습니다.")
        if not meanings:
            raise WordFileError(f"{line_number}번째 줄: 한국어 뜻이 비어 있습니다. ({english})")
        if status not in REVIEW_STATUSES:
            raise WordFileError(f"{line_number}번째 줄: 검토 상태가 올바르지 않습니다. ({english}, {status})")
        key = english.casefold()
        if key in seen:
            raise WordFileError(f"{line_number}번째 줄: 중복된 단어입니다. ({english})")
        seen.add(key)

        words.append(
            Word(
                english=english,
                meanings=meanings,
                pronunciation=_cell(row, index["pronunciation"]) if "pronunciation" in index else "",
                example=_cell(row, example_index) if example_index is not None else "",
                review_status=status,
                position=len(words),
            )
        )
    return words


def list_words(db: Database) -> list[Word]:
    """단어장 전체를 단어장 순서대로 돌려준다."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, english, meanings, pronunciation, example, review_status FROM words ORDER BY position, id"
        ).fetchall()
    return [_row_to_word(row, index) for index, row in enumerate(rows)]


def count_words(db: Database) -> int:
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM words").fetchone()[0]


def import_words(db: Database, words: list[Word]) -> tuple[int, int]:
    """단어 목록을 단어장 끝에 넣는다. 같은 단어(대소문자 무시)가 이미 있으면 건너뛴다.

    (추가한 수, 건너뛴 수)를 돌려준다. 최초 적재와 CSV 일괄 등록(VOCA-FR-003)이 같이 쓴다.
    """
    added = skipped = 0
    created = now_text()
    with db.connect() as conn:
        position = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM words").fetchone()[0]
        existing = {row[0] for row in conn.execute("SELECT english_key FROM words")}
        for word in words:
            if word.key in existing:
                skipped += 1
                continue
            conn.execute(
                "INSERT INTO words (english, english_key, meanings, pronunciation, example, review_status, position, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (word.english, word.key, MEANING_SEPARATOR.join(word.meanings), word.pronunciation,
                 word.example, word.review_status, position, created),
            )
            existing.add(word.key)
            position += 1
            added += 1
    return added, skipped


def seed_words(db: Database, csv_path: Path | str) -> int:
    """단어장이 비어 있으면 원본 CSV를 적재한다. 넣은 단어 수를 돌려준다 (이미 있으면 0).

    CSV 형식이 틀리면 load_word_csv가 줄 번호가 든 WordFileError를 내고, DB에는 아무것도 넣지 않는다 (INV-08).
    """
    if count_words(db) > 0 or not Path(csv_path).exists():
        return 0
    added, _ = import_words(db, load_word_csv(csv_path))
    return added


def replace_words(db: Database, words: list[Word]) -> None:
    """단어장을 통째로 바꾼다 (테스트·초기화용). 진도에 남은 그 단어 기록도 함께 지워진다."""
    with db.connect() as conn:
        conn.execute("DELETE FROM words")
    import_words(db, words)


def update_review_status(db: Database, english: str, status: str) -> None:
    """한 단어의 검토 상태만 바꾼다 (ADR-12)."""
    if status not in REVIEW_STATUSES:
        raise WordFileError(f"검토 상태는 {', '.join(REVIEW_STATUSES)} 중 하나여야 합니다.")
    with db.connect() as conn:
        changed = conn.execute(
            "UPDATE words SET review_status = ? WHERE english_key = ?", (status, english.casefold())
        ).rowcount
    if not changed:
        raise WordFileError(f"단어장에 없는 단어입니다: {english}")


def save_word(db: Database, original_english: str | None, fields) -> Word:
    """관리 화면용: 단어 한 개를 고치거나(original_english가 있을 때) 맨 끝에 새로 넣는다.

    fields 키: english, meanings(문자열, "/"로 구분), pronunciation, example1, review_status.
    """
    english = fields.get("english", "").strip()
    meanings = [part.strip() for part in fields.get("meanings", "").split(MEANING_SEPARATOR) if part.strip()]
    status = fields.get("review_status", "").strip() or STATUS_UNREVIEWED
    if not english:
        raise WordFileError("영어 단어를 입력해 주세요.")
    if not meanings:
        raise WordFileError("한국어 뜻을 입력해 주세요.")
    if status not in REVIEW_STATUSES:
        raise WordFileError(f"검토 상태는 {', '.join(REVIEW_STATUSES)} 중 하나여야 합니다.")
    pronunciation = fields.get("pronunciation", "").strip()
    example = fields.get("example1", "").strip()
    values = (english, english.casefold(), MEANING_SEPARATOR.join(meanings), pronunciation, example, status)
    with db.connect() as conn:
        clash = conn.execute("SELECT english_key FROM words WHERE english_key = ?", (english.casefold(),)).fetchone()
        if original_english is not None:
            target = conn.execute("SELECT id FROM words WHERE english_key = ?", (original_english.casefold(),)).fetchone()
            if target is None:
                raise WordFileError(f"단어장에 없는 단어입니다: {original_english}")
            if clash and clash[0] != original_english.casefold():
                raise WordFileError(f"이미 단어장에 있는 단어입니다: {english}")
            conn.execute(
                "UPDATE words SET english = ?, english_key = ?, meanings = ?, pronunciation = ?, example = ?,"
                " review_status = ? WHERE id = ?",
                (*values, target["id"]),
            )
        else:
            if clash:
                raise WordFileError(f"이미 단어장에 있는 단어입니다: {english}")
            position = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM words").fetchone()[0]
            conn.execute(
                "INSERT INTO words (english, english_key, meanings, pronunciation, example, review_status, position, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (*values, position, now_text()),
            )
    return Word(english=english, meanings=meanings, pronunciation=pronunciation, example=example, review_status=status)


def _row_to_word(row, position: int) -> Word:
    return Word(
        english=row["english"],
        meanings=[part for part in row["meanings"].split(MEANING_SEPARATOR) if part],
        pronunciation=row["pronunciation"],
        example=row["example"],
        review_status=row["review_status"],
        position=position,
        id=row["id"],
    )


def _read_rows(path: Path) -> list[list[str]]:
    with path.open(encoding=CSV_ENCODING, newline="") as file:
        return list(csv.reader(file))


def _cell(row: list[str], index: int) -> str:
    return row[index].strip() if index < len(row) else ""
