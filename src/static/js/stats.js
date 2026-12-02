// 2026-12-02 - 스마트보카 - 정답률 그래프의 설명 상자 (마우스·키보드로 가장 가까운 점의 값 보기, VOCA-FR-032)
// 파일 위치: src/static/js/stats.js
// 설명 상자는 보조 수단이다. 같은 값이 '표로 보기'에도 있다. 글자는 textContent로만 넣는다.

for (const figure of document.querySelectorAll(".rate-chart")) {
  const svg = figure.querySelector("svg");
  const tip = figure.querySelector(".chart-tip");
  const crosshair = figure.querySelector(".crosshair");
  const dots = [...figure.querySelectorAll(".dot")];
  const hits = [...figure.querySelectorAll(".hit")];

  function show(index) {
    const hit = hits[index];
    const x = Number(hit.dataset.x);
    const y = Number(hit.dataset.y);
    crosshair.setAttribute("x1", x);
    crosshair.setAttribute("x2", x);
    crosshair.hidden = false;
    dots.forEach((dot, i) => dot.classList.toggle("on", i === index));
    tip.querySelector(".tip-value").textContent = hit.dataset.value;
    tip.querySelector(".tip-title").textContent = hit.dataset.title;
    tip.querySelector(".tip-detail").textContent = hit.dataset.detail;
    tip.hidden = false;
    // SVG 좌표를 화면 좌표로 바꿔서 점 위에 띄운다. 오른쪽 끝에서는 왼쪽으로 붙인다
    const box = svg.getBoundingClientRect();
    const scale = box.width / svg.viewBox.baseVal.width;
    const left = x * scale;
    tip.style.top = `${y * scale - 12}px`;
    tip.style.left = `${left}px`;
    tip.classList.toggle("flip", left > box.width * 0.7);
    // 점이 위쪽 끝 가까이 있으면 설명 상자가 그래프 밖으로 잘리지 않게 아래에 띄운다
    tip.classList.toggle("below", y * scale < 70);
  }

  function hide() {
    crosshair.hidden = true;
    tip.hidden = true;
    dots.forEach((dot) => dot.classList.remove("on"));
  }

  hits.forEach((hit, index) => {
    hit.addEventListener("pointerenter", () => show(index));
    hit.addEventListener("focus", () => show(index));
    hit.addEventListener("blur", hide);
  });
  svg.addEventListener("pointerleave", hide);
}
