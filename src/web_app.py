#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-13 - 스마트보카 - Flask 웹 앱 (로그인, 사용자별 학습 화면, 관리 화면, JSON API)
# 파일 위치: src/web_app.py
# 실행 방법(로컬): 프로젝트 루트에서 `python src/web_app.py` 후 브라우저에서 http://127.0.0.1:5000 접속
# 실행 방법(서버): Dockerfile에서 `gunicorn --chdir src "web_app:create_app()"`로 0.0.0.0:8080에 띄운다 (2026-12-02)
# 처음 열면 홈(로그인 전에는 소개 화면)이 나온다. 계정이 없을 때 처음 가입한 사람이 관리자가 되고,
# 기존 data/progress.json, history.jsonl은 그 계정으로 옮긴다.

from __future__ import annotations

import functools
import hmac
import math
import os
import secrets
import shutil
import threading
import webbrowser
from datetime import date
from pathlib import Path
from typing import Callable

from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.exceptions import HTTPException

from daily import DAILY_SIZE
from report import ReportError
from web_service import ServiceError, VocaService, type_accuracy, week_range
from config import BUNDLED_BOOK_PATH, PROJECT_ROOT, data_dir as configured_data_dir
from user_store import ROLE_ADMIN, ROLE_USER, UserError, UserStore, load_secret_key
from word_store import REVIEW_STATUSES, WordFileError, load_word_csv, save_word

DATA_DIR = PROJECT_ROOT / "data"
BOOK_PATH = BUNDLED_BOOK_PATH
PROGRESS_PATH = DATA_DIR / "progress.json"
HISTORY_PATH = DATA_DIR / "history.jsonl"
REPORT_DIR = DATA_DIR / "reports"
WORDS_PER_PAGE = 50
# 로그인 없이 열 수 있는 화면
PUBLIC_ENDPOINTS = {"home_page", "login_page", "login_submit", "signup_page", "signup_submit", "setup_page", "static"}
HOST = "127.0.0.1"
PORT = 5000


def find_chrome() -> str | None:
    """설치된 Chrome 실행 파일 경로를 찾는다. 없으면 None."""
    # Windows는 Chrome이 PATH에 없는 경우가 많아서, 보통 설치되는 폴더를 직접 확인한다
    candidates = []
    for env_name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(env_name)
        if base:
            candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    candidates.append(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
    for path in candidates:
        if path.is_file():
            return str(path)
    for name in ("google-chrome", "chrome", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    return None


def open_browser(url: str) -> None:
    """Chrome이 있으면 Chrome으로, 없으면 기본 브라우저로 연다."""
    chrome = find_chrome()
    if chrome:
        try:
            # 경로를 명령 문자열로 넘기지 않고 실행 파일로 직접 등록해서, 공백·역슬래시가 든 Windows 경로도 그대로 쓴다
            if webbrowser.BackgroundBrowser(chrome).open(url):
                return
        except OSError:
            pass
    webbrowser.open(url)


def seed_book(book: Path) -> None:
    """데이터 폴더에 단어장이 없으면 리포의 원본 단어장을 복사해 둔다.

    서버에서는 /data가 빈 채로 시작하고, 관리자가 단어를 고치면 이 복사본만 바뀐다 (이미지 안의 원본은 읽기 전용).
    2단계(SQLite 전환)에서 words 테이블 최초 적재로 바뀐다.
    """
    if book.exists() or not BUNDLED_BOOK_PATH.exists() or book.resolve() == BUNDLED_BOOK_PATH.resolve():
        return
    book.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BUNDLED_BOOK_PATH, book)


def create_app(
    service: VocaService | None = None,
    today_fn: Callable[[], date] = date.today,
    data_dir: Path | str | None = None,
    book_path: Path | str | None = None,
) -> Flask:
    """웹 앱을 만든다.

    - service를 넘기면 로그인 없이 그 서비스 하나로 동작한다 (기존 테스트용 한 사람 모드).
    - 그 밖에는 로그인 모드다. data_dir 아래 users.json과 users/<아이디>/ 폴더를 쓴다.
    """
    app = Flask(__name__)
    # 2026-12-02: 기본 데이터 폴더를 환경변수(DATA_DIR, DB_PATH)로 정한다. 서버에서는 /data (config.py)
    data = Path(data_dir) if data_dir else configured_data_dir()
    book = Path(book_path) if book_path else (data / "books" / BOOK_PATH.name)
    if book_path is None:
        seed_book(book)
    single_user = service is not None
    users = UserStore(data / "users.json", data / "users")
    services: dict[str, VocaService] = {}
    app.secret_key = load_secret_key(data / ".secret_key") if not single_user else "single-user-mode"
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

    @app.url_defaults
    def add_static_version(endpoint: str, values: dict) -> None:
        # 2026-11-26: 화면 파일(css, js) 주소 끝에 ?v=수정시각을 붙인다.
        # 파일을 고치면 주소가 바뀌어서, 브라우저가 예전 파일을 저장해 둔 채로 쓰지 않는다 (새로고침 없이도 반영)
        if endpoint == "static" and "filename" in values and app.static_folder:
            path = Path(app.static_folder) / values["filename"]
            if path.is_file():
                values["v"] = int(path.stat().st_mtime)
    # 여러 요청이 기록 파일을 동시에 쓰지 않도록 한 줄로 세운다
    lock = threading.Lock()

    def today() -> date:
        return today_fn()

    def service_for(username: str) -> VocaService:
        # 시험 진행 상태가 서비스 객체 안에 있으므로 사용자마다 하나를 만들어 계속 쓴다
        if username not in services:
            folder = users.user_dir(username)
            services[username] = VocaService(book, folder / "progress.json", folder / "history.jsonl", folder / "reports")
        return services[username]

    def current() -> VocaService:
        return service if single_user else service_for(g.user["username"])

    # --- 로그인 확인과 CSRF ---

    def csrf_token() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    app.jinja_env.globals["csrf_token"] = csrf_token
    # 화면 문구의 '하루 N단어'가 daily.py의 숫자를 따라가도록 템플릿에 넘긴다
    app.jinja_env.globals["daily_size"] = DAILY_SIZE

    @app.before_request
    def load_user():
        g.user = None
        g.single_user = single_user
        if single_user:
            return None
        username = session.get("user")
        if username:
            g.user = users.get(username)
            if g.user is None:
                session.clear()
        if request.endpoint in PUBLIC_ENDPOINTS:
            return None
        if g.user is None:
            if request.path.startswith("/api/"):
                return jsonify({"error": "로그인이 필요합니다."}), 401
            return redirect(url_for("login_page", next=request.full_path if request.method == "GET" else None))
        # 상태를 바꾸는 요청은 CSRF 토큰을 확인한다 (폼은 숨은 칸, API는 머리글)
        if request.method == "POST":
            sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
            if not hmac.compare_digest(sent, session.get("csrf", "")):
                if request.path.startswith("/api/"):
                    return jsonify({"error": "화면을 새로 고친 뒤 다시 시도해 주세요."}), 400
                abort(400, "화면을 새로 고친 뒤 다시 시도해 주세요.")
        return None

    def admin_required(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            if single_user or g.user is None or g.user["role"] != ROLE_ADMIN:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    def log_in(user: dict) -> None:
        session.clear()
        session["user"] = user["username"]
        session.permanent = True
        csrf_token()

    def safe_next(target: str | None) -> str:
        # 다른 사이트로 넘어가지 않도록 이 앱 안의 경로만 받는다
        if target and target.startswith("/") and not target.startswith("//"):
            return target
        return url_for("home_page")

    # --- 로그인, 회원가입 ---

    def has_legacy_records() -> bool:
        # 계정 기능이 생기기 전의 기록(data/progress.json, history.jsonl)이 남아 있는지
        return (data / PROGRESS_PATH.name).exists() or (data / HISTORY_PATH.name).exists()

    def render_signup(status: int = 200, **context):
        first = not users.has_users()
        page = render_template("auth.html", mode="signup", first=first, legacy=first and has_legacy_records(), **context)
        return page, status

    @app.route("/setup", methods=["GET", "POST"])
    def setup_page():
        # 예전 '관리자 계정 만들기' 주소. 지금은 일반 회원가입에서 첫 가입자가 관리자가 되므로 회원가입으로 보낸다
        return redirect(url_for("home_page" if single_user else "signup_page"))

    @app.get("/login")
    def login_page():
        if single_user or g.user:
            return redirect(url_for("home_page"))
        return render_template("auth.html", mode="login", next=request.args.get("next", ""), no_users=not users.has_users())

    @app.post("/login")
    def login_submit():
        if single_user:
            return redirect(url_for("home_page"))
        user = users.authenticate(request.form.get("username", ""), request.form.get("password", ""))
        if user is None:
            return (
                render_template(
                    "auth.html", mode="login", error="아이디 또는 비밀번호가 맞지 않습니다.",
                    form=request.form, next=request.form.get("next", ""), no_users=not users.has_users(),
                ),
                401,
            )
        log_in(user)
        return redirect(safe_next(request.form.get("next")))

    @app.get("/signup")
    def signup_page():
        if single_user or g.user:
            return redirect(url_for("home_page"))
        return render_signup()

    @app.post("/signup")
    def signup_submit():
        if single_user:
            return redirect(url_for("home_page"))
        form = request.form
        if form.get("password", "") != form.get("password2", ""):
            return render_signup(400, error="비밀번호 확인이 맞지 않습니다.", form=form)
        with lock:
            # 계정이 하나도 없을 때 처음 가입한 사람은 관리자가 된다 (사용자·단어장 관리를 맡을 사람이 필요하므로)
            first = not users.has_users()
            try:
                user = users.create(
                    form.get("username", ""), form.get("password", ""), form.get("display_name", ""),
                    ROLE_ADMIN if first else ROLE_USER,
                )
            except UserError as error:
                return render_signup(400, error=str(error), form=form)
            moved = first and users.adopt_legacy_records(
                user["username"], data / PROGRESS_PATH.name, data / HISTORY_PATH.name, data / REPORT_DIR.name
            )
        log_in(user)
        if moved:
            flash("이전 학습 기록을 이 계정으로 옮겼어요.")
        flash("가입했어요. 오늘의 단어부터 시작해 보세요.")
        return redirect(url_for("home_page"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("home_page"))

    # --- 내 계정 ---

    @app.get("/account")
    def account_page():
        if single_user:
            abort(404)
        return render_template("account.html", active="account")

    @app.post("/account/profile")
    def account_profile():
        with lock:
            users.update(g.user["username"], display_name=request.form.get("display_name", ""))
        flash("이름을 바꿨어요.")
        return redirect(url_for("account_page"))

    @app.post("/account/password")
    def account_password():
        form = request.form
        if form.get("new_password", "") != form.get("new_password2", ""):
            flash("새 비밀번호 확인이 맞지 않습니다.", "error")
            return redirect(url_for("account_page"))
        with lock:
            try:
                users.change_password(g.user["username"], form.get("current_password", ""), form.get("new_password", ""))
            except UserError as error:
                flash(str(error), "error")
                return redirect(url_for("account_page"))
        flash("비밀번호를 바꿨어요.")
        return redirect(url_for("account_page"))

    # --- 관리: 사용자 ---

    @app.get("/admin/users")
    @admin_required
    def admin_users_page():
        rows = []
        with lock:
            for user in users.list_users():
                rows.append({**user, **service_for(user["username"]).learning_summary()})
        return render_template("admin_users.html", active="admin_users", rows=rows)

    @app.post("/admin/users/<username>/reset")
    @admin_required
    def admin_user_reset(username: str):
        with lock:
            try:
                temporary = users.reset_password(username)
            except UserError as error:
                flash(str(error), "error")
                return redirect(url_for("admin_users_page"))
        flash(f"{username}의 임시 비밀번호: {temporary}  (이 화면을 벗어나면 다시 볼 수 없어요)", "secret")
        return redirect(url_for("admin_users_page"))

    @app.post("/admin/users/<username>/role")
    @admin_required
    def admin_user_role(username: str):
        role = request.form.get("role", "")
        with lock:
            try:
                users.update(username, role=role)
            except UserError as error:
                flash(str(error), "error")
                return redirect(url_for("admin_users_page"))
        flash(f"{username}의 역할을 {'관리자' if role == ROLE_ADMIN else '사용자'}로 바꿨어요.")
        return redirect(url_for("admin_users_page"))

    @app.post("/admin/users/<username>/delete")
    @admin_required
    def admin_user_delete(username: str):
        if username == g.user["username"]:
            flash("자기 계정은 여기서 지울 수 없어요.", "error")
            return redirect(url_for("admin_users_page"))
        if request.form.get("confirm", "") != username:
            flash("지우려면 확인 칸에 아이디를 그대로 입력해 주세요.", "error")
            return redirect(url_for("admin_users_page"))
        with lock:
            try:
                users.delete(username)
            except UserError as error:
                flash(str(error), "error")
                return redirect(url_for("admin_users_page"))
            services.pop(username, None)
        flash(f"{username} 계정과 학습 기록을 지웠어요.")
        return redirect(url_for("admin_users_page"))

    # --- 관리: 단어장 ---

    @app.get("/admin/words")
    @admin_required
    def admin_words_page():
        query = request.args.get("q", "").strip()
        status = request.args.get("status", "")
        page = max(request.args.get("page", type=int) or 1, 1)
        words = load_word_csv(book)
        counts = {name: sum(1 for word in words if word.review_status == name) for name in REVIEW_STATUSES}
        if query:
            needle = query.casefold()
            words = [word for word in words if needle in word.english.casefold() or needle in word.meaning_text]
        if status in REVIEW_STATUSES:
            words = [word for word in words if word.review_status == status]
        pages = max(math.ceil(len(words) / WORDS_PER_PAGE), 1)
        page = min(page, pages)
        shown = words[(page - 1) * WORDS_PER_PAGE : page * WORDS_PER_PAGE]
        return render_template(
            "admin_words.html", active="admin_words", words=shown, total=len(words), counts=counts,
            query=query, status=status, page=page, pages=pages, statuses=REVIEW_STATUSES,
        )

    @app.get("/admin/words/edit")
    @admin_required
    def admin_word_edit_page():
        english = request.args.get("english")
        word = None
        if english:
            word = next((item for item in load_word_csv(book) if item.key == english.casefold()), None)
            if word is None:
                abort(404)
        return render_template("admin_word_edit.html", active="admin_words", word=word, statuses=REVIEW_STATUSES)

    @app.post("/admin/words/save")
    @admin_required
    def admin_word_save():
        form = request.form
        original = form.get("original") or None
        with lock:
            try:
                save_word(book, original, form)
            except WordFileError as error:
                word = next((item for item in load_word_csv(book) if original and item.key == original.casefold()), None)
                return (
                    render_template(
                        "admin_word_edit.html", active="admin_words", word=word, form=form,
                        statuses=REVIEW_STATUSES, error=str(error),
                    ),
                    400,
                )
        flash(f"'{form.get('english', '').strip()}'을(를) 저장했어요. 바꾸기 전 단어장은 백업해 두었어요.")
        return redirect(url_for("admin_words_page", q=form.get("english", "").strip()))

    # --- 화면 ---

    @app.get("/")
    def home_page():
        # 메인: 오늘 할 일(단어 외우기, 일일 시험, 주간 시험)만 모아서 보여 준다
        if not single_user and g.user is None:
            # 로그인 전에는 개인 기록 대신 소개 화면을 보여 준다. 학습 메뉴를 누르면 그때 로그인으로 보낸다
            return render_template("home_guest.html", active="home")
        with lock:
            view = current().today_view(today())
            stats = current().stats(today())
        return render_template("home.html", active="home", view=view, next_weekly=stats["next_weekly"])

    @app.get("/today")
    def today_page():
        with lock:
            view = current().today_view(today())
        return render_template("today.html", active="today", view=view, error=request.args.get("error", ""))

    @app.post("/today/study-done")
    def study_done():
        with lock:
            try:
                current().mark_study_done(today())
            except ServiceError as error:
                return redirect(url_for("today_page", error=str(error)))
        return redirect(url_for("today_page"))

    @app.get("/quiz")
    def quiz_page():
        kind = request.args.get("kind", "daily")
        if kind not in ("daily", "weekly"):
            abort(404)
        return render_template("quiz.html", active="quiz", kind=kind)

    @app.get("/calendar")
    def calendar_page():
        now = today()
        year = request.args.get("year", type=int) or now.year
        month = request.args.get("month", type=int) or now.month
        if not 1 <= month <= 12:
            abort(404)
        with lock:
            view = current().calendar_month(year, month)
        return render_template("calendar.html", active="calendar", view=view, today=now.isoformat())

    @app.get("/calendar/<day_text>")
    def calendar_day_page(day_text: str):
        try:
            day = date.fromisoformat(day_text)
        except ValueError:
            abort(404)
        with lock:
            detail = current().day_detail(day)
        return render_template("day.html", active="calendar", detail=detail)

    @app.get("/results")
    def results_page():
        with lock:
            sessions = current().results()
        return render_template(
            "results.html",
            active="results",
            sessions=sessions,
            type_stats=type_accuracy(sessions),
        )

    @app.get("/report")
    def report_page():
        start, end = week_range(today())
        return render_template(
            "report.html",
            active="results",
            default_start=start.isoformat(),
            default_end=end.isoformat(),
            error=request.args.get("error", ""),
        )

    @app.get("/stats")
    def stats_page():
        with lock:
            view = current().stats(today())
        return render_template("stats.html", active="stats", view=view)

    @app.post("/report")
    def report_download():
        try:
            start = date.fromisoformat(request.form.get("start", ""))
            end = date.fromisoformat(request.form.get("end", ""))
        except ValueError:
            return redirect(url_for("report_page", error="날짜 형식이 올바르지 않습니다."))
        with lock:
            try:
                path = current().make_report(start, end)
            except (ServiceError, ReportError) as error:
                return redirect(url_for("report_page", error=str(error)))
        return send_file(path, as_attachment=True, download_name=path.name, mimetype="application/pdf")

    # --- JSON API (시험 진행용) ---

    @app.post("/api/today/known")
    def api_today_known():
        # 오늘의 단어 '외웠어요' 체크. 목록·카드 보기에서 누를 때마다 진도 파일에 바로 저장한다
        body = request.get_json(silent=True) or {}
        with lock:
            try:
                return jsonify(current().set_known(today(), str(body.get("english", "")), bool(body.get("known", True))))
            except ServiceError as error:
                return jsonify({"error": str(error)}), 400

    @app.post("/api/quiz/start")
    def api_quiz_start():
        body = request.get_json(silent=True) or {}
        with lock:
            try:
                return jsonify(current().start_quiz(body.get("kind", "daily"), today(), str(body.get("mode", "mixed"))))
            except ServiceError as error:
                return jsonify({"error": str(error)}), 400

    @app.post("/api/quiz/answer")
    def api_quiz_answer():
        body = request.get_json(silent=True) or {}
        with lock:
            try:
                return jsonify(current().answer_quiz(str(body.get("session", "")), str(body.get("answer", ""))))
            except ServiceError as error:
                return jsonify({"error": str(error)}), 400

    @app.errorhandler(WordFileError)
    def handle_word_file_error(error: WordFileError):
        # 단어장 형식 오류는 줄 번호가 든 메시지를 그대로 보여 준다 (FR-01, NFR-03)
        if request.path.startswith("/api/"):
            return jsonify({"error": str(error)}), 500
        return render_template("error.html", active="", title="단어장 오류", message=str(error)), 500

    @app.errorhandler(403)
    def handle_forbidden(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "권한이 없습니다."}), 403
        return render_template("error.html", active="", title="권한이 없어요", message="관리자만 열 수 있는 화면입니다."), 403

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"error": error.description}), error.code
        return error

    return app


def main() -> None:
    app = create_app()
    threading.Timer(1.0, lambda: open_browser(f"http://{HOST}:{PORT}")).start()
    app.run(host=HOST, port=PORT, debug=False)


if __name__ == "__main__":
    main()
