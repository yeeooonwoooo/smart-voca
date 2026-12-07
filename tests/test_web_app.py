#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 서비스와 웹 API 흐름 테스트 (오늘의 단어, 공부 완료, 일일·주간 시험, 캘린더, 검토, 보고서)
# 파일 위치: tests/test_web_app.py
# 2026-12-02 - SQLite 전환: 서비스를 (db, user_id)로 만들고, 단어장 CSV를 바꾸는 테스트는 DB에 다시 적재한다
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import random
import tempfile
import unittest
from datetime import date
from pathlib import Path

from daily import DAILY_SIZE
from helpers import make_book, make_db, reload_book
from web_app import create_app
from web_service import ServiceError, VocaService
from word_store import WordFileError, list_words, seed_words


class FlowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.book = root / "books" / "book.csv"
        make_book(self.book, 400, reviewed=400)
        self.now = date(2026, 11, 1)
        self.db, self.user_id = make_db(root / "voca.db", self.book)
        self.service = VocaService(self.db, self.user_id, root / "reports", rng=random.Random(11))
        self.app = create_app(self.service, today_fn=lambda: self.now)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def answer_all(self, session: str, first_answer_fn) -> dict:
        result = self.client.post("/api/quiz/answer", json={"session": session, "answer": "x"}).get_json()
        while not result["finished"]:
            result = self.client.post("/api/quiz/answer", json={"session": session, "answer": first_answer_fn}).get_json()
        return result

    def test_today_page_lists_daily_size_words(self) -> None:
        view = self.service.today_view(self.now)
        self.assertEqual(view["count"], DAILY_SIZE)
        self.assertEqual(len({word["english"] for word in view["words"]}), DAILY_SIZE)
        self.assertEqual(view["words"][0]["pronunciation"], "-")
        self.assertTrue(view["daily_ready"])
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_known_words_are_saved_and_counted(self) -> None:
        first = self.service.today_view(self.now)["words"][0]["english"]
        result = self.client.post("/api/today/known", json={"english": first, "known": True}).get_json()
        self.assertEqual(result["known_count"], 1)
        view = self.service.today_view(self.now)
        self.assertTrue(view["words"][0]["known"])
        self.assertFalse(view["words"][1]["known"])
        self.assertEqual(view["known_count"], 1)
        # 해제하면 다시 0개
        self.client.post("/api/today/known", json={"english": first.upper(), "known": False})
        self.assertEqual(self.service.today_view(self.now)["known_count"], 0)

    def test_known_rejects_word_not_in_today_list(self) -> None:
        response = self.client.post("/api/today/known", json={"english": "not-a-word", "known": True})
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())

    def test_abandoned_quiz_is_not_counted(self) -> None:
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        for _ in range(5):
            self.client.post("/api/quiz/answer", json={"session": started["session"], "answer": "x"})
        self.assertEqual(self.service.results(), [])
        self.assertEqual(self.service.day_detail(self.now)["sessions"], [])
        # 그만둔 뒤에도 일일 시험은 다시 볼 수 있다
        self.assertTrue(self.service.today_view(self.now)["daily_ready"])

    def test_quiz_page_is_focus_mode(self) -> None:
        page = self.client.get("/quiz?kind=daily").get_data(as_text=True)
        self.assertNotIn('aria-current=page', page)
        self.assertIn("그만두기", page)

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

    def test_today_complete_after_study_and_daily_quiz(self) -> None:
        # 2026-11-26: 오늘 할 일을 다 끝낸 시험이면 결과에 today_complete가 True, 홈에 축하 문구를 띄운다
        self.client.post("/today/study-done")
        self.assertFalse(self.service.today_view(self.now)["all_done"])
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        result = self.answer_all(started["session"], "정답아님")
        self.assertTrue(result["summary"]["today_complete"])
        self.assertEqual(result["summary"]["date"], "2026-11-01")
        self.assertTrue(self.service.today_view(self.now)["all_done"])
        self.assertIn("showTodayDone", self.client.get("/").get_data(as_text=True))

    def test_quiz_alone_does_not_complete_today(self) -> None:
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        result = self.answer_all(started["session"], "정답아님")
        self.assertFalse(result["summary"]["today_complete"])
        self.assertNotIn("showTodayDone(", self.client.get("/").get_data(as_text=True))
        # 시험을 먼저 보고 나중에 공부 완료를 눌러도 다 한 것으로 본다
        self.client.post("/today/study-done")
        self.assertTrue(self.service.today_view(self.now)["all_done"])

    def test_quiz_can_be_retaken_with_chosen_type(self) -> None:
        # 2026-11-26: 다 본 시험도 다시 볼 수 있고, 유형 하나를 골라 볼 수 있다
        self.client.post("/today/study-done")
        first = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.assertEqual(first["mode"], "mixed")
        done = self.answer_all(first["session"], "x")
        self.assertTrue(done["summary"]["today_complete"])
        again = self.client.post("/api/quiz/start", json={"kind": "daily", "mode": "ox"})
        self.assertEqual(again.status_code, 200)
        again = again.get_json()
        self.assertEqual(again["question"]["qtype"], "ox")
        result = self.answer_all(again["session"], "O")
        self.assertEqual(result["summary"]["mode_label"], "OX")
        # 다시 본 시험으로는 축하를 또 하지 않는다
        self.assertFalse(result["summary"]["today_complete"])
        self.assertEqual(len(self.service.day_detail(self.now)["sessions"]), 2)

    def test_static_files_have_version_in_url(self) -> None:
        # 2026-11-26: 고친 js가 브라우저 캐시 때문에 안 보이는 일이 없도록 주소에 수정 시각을 붙인다
        page = self.client.get("/quiz?kind=daily").get_data(as_text=True)
        self.assertRegex(page, r"/static/js/quiz\.js\?v=\d+")
        self.assertRegex(page, r"/static/style\.css\?v=\d+")
        self.assertEqual(self.client.get("/static/js/quiz.js?v=1").status_code, 200)

    def test_unknown_quiz_type_is_refused(self) -> None:
        response = self.client.post("/api/quiz/start", json={"kind": "daily", "mode": "essay"})
        self.assertEqual(response.status_code, 400)

    def test_home_shows_todo_and_today_page_moved(self) -> None:
        home = self.client.get("/").get_data(as_text=True)
        self.assertIn("오늘 할 일", home)
        self.assertIn('href="/today"', home)
        today_page = self.client.get("/today").get_data(as_text=True)
        # 2026-12-08: 오늘의 단어 화면의 목록은 기출 단어장 '오늘의 단어' 탭으로 옮겼다
        self.assertNotIn("word-list", today_page)
        self.assertIn('href="/words?view=today"', today_page)
        words_today = self.client.get("/words?view=today").get_data(as_text=True)
        self.assertEqual(words_today.count('class="know"'), 30)
        # 공부 완료 후에는 오늘의 단어 화면으로 돌아온다
        response = self.client.post("/today/study-done")
        self.assertTrue(response.headers["Location"].endswith("/today"))
        self.assertIn("남은 할 일 <b>1개</b>", self.client.get("/").get_data(as_text=True))

    def test_wrong_word_summary_shows_real_meaning(self) -> None:
        # 한→영 문항은 문제 자체가 뜻이고, OX 문항은 다른 단어의 뜻을 보여 줄 수 있다.
        # 어느 유형이든 틀린 단어 요약에는 그 단어의 실제 뜻이 나와야 한다.
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        result = self.answer_all(started["session"], "정답아님")
        book = {word.english: word.meaning_text for word in list_words(self.db)}
        self.assertGreater(len(result["summary"]["wrong"]), 0)
        for item in result["summary"]["wrong"]:
            self.assertEqual(item["meaning"], book[item["english"]])

    def test_daily_quiz_can_be_taken_again_same_day(self) -> None:
        # 2026-11-26 변경: 예전에는 하루 한 번만 볼 수 있었지만, 이제 다 본 뒤에도 다시 볼 수 있다
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.answer_all(started["session"], "x")
        response = self.client.post("/api/quiz/start", json={"kind": "daily"})
        self.assertEqual(response.status_code, 200)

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
        reload_book(self.db, self.book)
        view = self.service.today_view(self.now)
        self.assertEqual(view["count"], 10)
        self.assertFalse(view["daily_ready"])

    def test_daily_quiz_refused_with_too_few_reviewed(self) -> None:
        make_book(self.book, 400, reviewed=10, other="수정 필요")
        reload_book(self.db, self.book)
        response = self.client.post("/api/quiz/start", json={"kind": "daily"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("10개라서 20문항", response.get_json()["error"])

    def test_status_change_affects_today_list(self) -> None:
        make_book(self.book, 400, reviewed=0, other="수정 필요")
        reload_book(self.db, self.book)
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

    def test_report_pdf_is_created(self) -> None:
        # 2026-12-02: 맑은 고딕이 없는 환경(Linux 서버)에서도 내장 한글 CID 글꼴로 만든다 (작업계획 D-3)
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.answer_all(started["session"], "x")
        path = self.service.make_report(date(2026, 11, 1), date(2026, 11, 1))
        self.assertTrue(path.exists())
        self.assertEqual(path.read_bytes()[:4], b"%PDF")

    def test_only_reviewed_words_are_shown(self) -> None:
        # TC-01: 미검토 단어는 목록에 나오지 않는다 (FR-02, NFR-02)
        make_book(self.book, 400, reviewed=10, other="미검토")
        reload_book(self.db, self.book)
        view = self.service.today_view(self.now)
        self.assertEqual(view["count"], 10)
        self.assertTrue(all(word["reviewed"] for word in view["words"]))

    def test_no_reviewed_words_shows_guidance(self) -> None:
        make_book(self.book, 400, reviewed=0, other="미검토")
        reload_book(self.db, self.book)
        view = self.service.today_view(self.now)
        self.assertEqual(view["count"], 0)
        self.assertIn("검토 완료 단어가 없습니다", view["message"])

    def test_csv_format_error_has_line_number_and_loads_nothing(self) -> None:
        # TC-05 (2026-12-02 변경): 단어장은 DB에 있고 CSV는 적재할 때만 읽는다.
        # 형식이 틀린 CSV는 줄 번호가 든 오류를 내고, DB에는 한 단어도 넣지 않는다 (INV-08)
        bad = Path(self.temp.name) / "bad.csv"
        bad.write_text("english,meanings,review_status\nbanana,바나나,검토 완료\napple,,검토 완료\n", encoding="utf-8-sig")
        db, _ = make_db(Path(self.temp.name) / "other.db", Path(self.temp.name) / "none.csv", "other")
        with self.assertRaises(WordFileError) as context:
            seed_words(db, bad)
        self.assertIn("3번째 줄", str(context.exception))
        self.assertEqual(list_words(db), [])

    def test_quiz_survives_new_service_object(self) -> None:
        # ADR-11 재검토: 진행 중인 시험은 DB에 있으므로, 서버를 다시 켜도(서비스 객체를 새로 만들어도) 이어서 풀 수 있다
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.client.post("/api/quiz/answer", json={"session": started["session"], "answer": "x"})
        fresh = VocaService(self.db, self.user_id, Path(self.temp.name) / "reports", rng=random.Random(3))
        result = fresh.answer_quiz(started["session"], "x")
        self.assertEqual(result["next"]["number"], 3)

    def test_report_is_made_on_stats_page(self) -> None:
        # TC-08 (2026-12-02 변경): 보고서는 학습 현황 화면에서 만든다 (작업계획 D-3). 예전 /report 주소는 그쪽으로 보낸다
        page = self.client.get("/stats").get_data(as_text=True)
        self.assertIn('action="/report"', page)
        self.assertIn('name="start"', page)
        old = self.client.get("/report")
        self.assertEqual(old.status_code, 302)
        self.assertTrue(old.headers["Location"].endswith("/stats#report"))

    def test_report_error_returns_to_stats_page(self) -> None:
        response = self.client.post("/report", data={"start": "2026-11-05", "end": "2026-11-01"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/stats?error=", response.headers["Location"])
        self.assertTrue(response.headers["Location"].endswith("#report"))

    def test_results_show_per_question_and_type_accuracy(self) -> None:
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.answer_all(started["session"], "x")
        text = self.client.get("/results").get_data(as_text=True)
        self.assertIn("유형별 정답률", text)
        self.assertIn("×", text)
        session = self.service.results()[0]
        self.assertEqual(len(session["items"]), 20)
        self.assertEqual({item["type"] for item in session["items"]}, {"ko2en", "en2ko", "ox", "blank"})


    # --- 카드 모드와 복습 (4단계, VOCA-FR-011~013) ---

    def test_day_number_and_review_words_on_second_day(self) -> None:
        first = self.service.today_view(self.now)
        self.assertEqual(first["day_number"], 1)
        self.assertEqual(first["review_count"], 0)
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.answer_all(started["session"], "정답아님")
        self.now = date(2026, 11, 3)  # 하루 쉬어도 다음 공부일이 2일차
        second = self.service.today_view(self.now)
        self.assertEqual(second["day_number"], 2)
        self.assertEqual(second["review_count"], 6)  # 30개 × 20%
        self.assertEqual(second["count"], 36)
        review = [word["english"] for word in second["words"] if word["review"]]
        yesterday = {word["english"] for word in first["words"]}
        self.assertTrue(set(review) <= yesterday)  # 전날 단어와 전날 틀린 단어
        page = self.client.get("/today").get_data(as_text=True)
        self.assertIn("2일차 오늘의 단어", page)
        self.assertIn("복습 6개", page)

    def test_daily_size_follows_settings(self) -> None:
        from settings_store import save_settings
        save_settings(self.db, self.user_id, {"daily_size": 12, "review_ratio": 0})
        self.assertEqual(self.service.today_view(self.now)["count"], 12)

    def test_card_mode_page(self) -> None:
        page = self.client.get("/study/cards")
        self.assertEqual(page.status_code, 200)
        text = page.get_data(as_text=True)
        self.assertIn("1일차 낱말카드", text)
        self.assertIn('id="flash"', text)
        self.assertNotIn('id="word-list"', text)
        self.assertIn("TODAY_WORDS", text)
        # 2026-12-08: 오늘의 단어 화면에서 '카드 모드' 버튼은 뺐다 (같은 낱말카드라서). 주소는 남겨 둔다
        self.assertNotIn('href="/study/cards"', self.client.get("/today").get_data(as_text=True))


    # --- 문제 수 고르기 (VOCA-FR-021, 2026-12-02) ---

    def test_quiz_size_can_be_chosen(self) -> None:
        for size in (10, 30):
            started = self.client.post("/api/quiz/start", json={"kind": "daily", "size": size}).get_json()
            self.assertEqual(started["total"], size)
            result = self.answer_all(started["session"], "x")
            self.assertEqual(result["summary"]["total"], size)
        self.assertEqual([session["total"] for session in self.service.results()], [30, 10])
        # 일일 시험은 문제 수와 상관없이 오늘 할 일을 채운다
        self.assertTrue(self.service.today_view(self.now)["daily_done"])

    def test_quiz_size_must_be_10_20_30(self) -> None:
        for size in (15, 0, "many"):
            response = self.client.post("/api/quiz/start", json={"kind": "daily", "size": size})
            self.assertEqual(response.status_code, 400)
        # 문제 수를 보내지 않으면 20문항
        self.assertEqual(self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()["total"], 20)


    # --- 학습 진척 통계 (6단계, VOCA-FR-031~034) ---

    def test_stats_from_db_history(self) -> None:
        view = self.service.today_view(self.now)
        first, second = view["words"][0]["english"], view["words"][1]["english"]
        for english in (first, second):
            self.client.post("/api/today/known", json={"english": english, "known": True})
        started = self.client.post("/api/quiz/start", json={"kind": "daily", "size": 10}).get_json()
        self.answer_all(started["session"], "정답아님")
        self.now = date(2026, 11, 2)
        started = self.client.post("/api/quiz/start", json={"kind": "daily", "size": 10}).get_json()
        self.answer_all(started["session"], "정답아님")

        stats = self.service.stats(self.now, top=5)
        self.assertEqual(stats["current_day"], 2)
        self.assertEqual(stats["memorized"], {"memorized": 2, "total": 400, "rate": 0})
        self.assertEqual([row["number"] for row in stats["session_trend"]], [1, 2])
        self.assertEqual([row["date"] for row in stats["daily_trend"]], ["2026-11-01", "2026-11-02"])
        self.assertEqual(sum(row["total"] for row in stats["daily_trend"]), 20)
        self.assertLessEqual(len(stats["top_wrong"]), 5)
        wrong = stats["top_wrong"]
        self.assertTrue(all(wrong[i]["wrong"] >= wrong[i + 1]["wrong"] for i in range(len(wrong) - 1)))
        # 상위 단어의 틀린 횟수는 문항 이력(quiz_items)에서 센 값과 같다 (FR-034: DB 이력으로 계산)
        with self.db.connect() as conn:
            counted = conn.execute(
                "SELECT COUNT(*) FROM quiz_items WHERE LOWER(english) = LOWER(?) AND is_correct = 0", (wrong[0]["english"],)
            ).fetchone()[0]
        self.assertEqual(wrong[0]["wrong"], counted)
        self.assertTrue(stats["session_chart"]["points"])

    def test_stats_page_shows_charts_and_top_choice(self) -> None:
        started = self.client.post("/api/quiz/start", json={"kind": "daily"}).get_json()
        self.answer_all(started["session"], "정답아님")
        page = self.client.get("/stats?top=5").get_data(as_text=True)
        for text in ("현재 일차", "암기한 단어", "회차별 정답률", "날짜별 정답률", "자주 틀리는 단어", "rate-chart", "표로 보기"):
            self.assertIn(text, page)
        self.assertIn('aria-current=true', page)
        self.assertEqual(self.client.get("/stats?top=999").status_code, 200)  # 없는 값이면 10개

    def test_stats_page_without_history(self) -> None:
        page = self.client.get("/stats").get_data(as_text=True)
        self.assertIn("아직 끝까지 푼 시험이 없어요", page)
        self.assertNotIn("<svg viewBox", page)


if __name__ == "__main__":
    unittest.main()
