// 2026-11-13 - 스마트보카 - 오늘의 단어 화면 (위쪽 낱말카드 + 아래 단어 목록, 뜻 가리기, 외웠어요 체크 저장)
// 2026-12-02 - 카드 모드 화면(/study/cards)도 같이 쓴다. 목록이 없는 화면에서는 목록 부분을 건너뛴다. 복습 단어 표시
// 2026-12-07 - 낱말카드에 별표 버튼. 다른 곳(목록)에서 별표를 바꾸면 카드도 따라 바뀐다 (starchange)
// 파일 위치: src/static/js/today.js
// TODAY_WORDS(서버가 넣은 오늘의 단어 배열)를 쓴다. 외웠어요 체크는 /api/today/known으로 DB에 저장한다 (암기 이력).

const listView = document.getElementById("list");
const cardView = document.getElementById("cards");
const flash = document.getElementById("flash");
const hideMeaning = document.getElementById("hide-meaning");
const unknownOnly = document.getElementById("unknown-only");
const knownCount = document.getElementById("known-count");
const knownBar = document.querySelector("#known-meter .bar > div");

const words = TODAY_WORDS.map((word) => ({ ...word }));
let cardIndex = 0;
let flipped = false;

// 보기 방식과 뜻 가리기는 이 브라우저에만 기억한다 (저장이 막힌 환경이면 그냥 넘어간다)
function loadPref(name, fallback) {
  try {
    return localStorage.getItem(`voca.${name}`) ?? fallback;
  } catch {
    return fallback;
  }
}
function savePref(name, value) {
  try {
    localStorage.setItem(`voca.${name}`, value);
  } catch {
    /* 저장할 수 없어도 화면 동작에는 문제없다 */
  }
}

// --- 외웠어요 ---

function updateMeter() {
  const count = words.filter((word) => word.known).length;
  knownCount.textContent = String(count);
  knownBar.style.width = `${Math.round((count * 100) / words.length)}%`;
  knownBar.closest("[role=img]").setAttribute("aria-label", `외운 단어 ${words.length}개 중 ${count}개`);
}

function syncListRow(word) {
  const row = document.querySelector(`.word-item[data-english="${CSS.escape(word.english)}"]`);
  if (!row) return;
  row.classList.toggle("known", word.known);
  row.querySelector(".know").setAttribute("aria-pressed", String(word.known));
}

// 화면을 먼저 바꾸고 서버에 저장한다. 실패하면 되돌리고 알린다.
async function setKnown(word, known) {
  const before = word.known;
  word.known = known;
  syncListRow(word);
  updateMeter();
  try {
    await api((init) => fetch("/api/today/known", init), { method: "POST", body: { english: word.english, known } });
  } catch (error) {
    word.known = before;
    syncListRow(word);
    updateMeter();
    alertBanner(`저장하지 못했어요: ${error.message}`);
  }
}

function alertBanner(message) {
  let banner = document.getElementById("save-error");
  if (!banner) {
    banner = makeElement("div", "", "banner-error");
    banner.id = "save-error";
    banner.setAttribute("role", "alert");
    cardView.before(banner);
  }
  banner.textContent = message;
}

// --- 목록 보기 (오늘의 단어 화면에만 있다) ---

document.getElementById("word-list")?.addEventListener("click", (event) => {
  const row = event.target.closest(".word-item");
  if (!row) return;
  const word = words.find((item) => item.english === row.dataset.english);
  if (event.target.closest(".know")) {
    setKnown(word, !word.known);
    return;
  }
  // 뜻을 가린 상태에서는 뜻 칸을 눌러 그 단어만 펼친다
  if (event.target.closest(".word-body") && listView.classList.contains("hide-meaning")) {
    row.classList.toggle("reveal");
  }
});

hideMeaning?.addEventListener("change", () => {
  listView.classList.toggle("hide-meaning", hideMeaning.checked);
  document.querySelectorAll(".word-item.reveal").forEach((row) => row.classList.remove("reveal"));
  savePref("hideMeaning", hideMeaning.checked ? "1" : "0");
});

// --- 카드 보기 ---

function deck() {
  return unknownOnly.checked ? words.filter((word) => !word.known) : words;
}

function renderCard() {
  const cards = deck();
  flash.replaceChildren();
  if (!cards.length) {
    const empty = makeElement("div", "", "panel flash-empty");
    empty.append(
      makeElement("h3", "모두 외웠어요"),
      makeElement("p", "못 외운 단어가 없어요. 공부 완료를 누르고 일일 시험으로 확인해 보세요.", "message"),
    );
    flash.append(empty);
    return;
  }
  cardIndex = Math.min(cardIndex, cards.length - 1);
  const word = cards[cardIndex];

  const meta = makeElement("div", "", "flash-meta");
  meta.append(makeElement("span", `${cardIndex + 1} / ${cards.length}`), makeElement("span", unknownOnly.checked ? "못 외운 단어" : "전체 단어"));
  if (word.review) meta.append(makeElement("span", "복습", "tag blue"));
  meta.append(makeStarButton(word.english, Boolean(word.starred)));

  const card = makeElement("button", "", `flash-card${flipped ? " flipped" : ""}${word.known ? " is-known" : ""}`);
  card.type = "button";
  card.setAttribute("aria-label", flipped ? `${word.english}의 뜻: ${word.meaning_text}. 눌러서 앞면 보기` : `${word.english}. 눌러서 뜻 보기`);
  const inner = makeElement("div", "", "flash-inner");

  const front = makeElement("div", "", "flash-face flash-front");
  const en = makeElement("div", word.english, "flash-en");
  en.lang = "en";
  front.append(en);
  if (word.pronunciation && word.pronunciation !== "-") front.append(makeElement("div", word.pronunciation, "flash-pron"));
  front.append(makeElement("div", "눌러서 뜻 보기", "flash-hint"));

  const back = makeElement("div", "", "flash-face flash-back");
  back.append(makeElement("div", word.meaning_text, "flash-meaning"));
  if (word.example) {
    const example = makeElement("div", word.example, "flash-example word-example");
    example.lang = "en";
    example.dataset.word = word.english;
    back.append(example);
  }
  inner.append(front, back);
  card.append(inner);
  card.addEventListener("click", flip);

  const controls = makeElement("div", "", "flash-controls");
  const prev = makeElement("button", "‹", "nav-btn");
  prev.type = "button";
  prev.setAttribute("aria-label", "이전 카드");
  prev.disabled = cardIndex === 0;
  prev.addEventListener("click", () => move(-1));
  const again = makeElement("button", "다시 볼래요", "");
  again.type = "button";
  again.addEventListener("click", () => answer(false));
  const know = makeElement("button", "외웠어요", "primary");
  know.type = "button";
  know.addEventListener("click", () => answer(true));
  const next = makeElement("button", "›", "nav-btn");
  next.type = "button";
  next.setAttribute("aria-label", "다음 카드");
  next.disabled = cardIndex >= cards.length - 1;
  next.addEventListener("click", () => move(1));
  controls.append(prev, again, know, next);

  const keys = makeElement("p", "", "flash-keys");
  keys.innerHTML = "<kbd>Space</kbd> 뒤집기 · <kbd>←</kbd> <kbd>→</kbd> 넘기기 · <kbd>K</kbd> 외웠어요 · <kbd>J</kbd> 다시 볼래요 · <kbd>S</kbd> 별표";

  flash.append(meta, card, controls, keys);
  highlightExamples();
}

function flip() {
  flipped = !flipped;
  const card = flash.querySelector(".flash-card");
  if (card) card.classList.toggle("flipped", flipped);
}

function move(step) {
  const cards = deck();
  const target = cardIndex + step;
  if (target < 0 || target >= cards.length) return;
  cardIndex = target;
  flipped = false;
  renderCard();
}

// 외웠어요/다시 볼래요를 누르면 기록하고 다음 카드로 넘어간다
async function answer(known) {
  const cards = deck();
  const word = cards[cardIndex];
  if (!word) return;
  const wasLast = cardIndex >= cards.length - 1;
  const changed = word.known !== known;
  if (changed) await setKnown(word, known);
  flipped = false;
  // 못 외운 단어만 볼 때 외운 카드는 덱에서 빠지므로 같은 자리에 머문다
  if (!(unknownOnly.checked && known && changed) && !wasLast) cardIndex += 1;
  renderCard();
}

document.addEventListener("keydown", (event) => {
  if (event.target.matches("input, textarea, select") || event.metaKey || event.ctrlKey || event.altKey) return;
  // 낱말카드가 화면에 보일 때만 키보드로 조작한다 (목록을 읽을 때 스페이스 스크롤을 막지 않도록)
  const box = cardView.getBoundingClientRect();
  if (box.bottom < 80 || box.top > window.innerHeight - 80) return;
  const key = event.key.toLowerCase();
  if (key === " " || key === "enter") {
    event.preventDefault();
    flip();
  } else if (key === "arrowright") {
    move(1);
  } else if (key === "arrowleft") {
    move(-1);
  } else if (key === "k") {
    answer(true);
  } else if (key === "j") {
    answer(false);
  } else if (key === "s") {
    const star = flash.querySelector(".star[data-star]");
    if (star) toggleStar(star);
  }
});

// 별표는 common.js가 저장한다. 여기서는 카드가 쓰는 단어 정보만 맞춰 둔다
document.addEventListener("starchange", (event) => {
  const word = words.find((item) => item.english.toLowerCase() === event.detail.english.toLowerCase());
  if (word) word.starred = event.detail.starred;
});

unknownOnly.addEventListener("change", () => {
  cardIndex = 0;
  flipped = false;
  renderCard();
});

// --- 처음 화면 ---

if (hideMeaning && listView) {
  hideMeaning.checked = loadPref("hideMeaning", "0") === "1";
  listView.classList.toggle("hide-meaning", hideMeaning.checked);
}
renderCard();
