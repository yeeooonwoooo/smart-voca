// 2026-11-13 - 스마트보카 - 일일·주간 시험 화면 (집중 모드, 문항 표시, 답 제출, 정답·오답 반응, 결과 요약)
// 2026-11-26 - 정답이면 폭죽, 시험으로 오늘 할 일을 다 끝내면 축하 문구
// 2026-11-26 - 시작 전에 유형 고르기(랜덤 + 4가지), 결과 화면에서 다시 보기
// 2026-12-02 - 직접 설정 시험(문제 수·방향·형식), 4지선다·한→영 OX 문항 (VOCA-FR-021, 023, 024)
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
let lastMode = "mixed";
let lastCustom = null; // 직접 설정 시험에서 마지막으로 고른 값 (다시 보기에 그대로 채운다)
const OX_TYPES = ["ox", "ox_ko2en"];
const CHOICE_TYPES = ["choice_en2ko", "choice_ko2en"];
// 영어가 문제로 보이는 유형 (영어 글꼴로 보여 준다)
const ENGLISH_PROMPT_TYPES = ["en2ko", "ox", "blank", "choice_en2ko"];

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
  ox_ko2en: "",
  blank: "빈칸에 들어갈 단어를 쓰세요.",
  choice_en2ko: "알맞은 뜻을 고르세요.",
  choice_ko2en: "알맞은 영어 단어를 고르세요.",
};

// 직접 설정 시험에서 고를 수 있는 방향과 형식. 값은 서버(quiz.py의 DIRECTION_LABELS, FORMAT_LABELS)와 같다.
const DIRECTIONS = [
  { value: "en2ko", name: "영→한" },
  { value: "ko2en", name: "한→영" },
  { value: "mixed", name: "섞기" },
];
const FORMATS = [
  { value: "short", name: "단답", desc: "직접 써서 답하기" },
  { value: "choice", name: "4지선다", desc: "보기 4개 중 고르기" },
  { value: "ox", name: "OX", desc: "짝이 맞는지 고르기" },
  { value: "blank", name: "빈칸", desc: "예문 빈칸 채우기" },
];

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
    choice_en2ko: "question en-text",
    blank: "question sentence",
  }[question.qtype] || "question";
  const prompt = makeElement("div", question.prompt, promptClass);
  if (ENGLISH_PROMPT_TYPES.includes(question.qtype)) prompt.lang = "en";
  quizBody.append(prompt);

  if (question.hint) {
    // OX는 판단할 짝을, 빈칸은 단어 뜻을 보여 준다. OX의 짝은 힌트가 아니라 문제의 일부라서 문구를 나눈다.
    const hintLabel = { ox: "이 뜻이 맞나요?", ox_ko2en: "이 영어 단어가 맞나요?" }[question.qtype] || "힌트:";
    const hint = makeElement("div", `${hintLabel} `, "hint");
    const shown = makeElement("b", question.hint);
    if (question.qtype === "ox_ko2en") shown.lang = "en";
    hint.append(shown);
    quizBody.append(hint);
  } else if (TYPE_GUIDE[question.qtype]) {
    quizBody.append(makeElement("div", TYPE_GUIDE[question.qtype], "hint"));
  }

  const actions = makeElement("div", "", "actions-area");
  if (CHOICE_TYPES.includes(question.qtype)) {
    // 4지선다: 보기 버튼. 숫자 키 1~4로도 고른다
    const list = makeElement("div", "", "choice-list");
    question.choices.forEach((choice, index) => {
      const button = makeElement("button", "", "answer choice");
      button.type = "button";
      button.dataset.choice = choice;
      button.append(makeElement("span", String(index + 1), "choice-key"), makeElement("span", choice));
      if (question.qtype === "choice_ko2en") button.lang = "en";
      button.addEventListener("click", () => {
        button.classList.add("picked");
        submitAnswer(choice);
      });
      list.append(button);
    });
    actions.append(list, makeElement("p", "키보드 숫자 1~4로도 고를 수 있어요", "key"));
  } else if (OX_TYPES.includes(question.qtype)) {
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

// 유형 고르기 화면. 하나를 누르면 그 형식으로 20문항을 시작한다. 다시 볼 때는 직전에 고른 형식이 표시돼 있다.
function renderModePicker() {
  goNext = null;
  currentQuestion = null;
  pickingMode = true;
  quizPanel.classList.remove("is-right", "is-wrong");
  quizProgress.hidden = true;
  quizCount.hidden = true;
  quizQuit.textContent = "홈으로";
  quizTitle.textContent = "어떤 형식으로 볼까요?";
  quizBody.replaceChildren(makeElement("p", "20문항이에요. 오늘 보고 싶은 형식을 골라 주세요.", "hint"));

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
  if (pickingMode && QUIZ_KIND !== "custom" && /^[1-5]$/.test(event.key)) {
    startQuiz(QUIZ_MODES[Number(event.key) - 1].mode);
    return;
  }
  if (currentQuestion && CHOICE_TYPES.includes(currentQuestion.qtype) && !goNext && /^[1-4]$/.test(event.key)) {
    const button = quizBody.querySelectorAll("button.choice")[Number(event.key) - 1];
    if (button && !button.disabled) {
      button.classList.add("picked");
      submitAnswer(button.dataset.choice);
    }
    return;
  }
  const letter = event.key.toUpperCase();
  if (currentQuestion && OX_TYPES.includes(currentQuestion.qtype) && !goNext && (letter === "O" || letter === "X")) {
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
  actions.append(home, calendar);
  head.append(actions);

  // 한 번 더 보고 싶을 때: 다시 보기를 누르면 유형 고르기로 돌아간다
  const retake = makeElement("div", "", "retake");
  retake.append(makeElement("p", "다시 보시겠습니까?"));
  const again = makeElement("button", "다시 보기", "primary");
  again.type = "button";
  again.addEventListener("click", renderStart);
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
      wordHead.append(en);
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

// 고른 형식으로 시험을 시작한다. 직접 설정 시험은 options에 문제 수·방향·형식이 들어 있다.
async function startQuiz(mode, options = {}) {
  if (!pickingMode) return;
  pickingMode = false;
  lastMode = mode;
  quizBody.querySelectorAll("button, input").forEach((control) => (control.disabled = true));
  try {
    const started = await api((init) => fetch("/api/quiz/start", init), {
      method: "POST",
      body: { kind: QUIZ_KIND, mode, ...options },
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

// 직접 설정 시험의 시작 화면: 문제 수, 방향, 형식(여러 개)을 고른다 (VOCA-FR-021, 023, 024)
function renderCustomPicker() {
  goNext = null;
  currentQuestion = null;
  pickingMode = true;
  quizPanel.classList.remove("is-right", "is-wrong");
  quizProgress.hidden = true;
  quizCount.hidden = true;
  quizQuit.textContent = "홈으로";
  quizTitle.textContent = "어떻게 볼까요?";
  const saved = lastCustom || { size: QUIZ_DEFAULTS.size, direction: "mixed", formats: ["short", "choice"] };
  quizBody.replaceChildren(
    makeElement("p", "단어장 전체에서 안 본 단어, 오래된 단어, 자주 틀린 단어가 더 자주 나와요.", "hint"),
  );

  const form = makeElement("form", "", "custom-form");
  const sizeField = makeElement("div", "", "field");
  const sizeLabel = makeElement("label", `문제 수 (${QUIZ_DEFAULTS.min}~${QUIZ_DEFAULTS.max})`);
  sizeLabel.htmlFor = "custom-size";
  const size = document.createElement("input");
  Object.assign(size, { type: "number", id: "custom-size", min: QUIZ_DEFAULTS.min, max: QUIZ_DEFAULTS.max, value: saved.size });
  sizeField.append(sizeLabel, size);

  const directionSet = makeElement("fieldset", "", "field");
  directionSet.append(makeElement("legend", "방향"));
  const directionRow = makeElement("div", "", "pick-row");
  for (const item of DIRECTIONS) {
    const label = makeElement("label", "", "pick");
    const input = Object.assign(document.createElement("input"), { type: "radio", name: "direction", value: item.value });
    input.checked = item.value === saved.direction;
    label.append(input, makeElement("span", item.name));
    directionRow.append(label);
  }
  directionSet.append(directionRow);

  const formatSet = makeElement("fieldset", "", "field");
  formatSet.append(makeElement("legend", "형식 (하나 이상)"));
  const formatRow = makeElement("div", "", "pick-row");
  for (const item of FORMATS) {
    const label = makeElement("label", "", "pick");
    const input = Object.assign(document.createElement("input"), { type: "checkbox", name: "format", value: item.value });
    input.checked = saved.formats.includes(item.value);
    label.append(input, makeElement("span", item.name), makeElement("small", item.desc));
    formatRow.append(label);
  }
  formatSet.append(formatRow);

  const error = makeElement("p", "", "error");
  error.hidden = true;
  const start = makeElement("button", "시작하기", "primary big");
  start.type = "submit";
  form.append(sizeField, directionSet, formatSet, error, start);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const formats = [...form.querySelectorAll("input[name=format]:checked")].map((input) => input.value);
    const direction = form.querySelector("input[name=direction]:checked")?.value;
    const count = Number(size.value);
    if (!formats.length || !direction || !(count >= QUIZ_DEFAULTS.min && count <= QUIZ_DEFAULTS.max)) {
      error.textContent = `문제 수(${QUIZ_DEFAULTS.min}~${QUIZ_DEFAULTS.max})와 형식을 하나 이상 골라 주세요.`;
      error.hidden = false;
      return;
    }
    lastCustom = { size: count, direction, formats };
    startQuiz("custom", lastCustom);
  });
  quizBody.append(form);
  setTimeout(() => size.focus(), 0);
}

function renderStart() {
  if (QUIZ_KIND === "custom") renderCustomPicker();
  else renderModePicker();
}

// 화면이 열리면 먼저 형식을 고른다.
renderStart();
