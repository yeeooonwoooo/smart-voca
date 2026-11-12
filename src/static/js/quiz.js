// 2026-11-12 - 스마트보카 - 일일·주간 시험 화면 (문항 표시, 답 제출, 결과 요약)
// 파일 위치: src/static/js/quiz.js

const quizTitle = document.getElementById("quiz-title");
const quizBody = document.getElementById("quiz-body");
const quizProgress = document.getElementById("quiz-progress");
const quizCount = document.getElementById("quiz-count");
let quizSession = null;
let currentQuestion = null;
let goNext = null; // 답한 뒤 Enter로 다음 문항에 넘어가기 위한 동작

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
      button.addEventListener("click", () => {
        button.classList.add("picked");
        submitAnswer(choice);
      });
      row.append(button);
    }
    actions.append(row);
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
    const result = await api("/api/quiz/answer", {
      method: "POST",
      body: { session: quizSession, answer },
    });
    setProgress(currentQuestion.number, currentQuestion.total);
    const feedback = document.getElementById("feedback");
    feedback.className = `feedback ${result.correct ? "ok" : "ng"}`;
    feedback.textContent = result.correct ? "정답입니다." : `틀렸습니다. 정답: ${result.correct_answer}`;

    goNext = () => {
      if (result.finished) {
        renderSummary(result.summary);
      } else {
        renderQuestion(result.next);
      }
    };
    const next = makeElement("button", result.finished ? "결과 보기" : "다음 문항", "primary");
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

// 입력칸에서 Enter를 누르면 답을 내고, 답한 뒤에 누르면 다음 문항으로 넘어간다
document.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.isComposing) return;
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

// 시험이 끝나면 점수와 틀린 단어를 보여 준다.
function renderSummary(summary) {
  goNext = null;
  setProgress(summary.total, summary.total);
  quizTitle.textContent = `${summary.kind_label} 완료`;
  quizBody.replaceChildren();
  const score = makeElement("div", String(summary.correct), "summary-score");
  score.append(makeElement("small", ` / ${summary.total}`));
  quizBody.append(score);

  if (summary.wrong.length) {
    quizBody.append(makeElement("h3", `틀린 단어 ${summary.wrong.length}개`));
    const list = makeElement("ul", "", "word-list list-plain");
    for (const item of summary.wrong) {
      const line = makeElement("li", "", "word-item");
      const head = makeElement("div", "", "word-head");
      const en = makeElement("span", item.english, "word-en");
      en.lang = "en";
      head.append(en);
      const body = makeElement("div", "", "word-body");
      body.append(makeElement("div", item.meaning, "word-meta"));
      const mine = makeElement("div", "내 답: ", "message");
      mine.append(makeElement("span", item.user_answer || "(빈 답)", "wrong-answer"));
      body.append(mine);
      line.append(head, body);
      list.append(line);
    }
    quizBody.append(list);
  } else {
    quizBody.append(makeElement("p", "틀린 문항이 없습니다. 모두 맞혔어요.", "message"));
  }

  const actions = makeElement("div", "", "actions");
  const home = makeElement("a", "오늘의 단어로", "button");
  home.href = "/";
  const calendar = makeElement("a", "캘린더 보기", "button primary");
  calendar.href = "/calendar";
  actions.append(home, calendar);
  quizBody.append(actions);
}

function showError(message) {
  goNext = null;
  quizProgress.parentElement.hidden = true;
  quizTitle.textContent = "시험을 열 수 없습니다";
  quizBody.replaceChildren(makeElement("p", message, "error"));
  const home = makeElement("a", "오늘의 단어로", "button");
  home.href = "/";
  const actions = makeElement("div", "", "actions");
  actions.append(home);
  quizBody.append(actions);
}

// 화면이 열리면 시험을 시작한다.
async function startQuiz() {
  try {
    const started = await api("/api/quiz/start", {
      method: "POST",
      body: { kind: QUIZ_KIND },
    });
    quizSession = started.session;
    renderQuestion(started.question);
  } catch (error) {
    showError(error.message);
  }
}

startQuiz();
