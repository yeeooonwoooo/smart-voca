#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-13 - 스마트보카 - 사용자 계정 파일(users.json) 읽기·쓰기, 비밀번호 해시, 사용자별 데이터 폴더
# 파일 위치: src/user_store.py
#
# 계정 파일 형태: {"users": [{"username", "display_name", "password_hash", "role", "created_at"}]}
# 비밀번호는 원문을 저장하지 않고 werkzeug의 해시(scrypt/pbkdf2)만 저장한다.

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

from config import secret_key_from_env

ROLE_ADMIN = "admin"
ROLE_USER = "user"
ROLES = (ROLE_ADMIN, ROLE_USER)
USERNAME_PATTERN = re.compile(r"^[a-z0-9_]{3,20}$")
PASSWORD_MIN_LENGTH = 6


class UserError(ValueError):
    """화면에 그대로 보여 줄 수 있는 계정 오류."""


class UserStore:
    def __init__(self, users_path: Path | str, users_dir: Path | str) -> None:
        self.users_path = Path(users_path)
        self.users_dir = Path(users_dir)

    # --- 파일 읽기·쓰기 ---

    def _read(self) -> dict:
        if not self.users_path.exists():
            return {"users": []}
        data = json.loads(self.users_path.read_text(encoding="utf-8"))
        data.setdefault("users", [])
        return data

    def _write(self, data: dict) -> None:
        self.users_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(dir=self.users_path.parent, suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=2)
            os.replace(temp_name, self.users_path)
        except Exception:
            if os.path.exists(temp_name):
                os.remove(temp_name)
            raise

    # --- 조회 ---

    def list_users(self) -> list[dict]:
        return [public(user) for user in self._read()["users"]]

    def get(self, username: str) -> dict | None:
        for user in self._read()["users"]:
            if user["username"] == username:
                return public(user)
        return None

    def has_users(self) -> bool:
        return bool(self._read()["users"])

    def admin_count(self) -> int:
        return sum(1 for user in self._read()["users"] if user["role"] == ROLE_ADMIN)

    def user_dir(self, username: str) -> Path:
        """사용자 한 명의 기록 폴더 (progress.json, history.jsonl, reports/)."""
        if not USERNAME_PATTERN.match(username):
            raise UserError("아이디 형식이 올바르지 않습니다.")
        return self.users_dir / username

    # --- 변경 ---

    def create(self, username: str, password: str, display_name: str = "", role: str = ROLE_USER) -> dict:
        username = normalize_username(username)
        check_password(password)
        if role not in ROLES:
            raise UserError("역할이 올바르지 않습니다.")
        data = self._read()
        if any(user["username"] == username for user in data["users"]):
            raise UserError("이미 쓰고 있는 아이디입니다.")
        user = {
            "username": username,
            "display_name": display_name.strip()[:30] or username,
            "password_hash": generate_password_hash(password),
            "role": role,
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        data["users"].append(user)
        self._write(data)
        self.user_dir(username).mkdir(parents=True, exist_ok=True)
        return public(user)

    def authenticate(self, username: str, password: str) -> dict | None:
        """아이디와 비밀번호가 맞으면 사용자를, 틀리면 None을 돌려준다. 어느 쪽이 틀렸는지는 알려 주지 않는다."""
        username = username.strip().lower()
        for user in self._read()["users"]:
            if user["username"] == username and check_password_hash(user["password_hash"], password):
                return public(user)
        return None

    def update(self, username: str, *, display_name: str | None = None, role: str | None = None) -> dict:
        data = self._read()
        user = _find(data, username)
        if display_name is not None:
            user["display_name"] = display_name.strip()[:30] or username
        if role is not None:
            if role not in ROLES:
                raise UserError("역할이 올바르지 않습니다.")
            if user["role"] == ROLE_ADMIN and role != ROLE_ADMIN and _admins(data) <= 1:
                raise UserError("관리자가 한 명은 있어야 합니다.")
            user["role"] = role
        self._write(data)
        return public(user)

    def change_password(self, username: str, current: str, new: str) -> None:
        data = self._read()
        user = _find(data, username)
        if not check_password_hash(user["password_hash"], current):
            raise UserError("지금 비밀번호가 맞지 않습니다.")
        check_password(new)
        user["password_hash"] = generate_password_hash(new)
        self._write(data)

    def reset_password(self, username: str) -> str:
        """관리자용: 임시 비밀번호를 만들어 저장하고, 그 원문을 한 번만 돌려준다."""
        data = self._read()
        user = _find(data, username)
        temporary = secrets.token_urlsafe(6)
        user["password_hash"] = generate_password_hash(temporary)
        self._write(data)
        return temporary

    def delete(self, username: str) -> None:
        """계정과 그 사람의 기록 폴더를 지운다. 마지막 관리자는 지울 수 없다."""
        data = self._read()
        user = _find(data, username)
        if user["role"] == ROLE_ADMIN and _admins(data) <= 1:
            raise UserError("마지막 관리자는 지울 수 없습니다.")
        data["users"] = [item for item in data["users"] if item["username"] != username]
        self._write(data)
        folder = self.user_dir(username)
        if folder.exists():
            shutil.rmtree(folder)

    def adopt_legacy_records(self, username: str, progress_path: Path, history_path: Path, report_dir: Path) -> list[str]:
        """로그인 도입 전 한 사람용 기록(data/progress.json 등)을 첫 관리자 폴더로 옮긴다. 옮긴 이름을 돌려준다."""
        target = self.user_dir(username)
        target.mkdir(parents=True, exist_ok=True)
        moved = []
        for source, name in ((progress_path, "progress.json"), (history_path, "history.jsonl"), (report_dir, "reports")):
            destination = target / name
            if source.exists() and not destination.exists():
                shutil.move(str(source), str(destination))
                moved.append(name)
        return moved


# --- 도우미 ---


def public(user: dict) -> dict:
    """비밀번호 해시를 뺀 사용자 정보."""
    return {key: value for key, value in user.items() if key != "password_hash"}


def normalize_username(username: str) -> str:
    username = username.strip().lower()
    if not USERNAME_PATTERN.match(username):
        raise UserError("아이디는 영어 소문자, 숫자, 밑줄(_)로 3~20자여야 합니다.")
    return username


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


def _find(data: dict, username: str) -> dict:
    for user in data["users"]:
        if user["username"] == username:
            return user
    raise UserError("없는 사용자입니다.")


def _admins(data: dict) -> int:
    return sum(1 for user in data["users"] if user["role"] == ROLE_ADMIN)
