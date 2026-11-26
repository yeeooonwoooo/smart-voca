#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-13 - 스마트보카 - 로그인 모드 테스트 (로그인 전 홈, 로그인, 회원가입, 사용자별 기록, 관리 화면, CSRF)
# 2026-11-26 - 처음 설정 화면 대신 첫 가입자가 관리자가 되도록 바뀐 것에 맞춰 수정
# 파일 위치: tests/test_auth.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import json
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path

from helpers import make_book
from user_store import UserError, UserStore
from web_app import create_app
from word_store import load_word_csv


class AuthTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name)
        self.book = self.data / "books" / "book.csv"
        make_book(self.book, 120)
        self.app = create_app(today_fn=lambda: date(2026, 11, 1), data_dir=self.data, book_path=self.book)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.temp.cleanup()

    # --- 도우미 ---

    def token(self, client=None) -> str:
        with (client or self.client).session_transaction() as session:
            return session.get("csrf", "")

    def setup_admin(self) -> None:
        # 계정이 없을 때 처음 가입한 사람이 관리자가 된다
        self.client.post(
            "/signup",
            data={"username": "teacher", "password": "secret123", "password2": "secret123", "display_name": "선생님"},
        )

    def signup(self, client, username: str) -> None:
        client.post("/signup", data={"username": username, "password": "pass1234", "password2": "pass1234"})

    # --- 로그인 전 홈, 첫 가입, 로그인 ---

    def test_first_visit_shows_guest_home(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn('href="/login"', page)
        self.assertIn('href="/signup"', page)
        self.assertNotIn("관리자 계정", page)

    def test_old_setup_url_goes_to_signup(self) -> None:
        response = self.client.get("/setup")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/signup", response.headers["Location"])

    def test_login_page_is_plain_login_even_without_users(self) -> None:
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertNotIn("관리자 계정", page)
        self.assertIn("회원가입", page)

    def test_only_first_signup_becomes_admin(self) -> None:
        self.setup_admin()
        self.signup(self.app.test_client(), "student1")
        roles = {user["username"]: user["role"] for user in json.loads((self.data / "users.json").read_text(encoding="utf-8"))["users"]}
        self.assertEqual(roles, {"teacher": "admin", "student1": "user"})

    def test_setup_creates_admin_and_logs_in(self) -> None:
        self.setup_admin()
        self.assertEqual(self.client.get("/").status_code, 200)
        users = json.loads((self.data / "users.json").read_text(encoding="utf-8"))["users"]
        self.assertEqual(users[0]["role"], "admin")
        # 비밀번호 원문은 저장하지 않는다
        self.assertNotIn("secret123", (self.data / "users.json").read_text(encoding="utf-8"))

    def test_setup_moves_legacy_records_to_admin(self) -> None:
        (self.data / "progress.json").write_text('{"start_date": null, "shown": [], "days": {}}', encoding="utf-8")
        self.setup_admin()
        self.assertFalse((self.data / "progress.json").exists())
        self.assertTrue((self.data / "users" / "teacher" / "progress.json").exists())

    def test_login_required_after_logout(self) -> None:
        self.setup_admin()
        logout = self.client.post("/logout", data={"csrf_token": self.token()})
        self.assertEqual(logout.headers["Location"], "/")
        self.assertIn('href="/signup"', self.client.get("/").get_data(as_text=True))
        response = self.client.get("/today")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])
        self.assertEqual(self.client.post("/api/quiz/start", json={"kind": "daily"}).status_code, 401)

    def test_wrong_password_is_rejected(self) -> None:
        self.setup_admin()
        self.client.post("/logout", data={"csrf_token": self.token()})
        response = self.client.post("/login", data={"username": "teacher", "password": "nope"})
        self.assertEqual(response.status_code, 401)
        response = self.client.post("/login", data={"username": "TEACHER", "password": "secret123", "next": "/stats"})
        self.assertEqual(response.headers["Location"], "/stats")

    def test_login_ignores_outside_next(self) -> None:
        self.setup_admin()
        self.client.post("/logout", data={"csrf_token": self.token()})
        response = self.client.post("/login", data={"username": "teacher", "password": "secret123", "next": "//evil.example"})
        self.assertEqual(response.headers["Location"], "/")

    def test_signup_validates_input(self) -> None:
        self.setup_admin()
        other = self.app.test_client()
        bad = other.post("/signup", data={"username": "A!", "password": "pass1234", "password2": "pass1234"})
        self.assertEqual(bad.status_code, 400)
        dup = other.post("/signup", data={"username": "teacher", "password": "pass1234", "password2": "pass1234"})
        self.assertEqual(dup.status_code, 400)

    # --- 사용자별 기록 ---

    def test_records_are_separate_per_user(self) -> None:
        self.setup_admin()
        student = self.app.test_client()
        self.signup(student, "student1")
        token = self.token(student)
        first = self.client.get("/today")  # 관리자도 오늘의 단어를 정한다
        self.assertEqual(first.status_code, 200)
        student.get("/today")
        # 오늘의 단어는 무작위라서, 학생 진도 파일에서 오늘 목록의 첫 단어를 쓴다
        student_file = self.data / "users" / "student1" / "progress.json"
        word = json.loads(student_file.read_text(encoding="utf-8"))["days"]["2026-11-01"]["words"][0]
        response = student.post("/api/today/known", json={"english": word, "known": True}, headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 200)
        student_state = json.loads((self.data / "users" / "student1" / "progress.json").read_text(encoding="utf-8"))
        admin_state = json.loads((self.data / "users" / "teacher" / "progress.json").read_text(encoding="utf-8"))
        self.assertEqual(student_state["days"]["2026-11-01"]["known"], [word])
        self.assertEqual(admin_state["days"]["2026-11-01"].get("known", []), [])

    def test_post_without_csrf_token_is_refused(self) -> None:
        self.setup_admin()
        self.client.get("/today")
        admin_file = self.data / "users" / "teacher" / "progress.json"
        word = json.loads(admin_file.read_text(encoding="utf-8"))["days"]["2026-11-01"]["words"][0]
        response = self.client.post("/api/today/known", json={"english": word, "known": True})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post("/today/study-done").status_code, 400)

    def test_change_password(self) -> None:
        self.setup_admin()
        self.client.post(
            "/account/password",
            data={"csrf_token": self.token(), "current_password": "secret123", "new_password": "newpass99", "new_password2": "newpass99"},
        )
        self.client.post("/logout", data={"csrf_token": self.token()})
        ok = self.client.post("/login", data={"username": "teacher", "password": "newpass99"})
        self.assertEqual(ok.status_code, 302)

    # --- 관리 화면 ---

    def test_admin_pages_are_admin_only(self) -> None:
        self.setup_admin()
        student = self.app.test_client()
        self.signup(student, "student1")
        self.assertEqual(student.get("/admin/users").status_code, 403)
        self.assertEqual(student.get("/admin/words").status_code, 403)
        page = self.client.get("/admin/users").get_data(as_text=True)
        self.assertIn("student1", page)

    def test_admin_resets_password_and_deletes_user(self) -> None:
        self.setup_admin()
        student = self.app.test_client()
        self.signup(student, "student1")
        page = self.client.post("/admin/users/student1/reset", data={"csrf_token": self.token()}, follow_redirects=True)
        temporary = re.search(r"임시 비밀번호: (\S+)", page.get_data(as_text=True)).group(1)
        login = self.app.test_client().post("/login", data={"username": "student1", "password": temporary})
        self.assertEqual(login.status_code, 302)

        # 확인 칸이 틀리면 지우지 않는다
        self.client.post("/admin/users/student1/delete", data={"csrf_token": self.token(), "confirm": "x"})
        self.assertTrue((self.data / "users" / "student1").exists())
        self.client.post("/admin/users/student1/delete", data={"csrf_token": self.token(), "confirm": "student1"})
        self.assertFalse((self.data / "users" / "student1").exists())

    def test_last_admin_cannot_be_demoted(self) -> None:
        store = UserStore(self.data / "users.json", self.data / "users")
        store.create("boss", "secret123", role="admin")
        with self.assertRaises(UserError):
            store.update("boss", role="user")

    def test_admin_edits_and_adds_words(self) -> None:
        self.setup_admin()
        token = self.token()
        self.client.post(
            "/admin/words/save",
            data={"csrf_token": token, "original": "word000", "english": "word000", "meanings": "고친 뜻/둘째 뜻",
                  "pronunciation": "/wɜːd/", "example1": "A word000 here.", "review_status": "수정 필요"},
        )
        self.client.post(
            "/admin/words/save",
            data={"csrf_token": token, "english": "brandnew", "meanings": "새 단어", "review_status": "검토 완료"},
        )
        words = {word.english: word for word in load_word_csv(self.book)}
        self.assertEqual(words["word000"].meanings, ["고친 뜻", "둘째 뜻"])
        self.assertEqual(words["word000"].review_status, "수정 필요")
        self.assertIn("brandnew", words)
        self.assertTrue(list(self.book.parent.glob("_backup_*.csv")))
        # 중복 단어는 거절한다
        dup = self.client.post("/admin/words/save", data={"csrf_token": token, "english": "word001", "meanings": "뜻"})
        self.assertEqual(dup.status_code, 400)
        listing = self.client.get("/admin/words?q=brandnew").get_data(as_text=True)
        self.assertIn("brandnew", listing)


if __name__ == "__main__":
    unittest.main()
