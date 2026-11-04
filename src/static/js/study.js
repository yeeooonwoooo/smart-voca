// 2026-11-04 - 스마트보카 - 오늘 학습 화면 (무작위 카드, 뜻 보기 시 학습 완료 기록, 끝나면 오늘 외운 단어 목록) (FR-03)
// 파일 위치: src/static/js/study.js

const studyElements = {
  header: document.getElementById("study-header"),
  progress: document.getElementById("study-progress"),
  caption: document.getElementById("study-caption"),
  word: document.getElementById("study-word"),
  meaning: document.getElementById("study-meaning"),
  meaningText: document.getElementById("study-meaning-text"),
  examples: document.getElementById("study-examples"),
  message: document.getElementById("study-message"),
  action: document.getElementById("study-action"),
  wordTable: document.getElementById("study-words"),
};

// 화면 상단(주차, 목표, 진도)과 카드 상태를 함께 다시 그린다
async function loadStudyScreen() {
  const [state, card] = await Promise.all([api("/api/state"), api("/api/study/card")]);
  studyElements.header.textContent = `${state.week}주차 · 하루 신규 목표 ${state.target}개`;
  studyElements.progress.max = state.target;
  studyElements.progress.value = Math.min(state.learned_today, state.target);
  studyElements.progress.title = `오늘 ${state.learned_today} / ${state.target}개`;
  renderCard(card);
}

let currentCard = null;

function renderCard(card) {
  currentCard = card;
  const isCard = card.status === "card";
  studyElements.word.hidden = !isCard;
  studyElements.meaning.hidden = true;
  studyElements.message.hidden = isCard;
  studyElements.caption.textContent = isCard ? card.caption : "";

  if (isCard) {
    studyElements.word.textContent = card.english;
    studyElements.message.textContent = "";
    if (card.flipped) {
      studyElements.meaning.hidden = false;
      studyElements.meaningText.textContent = `뜻: ${card.meaning}`;
      studyElements.examples.replaceChildren(...card.examples.map((example) => makeElement("li", example)));
      studyElements.action.textContent = "다음 카드";
    } else {
      studyElements.action.textContent = "뜻 보기";
    }
    studyElements.action.disabled = false;
  } else {
    studyElements.message.textContent = card.message;
    studyElements.action.textContent = "다음 카드";
    studyElements.action.disabled = true;
  }
  renderTodayWords(card.today_words || []);
}

// 카드 학습이 끝난 뒤 오늘 외운 단어 전체를 한 표에 보여 준다 (기록에는 영향 없음)
function renderTodayWords(words) {
  const body = studyElements.wordTable.querySelector("tbody");
  body.replaceChildren(
    ...words.map((word) => {
      const row = document.createElement("tr");
      row.append(
        makeElement("td", word.english),
        makeElement("td", word.meanings),
        makeElement("td", word.examples.join(" / "))
      );
      return row;
    })
  );
  studyElements.wordTable.hidden = words.length === 0;
}

studyElements.action.addEventListener("click", async () => {
  studyElements.action.disabled = true;
  try {
    // 뜻을 아직 안 봤으면 뒤집기, 이미 봤으면 다음 카드로 넘어간다
    const url = currentCard.flipped ? "/api/study/next" : "/api/study/flip";
    await api(url, { method: "POST" });
    await loadStudyScreen();
    await refreshBanner();
  } catch (error) {
    studyElements.message.hidden = false;
    studyElements.message.textContent = error.message;
    studyElements.action.disabled = false;
  }
});

loadStudyScreen().catch((error) => {
  studyElements.message.hidden = false;
  studyElements.message.textContent = error.message;
});
