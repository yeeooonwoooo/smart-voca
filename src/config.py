#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - 스마트보카 - 실행 환경 설정 (환경변수로 데이터 위치·DB 경로·비밀키를 받는다, VOCA-NFR-004/005)
# 파일 위치: src/config.py
#
# 서버(Docker)에서는 Dockerfile이 DATA_DIR=/data, DB_PATH=/data/voca.db를 넣어 주고,
# 학교 서버가 SECRET_KEY를 넣어 준다. 로컬에서 환경변수 없이 실행하면 프로젝트의 data/ 폴더를 쓴다.
# 실행 중에 파일을 쓰는 곳은 DATA_DIR 한 곳뿐이다 (서버 규칙: /data, /tmp 외 쓰기 금지).

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
# 리포에 들어 있는 원본 단어장 (읽기 전용, 처음 실행할 때 DATA_DIR로 복사해서 쓴다)
BUNDLED_BOOK_PATH = PROJECT_ROOT / "data" / "books" / "주요영단어2000.csv"


def data_dir() -> Path:
    """기록을 쓰는 폴더. DATA_DIR > DB_PATH가 든 폴더 > 프로젝트 data/ 순서로 정한다."""
    if os.environ.get("DATA_DIR"):
        return Path(os.environ["DATA_DIR"])
    if os.environ.get("DB_PATH"):
        return Path(os.environ["DB_PATH"]).parent
    return PROJECT_ROOT / "data"


def db_path() -> Path:
    """SQLite 파일 경로. DB_PATH가 없으면 데이터 폴더의 voca.db (2단계 SQLite 전환에서 사용)."""
    if os.environ.get("DB_PATH"):
        return Path(os.environ["DB_PATH"])
    return data_dir() / "voca.db"


def secret_key_from_env() -> str | None:
    """세션 서명용 비밀키. SECRET_KEY(과제 서버 규칙)를 먼저, 예전 이름 SMARTVOCA_SECRET_KEY를 다음으로 본다."""
    return os.environ.get("SECRET_KEY") or os.environ.get("SMARTVOCA_SECRET_KEY") or None
