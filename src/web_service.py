#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - 스마트보카 - 웹 화면이 쓰는 업무 로직 (오늘의 단어, 공부 완료, 일일·주간 시험, 캘린더, 결과, 현황, 보고서)
# 파일 위치: src/web_service.py

from __future__ import annotations

import calendar
import random
import uuid
from datetime import date, timedelta
from pathlib import Path

from daily import DAILY_SIZE, QUIZ_SIZE, next_weekly_date, todays_words, weekly_due_date, weekly_pool
from history_store import EVENT_QUIZ, EVENT_STUDY, append_history, filter_period, read_history
from progress_store import day_record, get_day, read_state, write_state
from quiz import QTYPE_LABELS, QUIZ_MODE_LABELS, QUIZ_MODE_MIXED, QUIZ_MODES, Question, QuizError, build_quiz, grade
from report import build_report
from word_store import REVIEW_STATUSES, STATUS_REVIEWED, Word, load_word_csv, update_review_status

KIND_DAILY = "daily"
KIND_WEEKLY = "weekly"
KIND_LABELS = {KIND_DAILY: "일일 시험", KIND_WEEKLY: "주간 시험"}
RECENT_RESULT_COUNT = 3


class ServiceError(ValueError):
    """화면에 그대로 보여 줄 수 있는 업무 오류."""


class VocaService:
    def __init__(
        self,
        book_path: Path,
        progress_path: Path,
        history_path: Path,
        report_dir: Path,
        rng: random.Random | None = None,
    ) -> None:
        self.book_path = book_path
        self.progress_path = progress_path
        self.history_path = history_path
        self.report_dir = report_dir
        self.rng = rng or random.Random()
        self._sessions: dict[str, dict] = {}

    # --- 단어장과 상태 읽기 ---

    def load_words(self) -> list[Word]:
        return load_word_csv(self.book_path)

    def _context(self) -> tuple[list[Word], list[Word], dict[str, Word], dict]:
        words = self.load_words()
        reviewed = [word for word in words if word.is_reviewed]
        by_key = {word.key: word for word in words}
        state = read_state(self.progress_path)
        return words, reviewed, by_key, state

    def _save(self, state: dict) -> None:
        write_state(self.progress_path, state)

    # --- 오늘의 단어 ---

    def today_view(self, today: date) -> dict:
        words, reviewed, by_key, state = self._context()
        todays = todays_words(state, reviewed, by_key, today, self.rng)
        self._save(state)
        record = get_day(state, today) or {"words": [], "study_done": False, "quiz_done": []}
        known = set(record.get("known", []))
        weekly_today = weekly_due_date(state, today)
        weekly_pending = weekly_today is not None and KIND_WEEKLY not in record["quiz_done"]
        message = ""
        if not reviewed:
            message = "검토 완료 단어가 없습니다. data/books/주요영단어2000.csv의 review_status 열을 '검토 완료'로 바꾼 뒤 다시 열어 주세요."
        elif not todays:
            message = "오늘 보여 줄 단어가 없습니다."
        return {
            "date": today.isoformat(),
            "words": [dict(word_payload(word), known=word.key in known) for word in todays],
            "known_count": sum(1 for word in todays if word.key in known),
            "count": len(todays),
            "target": DAILY_SIZE,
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
        todays = todays_words(state, reviewed, by_key, today, self.rng)
        if not todays:
            raise ServiceError("오늘 보여 줄 단어가 없어서 공부 완료를 기록할 수 없습니다.")
        record = day_record(state, today)
        if record["study_done"]:
            self._save(state)
            return
        record["study_done"] = True
        self._save(state)
        for word in todays:
            append_history(self.history_path, {"event": EVENT_STUDY, "date": today.isoformat(), "word": word.english})

    def set_known(self, today: date, english: str, known: bool) -> dict:
        """오늘의 단어 하나를 '외웠어요'로 표시하거나 해제한다. 오늘 목록에 없는 단어는 거절한다."""
        words, reviewed, by_key, state = self._context()
        todays = todays_words(state, reviewed, by_key, today, self.rng)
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
        return {"english": english, "known": known, "known_count": len(record["known"]), "count": len(keys)}

    # --- 시험 ---

    def start_quiz(self, kind: str, today: date, mode: str = QUIZ_MODE_MIXED) -> dict:
        """시험을 시작한다. mode는 랜덤(mixed) 또는 유형 하나(ko2en, en2ko, ox, blank).

        2026-11-26: 이미 본 시험도 다시 볼 수 있다. 다시 본 회차도 결과·캘린더에 한 회차로 남는다.
        """
        if kind not in KIND_LABELS:
            raise ServiceError("시험 종류가 올바르지 않습니다.")
        if mode not in QUIZ_MODES:
            raise ServiceError("시험 유형이 올바르지 않습니다.")
        words, reviewed, by_key, state = self._context()
        todays = todays_words(state, reviewed, by_key, today, self.rng)
        record = day_record(state, today)

        if kind == KIND_DAILY:
            if len(todays) < QUIZ_SIZE:
                raise ServiceError(f"오늘 단어가 {QUIZ_SIZE}개보다 적어서 일일 시험을 열 수 없습니다.")
            pool = todays
        else:
            if weekly_due_date(state, today) is None:
                raise ServiceError("오늘은 주간 시험 날이 아닙니다.")
            pool = weekly_pool(state, by_key, today)
            if len(pool) < QUIZ_SIZE:
                raise ServiceError(f"주간 시험 풀의 단어가 {QUIZ_SIZE}개보다 적어서 열 수 없습니다.")

        self._save(state)
        try:
            questions = build_quiz(pool, self.rng, QUIZ_SIZE, QUIZ_MODES[mode])
        except QuizError as error:
            raise ServiceError(str(error)) from error

        session_id = uuid.uuid4().hex
        self._sessions[session_id] = {
            "kind": kind,
            "mode": mode,
            "date": today,
            "questions": questions,
            # 틀린 단어 요약에 실제 뜻을 보여 주려고 보관한다 (한→영은 문제 자체가 뜻이고, OX는 다른 단어의 뜻을 보여 줄 수 있어서)
            "meanings": {question.word_key: by_key[question.word_key].meaning_text for question in questions},
            "index": 0,
            "wrong": [],
        }
        return {
            "session": session_id,
            "kind": kind,
            "kind_label": KIND_LABELS[kind],
            "mode": mode,
            "mode_label": QUIZ_MODE_LABELS[mode],
            "total": len(questions),
            "index": 0,
            "question": question_payload(questions[0], 0, len(questions)),
        }

    def answer_quiz(self, session_id: str, user_answer: str) -> dict:
        session = self._sessions.get(session_id)
        if session is None:
            raise ServiceError("진행 중인 시험을 찾을 수 없습니다. 시험을 다시 시작해 주세요.")
        questions: list[Question] = session["questions"]
        index = session["index"]
        if index >= len(questions):
            raise ServiceError("이미 끝난 시험입니다.")

        question = questions[index]
        correct = grade(question, user_answer)
        session["index"] = index + 1
        if not correct:
            session["wrong"].append(
                {"english": question.english, "meaning": session["meanings"][question.word_key], "user_answer": user_answer}
            )
        append_history(
            self.history_path,
            {
                "event": EVENT_QUIZ,
                "date": session["date"].isoformat(),
                "session": session_id,
                "kind": session["kind"],
                "type": question.qtype,
                "word": question.english,
                "prompt": question.prompt,
                "correct": correct,
                "user_answer": user_answer,
                "correct_answer": question.correct_answer,
            },
        )

        result = {"correct": correct, "correct_answer": question.correct_answer, "finished": False, "next": None}
        if session["index"] < len(questions):
            result["next"] = question_payload(questions[session["index"]], session["index"], len(questions))
            return result

        all_done = self._finish(session_id, session)
        result["finished"] = True
        result["summary"] = {
            "date": session["date"].isoformat(),
            # 이 시험으로 오늘 할 일을 다 끝냈으면 화면에서 축하 문구와 폭죽을 보여 준다
            "today_complete": all_done,
            "kind": session["kind"],
            "kind_label": KIND_LABELS[session["kind"]],
            "mode": session["mode"],
            "mode_label": QUIZ_MODE_LABELS[session["mode"]],
            "total": len(questions),
            "correct": len(questions) - len(session["wrong"]),
            "wrong": session["wrong"],
        }
        return result

    def _finish(self, session_id: str, session: dict) -> bool:
        """끝난 시험을 그날 기록에 남긴다. 이 시험으로 그날 할 일을 처음 다 끝냈으면 True (다시 본 시험은 False)."""
        state = read_state(self.progress_path)
        record = day_record(state, session["date"])
        was_done = day_all_done(state, record, session["date"])
        if session["kind"] not in record["quiz_done"]:
            record["quiz_done"].append(session["kind"])
        self._save(state)
        self._sessions.pop(session_id, None)
        return not was_done and day_all_done(state, record, session["date"])

    def _weekly_pool_size(self, state: dict, by_key: dict[str, Word], today: date) -> int:
        return len(weekly_pool(state, by_key, today))

    # --- 캘린더와 날짜 상세 ---

    def calendar_month(self, year: int, month: int) -> dict:
        state = read_state(self.progress_path)
        history = read_history(self.history_path)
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
        history = read_history(self.history_path)
        sessions = self._quiz_sessions_by_day(history).get(day.isoformat(), [])
        return {
            "date": day.isoformat(),
            "study_done": bool(record and record["study_done"]),
            "words": [dict(word_payload(word), known=word.key in known) for word in todays],
            "known_count": sum(1 for word in todays if word.key in known),
            "sessions": sessions,
        }

    # --- 결과, 현황, 검토, 보고서 ---

    def results(self) -> list[dict]:
        history = read_history(self.history_path)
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
        state = read_state(self.progress_path)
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
        update_review_status(self.book_path, english, status)

    def make_report(self, start: date, end: date) -> Path:
        if start > end:
            raise ServiceError("시작일이 종료일보다 늦습니다.")
        history = drop_abandoned(filter_period(read_history(self.history_path), start, end))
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
                for session in sessions.values()
                # 도중에 그만둔 시험(20문항을 다 풀지 않은 회차)은 결과·캘린더·보고서에서 뺀다
                if session["total"] >= QUIZ_SIZE
            ]
            for day, sessions in grouped.items()
        }


def drop_abandoned(history: list[dict]) -> list[dict]:
    """20문항을 다 풀지 않은 시험 회차의 답 기록을 뺀다. 공부 기록 등 다른 이벤트는 그대로 둔다."""
    answered: dict[str, int] = {}
    for record in history:
        if record.get("event") == EVENT_QUIZ:
            answered[record["session"]] = answered.get(record["session"], 0) + 1
    return [
        record
        for record in history
        if record.get("event") != EVENT_QUIZ or answered[record["session"]] >= QUIZ_SIZE
    ]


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
        "choices": ["O", "X"] if question.qtype == "ox" else [],
    }


def week_range(today: date) -> tuple[date, date]:
    """최근 7일(오늘 제외)의 시작일과 끝일. 보고서 기본 기간 계산용."""
    return today - timedelta(days=7), today - timedelta(days=1)
