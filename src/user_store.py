#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-13 - 스마트보카 - 사용자 계정 파일(users.json) 읽기·쓰기, 비밀번호 해시, 사용자별 데이터 폴더
# 2026-12-02 - 계정 저장소를 users.json에서 SQLite users 테이블로 전환 (VOCA-NFR-002, VOCA-FR-041~043)
# 파일 위치: src/user_store.py
#
# 비밀번호는 원문을 저장하지 않고 werkzeug의 해시(scrypt/pbkdf2)만 저장한다.
# 화면에 넘기는 사용자 정보(PUBLIC_COLUMNS)에는 해시를 넣지 않는다.

from __future__ import annotations

import re
import secrets
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

from config import now, now_text, secret_key_from_env
from db import Database

ROLE_ADMIN = "admin"
ROLE_USER = "user"
ROLES = (ROLE_ADMIN, ROLE_USER)
USERNAME_PATTERN = re.compile(r"^[a-z0-9_]{3,20}$")
PASSWORD_MIN_LENGTH = 6
PUBLIC_COLUMNS = "id, username, display_name, role, is_public, created_at, avatar_color, avatar_text, bio"
# 2026-12-08: 프로필 꾸미기. 아바타 색 이름 → 화면 색은 style.css의 .av-<이름>
AVATAR_COLORS = ("lime", "pink", "purple", "orange", "sky", "yellow")
AVATAR_TEXT_MAX = 2   # 아바타 안에 넣는 글자 (비우면 이름 첫 글자)
BIO_MAX = 40          # 한 줄 소개
# 2026-12-08: 비밀번호 초기화 요청 코드 (헷갈리는 0·O·1·I·L은 뺐다)
RESET_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
RESET_CODE_LENGTH = 6
RESET_VALID_HOURS = 24
RESET_MAX_ATTEMPTS = 5


class UserError(ValueError):
    """화면에 그대로 보여 줄 수 있는 계정 오류."""


class UserStore:
    """users 테이블. 사용자를 지우면 그 사람의 진도·이력 행도 함께 지워진다 (ON DELETE CASCADE).

    reports_dir: 사용자별 보고서 PDF를 만들 폴더의 상위 폴더 (DATA_DIR/reports).
    """

    def __init__(self, db: Database, reports_dir: Path | str) -> None:
        self.db = db
        self.reports_dir = Path(reports_dir)

    # --- 조회 ---

    def list_users(self) -> list[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(f"SELECT {PUBLIC_COLUMNS} FROM users ORDER BY id").fetchall()
        return [dict(row) for row in rows]

    def get(self, username: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute(f"SELECT {PUBLIC_COLUMNS} FROM users WHERE username = ?", (username,)).fetchone()
        return dict(row) if row else None

    def has_users(self) -> bool:
        with self.db.connect() as conn:
            return conn.execute("SELECT EXISTS (SELECT 1 FROM users)").fetchone()[0] == 1

    def admin_count(self) -> int:
        with self.db.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM users WHERE role = ?", (ROLE_ADMIN,)).fetchone()[0]

    def report_dir(self, username: str) -> Path:
        """사용자 한 명의 보고서 폴더 (DATA_DIR/reports/<아이디>/)."""
        if not USERNAME_PATTERN.match(username):
            raise UserError("아이디 형식이 올바르지 않습니다.")
        return self.reports_dir / username

    # --- 변경 ---

    def create(self, username: str, password: str, display_name: str = "", role: str = ROLE_USER) -> dict:
        username = normalize_username(username)
        check_password(password)
        if role not in ROLES:
            raise UserError("역할이 올바르지 않습니다.")
        try:
            with self.db.connect() as conn:
                conn.execute(
                    "INSERT INTO users (username, display_name, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
                    (username, display_name.strip()[:30] or username, generate_password_hash(password), role, now_text()),
                )
        except sqlite3.IntegrityError as error:
            raise UserError("이미 쓰고 있는 아이디입니다.") from error
        return self.get(username)

    def authenticate(self, username: str, password: str) -> dict | None:
        """아이디와 비밀번호가 맞으면 사용자를, 틀리면 None을 돌려준다. 어느 쪽이 틀렸는지는 알려 주지 않는다."""
        username = username.strip().lower()
        with self.db.connect() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE username = ?", (username,)).fetchone()
        if row is None or not check_password_hash(row["password_hash"], password):
            return None
        return self.get(username)

    def update(self, username: str, *, display_name: str | None = None, role: str | None = None) -> dict:
        with self.db.connect() as conn:
            user = _find(conn, username)
            if display_name is not None:
                conn.execute(
                    "UPDATE users SET display_name = ? WHERE id = ?", (display_name.strip()[:30] or username, user["id"])
                )
            if role is not None:
                if role not in ROLES:
                    raise UserError("역할이 올바르지 않습니다.")
                if user["role"] == ROLE_ADMIN and role != ROLE_ADMIN and _admins(conn) <= 1:
                    raise UserError("관리자가 한 명은 있어야 합니다.")
                conn.execute("UPDATE users SET role = ? WHERE id = ?", (role, user["id"]))
        return self.get(username)

    def update_profile(self, username: str, *, display_name: str, avatar_color: str, avatar_text: str, bio: str) -> dict:
        """프로필(이름, 아바타 색·글자, 한 줄 소개)을 한 번에 저장한다. 글자 수는 잘라서 맞춘다."""
        if avatar_color not in AVATAR_COLORS:
            raise UserError("아바타 색이 올바르지 않습니다.")
        with self.db.connect() as conn:
            user = _find(conn, username)
            conn.execute(
                "UPDATE users SET display_name = ?, avatar_color = ?, avatar_text = ?, bio = ? WHERE id = ?",
                (display_name.strip()[:30] or username, avatar_color, avatar_text.strip()[:AVATAR_TEXT_MAX],
                 " ".join(bio.split())[:BIO_MAX], user["id"]),
            )
        return self.get(username)

    def set_public(self, username: str, public: bool) -> dict:
        """다른 계정에 내 학습 현황을 보여 줄지 정한다 (VOCA-FR-052)."""
        with self.db.connect() as conn:
            user = _find(conn, username)
            conn.execute("UPDATE users SET is_public = ? WHERE id = ?", (int(bool(public)), user["id"]))
        return self.get(username)

    def change_password(self, username: str, current: str, new: str) -> None:
        with self.db.connect() as conn:
            user = _find(conn, username)
            if not check_password_hash(user["password_hash"], current):
                raise UserError("지금 비밀번호가 맞지 않습니다.")
            check_password(new)
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), user["id"]))

    def reset_password(self, username: str) -> str:
        """관리자용: 임시 비밀번호를 만들어 저장하고, 그 원문을 한 번만 돌려준다."""
        temporary = secrets.token_urlsafe(6)
        with self.db.connect() as conn:
            user = _find(conn, username)
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(temporary), user["id"]))
        return temporary

    # --- 비밀번호 초기화 요청 (2026-12-08, 요청 코드 방식) ---
    # 1) 사용자가 요청하면 요청 코드(6자)를 한 번 보여 준다. DB에는 코드의 해시만 둔다.
    # 2) 관리자가 승인한다 (관리자는 새 비밀번호도 코드도 모른다).
    # 3) 사용자가 아이디 + 코드로 새 비밀번호를 직접 정한다. 승인 후 RESET_VALID_HOURS 안에, 한 번만.
    #    코드를 RESET_MAX_ATTEMPTS번 틀리면 요청이 닫혀서 다시 요청해야 한다.
    # 처리 안 된 요청(handled_at IS NULL)은 사람마다 하나. 다시 요청하면 새 코드로 바뀌고 승인도 처음부터.

    def request_reset(self, username: str) -> str:
        """초기화를 요청하고 요청 코드 원문을 돌려준다 (화면에 한 번만 보여 줄 것)."""
        code = "".join(secrets.choice(RESET_CODE_ALPHABET) for _ in range(RESET_CODE_LENGTH))
        with self.db.connect() as conn:
            user = _find(conn, username)
            conn.execute(
                "UPDATE password_reset_requests SET handled_at = ? WHERE user_id = ? AND handled_at IS NULL",
                (now_text(), user["id"]),
            )
            conn.execute(
                "INSERT INTO password_reset_requests (user_id, created_at, code_hash) VALUES (?, ?, ?)",
                (user["id"], now_text(), generate_password_hash(code)),
            )
        return code

    def reset_status(self, username: str) -> str | None:
        """처리 안 된 요청의 상태: None(없음) / 'pending'(승인 대기) / 'approved'(승인됨, 아직 유효) / 'expired'."""
        with self.db.connect() as conn:
            row = _open_request(conn, username)
        if row is None:
            return None
        if row["approved_at"] is None:
            return "pending"
        return "approved" if _approval_valid(row["approved_at"]) else "expired"

    def pending_resets(self) -> list[dict]:
        """관리자 화면에 보여 줄, 아직 처리 안 된 요청 (오래된 순). status: pending / approved / expired."""
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT u.username, u.display_name, r.created_at, r.approved_at FROM password_reset_requests r"
                " JOIN users u ON u.id = r.user_id WHERE r.handled_at IS NULL ORDER BY r.created_at, r.id"
            ).fetchall()
        result = []
        for row in rows:
            status = "pending" if row["approved_at"] is None else ("approved" if _approval_valid(row["approved_at"]) else "expired")
            result.append({**dict(row), "status": status})
        return result

    def approve_reset(self, username: str) -> None:
        """관리자 승인. 승인한 때부터 RESET_VALID_HOURS 동안 사용자가 새 비밀번호를 정할 수 있다."""
        with self.db.connect() as conn:
            row = _open_request(conn, username)
            if row is None:
                raise UserError("처리할 초기화 요청이 없습니다.")
            conn.execute("UPDATE password_reset_requests SET approved_at = ? WHERE id = ?", (now_text(), row["id"]))

    def complete_reset(self, username: str, code: str | None, new_password: str) -> None:
        """승인된 요청으로 새 비밀번호를 정한다. code가 None이면 로그인한 본인(내 계정 화면)이라 코드 확인을 건너뛴다."""
        check_password(new_password)
        with self.db.connect() as conn:
            row = _open_request(conn, username) if username else None
            if row is None:
                raise UserError("아이디나 요청 코드가 맞지 않아요.")
            if code is not None and not check_password_hash(row["code_hash"], code.strip().upper()):
                attempts = row["attempts"] + 1
                closed = now_text() if attempts >= RESET_MAX_ATTEMPTS else None
                conn.execute("UPDATE password_reset_requests SET attempts = ?, handled_at = ? WHERE id = ?",
                             (attempts, closed, row["id"]))
                # 여기서 바로 예외를 던지면 connect()가 되돌려서(rollback) 틀린 횟수가 저장되지 않는다.
                # 그래서 메시지만 정해 두고, 블록을 정상으로 빠져나가 저장한 뒤에 던진다
                wrong_code = (f"요청 코드를 {RESET_MAX_ATTEMPTS}번 틀려서 요청이 닫혔어요. 다시 요청해 주세요." if closed
                              else "아이디나 요청 코드가 맞지 않아요.")
            else:
                wrong_code = None
        if wrong_code:
            raise UserError(wrong_code)
        with self.db.connect() as conn:
            row = _open_request(conn, username)
            if row is None:
                raise UserError("아이디나 요청 코드가 맞지 않아요.")
            if row["approved_at"] is None:
                raise UserError("아직 관리자가 승인하지 않았어요. 승인된 뒤에 다시 해 주세요.")
            if not _approval_valid(row["approved_at"]):
                raise UserError(f"승인한 지 {RESET_VALID_HOURS}시간이 지나 요청이 만료됐어요. 다시 요청해 주세요.")
            stamp = now_text()
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new_password), row["user_id"]))
            conn.execute("UPDATE password_reset_requests SET used_at = ?, handled_at = ? WHERE id = ?", (stamp, stamp, row["id"]))

    def close_reset_requests(self, username: str) -> None:
        """그 사람의 처리 안 된 요청을 닫는다 (관리자가 닫거나, 임시 비밀번호로 직접 초기화했을 때)."""
        with self.db.connect() as conn:
            user = _find(conn, username)
            conn.execute(
                "UPDATE password_reset_requests SET handled_at = ? WHERE user_id = ? AND handled_at IS NULL",
                (now_text(), user["id"]),
            )

    def delete(self, username: str) -> None:
        """계정과 그 사람의 기록(모든 테이블의 행, 보고서 폴더)을 지운다. 마지막 관리자는 지울 수 없다."""
        with self.db.connect() as conn:
            user = _find(conn, username)
            if user["role"] == ROLE_ADMIN and _admins(conn) <= 1:
                raise UserError("마지막 관리자는 지울 수 없습니다.")
            conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))
        folder = self.report_dir(username)
        if folder.exists():
            shutil.rmtree(folder)


# --- 도우미 ---


def normalize_username(username: str) -> str:
    username = username.strip().lower()
    if not USERNAME_PATTERN.match(username):
        raise UserError("아이디는 영어 소문자, 숫자, 밑줄(_)로 3~20자여야 합니다.")
    return username


def _open_request(conn: sqlite3.Connection, username: str):
    """그 사람의 처리 안 된 초기화 요청 한 줄 (없으면 None)."""
    return conn.execute(
        "SELECT r.* FROM password_reset_requests r JOIN users u ON u.id = r.user_id"
        " WHERE u.username = ? AND r.handled_at IS NULL ORDER BY r.id DESC LIMIT 1",
        (username.strip().lower(),),
    ).fetchone()


def _approval_valid(approved_at: str) -> bool:
    """승인 시각부터 RESET_VALID_HOURS가 지나지 않았는지."""
    return now() - datetime.fromisoformat(approved_at) < timedelta(hours=RESET_VALID_HOURS)


def check_password(password: str) -> None:
    if len(password) < PASSWORD_MIN_LENGTH:
        raise UserError(f"비밀번호는 {PASSWORD_MIN_LENGTH}자 이상이어야 합니다.")


def load_secret_key(path: Path | str) -> str:
    """세션 서명용 비밀키. 환경변수 SECRET_KEY(또는 SMARTVOCA_SECRET_KEY)가 있으면 쓰고, 없으면 파일에 만들어 두고 계속 쓴다.

    2026-12-02: 과제 서버 규칙(VOCA-NFR-004)에 맞춰 SECRET_KEY를 먼저 본다. 파일은 로컬 실행용 대체 수단이다.
    """
    from_env = secret_key_from_env()
    if from_env:
        return from_env
    file_path = Path(path)
    if file_path.exists():
        return file_path.read_text(encoding="utf-8").strip()
    file_path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_hex(32)
    file_path.write_text(key, encoding="utf-8")
    return key


def _find(conn: sqlite3.Connection, username: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if row is None:
        raise UserError("없는 사용자입니다.")
    return row


def _admins(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM users WHERE role = ?", (ROLE_ADMIN,)).fetchone()[0]
