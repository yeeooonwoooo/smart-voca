#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 기간별 학습 이력을 PDF 보고서로 만든다 (맑은 고딕, FR-09·NFR-04)
# 파일 위치: src/report.py

from __future__ import annotations

from collections import Counter, OrderedDict
from datetime import date
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from history_store import EVENT_QUIZ, EVENT_STUDY
from quiz import DIRECTION_LABELS, KIND_LABELS

FONT_PATH = Path("C:/Windows/Fonts/malgun.ttf")
FONT_BOLD_PATH = Path("C:/Windows/Fonts/malgunbd.ttf")
FONT_NAME = "MalgunGothic"
FONT_NAME_BOLD = "MalgunGothicBold"


class ReportError(RuntimeError):
    """보고서 생성 실패 (예: 글꼴 파일 없음)."""


def build_report(
    output_path: Path | str,
    start: date,
    end: date,
    records: list[dict],
    meanings_by_word: dict[str, str],
) -> None:
    """기간 안의 이력(records)으로 PDF를 만든다. records는 이미 기간으로 거른 목록이어야 한다."""
    _register_fonts()
    styles = _make_styles()

    study_records = [record for record in records if record["event"] == EVENT_STUDY]
    quiz_records = [record for record in records if record["event"] == EVENT_QUIZ]

    story = [
        Paragraph("스마트 보카 학습 보고서", styles["title"]),
        Paragraph(f"기간: {start.isoformat()} ~ {end.isoformat()}", styles["body"]),
        Spacer(1, 6 * mm),
        Paragraph("1. 요약", styles["heading"]),
        _summary_table(study_records, quiz_records),
        Spacer(1, 6 * mm),
        Paragraph("2. 유형별 정답률", styles["heading"]),
        _breakdown_table(quiz_records),
        Spacer(1, 6 * mm),
        Paragraph("3. 시험 회차", styles["heading"]),
        _session_table(quiz_records),
        Spacer(1, 6 * mm),
        Paragraph("4. 틀린 단어", styles["heading"]),
        _wrong_word_table(quiz_records, meanings_by_word),
    ]

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    document = SimpleDocTemplate(
        str(output),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title="스마트 보카 학습 보고서",
    )
    document.build(story)


def _register_fonts() -> None:
    if not FONT_PATH.exists():
        raise ReportError(f"맑은 고딕 글꼴을 찾을 수 없습니다: {FONT_PATH}")
    if FONT_NAME not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT_NAME, str(FONT_PATH)))
    if FONT_BOLD_PATH.exists() and FONT_NAME_BOLD not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT_NAME_BOLD, str(FONT_BOLD_PATH)))


def _make_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()["Normal"]
    bold_font = FONT_NAME_BOLD if FONT_NAME_BOLD in pdfmetrics.getRegisteredFontNames() else FONT_NAME
    return {
        "title": ParagraphStyle("title", parent=base, fontName=bold_font, fontSize=18, leading=24),
        "heading": ParagraphStyle("heading", parent=base, fontName=bold_font, fontSize=12, leading=18, spaceAfter=2 * mm),
        "body": ParagraphStyle("body", parent=base, fontName=FONT_NAME, fontSize=10, leading=14),
    }


def _table(rows: list[list[str]], col_widths: list[float] | None = None) -> Table:
    table = Table(rows, colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT_NAME),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEF7")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#9AA7B8")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    return table


def _summary_table(study_records: list[dict], quiz_records: list[dict]) -> Table:
    correct = sum(1 for record in quiz_records if record["correct"])
    total = len(quiz_records)
    rate = f"{correct / total * 100:.1f}%" if total else "-"
    sessions = _group_sessions(quiz_records)
    session_scores = [session["correct"] / session["total"] * 100 for session in sessions]
    average = f"{sum(session_scores) / len(session_scores):.1f}%" if session_scores else "-"
    rows = [
        ["항목", "값"],
        ["암기 카드 수 (넘겨 본 단어)", f"{len(study_records)}개"],
        ["시험 횟수", f"{len(sessions)}회"],
        ["시험 문항 수 / 정답 수", f"{total}문항 / {correct}문항"],
        ["전체 정답률", rate],
        ["평균 시험 점수 (회차별)", average],
    ]
    return _table(rows, [90 * mm, 70 * mm])


def _breakdown_table(quiz_records: list[dict]) -> Table:
    rows = [["방향", "유형", "문항 수", "정답 수", "정답률"]]
    groups: OrderedDict[tuple[str, str], list[int]] = OrderedDict()
    for record in sorted(quiz_records, key=lambda item: (item["direction"], item["type"])):
        counts = groups.setdefault((record["direction"], record["type"]), [0, 0])
        counts[0] += 1
        counts[1] += 1 if record["correct"] else 0
    for (direction, kind), (total, correct) in groups.items():
        rows.append(
            [
                DIRECTION_LABELS.get(direction, direction),
                KIND_LABELS.get(kind, kind),
                str(total),
                str(correct),
                f"{correct / total * 100:.1f}%",
            ]
        )
    if len(rows) == 1:
        rows.append(["시험 기록이 없습니다.", "", "", "", ""])
    return _table(rows, [62 * mm, 30 * mm, 22 * mm, 22 * mm, 26 * mm])


def _group_sessions(quiz_records: list[dict]) -> list[dict]:
    """시험 회차(session id)별로 문항 수와 정답 수를 모은다. 처음 나온 순서를 유지한다."""
    sessions: OrderedDict[str, dict] = OrderedDict()
    for record in quiz_records:
        session = sessions.setdefault(
            record["session"],
            {"date": record["date"], "direction": record["direction"], "type": record["type"], "total": 0, "correct": 0},
        )
        session["total"] += 1
        session["correct"] += 1 if record["correct"] else 0
    return list(sessions.values())


def _session_table(quiz_records: list[dict]) -> Table:
    rows = [["날짜", "방향 / 유형", "문항 수", "점수"]]
    for session in _group_sessions(quiz_records):
        rows.append(
            [
                session["date"],
                f"{DIRECTION_LABELS.get(session['direction'], session['direction'])} / {KIND_LABELS.get(session['type'], session['type'])}",
                str(session["total"]),
                f"{session['correct'] / session['total'] * 100:.1f}% ({session['correct']}/{session['total']})",
            ]
        )
    if len(rows) == 1:
        rows.append(["시험 기록이 없습니다.", "", "", ""])
    return _table(rows, [28 * mm, 90 * mm, 22 * mm, 40 * mm])


def _wrong_word_table(quiz_records: list[dict], meanings_by_word: dict[str, str]) -> Table:
    wrong_counts = Counter(record["word"] for record in quiz_records if not record["correct"])
    rows = [["영어", "뜻", "틀린 횟수"]]
    for english, count in wrong_counts.most_common():
        rows.append([english, meanings_by_word.get(english, ""), str(count)])
    if len(rows) == 1:
        rows.append(["틀린 단어가 없습니다.", "", ""])
    return _table(rows, [45 * mm, 95 * mm, 25 * mm])
