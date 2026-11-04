// 2026-11-04 - 스마트보카 - 단어장 화면 (단어 목록 보기·찾기, CSV 불러오기, 형식 오류 메시지) (FR-01, FR-02, NFR-03)
// 파일 위치: src/static/js/book.js

const bookElements = {
  summary: document.getElementById("book-summary"),
  form: document.getElementById("book-import-form"),
  file: document.getElementById("book-file"),
  message: document.getElementById("book-message"),
  filter: document.getElementById("book-filter"),
  rows: document.getElementById("book-rows"),
};

let allWords = [];

function renderRows() {
  const keyword = bookElements.filter.value.trim().toLowerCase();
  const matched = keyword
    ? allWords.filter((word) => word.english.toLowerCase().includes(keyword) || word.meanings.includes(keyword))
    : allWords;
  bookElements.rows.replaceChildren(
    ...matched.map((word) => {
      const row = document.createElement("tr");
      row.append(
        makeElement("td", word.english),
        makeElement("td", word.meanings),
        makeElement("td", word.examples.join(" / ")),
        makeElement("td", word.learned_on || "-")
      );
      return row;
    })
  );
}

async function loadBook() {
  const summary = await api("/api/book");
  allWords = summary.words;
  bookElements.summary.textContent =
    `단어장: ${summary.book_name} · 전체 ${summary.total}개 · 학습 완료 ${summary.learned}개`;
  renderRows();
}

bookElements.filter.addEventListener("input", renderRows);

bookElements.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = bookElements.file.files[0];
  if (!file) {
    showMessage("불러올 CSV 파일을 고르세요.", "ng");
    return;
  }
  const body = new FormData();
  body.append("file", file);
  try {
    await api("/api/book/import", { method: "POST", body });
    showMessage("단어장을 불러왔습니다.", "ok");
    bookElements.file.value = "";
    await loadBook();
    await refreshBanner();
  } catch (error) {
    // 형식이 틀리면 기존 단어장은 그대로 두고 오류 메시지만 보여 준다 (NFR-03)
    showMessage(error.message, "ng");
  }
});

function showMessage(text, tone) {
  bookElements.message.hidden = false;
  bookElements.message.textContent = text;
  bookElements.message.className = `message ${tone}`;
}

loadBook().catch((error) => showMessage(error.message, "ng"));
