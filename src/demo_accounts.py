#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - 스마트보카 - 시연용 계정 자동 생성 (과제 '로그인 구현 시' 규칙, VOCA-FR-041~043, VOCA-FR-051~053, ADR-20)
# 파일 위치: src/demo_accounts.py
#
# 앱이 시작될 때 계정이 없으면 만든다 (빈 DB에서도 시연할 수 있게).
# 2026-12-02: 계정이 이미 있으면 아래 표의 비밀번호·역할·공개 상태로 다시 맞춘다. 비밀번호를 바꾼 뒤에도 기존 DB에 바로 반영되게.
# 리포에는 비밀번호 원문을 넣지 않고 werkzeug 해시만 둔다 (과제 규칙: 비밀번호를 코드·리포에 넣지 않는다).
# 원문은 제출 폼의 '시연용 계정' 칸에만 적는다. 비밀번호를 바꾸려면 새 해시로 이 표를 고친다.
# 두 계정은 이력을 공개한 상태로 만들어서 순위표에서 서로의 학습 현황을 볼 수 있다.
# 2026-12-02: 사용자 요청으로 시연 계정 비밀번호를 바꿨다 (demo1 관리자, demo2 학생).

from __future__ import annotations

from config import now_text
from db import Database
from user_store import ROLE_ADMIN, ROLE_USER

# (아이디, 화면 이름, 역할, 비밀번호 해시)
# demo1은 관리자: 단어 등록·일괄 등록(VOCA-FR-001~004)은 관리자 기능이라 시연에 필요하다 (작업계획 D-1)
DEMO_ACCOUNTS = (
    ("demo1", "시연 관리자", ROLE_ADMIN, "scrypt:32768:8:1$kx48HVaioHE1T2Uq$0a6daccbdf7c3940837f972c0866b3c966992770beb1bb6cec99942d35305cb3e6935eb2d930b9f16bc8fd06ff46bcea61a9703af2a06ffea93d0b42d2242cb7"),
    ("demo2", "시연 학생", ROLE_USER, "scrypt:32768:8:1$5WOyS1P9Yi1cPod8$cb92ebec970a63838542215e19a63c24982d0f68a353efbb6ff8bf40baf7fc7be9bd2aec7f69f3414207679aba71bae73ae7500ab08f068945441f071cb68c7a"),
)


def ensure_demo_accounts(db: Database) -> list[str]:
    """시연용 계정을 표대로 맞춘다. 없으면 만들고, 있으면 비밀번호·역할·공개 상태를 표의 값으로 되돌린다.

    새로 만든 아이디를 돌려준다. 시연 계정의 학습 기록은 건드리지 않는다.
    """
    created = []
    with db.connect() as conn:
        for username, display_name, role, password_hash in DEMO_ACCOUNTS:
            exists = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
            if exists:
                conn.execute(
                    "UPDATE users SET password_hash = ?, role = ?, is_public = 1 WHERE username = ?",
                    (password_hash, role, username),
                )
                continue
            conn.execute(
                "INSERT INTO users (username, display_name, password_hash, role, is_public, created_at)"
                " VALUES (?, ?, ?, ?, 1, ?)",
                (username, display_name, password_hash, role, now_text()),
            )
            created.append(username)
    return created
