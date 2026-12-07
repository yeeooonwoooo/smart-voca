#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-07 - 스마트보카 - 별표 단어, 오답노트, 오답·별표 시험, 시험 고르기, 학습 며칠째, 상단바 메뉴 테스트
# 2026-12-08 - 기출 단어장(배운 단어만, 오늘의 단어 탭), 순위표 메뉴 삭제 테스트 추가
# 파일 위치: tests/test_star_wrong.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import random
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from db import SCHEMA_VERSION
from helpers import make_book, make_db
from quiz_store import load_session
from stats_store import learning_days
from web_app import create_app
from web_service import EXTRA_QUIZ_MIN, ServiceError, VocaService


def right_answer(question) -> str:
    return question.accepted[0]


def wrong_answer(question) -> str:
    if question.qtype == "ox":
        return "X" if question.accepted[0] == "O" else "O"
    return "정답아님"


class StarAndWrongNoteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.book = root / "books" / "book.csv"
        make_book(self.book, 120, reviewed=110)
        self.now = date(2026, 12, 1)
        self.db, self.user_id = make_db(root / "voca.db", self.book)
        self.service = VocaService(self.db, self.user_id, root / "reports", rng=random.Random(5))
        self.app = create_app(self.service, today_fn=lambda: self.now)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.temp.cleanup()

    # --- 도우미 ---

    def star(self, english: str, starred: bool = True):
        return self.client.post("/api/star", json={"english": english, "starred": starred})

    def finish_quiz(self, kind: str, size: int = 10, correct: bool = False) -> dict:
        """시험을 시작해 끝까지 푼다. correct=True면 모두 맞히고, 아니면 모두 틀린다."""
        started = self.client.post("/api/quiz/start", json={"kind": kind, "size": size}).get_json()
        self.assertIn("session", started, started)
        result = {"finished": False}
        while not result["finished"]:
            session = load_session(self.db, self.user_id, started["session"])
            question = session["questions"][session["index"]]
            answer = right_answer(question) if correct else wrong_answer(question)
            result = self.client.post("/api/quiz/answer", json={"session": started["session"], "answer": answer}).get_json()
        return result

    # --- 별표 ---

    def test_star_toggle_is_saved_per_user_and_case_insensitive(self) -> None:
        response = self.star("WORD003")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["count"], 1)
        self.star("word003")  # 이미 별표면 그대로
        self.star("word010")
        self.assertEqual(self.service.starred_keys(), {"word003", "word010"})
        # 최근에 단 별표가 먼저
        self.assertEqual([word.english for word in self.service.starred_words()], ["word010", "word003"])
        self.assertEqual(self.star("word003", False).get_json()["count"], 1)
        self.assertEqual(self.service.starred_keys(), {"word010"})

    def test_star_unknown_word_is_refused(self) -> None:
        response = self.star("no-such-word")
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())

    def test_star_shows_on_today_words_and_words_page(self) -> None:
        first = self.service.today_view(self.now)["words"][0]["english"]
        self.star(first)
        view = self.service.today_view(self.now)
        self.assertTrue(view["words"][0]["starred"])
        self.assertFalse(view["words"][1]["starred"])
        page = self.client.get("/words?view=starred").get_data(as_text=True)
        self.assertIn("기출 단어장", page)
        self.assertIn(f'data-star="{first}" aria-pressed="true"', page)
        self.assertIn("별표 단어로 시험 보기", page)
        # 별표 탭에는 별표한 단어만
        self.assertEqual(page.count('class="star"'), 1)
        empty = self.client.get("/words?view=starred&q=zzz").get_data(as_text=True)
        self.assertIn("찾는 단어가 없어요", empty)

    def test_starred_tab_without_stars_shows_guide(self) -> None:
        page = self.client.get("/words?view=starred").get_data(as_text=True)
        self.assertIn("아직 별표한 단어가 없어요", page)

    def test_deleting_user_removes_stars(self) -> None:
        self.star("word001")
        with self.db.connect() as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (self.user_id,))
            left = conn.execute("SELECT COUNT(*) FROM starred_words").fetchone()[0]
        self.assertEqual(left, 0)

    def test_old_database_gets_star_table(self) -> None:
        # v3 DB(별표 테이블 없음)를 열어도 테이블이 생기고 기존 기록은 그대로다
        with self.db.connect() as conn:
            conn.execute("DROP TABLE starred_words")
            conn.execute("PRAGMA user_version = 3")
        self.db.init()
        with sqlite3.connect(self.db.path) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 1)
        self.assertEqual(self.star("word001").status_code, 200)

    def test_v4_database_gets_profile_columns(self) -> None:
        # 2026-12-08: 프로필 열이 없는 v4 DB를 열면 열이 더해지고 기본값이 들어간다
        with sqlite3.connect(self.db.path) as conn:
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.executescript(
                "CREATE TABLE users_old AS SELECT id, username, display_name, password_hash, role, is_public, created_at FROM users;"
                " DROP TABLE users; ALTER TABLE users_old RENAME TO users; PRAGMA user_version = 4;"
            )
        self.db.init()
        with sqlite3.connect(self.db.path) as conn:
            columns = [row[1] for row in conn.execute("PRAGMA table_info(users)")]
            self.assertTrue({"avatar_color", "avatar_text", "bio"} <= set(columns))
            self.assertEqual(conn.execute("SELECT avatar_color, bio FROM users").fetchone(), ("lime", ""))

    # --- 별표 시험 ---

    def test_starred_quiz_needs_minimum_and_uses_only_starred(self) -> None:
        for index in range(EXTRA_QUIZ_MIN - 1):
            self.star(f"word{index:03d}")
        with self.assertRaises(ServiceError):
            self.service.start_quiz("starred", self.now, size=10)
        for index in range(EXTRA_QUIZ_MIN - 1, 6):
            self.star(f"word{index:03d}")
        self.star("word115")  # 검토 안 된 단어는 시험에 내지 않는다
        started = self.service.start_quiz("starred", self.now, size=10)
        self.assertEqual(started["total"], 6)  # 고른 10문항보다 적으면 있는 만큼
        session = load_session(self.db, self.user_id, started["session"])
        self.assertEqual({q.word_key for q in session["questions"]}, {f"word{i:03d}" for i in range(6)})
        self.assertEqual(self.client.get("/quiz?kind=starred").status_code, 200)

    def test_extra_quiz_does_not_count_as_daily(self) -> None:
        for index in range(5):
            self.star(f"word{index:03d}")
        self.finish_quiz("starred")
        self.assertFalse(self.service.today_view(self.now)["daily_done"])
        sessions = self.service.results()
        self.assertEqual(sessions[0]["kind_label"], "별표 시험")

    # --- 오답노트 ---

    def test_wrong_note_collects_wrong_words_and_resolves_after_retry(self) -> None:
        summary = self.finish_quiz("daily", 10)["summary"]
        self.assertEqual(len(summary["wrong"]), 10)
        self.assertIn("starred", summary["wrong"][0])
        note = self.service.wrong_note()
        self.assertEqual(len(note), 10)
        self.assertTrue(all(not item["resolved"] and item["wrong"] == 1 for item in note))
        self.assertEqual(note[0]["last_wrong"], "2026-12-01")

        page = self.client.get("/wrong").get_data(as_text=True)
        self.assertIn("아직 못 맞힌 단어 10개", page)
        self.assertIn("오답 다시 풀기", page)

        # 오답 다시 풀기는 오답노트 단어로만 내고, 모두 맞히면 '다시 맞힘'
        self.now = date(2026, 12, 2)
        wrong_keys = {item["key"] for item in note}
        started = self.client.post("/api/quiz/start", json={"kind": "wrong", "size": 30}).get_json()
        self.assertEqual(started["total"], 10)
        session = load_session(self.db, self.user_id, started["session"])
        self.assertEqual({q.word_key for q in session["questions"]}, wrong_keys)
        session = load_session(self.db, self.user_id, started["session"])
        missed = session["questions"][0]
        self.client.post("/api/quiz/answer", json={"session": started["session"], "answer": wrong_answer(missed)})  # 첫 문항만 틀림
        for _ in range(9):
            session = load_session(self.db, self.user_id, started["session"])
            question = session["questions"][session["index"]]
            self.client.post("/api/quiz/answer", json={"session": started["session"], "answer": right_answer(question)})
        note = self.service.wrong_note()
        self.assertEqual(sum(1 for item in note if item["resolved"]), 9)
        self.assertFalse(note[0]["resolved"])  # 아직 못 맞힌 단어가 먼저
        self.assertEqual((note[0]["key"], note[0]["wrong"], note[0]["last_wrong"]), (missed.word_key, 2, "2026-12-02"))
        unresolved = self.client.get("/wrong?show=unresolved").get_data(as_text=True)
        self.assertEqual(unresolved.count('class="star"'), 1)

    def test_wrong_quiz_falls_back_to_all_wrong_words(self) -> None:
        self.finish_quiz("daily", 10)
        self.finish_quiz("wrong", 10, correct=True)  # 모두 다시 맞힘 → 못 맞힌 단어 0개
        self.assertEqual(self.client.get("/wrong").status_code, 200)
        started = self.service.start_quiz("wrong", self.now, size=10)
        self.assertEqual(started["total"], 10)  # 한 번이라도 틀린 단어 전체에서 낸다

    def test_wrong_quiz_refused_without_wrong_words(self) -> None:
        response = self.client.post("/api/quiz/start", json={"kind": "wrong", "size": 10})
        self.assertEqual(response.status_code, 400)
        self.assertIn("오답노트", response.get_json()["error"])
        self.assertIn("아직 틀린 단어가 없어요", self.client.get("/wrong").get_data(as_text=True))

    # --- 시험 고르기와 메뉴 ---

    def test_exam_hub_and_unknown_quiz_kind(self) -> None:
        page = self.client.get("/exam").get_data(as_text=True)
        for text in ("일일 시험", "주간 시험", "오답 다시 풀기", "별표 단어 시험"):
            self.assertIn(text, page)
        self.assertEqual(self.client.get("/quiz?kind=nope").status_code, 404)

    def test_top_bar_has_study_menus(self) -> None:
        page = self.client.get("/").get_data(as_text=True)
        nav = page.split('class="topnav-menu"', 1)[1].split("</nav>", 1)[0]
        for href, label in (("/today", "오늘의 단어"), ("/words", "기출 단어장"), ("/exam", "시험"), ("/wrong", "오답노트")):
            self.assertIn(f'href="{href}"', nav)
            self.assertIn(label, nav)
        self.assertIn("학습 현황", nav)
        self.assertNotIn("기록 보기", nav)
        self.assertNotIn("학습하기", nav)

    # --- 기출 단어장: 배운 단어만 ---

    def test_words_page_shows_only_learned_words(self) -> None:
        todays = [word["english"] for word in self.service.today_view(self.now)["words"]]
        page = self.client.get("/words").get_data(as_text=True)
        self.assertIn('배운 단어 <span class="count">30</span>', page)
        self.assertEqual(page.count('class="star"'), 30)
        self.assertIn("1일차", page)
        not_learned = next(f"word{index:03d}" for index in range(110) if f"word{index:03d}" not in todays)
        self.assertIn("0개 찾음", self.client.get(f"/words?q={not_learned}").get_data(as_text=True))
        # 다음 날 단어를 받으면 배운 단어가 늘어난다 (복습으로 다시 나온 단어는 한 번만)
        self.client.post("/today/study-done")
        self.now = date(2026, 12, 2)
        second = {word["english"] for word in self.service.today_view(self.now)["words"]}
        learned = self.service.learned_words(self.now)
        self.assertEqual(len(learned), len(set(todays) | second))
        self.assertEqual(learned[0]["first_day"], "2026-12-02")  # 최근에 배운 단어 먼저

    def test_words_today_tab_marks_known(self) -> None:
        first = self.service.today_view(self.now)["words"][0]["english"]
        self.client.post("/api/today/known", json={"english": first, "known": True})
        page = self.client.get("/words?view=today").get_data(as_text=True)
        self.assertIn(f'data-know="{first}" aria-pressed="true"', page)
        self.assertEqual(page.count('aria-pressed="true" aria-label'), 1)
        self.assertIn("카드로 외우기", page)

    def test_ranking_removed_from_records_menu(self) -> None:
        page = self.client.get("/").get_data(as_text=True)
        self.assertNotIn('href="/ranking"', page)

    # --- 학습 며칠째 ---

    def test_learning_days_since_start_and_streak(self) -> None:
        self.assertIsNone(learning_days(self.db, self.user_id, self.now)["since"])
        for day in (date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 4), date(2026, 12, 5)):
            self.now = day
            self.client.post("/today/study-done")
        info = learning_days(self.db, self.user_id, date(2026, 12, 5))
        self.assertEqual((info["since"], info["studied"], info["streak"]), (5, 4, 2))
        # 오늘 아직 공부 전이면 어제까지 이어진 날을 센다. 하루를 건너뛰면 0
        self.assertEqual(learning_days(self.db, self.user_id, date(2026, 12, 6))["streak"], 2)
        self.assertEqual(learning_days(self.db, self.user_id, date(2026, 12, 7))["streak"], 0)
        self.assertEqual(learning_days(self.db, self.user_id, date(2026, 12, 7))["since"], 7)

    def test_home_and_stats_show_learning_days(self) -> None:
        self.client.post("/today/study-done")
        self.now = date(2026, 12, 3)
        self.client.post("/today/study-done")
        home = self.client.get("/").get_data(as_text=True)
        self.assertIn("학습 3일째", home)
        self.assertIn("streak-band", home)
        stats = self.client.get("/stats").get_data(as_text=True)
        self.assertIn("3<small>일째</small>", stats)
        self.assertIn("2026-12-01부터", stats)
        self.assertIn("연속 학습", stats)


if __name__ == "__main__":
    unittest.main()
