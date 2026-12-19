# -*- coding: utf-8 -*-
"""MedTech Copilot 认证 API（iter-v3.2 新增）。

路由：
  POST /api/auth/login          {username, password} → {token, expires_at, user}
  POST /api/auth/logout          (header: Authorization: Bearer <token>) → 200
  GET  /api/auth/me              (header: Authorization: Bearer <token>) → 当前用户
  POST /api/auth/change-password {old_password, new_password} → 200

错误一律返回 {"ok": false, "error": {"code": ..., "message": ...}} + HTTP 200，
与其他路由风格一致（前端统一看 ok 字段判成败）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

from app.svc import auth_svc, user_svc

router = APIRouter(prefix="/api/auth", tags=["auth"])


# ================================================================
# 请求体
# ================================================================

class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str
    password: str


class ChangePasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    old_password: str
    new_password: str


# ================================================================
# 辅助：从 Authorization 头解析 token
# ================================================================

def _token_from_auth_header(request: Request) -> str | None:
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if not auth:
        return None
    parts = auth.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1]


def resolve_legacy_actor(conn, request: Request, default_actor: str = "admin"):
    """解析请求做者：区分“无 Authorization 头”与“带了但无效”。

    返回 ``(actor, authenticated)`` 或 ``None``：
    - 无 Authorization 头：沿用 O-02 旧调用兼容，返回 ``(default_actor, False)``；
    - Authorization 头存在且 token 有效：返回 ``(username, True)``；
    - Authorization 头存在但格式非法/token 无效或被吊销：返回 ``None``，
      调用方必须返回 NOT_AUTHORIZED，不得回退为 legacy admin。
    """
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if not auth:
        return default_actor, False
    token = _token_from_auth_header(request)
    user = auth_svc.validate_session(conn, token) if token else None
    if not user:
        return None
    return user["username"], True


def _current_user(request: Request):
    """FastAPI Depends：从 token 拿到当前用户 dict。"""
    token = _token_from_auth_header(request)
    if not token:
        return None
    conn = request.app.state.db()
    return auth_svc.validate_session(conn, token)


# ================================================================
# 路由
# ================================================================

@router.post("/login")
def api_login(body: LoginBody, request: Request):
    conn = request.app.state.db()
    try:
        return auth_svc.login(conn, body.username.strip(), body.password)
    except auth_svc.AuthError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}}


@router.post("/logout")
def api_logout(request: Request):
    token = _token_from_auth_header(request)
    if token:
        conn = request.app.state.db()
        auth_svc.logout(conn, token)
    return {"ok": True}


@router.get("/me")
def api_me(user=Depends(_current_user)):
    if not user:
        return {"ok": False, "error": {"code": "NOT_AUTHORIZED", "message": "请先登录"}}
    return {"ok": True, "user": user}


@router.post("/change-password")
def api_change_password(body: ChangePasswordBody, request: Request, user=Depends(_current_user)):
    if not user:
        return {"ok": False, "error": {"code": "NOT_AUTHORIZED", "message": "请先登录"}}
    conn = request.app.state.db()
    try:
        user_svc.change_own_password(conn, user["id"], body.old_password, body.new_password)
        return {"ok": True}
    except user_svc.UserError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}}
