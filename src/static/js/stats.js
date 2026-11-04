// 2026-11-04 - 스마트보카 - 통계 화면 (학습 완료 수, 목표 달성률, 오늘 학습, 시험 정답률, 보고서 기본 기간) (FR-09, FR-10)
// 파일 위치: src/static/js/stats.js

function formatPercent(value) {
  return value === null ? "-" : `${value.toFixed(1)}%`;
}

async function loadStats() {
  const stats = await api("/api/stats");
  document.getElementById("stat-learned").textContent = `${stats.learned_total} / ${stats.total}개`;
  document.getElementById("stat-achievement").textContent = formatPercent(stats.achievement_rate);
  document.getElementById("stat-today").textContent = `${stats.learned_today} / ${stats.target}개`;
  document.getElementById("stat-quiz").textContent =
    stats.quiz_count === 0 ? "-" : `${formatPercent(stats.quiz_rate)} (${stats.quiz_correct}/${stats.quiz_count})`;

  // 보고서 기간의 기본값: 시작일은 학습 시작일, 종료일은 오늘
  const form = document.getElementById("report-form");
  const today = new Date();
  const todayText = [
    today.getFullYear(),
    String(today.getMonth() + 1).padStart(2, "0"),
    String(today.getDate()).padStart(2, "0"),
  ].join("-");
  form.elements.start.value = stats.start_date;
  form.elements.end.value = todayText;
}

loadStats().catch(() => {});
