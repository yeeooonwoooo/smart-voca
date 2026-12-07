// 2026-11-13 - 스마트보카 - 일일·주간 시험 화면 (집중 모드, 문항 표시, 답 제출, 정답·오답 반응, 결과 요약)
// 2026-11-26 - 정답이면 폭죽, 시험으로 오늘 할 일을 다 끝내면 축하 문구
// 2026-11-26 - 시작 전에 유형 고르기(랜덤 + 4가지), 결과 화면에서 다시 보기
// 2026-12-02 - 시작 화면에서 문제 수(10·20·30) 고르기 (VOCA-FR-021)
// 2026-12-07 - 오답·별표 시험: 단어 수(QUIZ_DEFAULTS.max)보다 많은 문제 수는 막고, 10개보다 적으면 '전체 N문항' 하나만 둔다
// 파일 위치: src/static/js/quiz.js

const quizTitle = document.getElementById("quiz-title");
const quizBody = document.getElementById("quiz-body");
const quizProgress = document.getElementById("quiz-progress");
const quizCount = document.getElementById("quiz-count");
const quizPanel = document.getElementById("quiz-panel");
const quizQuit = document.getElementById("quiz-quit");
const OX_LABELS = { O: "맞아요", X: "틀려요" };
let quizSession = null;
let currentQuestion = null;
let goNext = null; // 답한 뒤 Enter로 다음 문항에 넘어가기 위한 동작
let pickingMode = false; // 유형 고르기 화면이 떠 있는지 (숫자 키 1~5로 고르기)
const QUIZ_SIZES = [10, 20, 30]; // 서버(web_service.QUIZ_SIZES)와 같다
// 처음 고른 상태는 내 설정의 기본값 (VOCA-FR-062). 다시 볼 때는 직전에 고른 값
let lastMode = (typeof QUIZ_DEFAULTS !== "undefined" && QUIZ_DEFAULTS.mode) || "mixed";
let quizSize = typeof QUIZ_DEFAULTS !== "undefined" && QUIZ_SIZES.includes(QUIZ_DEFAULTS.size) ? QUIZ_DEFAULTS.size : 20;
// 오답·별표 시험은 낼 수 있는 단어 수가 정해져 있다 (일일·주간 시험은 null)
const POOL_MAX = typeof QUIZ_DEFAULTS !== "undefined" && Number.isInteger(QUIZ_DEFAULTS.max) ? QUIZ_DEFAULTS.max : null;
function sizeChoices() {
  if (POOL_MAX === null) return QUIZ_SIZES.map((size) => ({ size, label: `${size}문항` }));
  const fit = QUIZ_SIZES.filter((size) => size <= POOL_MAX).map((size) => ({ size, label: `${size}문항` }));
  if (!fit.length || (POOL_MAX < 30 && !QUIZ_SIZES.includes(POOL_MAX))) fit.push({ size: POOL_MAX, label: `전체 ${POOL_MAX}문항` });
  return fit;
}
// 서버는 오답·별표 시험의 문제 수를 10·20·30 중 하나로 받고, 단어가 적으면 있는 만큼만 낸다
function requestSize(size) {
  return QUIZ_SIZES.includes(size) ? size : QUIZ_SIZES.find((item) => item >= size) || QUIZ_SIZES[0];
}

// 시험 시작 전에 고르는 5가지 형식. mode 값은 서버(quiz.py의 QUIZ_MODES)와 같다.
const QUIZ_MODES = [
  { mode: "mixed", name: "랜덤", desc: "4가지 유형을 골고루 섞어서", tag: "추천" },
  { mode: "ko2en", name: "한→영", desc: "뜻을 보고 영어 단어 쓰기" },
  { mode: "en2ko", name: "영→한", desc: "영어 단어를 보고 뜻 쓰기" },
  { mode: "ox", name: "OX", desc: "단어와 뜻의 짝이 맞는지 고르기" },
  { mode: "blank", name: "빈칸", desc: "예문의 빈칸에 들어갈 단어 쓰기" },
];

// 유형마다 무엇을 하면 되는지 한 줄로 알려 준다
const TYPE_GUIDE = {
  ko2en: "뜻에 맞는 영어 단어를 쓰세요.",
  en2ko: "영어 단어의 뜻을 쓰세요.",
  ox: "",
  blank: "빈칸에 들어갈 단어를 쓰세요.",
};

function setProgress(done, total) {
  const percent = total ? Math.round((done / total) * 100) : 0;
  quizProgress.firstElementChild.style.width = `${percent}%`;
  quizProgress.setAttribute("aria-valuemax", String(total));
  quizProgress.setAttribute("aria-valuenow", String(done));
  quizCount.textContent = `${done} / ${total}`;
}

// 문항 한 개를 화면에 그린다. OX는 O/X 버튼, 나머지는 입력칸을 쓴다.
function renderQuestion(question) {
  currentQuestion = question;
  goNext = null;
  quizPanel.classList.remove("is-right", "is-wrong");
  setProgress(question.number - 1, question.total);
  quizTitle.replaceChildren(makeElement("span", question.type_label, "qtype"));
  quizBody.replaceChildren();

  // 영어가 보이는 문항은 사전 느낌의 세리프체, 빈칸 문항은 예문 서체로 보여 준다
  const promptClass = {
    en2ko: "question en-text",
    ox: "question en-text",
    blank: "question sentence",
  }[question.qtype] || "question";
  const prompt = makeElement("div", question.prompt, promptClass);
  if (question.qtype !== "ko2en") prompt.lang = "en";
  quizBody.append(prompt);

  if (question.hint) {
    // OX는 판단할 뜻을, 빈칸은 단어 뜻을 보여 준다. OX의 뜻은 힌트가 아니라 문제의 일부라서 문구를 나눈다.
    const hintLabel = question.qtype === "ox" ? "이 뜻이 맞나요?" : "힌트:";
    const hint = makeElement("div", `${hintLabel} `, "hint");
    hint.append(makeElement("b", question.hint));
    quizBody.append(hint);
  } else if (TYPE_GUIDE[question.qtype]) {
    quizBody.append(makeElement("div", TYPE_GUIDE[question.qtype], "hint"));
  }

  const actions = makeElement("div", "", "actions-area");
  if (question.qtype === "ox") {
    const row = makeElement("div", "", "choice-row");
    for (const choice of question.choices) {
      const button = makeElement("button", choice, "answer");
      button.type = "button";
      button.dataset.choice = choice;
      button.append(makeElement("small", OX_LABELS[choice] || ""));
      button.addEventListener("click", () => {
        button.classList.add("picked");
        submitAnswer(choice);
      });
      row.append(button);
    }
    actions.append(row, makeElement("p", "키보드 O, X 키로도 고를 수 있어요", "key key-ox"));
  } else {
    const row = makeElement("div", "", "answer-row");
    const input = document.createElement("input");
    input.type = "text";
    input.className = "answer";
    input.id = "answer-input";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.setAttribute("aria-label", "답");
    const button = makeElement("button", "답하기", "primary");
    button.type = "button";
    button.addEventListener("click", () => submitAnswer(input.value));
    row.append(input, button);
    actions.append(row);
    setTimeout(() => input.focus(), 0);
  }

  const feedback = makeElement("div", "", "feedback");
  feedback.id = "feedback";
  quizBody.append(actions, feedback);
}

// 답을 서버에 보내고 정답 여부를 보여 준다. 다음 문항 버튼이나 결과로 넘어간다.
async function submitAnswer(answer) {
  if (!quizSession || !currentQuestion || goNext) return;
  const controls = quizBody.querySelectorAll("button, input");
  controls.forEach((control) => (control.disabled = true));
  try {
    const result = await api((init) => fetch("/api/quiz/answer", init), {
      method: "POST",
      body: { session: quizSession, answer },
    });
    setProgress(currentQuestion.number, currentQuestion.total);
    const feedback = document.getElementById("feedback");
    feedback.className = `feedback ${result.correct ? "ok" : "ng"}`;
    quizPanel.classList.add(result.correct ? "is-right" : "is-wrong");
    if (result.correct) {
      feedback.textContent = "정답이에요!";
      burstConfettiFrom(quizPanel);
    } else {
      feedback.textContent = "아쉬워요. 정답은";
      feedback.append(makeElement("span", result.correct_answer, "answer-shown"));
    }

    goNext = () => {
      if (result.finished) {
        renderSummary(result.summary);
      } else {
        renderQuestion(result.next);
      }
    };
    const next = makeElement("button", result.finished ? "결과 보기" : "다음 문항", "primary big");
    next.type = "button";
    next.addEventListener("click", () => goNext && goNext());
    const row = makeElement("div", "", "next-row");
    row.append(next, makeElement("span", "Enter 키로도 넘어갑니다", "key"));
    feedback.after(row);
    next.focus();
  } catch (error) {
    controls.forEach((control) => (control.disabled = false));
    showError(error.message);
  }
}

// 유형 고르기 화면. 문제 수를 고른 뒤 형식 하나를 누르면 시작한다. 다시 볼 때는 직전에 고른 값이 표시돼 있다.
function renderModePicker() {
  goNext = null;
  currentQuestion = null;
  pickingMode = true;
  quizPanel.classList.remove("is-right", "is-wrong");
  quizProgress.hidden = true;
  quizCount.hidden = true;
  quizQuit.textContent = "홈으로";
  quizTitle.textContent = "어떤 형식으로 볼까요?";
  quizBody.replaceChildren(makeElement("p", "문제 수를 고르고, 보고 싶은 형식을 눌러 주세요.", "hint"));

  // 문제 수 (VOCA-FR-021)
  const sizeRow = makeElement("div", "", "size-row");
  sizeRow.setAttribute("role", "radiogroup");
  sizeRow.setAttribute("aria-label", "문제 수");
  const choices = sizeChoices();
  if (!choices.some((item) => item.size === quizSize)) quizSize = choices[choices.length - 1].size;
  for (const { size, label } of choices) {
    const button = makeElement("button", label, "size-pick");
    button.type = "button";
    button.setAttribute("role", "radio");
    button.setAttribute("aria-checked", String(size === quizSize));
    button.addEventListener("click", () => {
      quizSize = size;
      sizeRow.querySelectorAll(".size-pick").forEach((item) => item.setAttribute("aria-checked", String(item === button)));
    });
    sizeRow.append(button);
  }
  quizBody.append(sizeRow);

  const grid = makeElement("div", "", "mode-picks");
  QUIZ_MODES.forEach((item, index) => {
    const button = makeElement("button", "", "mode-pick");
    button.type = "button";
    button.dataset.mode = item.mode;
    if (item.mode === lastMode) button.classList.add("last");
    const name = makeElement("b", item.name);
    if (item.tag) name.append(makeElement("span", item.tag, "tag blue"));
    button.append(makeElement("span", String(index + 1), "mode-pick-key"), name, makeElement("small", item.desc));
    button.addEventListener("click", () => startQuiz(item.mode));
    grid.append(button);
  });
  quizBody.append(grid, makeElement("p", "키보드 숫자 1~5로도 고를 수 있어요", "key"));
  const focusTarget = grid.querySelector(".mode-pick.last") || grid.firstElementChild;
  setTimeout(() => focusTarget.focus(), 0);
}

// 입력칸에서 Enter를 누르면 답을 내고, 답한 뒤에 누르면 다음 문항으로 넘어간다. OX 문항은 O/X 키로도 답한다.
document.addEventListener("keydown", (event) => {
  if (event.isComposing) return;
  if (pickingMode && /^[1-5]$/.test(event.key)) {
    startQuiz(QUIZ_MODES[Number(event.key) - 1].mode);
    return;
  }
  const letter = event.key.toUpperCase();
  if (currentQuestion && currentQuestion.qtype === "ox" && !goNext && (letter === "O" || letter === "X")) {
    const button = quizBody.querySelector(`button[data-choice="${letter}"]`);
    if (button && !button.disabled) {
      button.classList.add("picked");
      submitAnswer(letter);
    }
    return;
  }
  if (event.key !== "Enter") return;
  if (goNext) {
    event.preventDefault();
    const action = goNext;
    goNext = null;
    action();
    return;
  }
  const input = document.getElementById("answer-input");
  if (input && document.activeElement === input) {
    event.preventDefault();
    submitAnswer(input.value);
  }
});

// 시험이 끝나면 점수 원과 틀린 단어를 보여 준다.
function renderSummary(summary) {
  goNext = null;
  currentQuestion = null;
  quizPanel.classList.remove("is-right", "is-wrong");
  setProgress(summary.total, summary.total);
  quizQuit.textContent = "홈으로";
  quizQuit.dataset.armed = "";
  quizTitle.replaceChildren();
  quizBody.replaceChildren();

  const percent = summary.total ? Math.round((summary.correct * 100) / summary.total) : 0;
  const head = makeElement("div", "", "summary");
  const ring = makeElement("div", "", "summary-ring");
  ring.style.setProperty("--p", String(percent));
  ring.setAttribute("role", "img");
  ring.setAttribute("aria-label", `${summary.total}문항 중 ${summary.correct}문항 정답`);
  const inner = makeElement("div");
  const score = makeElement("div", String(summary.correct), "summary-score");
  score.append(makeElement("small", ` / ${summary.total}`));
  inner.append(score);
  ring.append(inner);
  const message = percent === 100 ? "모두 맞혔어요" : percent >= 80 ? "거의 다 맞혔어요" : "틀린 단어를 한 번 더 봐요";
  head.append(ring, makeElement("h2", `${summary.kind_label} 완료`), makeElement("p", `${summary.mode_label} · ${message}`, "message"));

  const actions = makeElement("div", "", "actions");
  const home = makeElement("a", "홈으로", "button");
  home.href = "/";
  const calendar = makeElement("a", "캘린더에서 보기", "button primary");
  calendar.href = "/calendar";
  if (summary.kind === "wrong") {
    calendar.textContent = "오답노트 보기";
    calendar.href = "/wrong";
  } else if (summary.kind === "starred") {
    calendar.textContent = "별표 단어 보기";
    calendar.href = "/words?view=starred";
  }
  actions.append(home, calendar);
  head.append(actions);

  // 한 번 더 보고 싶을 때: 다시 보기를 누르면 유형 고르기로 돌아간다
  const retake = makeElement("div", "", "retake");
  retake.append(makeElement("p", "다시 보시겠습니까?"));
  const again = makeElement("button", "다시 보기", "primary");
  again.type = "button";
  again.addEventListener("click", renderModePicker);
  retake.append(again);
  head.append(retake);
  quizBody.append(head);

  if (summary.wrong.length) {
    quizBody.append(makeElement("h3", `틀린 단어 ${summary.wrong.length}개`));
    const list = makeElement("ul", "", "word-list list-plain");
    for (const item of summary.wrong) {
      const line = makeElement("li", "", "word-item");
      const wordHead = makeElement("div", "", "word-head");
      const en = makeElement("span", item.english, "word-en");
      en.lang = "en";
      wordHead.append(en, makeStarButton(item.english, Boolean(item.starred)));
      const body = makeElement("div", "", "word-body");
      body.append(makeElement("div", item.meaning, "word-meta"));
      const mine = makeElement("div", "내 답: ", "message");
      mine.append(makeElement("span", item.user_answer || "(빈 답)", "wrong-answer"));
      body.append(mine);
      line.append(wordHead, body);
      list.append(line);
    }
    quizBody.append(list);
  }

  if (summary.today_complete) showTodayDone(summary.date, { celebrate: true });
}

// 시험 도중 그만두기는 한 번 더 눌러야 나간다. 다 풀지 않은 회차는 결과·캘린더·보고서에 들어가지 않는다
quizQuit.addEventListener("click", (event) => {
  if (!currentQuestion || quizQuit.dataset.armed === "1") return;
  event.preventDefault();
  quizQuit.dataset.armed = "1";
  quizQuit.textContent = "한 번 더 누르면 나가요";
  setTimeout(() => {
    if (quizQuit.dataset.armed === "1") {
      quizQuit.dataset.armed = "";
      quizQuit.textContent = "그만두기";
    }
  }, 3000);
});

function showError(message) {
  goNext = null;
  currentQuestion = null;
  quizProgress.hidden = true;
  quizCount.hidden = true;
  quizQuit.textContent = "홈으로";
  quizTitle.textContent = "시험을 열 수 없습니다";
  quizBody.replaceChildren(makeElement("p", message, "error"));
  const home = makeElement("a", "홈으로", "button");
  home.href = "/";
  const actions = makeElement("div", "", "actions");
  actions.append(home);
  quizBody.append(actions);
}

// 고른 형식으로 시험을 시작한다.
async function startQuiz(mode) {
  if (!pickingMode) return;
  pickingMode = false;
  lastMode = mode;
  quizBody.querySelectorAll("button").forEach((button) => (button.disabled = true));
  try {
    const started = await api((init) => fetch("/api/quiz/start", init), {
      method: "POST",
      body: { kind: QUIZ_KIND, mode, size: requestSize(quizSize) },
    });
    quizSession = started.session;
    quizProgress.hidden = false;
    quizCount.hidden = false;
    quizQuit.textContent = "그만두기";
    renderQuestion(started.question);
  } catch (error) {
    showError(error.message);
  }
}

// 화면이 열리면 먼저 유형을 고른다.
renderModePicker();
