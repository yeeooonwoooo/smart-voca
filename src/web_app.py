#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-13 - 스마트보카 - Flask 웹 앱 (로그인, 사용자별 학습 화면, 관리 화면, JSON API)
# 파일 위치: src/web_app.py
# 실행 방법(로컬): 프로젝트 루트에서 `python src/web_app.py` 후 브라우저에서 http://127.0.0.1:5000 접속
# 실행 방법(서버): Dockerfile에서 `gunicorn --chdir src "web_app:create_app()"`로 0.0.0.0:8080에 띄운다 (2026-12-02)
# 처음 열면 홈(로그인 전에는 소개 화면)이 나온다. 계정이 없을 때 처음 가입한 사람이 관리자가 된다.
# 2026-12-02: 모든 데이터는 SQLite(DB_PATH)에 저장한다. 시작할 때 테이블을 만들고, 단어장이 비어 있으면 원본 CSV를 적재한다.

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
from types import SimpleNamespace
from typing import Callable

import config

from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from daily import DAILY_SIZE, QUIZ_SIZE
from report import ReportError
from web_service import KIND_LABELS, ServiceError, VocaService, type_accuracy, week_range
from config import BUNDLED_BOOK_PATH
from db import Database
from demo_accounts import ensure_demo_accounts
from settings_store import save_settings
from stats_store import TOP_WRONG_CHOICES, leaderboard
from user_store import (
    AVATAR_COLORS, BIO_MAX, RESET_CODE_ALPHABET, RESET_CODE_LENGTH, RESET_VALID_HOURS, ROLE_ADMIN, ROLE_USER, UserError,
    UserStore, load_secret_key,
)
from word_store import (
    REVIEW_STATUSES, STATUS_REVIEWED, UPLOAD_MAX_BYTES, WordFileError, delete_word, import_words, list_words,
    parse_upload_csv, save_word, seed_words,
)

WORDS_PER_PAGE = 50
# 로그인 없이 열 수 있는 화면
# 2026-12-08: forgot_page·forgot_submit — 로그인하지 못한 사람도 비밀번호 초기화를 요청할 수 있어야 한다
PUBLIC_ENDPOINTS = {"home_page", "login_page", "login_submit", "signup_page", "signup_submit", "setup_page", "static",
                    "forgot_page", "forgot_submit", "forgot_complete_page", "forgot_complete_submit"}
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


def create_app(
    service: VocaService | None = None,
    today_fn: Callable[[], date] = config.today,
    data_dir: Path | str | None = None,
    book_path: Path | str | None = None,
    demo_accounts: bool = True,
) -> Flask:
    """웹 앱을 만든다.

    - service를 넘기면 로그인 없이 그 서비스 하나로 동작한다 (테스트용 한 사람 모드).
    - 그 밖에는 로그인 모드다. DB는 data_dir/voca.db (data_dir이 없으면 환경변수 DB_PATH, config.py).
    - book_path: 단어장이 비어 있을 때 적재할 CSV (기본은 리포의 원본 단어장).
    - demo_accounts: 시작할 때 시연용 계정(demo1 관리자, demo2 학생)을 만들거나 표의 비밀번호로 맞춘다 (ADR-20). 테스트는 끈다.
    """
    app = Flask(__name__)
    data = Path(data_dir) if data_dir else config.data_dir()
    single_user = service is not None
    db = service.db if single_user else Database(data / "voca.db" if data_dir else config.db_path())
    db.init()
    if not single_user:
        seed_words(db, Path(book_path) if book_path else BUNDLED_BOOK_PATH)
        if demo_accounts:
            ensure_demo_accounts(db)
    users = UserStore(db, data / "reports")
    app.secret_key = load_secret_key(data / ".secret_key") if not single_user else "single-user-mode"
    # 업로드는 20MB까지 (서버 규칙, VOCA-FR-003 CSV 일괄 등록)
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=UPLOAD_MAX_BYTES)

    @app.url_defaults
    def add_static_version(endpoint: str, values: dict) -> None:
        # 2026-11-26: 화면 파일(css, js) 주소 끝에 ?v=수정시각을 붙인다.
        # 파일을 고치면 주소가 바뀌어서, 브라우저가 예전 파일을 저장해 둔 채로 쓰지 않는다 (새로고침 없이도 반영)
        if endpoint == "static" and "filename" in values and app.static_folder:
            path = Path(app.static_folder) / values["filename"]
            if path.is_file():
                values["v"] = int(path.stat().st_mtime)
    # 한 사용자의 진도를 읽고-고르고-쓰는 동안 다른 요청이 끼어들지 않도록 한 줄로 세운다 (DB 트랜잭션과 별개로 앱 수준 직렬화)
    lock = threading.Lock()

    def today() -> date:
        return today_fn()

    def service_for(user: dict) -> VocaService:
        # 진도·시험 상태는 모두 DB에 있으므로 요청마다 새로 만든다 (ADR-11 재검토)
        return VocaService(db, user["id"], users.report_dir(user["username"]))

    def current() -> VocaService:
        return service if single_user else service_for(g.user)

    # --- 로그인 확인과 CSRF ---

    def csrf_token() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.context_processor
    def reset_request_badge():
        # 2026-12-08: 관리자에게만, 처리 안 된 비밀번호 초기화 요청 수 (메뉴에 숫자로 표시)
        user = getattr(g, "user", None)
        if not user or user.get("role") != ROLE_ADMIN:
            return {"pending_reset_count": 0}
        return {"pending_reset_count": sum(1 for item in users.pending_resets() if item["status"] == "pending")}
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

    def render_signup(status: int = 200, **context):
        first = not users.has_users()
        page = render_template("auth.html", mode="signup", first=first, **context)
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
        log_in(user)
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
        return render_template("account.html", active="account", avatar_colors=AVATAR_COLORS, bio_max=BIO_MAX,
                               reset_status=users.reset_status(g.user["username"]))

    @app.post("/account/profile")
    def account_profile():
        # 2026-12-08: 프로필 꾸미기. 이름, 아바타 색·글자, 한 줄 소개를 한 번에 저장한다
        form = request.form
        with lock:
            try:
                users.update_profile(
                    g.user["username"], display_name=form.get("display_name", ""),
                    avatar_color=form.get("avatar_color", "lime"), avatar_text=form.get("avatar_text", ""),
                    bio=form.get("bio", ""),
                )
            except UserError as error:
                flash(str(error), "error")
                return redirect(url_for("account_page"))
        flash("프로필을 저장했어요.")
        return redirect(url_for("account_page"))

    # --- 비밀번호 초기화 요청 (2026-12-08, 요청 코드 방식) ---
    # 요청 → 관리자 승인 → 본인이 새 비밀번호를 정한다. 관리자는 새 비밀번호를 모른다.
    # 로그인한 사람은 내 계정 화면에서, 로그인 못 하는 사람은 /forgot에서 요청 코드로 진행한다.

    @app.post("/account/reset-request")
    def account_reset_request():
        if single_user:
            abort(404)
        with lock:
            users.request_reset(g.user["username"])
        flash("관리자에게 비밀번호 초기화를 요청했어요. 승인되면 이 화면에서 새 비밀번호를 정할 수 있어요.")
        return redirect(url_for("account_page"))

    @app.post("/account/reset-complete")
    def account_reset_complete():
        # 로그인한 본인이라 요청 코드는 묻지 않는다. 관리자가 승인한 요청이 있어야 한다
        if single_user:
            abort(404)
        form = request.form
        if form.get("new_password", "") != form.get("new_password2", ""):
            flash("새 비밀번호 확인이 맞지 않습니다.", "error")
            return redirect(url_for("account_page"))
        with lock:
            try:
                users.complete_reset(g.user["username"], None, form.get("new_password", ""))
            except UserError as error:
                flash(str(error), "error")
                return redirect(url_for("account_page"))
        flash("새 비밀번호로 바꿨어요.")
        return redirect(url_for("account_page"))

    @app.get("/forgot")
    def forgot_page():
        if single_user or g.user:
            return redirect(url_for("account_page" if g.user else "home_page"))
        return render_template("auth.html", mode="forgot")

    @app.post("/forgot")
    def forgot_submit():
        # 없는 아이디여도 똑같이 코드를 보여 줘서, 아이디가 있는지 드러내지 않는다 (그 코드는 어디에도 쓸 수 없다)
        if single_user:
            return redirect(url_for("home_page"))
        username = request.form.get("username", "").strip().lower()
        with lock:
            if username and users.get(username) is not None:
                code = users.request_reset(username)
            else:
                code = "".join(secrets.choice(RESET_CODE_ALPHABET) for _ in range(RESET_CODE_LENGTH))
        return render_template("auth.html", mode="forgot", code=code, username=username)

    @app.get("/forgot/complete")
    def forgot_complete_page():
        if single_user or g.user:
            return redirect(url_for("account_page" if g.user else "home_page"))
        return render_template("auth.html", mode="reset", form={"username": request.args.get("username", "")})

    @app.post("/forgot/complete")
    def forgot_complete_submit():
        if single_user:
            return redirect(url_for("home_page"))
        form = request.form
        username = form.get("username", "").strip().lower()
        error = None
        if form.get("new_password", "") != form.get("new_password2", ""):
            error = "새 비밀번호 확인이 맞지 않습니다."
        else:
            with lock:
                try:
                    users.complete_reset(username, form.get("code", ""), form.get("new_password", ""))
                except UserError as exc:
                    error = str(exc)
        if error:
            return render_template("auth.html", mode="reset", error=error, form={"username": username}), 400
        return render_template("auth.html", mode="login", notice="새 비밀번호를 정했어요. 새 비밀번호로 로그인해 주세요.",
                               form={"username": username}, next="", no_users=False)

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

    # --- 설정 (VOCA-FR-061~062, 공개 여부 VOCA-FR-052) ---

    @app.get("/settings")
    def settings_page():
        if single_user:
            abort(404)
        return render_template("settings.html", active="settings", settings=current().settings())

    @app.post("/settings")
    def settings_save():
        form = request.form
        # 2026-12-08: 시험 기본값은 설정 화면에서 뺐다 (시험 화면에서 고른 값이 기본값으로 저장된다)
        values = {"daily_size": form.get("daily_size", ""), "review_ratio": form.get("review_ratio", "")}
        with lock:
            try:
                save_settings(db, g.user["id"], values)
            except ValueError as error:
                flash(str(error), "error")
                return redirect(url_for("settings_page"))
            users.set_public(g.user["username"], form.get("is_public") == "1")
        flash("설정을 저장했어요. 하루 학습량과 복습 비율은 다음에 오늘의 단어를 정할 때부터 적용돼요.")
        return redirect(url_for("settings_page"))

    # --- 순위표와 다른 계정의 학습 현황 (VOCA-FR-051~053) ---

    @app.get("/ranking")
    def ranking_page():
        # 2026-12-08: 순위표는 홈 맨 아래(#ranking)로 옮겼다. 예전 주소로 와도 그 자리로 보낸다
        if single_user:
            abort(404)
        return redirect("/#ranking")

    @app.get("/users/<username>/stats")
    def user_stats_page(username: str):
        # 다른 계정의 학습 현황은 그 사람이 공개했을 때만, 조회만 할 수 있다 (VOCA-FR-052, VOCA-FR-053)
        if single_user:
            abort(404)
        if username == g.user["username"]:
            return redirect(url_for("stats_page"))
        target = users.get(username)
        if target is None:
            abort(404)
        if not target["is_public"]:
            return render_template(
                "error.html", active="ranking", title="공개하지 않은 계정이에요",
                message=f"{target['display_name']}님은 학습 현황을 공개하지 않았어요.",
            ), 403
        top = request.args.get("top", type=int) or 10
        if top not in TOP_WRONG_CHOICES:
            top = 10
        with lock:
            view = service_for(target).stats(today(), top)
        return render_template("stats.html", active="ranking", view=view, top_choices=TOP_WRONG_CHOICES, viewing=target)

    # --- 관리: 사용자 ---

    @app.get("/admin")
    @admin_required
    def admin_home():
        # 관리 화면 입구 (프로필 메뉴의 '관리 화면'). 사용자 관리부터 연다 (작업계획_261202_관리자 화면 분리)
        return redirect(url_for("admin_users_page"))

    @app.get("/admin/users")
    @admin_required
    def admin_users_page():
        rows = []
        with lock:
            for user in users.list_users():
                rows.append({**user, **service_for(user).learning_summary()})
            resets = users.pending_resets()
        return render_template("admin_users.html", active="admin_users", rows=rows, resets=resets,
                               reset_names={item["username"] for item in resets})

    @app.post("/admin/users/<username>/reset")
    @admin_required
    def admin_user_reset(username: str):
        with lock:
            try:
                temporary = users.reset_password(username)
                users.close_reset_requests(username)  # 초기화했으면 그 사람의 요청은 처리된 것으로
            except UserError as error:
                flash(str(error), "error")
                return redirect(url_for("admin_users_page"))
        flash(f"{username}의 임시 비밀번호: {temporary}  (이 화면을 벗어나면 다시 볼 수 없어요)", "secret")
        return redirect(url_for("admin_users_page"))

    @app.post("/admin/users/<username>/reset-approve")
    @admin_required
    def admin_user_reset_approve(username: str):
        # 승인만 한다. 새 비밀번호는 사용자가 요청 코드로 직접 정한다
        with lock:
            try:
                users.approve_reset(username)
            except UserError as error:
                flash(str(error), "error")
                return redirect(url_for("admin_users_page"))
        flash(f"{username}의 초기화 요청을 승인했어요. {RESET_VALID_HOURS}시간 안에 본인이 새 비밀번호를 정할 수 있어요.")
        return redirect(url_for("admin_users_page"))

    @app.post("/admin/users/<username>/reset-dismiss")
    @admin_required
    def admin_user_reset_dismiss(username: str):
        # 초기화하지 않고 요청만 닫는다 (본인이 기억해 냈다고 알려 왔을 때 등)
        with lock:
            try:
                users.close_reset_requests(username)
            except UserError as error:
                flash(str(error), "error")
                return redirect(url_for("admin_users_page"))
        flash(f"{username}의 초기화 요청을 닫았어요.")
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
        flash(f"{username} 계정과 학습 기록을 지웠어요.")
        return redirect(url_for("admin_users_page"))

    # --- 단어장 찾아보기 (모든 사용자, VOCA-FR-002 조회, VOCA-FR-004 검색) ---

    def search_words(words: list, query: str) -> list:
        # 영단어(대소문자 무시) 또는 뜻에 찾는 말이 들어 있으면 고른다
        needle = query.casefold()
        return [word for word in words if needle in word.english.casefold() or needle in word.meaning_text.casefold()]

    def paginate(items: list, page: int) -> tuple[list, int, int]:
        pages = max(math.ceil(len(items) / WORDS_PER_PAGE), 1)
        page = min(max(page, 1), pages)
        return items[(page - 1) * WORDS_PER_PAGE : page * WORDS_PER_PAGE], page, pages

    @app.get("/words")
    def words_page():
        # 기출 단어장 (2026-12-08 개편, VOCA-FR-072 후보)
        # - 전체 2000개 대신 '지금까지 배운 단어'만 보여 준다. 전체 단어 관리는 관리 화면에서만 (작업계획 D-1)
        # - 오늘의 단어 화면에 있던 단어 목록을 '오늘의 단어' 탭으로 옮겼다 (외웠어요 표시도 여기서)
        # - 탭: today(오늘의 단어) / learned(배운 단어, 기본) / starred(별표 단어)
        query = request.args.get("q", "").strip()
        view = request.args.get("view", "learned")
        if view not in ("today", "learned", "starred"):
            view = "learned"
        service = current()
        with lock:
            # 오늘의 단어를 먼저 정해 두어야(today_view) 오늘 받은 단어도 '배운 단어'에 들어간다
            todays = service.today_view(today())["words"]
            starred = service.starred_keys()
            learned = service.learned_words(today())
            starred_words = service.starred_words() if view == "starred" else []
        learned_by_key = {row["key"]: row for row in learned}

        def make_row(word, known=None, review=False):
            info = learned_by_key.get(word.english.casefold(), {})
            return SimpleNamespace(
                english=word.english, meaning_text=word.meaning_text, pronunciation=word.pronunciation or "",
                example=word.example or "", starred=word.english.casefold() in starred,
                known=info.get("known", False) if known is None else known, review=review,
                first_day=info.get("first_day"), day_number=info.get("day_number"),
            )

        if view == "today":
            # today_view의 단어는 dict라서 make_row가 읽을 수 있게 속성으로 바꾼다
            rows = [make_row(SimpleNamespace(english=item["english"], meaning_text=item["meaning_text"],
                                             pronunciation="" if item["pronunciation"] == "-" else item["pronunciation"],
                                             example=item["example"]), known=item["known"], review=item["review"])
                    for item in todays]
        elif view == "starred":
            rows = [make_row(word) for word in starred_words]
        else:
            rows = [make_row(row["word"]) for row in learned]
        found = search_words(rows, query) if query else rows
        shown, page, pages = paginate(found, request.args.get("page", type=int) or 1)
        return render_template(
            "words.html", active="words", words=shown, total=len(found), learned_count=len(learned),
            starred_count=len(starred), view=view, query=query, page=page, pages=pages,
        )

    @app.get("/admin/words")
    @admin_required
    def admin_words_page():
        query = request.args.get("q", "").strip()
        status = request.args.get("status", "")
        words = list_words(db)
        counts = {name: sum(1 for word in words if word.review_status == name) for name in REVIEW_STATUSES}
        if query:
            words = search_words(words, query)
        if status in REVIEW_STATUSES:
            words = [word for word in words if word.review_status == status]
        shown, page, pages = paginate(words, request.args.get("page", type=int) or 1)
        return render_template(
            "admin_words.html", active="admin_words", words=shown, total=len(words), counts=counts,
            query=query, status=status, page=page, pages=pages, statuses=REVIEW_STATUSES,
        )

    @app.post("/admin/words/delete")
    @admin_required
    def admin_word_delete():
        english = request.form.get("english", "")
        if request.form.get("confirm", "").strip().casefold() != english.casefold():
            flash("지우려면 확인 칸에 영단어를 그대로 입력해 주세요.", "error")
            return redirect(url_for("admin_word_edit_page", english=english))
        with lock:
            try:
                delete_word(db, english)
            except WordFileError as error:
                flash(str(error), "error")
                return redirect(url_for("admin_words_page"))
        flash(f"'{english}'을(를) 단어장에서 지웠어요. 지난 시험·암기 기록은 그대로 남아요.")
        return redirect(url_for("admin_words_page"))

    @app.get("/admin/words/import")
    @admin_required
    def admin_words_import_page():
        return render_template(
            "admin_words_import.html", active="admin_words", statuses=REVIEW_STATUSES, status=STATUS_REVIEWED,
        )

    @app.post("/admin/words/import")
    @admin_required
    def admin_words_import():
        # CSV 일괄 등록 (VOCA-FR-003). 중복 규칙: 이미 있는 영단어(대소문자 무시)는 건너뛰고 기존 뜻을 바꾸지 않는다
        upload = request.files.get("file")
        status = request.form.get("review_status", STATUS_REVIEWED)
        error = None
        if upload is None or not upload.filename:
            error = "CSV 파일을 골라 주세요."
        else:
            data = upload.read()
            upload.close()  # 큰 파일은 임시 파일에 담겨 오므로 다 읽은 뒤 바로 닫는다
            try:
                words, in_file_duplicates = parse_upload_csv(data, status)
            except WordFileError as problem:
                error = str(problem)
        if error:
            return (
                render_template(
                    "admin_words_import.html", active="admin_words", statuses=REVIEW_STATUSES, status=status,
                    error=error,
                ),
                400,
            )
        with lock:
            added, skipped = import_words(db, words)
        return render_template(
            "admin_words_import.html", active="admin_words", statuses=REVIEW_STATUSES, status=status,
            result={"read": len(words) + in_file_duplicates, "added": added, "skipped": skipped,
                    "in_file": in_file_duplicates, "filename": upload.filename},
        )

    @app.get("/admin/words/edit")
    @admin_required
    def admin_word_edit_page():
        english = request.args.get("english")
        word = None
        if english:
            word = next((item for item in list_words(db) if item.key == english.casefold()), None)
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
                save_word(db, original, form)
            except WordFileError as error:
                word = next((item for item in list_words(db) if original and item.key == original.casefold()), None)
                return (
                    render_template(
                        "admin_word_edit.html", active="admin_words", word=word, form=form,
                        statuses=REVIEW_STATUSES, error=str(error),
                    ),
                    400,
                )
        flash(f"'{form.get('english', '').strip()}'을(를) 저장했어요.")
        return redirect(url_for("admin_words_page", q=form.get("english", "").strip()))

    # --- 화면 ---

    @app.get("/")
    def home_page():
        # 메인: 오늘 할 일(단어 외우기, 일일 시험, 주간 시험)만 모아서 보여 준다
        if not single_user and g.user is None:
            # 로그인 전에는 개인 기록 대신 소개 화면을 보여 준다. 학습 메뉴를 누르면 그때 로그인으로 보낸다
            return render_template("home_guest.html", active="home")
        # 2026-12-07: 라일락 디자인 홈. 달력 띠(학습 며칠째), 바로가기, 자주 틀리는 단어 6개를 같이 보여 준다
        with lock:
            service = current()
            view = service.today_view(today())
            stats = service.stats(today(), 6)
            exam = service.exam_view(today())
            starred = service.starred_keys()
            learned_count = len(service.learned_words(today()))
            # 순위표 (VOCA-FR-051~053): 2026-12-08부터 홈 맨 아래에 보여 준다. 혼자 쓰는 모드에는 없다
            board = None if single_user or g.user is None else leaderboard(db, g.user["id"])
        top_wrong = [dict(row, starred=row["english"].casefold() in starred) for row in stats["top_wrong"]]
        return render_template(
            "home.html", active="home", view=view, next_weekly=stats["next_weekly"], learning=stats["learning"],
            exam=exam, top_wrong=top_wrong, current_day=stats["current_day"], learned_count=learned_count,
            board=board, me=g.user,
        )

    @app.get("/today")
    def today_page():
        with lock:
            view = current().today_view(today())
        return render_template("today.html", active="today", view=view, error=request.args.get("error", ""))

    @app.get("/study/cards")
    def cards_page():
        # 카드 모드 (VOCA-FR-012): 오늘의 단어(복습 포함)를 한 장씩 본다. 오늘의 단어를 처음 정하는 것도 여기서 될 수 있다
        with lock:
            view = current().today_view(today())
        return render_template("cards.html", active="today", view=view)

    @app.post("/today/study-done")
    def study_done():
        with lock:
            try:
                current().mark_study_done(today())
            except ServiceError as error:
                return redirect(url_for("today_page", error=str(error)))
        return redirect(url_for("today_page"))

    @app.get("/exam")
    def exam_page():
        # 2026-12-07: 상단바 '시험' 메뉴. 일일·주간·오답·별표 시험을 한 화면에서 고른다
        with lock:
            view = current().exam_view(today())
        return render_template("exam.html", active="quiz", view=view)

    @app.get("/quiz")
    def quiz_page():
        kind = request.args.get("kind", "daily")
        if kind not in KIND_LABELS:
            abort(404)
        # 시험 시작 화면의 문제 수·형식 기본값은 설정에서 가져온다 (VOCA-FR-062)
        service = current()
        settings = service.settings()
        with lock:
            pool = service.extra_pool_size(kind)
        # 오답·별표 시험은 단어 수(max)를 넘는 문제 수 버튼을 막는다
        defaults = {"size": settings["quiz_size"], "mode": settings["quiz_mode"], "max": pool}
        return render_template("quiz.html", active="quiz", kind=kind, kind_label=KIND_LABELS[kind], defaults=defaults)

    @app.get("/wrong")
    def wrong_page():
        # 2026-12-07: 오답노트 (VOCA-FR-074 후보). 시험에서 틀린 단어를 모아 보고, 다시 풀거나 별표를 단다
        show = "unresolved" if request.args.get("show") == "unresolved" else "all"
        with lock:
            service = current()
            note = service.wrong_note()
            exam = service.exam_view(today())
        unresolved = [item for item in note if not item["resolved"]]
        return render_template(
            "wrong.html", active="wrong", note=unresolved if show == "unresolved" else note,
            total=len(note), unresolved=len(unresolved), show=show, exam=exam,
        )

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
        # 2026-12-02: 보고서는 학습 현황 화면에서 만든다 (작업계획 D-3, ADR-13 재검토). 예전 주소는 그쪽으로 보낸다
        return redirect(url_for("stats_page", _anchor="report"))

    @app.get("/stats")
    def stats_page():
        top = request.args.get("top", type=int) or 10
        if top not in TOP_WRONG_CHOICES:
            top = 10
        start, end = week_range(today())
        with lock:
            view = current().stats(today(), top)
        return render_template(
            "stats.html", active="stats", view=view, top_choices=TOP_WRONG_CHOICES,
            default_start=start.isoformat(), default_end=end.isoformat(), error=request.args.get("error", ""),
        )

    @app.post("/report")
    def report_download():
        try:
            start = date.fromisoformat(request.form.get("start", ""))
            end = date.fromisoformat(request.form.get("end", ""))
        except ValueError:
            return redirect(url_for("stats_page", error="날짜 형식이 올바르지 않습니다.", _anchor="report"))
        with lock:
            try:
                path = current().make_report(start, end)
            except (ServiceError, ReportError) as error:
                return redirect(url_for("stats_page", error=str(error), _anchor="report"))
        return send_file(path, as_attachment=True, download_name=path.name, mimetype="application/pdf")

    # --- JSON API (시험 진행용) ---

    @app.post("/api/today/known")
    def api_today_known():
        # 오늘의 단어 '외웠어요' 체크. 목록·카드 보기에서 누를 때마다 DB에 바로 저장한다 (암기 이력 VOCA-FR-014)
        body = request.get_json(silent=True) or {}
        with lock:
            try:
                return jsonify(current().set_known(today(), str(body.get("english", "")), bool(body.get("known", True))))
            except ServiceError as error:
                return jsonify({"error": str(error)}), 400

    @app.post("/api/star")
    def api_star():
        # 별표 달기·떼기 (VOCA-FR-071 후보). 누를 때마다 DB에 바로 저장한다
        body = request.get_json(silent=True) or {}
        with lock:
            try:
                return jsonify(current().set_star(str(body.get("english", "")), bool(body.get("starred", True))))
            except ServiceError as error:
                return jsonify({"error": str(error)}), 400

    @app.post("/api/quiz/start")
    def api_quiz_start():
        body = request.get_json(silent=True) or {}
        with lock:
            try:
                try:
                    size = int(body.get("size", QUIZ_SIZE))
                except (TypeError, ValueError):
                    return jsonify({"error": "문제 수는 숫자로 보내 주세요."}), 400
                service = current()
                mode = str(body.get("mode", "mixed"))
                started = service.start_quiz(body.get("kind", "daily"), today(), mode, size)
                # 2026-12-08: 설정 화면의 '시험 기본값'을 없앤 대신, 시험 시작 때 고른 문제 수·형식을 다음 기본값으로 저장한다
                # (VOCA-FR-062 시험 기본값 DB 저장은 그대로 지킨다)
                try:
                    save_settings(db, service.user_id, {"quiz_size": size, "quiz_mode": mode})
                except ValueError:
                    pass
                return jsonify(started)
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

    @app.errorhandler(RequestEntityTooLarge)
    def handle_too_large(error):
        message = "파일이 20MB보다 커서 올릴 수 없어요."
        if request.path.startswith("/api/"):
            return jsonify({"error": message}), 413
        return render_template("error.html", active="", title="파일이 너무 커요", message=message), 413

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
