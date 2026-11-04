// 2026-11-04 - 스마트보카 - 시험 화면 (방향·유형·문항 수·범위 선택, 문항별 채점, 결과 표시) (FR-04~06)
// 파일 위치: src/static/js/quiz.js

const quizElements = {
  form: document.getElementById("quiz-form"),
  setupError: document.getElementById("quiz-setup-error"),
  pool: document.getElementById("quiz-pool"),
  setup: document.getElementById("quiz-setup"),
  run: document.getElementById("quiz-run"),
  caption: document.getElementById("quiz-caption"),
  prompt: document.getElementById("quiz-prompt"),
  answers: document.getElementById("quiz-answers"),
  feedback: document.getElementById("quiz-feedback"),
  stop: document.getElementById("quiz-stop"),
  next: document.getElementById("quiz-next"),
};

// 진행 중인 시험 상태. 정답은 서버에만 있고, 답한 뒤에만 accepted가 온다.
let quiz = null;

async function showSetup() {
  quiz = null;
  quizElements.run.hidden = true;
  quizElements.setup.hidden = false;
  quizElements.setupError.hidden = true;
  quizElements.feedback.textContent = "";
  const state = await api("/api/state");
  const scope = quizElements.form.elements.scope.value;
  const count = scope === "all" ? state.total : state.learned_total;
  quizElements.pool.textContent = `출제 가능한 단어: ${count}개`;
}

quizElements.form.elements.scope.addEventListener("change", () => showSetup());

quizElements.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = quizElements.form.elements;
  quizElements.setupError.hidden = true;
  try {
    const started = await api("/api/quiz", {
      method: "POST",
      body: {
        direction: form.direction.value,
        kind: form.kind.value,
        count: form.count.value,
        scope: form.scope.value,
      },
    });
    quiz = {
      id: started.quiz_id,
      direction: form.direction.value,
      kind: form.kind.value,
      questions: started.questions,
      total: started.total,
      index: 0,
      answered: false,
      correct: 0,
      answeredCount: 0,
      directionLabel: started.direction_label,
      kindLabel: started.kind_label,
    };
    if (started.total < started.requested) {
      quizElements.feedback.textContent = `출제 가능한 단어가 ${started.total}개뿐이라 ${started.total}문항으로 진행합니다.`;
    }
    quizElements.setup.hidden = true;
    quizElements.run.hidden = false;
    showQuestion();
  } catch (error) {
    quizElements.setupError.hidden = false;
    quizElements.setupError.textContent = error.message;
  }
});

function setFeedback(text, tone = "") {
  quizElements.feedback.textContent = text;
  quizElements.feedback.className = `feedback ${tone}`;
}

function showQuestion() {
  const question = quiz.questions[quiz.index];
  quiz.answered = false;
  quizElements.caption.textContent =
    `문항 ${quiz.index + 1} / ${quiz.total} · ${quiz.directionLabel} · ${quiz.kindLabel}`;
  quizElements.prompt.textContent = question.prompt;
  quizElements.next.hidden = true;
  quizElements.stop.hidden = false;
  setFeedback("", "");
  quizElements.answers.replaceChildren();

  if (quiz.kind === "short") {
    quizElements.answers.replaceChildren(buildShortAnswerForm());
  } else {
    question.options.forEach((option) => {
      const button = makeElement("button", option, "answer");
      button.type = "button";
      button.addEventListener("click", () => submitAnswer(option));
      quizElements.answers.append(button);
    });
  }
}

// 단답형은 폼으로 만들어 엔터 한 번에 제출되게 한다
function buildShortAnswerForm() {
  const form = document.createElement("form");
  form.className = "inline-form";
  const input = document.createElement("input");
  input.type = "text";
  input.name = "answer";
  input.autocomplete = "off";
  input.placeholder = quiz.direction === "en2ko" ? "뜻을 입력하세요" : "영어 단어를 입력하세요";
  input.style.flex = "1";
  const submit = makeElement("button", "제출");
  submit.type = "submit";
  submit.className = "primary";
  form.append(input, submit);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    submitAnswer(input.value);
  });
  setTimeout(() => input.focus(), 0);
  return form;
}

async function submitAnswer(answer) {
  if (!quiz || quiz.answered) return;
  quiz.answered = true;
  try {
    const result = await api(`/api/quiz/${quiz.id}/answer`, {
      method: "POST",
      body: { index: quiz.index, answer },
    });
    quiz.answeredCount += 1;
    if (result.correct) {
      quiz.correct += 1;
      setFeedback("정답입니다.", "ok");
    } else {
      setFeedback(`오답입니다. 정답: ${result.accepted.join(" / ")}`, "ng");
    }
    disableAnswers();
    const isLast = quiz.index + 1 >= quiz.total;
    quizElements.next.textContent = isLast ? "결과 보기" : "다음 문항";
    quizElements.next.hidden = false;
    quizElements.stop.hidden = true;
    quizElements.next.focus();
  } catch (error) {
    quiz.answered = false;
    setFeedback(error.message, "ng");
  }
}

function disableAnswers() {
  quizElements.answers.querySelectorAll("button, input").forEach((control) => {
    control.disabled = true;
  });
}

quizElements.next.addEventListener("click", async () => {
  if (!quiz) return;
  if (quiz.finished) {
    await showSetup();
    return;
  }
  if (quiz.index + 1 >= quiz.total) {
    await finishQuiz();
    return;
  }
  quiz.index += 1;
  showQuestion();
});

quizElements.stop.addEventListener("click", () => finishQuiz());

async function finishQuiz() {
  if (!quiz || quiz.finished) return;
  quiz.finished = true;
  const result = await api(`/api/quiz/${quiz.id}/finish`, { method: "POST" });
  const score = result.score === null ? "-" : `${result.score.toFixed(1)}%`;
  quizElements.caption.textContent = "시험 결과";
  quizElements.prompt.textContent = `정답 ${result.correct} / ${result.answered}문항 · 점수 ${score}`;
  quizElements.answers.replaceChildren();
  setFeedback("결과는 통계 화면과 PDF 보고서에 기록되었습니다.");
  quizElements.stop.hidden = true;
  quizElements.next.textContent = "처음 화면으로";
  quizElements.next.hidden = false;
  quizElements.next.focus();
}

// 엔터: 답을 낸 뒤에는 다음 단계로 넘어간다
document.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || quizElements.run.hidden) return;
  if (!quizElements.next.hidden && document.activeElement !== quizElements.next) {
    event.preventDefault();
    quizElements.next.click();
  }
});

showSetup().catch((error) => {
  quizElements.setupError.hidden = false;
  quizElements.setupError.textContent = error.message;
});
