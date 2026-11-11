#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 서비스와 웹 API 흐름 테스트 (오늘의 단어, 공부 완료, 일일·주간 시험, 캘린더, 검토, 보고서)
# 파일 위치: tests/test_web_app.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import random
import tempfile
import unittest
from datetime import date
from pathlib import Path

from helpers import make_book
from report import FONT_PATH
from web_app import create_app
from web_service import ServiceError, VocaService


class FlowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.book = root / "books" / "book.csv"
        make_book(self.book, 400, reviewed=400)
        self.now = date(2026, 11, 1)
        self.service = VocaService(
            book_path=self.book,
            progress_path=root / "progress.json",
            history_path=root / "history.jsonl",
            report_dir=root / "reports",
            rng=random.Random(11),
        )
        self.app = create_app(self.service, today_fn=lambda: self.now)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def answer_all(self, session: str, first_answer_fn) -> dict:
        result = self.client.post("/api/quiz/answer", json={"session": session, "answer": "x"}).get_json()
        while not result["finished"]:
            result = self.client.post("/api/quiz/answer", json={"session": session, "answer": first_answer_fn}).get_json()
        return result

    def test_today_page_lists_fifty_words(self) -> None:
        view = self.service.today_view(self.now)
        self.assertEqual(view["count"], 50)
        self.assertEqual(view["words"][0]["english"], "word000")
        self.assertEqual(view["words"][0]["pronunciation"], "-")
        self.assertTrue(view["daily_ready"])
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_study_done_marks_calendar(self) -> None:
        self.client.post("/today/study-done")
        self.assertTrue(self.service.today_view(self.now)["study_done"])
        cell = self.service.calendar_month(2026, 11)["weeks"]
        flat = [day for week in cell for day in week if day["date"] == "2026-11-01"][0]
        self.assertTrue(flat["study_done"])

    def test_daily_quiz_then_wrong_words_visible_on_calendar(self) -> None:
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.assertEqual(started["total"], 20)
        # 모든 문항을 일부러 틀린 답으로 푼다
        result = self.answer_all(started["session"], "정답아님")
        self.assertEqual(result["summary"]["total"], 20)
        self.assertEqual(len(result["summary"]["wrong"]), 20 - result["summary"]["correct"])

        detail = self.service.day_detail(self.now)
        self.assertEqual(len(detail["sessions"]), 1)
        self.assertEqual(detail["sessions"][0]["total"], 20)
        self.assertGreater(len(detail["sessions"][0]["wrong"]), 0)

        page = self.client.get("/calendar/2026-11-01")
        self.assertEqual(page.status_code, 200)

    def test_daily_quiz_only_once_per_day(self) -> None:
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.answer_all(started["session"], "x")
        response = self.client.post("/api/quiz/start", json={"kind": "daily"})
        self.assertEqual(response.status_code, 400)

    def test_weekly_quiz_only_on_due_day(self) -> None:
        self.client.post("/api/quiz/start", json={"kind": "daily"})
        response = self.client.post("/api/quiz/start", json={"kind": "weekly"})
        self.assertEqual(response.status_code, 400)

    def test_weekly_quiz_on_seventh_day_uses_previous_week(self) -> None:
        for offset in range(7):
            self.now = date(2026, 11, 1 + offset)
            started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
            self.answer_all(started["session"], "x")
        self.now = date(2026, 11, 8)
        view = self.service.today_view(self.now)
        self.assertTrue(view["weekly_ready"])
        started = self.client.post("/api/quiz/start", json={"kind": "weekly"}).get_json()
        self.assertEqual(started["total"], 20)
        self.assertEqual(started["kind"], "weekly")

    def test_unreviewed_words_are_never_shown(self) -> None:
        make_book(self.book, 400, reviewed=10)
        view = self.service.today_view(self.now)
        self.assertEqual(view["count"], 10)
        self.assertFalse(view["daily_ready"])

    def test_daily_quiz_refused_with_too_few_reviewed(self) -> None:
        make_book(self.book, 400, reviewed=10)
        response = self.client.post("/api/quiz/start", json={"kind": "daily"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("20개보다 적어서", response.get_json()["error"])

    def test_review_status_change_affects_today_list(self) -> None:
        make_book(self.book, 400, reviewed=0)
        self.assertEqual(self.service.today_view(self.now)["count"], 0)
        self.client.post("/review/status", data={"english": "word005", "status": "검토 완료"})
        self.assertEqual(self.service.today_view(self.now)["words"][0]["english"], "word005")

    def test_stats_and_results_pages(self) -> None:
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.answer_all(started["session"], "x")
        stats = self.service.stats(self.now)
        self.assertEqual(stats["study_days"], 1)
        self.assertEqual(stats["review"], {"reviewed": 400, "total": 400})
        self.assertEqual(len(stats["recent_results"]), 1)
        self.assertEqual(self.client.get("/stats").status_code, 200)
        self.assertEqual(self.client.get("/results").status_code, 200)
        self.assertEqual(self.client.get("/review").status_code, 200)

    def test_unknown_calendar_day_is_404(self) -> None:
        self.assertEqual(self.client.get("/calendar/not-a-date").status_code, 404)

    def test_report_needs_valid_period(self) -> None:
        with self.assertRaises(ServiceError):
            self.service.make_report(date(2026, 11, 5), date(2026, 11, 1))

    @unittest.skipUnless(FONT_PATH.exists(), "맑은 고딕 글꼴이 없는 환경")
    def test_report_pdf_is_created(self) -> None:
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.answer_all(started["session"], "x")
        path = self.service.make_report(date(2026, 11, 1), date(2026, 11, 1))
        self.assertTrue(path.exists())
        self.assertEqual(path.read_bytes()[:4], b"%PDF")


if __name__ == "__main__":
    unittest.main()
