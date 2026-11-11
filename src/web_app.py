#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - Flask 웹 앱 (화면 라우트와 JSON API)
# 파일 위치: src/web_app.py
# 실행 방법: 프로젝트 루트에서 `python src/web_app.py` 후 브라우저에서 http://127.0.0.1:5000 접속

from __future__ import annotations

import threading
import webbrowser
from datetime import date
from pathlib import Path
from typing import Callable

from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.exceptions import HTTPException

from report import ReportError
from web_service import ServiceError, VocaService, week_range
from word_store import WordFileError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
BOOK_PATH = DATA_DIR / "books" / "주요영단어2000.csv"
PROGRESS_PATH = DATA_DIR / "progress.json"
HISTORY_PATH = DATA_DIR / "history.jsonl"
REPORT_DIR = DATA_DIR / "reports"
HOST = "127.0.0.1"
PORT = 5000


def create_app(service: VocaService | None = None, today_fn: Callable[[], date] = date.today) -> Flask:
    app = Flask(__name__)
    voca = service or VocaService(BOOK_PATH, PROGRESS_PATH, HISTORY_PATH, REPORT_DIR)
    # 한 사람이 쓰는 앱이지만, 여러 요청이 진도 파일을 동시에 쓰지 않도록 한 줄로 세운다
    lock = threading.Lock()

    def today() -> date:
        return today_fn()

    # --- 화면 ---

    @app.get("/")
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
        start, end = week_range(today())
        return render_template(
            "results.html",
            active="results",
            sessions=sessions,
            default_start=start.isoformat(),
            default_end=end.isoformat(),
            error=request.args.get("error", ""),
        )

    @app.get("/stats")
    def stats_page():
        with lock:
            view = voca.stats(today())
        return render_template("stats.html", active="stats", view=view)

    @app.get("/review")
    def review_page():
        with lock:
            view = voca.review_list()
        return render_template("review.html", active="review", view=view)

    @app.post("/review/status")
    def review_status():
        english = request.form.get("english", "")
        status = request.form.get("status", "")
        with lock:
            try:
                voca.set_review_status(english, status)
            except (ServiceError, WordFileError) as error:
                return redirect(url_for("review_page", error=str(error)))
        return redirect(url_for("review_page"))

    @app.post("/report")
    def report_download():
        try:
            start = date.fromisoformat(request.form.get("start", ""))
            end = date.fromisoformat(request.form.get("end", ""))
        except ValueError:
            return redirect(url_for("results_page", error="날짜 형식이 올바르지 않습니다."))
        with lock:
            try:
                path = voca.make_report(start, end)
            except (ServiceError, ReportError) as error:
                return redirect(url_for("results_page", error=str(error)))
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

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"error": error.description}), error.code
        return error

    return app


def main() -> None:
    app = create_app()
    threading.Timer(1.0, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    app.run(host=HOST, port=PORT, debug=False)


if __name__ == "__main__":
    main()
