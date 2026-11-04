#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-04 - 스마트보카 - 웹 서비스 로직 (단어장·진도·이력 상태, 오늘 학습 카드, 시험 흐름, 통계, 보고서). 화면과 무관
# 파일 위치: src/web_service.py

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

from history_store import EVENT_QUIZ, EVENT_STUDY, append_history, filter_period, read_history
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
from report import build_report
from study_rules import (
    count_learned,
    count_learned_on,
    find_review_due_words,
    get_daily_new_target,
    get_week_number,
    mark_learned,
    pick_new_words,
)
from word_store import (
    Progress,
    Word,
    apply_progress,
    load_word_csv,
    read_progress,
    save_word_csv,
    sync_progress,
    write_progress,
)

SCOPE_LEARNED = "learned"
SCOPE_ALL = "all"
DIRECTIONS = (DIRECTION_KO_TO_EN, DIRECTION_EN_TO_KO)
KINDS = (KIND_SHORT, KIND_CHOICE, KIND_OX)
MAX_QUESTION_COUNT = 500


class QuizError(ValueError):
    """시험을 시작하거나 답할 수 없는 조건. 메시지를 그대로 화면에 보여 준다."""


@dataclass
class StudySession:
    """오늘 카드 학습 상태. 같은 날에는 카드 순서를 유지하고, 날이 바뀌면 새로 고른다."""

    day: date
    words: list[Word]
    index: int = 0
    flipped: bool = False


@dataclass
class QuizSession:
    """진행 중인 시험. 정답은 서버에만 두고, 답할 때마다 채점 결과를 돌려준다."""

    quiz_id: str
    questions: list[Question]
    answered: dict[int, bool] = field(default_factory=dict)


class VocaService:
    """단어장, 진도, 이력을 들고 있는 서비스. 웹 라우트는 이 클래스만 호출한다."""

    def __init__(
        self,
        book_path: Path,
        progress_path: Path,
        history_path: Path,
        report_dir: Path,
        today_provider: Callable[[], date] = date.today,
    ):
        self.progress_path = progress_path
        self.history_path = history_path
        self.report_dir = report_dir
        self._today_provider = today_provider
        self.book_name = book_path.name
        self.book: list[Word] = load_word_csv(book_path)

        self.progress: Progress = read_progress(progress_path, self.today())
        apply_progress(self.book, self.progress)
        if not progress_path.exists():
            write_progress(progress_path, self.progress)

        self.study_session: StudySession | None = None
        self.quiz_sessions: dict[str, QuizSession] = {}

    # --- 공통 ---

    def today(self) -> date:
        return self._today_provider()

    def state(self) -> dict:
        """화면 상단에 쓰는 요약 (주차, 목표, 오늘 학습 수, 복습 대상)."""
        today = self.today()
        week = get_week_number(self.progress.start_date, today)
        review_words = find_review_due_words(self.book, today)
        return {
            "week": week,
            "target": get_daily_new_target(week),
            "learned_today": count_learned_on(self.book, today),
            "learned_total": count_learned(self.book),
            "total": len(self.book),
            "review_count": len(review_words),
            "review_words": [word.english for word in review_words],
        }

    # --- 오늘 학습 (FR-03, FR-07) ---

    def study_card(self) -> dict:
        return self._card_payload(self._ensure_study_session())

    def study_flip(self) -> dict:
        """카드를 뒤집는다. 뜻을 처음 보는 순간 학습 완료로 기록한다."""
        session = self._ensure_study_session()
        if session.index < len(session.words) and not session.flipped:
            self._record_study(session.words[session.index])
            session.flipped = True
        return self._card_payload(session)

    def study_next(self) -> dict:
        session = self._ensure_study_session()
        if session.index < len(session.words) and session.flipped:
            session.index += 1
            session.flipped = False
        return self._card_payload(session)

    def _ensure_study_session(self) -> StudySession:
        today = self.today()
        if self.study_session is None or self.study_session.day != today:
            target = get_daily_new_target(get_week_number(self.progress.start_date, today))
            remaining = max(target - count_learned_on(self.book, today), 0)
            self.study_session = StudySession(day=today, words=pick_new_words(self.book, remaining))
        return self.study_session

    def reset_study_session(self) -> None:
        """단어장이 바뀌면 다음 요청 때 카드를 다시 고른다."""
        self.study_session = None

    def _card_payload(self, session: StudySession) -> dict:
        if not session.words:
            return self._finished_payload("empty", "오늘 학습할 새 단어가 없습니다. 목표를 채웠거나 남은 단어가 없습니다.")
        if session.index >= len(session.words):
            return self._finished_payload("done", "오늘 카드 학습을 모두 마쳤습니다.")

        word = session.words[session.index]
        payload = {
            "status": "card",
            "caption": f"카드 {session.index + 1} / {len(session.words)}",
            "english": word.english,
            "flipped": session.flipped,
        }
        if session.flipped:
            payload["meaning"] = word.meaning_text
            payload["examples"] = word.examples
        return payload

    def _finished_payload(self, status: str, message: str) -> dict:
        """카드 학습이 끝났을 때 오늘 외운 단어 전체를 한 번에 보여 준다 (다시 보기, 기록에 영향 없음)."""
        today = self.today()
        today_words = [word for word in self.book if word.learned_on == today]
        if today_words:
            message = f"{message} 오늘 외운 단어 {len(today_words)}개입니다."
        return {
            "status": status,
            "message": message,
            "today_words": [_word_payload(word) for word in today_words],
        }

    def _record_study(self, word: Word) -> None:
        today = self.today()
        mark_learned(word, today)
        self._save_progress()
        append_history(self.history_path, {"date": today.isoformat(), "event": EVENT_STUDY, "word": word.english})

    # --- 시험 (FR-04~06) ---

    def start_quiz(self, direction: str, kind: str, count: int, scope: str) -> dict:
        if direction not in DIRECTIONS:
            raise QuizError("시험 방향을 다시 골라 주세요.")
        if kind not in KINDS:
            raise QuizError("문항 유형을 다시 골라 주세요.")
        if scope not in (SCOPE_LEARNED, SCOPE_ALL):
            raise QuizError("출제 범위를 다시 골라 주세요.")
        if not 1 <= count <= MAX_QUESTION_COUNT:
            raise QuizError(f"문항 수는 1~{MAX_QUESTION_COUNT} 사이로 입력하세요.")

        pool = self.book if scope == SCOPE_ALL else [word for word in self.book if word.is_learned]
        if not pool:
            raise QuizError("출제할 단어가 없습니다. 학습 완료 단어가 없으면 '전체 단어'로 골라 주세요.")
        if kind in (KIND_CHOICE, KIND_OX) and len(self.book) < 2:
            raise QuizError("보기형 문항은 단어장에 단어가 2개 이상 있어야 합니다.")

        questions = build_questions(self.book, pool, count, direction, kind)
        session = QuizSession(quiz_id=uuid.uuid4().hex, questions=questions)
        self.quiz_sessions[session.quiz_id] = session
        return {
            "quiz_id": session.quiz_id,
            "requested": count,
            "total": len(questions),
            "direction_label": DIRECTION_LABELS[direction],
            "kind_label": KIND_LABELS[kind],
            "questions": [_question_payload(index, question) for index, question in enumerate(questions)],
        }

    def answer_quiz(self, quiz_id: str, index: int, user_answer: str) -> dict:
        session = self._get_quiz(quiz_id)
        if not 0 <= index < len(session.questions):
            raise QuizError("잘못된 문항 번호입니다.")
        if index in session.answered:
            raise QuizError("이미 답한 문항입니다.")

        question = session.questions[index]
        if question.kind == KIND_SHORT and not user_answer.strip():
            raise QuizError("답을 입력하세요.")

        correct = grade(question, user_answer)
        self._record_quiz(question, quiz_id, user_answer, correct)
        session.answered[index] = correct
        return {"correct": correct, "accepted": question.accepted}

    def finish_quiz(self, quiz_id: str) -> dict:
        session = self._get_quiz(quiz_id)
        del self.quiz_sessions[quiz_id]
        answered = len(session.answered)
        correct = sum(1 for is_correct in session.answered.values() if is_correct)
        return {
            "answered": answered,
            "correct": correct,
            "score": round(correct / answered * 100, 1) if answered else None,
        }

    def _get_quiz(self, quiz_id: str) -> QuizSession:
        session = self.quiz_sessions.get(quiz_id)
        if session is None:
            raise QuizError("진행 중인 시험이 없습니다. 처음 화면에서 다시 시작해 주세요.")
        return session

    def _record_quiz(self, question: Question, quiz_id: str, user_answer: str, correct: bool) -> None:
        """시험 답 한 건을 이력에 남긴다. 학습 완료 단어를 맞히면 마지막 학습일을 오늘로 갱신한다 (ADR-07)."""
        today = self.today()
        append_history(
            self.history_path,
            {
                "date": today.isoformat(),
                "event": EVENT_QUIZ,
                "session": quiz_id,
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

    # --- 단어장 (FR-01, FR-02) ---

    def book_summary(self) -> dict:
        return {
            "book_name": self.book_name,
            "total": len(self.book),
            "learned": count_learned(self.book),
            "words": [_word_payload(word) for word in self.book],
        }

    def import_book(self, path: Path, book_name: str) -> None:
        """단어장 CSV를 읽는다. 형식 오류면 예외를 그대로 올리고 기존 단어장은 바꾸지 않는다 (NFR-03)."""
        words = load_word_csv(path)
        apply_progress(words, self.progress)
        self.book = words
        self.book_name = book_name
        self.reset_study_session()

    def export_book(self, path: Path) -> None:
        save_word_csv(path, self.book)

    # --- 통계와 보고서 (FR-09, FR-10) ---

    def stats(self) -> dict:
        state = self.state()
        quiz_records = [record for record in read_history(self.history_path) if record["event"] == EVENT_QUIZ]
        quiz_correct = sum(1 for record in quiz_records if record["correct"])
        return {
            "week": state["week"],
            "target": state["target"],
            "learned_today": state["learned_today"],
            "learned_total": state["learned_total"],
            "total": state["total"],
            "achievement_rate": round(state["learned_total"] / state["total"] * 100, 1) if state["total"] else None,
            "quiz_count": len(quiz_records),
            "quiz_correct": quiz_correct,
            "quiz_rate": round(quiz_correct / len(quiz_records) * 100, 1) if quiz_records else None,
            "start_date": self.progress.start_date.isoformat(),
        }

    def make_report(self, start: date, end: date) -> Path:
        if start > end:
            raise ValueError("시작일이 종료일보다 늦습니다.")
        records = filter_period(read_history(self.history_path), start, end)
        meanings_by_word = {word.english: word.meaning_text for word in self.book}
        output = self.report_dir / f"스마트보카_보고서_{start:%y%m%d}-{end:%y%m%d}.pdf"
        build_report(output, start, end, records, meanings_by_word)
        return output

    # --- 저장 ---

    def _save_progress(self) -> None:
        sync_progress(self.progress, self.book)
        write_progress(self.progress_path, self.progress)


def _word_payload(word: Word) -> dict:
    return {
        "english": word.english,
        "meanings": word.meaning_text,
        "examples": word.examples,
        "learned_on": word.learned_on.isoformat() if word.learned_on else None,
    }


def _question_payload(index: int, question: Question) -> dict:
    return {
        "index": index,
        "prompt": question.prompt,
        "options": question.options,
    }
