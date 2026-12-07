#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-13 - 스마트보카 - 로그인 모드 테스트 (로그인 전 홈, 로그인, 회원가입, 사용자별 기록, 관리 화면, CSRF)
# 2026-11-26 - 처음 설정 화면 대신 첫 가입자가 관리자가 되도록 바뀐 것에 맞춰 수정
# 2026-12-02 - SQLite 전환: 계정·진도 확인을 users.json/progress.json 대신 DB로, 예전 기록 옮기기 테스트는 DB 생성 테스트로 교체
# 파일 위치: tests/test_auth.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import io
import os
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path

from helpers import make_book  # src 경로를 sys.path에 넣으므로 먼저 가져온다
from db import TABLES, Database
from progress_store import read_state
from user_store import UserError, UserStore
from web_app import create_app
from word_store import list_words


class AuthTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name)
        self.book = self.data / "books" / "book.csv"
        make_book(self.book, 120)
        self.app = create_app(today_fn=lambda: date(2026, 11, 1), data_dir=self.data, book_path=self.book, demo_accounts=False)
        self.client = self.app.test_client()
        self.db = Database(self.data / "voca.db")
        self.users = UserStore(self.db, self.data / "reports")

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

    def today_words(self, username: str) -> dict:
        state = read_state(self.db, self.users.get(username)["id"])
        return state["days"]["2026-11-01"]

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
        roles = {user["username"]: user["role"] for user in self.users.list_users()}
        self.assertEqual(roles, {"teacher": "admin", "student1": "user"})

    def test_setup_creates_admin_and_logs_in(self) -> None:
        self.setup_admin()
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.users.list_users()[0]["role"], "admin")
        # 비밀번호 원문은 저장하지 않고, 화면용 사용자 정보에는 해시도 넣지 않는다
        with self.db.connect() as conn:
            stored = conn.execute("SELECT password_hash FROM users WHERE username = 'teacher'").fetchone()[0]
        self.assertNotIn("secret123", stored)
        self.assertNotIn("password_hash", self.users.get("teacher"))

    def test_empty_db_creates_tables_and_loads_words(self) -> None:
        # VOCA-NFR-003: 빈 DB에서 시작하면 테이블을 만들고 단어장을 적재한다. 다시 시작해도 두 번 넣지 않는다
        self.assertEqual(self.db.table_names(), sorted(TABLES))
        self.assertEqual(len(list_words(self.db)), 120)
        create_app(today_fn=lambda: date(2026, 11, 1), data_dir=self.data, book_path=self.book, demo_accounts=False)
        self.assertEqual(len(list_words(self.db)), 120)

    def test_records_survive_restart(self) -> None:
        self.setup_admin()
        self.client.post("/today/study-done", data={"csrf_token": self.token()})
        restarted = create_app(today_fn=lambda: date(2026, 11, 1), data_dir=self.data, book_path=self.book, demo_accounts=False).test_client()
        restarted.post("/login", data={"username": "teacher", "password": "secret123"})
        self.assertIn("남은 할 일 <b>1개</b>", restarted.get("/").get_data(as_text=True))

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
        # 오늘의 단어는 무작위라서, 학생 진도에서 오늘 목록의 첫 단어를 쓴다
        word = self.today_words("student1")["words"][0]
        response = student.post("/api/today/known", json={"english": word, "known": True}, headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.today_words("student1")["known"], [word])
        self.assertEqual(self.today_words("teacher")["known"], [])
        # 암기 이력(VOCA-FR-014)도 학생 것만 남는다: 사용자, 시각, 단어, 일차
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT u.username, w.english_key, l.day_number, l.action, l.created_at FROM study_log l"
                " JOIN users u ON u.id = l.user_id JOIN words w ON w.id = l.word_id"
            ).fetchall()
        self.assertEqual([(r[0], r[1], r[2], r[3]) for r in rows], [("student1", word, 1, "known")])
        self.assertTrue(rows[0][4])

    def test_post_without_csrf_token_is_refused(self) -> None:
        self.setup_admin()
        self.client.get("/today")
        word = self.today_words("teacher")["words"][0]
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
        student.get("/today")
        student_id = self.users.get("student1")["id"]
        self.client.post("/admin/users/student1/delete", data={"csrf_token": self.token(), "confirm": "x"})
        self.assertIsNotNone(self.users.get("student1"))
        self.client.post("/admin/users/student1/delete", data={"csrf_token": self.token(), "confirm": "student1"})
        self.assertIsNone(self.users.get("student1"))
        # 그 사람의 진도 행도 함께 지워진다 (ON DELETE CASCADE)
        with self.db.connect() as conn:
            left = conn.execute("SELECT COUNT(*) FROM study_day_words WHERE user_id = ?", (student_id,)).fetchone()[0]
        self.assertEqual(left, 0)

    def test_last_admin_cannot_be_demoted(self) -> None:
        store = self.users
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
        words = {word.english: word for word in list_words(self.db)}
        self.assertEqual(words["word000"].meanings, ["고친 뜻", "둘째 뜻"])
        self.assertEqual(words["word000"].review_status, "수정 필요")
        self.assertIn("brandnew", words)
        # 단어장 원본 CSV는 바뀌지 않는다 (DB에만 저장)
        self.assertNotIn("brandnew", self.book.read_text(encoding="utf-8-sig"))
        # 중복 단어는 거절한다
        dup = self.client.post("/admin/words/save", data={"csrf_token": token, "english": "word001", "meanings": "뜻"})
        self.assertEqual(dup.status_code, 400)
        listing = self.client.get("/admin/words?q=brandnew").get_data(as_text=True)
        self.assertIn("brandnew", listing)


    # --- 단어 등록·삭제·찾아보기 (3단계, VOCA-FR-001~004) ---

    def test_admin_imports_csv_with_duplicate_rule(self) -> None:
        self.setup_admin()
        data = "영단어,뜻\nword000,다른 뜻\nnewone,새 단어\nnewtwo,둘째\nNEWONE,겹침\n".encode("utf-8")
        response = self.client.post(
            "/admin/words/import",
            data={"csrf_token": self.token(), "review_status": "검토 완료", "file": (io.BytesIO(data), "words.csv")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("새로 넣은 단어 <b>2개</b>", page)
        self.assertIn("건너뛴 단어 <b>1개</b>", page)
        words = {word.english: word for word in list_words(self.db)}
        self.assertEqual(len(words), 122)
        self.assertEqual(words["word000"].meanings, ["뜻000", "대체000"])  # 기존 뜻은 그대로

    def test_import_error_adds_nothing(self) -> None:
        self.setup_admin()
        data = "영단어,뜻\nnewone,새 단어\nbad,\n".encode("utf-8")
        response = self.client.post(
            "/admin/words/import",
            data={"csrf_token": self.token(), "file": (io.BytesIO(data), "bad.csv")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("3번째 줄", response.get_data(as_text=True))
        self.assertEqual(len(list_words(self.db)), 120)

    def test_upload_over_20mb_is_refused(self) -> None:
        self.setup_admin()
        big = b"a,b\n" * (5 * 1024 * 1024 + 1)
        response = self.client.post(
            "/admin/words/import",
            data={"csrf_token": self.token(), "file": (io.BytesIO(big), "big.csv")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 413)

    def test_admin_deletes_word_with_confirmation(self) -> None:
        self.setup_admin()
        self.client.post("/admin/words/delete", data={"csrf_token": self.token(), "english": "word005", "confirm": "x"})
        self.assertIn("word005", {word.english for word in list_words(self.db)})
        self.client.post("/admin/words/delete", data={"csrf_token": self.token(), "english": "word005", "confirm": "word005"})
        self.assertNotIn("word005", {word.english for word in list_words(self.db)})

    def test_student_can_search_words_but_not_edit(self) -> None:
        self.setup_admin()
        student = self.app.test_client()
        self.signup(student, "student1")
        # 2026-12-08: 기출 단어장은 배운 단어만 보여 준다. 오늘의 단어를 받은 뒤 그 단어로 찾는다
        learned = student.get("/words").get_data(as_text=True)
        first, second = re.findall(r'class="en" lang="en">(word\d+)', learned)[:2]
        by_english = student.get(f"/words?q={first.upper()}").get_data(as_text=True)
        self.assertIn(first, by_english)
        self.assertIn("1개 찾음", by_english)
        by_meaning = student.get(f"/words?q=대체{second[4:]}").get_data(as_text=True)
        self.assertIn(second, by_meaning)
        token = self.token(student)
        self.assertEqual(student.post("/admin/words/delete", data={"csrf_token": token, "english": "word001", "confirm": "word001"}).status_code, 403)
        self.assertEqual(student.post("/admin/words/import", data={"csrf_token": token}).status_code, 403)


    # --- 관리자 화면 분리 (작업계획_261202_관리자 화면 분리 v0.1, TC-A1~A4) ---

    def test_a1_admin_pages_use_admin_layout(self) -> None:
        self.setup_admin()
        page = self.client.get("/admin/users").get_data(as_text=True)
        self.assertIn("admin-nav", page)
        self.assertIn('href="/admin/users"', page)
        self.assertIn('href="/admin/words"', page)
        self.assertIn("학습 화면으로", page)
        self.assertNotIn("학습하기", page)  # 학습 메뉴는 섞이지 않는다
        for path in ("/admin/words", "/admin/words/import", "/admin/words/edit?english=word000"):
            self.assertIn("admin-nav", self.client.get(path).get_data(as_text=True), path)

    def test_a2_user_pages_have_no_admin_menu(self) -> None:
        self.setup_admin()
        for path in ("/", "/today", "/words", "/stats"):
            page = self.client.get(path).get_data(as_text=True)
            self.assertNotIn('href="/admin/users"', page, path)
            self.assertNotIn('href="/admin/words"', page, path)
            self.assertNotIn("admin-nav", page, path)
        # 관리자에게는 프로필 메뉴에 관리 화면 입구 하나만 있다
        self.assertIn('href="/admin"', self.client.get("/").get_data(as_text=True))

    def test_a3_student_cannot_open_admin_pages(self) -> None:
        self.setup_admin()
        student = self.app.test_client()
        self.signup(student, "student1")
        for path in ("/admin", "/admin/users", "/admin/words"):
            response = student.get(path)
            self.assertEqual(response.status_code, 403, path)
            self.assertNotIn("admin-nav", response.get_data(as_text=True))
        self.assertNotIn('href="/admin"', student.get("/").get_data(as_text=True))

    def test_a4_admin_login_goes_home(self) -> None:
        self.setup_admin()
        self.client.post("/logout", data={"csrf_token": self.token()})
        response = self.client.post("/login", data={"username": "teacher", "password": "secret123"})
        self.assertEqual(response.headers["Location"], "/")

    def test_admin_entrance_redirects_to_user_management(self) -> None:
        self.setup_admin()
        response = self.client.get("/admin")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/admin/users"))


    # --- 7단계: 시연 계정, 설정, 순위표 (VOCA-FR-041~062) ---

    def test_demo_accounts_created_on_empty_db(self) -> None:
        # 빈 DB에서 앱을 시작하면 시연용 계정이 생긴다. 다시 시작해도 한 번만 (ADR-20)
        from demo_accounts import DEMO_ACCOUNTS
        demo_dir = self.data / "demo"
        create_app(data_dir=demo_dir, book_path=self.book)
        create_app(data_dir=demo_dir, book_path=self.book)
        store = UserStore(Database(demo_dir / "voca.db"), demo_dir / "reports")
        users = {user["username"]: user for user in store.list_users()}
        self.assertEqual(set(users), {name for name, *_ in DEMO_ACCOUNTS})
        self.assertEqual(users["demo1"]["role"], "admin")
        self.assertEqual(users["demo2"]["role"], "user")
        self.assertTrue(all(user["is_public"] for user in users.values()))
        # 리포에는 해시만 있다: 코드에 원문 비밀번호가 없다
        source = (Path(__file__).resolve().parents[1] / "src" / "demo_accounts.py").read_text(encoding="utf-8")
        self.assertNotIn("password=", source)
        self.assertTrue(all(item[3].startswith(("scrypt:", "pbkdf2:")) for item in DEMO_ACCOUNTS))

    def test_password_reset_from_account_page(self) -> None:
        # 2026-12-08: 로그인한 사람이 요청 → 관리자 승인 → 내 계정에서 지금 비밀번호 없이 새 비밀번호를 정한다
        self.setup_admin()
        student = self.app.test_client()
        self.signup(student, "student1")
        page = student.post("/account/reset-request", data={"csrf_token": self.token(student)}, follow_redirects=True)
        self.assertIn("초기화를 요청했어요", page.get_data(as_text=True))
        self.assertIn("관리자 승인 대기 중", student.get("/account").get_data(as_text=True))
        # 승인 전에는 새 비밀번호를 정할 수 없다
        early = student.post("/account/reset-complete", data={"csrf_token": self.token(student), "new_password": "newpass1",
                                                              "new_password2": "newpass1"}, follow_redirects=True)
        self.assertIn("아직 관리자가 승인하지 않았어요", early.get_data(as_text=True))
        # 학생은 승인할 수 없다
        self.assertEqual(student.post("/admin/users/student1/reset-approve", data={"csrf_token": self.token(student)}).status_code, 403)
        # 관리자: 메뉴 숫자, 승인 버튼. 승인하면 숫자가 사라진다
        self.assertIn('class="count-badge"', self.client.get("/").get_data(as_text=True))
        self.assertIn('action="/admin/users/student1/reset-approve"', self.client.get("/admin/users").get_data(as_text=True))
        self.client.post("/admin/users/student1/reset-approve", data={"csrf_token": self.token()})
        self.assertNotIn('class="count-badge"', self.client.get("/").get_data(as_text=True))
        self.assertIn("승인됨", self.client.get("/admin/users").get_data(as_text=True))
        # 학생: 내 계정에 '새 비밀번호 정하기'가 나오고, 바꾸면 요청이 닫힌다
        self.assertIn('action="/account/reset-complete"', student.get("/account").get_data(as_text=True))
        done = student.post("/account/reset-complete", data={"csrf_token": self.token(student), "new_password": "newpass1",
                                                             "new_password2": "newpass1"}, follow_redirects=True)
        self.assertIn("새 비밀번호로 바꿨어요", done.get_data(as_text=True))
        self.assertIsNotNone(self.users.authenticate("student1", "newpass1"))
        self.assertEqual(self.users.pending_resets(), [])

    def test_password_reset_with_code_before_login(self) -> None:
        # 로그인하지 못하는 사람: 아이디로 요청 → 요청 코드 → 관리자 승인 → 아이디 + 코드로 새 비밀번호
        self.setup_admin()
        student = self.app.test_client()
        self.signup(student, "student1")
        visitor = self.app.test_client()
        self.assertIn('href="/forgot"', visitor.get("/login").get_data(as_text=True))
        page = visitor.post("/forgot", data={"username": "Student1"}).get_data(as_text=True)
        code = re.search(r'<strong lang="en">([A-Z0-9]{6})</strong>', page).group(1)
        # 없는 아이디도 똑같이 코드가 나온다 (아이디가 있는지 알려 주지 않는다)
        self.assertRegex(visitor.post("/forgot", data={"username": "nobody"}).get_data(as_text=True), r'<strong lang="en">[A-Z0-9]{6}</strong>')
        self.assertEqual([item["username"] for item in self.users.pending_resets()], ["student1"])

        def complete(code_value, password="newpass1"):
            return visitor.post("/forgot/complete", data={"username": "student1", "code": code_value,
                                                          "new_password": password, "new_password2": password})
        self.assertIn("아직 관리자가 승인하지 않았어요", complete(code).get_data(as_text=True))
        self.client.post("/admin/users/student1/reset-approve", data={"csrf_token": self.token()})
        wrong = complete("ZZZZZZ")
        self.assertEqual(wrong.status_code, 400)
        self.assertIn("아이디나 요청 코드가 맞지 않아요", wrong.get_data(as_text=True))
        ok = complete(code.lower())  # 소문자로 넣어도 된다
        self.assertIn("새 비밀번호로 로그인해 주세요", ok.get_data(as_text=True))
        self.assertIsNotNone(self.users.authenticate("student1", "newpass1"))
        # 코드는 한 번만 쓸 수 있다
        self.assertIn("아이디나 요청 코드가 맞지 않아요", complete(code, "other123").get_data(as_text=True))

    def test_password_reset_code_limits(self) -> None:
        # 5번 틀리면 요청이 닫히고, 승인 후 24시간이 지나면 만료된다
        self.setup_admin()
        student = self.app.test_client()
        self.signup(student, "student1")
        self.users.request_reset("student1")
        self.users.approve_reset("student1")
        for _ in range(4):
            with self.assertRaises(UserError):
                self.users.complete_reset("student1", "ZZZZZZ", "newpass1")
        with self.assertRaisesRegex(UserError, "5번 틀려서"):
            self.users.complete_reset("student1", "ZZZZZZ", "newpass1")
        self.assertEqual(self.users.pending_resets(), [])
        code = self.users.request_reset("student1")
        self.users.approve_reset("student1")
        with self.db.connect() as conn:
            conn.execute("UPDATE password_reset_requests SET approved_at = '2000-01-01T00:00:00+09:00' WHERE handled_at IS NULL")
        self.assertEqual(self.users.reset_status("student1"), "expired")
        with self.assertRaisesRegex(UserError, "만료"):
            self.users.complete_reset("student1", code, "newpass1")
        # 관리자가 임시 비밀번호를 직접 만들면 요청도 닫힌다 (예비 방법)
        self.client.post("/admin/users/student1/reset", data={"csrf_token": self.token()})
        self.assertEqual(self.users.pending_resets(), [])

    def test_profile_can_be_customized(self) -> None:
        # 2026-12-08: 프로필 꾸미기 — 이름, 아바타 색·글자(2자), 한 줄 소개(40자)
        self.setup_admin()
        token = self.token()
        response = self.client.post("/account/profile", data={
            "csrf_token": token, "display_name": "선생님", "avatar_color": "sky", "avatar_text": "ABC",
            "bio": "  하루   30단어   도전 중!  " + "가" * 50,
        }, follow_redirects=True)
        self.assertIn("프로필을 저장했어요", response.get_data(as_text=True))
        user = self.users.get("teacher")
        self.assertEqual((user["display_name"], user["avatar_color"], user["avatar_text"]), ("선생님", "sky", "AB"))
        self.assertTrue(user["bio"].startswith("하루 30단어 도전 중!"))
        self.assertEqual(len(user["bio"]), 40)
        home = self.client.get("/").get_data(as_text=True)
        self.assertIn('class="avatar av-sky">AB</span>', home)
        self.assertIn("하루 30단어 도전 중!", home)
        bad = self.client.post("/account/profile", data={"csrf_token": token, "avatar_color": "black"}, follow_redirects=True)
        self.assertIn("아바타 색이 올바르지 않습니다", bad.get_data(as_text=True))

    def test_settings_page_saves_values_and_public_flag(self) -> None:
        self.setup_admin()
        token = self.token()
        self.assertEqual(self.client.get("/settings").status_code, 200)
        response = self.client.post(
            "/settings",
            data={"csrf_token": token, "daily_size": "15", "review_ratio": "40", "quiz_size": "10", "quiz_mode": "ox", "is_public": "1"},
            follow_redirects=True,
        )
        self.assertIn("설정을 저장했어요", response.get_data(as_text=True))
        from settings_store import get_settings
        user = self.users.get("teacher")
        # 2026-12-08: 시험 기본값은 설정 화면에서 뺐다. 보내도 바뀌지 않는다
        self.assertEqual(get_settings(self.db, user["id"]), {"daily_size": 15, "review_ratio": 40, "quiz_size": 20, "quiz_mode": "mixed"})
        self.assertNotIn('name="quiz_mode"', self.client.get("/settings").get_data(as_text=True))
        self.assertEqual(user["is_public"], 1)
        # 시험 화면에서 고른 문제 수·형식이 다음 기본값으로 저장된다 (VOCA-FR-062)
        self.client.get("/today")
        started = self.client.post("/api/quiz/start", json={"kind": "daily", "size": 10, "mode": "ox"},
                                   headers={"X-CSRF-Token": token})
        self.assertEqual(started.status_code, 200, started.get_data(as_text=True))
        self.assertEqual(get_settings(self.db, user["id"])["quiz_size"], 10)
        self.assertEqual(get_settings(self.db, user["id"])["quiz_mode"], "ox")
        self.assertIn('"size": 10', self.client.get("/quiz?kind=daily").get_data(as_text=True))
        self.assertEqual(len(self.today_words("teacher")["words"]), 15)
        bad = self.client.post(
            "/settings", data={"csrf_token": token, "daily_size": "500", "review_ratio": "20", "quiz_size": "20", "quiz_mode": "mixed"},
            follow_redirects=True,
        )
        self.assertIn("5~100", bad.get_data(as_text=True))

    def test_ranking_shows_only_public_accounts(self) -> None:
        self.setup_admin()
        student = self.app.test_client()
        self.signup(student, "student1")
        hidden = self.app.test_client()
        self.signup(hidden, "student2")
        self.users.set_public("student1", True)
        # 2026-12-08: 순위표는 홈 맨 아래로 옮겼다. 예전 주소는 그 자리로 보낸다
        self.assertEqual(self.client.get("/ranking").headers["Location"], "/#ranking")
        page = self.client.get("/").get_data(as_text=True).split('id="ranking"', 1)[1]
        self.assertIn("student1", page)
        self.assertIn("teacher", page)  # 나는 비공개여도 보인다
        self.assertNotIn("student2", page)
        self.assertIn("내 학습 현황은 지금 비공개", page)
        # 공개한 계정의 현황은 보기만 가능, 비공개 계정은 막힌다
        view = self.client.get("/users/student1/stats")
        self.assertEqual(view.status_code, 200)
        text = view.get_data(as_text=True)
        self.assertIn("보기만 할 수 있어요", text)
        self.assertNotIn('action="/report"', text)
        self.assertEqual(self.client.get("/users/student2/stats").status_code, 403)
        self.assertEqual(self.client.get("/users/nobody/stats").status_code, 404)
        self.assertEqual(student.get("/users/student1/stats").headers["Location"], "/stats")

    @unittest.skipUnless(os.environ.get("SMARTVOCA_DEMO_USER_PASSWORD"), "시연 계정 비밀번호는 리포에 없다 (환경변수로 줄 때만 확인)")
    def test_demo_accounts_can_see_each_other(self) -> None:
        demo_dir = self.data / "demo_view"
        app = create_app(today_fn=lambda: date(2026, 11, 1), data_dir=demo_dir, book_path=self.book)
        client = app.test_client()
        password = os.environ["SMARTVOCA_DEMO_USER_PASSWORD"]
        self.assertEqual(client.post("/login", data={"username": "demo2", "password": password}).status_code, 302)
        page = client.get("/").get_data(as_text=True).split('id="ranking"', 1)[1]
        self.assertIn("demo1", page)
        self.assertEqual(client.get("/users/demo1/stats").status_code, 200)


    def test_demo_accounts_are_reset_to_table_on_start(self) -> None:
        # 2026-12-02: 시연 계정 비밀번호·역할을 누가 바꿔도 다시 시작하면 표의 값으로 돌아온다 (기록은 그대로)
        from demo_accounts import DEMO_ACCOUNTS
        demo_dir = self.data / "demo_reset"
        create_app(data_dir=demo_dir, book_path=self.book)
        db = Database(demo_dir / "voca.db")
        with db.connect() as conn:
            conn.execute("UPDATE users SET password_hash = 'changed', role = 'user', is_public = 0 WHERE username = 'demo1'")
        create_app(data_dir=demo_dir, book_path=self.book)
        user = UserStore(db, demo_dir / "reports").get("demo1")
        with db.connect() as conn:
            stored = conn.execute("SELECT password_hash FROM users WHERE username = 'demo1'").fetchone()[0]
        self.assertEqual((user["role"], user["is_public"]), ("admin", 1))
        self.assertEqual(stored, {account[0]: account[3] for account in DEMO_ACCOUNTS}["demo1"])


if __name__ == "__main__":
    unittest.main()
