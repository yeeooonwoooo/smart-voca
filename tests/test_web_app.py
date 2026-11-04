#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-04 - 스마트보카 - 웹 서비스와 Flask API 테스트 (임시 폴더의 데이터로 실행, 실제 기록은 건드리지 않음)
# 파일 위치: tests/test_web_app.py

import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from web_app import create_app  # noqa: E402
from web_service import VocaService  # noqa: E402

SAMPLE_CSV = (
    "english,meanings,example1,example2\n"
    "apple,사과,I ate an apple.,\n"
    "banana,바나나,A banana is yellow.,\n"
    "cherry,체리/버찌,Cherries are red.,\n"
    "grape,포도,Grapes grow in bunches.,\n"
)
TODAY = date(2026, 11, 4)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        root = Path(self._temp.name)
        self.book_path = root / "book.csv"
        self.book_path.write_text(SAMPLE_CSV, encoding="utf-8")
        self.report_dir = root / "reports"
        self.service = VocaService(
            book_path=self.book_path,
            progress_path=root / "progress.json",
            history_path=root / "history.jsonl",
            report_dir=self.report_dir,
            today_provider=lambda: TODAY,
        )
        self.client = create_app(self.service).test_client()

    def tearDown(self):
        self._temp.cleanup()

    def post_json(self, url, body=None):
        return self.client.post(url, json=body or {})

    def history_lines(self) -> list[dict]:
        path = self.service.history_path
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class StudyFlowTest(WebAppTestCase):
    def test_flip_records_study_and_next_moves_on(self):
        card = self.client.get("/api/study/card").get_json()
        self.assertEqual(card["status"], "card")
        self.assertFalse(card["flipped"])

        flipped = self.post_json("/api/study/flip").get_json()
        self.assertTrue(flipped["flipped"])
        self.assertIn("meaning", flipped)

        learned_words = [line["word"] for line in self.history_lines() if line["event"] == "study"]
        self.assertEqual(len(learned_words), 1)
        self.assertEqual(learned_words[0], card["english"])

        # 뜻을 다시 여는 것은 기록을 늘리지 않는다
        self.post_json("/api/study/flip")
        self.assertEqual(len(self.history_lines()), 1)

        nxt = self.post_json("/api/study/next").get_json()
        self.assertEqual(nxt["caption"], "카드 2 / 4")

    def test_finished_session_lists_today_words(self):
        # 모든 카드를 넘기면 오늘 외운 단어 전체가 나온다
        for _ in range(4):
            self.post_json("/api/study/flip")
            self.post_json("/api/study/next")
        done = self.client.get("/api/study/card").get_json()
        self.assertEqual(done["status"], "done")
        self.assertEqual(len(done["today_words"]), 4)
        self.assertEqual(self.client.get("/api/state").get_json()["learned_today"], 4)


class QuizFlowTest(WebAppTestCase):
    def learn_all(self):
        for word in self.service.book:
            word.learned_on = TODAY
            word.last_studied_on = TODAY

    def test_short_answer_grading_ignores_spacing_and_case(self):
        self.learn_all()
        started = self.post_json(
            "/api/quiz", {"direction": "ko2en", "kind": "short", "count": 2, "scope": "learned"}
        ).get_json()
        quiz_id = started["quiz_id"]
        question = self.service.quiz_sessions[quiz_id].questions[0]

        answered = self.post_json(
            f"/api/quiz/{quiz_id}/answer", {"index": 0, "answer": f"  {question.accepted[0].upper()} "}
        ).get_json()
        self.assertTrue(answered["correct"])

        result = self.post_json(f"/api/quiz/{quiz_id}/finish").get_json()
        self.assertEqual(result["answered"], 1)
        self.assertEqual(result["correct"], 1)
        self.assertEqual(result["score"], 100.0)

    def test_wrong_answer_is_recorded_and_duplicate_is_rejected(self):
        self.learn_all()
        started = self.post_json(
            "/api/quiz", {"direction": "en2ko", "kind": "choice", "count": 3, "scope": "all"}
        ).get_json()
        quiz_id = started["quiz_id"]
        options = started["questions"][0]["options"]
        self.assertEqual(len(options), 4)

        wrong = next(option for option in options if option not in self.service.quiz_sessions[quiz_id].questions[0].accepted)
        answered = self.post_json(f"/api/quiz/{quiz_id}/answer", {"index": 0, "answer": wrong}).get_json()
        self.assertFalse(answered["correct"])

        duplicate = self.post_json(f"/api/quiz/{quiz_id}/answer", {"index": 0, "answer": wrong })
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(self.history_lines()[-1]["event"], "quiz")

    def test_quiz_needs_learned_words_when_scope_is_learned(self):
        response = self.post_json("/api/quiz", {"direction": "ko2en", "kind": "short", "count": 3, "scope": "learned"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("학습 완료 단어가 없으면", response.get_json()["error"])

    def test_invalid_count_is_rejected(self):
        response = self.post_json("/api/quiz", {"direction": "ko2en", "kind": "short", "count": "many", "scope": "all"})
        self.assertEqual(response.status_code, 400)


class BookAndStatsTest(WebAppTestCase):
    def test_import_valid_csv_replaces_book(self):
        new_csv = "english,meanings\nkiwi,키위\n"
        response = self.client.post(
            "/api/book/import",
            data={"file": (io.BytesIO(new_csv.encode("utf-8")), "new.csv")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["total"], 1)

    def test_import_invalid_csv_keeps_existing_book_and_reports_line(self):
        bad_csv = "english,meanings\napple,사과\nbanana,\n"
        response = self.client.post(
            "/api/book/import",
            data={"file": (io.BytesIO(bad_csv.encode("utf-8")), "bad.csv")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("3번째 줄", response.get_json()["error"])
        self.assertEqual(len(self.service.book), 4)

    def test_export_returns_csv_with_all_words(self):
        response = self.client.get("/api/book/export")
        self.assertEqual(response.status_code, 200)
        self.assertIn("apple", response.get_data(as_text=True))

    def test_stats_counts_learned_words_and_quiz_rate(self):
        self.post_json("/api/study/flip")
        stats = self.client.get("/api/stats").get_json()
        self.assertEqual(stats["learned_total"], 1)
        self.assertEqual(stats["total"], 4)
        self.assertEqual(stats["achievement_rate"], 25.0)
        self.assertIsNone(stats["quiz_rate"])

    def test_report_downloads_pdf(self):
        self.post_json("/api/study/flip")
        response = self.client.get("/report?start=2026-11-01&end=2026-11-04")
        try:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "application/pdf")
            self.assertTrue(response.get_data().startswith(b"%PDF"))
        finally:
            response.close()

    def test_report_rejects_reversed_period(self):
        response = self.client.get("/report?start=2026-11-05&end=2026-11-01")
        self.assertEqual(response.status_code, 400)


class PageTest(WebAppTestCase):
    def test_pages_render(self):
        for url in ("/", "/quiz", "/book", "/stats"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)


if __name__ == "__main__":
    unittest.main()
