// 2026-11-04 - 스마트보카 - 모든 화면이 쓰는 API 호출과 복습 알림 배너
// 파일 위치: src/static/js/common.js

// JSON API를 호출한다. 실패하면 서버가 보낸 error 메시지로 Error를 던진다.
async function api(url, { method = "GET", body } = {}) {
  const init = { method, headers: {} };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const response = await fetch(url, init);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || "요청을 처리하지 못했습니다.");
  }
  return data;
}

// 요소를 만들고 글자는 textContent로 넣는다 (CSV 내용이 HTML로 해석되지 않도록)
function makeElement(tag, text = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

// 복습 대상 단어가 있으면 상단에 알림을 띄운다 (FR-07)
async function refreshBanner() {
  const state = await api("/api/state");
  const banner = document.getElementById("review-banner");
  banner.hidden = state.review_count === 0;
  banner.textContent = `복습할 단어 ${state.review_count}개 (마지막 학습 후 7일 경과)`;
  banner.title = state.review_words.join(", ");
  return state;
}

document.addEventListener("DOMContentLoaded", () => {
  refreshBanner().catch(() => {});
});
