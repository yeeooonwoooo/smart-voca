#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 시험 탭 (방향·유형·문항 수·범위 선택, 문항별 채점과 기록) (FR-04~06)
# 파일 위치: src/exam_view.py

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from quiz import (
    DIRECTION_EN_TO_KO,
    DIRECTION_KO_TO_EN,
    DIRECTION_LABELS,
    KIND_CHOICE,
    KIND_LABELS,
    KIND_OX,
    KIND_SHORT,
    Question,
    build_questions,
    grade,
)

if TYPE_CHECKING:
    from main import MainWindow

SCOPE_LEARNED = "learned"
SCOPE_ALL = "all"
DEFAULT_QUESTION_COUNT = 20
FEEDBACK_STYLE = "font-size: 16px; padding: 8px; color: {color};"


class ExamView(QWidget):
    def __init__(self, app: MainWindow):
        super().__init__()
        self.app = app
        self.session: dict | None = None

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_setup_page())
        self.stack.addWidget(self._build_run_page())

        layout = QVBoxLayout(self)
        layout.addWidget(self.stack)

    # --- 화면 구성 ---

    def _build_setup_page(self) -> QWidget:
        page = QWidget()

        self.direction_combo = QComboBox()
        for direction in (DIRECTION_KO_TO_EN, DIRECTION_EN_TO_KO):
            self.direction_combo.addItem(DIRECTION_LABELS[direction], direction)

        self.kind_combo = QComboBox()
        for kind in (KIND_SHORT, KIND_CHOICE, KIND_OX):
            self.kind_combo.addItem(KIND_LABELS[kind], kind)

        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, 500)
        self.count_spin.setValue(DEFAULT_QUESTION_COUNT)

        self.scope_combo = QComboBox()
        self.scope_combo.addItem("학습 완료 단어", SCOPE_LEARNED)
        self.scope_combo.addItem("전체 단어", SCOPE_ALL)
        self.scope_combo.currentIndexChanged.connect(lambda _index: self.refresh())

        self.pool_label = QLabel()
        self.pool_label.setStyleSheet("color: #6B7280;")

        form = QFormLayout()
        form.addRow("시험 방향", self.direction_combo)
        form.addRow("문항 유형", self.kind_combo)
        form.addRow("문항 수", self.count_spin)
        form.addRow("출제 범위", self.scope_combo)
        options_box = QGroupBox("시험 설정")
        options_box.setLayout(form)

        start_button = QPushButton("시험 시작")
        start_button.setMinimumHeight(40)
        start_button.clicked.connect(self._start)

        layout = QVBoxLayout(page)
        layout.addWidget(options_box)
        layout.addWidget(self.pool_label)
        layout.addStretch(1)
        layout.addWidget(start_button)
        return page

    def _build_run_page(self) -> QWidget:
        page = QWidget()

        self.caption_label = QLabel()
        self.caption_label.setStyleSheet("color: #6B7280; font-size: 13px;")
        self.prompt_label = QLabel()
        self.prompt_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.prompt_label.setWordWrap(True)
        self.prompt_label.setStyleSheet("font-size: 30px; font-weight: bold; padding: 20px;")

        self.answer_host = QWidget()
        self.answer_layout = QVBoxLayout(self.answer_host)

        self.feedback_label = QLabel()
        self.feedback_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.feedback_label.setWordWrap(True)

        self.stop_button = QPushButton("시험 중단")
        self.stop_button.clicked.connect(self._finish)
        self.next_button = QPushButton()
        self.next_button.setMinimumHeight(40)
        self.next_button.clicked.connect(self._on_next_clicked)

        bottom = QHBoxLayout()
        bottom.addWidget(self.stop_button)
        bottom.addWidget(self.next_button)

        layout = QVBoxLayout(page)
        layout.addWidget(self.caption_label)
        layout.addWidget(self.prompt_label)
        layout.addWidget(self.answer_host)
        layout.addWidget(self.feedback_label)
        layout.addStretch(1)
        layout.addLayout(bottom)
        return page

    def keyPressEvent(self, event) -> None:
        # 엔터 처리를 한 곳에서만 한다.
        # - 답을 낸 뒤: 다음 문항(또는 결과 화면)으로 넘어간다.
        # - 답을 내기 전 단답형 입력창: 제출한다.
        # 버튼과 입력창은 엔터를 받아도 이 탭까지 전달하므로 여기서 함께 처리한다.
        session = self.session
        is_enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if is_enter and session:
            if (session["answered"] or session["finished"]) and self.next_button.isVisible():
                self._on_next_clicked()
                return
            focused = self.focusWidget()
            if not session["answered"] and isinstance(focused, QLineEdit):
                self._answer(focused.text())
                return
        super().keyPressEvent(event)

    # --- 화면 갱신 ---

    def refresh(self) -> None:
        if self.stack.currentIndex() == 0:
            self.pool_label.setText(f"출제 가능한 단어: {len(self._pool())}개")

    def _pool(self) -> list:
        if self.scope_combo.currentData() == SCOPE_ALL:
            return list(self.app.book)
        return [word for word in self.app.book if word.is_learned]

    # --- 시험 시작 ---

    def _start(self) -> None:
        pool = self._pool()
        if not pool:
            QMessageBox.information(self, "시험 불가", "출제할 단어가 없습니다. 학습 완료 단어가 없으면 '전체 단어'로 골라 주세요.")
            return
        kind = self.kind_combo.currentData()
        if kind in (KIND_CHOICE, KIND_OX) and len(self.app.book) < 2:
            QMessageBox.information(self, "시험 불가", "보기형 문항은 단어장에 단어가 2개 이상 있어야 합니다.")
            return

        requested = self.count_spin.value()
        questions = build_questions(self.app.book, pool, requested, self.direction_combo.currentData(), kind)
        if len(questions) < requested:
            QMessageBox.information(
                self, "문항 수 조정", f"출제 가능한 단어가 {len(questions)}개뿐이라 {len(questions)}문항으로 진행합니다."
            )

        self.session = {
            "id": uuid.uuid4().hex,
            "questions": questions,
            "index": 0,
            "answered": False,
            "correct": 0,
            "answered_count": 0,
            "finished": False,
        }
        self.stack.setCurrentIndex(1)
        self._show_question()

    # --- 문항 표시와 답 ---

    def _show_question(self) -> None:
        session = self.session
        index = session["index"]
        question = session["questions"][index]

        self.caption_label.setText(
            f"문항 {index + 1} / {len(session['questions'])} · {DIRECTION_LABELS[question.direction]} · {KIND_LABELS[question.kind]}"
        )
        self.prompt_label.setText(question.prompt)
        self._set_feedback("", "#374151")
        self.next_button.setVisible(False)
        self.stop_button.setVisible(True)
        _clear_layout(self.answer_layout)
        self._build_answer_widgets(question)

    def _build_answer_widgets(self, question: Question) -> None:
        if question.kind == KIND_SHORT:
            answer_input = QLineEdit()
            answer_input.setPlaceholderText(
                "뜻을 입력하세요" if question.direction == DIRECTION_EN_TO_KO else "영어 단어를 입력하세요"
            )
            answer_input.setMinimumHeight(36)
            submit = QPushButton("제출")
            submit.setMinimumHeight(36)
            submit.clicked.connect(lambda: self._answer(answer_input.text()))
            row = QHBoxLayout()
            row.addWidget(answer_input)
            row.addWidget(submit)
            self.answer_layout.addLayout(row)
            answer_input.setFocus()
            return

        for option in question.options:
            button = QPushButton(option)
            button.setMinimumHeight(44)
            button.clicked.connect(lambda _checked=False, value=option: self._answer(value))
            self.answer_layout.addWidget(button)

    def _answer(self, user_answer: str) -> None:
        session = self.session
        if session is None or session["answered"] or session["finished"]:
            return
        question = session["questions"][session["index"]]
        if question.kind == KIND_SHORT and not user_answer.strip():
            self._set_feedback("답을 입력하세요.", "#374151")
            return

        correct = grade(question, user_answer)
        self.app.record_quiz(session["id"], question, user_answer, correct)
        session["answered"] = True
        session["answered_count"] += 1
        if correct:
            session["correct"] += 1
            self._set_feedback("정답입니다.", "#047857")
        else:
            self._set_feedback(f"오답입니다. 정답: {' / '.join(question.accepted)}", "#B91C1C")

        _disable_layout(self.answer_layout)
        is_last = session["index"] + 1 >= len(session["questions"])
        self.next_button.setText("결과 보기" if is_last else "다음 문항")
        self.next_button.setVisible(True)
        self.stop_button.setVisible(False)
        # 다음 버튼에 포커스를 주면 엔터 한 번으로 다음 문항으로 넘어간다
        self.next_button.setFocus()

    def _on_next_clicked(self) -> None:
        session = self.session
        if session is None:
            return
        if session["finished"]:
            self._back_to_setup()
            return
        if session["index"] + 1 >= len(session["questions"]):
            self._finish()
            return
        session["index"] += 1
        session["answered"] = False
        self._show_question()

    def _finish(self) -> None:
        session = self.session
        if session is None or session["finished"]:
            return
        session["finished"] = True
        answered = session["answered_count"]
        correct = session["correct"]
        score = f"{correct / answered * 100:.1f}%" if answered else "-"

        self.caption_label.setText("시험 결과")
        self.prompt_label.setText(f"정답 {correct} / {answered}문항  ·  점수 {score}")
        _clear_layout(self.answer_layout)
        self._set_feedback("결과는 통계 탭과 PDF 보고서에 기록되었습니다.", "#374151")
        self.next_button.setText("처음 화면으로")
        self.next_button.setVisible(True)
        self.stop_button.setVisible(False)
        self.next_button.setFocus()

    def _back_to_setup(self) -> None:
        self.session = None
        self.stack.setCurrentIndex(0)
        self.refresh()

    def _set_feedback(self, text: str, color: str) -> None:
        self.feedback_label.setText(text)
        self.feedback_label.setStyleSheet(FEEDBACK_STYLE.format(color=color))


def _clear_layout(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            _clear_layout(item.layout())


def _disable_layout(layout: QLayout) -> None:
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget():
            item.widget().setEnabled(False)
        elif item.layout():
            _disable_layout(item.layout())
