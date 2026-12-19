# -*- coding: utf-8 -*-
"""iter-v4：转人工交接单 API。

路由：
  GET   /api/handoff/by-msg/{msg_id}   按消息查（不存在返回 handoff:null）
  GET   /api/handoff/{handoff_id}      按交接单 ID 查
  PATCH /api/handoff/{handoff_id}      修改 4 项内容（已处理 → 409 HANDOFF-LOCKED）
  POST  /api/handoff/{handoff_id}/process  标记已处理（幂等）
"""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.api.auth_api import resolve_legacy_actor
from app.svc import handoff_records

router = APIRouter(prefix="/api/handoff", tags=["handoff"])


class UpdateHandoffBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str | None = None
    conclusion: str | None = None
    reason: str | None = None
    extra_note: str | None = None


def _resolve_actor(conn, request: Request) -> str | None:
    resolved = resolve_legacy_actor(conn, request, "admin")
    return None if resolved is None else resolved[0]


def _err(e: handoff_records.HandoffError) -> JSONResponse:
    return JSONResponse(status_code=e.http_status, content={
        "ok": False, "error": {"code": e.code, "message": e.message},
    })


def _unauthorized() -> JSONResponse:
    return JSONResponse(status_code=401, content={
        "ok": False, "error": {"code": "NOT_AUTHORIZED", "message": "登录已失效，请重新登录"},
    })


@router.get("/by-msg/{msg_id}")
def api_get_by_msg(msg_id: str, request: Request):
    conn = request.app.state.db()
    try:
        if _resolve_actor(conn, request) is None:
            return _unauthorized()
        handoff = handoff_records.get_by_msg(conn, msg_id)
    finally:
        conn.close()
    return {"ok": True, "handoff": handoff}


@router.get("/{handoff_id}")
def api_get(handoff_id: int, request: Request):
    conn = request.app.state.db()
    try:
        if _resolve_actor(conn, request) is None:
            return _unauthorized()
        handoff = handoff_records.get(conn, handoff_id)
    except handoff_records.HandoffError as e:
        return _err(e)
    finally:
        conn.close()
    return {"ok": True, "handoff": handoff}


@router.patch("/{handoff_id}")
def api_update(handoff_id: int, body: UpdateHandoffBody, request: Request):
    conn = request.app.state.db()
    try:
        actor = _resolve_actor(conn, request)
        if actor is None:
            return _unauthorized()
        handoff = handoff_records.update(
            conn, handoff_id, body.model_dump(exclude_unset=True), actor=actor
        )
    except handoff_records.HandoffError as e:
        return _err(e)
    finally:
        conn.close()
    return {"ok": True, "handoff": handoff}


@router.post("/{handoff_id}/process")
def api_process(handoff_id: int, request: Request):
    conn = request.app.state.db()
    try:
        actor = _resolve_actor(conn, request)
        if actor is None:
            return _unauthorized()
        handoff = handoff_records.process(conn, handoff_id, actor=actor)
    except handoff_records.HandoffError as e:
        return _err(e)
    finally:
        conn.close()
    return {"ok": True, "handoff": handoff}
