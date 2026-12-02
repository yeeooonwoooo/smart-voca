#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - 스마트보카 - 정답률 추이 선 그래프의 좌표 계산 (서버에서 계산해 템플릿이 SVG로 그린다, VOCA-FR-032)
# 파일 위치: src/charts.py
#
# 그래프 규칙(데이터 시각화 가이드): 한 계열이라 범례 없음, 선 2px, 점 지름 8px + 바탕색 테두리, 0·50·100% 가는 격자선,
# 값 라벨은 마지막 점에만, 나머지 값은 마우스를 올린 설명 상자와 표로 본다.

from __future__ import annotations

WIDTH = 640
HEIGHT = 220
PAD_LEFT = 44
PAD_RIGHT = 48
PAD_TOP = 16
PAD_BOTTOM = 32


def rate_line(points: list[dict], label_key: str) -> dict | None:
    """정답률(rate, 0~100) 목록을 SVG 좌표로 바꾼다. 점이 없으면 None.

    points: [{"rate": 80, label_key: "2026-12-02", ...}, ...] (왼쪽부터 오래된 순)
    돌려주는 값: 점 좌표, 선·면적 경로, 격자선 위치, x축 라벨(처음·끝), 마지막 점 라벨.
    """
    if not points:
        return None
    plot_w = WIDTH - PAD_LEFT - PAD_RIGHT
    plot_h = HEIGHT - PAD_TOP - PAD_BOTTOM
    count = len(points)
    step = plot_w / (count - 1) if count > 1 else 0

    def x_of(index: int) -> float:
        return round(PAD_LEFT + (index * step if count > 1 else plot_w / 2), 1)

    def y_of(rate: float) -> float:
        return round(PAD_TOP + plot_h * (1 - rate / 100), 1)

    coords = [{**point, "x": x_of(index), "y": y_of(point["rate"]), "label": str(point[label_key])}
              for index, point in enumerate(points)]
    line = " ".join(f"{point['x']},{point['y']}" for point in coords)
    baseline = y_of(0)
    area = f"M{coords[0]['x']},{baseline} L" + " L".join(f"{p['x']},{p['y']}" for p in coords) + f" L{coords[-1]['x']},{baseline} Z"
    # 마우스 위치에서 가장 가까운 점을 찾는 칸: 점 사이의 가운데에서 나눈다
    bands = []
    for index, point in enumerate(coords):
        left = PAD_LEFT if index == 0 else (coords[index - 1]["x"] + point["x"]) / 2
        right = WIDTH - PAD_RIGHT if index == count - 1 else (point["x"] + coords[index + 1]["x"]) / 2
        bands.append({"x": round(left, 1), "w": round(max(right - left, 1), 1)})
    return {
        "width": WIDTH,
        "height": HEIGHT,
        "points": coords,
        "bands": bands,
        "line": line,
        "area": area,
        "grid": [{"y": y_of(rate), "label": f"{rate}%"} for rate in (0, 50, 100)],
        "plot": {"left": PAD_LEFT, "right": WIDTH - PAD_RIGHT, "top": PAD_TOP, "bottom": baseline},
        "x_labels": [coords[0]] if count == 1 else [coords[0], coords[-1]],
        "last": coords[-1],
    }
