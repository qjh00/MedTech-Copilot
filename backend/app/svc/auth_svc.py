# -*- coding: utf-8 -*-
"""MedTech Copilot 认证服务（iter-v3.2 新增）。

与 DataPilot 完整方案的差异（MVP 简化）：
- 用 bearer token + localStorage（前后端同源，够用），不搞 HttpOnly cookie
- 不做失败计数/账号锁定/审计（内部系统）
- 会话存在 user_sessions 表，token 用 SHA-256 存哈希，8 小时 TTL
- 密码用 scrypt（和 DataPilot 一致），但简化调用

依赖表：users, user_sessions（由 db/migrate.py 确保存在）
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

MIN_PASSWORD_LEN = 8
DEFAULT_SESSION_TTL_HOURS = 8
ROLES = ("admin", "engineer", "viewer")  # 售后管理员 / 售后工程师 / 只读


# ================================================================
# 密码哈希（scrypt）
# ================================================================

def hash_password(password: str) -> tuple[str, str]:
    """返回 (hash, salt)，scrypt 参数 N=2**14, r=8, p=1（平衡安全 vs 内存）。"""
    salt = secrets.token_hex(16)
    h = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt),
                       n=16384, r=8, p=1, dklen=32)
    return h.hex(), salt


def verify_password(password: str, hash_hex: str, salt_hex: str) -> bool:
    h = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex),
                       n=16384, r=8, p=1, dklen=32)
    return hmac.compare_digest(h.hex(), hash_hex)


# ================================================================
# 会话 token
# ================================================================

def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _expires_iso() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=DEFAULT_SESSION_TTL_HOURS)) \
        .strftime("%Y-%m-%d %H:%M:%S")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_session(conn: sqlite3.Connection, user_id: str) -> tuple[str, str]:
    """签发新会话。返回 (token, expires_at)。"""
    token = secrets.token_urlsafe(48)
    token_hash = _hash_token(token)
    expires_at = _expires_iso()
    conn.execute(
        """INSERT INTO user_sessions (id, user_id, token_hash, expires_at, created_at, last_seen_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (secrets.token_hex(8), user_id, token_hash, expires_at, _now_iso(), _now_iso()),
    )
    conn.commit()
    return token, expires_at


def validate_session(conn: sqlite3.Connection, token: str) -> Optional[dict]:
    """返回用户 dict（id, username, role, status）或 None（无效/过期/吊销）。"""
    if not token:
        return None
    token_hash = _hash_token(token)
    row = conn.execute(
        """SELECT s.expires_at, s.revoked_at, u.id, u.username, u.role, u.status
           FROM user_sessions s JOIN users u ON u.id = s.user_id
           WHERE s.token_hash = ?""",
        (token_hash,),
    ).fetchone()
    if not row:
        return None
    if row["revoked_at"]:
        return None
    if row["expires_at"] < _now_iso():
        return None
    if row["status"] != "active":
        return None
    # 更新 last_seen
    conn.execute(
        "UPDATE user_sessions SET last_seen_at = ? WHERE token_hash = ?",
        (_now_iso(), token_hash),
    )
    conn.commit()
    return dict(row)


def revoke_session(conn: sqlite3.Connection, token: str) -> None:
    token_hash = _hash_token(token)
    conn.execute(
        "UPDATE user_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
        (_now_iso(), token_hash),
    )
    conn.commit()


def revoke_all_for_user(conn: sqlite3.Connection, user_id: str) -> None:
    conn.execute(
        "UPDATE user_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
        (_now_iso(), user_id),
    )
    conn.commit()


# ================================================================
# 登录 / 登出
# ================================================================

class AuthError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 401):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def login(conn: sqlite3.Connection, username: str, password: str) -> dict:
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    # 防枚举：用户不存在也走一遍 dummy verify
    if not row:
        dummy_hash, dummy_salt = hash_password("x" * MIN_PASSWORD_LEN)
        verify_password(password, dummy_hash, dummy_salt)
        raise AuthError("INVALID_CREDENTIALS", "用户名或密码错误")
    if row["status"] != "active":
        raise AuthError("USER_DISABLED", "账号已停用", http_status=403)
    if not verify_password(password, row["password_hash"], row["salt"]):
        raise AuthError("INVALID_CREDENTIALS", "用户名或密码错误")
    token, expires_at = issue_session(conn, row["id"])
    return {
        "token": token,
        "expires_at": expires_at,
        "user": {
            "id": row["id"],
            "username": row["username"],
            "role": row["role"],
        },
    }


def logout(conn: sqlite3.Connection, token: str) -> None:
    revoke_session(conn, token)
