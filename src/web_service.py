#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 웹 화면이 쓰는 업무 로직 (오늘의 단어, 공부 완료, 일일·주간 시험, 캘린더, 결과, 현황, 보고서)
# 2026-12-02 - 저장소를 파일에서 SQLite로 전환. 사용자 한 명 = (db, user_id). 진행 중인 시험은 quiz_sessions 테이블에 둔다
#              (VOCA-NFR-002, VOCA-FR-014, VOCA-FR-026, ADR-11 재검토)
# 파일 위치: src/web_service.py

from __future__ import annotations

import calendar
import random
from datetime import date, timedelta
from pathlib import Path

from daily import QUIZ_SIZE, choose_review_keys, next_weekly_date, todays_words, weekly_due_date, weekly_pool
from db import Database
from history_store import EVENT_QUIZ, filter_period, last_seen_days, read_history, record_known, record_study, wrong_counts
from progress_store import day_number_for, day_record, get_day, read_state, write_state
from quiz import (
    DIRECTION_LABELS, FORMAT_LABELS, OX_QTYPES, QTYPE_LABELS, QUIZ_MODE_LABELS, QUIZ_MODE_MIXED, QUIZ_MODES, Question,
    QuizError, build_quiz, custom_qtypes, grade, question_weight,
)
from quiz_store import StaleAnswerError, create_session, load_session, record_answer
from report import build_report
from settings_store import get_settings, review_count
from word_store import REVIEW_STATUSES, STATUS_REVIEWED, Word, list_words, update_review_status

KIND_DAILY = "daily"
KIND_WEEKLY = "weekly"
KIND_CUSTOM = "custom"
KIND_LABELS = {KIND_DAILY: "일일 시험", KIND_WEEKLY: "주간 시험", KIND_CUSTOM: "직접 설정 시험"}
CUSTOM_SIZE_RANGE = (5, 50)  # 직접 설정 시험 문제 수 (VOCA-FR-021)
RECENT_RESULT_COUNT = 3


class ServiceError(ValueError):
    """화면에 그대로 보여 줄 수 있는 업무 오류."""


class VocaService:
    """사용자 한 명의 학습 기능. 상태는 모두 DB에 있으므로 요청마다 새로 만들어 써도 된다."""

    def __init__(self, db: Database, user_id: int, report_dir: Path, rng: random.Random | None = None) -> None:
        self.db = db
        self.user_id = user_id
        self.report_dir = report_dir
        self.rng = rng or random.Random()

    # --- 단어장과 상태 읽기 ---

    def load_words(self) -> list[Word]:
        return list_words(self.db)

    def _state(self) -> dict:
        return read_state(self.db, self.user_id)

    def _history(self) -> list[dict]:
        return read_history(self.db, self.user_id)

    def _context(self) -> tuple[list[Word], list[Word], dict[str, Word], dict]:
        words = self.load_words()
        reviewed = [word for word in words if word.is_reviewed]
        by_key = {word.key: word for word in words}
        return words, reviewed, by_key, self._state()

    def _save(self, state: dict) -> None:
        write_state(self.db, self.user_id, state)

    def settings(self) -> dict:
        return get_settings(self.db, self.user_id)

    def _todays(self, state: dict, reviewed: list[Word], by_key: dict[str, Word], today: date) -> list[Word]:
        """오늘의 단어. 처음 정하는 날이면 설정의 하루 학습량만큼 새 단어를 고르고 복습 단어를 섞는다 (VOCA-FR-011·013)."""
        record = get_day(state, today)
        settings = self.settings()
        review_keys: list[str] = []
        if not (record and record["words"]):
            review_keys = choose_review_keys(
                state, today, review_count(settings), wrong_counts(self.db, self.user_id),
                {word.key for word in reviewed}, self.rng,
            )
        return todays_words(state, reviewed, by_key, today, self.rng, settings["daily_size"], review_keys)

    # --- 오늘의 단어 ---

    def today_view(self, today: date) -> dict:
        words, reviewed, by_key, state = self._context()
        todays = self._todays(state, reviewed, by_key, today)
        self._save(state)
        record = get_day(state, today) or {"words": [], "study_done": False, "quiz_done": []}
        known = set(record.get("known", []))
        review = set(record.get("review", []))
        weekly_today = weekly_due_date(state, today)
        weekly_pending = weekly_today is not None and KIND_WEEKLY not in record["quiz_done"]
        message = ""
        if not reviewed:
            message = "검토 완료 단어가 없습니다. 관리자가 단어장 관리에서 단어를 '검토 완료'로 바꾸면 나와요."
        elif not todays:
            message = "오늘 보여 줄 단어가 없습니다."
        return {
            "date": today.isoformat(),
            "day_number": day_number_for(state, today) if todays else None,
            "words": [dict(word_payload(word), known=word.key in known, review=word.key in review) for word in todays],
            "known_count": sum(1 for word in todays if word.key in known),
            "count": len(todays),
            "review_count": sum(1 for word in todays if word.key in review),
            "target": self.settings()["daily_size"],
            "study_done": bool(record["study_done"]),
            "daily_done": KIND_DAILY in record["quiz_done"],
            "daily_ready": len(todays) >= QUIZ_SIZE and KIND_DAILY not in record["quiz_done"],
            "weekly_pending": weekly_pending,
            "weekly_ready": weekly_pending and self._weekly_pool_size(state, by_key, today) >= QUIZ_SIZE,
            "all_done": day_all_done(state, record, today),
            "message": message,
        }

    def mark_study_done(self, today: date) -> None:
        words, reviewed, by_key, state = self._context()
        todays = self._todays(state, reviewed, by_key, today)
        if not todays:
            raise ServiceError("오늘 보여 줄 단어가 없어서 공부 완료를 기록할 수 없습니다.")
        record = day_record(state, today)
        if record["study_done"]:
            self._save(state)
            return
        record["study_done"] = True
        self._save(state)
        record_study(self.db, self.user_id, today, day_number_for(self._state(), today), [word.key for word in todays])

    def set_known(self, today: date, english: str, known: bool) -> dict:
        """오늘의 단어 하나를 '외웠어요'로 표시하거나 해제한다. 오늘 목록에 없는 단어는 거절한다."""
        words, reviewed, by_key, state = self._context()
        todays = self._todays(state, reviewed, by_key, today)
        keys = [word.key for word in todays]
        key = english.casefold()
        if key not in keys:
            raise ServiceError("오늘의 단어에 없는 단어입니다.")
        record = day_record(state, today)
        marked = set(record.get("known", []))
        if known:
            marked.add(key)
        else:
            marked.discard(key)
        # 화면 순서대로 저장해 파일을 읽기 쉽게 둔다
        record["known"] = [item for item in keys if item in marked]
        self._save(state)
        record_known(self.db, self.user_id, today, day_number_for(self._state(), today), key, known)
        return {"english": english, "known": known, "known_count": len(record["known"]), "count": len(keys)}

    # --- 시험 ---

    def word_weights(self, words: list[Word], today: date) -> dict[str, float]:
        """출제 가중치: 안 본 단어·오래된 단어·자주 틀린 단어일수록 크다 (VOCA-FR-022, quiz.question_weight)."""
        seen = last_seen_days(self.db, self.user_id)
        wrong = wrong_counts(self.db, self.user_id)
        return {word.key: question_weight(seen.get(word.key), wrong.get(word.key, 0), today) for word in words}

    def start_quiz(
        self,
        kind: str,
        today: date,
        mode: str = QUIZ_MODE_MIXED,
        size: int | None = None,
        direction: str | None = None,
        formats: list[str] | None = None,
    ) -> dict:
        """시험을 시작한다.

        - 일일·주간: 20문항, mode는 랜덤(mixed) 또는 유형 하나(ko2en, en2ko, ox, blank).
        - 직접 설정(custom): 검토 완료 단어 전체에서 size문항, direction(en2ko/ko2en/mixed)과 formats(short/choice/ox/blank 중
          하나 이상)로 유형을 정한다 (VOCA-FR-021, 023, 024). size가 없으면 설정의 시험 기본 문제 수.
        - 어느 시험이든 단어는 가중치 무작위로 뽑는다 (VOCA-FR-022).
        2026-11-26: 이미 본 시험도 다시 볼 수 있다. 다시 본 회차도 결과·캘린더에 한 회차로 남는다.
        """
        if kind not in KIND_LABELS:
            raise ServiceError("시험 종류가 올바르지 않습니다.")
        words, reviewed, by_key, state = self._context()
        todays = self._todays(state, reviewed, by_key, today)
        record = day_record(state, today)
        quiz_size = QUIZ_SIZE

        if kind == KIND_CUSTOM:
            low, high = CUSTOM_SIZE_RANGE
            quiz_size = self.settings()["quiz_size"] if size is None else size
            if not low <= quiz_size <= high:
                raise ServiceError(f"문제 수는 {low}~{high}개 사이로 골라 주세요.")
            try:
                qtypes = custom_qtypes(direction or "", list(formats or []))
            except QuizError as error:
                raise ServiceError(str(error)) from error
            pool = reviewed
            if len(pool) < quiz_size:
                raise ServiceError(f"검토 완료 단어가 {len(pool)}개라서 {quiz_size}문항을 낼 수 없습니다.")
            mode = f"{direction}:{'+'.join(item for item in FORMAT_LABELS if item in formats)}"
        elif mode not in QUIZ_MODES:
            raise ServiceError("시험 유형이 올바르지 않습니다.")
        else:
            qtypes = QUIZ_MODES[mode]

        if kind == KIND_DAILY:
            if len(todays) < QUIZ_SIZE:
                raise ServiceError(f"오늘 단어가 {QUIZ_SIZE}개보다 적어서 일일 시험을 열 수 없습니다.")
            pool = todays
        elif kind == KIND_WEEKLY:
            if weekly_due_date(state, today) is None:
                raise ServiceError("오늘은 주간 시험 날이 아닙니다.")
            pool = weekly_pool(state, by_key, today)
            if len(pool) < QUIZ_SIZE:
                raise ServiceError(f"주간 시험 풀의 단어가 {QUIZ_SIZE}개보다 적어서 열 수 없습니다.")

        self._save(state)
        try:
            questions = build_quiz(pool, self.rng, quiz_size, qtypes, self.word_weights(pool, today))
        except QuizError as error:
            raise ServiceError(str(error)) from error

        # 틀린 단어 요약에 실제 뜻을 보여 주려고 보관한다 (한→영은 문제 자체가 뜻이고, OX는 다른 단어의 뜻을 보여 줄 수 있어서)
        meanings = {question.word_key: by_key[question.word_key].meaning_text for question in questions}
        session_id = create_session(self.db, self.user_id, today, kind, mode, questions, meanings)
        return {
            "session": session_id,
            "kind": kind,
            "kind_label": KIND_LABELS[kind],
            "mode": mode,
            "mode_label": mode_label(mode),
            "total": len(questions),
            "index": 0,
            "question": question_payload(questions[0], 0, len(questions)),
        }

    def answer_quiz(self, session_id: str, user_answer: str) -> dict:
        session = load_session(self.db, self.user_id, session_id)
        if session is None:
            raise ServiceError("진행 중인 시험을 찾을 수 없습니다. 시험을 다시 시작해 주세요.")
        questions: list[Question] = session["questions"]
        index = session["index"]
        if index >= len(questions):
            raise ServiceError("이미 끝난 시험입니다.")

        question = questions[index]
        correct = grade(question, user_answer)
        if not correct:
            session["wrong"].append(
                {"english": question.english, "meaning": session["meanings"][question.word_key], "user_answer": user_answer}
            )
        # 마지막 문항이면 이 답으로 시험이 끝난다. 그 전의 '오늘 할 일 완료' 여부를 먼저 본다 (축하는 처음 끝냈을 때만)
        was_done = self._day_all_done(session["date"]) if index + 1 >= len(questions) else True
        try:
            record_answer(self.db, self.user_id, session, question, user_answer, correct)
        except StaleAnswerError as error:
            raise ServiceError(str(error)) from error

        result = {"correct": correct, "correct_answer": question.correct_answer, "finished": False, "next": None}
        if session["index"] < len(questions):
            result["next"] = question_payload(questions[session["index"]], session["index"], len(questions))
            return result

        all_done = not was_done and self._day_all_done(session["date"])
        result["finished"] = True
        result["summary"] = {
            "date": session["date"].isoformat(),
            # 이 시험으로 오늘 할 일을 다 끝냈으면 화면에서 축하 문구와 폭죽을 보여 준다
            "today_complete": all_done,
            "kind": session["kind"],
            "kind_label": KIND_LABELS[session["kind"]],
            "mode": session["mode"],
            "mode_label": mode_label(session["mode"]),
            "total": len(questions),
            "correct": len(questions) - len(session["wrong"]),
            "wrong": session["wrong"],
        }
        return result

    def _day_all_done(self, day: date) -> bool:
        """그날 할 일을 다 끝냈는지. 시험 완료는 quiz_sessions.finished_at으로 계산된다 (progress_store.read_state)."""
        state = self._state()
        return day_all_done(state, get_day(state, day) or {}, day)

    def _weekly_pool_size(self, state: dict, by_key: dict[str, Word], today: date) -> int:
        return len(weekly_pool(state, by_key, today))

    # --- 캘린더와 날짜 상세 ---

    def calendar_month(self, year: int, month: int) -> dict:
        state = self._state()
        history = self._history()
        quiz_by_day = self._quiz_sessions_by_day(history)
        weeks = []
        for week in calendar.Calendar(firstweekday=6).monthdatescalendar(year, month):
            row = []
            for day in week:
                record = get_day(state, day) or {"words": [], "study_done": False, "quiz_done": []}
                row.append(
                    {
                        "date": day.isoformat(),
                        "day": day.day,
                        "in_month": day.month == month,
                        "study_done": bool(record["study_done"]),
                        "quiz_kinds": [KIND_LABELS.get(kind, kind) for kind in record["quiz_done"]],
                        "wrong_count": sum(len(session["wrong"]) for session in quiz_by_day.get(day.isoformat(), [])),
                    }
                )
            weeks.append(row)
        return {"year": year, "month": month, "weeks": weeks}

    def day_detail(self, day: date) -> dict:
        words, reviewed, by_key, state = self._context()
        record = get_day(state, day)
        todays = [by_key[key] for key in record["words"] if key in by_key] if record else []
        known = set(record.get("known", [])) if record else set()
        review = set(record.get("review", [])) if record else set()
        history = self._history()
        sessions = self._quiz_sessions_by_day(history).get(day.isoformat(), [])
        return {
            "date": day.isoformat(),
            "study_done": bool(record and record["study_done"]),
            "day_number": record.get("day_number") if record else None,
            "words": [dict(word_payload(word), known=word.key in known, review=word.key in review) for word in todays],
            "known_count": sum(1 for word in todays if word.key in known),
            "sessions": sessions,
        }

    # --- 결과, 현황, 검토, 보고서 ---

    def results(self) -> list[dict]:
        history = self._history()
        sessions = []
        for day_sessions in self._quiz_sessions_by_day(history).values():
            sessions.extend(day_sessions)
        return sorted(sessions, key=lambda item: (item["date"], item["session"]), reverse=True)

    def stats(self, today: date) -> dict:
        words, reviewed, by_key, state = self._context()
        study_days = {
            key for key, record in state["days"].items() if record.get("study_done") or record.get("quiz_done")
        }
        record = get_day(state, today) or {"words": [], "study_done": False, "quiz_done": []}
        next_date = next_weekly_date(state, today)
        return {
            "study_days": len(study_days),
            "day_number": day_number_for(state, today) if get_day(state, today) else None,
            "today": {
                "study_done": bool(record["study_done"]),
                "daily_done": KIND_DAILY in record["quiz_done"],
                "word_count": len(record["words"]),
            },
            "next_weekly": None
            if next_date is None
            else {"date": next_date.isoformat(), "days_left": (next_date - today).days},
            "review": {"reviewed": len(reviewed), "total": len(words)},
            "recent_results": self.results()[:RECENT_RESULT_COUNT],
        }

    def learning_summary(self) -> dict:
        """관리 화면용 요약: 공부한 날 수, 마지막 공부일, 완료한 시험 수, 평균 점수(%)."""
        state = self._state()
        studied = sorted(key for key, record in state["days"].items() if record.get("study_done") or record.get("quiz_done"))
        sessions = self.results()
        average = round(sum(item["correct"] * 100 / item["total"] for item in sessions) / len(sessions)) if sessions else None
        return {
            "study_days": len(studied),
            "last_study": studied[-1] if studied else None,
            "quiz_count": len(sessions),
            "average_score": average,
        }

    def review_list(self) -> dict:
        words = self.load_words()
        groups = {status: [] for status in REVIEW_STATUSES}
        for word in words:
            groups[word.review_status].append(word_payload(word))
        return {"statuses": list(REVIEW_STATUSES), "groups": groups}

    def set_review_status(self, english: str, status: str) -> None:
        if status not in REVIEW_STATUSES:
            raise ServiceError("검토 상태 값이 올바르지 않습니다.")
        update_review_status(self.db, english, status)

    def make_report(self, start: date, end: date) -> Path:
        if start > end:
            raise ServiceError("시작일이 종료일보다 늦습니다.")
        history = filter_period(self._history(), start, end)  # 끝까지 푼 시험만 들어 있다
        meanings = {word.english: word.meaning_text for word in self.load_words()}
        output = self.report_dir / f"스마트보카_{start.isoformat()}_{end.isoformat()}.pdf"
        build_report(output, start, end, history, meanings)
        return output

    # --- 내부 도우미 ---

    @staticmethod
    def _quiz_sessions_by_day(history: list[dict]) -> dict[str, list[dict]]:
        grouped: dict[str, dict[str, dict]] = {}
        for record in history:
            if record.get("event") != EVENT_QUIZ:
                continue
            day_group = grouped.setdefault(record["date"], {})
            session = day_group.setdefault(
                record["session"],
                {
                    "session": record["session"],
                    "date": record["date"],
                    "kind": record["kind"],
                    "total": 0,
                    "correct": 0,
                    "wrong": [],
                    "items": [],
                },
            )
            session["total"] += 1
            session["items"].append(
                {
                    "english": record["word"],
                    "type": record["type"],
                    "type_label": QTYPE_LABELS.get(record["type"], record["type"]),
                    "correct": bool(record["correct"]),
                }
            )
            if record["correct"]:
                session["correct"] += 1
            else:
                session["wrong"].append(
                    {
                        "english": record["word"],
                        "type": record["type"],
                        "type_label": QTYPE_LABELS.get(record["type"], record["type"]),
                        "prompt": record.get("prompt", ""),
                        "user_answer": record.get("user_answer", ""),
                        "correct_answer": record.get("correct_answer", ""),
                    }
                )
        return {
            day: [
                {**session, "kind_label": KIND_LABELS.get(session["kind"], session["kind"])}
                # 도중에 그만둔 시험은 read_history가 이미 뺀다 (quiz_sessions.finished_at). 문제 수는 회차마다 다를 수 있다
                for session in sessions.values()
            ]
            for day, sessions in grouped.items()
        }


def mode_label(mode: str) -> str:
    """시험 형식 이름. 직접 설정 시험은 '방향 · 형식+형식' (예: 섞기 · 단답+4지선다)."""
    if mode in QUIZ_MODE_LABELS:
        return QUIZ_MODE_LABELS[mode]
    direction, _, formats = mode.partition(":")
    names = "+".join(FORMAT_LABELS.get(item, item) for item in formats.split("+") if item)
    return f"{DIRECTION_LABELS.get(direction, direction)} · {names}"


def type_accuracy(sessions: list[dict]) -> list[dict]:
    """시험 회차들의 문항을 유형별로 모아 정답 수와 정답률을 낸다 (FR-07)."""
    counts: dict[str, list[int]] = {qtype: [0, 0] for qtype in QTYPE_LABELS}
    for session in sessions:
        for item in session["items"]:
            bucket = counts.setdefault(item["type"], [0, 0])
            bucket[1] += 1
            if item["correct"]:
                bucket[0] += 1
    return [
        {
            "type": qtype,
            "label": QTYPE_LABELS.get(qtype, qtype),
            "correct": correct,
            "total": total,
            "rate": round(correct * 100 / total) if total else None,
        }
        for qtype, (correct, total) in counts.items()
    ]


def day_all_done(state: dict, record: dict, day: date) -> bool:
    """그날 할 일(단어 공부 완료, 일일 시험, 주간 시험 날이면 주간 시험)을 모두 끝냈는지. 홈의 '남은 할 일'과 같은 기준이다."""
    weekly_needed = weekly_due_date(state, day) is not None
    return (
        bool(record.get("study_done"))
        and KIND_DAILY in record.get("quiz_done", [])
        and (not weekly_needed or KIND_WEEKLY in record.get("quiz_done", []))
    )


def word_payload(word: Word) -> dict:
    return {
        "english": word.english,
        "meanings": word.meanings,
        "meaning_text": word.meaning_text,
        "pronunciation": word.pronunciation or "-",
        "example": word.example,
        "review_status": word.review_status,
        "position": word.position,
        "reviewed": word.review_status == STATUS_REVIEWED,
    }


def question_payload(question: Question, index: int, total: int) -> dict:
    return {
        "index": index,
        "number": index + 1,
        "total": total,
        "qtype": question.qtype,
        "type_label": QTYPE_LABELS[question.qtype],
        "prompt": question.prompt,
        "hint": question.hint,
        "choices": ["O", "X"] if question.qtype in OX_QTYPES else list(question.choices),
    }


def week_range(today: date) -> tuple[date, date]:
    """최근 7일(오늘 제외)의 시작일과 끝일. 보고서 기본 기간 계산용."""
    return today - timedelta(days=7), today - timedelta(days=1)
