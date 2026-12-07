// 2026-11-13 - 스마트보카 - 화면 공통 도우미 (JSON API 호출과 CSRF 머리글, 안전한 요소 만들기)
// 2026-11-26 - 폭죽(burstConfetti)과 오늘 할 일 완료 축하 문구(showTodayDone) 추가
// 2026-12-02 - api()가 주소 대신 요청 함수를 받도록 변경. 서버 앞단 nginx가 fetch("/... 글자만
//              앱 경로(/2026/voca-학번/)로 바꿔 주므로, 각 화면에서 fetch("/api/...")를 문자열로 직접 쓴다 (VOCA-NFR-005)
// 2026-12-07 - 별표 버튼(.star[data-star]) 공통 동작: 어느 화면에서 눌러도 /api/star로 저장하고 같은 단어의 별을 모두 맞춘다
// 파일 위치: src/static/js/common.js

// JSON API를 호출한다. 실패하면 서버가 보낸 error 메시지로 Error를 던진다.
// send는 (init) => fetch("/api/...", init) 모양의 함수다. 주소를 변수로 넘기면 서버에서 경로가 바뀌지 않는다.
async function api(send, { method = "GET", body } = {}) {
  const init = { method, headers: {} };
  // 로그인 모드에서는 상태를 바꾸는 요청에 CSRF 토큰을 머리글로 붙인다
  const csrf = document.querySelector('meta[name="csrf-token"]');
  if (csrf && method !== "GET") init.headers["X-CSRF-Token"] = csrf.content;
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const response = await send(init);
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

// 예문 속 표제어에 형광펜 표시를 한다. 표제어가 그대로 없는 예문(활용형)은 그대로 둔다.
function highlightExamples() {
  for (const example of document.querySelectorAll(".word-example[data-word]")) {
    const word = example.dataset.word;
    const text = example.textContent;
    const escaped = word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const match = new RegExp(`(?<![A-Za-z])${escaped}(?![A-Za-z])`, "i").exec(text);
    if (!match) continue;
    const mark = document.createElement("mark");
    mark.textContent = match[0];
    example.replaceChildren(
      text.slice(0, match.index),
      mark,
      text.slice(match.index + match[0].length),
    );
  }
}

// --- 폭죽과 축하 문구 ---

const CONFETTI_COLORS = ["#4255ff", "#ffcd1f", "#98e3ff", "#ffc7b8", "#18ae79", "#ff7aa2"];

// 화면의 (x, y) 지점에서 색종이를 위로 터뜨린다. 라이브러리 없이 캔버스 하나를 잠깐 띄웠다가 지운다.
// 움직임 줄이기 설정을 켠 사람에게는 보여 주지 않는다 (어지러움 방지).
function burstConfetti({ x = window.innerWidth / 2, y = window.innerHeight / 2, count = 60, power = 1 } = {}) {
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const canvas = document.createElement("canvas");
  canvas.className = "confetti-canvas";
  canvas.setAttribute("aria-hidden", "true");
  const ratio = window.devicePixelRatio || 1;
  const width = window.innerWidth;
  const height = window.innerHeight;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  document.body.append(canvas);
  const context = canvas.getContext("2d");
  context.scale(ratio, ratio);

  const pieces = Array.from({ length: count }, () => {
    const angle = -Math.PI / 2 + (Math.random() - 0.5) * Math.PI * 0.9; // 위쪽 부채꼴로 퍼진다
    const speed = (5 + Math.random() * 7) * power;
    return {
      x, y,
      vx: Math.cos(angle) * speed,
      vy: Math.sin(angle) * speed,
      size: 6 + Math.random() * 6,
      color: CONFETTI_COLORS[Math.floor(Math.random() * CONFETTI_COLORS.length)],
      turn: Math.random() * Math.PI * 2,
      spin: (Math.random() - 0.5) * 0.3,
      round: Math.random() < 0.35,
    };
  });

  const duration = 1400 + 400 * power;
  const start = performance.now();
  function frame(now) {
    const elapsed = now - start;
    context.clearRect(0, 0, width, height);
    context.globalAlpha = Math.max(0, 1 - elapsed / duration);
    for (const piece of pieces) {
      piece.vy += 0.22; // 중력
      piece.vx *= 0.985; // 공기 저항
      piece.x += piece.vx;
      piece.y += piece.vy;
      piece.turn += piece.spin;
      context.save();
      context.translate(piece.x, piece.y);
      context.rotate(piece.turn);
      context.fillStyle = piece.color;
      if (piece.round) {
        context.beginPath();
        context.arc(0, 0, piece.size / 3, 0, Math.PI * 2);
        context.fill();
      } else {
        context.fillRect(-piece.size / 2, -piece.size / 4, piece.size, piece.size / 2);
      }
      context.restore();
    }
    if (elapsed < duration) requestAnimationFrame(frame);
    else canvas.remove();
  }
  requestAnimationFrame(frame);
}

// 요소 가운데에서 폭죽을 터뜨린다
function burstConfettiFrom(element, options = {}) {
  const box = element.getBoundingClientRect();
  burstConfetti({ x: box.left + box.width / 2, y: box.top + box.height / 2, ...options });
}

// 오늘 할 일을 다 했을 때 화면 아래에 축하 문구를 띄운다.
// 닫으면 그날은 다시 띄우지 않는다 (홈에 올 때마다 뜨지 않도록). 저장이 막힌 브라우저에서는 매번 뜬다.
function showTodayDone(dateKey, { celebrate = false } = {}) {
  const closedKey = `smartvoca-done-closed-${dateKey}`;
  try {
    if (!celebrate && localStorage.getItem(closedKey)) return;
  } catch (error) { /* 저장소를 못 쓰면 그냥 보여 준다 */ }
  if (document.querySelector(".done-banner")) return;

  const banner = makeElement("div", "", "done-banner");
  banner.setAttribute("role", "status");
  const emoji = makeElement("span", "🎉", "done-emoji");
  emoji.setAttribute("aria-hidden", "true");
  const text = makeElement("p", "", "done-text");
  text.append(makeElement("strong", "축하합니다!"), " 오늘 할 일을 완료했습니다.");
  const close = makeElement("button", "×", "done-close");
  close.type = "button";
  close.setAttribute("aria-label", "축하 문구 닫기");
  close.addEventListener("click", () => {
    banner.remove();
    try { localStorage.setItem(closedKey, "1"); } catch (error) { /* 무시 */ }
  });
  banner.append(emoji, text, close);
  document.body.append(banner);

  if (celebrate) {
    // 마지막 할 일을 끝낸 순간에는 화면 아래 양쪽에서 크게 터뜨린다
    const bottom = window.innerHeight - 40;
    burstConfetti({ x: window.innerWidth * 0.25, y: bottom, count: 90, power: 1.5 });
    burstConfetti({ x: window.innerWidth * 0.75, y: bottom, count: 90, power: 1.5 });
  }
}

// --- 별표 (어렵거나 중요한 단어) ---
// <button class="star" data-star="영단어" aria-pressed="true|false"> 를 누르면 저장한다.
// 화면을 먼저 바꾸고 서버에 저장하며, 실패하면 되돌린다. 바뀌면 "starchange" 이벤트를 보내서
// 낱말카드처럼 화면을 직접 그리는 스크립트도 따라 바꿀 수 있게 한다.
function makeStarButton(english, starred) {
  const button = makeElement("button", "", "star");
  button.type = "button";
  button.dataset.star = english;
  syncStarButton(button, starred);
  return button;
}

function syncStarButton(button, starred) {
  button.setAttribute("aria-pressed", String(starred));
  const label = `${button.dataset.star} ${starred ? "별표 빼기" : "별표 하기"}`;
  button.setAttribute("aria-label", label);
  button.title = starred ? "별표한 단어예요 (누르면 빼요)" : "어렵거나 중요한 단어에 별표";
}

function setStarEverywhere(english, starred) {
  const key = english.toLowerCase();
  for (const button of document.querySelectorAll(".star[data-star]")) {
    if (button.dataset.star.toLowerCase() === key) syncStarButton(button, starred);
  }
  document.dispatchEvent(new CustomEvent("starchange", { detail: { english, starred } }));
}

async function toggleStar(button) {
  const english = button.dataset.star;
  const starred = button.getAttribute("aria-pressed") !== "true";
  setStarEverywhere(english, starred);
  button.classList.remove("pop");
  void button.offsetWidth; // 애니메이션을 다시 시작하려고 한 번 읽는다
  if (starred) button.classList.add("pop");
  try {
    const result = await api((init) => fetch("/api/star", init), { method: "POST", body: { english, starred } });
    for (const counter of document.querySelectorAll("[data-star-count]")) counter.textContent = String(result.count);
  } catch (error) {
    setStarEverywhere(english, !starred);
    window.alert(`별표를 저장하지 못했어요: ${error.message}`);
  }
}

document.addEventListener("click", (event) => {
  const button = event.target.closest(".star[data-star]");
  if (!button) return;
  event.preventDefault();
  event.stopPropagation();
  toggleStar(button);
});

for (const button of document.querySelectorAll(".star[data-star]")) {
  syncStarButton(button, button.getAttribute("aria-pressed") === "true");
}
