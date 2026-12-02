#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - 스마트보카 - 시연용 계정 자동 생성 (과제 '로그인 구현 시' 규칙, VOCA-FR-041~043, VOCA-FR-051~053, ADR-20)
# 파일 위치: src/demo_accounts.py
#
# 앱이 시작될 때 계정이 없으면 만든다 (빈 DB에서도 시연할 수 있게).
# 리포에는 비밀번호 원문을 넣지 않고 werkzeug 해시만 둔다 (과제 규칙: 비밀번호를 코드·리포에 넣지 않는다).
# 원문은 제출 폼의 '시연용 계정' 칸에만 적는다. 비밀번호를 바꾸려면 새 해시로 이 표를 고친다.
# 두 계정은 이력을 공개한 상태로 만들어서 순위표에서 서로의 학습 현황을 볼 수 있다.

from __future__ import annotations

from config import now_text
from db import Database
from user_store import ROLE_ADMIN, ROLE_USER

# (아이디, 화면 이름, 역할, 비밀번호 해시)
# demo1은 관리자: 단어 등록·일괄 등록(VOCA-FR-001~004)은 관리자 기능이라 시연에 필요하다 (작업계획 D-1)
DEMO_ACCOUNTS = (
    ("demo1", "시연 관리자", ROLE_ADMIN, "scrypt:32768:8:1$88auLRkTmb2PzlUC$3163270252457abd5b08d25c171969a7ff6fb96a033e3c5c4c29de98e0bf7acd6e10b20ce16d69e56194f6d437ad79c7c62c65a658663b0bf7cc427134d2a7f6"),
    ("demo2", "시연 학생", ROLE_USER, "scrypt:32768:8:1$GQwo9QQzM2lcCfSw$6fe6fe9ffd496b8c7eeaee731ecbe5c478cf5b155e23de697cfcdf3eb7443d5b4ee5583282e9611492c6d76f49f8a865a00d0fac649f1671e19d82728a984779"),
)


def ensure_demo_accounts(db: Database) -> list[str]:
    """시연용 계정 중 없는 것을 만든다. 만든 아이디를 돌려준다. 이미 있으면 (비밀번호를 바꿨어도) 건드리지 않는다."""
    created = []
    with db.connect() as conn:
        for username, display_name, role, password_hash in DEMO_ACCOUNTS:
            exists = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
            if exists:
                continue
            conn.execute(
                "INSERT INTO users (username, display_name, password_hash, role, is_public, created_at)"
                " VALUES (?, ?, ?, ?, 1, ?)",
                (username, display_name, password_hash, role, now_text()),
            )
            created.append(username)
    return created
