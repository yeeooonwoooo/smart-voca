#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 단어장 탭 (CSV 불러오기·저장, 단어 목록 검색) (FR-01, FR-02)
# 파일 위치: src/book_view.py

from __future__ import annotations

import csv
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:
    from main import MainWindow


class BookView(QWidget):
    def __init__(self, app: MainWindow):
        super().__init__()
        self.app = app
        self._shown_book: list | None = None
        self._shown_key: tuple | None = None

        self.info_label = QLabel()
        self.info_label.setStyleSheet("font-size: 14px; font-weight: bold;")

        load_button = QPushButton("CSV 불러오기")
        load_button.clicked.connect(self._import)
        save_button = QPushButton("CSV로 저장")
        save_button.clicked.connect(self._export)

        top = QHBoxLayout()
        top.addWidget(self.info_label, 1)
        top.addWidget(load_button)
        top.addWidget(save_button)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("영어 단어 또는 뜻으로 검색")
        self.search_input.textChanged.connect(lambda _text: self.refresh())

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["영어", "뜻", "예문", "상태"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.search_input)
        layout.addWidget(self.table)

    def refresh(self) -> None:
        book = self.app.book
        query = self.search_input.text().strip().casefold()
        learned_count = sum(1 for word in book if word.is_learned)
        self.info_label.setText(
            f"단어장: {self.app.book_path.name if self.app.book_path else '없음'} · 전체 {len(book)}개 · 학습 완료 {learned_count}개"
        )

        # 화면에 보이는 내용이 바뀐 경우에만 목록을 다시 그린다
        key = (learned_count, query)
        if book is self._shown_book and key == self._shown_key:
            return
        self._shown_book, self._shown_key = book, key

        matches = [
            word
            for word in book
            if not query or query in word.english.casefold() or query in word.meaning_text.casefold()
        ]
        self.table.setRowCount(len(matches))
        for row, word in enumerate(matches):
            self.table.setItem(row, 0, QTableWidgetItem(word.english))
            self.table.setItem(row, 1, QTableWidgetItem(word.meaning_text))
            self.table.setItem(row, 2, QTableWidgetItem(word.examples[0] if word.examples else ""))
            self.table.setItem(row, 3, QTableWidgetItem("학습 완료" if word.is_learned else "미학습"))

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "단어장 CSV 불러오기", str(self.app.books_dir), "CSV 파일 (*.csv)")
        if not path:
            return
        try:
            self.app.import_book(Path(path))
        except (ValueError, OSError, csv.Error) as error:
            # 형식이 잘못되면 기존 단어장은 그대로 두고 오류 위치를 알려 준다
            QMessageBox.warning(self, "단어장 불러오기 실패", f"{error}\n\n기존 단어장은 바꾸지 않았습니다.")
            return
        self.app.study_view.reset_session()
        self.app.refresh_views()
        QMessageBox.information(self, "불러오기 완료", f"단어 {len(self.app.book)}개를 불러왔습니다.")

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "단어장 CSV 저장", str(self.app.books_dir / "내단어장.csv"), "CSV 파일 (*.csv)"
        )
        if not path:
            return
        try:
            self.app.export_book(Path(path))
        except OSError as error:
            QMessageBox.warning(self, "저장 실패", str(error))
            return
        QMessageBox.information(self, "저장 완료", f"단어장을 저장했습니다.\n{path}")
