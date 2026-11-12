#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - Flask 웹 앱 (화면 라우트와 JSON API)
# 파일 위치: src/web_app.py
# 실행 방법: 프로젝트 루트에서 `python src/web_app.py` 후 브라우저에서 http://127.0.0.1:5000 접속

from __future__ import annotations

import os
import shutil
import threading
import webbrowser
from datetime import date
from pathlib import Path
from typing import Callable

from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.exceptions import HTTPException

from report import ReportError
from web_service import ServiceError, VocaService, type_accuracy, week_range
from word_store import WordFileError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
BOOK_PATH = DATA_DIR / "books" / "주요영단어2000.csv"
PROGRESS_PATH = DATA_DIR / "progress.json"
HISTORY_PATH = DATA_DIR / "history.jsonl"
REPORT_DIR = DATA_DIR / "reports"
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


def create_app(service: VocaService | None = None, today_fn: Callable[[], date] = date.today) -> Flask:
    app = Flask(__name__)
    voca = service or VocaService(BOOK_PATH, PROGRESS_PATH, HISTORY_PATH, REPORT_DIR)
    # 한 사람이 쓰는 앱이지만, 여러 요청이 진도 파일을 동시에 쓰지 않도록 한 줄로 세운다
    lock = threading.Lock()

    def today() -> date:
        return today_fn()

    # --- 화면 ---

    @app.get("/")
    def home_page():
        # 메인: 오늘 할 일(단어 외우기, 일일 시험, 주간 시험)만 모아서 보여 준다
        with lock:
            view = voca.today_view(today())
            stats = voca.stats(today())
        return render_template("home.html", active="home", view=view, next_weekly=stats["next_weekly"])

    @app.get("/today")
    def today_page():
        with lock:
            view = voca.today_view(today())
        return render_template("today.html", active="today", view=view, error=request.args.get("error", ""))

    @app.post("/today/study-done")
    def study_done():
        with lock:
            try:
                voca.mark_study_done(today())
            except ServiceError as error:
                return redirect(url_for("today_page", error=str(error)))
        return redirect(url_for("today_page"))

    @app.get("/quiz")
    def quiz_page():
        kind = request.args.get("kind", "daily")
        if kind not in ("daily", "weekly"):
            abort(404)
        return render_template("quiz.html", active="today", kind=kind)

    @app.get("/calendar")
    def calendar_page():
        now = today()
        year = request.args.get("year", type=int) or now.year
        month = request.args.get("month", type=int) or now.month
        if not 1 <= month <= 12:
            abort(404)
        with lock:
            view = voca.calendar_month(year, month)
        return render_template("calendar.html", active="calendar", view=view, today=now.isoformat())

    @app.get("/calendar/<day_text>")
    def calendar_day_page(day_text: str):
        try:
            day = date.fromisoformat(day_text)
        except ValueError:
            abort(404)
        with lock:
            detail = voca.day_detail(day)
        return render_template("day.html", active="calendar", detail=detail)

    @app.get("/results")
    def results_page():
        with lock:
            sessions = voca.results()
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
            active="report",
            default_start=start.isoformat(),
            default_end=end.isoformat(),
            error=request.args.get("error", ""),
        )

    @app.get("/stats")
    def stats_page():
        with lock:
            view = voca.stats(today())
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
                path = voca.make_report(start, end)
            except (ServiceError, ReportError) as error:
                return redirect(url_for("report_page", error=str(error)))
        return send_file(path, as_attachment=True, download_name=path.name, mimetype="application/pdf")

    # --- JSON API (시험 진행용) ---

    @app.post("/api/quiz/start")
    def api_quiz_start():
        body = request.get_json(silent=True) or {}
        with lock:
            try:
                return jsonify(voca.start_quiz(body.get("kind", "daily"), today()))
            except ServiceError as error:
                return jsonify({"error": str(error)}), 400

    @app.post("/api/quiz/answer")
    def api_quiz_answer():
        body = request.get_json(silent=True) or {}
        with lock:
            try:
                return jsonify(voca.answer_quiz(str(body.get("session", "")), str(body.get("answer", ""))))
            except ServiceError as error:
                return jsonify({"error": str(error)}), 400

    @app.errorhandler(WordFileError)
    def handle_word_file_error(error: WordFileError):
        # 단어장 형식 오류는 줄 번호가 든 메시지를 그대로 보여 준다 (FR-01, NFR-03)
        if request.path.startswith("/api/"):
            return jsonify({"error": str(error)}), 500
        return render_template("error.html", active="", title="단어장 오류", message=str(error)), 500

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
