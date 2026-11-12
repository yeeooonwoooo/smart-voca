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
from word_store import load_word_csv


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
        self.assertEqual(len({word["english"] for word in view["words"]}), 50)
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

    def test_home_shows_todo_and_today_page_moved(self) -> None:
        home = self.client.get("/").get_data(as_text=True)
        self.assertIn("오늘 할 일", home)
        self.assertIn('href="/today"', home)
        today_page = self.client.get("/today").get_data(as_text=True)
        self.assertIn("word-list", today_page)
        # 공부 완료 후에는 오늘의 단어 화면으로 돌아온다
        response = self.client.post("/today/study-done")
        self.assertTrue(response.headers["Location"].endswith("/today"))
        self.assertIn("1개</span> 남았어요", self.client.get("/").get_data(as_text=True))

    def test_wrong_word_summary_shows_real_meaning(self) -> None:
        # 한→영 문항은 문제 자체가 뜻이고, OX 문항은 다른 단어의 뜻을 보여 줄 수 있다.
        # 어느 유형이든 틀린 단어 요약에는 그 단어의 실제 뜻이 나와야 한다.
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        result = self.answer_all(started["session"], "정답아님")
        book = {word.english: word.meaning_text for word in load_word_csv(self.book)}
        self.assertGreater(len(result["summary"]["wrong"]), 0)
        for item in result["summary"]["wrong"]:
            self.assertEqual(item["meaning"], book[item["english"]])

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

    def test_needs_fix_words_are_never_shown(self) -> None:
        make_book(self.book, 400, reviewed=10, other="수정 필요")
        view = self.service.today_view(self.now)
        self.assertEqual(view["count"], 10)
        self.assertFalse(view["daily_ready"])

    def test_daily_quiz_refused_with_too_few_reviewed(self) -> None:
        make_book(self.book, 400, reviewed=10, other="수정 필요")
        response = self.client.post("/api/quiz/start", json={"kind": "daily"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("20개보다 적어서", response.get_json()["error"])

    def test_status_change_affects_today_list(self) -> None:
        make_book(self.book, 400, reviewed=0, other="수정 필요")
        self.assertEqual(self.service.today_view(self.now)["count"], 0)
        self.service.set_review_status("word005", "검토 완료")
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
        self.assertEqual(self.client.get("/review").status_code, 404)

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

    def test_only_reviewed_words_are_shown(self) -> None:
        # TC-01: 미검토 단어는 목록에 나오지 않는다 (FR-02, NFR-02)
        make_book(self.book, 400, reviewed=10, other="미검토")
        view = self.service.today_view(self.now)
        self.assertEqual(view["count"], 10)
        self.assertTrue(all(word["reviewed"] for word in view["words"]))

    def test_no_reviewed_words_shows_guidance(self) -> None:
        make_book(self.book, 400, reviewed=0, other="미검토")
        view = self.service.today_view(self.now)
        self.assertEqual(view["count"], 0)
        self.assertIn("검토 완료 단어가 없습니다", view["message"])

    def test_csv_format_error_shows_line_number_page(self) -> None:
        # TC-05: 형식이 틀리면 줄 번호가 든 오류 화면을 보여 준다 (FR-01)
        self.book.write_text("english,meanings,review_status\napple,,검토 완료\n", encoding="utf-8-sig")
        response = self.client.get("/")
        self.assertEqual(response.status_code, 500)
        self.assertIn("2번째 줄", response.get_data(as_text=True))

    def test_csv_format_error_is_json_on_api(self) -> None:
        self.book.write_text("english,meanings,review_status\napple,,검토 완료\n", encoding="utf-8-sig")
        response = self.client.post("/api/quiz/start", json={"kind": "daily"})
        self.assertEqual(response.status_code, 500)
        self.assertIn("2번째 줄", response.get_json()["error"])

    def test_report_has_its_own_page(self) -> None:
        # TC-08: 보고서는 /report 화면에서 만든다 (결정 2026-11-11)
        page = self.client.get("/report")
        self.assertEqual(page.status_code, 200)
        self.assertIn('name="start"', page.get_data(as_text=True))
        self.assertNotIn('action="/report"', self.client.get("/results").get_data(as_text=True))

    def test_report_error_returns_to_report_page(self) -> None:
        response = self.client.post("/report", data={"start": "2026-11-05", "end": "2026-11-01"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/report?error=", response.headers["Location"])

    def test_results_show_per_question_and_type_accuracy(self) -> None:
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.answer_all(started["session"], "x")
        text = self.client.get("/results").get_data(as_text=True)
        self.assertIn("유형별 정답률", text)
        self.assertIn("×", text)
        session = self.service.results()[0]
        self.assertEqual(len(session["items"]), 20)
        self.assertEqual({item["type"] for item in session["items"]}, {"ko2en", "en2ko", "ox", "blank"})


if __name__ == "__main__":
    unittest.main()
