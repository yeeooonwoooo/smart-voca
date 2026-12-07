#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-28 - 스마트보카 - 기간별 학습 이력을 PDF 보고서로 만든다 (맑은 고딕, FR-11·NFR-04)
# 2026-12-02 - 맑은 고딕이 없는 환경(학교 서버 Linux)에서는 reportlab 내장 한글 CID 글꼴로 만든다 (작업계획 D-3)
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
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from history_store import EVENT_QUIZ, EVENT_STUDY
from quiz import QTYPE_SHORT_LABELS

SESSION_KIND_LABELS = {"daily": "일일 시험", "weekly": "주간 시험", "wrong": "오답 시험", "starred": "별표 시험"}

FONT_PATH = Path("C:/Windows/Fonts/malgun.ttf")
FONT_BOLD_PATH = Path("C:/Windows/Fonts/malgunbd.ttf")
FONT_NAME = "MalgunGothic"
FONT_NAME_BOLD = "MalgunGothicBold"
# 글꼴 파일이 필요 없는 reportlab 내장 한글 글꼴. PDF 뷰어가 가진 한글 글꼴로 그린다 (파일을 넣지 않으므로 라이선스 문제 없음)
CID_FONT_NAME = "HYGothic-Medium"
_table_font = FONT_NAME  # 표에 쓸 글꼴. _register_fonts가 실제로 쓸 글꼴로 바꾼다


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
    body_font, bold_font = _register_fonts()
    styles = _make_styles(body_font, bold_font)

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


def _register_fonts() -> tuple[str, str]:
    """쓸 글꼴 이름 (본문, 굵게)을 돌려준다. 맑은 고딕(Windows)이 있으면 넣어서 쓰고, 없으면 내장 한글 CID 글꼴."""
    global _table_font
    registered = pdfmetrics.getRegisteredFontNames()
    if FONT_PATH.exists():
        if FONT_NAME not in registered:
            pdfmetrics.registerFont(TTFont(FONT_NAME, str(FONT_PATH)))
        if FONT_BOLD_PATH.exists() and FONT_NAME_BOLD not in registered:
            pdfmetrics.registerFont(TTFont(FONT_NAME_BOLD, str(FONT_BOLD_PATH)))
        bold = FONT_NAME_BOLD if FONT_NAME_BOLD in pdfmetrics.getRegisteredFontNames() else FONT_NAME
        _table_font = FONT_NAME
        return FONT_NAME, bold
    try:
        if CID_FONT_NAME not in registered:
            pdfmetrics.registerFont(UnicodeCIDFont(CID_FONT_NAME))
    except Exception as error:  # reportlab 설치가 깨진 경우 등
        raise ReportError(f"보고서 글꼴을 준비하지 못했습니다: {error}") from error
    _table_font = CID_FONT_NAME
    return CID_FONT_NAME, CID_FONT_NAME


def _make_styles(body_font: str = FONT_NAME, bold_font: str = FONT_NAME_BOLD) -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()["Normal"]
    return {
        "title": ParagraphStyle("title", parent=base, fontName=bold_font, fontSize=18, leading=24),
        "heading": ParagraphStyle("heading", parent=base, fontName=bold_font, fontSize=12, leading=18, spaceAfter=2 * mm),
        "body": ParagraphStyle("body", parent=base, fontName=body_font, fontSize=10, leading=14),
    }


def _table(rows: list[list[str]], col_widths: list[float] | None = None) -> Table:
    table = Table(rows, colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), _table_font),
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
        ["공부 완료 단어 수", f"{len(study_records)}개"],
        ["시험 횟수", f"{len(sessions)}회"],
        ["시험 문항 수 / 정답 수", f"{total}문항 / {correct}문항"],
        ["전체 정답률", rate],
        ["평균 시험 점수 (회차별)", average],
    ]
    return _table(rows, [90 * mm, 70 * mm])


def _breakdown_table(quiz_records: list[dict]) -> Table:
    rows = [["문항 유형", "문항 수", "정답 수", "정답률"]]
    groups: OrderedDict[str, list[int]] = OrderedDict()
    for record in sorted(quiz_records, key=lambda item: item["type"]):
        counts = groups.setdefault(record["type"], [0, 0])
        counts[0] += 1
        counts[1] += 1 if record["correct"] else 0
    for qtype, (total, correct) in groups.items():
        rows.append(
            [
                QTYPE_SHORT_LABELS.get(qtype, qtype),
                str(total),
                str(correct),
                f"{correct / total * 100:.1f}%",
            ]
        )
    if len(rows) == 1:
        rows.append(["시험 기록이 없습니다.", "", "", ""])
    return _table(rows, [62 * mm, 30 * mm, 30 * mm, 36 * mm])


def _group_sessions(quiz_records: list[dict]) -> list[dict]:
    """시험 회차(session id)별로 문항 수와 정답 수를 모은다. 처음 나온 순서를 유지한다."""
    sessions: OrderedDict[str, dict] = OrderedDict()
    for record in quiz_records:
        session = sessions.setdefault(
            record["session"],
            {"date": record["date"], "kind": record.get("kind", "daily"), "total": 0, "correct": 0},
        )
        session["total"] += 1
        session["correct"] += 1 if record["correct"] else 0
    return list(sessions.values())


def _session_table(quiz_records: list[dict]) -> Table:
    rows = [["날짜", "시험 종류", "문항 수", "점수"]]
    for session in _group_sessions(quiz_records):
        rows.append(
            [
                session["date"],
                SESSION_KIND_LABELS.get(session["kind"], session["kind"]),
                str(session["total"]),
                f"{session['correct'] / session['total'] * 100:.1f}% ({session['correct']}/{session['total']})",
            ]
        )
    if len(rows) == 1:
        rows.append(["시험 기록이 없습니다.", "", "", ""])
    return _table(rows, [28 * mm, 60 * mm, 30 * mm, 60 * mm])


def _wrong_word_table(quiz_records: list[dict], meanings_by_word: dict[str, str]) -> Table:
    wrong_counts = Counter(record["word"] for record in quiz_records if not record["correct"])
    rows = [["영어", "뜻", "틀린 횟수"]]
    for english, count in wrong_counts.most_common():
        rows.append([english, meanings_by_word.get(english, ""), str(count)])
    if len(rows) == 1:
        rows.append(["틀린 단어가 없습니다.", "", ""])
    return _table(rows, [45 * mm, 95 * mm, 25 * mm])
