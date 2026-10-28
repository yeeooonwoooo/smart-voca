#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 통계 탭 (학습 완료·목표 달성률·정답률, 기간별 PDF 보고서 저장) (FR-09, FR-10)
# 파일 위치: src/stats_view.py

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import (
    QDateEdit,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from history_store import EVENT_QUIZ, filter_period
from report import ReportError, build_report
from study_rules import count_learned, count_learned_on, find_review_due_words, get_daily_new_target, get_week_number

if TYPE_CHECKING:
    from main import MainWindow

REPORT_DEFAULT_DAYS = 6


class StatsView(QWidget):
    def __init__(self, app: MainWindow):
        super().__init__()
        self.app = app

        self.learned_label = QLabel()
        self.rate_label = QLabel()
        self.accuracy_label = QLabel()
        self.today_label = QLabel()
        self.review_label = QLabel()
        self.learned_bar = QProgressBar()

        stats_box = QGroupBox("진도 통계")
        stats_form = QFormLayout()
        stats_form.addRow("학습 완료", self.learned_label)
        stats_form.addRow("목표 달성률", self.rate_label)
        stats_form.addRow("", self.learned_bar)
        stats_form.addRow("퀴즈 정답률", self.accuracy_label)
        stats_form.addRow("오늘 신규 학습", self.today_label)
        stats_form.addRow("복습 대상 (7일 경과)", self.review_label)
        stats_box.setLayout(stats_form)

        self.start_edit = QDateEdit()
        self.start_edit.setCalendarPopup(True)
        self.start_edit.setDisplayFormat("yyyy-MM-dd")
        self.end_edit = QDateEdit()
        self.end_edit.setCalendarPopup(True)
        self.end_edit.setDisplayFormat("yyyy-MM-dd")

        period_row = QHBoxLayout()
        period_row.addWidget(QLabel("시작일"))
        period_row.addWidget(self.start_edit)
        period_row.addWidget(QLabel("종료일"))
        period_row.addWidget(self.end_edit)
        period_row.addStretch(1)

        report_button = QPushButton("PDF 보고서 저장")
        report_button.setMinimumHeight(36)
        report_button.clicked.connect(self._save_report)

        report_box = QGroupBox("기간별 보고서")
        report_layout = QVBoxLayout(report_box)
        report_layout.addLayout(period_row)
        report_layout.addWidget(report_button)

        layout = QVBoxLayout(self)
        layout.addWidget(stats_box)
        layout.addWidget(report_box)
        layout.addStretch(1)

        self._reset_period_defaults()

    def _reset_period_defaults(self) -> None:
        today = self.app.today()
        start = today - timedelta(days=REPORT_DEFAULT_DAYS)
        self.start_edit.setDate(QDate(start.year, start.month, start.day))
        self.end_edit.setDate(QDate(today.year, today.month, today.day))

    def refresh(self) -> None:
        book = self.app.book
        today = self.app.today()
        total = len(book)
        learned = count_learned(book)

        self.learned_label.setText(f"{learned} / {total}개")
        self.rate_label.setText(f"{learned / total * 100:.1f}%" if total else "-")
        self.learned_bar.setMaximum(max(total, 1))
        self.learned_bar.setValue(learned)

        quiz_records = [record for record in self.app.history() if record["event"] == EVENT_QUIZ]
        if quiz_records:
            correct = sum(1 for record in quiz_records if record["correct"])
            self.accuracy_label.setText(f"{correct / len(quiz_records) * 100:.1f}% ({correct}/{len(quiz_records)}문항)")
        else:
            self.accuracy_label.setText("-")

        week = get_week_number(self.app.progress.start_date, today)
        target = get_daily_new_target(week)
        learned_today = count_learned_on(book, today)
        self.today_label.setText(f"{learned_today} / {target}개 ({week}주차 목표)")

        due_count = len(find_review_due_words(book, today))
        self.review_label.setText(f"{due_count}개")

    def _save_report(self) -> None:
        start = self.start_edit.date().toPyDate()
        end = self.end_edit.date().toPyDate()
        if start > end:
            QMessageBox.warning(self, "기간 오류", "시작일이 종료일보다 늦습니다.")
            return

        default_name = f"보고서_{start:%y%m%d}-{end:%y%m%d}.pdf"
        path, _ = QFileDialog.getSaveFileName(
            self, "보고서 저장", str(self.app.report_dir / default_name), "PDF 파일 (*.pdf)"
        )
        if not path:
            return

        records = filter_period(self.app.history(), start, end)
        meanings = {word.english: word.meaning_text for word in self.app.book}
        try:
            build_report(path, start, end, records, meanings)
        except (ReportError, OSError) as error:
            QMessageBox.warning(self, "보고서 저장 실패", str(error))
            return
        QMessageBox.information(self, "보고서 저장 완료", f"기간 {start} ~ {end}\n{path}")
