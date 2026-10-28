#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 오늘 학습 탭 (무작위 암기 카드, 주차별 하루 신규 목표) (FR-03)
# 파일 위치: src/study_view.py

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from study_rules import count_learned_on, get_daily_new_target, get_week_number, pick_new_words

if TYPE_CHECKING:
    from main import MainWindow


class StudyView(QWidget):
    def __init__(self, app: MainWindow):
        super().__init__()
        self.app = app
        self.session: dict | None = None

        self.header_label = QLabel()
        self.header_label.setStyleSheet("font-size: 15px; font-weight: bold;")
        self.progress_bar = QProgressBar()
        self.progress_bar.setFormat("오늘 %v / %m개")

        self.caption_label = QLabel()
        self.caption_label.setStyleSheet("color: #6B7280;")
        self.word_label = QLabel()
        self.word_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.word_label.setStyleSheet("font-size: 40px; font-weight: bold; padding: 24px;")
        self.meaning_label = QLabel()
        self.meaning_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.meaning_label.setWordWrap(True)
        self.meaning_label.setStyleSheet("font-size: 18px; padding: 8px;")
        self.message_label = QLabel()
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setStyleSheet("font-size: 15px; color: #374151; padding: 24px;")
        self.message_label.setWordWrap(True)

        self.action_button = QPushButton()
        self.action_button.setMinimumHeight(40)
        self.action_button.clicked.connect(self._on_action)

        layout = QVBoxLayout(self)
        layout.addWidget(self.header_label)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.caption_label)
        layout.addStretch(1)
        layout.addWidget(self.word_label)
        layout.addWidget(self.meaning_label)
        layout.addWidget(self.message_label)
        layout.addStretch(1)
        layout.addWidget(self.action_button)

    def refresh(self) -> None:
        today = self.app.today()
        book = self.app.book
        week = get_week_number(self.app.progress.start_date, today)
        target = get_daily_new_target(week)
        learned_today = count_learned_on(book, today)

        self.header_label.setText(f"{week}주차 · 하루 신규 목표 {target}개")
        self.progress_bar.setMaximum(target)
        self.progress_bar.setValue(min(learned_today, target))

        # 같은 날에는 카드 순서를 유지하고, 날이 바뀌면 새로 고른다
        if self.session is None or self.session["day"] != today:
            remaining = max(target - learned_today, 0)
            self.session = {
                "day": today,
                "words": pick_new_words(book, remaining),
                "index": 0,
                "flipped": False,
            }
        self._show_card()

    def reset_session(self) -> None:
        """단어장이 바뀌면 다음 화면 갱신 때 카드를 다시 고른다."""
        self.session = None

    def _show_card(self) -> None:
        session = self.session
        if not session["words"]:
            self._show_message("오늘 학습할 새 단어가 없습니다. 목표를 채웠거나 남은 단어가 없습니다.")
            return
        if session["index"] >= len(session["words"]):
            self._show_message("오늘 카드 학습을 모두 마쳤습니다.")
            return

        word = session["words"][session["index"]]
        self.caption_label.setText(f"카드 {session['index'] + 1} / {len(session['words'])}")
        self.word_label.setText(word.english)
        self.word_label.setVisible(True)
        self.message_label.setVisible(False)

        if not session["flipped"]:
            self.meaning_label.setText("")
            self.action_button.setText("뜻 보기")
        else:
            examples = "\n".join(word.examples)
            self.meaning_label.setText(f"뜻: {word.meaning_text}\n\n{examples}")
            self.action_button.setText("다음 카드")
        self.action_button.setEnabled(True)

    def _show_message(self, text: str) -> None:
        self.caption_label.setText("")
        self.word_label.setVisible(False)
        self.meaning_label.setText("")
        self.message_label.setText(text)
        self.message_label.setVisible(True)
        self.action_button.setEnabled(False)
        self.action_button.setText("다음 카드")

    def _on_action(self) -> None:
        session = self.session
        if session is None or not session["words"] or session["index"] >= len(session["words"]):
            return
        word = session["words"][session["index"]]

        if not session["flipped"]:
            # 뜻을 처음 보는 순간 학습 완료로 기록한다
            self.app.record_study(word)
            session["flipped"] = True
        else:
            session["index"] += 1
            session["flipped"] = False
        self._show_card()
