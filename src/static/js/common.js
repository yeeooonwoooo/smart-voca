// 2026-11-11 - 스마트보카 - 화면 공통 도우미 (JSON API 호출, 안전한 요소 만들기)
// 파일 위치: src/static/js/common.js

// JSON API를 호출한다. 실패하면 서버가 보낸 error 메시지로 Error를 던진다.
async function api(url, { method = "GET", body } = {}) {
  const init = { method, headers: {} };
  if (body !== undefined) {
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

// 요소를 만들고 글자는 textContent로 넣는다 (단어장 내용이 HTML로 해석되지 않도록)
function makeElement(tag, text = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}
