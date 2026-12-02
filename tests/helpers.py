#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 테스트 공통 도우미 (임시 단어장 만들기, 경로 설정)
# 파일 위치: tests/helpers.py

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

HEADER = ["english", "meanings", "pronunciation", "example1", "review_status"]


def make_book(path: Path, count: int, reviewed: int | None = None, other: str = "미검토") -> None:
    """단어 count개짜리 단어장을 만든다. 앞에서 reviewed개만 검토 완료 상태다 (기본값은 전부)."""
    if reviewed is None:
        reviewed = count
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(HEADER)
        for index in range(count):
            status = "검토 완료" if index < reviewed else other
            english = f"word{index:03d}"
            writer.writerow(
                [english, f"뜻{index:03d}/대체{index:03d}", "", f"The {english} is in sentence {index}.", status]
            )


def make_db(db_path: Path, book_path: Path, username: str = "tester"):
    """빈 DB를 만들고 단어장 CSV를 적재한 뒤 사용자 한 명을 만든다. (db, user_id)를 돌려준다. (2026-12-02 SQLite 전환)"""
    from db import Database
    from user_store import UserStore
    from word_store import seed_words

    db = Database(db_path)
    db.init()
    seed_words(db, book_path)
    user = UserStore(db, db_path.parent / "reports").create(username, "secret123")
    return db, user["id"]


def reload_book(db, book_path: Path) -> None:
    """테스트 도중 단어장 CSV를 바꾼 뒤 DB 단어장을 그 내용으로 통째로 바꾼다."""
    from word_store import load_word_csv, replace_words

    replace_words(db, load_word_csv(book_path))
