#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 단어장 CSV 읽기, 검토 상태 변경 (ADR-02, ADR-03, FR-01, FR-09)
# 파일 위치: src/word_store.py

from __future__ import annotations

import csv
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

CSV_ENCODING = "utf-8-sig"
MEANING_SEPARATOR = "/"
STATUS_UNREVIEWED = "미검토"
STATUS_REVIEWED = "검토 완료"
STATUS_NEEDS_FIX = "수정 필요"
REVIEW_STATUSES = (STATUS_UNREVIEWED, STATUS_REVIEWED, STATUS_NEEDS_FIX)
BOOK_COLUMNS = ["english", "meanings", "pronunciation", "example1", "review_status"]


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


def make_backup(path: Path | str) -> Path:
    """단어장을 같은 폴더의 `_backup_원래이름.csv` 하나에 덮어써서 복사한다 (NFR-03). 복사본 경로를 돌려준다.

    2026-11-13 변경: 고칠 때마다 날짜별 파일이 쌓이지 않도록 '바로 전 상태' 한 개만 남긴다.
    백업 파일은 .gitignore로 깃에 올리지 않는다.
    """
    source = Path(path)
    backup = source.with_name(f"_backup_{source.stem}{source.suffix}")
    shutil.copy2(source, backup)
    return backup


def update_review_status(path: Path | str, english: str, status: str) -> Path:
    """단어장 CSV에서 한 단어의 검토 상태만 바꾼다. 다른 행과 열은 그대로 둔다.

    바꾸기 전에 백업을 만들고, 백업 경로를 돌려준다 (ADR-12, NFR-03).
    """
    if status not in REVIEW_STATUSES:
        raise WordFileError(f"검토 상태는 {', '.join(REVIEW_STATUSES)} 중 하나여야 합니다.")
    file_path = Path(path)
    rows = _read_rows(file_path)
    header = [cell.strip().lower() for cell in rows[0]]
    if "review_status" not in header or "english" not in header:
        raise WordFileError("단어장에 review_status 열이 없습니다.")
    status_index = header.index("review_status")
    english_index = header.index("english")

    for row in rows[1:]:
        if _cell(row, english_index).casefold() == english.casefold():
            backup = make_backup(file_path)
            while len(row) <= status_index:
                row.append("")
            row[status_index] = status
            _write_rows_atomic(file_path, rows)
            return backup
    raise WordFileError(f"단어장에 없는 단어입니다: {english}")


def save_word(path: Path | str, original_english: str | None, fields: dict) -> Path:
    """관리 화면용: 단어 한 개를 고치거나(original_english가 있을 때) 맨 끝에 새로 넣는다.

    fields 키: english, meanings(문자열, "/"로 구분), pronunciation, example1, review_status.
    바꾸기 전에 백업을 만들고, 백업 경로를 돌려준다. 열이 없으면 BOOK_COLUMNS 순서로 덧붙인다.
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
    values = {
        "english": english,
        "meanings": MEANING_SEPARATOR.join(meanings),
        "pronunciation": fields.get("pronunciation", "").strip(),
        "example1": fields.get("example1", "").strip(),
        "review_status": status,
    }

    file_path = Path(path)
    rows = _read_rows(file_path)
    header = [cell.strip().lower() for cell in rows[0]]
    for column in BOOK_COLUMNS:
        if column not in header:
            header.append(column)
            rows[0].append(column)
    english_index = header.index("english")

    target = None
    for row in rows[1:]:
        key = _cell(row, english_index).casefold()
        if original_english is not None and key == original_english.casefold():
            target = row
        elif key == english.casefold():
            raise WordFileError(f"이미 단어장에 있는 단어입니다: {english}")
    if original_english is not None and target is None:
        raise WordFileError(f"단어장에 없는 단어입니다: {original_english}")
    if target is None:
        target = []
        rows.append(target)

    while len(target) < len(header):
        target.append("")
    for column, value in values.items():
        target[header.index(column)] = value

    backup = make_backup(file_path)
    _write_rows_atomic(file_path, rows)
    return backup


def _read_rows(path: Path) -> list[list[str]]:
    with path.open(encoding=CSV_ENCODING, newline="") as file:
        return list(csv.reader(file))


def _write_rows_atomic(path: Path, rows: list[list[str]]) -> None:
    file_descriptor, temp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(file_descriptor, "w", encoding=CSV_ENCODING, newline="") as file:
            csv.writer(file).writerows(rows)
        os.replace(temp_name, path)
    except Exception:
        if os.path.exists(temp_name):
            os.remove(temp_name)
        raise


def _cell(row: list[str], index: int) -> str:
    return row[index].strip() if index < len(row) else ""
