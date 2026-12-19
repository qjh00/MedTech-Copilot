# -*- coding: utf-8 -*-
"""MedTech Copilot 用户管理服务（iter-v3.2 新增）。

参考 DataPilot account_service.py 的设计，MVP 简化：
- 用户不删除，只停用/启用（BR-129）
- 停用即吊销该用户所有会话（SEC-013）
- 重置密码 → must_change_password=1 + 吊销会话
- 无"最后一个管理员保护"/"自我保护"（MVP）
"""
from __future__ import annotations

import sqlite3
import secrets
from typing import Optional

from app.svc import auth_svc


class UserError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


# ================================================================
# 内部辅助
# ================================================================

def _now_iso() -> str:
    from app.svc.auth_svc import _now_iso
    return _now_iso()


def _public_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "status": row["status"],
        "must_change_password": bool(row["must_change_password"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


# ================================================================
# 公开 API
# ================================================================

def list_users(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM users ORDER BY created_at ASC"
    ).fetchall()
    return [_public_row(r) for r in rows]


def get_user_by_username(conn: sqlite3.Connection, username: str) -> Optional[dict]:
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    return _public_row(row) if row else None


def get_user_by_id(conn: sqlite3.Connection, user_id: str) -> Optional[dict]:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _public_row(row) if row else None


def bootstrap_first_admin(conn: sqlite3.Connection) -> Optional[dict]:
    """首次初始化：空 users 表 → 自动创建 admin/admin。幂等。"""
    existing = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    if existing > 0:
        return None
    h, salt = auth_svc.hash_password("admin")
    uid = secrets.token_hex(8)
    conn.execute(
        """INSERT INTO users (id, username, password_hash, salt, role, status,
                              must_change_password, created_at, updated_at)
           VALUES (?, ?, ?, ?, 'admin', 'active', 1, ?, ?)""",
        (uid, "admin", h, salt, _now_iso(), _now_iso()),
    )
    conn.commit()
    return get_user_by_id(conn, uid)


def create_user(conn: sqlite3.Connection, username: str, password: str, role: str) -> dict:
    if not username or len(username) < 3:
        raise UserError("USERNAME_TOO_SHORT", "用户名至少 3 字符")
    if len(username) > 32:
        raise UserError("USERNAME_TOO_LONG", "用户名最多 32 字符")
    if not all(c.isalnum() or c in "._-" for c in username):
        raise UserError("USERNAME_INVALID", "用户名只能包含字母、数字、点、下划线、连字符")
    if role not in auth_svc.ROLES:
        raise UserError("ROLE_INVALID", f"角色必须是 {auth_svc.ROLES} 之一")
    if len(password) < auth_svc.MIN_PASSWORD_LEN:
        raise UserError("PASSWORD_TOO_SHORT", f"密码至少 {auth_svc.MIN_PASSWORD_LEN} 字符")
    if get_user_by_username(conn, username):
        raise UserError("USERNAME_TAKEN", "用户名已存在", http_status=409)
    h, salt = auth_svc.hash_password(password)
    uid = secrets.token_hex(8)
    conn.execute(
        """INSERT INTO users (id, username, password_hash, salt, role, status,
                              must_change_password, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, 'active', 1, ?, ?)""",
        (uid, username, h, salt, role, _now_iso(), _now_iso()),
    )
    conn.commit()
    return get_user_by_id(conn, uid)


def update_role(conn: sqlite3.Connection, user_id: str, new_role: str) -> dict:
    if new_role not in auth_svc.ROLES:
        raise UserError("ROLE_INVALID", f"角色必须是 {auth_svc.ROLES} 之一")
    user = get_user_by_id(conn, user_id)
    if not user:
        raise UserError("USER_NOT_FOUND", "用户不存在", http_status=404)
    conn.execute(
        "UPDATE users SET role = ?, updated_at = ? WHERE id = ?",
        (new_role, _now_iso(), user_id),
    )
    conn.commit()
    return get_user_by_id(conn, user_id)


def disable_user(conn: sqlite3.Connection, user_id: str) -> dict:
    user = get_user_by_id(conn, user_id)
    if not user:
        raise UserError("USER_NOT_FOUND", "用户不存在", http_status=404)
    conn.execute(
        "UPDATE users SET status = 'disabled', updated_at = ? WHERE id = ?",
        (_now_iso(), user_id),
    )
    # SEC-013：停用即吊销所有会话
    auth_svc.revoke_all_for_user(conn, user_id)
    conn.commit()
    return get_user_by_id(conn, user_id)


def enable_user(conn: sqlite3.Connection, user_id: str) -> dict:
    user = get_user_by_id(conn, user_id)
    if not user:
        raise UserError("USER_NOT_FOUND", "用户不存在", http_status=404)
    conn.execute(
        "UPDATE users SET status = 'active', updated_at = ? WHERE id = ?",
        (_now_iso(), user_id),
    )
    conn.commit()
    return get_user_by_id(conn, user_id)


def reset_password(conn: sqlite3.Connection, user_id: str, new_password: str) -> dict:
    if len(new_password) < auth_svc.MIN_PASSWORD_LEN:
        raise UserError("PASSWORD_TOO_SHORT", f"密码至少 {auth_svc.MIN_PASSWORD_LEN} 字符")
    user = get_user_by_id(conn, user_id)
    if not user:
        raise UserError("USER_NOT_FOUND", "用户不存在", http_status=404)
    h, salt = auth_svc.hash_password(new_password)
    conn.execute(
        """UPDATE users SET password_hash = ?, salt = ?, must_change_password = 1, updated_at = ?
           WHERE id = ?""",
        (h, salt, _now_iso(), user_id),
    )
    auth_svc.revoke_all_for_user(conn, user_id)
    conn.commit()
    return get_user_by_id(conn, user_id)


def change_own_password(conn: sqlite3.Connection, user_id: str, old_password: str,
                        new_password: str) -> None:
    """用户修改自己的密码。"""
    if len(new_password) < auth_svc.MIN_PASSWORD_LEN:
        raise UserError("PASSWORD_TOO_SHORT", f"密码至少 {auth_svc.MIN_PASSWORD_LEN} 字符")
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise UserError("USER_NOT_FOUND", "用户不存在", http_status=404)
    if not auth_svc.verify_password(old_password, row["password_hash"], row["salt"]):
        raise UserError("OLD_PASSWORD_WRONG", "原密码错误")
    if old_password == new_password:
        raise UserError("SAME_PASSWORD", "新密码不能与旧密码相同")
    h, salt = auth_svc.hash_password(new_password)
    conn.execute(
        """UPDATE users SET password_hash = ?, salt = ?, must_change_password = 0, updated_at = ?
           WHERE id = ?""",
        (h, salt, _now_iso(), user_id),
    )
    auth_svc.revoke_all_for_user(conn, user_id)
    conn.commit()
