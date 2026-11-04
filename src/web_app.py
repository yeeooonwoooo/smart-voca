#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-04 - 스마트보카 - Flask 웹 앱 (화면 라우트와 JSON API, 단어장 업로드·다운로드, 보고서 내려받기)
# 파일 위치: src/web_app.py
# 실행 방법: 프로젝트 루트에서 `python src/web_app.py` 후 브라우저에서 http://127.0.0.1:5000 접속

from __future__ import annotations

import io
import os
import tempfile
import threading
import webbrowser
from datetime import date
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file
from werkzeug.exceptions import HTTPException

from report import ReportError
from web_service import QuizError, VocaService
from word_store import WordFileError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_BOOK_PATH = DATA_DIR / "books" / "주요영단어2000.csv"
PROGRESS_PATH = DATA_DIR / "progress.json"
HISTORY_PATH = DATA_DIR / "history.jsonl"
REPORT_DIR = DATA_DIR / "reports"
HOST = "127.0.0.1"
PORT = 5000


def create_app(service: VocaService | None = None) -> Flask:
    app = Flask(__name__)
    voca = service or VocaService(DEFAULT_BOOK_PATH, PROGRESS_PATH, HISTORY_PATH, REPORT_DIR)
    # 한 사람이 한 PC에서 쓰는 앱이지만, 여러 요청이 동시에 진도를 쓰지 않도록 한 줄로 세운다
    lock = threading.Lock()

    # --- 화면 ---

    @app.get("/")
    def study_page():
        return render_template("study.html", active="study")

    @app.get("/quiz")
    def quiz_page():
        return render_template("quiz.html", active="quiz")

    @app.get("/book")
    def book_page():
        return render_template("book.html", active="book")

    @app.get("/stats")
    def stats_page():
        return render_template("stats.html", active="stats")

    # --- 상태와 오늘 학습 ---

    @app.get("/api/state")
    def get_state():
        with lock:
            return jsonify(voca.state())

    @app.get("/api/study/card")
    def get_study_card():
        with lock:
            return jsonify(voca.study_card())

    @app.post("/api/study/flip")
    def flip_study_card():
        with lock:
            return jsonify(voca.study_flip())

    @app.post("/api/study/next")
    def next_study_card():
        with lock:
            return jsonify(voca.study_next())

    # --- 시험 ---

    @app.post("/api/quiz")
    def start_quiz():
        body = request.get_json(silent=True) or {}
        count = _parse_count(body.get("count"))
        with lock:
            return jsonify(
                voca.start_quiz(
                    direction=str(body.get("direction", "")),
                    kind=str(body.get("kind", "")),
                    count=count,
                    scope=str(body.get("scope", "")),
                )
            )

    @app.post("/api/quiz/<quiz_id>/answer")
    def answer_quiz(quiz_id: str):
        body = request.get_json(silent=True) or {}
        index = body.get("index")
        if not isinstance(index, int):
            raise QuizError("문항 번호가 올바르지 않습니다.")
        with lock:
            return jsonify(voca.answer_quiz(quiz_id, index, str(body.get("answer", ""))))

    @app.post("/api/quiz/<quiz_id>/finish")
    def finish_quiz(quiz_id: str):
        with lock:
            return jsonify(voca.finish_quiz(quiz_id))

    # --- 단어장 ---

    @app.get("/api/book")
    def get_book():
        with lock:
            return jsonify(voca.book_summary())

    @app.post("/api/book/import")
    def import_book():
        uploaded = request.files.get("file")
        if uploaded is None or not uploaded.filename:
            raise WordFileError("불러올 CSV 파일을 고르세요.")
        temp_path = _save_temp_csv(uploaded)
        try:
            with lock:
                voca.import_book(temp_path, uploaded.filename)
                return jsonify(voca.book_summary())
        finally:
            os.remove(temp_path)

    @app.get("/api/book/export")
    def export_book():
        # Windows에서는 열린 임시 파일을 지울 수 없으므로 내용을 메모리에 옮긴 뒤 바로 지운다
        temp_path = _make_temp_path()
        try:
            with lock:
                voca.export_book(temp_path)
            csv_bytes = temp_path.read_bytes()
        finally:
            os.remove(temp_path)
        return send_file(
            io.BytesIO(csv_bytes), as_attachment=True, download_name="내단어장.csv", mimetype="text/csv"
        )

    # --- 통계와 보고서 ---

    @app.get("/api/stats")
    def get_stats():
        with lock:
            return jsonify(voca.stats())

    @app.get("/report")
    def download_report():
        start = _parse_date(request.args.get("start"), "시작일")
        end = _parse_date(request.args.get("end"), "종료일")
        with lock:
            output = voca.make_report(start, end)
        return send_file(output, as_attachment=True, download_name=output.name, mimetype="application/pdf")

    # --- 오류 응답 ---

    @app.errorhandler(QuizError)
    @app.errorhandler(WordFileError)
    @app.errorhandler(ValueError)
    def handle_input_error(error: Exception):
        return jsonify(error=str(error)), 400

    @app.errorhandler(ReportError)
    def handle_report_error(error: ReportError):
        return jsonify(error=str(error)), 500

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        return jsonify(error=error.description), error.code or 500

    return app


def _parse_count(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise QuizError("문항 수는 숫자로 입력하세요.")


def _parse_date(text: str | None, label: str) -> date:
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        raise ValueError(f"{label}을 YYYY-MM-DD 형식으로 고르세요.")


def _make_temp_path() -> Path:
    file_descriptor, temp_name = tempfile.mkstemp(suffix=".csv")
    os.close(file_descriptor)
    return Path(temp_name)


def _save_temp_csv(uploaded) -> Path:
    temp_path = _make_temp_path()
    uploaded.save(str(temp_path))
    return temp_path


if __name__ == "__main__":
    flask_app = create_app()
    webbrowser.open(f"http://{HOST}:{PORT}")
    flask_app.run(host=HOST, port=PORT, debug=False)
