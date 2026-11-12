// 2026-11-11 - 스마트보카 - 일일·주간 시험 화면 (문항 표시, 답 제출, 결과 요약)
// 파일 위치: src/static/js/quiz.js

const quizTitle = document.getElementById("quiz-title");
const quizBody = document.getElementById("quiz-body");
let quizSession = null;
let currentQuestion = null;

// 문항 한 개를 화면에 그린다. OX는 O/X 버튼, 나머지는 입력칸을 쓴다.
function renderQuestion(question) {
  currentQuestion = question;
  quizTitle.textContent = `${question.number} / ${question.total} · ${question.type_label}`;
  quizBody.replaceChildren();

  quizBody.append(makeElement("div", question.prompt, "question"));
  if (question.hint) {
    // OX는 판단할 뜻을, 빈칸은 단어 뜻을 보여 준다. OX의 뜻은 힌트가 아니라 문제의 일부라서 문구를 나눈다.
    const hintLabel = question.qtype === "ox" ? "이 뜻이 맞나요?" : "힌트:";
    quizBody.append(makeElement("div", `${hintLabel} ${question.hint}`, "hint"));
  }

  const feedback = makeElement("div", "", "feedback");
  feedback.id = "feedback";
  const actions = makeElement("div", "", "actions");

  if (question.qtype === "ox") {
    const row = makeElement("div", "", "choice-row");
    for (const choice of question.choices) {
      const button = makeElement("button", choice, "answer");
      button.type = "button";
      button.addEventListener("click", () => submitAnswer(choice));
      row.append(button);
    }
    actions.append(row);
  } else {
    const input = document.createElement("input");
    input.type = "text";
    input.className = "answer";
    input.id = "answer-input";
    input.autocomplete = "off";
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") submitAnswer(input.value);
    });
    const button = makeElement("button", "답하기", "primary");
    button.type = "button";
    button.addEventListener("click", () => submitAnswer(input.value));
    actions.append(input, button);
    setTimeout(() => input.focus(), 0);
  }

  quizBody.append(actions, feedback);
}

// 답을 서버에 보내고 정답 여부를 보여 준다. 다음 문항 버튼이나 결과로 넘어간다.
async function submitAnswer(answer) {
  if (!quizSession || !currentQuestion) return;
  const buttons = quizBody.querySelectorAll("button");
  buttons.forEach((button) => (button.disabled = true));
  try {
    const result = await api("/api/quiz/answer", {
      method: "POST",
      body: { session: quizSession, answer },
    });
    const feedback = document.getElementById("feedback");
    feedback.className = `feedback ${result.correct ? "ok" : "ng"}`;
    feedback.textContent = result.correct
      ? "정답입니다."
      : `틀렸습니다. 정답: ${result.correct_answer}`;

    const next = makeElement("button", result.finished ? "결과 보기" : "다음 문항", "primary");
    next.type = "button";
    next.addEventListener("click", () => {
      if (result.finished) {
        renderSummary(result.summary);
      } else {
        renderQuestion(result.next);
      }
    });
    quizBody.querySelector(".actions").append(next);
  } catch (error) {
    buttons.forEach((button) => (button.disabled = false));
    showError(error.message);
  }
}

// 시험이 끝나면 점수와 틀린 단어를 보여 준다.
function renderSummary(summary) {
  quizTitle.textContent = `${summary.kind_label} 완료`;
  quizBody.replaceChildren();
  quizBody.append(makeElement("div", `${summary.correct} / ${summary.total} 정답`, "question"));

  if (summary.wrong.length) {
    const list = makeElement("ul", "", "word-list");
    for (const item of summary.wrong) {
      const line = makeElement("li", "", "word-item");
      line.append(makeElement("span", item.english, "word-en"));
      line.append(makeElement("div", `뜻: ${item.meaning} · 내 답: ${item.user_answer || "(빈 답)"}`, "word-meta"));
      list.append(line);
    }
    quizBody.append(makeElement("h3", "틀린 단어"), list);
  } else {
    quizBody.append(makeElement("div", "틀린 문항이 없습니다.", "message"));
  }

  const actions = makeElement("div", "", "actions");
  const home = makeElement("a", "오늘의 단어로", "button");
  home.href = "/";
  const calendar = makeElement("a", "캘린더 보기", "button");
  calendar.href = "/calendar";
  actions.append(home, calendar);
  quizBody.append(actions);
}

function showError(message) {
  quizBody.replaceChildren(makeElement("div", message, "error"));
  const home = makeElement("a", "오늘의 단어로", "button");
  home.href = "/";
  quizBody.append(home);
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
