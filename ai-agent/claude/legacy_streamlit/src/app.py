#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-10-21 - 스마트보카 - Streamlit 웹 화면 (오늘 학습, 퀴즈, 단어장, 통계)
# 파일 위치: src/app.py
# 실행 방법: 프로젝트 루트에서 `streamlit run src/app.py`

from datetime import date
from pathlib import Path

import streamlit as st

from dictionary_client import DictionaryError, fetch_dictionary_info
from study_rules import (
    count_learned,
    count_learned_on,
    find_review_due_words,
    get_daily_new_target,
    get_quiz_accuracy,
    get_quiz_pool,
    get_week_number,
    mark_learned,
    pick_new_words,
    pick_quiz_questions,
    record_quiz_result,
)
from word_store import MAX_EXAMPLES, add_word, load_data, remove_word, save_data

DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "smart_voca.json"


def get_data(today: date):
    """세션에 데이터가 없으면 파일에서 읽는다. 처음 실행이면 파일을 만든다."""
    if "data" not in st.session_state:
        data = load_data(DATA_PATH, today)
        save_data(DATA_PATH, data)
        st.session_state["data"] = data
    return st.session_state["data"]


def save_current():
    save_data(DATA_PATH, st.session_state["data"])


def render_study_tab(data, today: date):
    week = get_week_number(data.start_date, today)
    target = get_daily_new_target(week)
    learned_today = count_learned_on(data.words, today)

    st.subheader(f"{week}주차 · 하루 신규 목표 {target}개")
    st.progress(min(learned_today / target, 1.0), text=f"오늘 {learned_today} / {target}개")

    session = st.session_state.get("card_session")
    # 빈 목록이면 단어를 새로 추가했을 수 있으므로 매번 다시 고른다
    if session is None or session["day"] != today or not session["words"]:
        remaining = max(target - learned_today, 0)
        session = {
            "day": today,
            "words": pick_new_words(data.words, remaining),
            "index": 0,
            "flipped": False,
        }
        st.session_state["card_session"] = session

    if not session["words"]:
        st.info("오늘 학습할 새 단어가 없습니다. 목표를 채웠거나 남은 단어가 없습니다.")
        return
    if session["index"] >= len(session["words"]):
        st.success("오늘 카드 학습을 모두 마쳤습니다.")
        return

    word = session["words"][session["index"]]
    st.caption(f"카드 {session['index'] + 1} / {len(session['words'])}")
    st.markdown(f"## {word.english}")
    if word.audio_url:
        st.audio(word.audio_url)

    if not session["flipped"]:
        if st.button("뜻 보기", type="primary"):
            mark_learned(word, today)
            save_current()
            session["flipped"] = True
            st.rerun()
        return

    st.markdown(f"**뜻:** {', '.join(word.meanings)}")
    for example in word.examples:
        st.write(f"- {example}")
    if st.button("다음 카드", type="primary"):
        session["index"] += 1
        session["flipped"] = False
        st.rerun()


def render_quiz_tab(data, today: date):
    if not get_quiz_pool(data.words):
        st.info("학습 완료 단어가 없습니다. 오늘 학습 탭에서 카드를 먼저 넘겨 주세요.")
        return

    session = st.session_state.get("quiz_session")
    if session is None or session["day"] != today:
        session = {
            "day": today,
            "questions": pick_quiz_questions(data.words),
            "index": 0,
            "result": None,
        }
        st.session_state["quiz_session"] = session

    questions = session["questions"]
    if session["index"] >= len(questions):
        st.success("오늘 퀴즈를 모두 마쳤습니다.")
        return

    index = session["index"]
    word = questions[index]
    st.caption(f"문항 {index + 1} / {len(questions)}")
    st.markdown(f"## {word.english}")

    if session["result"] is None:
        with st.form(f"quiz_form_{index}"):
            answer = st.text_input("한국어 뜻을 입력하세요")
            submitted = st.form_submit_button("제출")
        if submitted:
            correct = record_quiz_result(data, word, answer, today)
            session["result"] = {"correct": correct}
            save_current()
            st.rerun()
        return

    if session["result"]["correct"]:
        st.success("정답입니다! 마지막 학습일이 오늘로 갱신되었습니다.")
    else:
        st.error(f"오답입니다. 정답: {', '.join(word.meanings)}")
    if st.button("다음 문항", type="primary"):
        session["index"] += 1
        session["result"] = None
        st.rerun()


def render_word_book_tab(data):
    flash_message = st.session_state.pop("flash_message", None)
    if flash_message:
        st.success(flash_message)

    st.subheader("단어 추가")
    english = st.text_input("영어 단어", key="new_english")

    if st.button("사전에서 발음·예문 가져오기"):
        if not english.strip():
            st.warning("영어 단어를 먼저 입력하세요.")
        else:
            try:
                info = fetch_dictionary_info(english)
                st.session_state["fetched"] = {"english": english.strip(), "info": info}
            except DictionaryError as error:
                st.error(str(error))

    fetched = st.session_state.get("fetched")
    fetched_info = None
    if fetched and fetched["english"] == english.strip():
        fetched_info = fetched["info"]
        if fetched_info is None:
            st.warning("사전에 없는 단어입니다. 예문과 발음은 직접 입력하거나 비워 두세요.")
        else:
            st.caption(f"가져온 예문 {len(fetched_info['examples'])}개, 발음 {'있음' if fetched_info['audio_url'] else '없음'}")

    meaning_text = st.text_input("한국어 뜻 (쉼표로 구분)", key="new_meaning")
    example_inputs = [
        st.text_input(f"예문 {number}", key=f"new_example_{number}")
        for number in range(1, MAX_EXAMPLES + 1)
    ]

    if st.button("단어 저장", type="primary"):
        typed_examples = [example for example in example_inputs if example.strip()]
        examples = typed_examples
        audio_url = ""
        if fetched_info:
            audio_url = fetched_info["audio_url"]
            if not examples:
                examples = fetched_info["examples"]
        try:
            add_word(
                data,
                english,
                meanings=meaning_text.split(","),
                examples=examples,
                audio_url=audio_url,
            )
            save_current()
            # 오늘 학습 탭은 이번 실행에서 이미 그려졌으므로 화면을 다시 그려 새 단어를 반영한다
            st.session_state["flash_message"] = f"'{english.strip()}' 단어를 저장했습니다."
            st.rerun()
        except ValueError as error:
            st.error(str(error))

    st.subheader("단어 목록")
    if not data.words:
        st.info("저장된 단어가 없습니다.")
        return

    st.dataframe(
        [
            {
                "영어": word.english,
                "뜻": ", ".join(word.meanings),
                "상태": "학습 완료" if word.is_learned else "미학습",
                "예문 수": len(word.examples),
            }
            for word in data.words
        ]
    )

    target_english = st.selectbox("삭제할 단어", [word.english for word in data.words])
    if st.button("삭제"):
        remove_word(data, target_english)
        save_current()
        st.rerun()


def render_stats_tab(data):
    learned = count_learned(data.words)
    total = data.target_total
    accuracy = get_quiz_accuracy(data)

    column_learned, column_rate, column_accuracy = st.columns(3)
    column_learned.metric("학습 완료", f"{learned} / {total}")
    column_rate.metric("목표 달성률", f"{learned / total * 100:.1f}%" if total else "-")
    column_accuracy.metric("퀴즈 정답률", f"{accuracy:.1f}%" if accuracy is not None else "-")

    st.progress(min(learned / total, 1.0) if total else 0.0)
    if total and learned >= total:
        st.success("목표 단어 수를 달성했습니다!")
    st.caption(f"전체 단어 {len(data.words)}개 · 퀴즈 {data.quiz_total}문항")


def main():
    st.set_page_config(page_title="스마트 보카", page_icon="📚")
    st.title("스마트 보카")

    today = date.today()
    data = get_data(today)

    due_words = find_review_due_words(data.words, today)
    if due_words:
        with st.expander(f"복습할 단어 {len(due_words)}개 (마지막 학습 후 7일 경과)"):
            st.write(", ".join(word.english for word in due_words))

    tab_study, tab_quiz, tab_book, tab_stats = st.tabs(["오늘 학습", "퀴즈", "단어장", "통계"])
    with tab_study:
        render_study_tab(data, today)
    with tab_quiz:
        render_quiz_tab(data, today)
    with tab_book:
        render_word_book_tab(data)
    with tab_stats:
        render_stats_tab(data)


if __name__ == "__main__":
    main()
