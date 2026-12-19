# -*- coding: utf-8 -*-
"""MedTech Copilot 用户管理 API（iter-v3.2 新增，管理员专属）。

路由：
  GET    /api/users                     列表
  POST   /api/users                     创建
  PATCH  /api/users/{user_id}           改角色
  POST   /api/users/{user_id}/disable   停用
  POST   /api/users/{user_id}/enable    启用
  POST   /api/users/{user_id}/reset-password  重置密码
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

from app.api.auth_api import _current_user
from app.svc import user_svc

router = APIRouter(prefix="/api/users", tags=["users"])


# ================================================================
# 请求体
# ================================================================

class CreateUserBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str
    password: str
    role: str = "engineer"


class UpdateRoleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str


class ResetPasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_password: str


# ================================================================
# 辅助：管理员鉴权
# ================================================================

def _require_admin(request: Request, user=Depends(_current_user)):
    if not user:
        return None  # 由路由返回 401
    if user.get("role") != "admin":
        return None  # 由路由返回 403
    return user


# ================================================================
# 路由
# ================================================================

@router.get("")
def api_list_users(request: Request, user=Depends(_require_admin)):
    if not user:
        return {"ok": False, "error": {"code": "FORBIDDEN", "message": "需管理员权限"}}
    conn = request.app.state.db()
    return {"ok": True, "users": user_svc.list_users(conn)}


@router.post("", status_code=201)
def api_create_user(body: CreateUserBody, request: Request, user=Depends(_require_admin)):
    if not user:
        return {"ok": False, "error": {"code": "FORBIDDEN", "message": "需管理员权限"}}
    conn = request.app.state.db()
    try:
        u = user_svc.create_user(conn, body.username.strip(), body.password, body.role)
        return {"ok": True, "user": u}
    except user_svc.UserError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}}


@router.patch("/{user_id}")
def api_update_role(user_id: str, body: UpdateRoleBody, request: Request,
                    user=Depends(_require_admin)):
    if not user:
        return {"ok": False, "error": {"code": "FORBIDDEN", "message": "需管理员权限"}}
    conn = request.app.state.db()
    try:
        u = user_svc.update_role(conn, user_id, body.role)
        return {"ok": True, "user": u}
    except user_svc.UserError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}}


@router.post("/{user_id}/disable")
def api_disable_user(user_id: str, request: Request, user=Depends(_require_admin)):
    if not user:
        return {"ok": False, "error": {"code": "FORBIDDEN", "message": "需管理员权限"}}
    conn = request.app.state.db()
    try:
        u = user_svc.disable_user(conn, user_id)
        return {"ok": True, "user": u}
    except user_svc.UserError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}}


@router.post("/{user_id}/enable")
def api_enable_user(user_id: str, request: Request, user=Depends(_require_admin)):
    if not user:
        return {"ok": False, "error": {"code": "FORBIDDEN", "message": "需管理员权限"}}
    conn = request.app.state.db()
    try:
        u = user_svc.enable_user(conn, user_id)
        return {"ok": True, "user": u}
    except user_svc.UserError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}}


@router.post("/{user_id}/reset-password")
def api_reset_password(user_id: str, body: ResetPasswordBody, request: Request,
                       user=Depends(_require_admin)):
    if not user:
        return {"ok": False, "error": {"code": "FORBIDDEN", "message": "需管理员权限"}}
    conn = request.app.state.db()
    try:
        u = user_svc.reset_password(conn, user_id, body.new_password)
        return {"ok": True, "user": u}
    except user_svc.UserError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}}
