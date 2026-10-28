#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 단어 데이터 모델, 단어장 CSV 입출력, 진도 JSON 저장
# 파일 위치: src/word_store.py

from __future__ import annotations

import csv
import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

MAX_EXAMPLES = 2
MEANING_SEPARATOR = "/"
CSV_ENCODING = "utf-8-sig"


class WordFileError(ValueError):
    """단어장 CSV 형식 오류. 메시지에 줄 번호를 넣는다."""


@dataclass
class Word:
    """단어 한 개. 학습 완료일과 마지막 학습일은 아직 학습하지 않았으면 None."""

    english: str
    meanings: list[str]
    examples: list[str] = field(default_factory=list)
    learned_on: date | None = None
    last_studied_on: date | None = None

    @property
    def is_learned(self) -> bool:
        return self.learned_on is not None

    @property
    def meaning_text(self) -> str:
        return ", ".join(self.meanings)


@dataclass
class Progress:
    """진도 파일 내용. entries의 키는 소문자로 바꾼 영어 단어다.

    단어장을 바꿔 불러와도 기존 기록을 지우지 않도록, 현재 단어장에 없는 단어의 기록도 함께 보관한다.
    """

    start_date: date
    entries: dict[str, tuple[date, date]] = field(default_factory=dict)


def load_word_csv(path: Path | str) -> list[Word]:
    """단어장 CSV를 읽는다. 첫 줄에 english, meanings 열이 있어야 하고 example로 시작하는 열은 예문으로 쓴다."""
    file_path = Path(path)
    with file_path.open(encoding=CSV_ENCODING, newline="") as file:
        rows = list(csv.reader(file))
    if not rows:
        raise WordFileError("단어장 파일이 비어 있습니다.")

    header = [cell.strip().lower() for cell in rows[0]]
    if "english" not in header or "meanings" not in header:
        raise WordFileError("첫 줄에 english, meanings 열이 있어야 합니다.")
    english_index = header.index("english")
    meaning_index = header.index("meanings")
    example_indexes = [index for index, name in enumerate(header) if name.startswith("example")]

    words: list[Word] = []
    seen: set[str] = set()
    for line_number, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        english = _cell(row, english_index)
        meanings = [part.strip() for part in _cell(row, meaning_index).split(MEANING_SEPARATOR) if part.strip()]
        examples = [_cell(row, index) for index in example_indexes if _cell(row, index)][:MAX_EXAMPLES]

        if not english:
            raise WordFileError(f"{line_number}번째 줄: 영어 단어가 비어 있습니다.")
        if not meanings:
            raise WordFileError(f"{line_number}번째 줄: 한국어 뜻이 비어 있습니다. ({english})")
        key = english.casefold()
        if key in seen:
            raise WordFileError(f"{line_number}번째 줄: 중복된 단어입니다. ({english})")
        seen.add(key)
        words.append(Word(english=english, meanings=meanings, examples=examples))
    return words


def save_word_csv(path: Path | str, words: list[Word]) -> None:
    """단어장을 CSV로 저장한다. 열은 english, meanings, example1, example2다."""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("w", encoding=CSV_ENCODING, newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["english", "meanings", "example1", "example2"])
        for word in words:
            examples = (word.examples + ["", ""])[:MAX_EXAMPLES]
            writer.writerow([word.english, MEANING_SEPARATOR.join(word.meanings), examples[0], examples[1]])


def read_progress(path: Path | str, today: date) -> Progress:
    """진도 파일을 읽는다. 파일이 없으면 오늘을 시작일로 한 빈 진도를 돌려준다."""
    file_path = Path(path)
    if not file_path.exists():
        return Progress(start_date=today)

    raw = json.loads(file_path.read_text(encoding="utf-8"))
    entries = {
        key: (date.fromisoformat(item["learned_on"]), date.fromisoformat(item["last_studied_on"]))
        for key, item in raw.get("progress", {}).items()
    }
    return Progress(start_date=date.fromisoformat(raw["start_date"]), entries=entries)


def write_progress(path: Path | str, progress: Progress) -> None:
    """진도 파일을 임시 파일로 먼저 쓴 뒤 교체한다. 쓰는 도중 실패해도 기존 파일은 남는다."""
    payload = {
        "start_date": progress.start_date.isoformat(),
        "progress": {
            key: {"learned_on": learned.isoformat(), "last_studied_on": last.isoformat()}
            for key, (learned, last) in progress.entries.items()
        },
    }
    _write_json_atomic(Path(path), payload)


def sync_progress(progress: Progress, words: list[Word]) -> None:
    """현재 단어장에서 학습 완료된 단어의 기록을 진도에 반영한다. 다른 단어의 기록은 그대로 둔다."""
    for word in words:
        if word.is_learned:
            progress.entries[word.english.casefold()] = (word.learned_on, word.last_studied_on or word.learned_on)


def apply_progress(words: list[Word], progress: Progress) -> None:
    """진도 기록을 단어에 붙인다. 단어장에 없는 기록은 무시한다."""
    for word in words:
        record = progress.entries.get(word.english.casefold())
        if record:
            word.learned_on, word.last_studied_on = record


def _cell(row: list[str], index: int) -> str:
    return row[index].strip() if index < len(row) else ""


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
        os.replace(temp_name, path)
    except Exception:
        if os.path.exists(temp_name):
            os.remove(temp_name)
        raise
