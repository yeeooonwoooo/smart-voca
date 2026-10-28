#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - PyQt6 데스크톱 창 (탭 구성, 데이터 불러오기·저장, 이력 기록)
# 파일 위치: src/main.py
# 실행 방법: 프로젝트 루트에서 `python src/main.py`

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

from PyQt6.QtWidgets import QApplication, QLabel, QMainWindow, QMessageBox, QTabWidget, QVBoxLayout, QWidget

from book_view import BookView
from exam_view import ExamView
from history_store import EVENT_QUIZ, EVENT_STUDY, append_history, read_history
from quiz import Question
from stats_view import StatsView
from study_rules import find_review_due_words, mark_learned
from study_view import StudyView
from word_store import (
    Progress,
    Word,
    WordFileError,
    apply_progress,
    load_word_csv,
    read_progress,
    save_word_csv,
    sync_progress,
    write_progress,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_BOOK_PATH = DATA_DIR / "books" / "주요영단어2000.csv"
PROGRESS_PATH = DATA_DIR / "progress.json"
HISTORY_PATH = DATA_DIR / "history.jsonl"
REPORT_DIR = DATA_DIR / "reports"


class MainWindow(QMainWindow):
    """화면 전체. 단어장·진도·이력을 들고 있고, 각 탭은 이 창을 통해 데이터를 읽고 기록한다."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("스마트 보카")
        self.resize(1000, 720)

        self.books_dir = DATA_DIR / "books"
        self.report_dir = REPORT_DIR
        self.book: list[Word] = []
        self.book_path: Path | None = None
        self.progress: Progress = read_progress(PROGRESS_PATH, self.today())
        if not PROGRESS_PATH.exists():
            write_progress(PROGRESS_PATH, self.progress)

        self.review_label = QLabel()
        self.review_label.setStyleSheet("color: #B45309; font-weight: bold; padding: 4px;")
        self.review_label.setVisible(False)

        self.study_view = StudyView(self)
        self.exam_view = ExamView(self)
        self.book_view = BookView(self)
        self.stats_view = StatsView(self)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.study_view, "오늘 학습")
        self.tabs.addTab(self.exam_view, "시험")
        self.tabs.addTab(self.book_view, "단어장")
        self.tabs.addTab(self.stats_view, "통계")
        self.tabs.currentChanged.connect(lambda _index: self.refresh_views())

        layout = QVBoxLayout()
        layout.addWidget(self.review_label)
        layout.addWidget(self.tabs)
        container = QWidget()
        container.setLayout(layout)
        self.setCentralWidget(container)

        self._load_startup_book()
        self.refresh_views()

    # --- 데이터 접근 ---

    def today(self) -> date:
        return date.today()

    def history(self) -> list[dict]:
        return read_history(HISTORY_PATH)

    # --- 단어장 ---

    def import_book(self, path: Path) -> None:
        """단어장 CSV를 읽는다. 형식 오류면 예외를 그대로 올리고 기존 단어장은 바꾸지 않는다 (NFR-03)."""
        words = load_word_csv(path)
        apply_progress(words, self.progress)
        self.book = words
        self.book_path = path
        self.refresh_views()

    def export_book(self, path: Path) -> None:
        save_word_csv(path, self.book)

    def _load_startup_book(self) -> None:
        if not DEFAULT_BOOK_PATH.exists():
            QMessageBox.warning(self, "단어장 없음", f"기본 단어장을 찾을 수 없습니다.\n{DEFAULT_BOOK_PATH}")
            return
        try:
            self.import_book(DEFAULT_BOOK_PATH)
        except WordFileError as error:
            QMessageBox.warning(self, "단어장 오류", str(error))

    # --- 기록 ---

    def record_study(self, word: Word) -> None:
        """카드를 넘겨 본 단어를 학습 완료로 기록하고 암기 이력을 남긴다."""
        mark_learned(word, self.today())
        self._save_progress()
        append_history(HISTORY_PATH, {"date": self.today().isoformat(), "event": EVENT_STUDY, "word": word.english})
        self.refresh_views()

    def record_quiz(self, session_id: str, question: Question, user_answer: str, correct: bool) -> None:
        """시험 답 한 건을 이력에 남긴다. 학습 완료 단어를 맞히면 마지막 학습일을 오늘로 갱신한다 (ADR-07)."""
        today = self.today()
        append_history(
            HISTORY_PATH,
            {
                "date": today.isoformat(),
                "event": EVENT_QUIZ,
                "session": session_id,
                "word": question.word.english,
                "direction": question.direction,
                "type": question.kind,
                "correct": correct,
                "answer": user_answer,
            },
        )
        if correct and question.word.is_learned:
            question.word.last_studied_on = today
            self._save_progress()

    def _save_progress(self) -> None:
        sync_progress(self.progress, self.book)
        write_progress(PROGRESS_PATH, self.progress)

    # --- 화면 갱신 ---

    def refresh_views(self) -> None:
        self._refresh_review_banner()
        for view in (self.study_view, self.exam_view, self.book_view, self.stats_view):
            view.refresh()

    def _refresh_review_banner(self) -> None:
        due_words = find_review_due_words(self.book, self.today())
        self.review_label.setVisible(bool(due_words))
        if due_words:
            self.review_label.setText(f"복습할 단어 {len(due_words)}개 (마지막 학습 후 7일 경과)")
            self.review_label.setToolTip(", ".join(word.english for word in due_words))


def main() -> int:
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
