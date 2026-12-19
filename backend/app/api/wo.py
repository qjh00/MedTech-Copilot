# -*- coding: utf-8 -*-
"""工单草稿 API（T-42，05 §8 接口契约 + FR-B-004）。

- POST /api/workorders/draft     生成草稿并落库（FR-B-002/003，复用 T-41 生成链）；
- POST /api/workorders/confirm   逐项修改 + 人工确认 + 留痕（FR-B-004）；
- POST /api/workorders/export    导出结构化结果（RULE-SCHEMA 确认标记校验，未确认 409）；
- POST /api/workorders/discard   放弃草稿（状态机 draft→discarded）。

统一错误信封 {"error": {code, message, category, handoff}}（05 §8）。
生成链经 _generate 注入点调用（契约测试替换为替身，生产走真实链路，同 T-22 模式）。
confirm 与 export 拆分为两个动作：FR-B-004 验收②要求独立的"未确认导出被拒"，
409（请求与资源状态冲突）由 export 承载（负责人裁定 2026-12-09）。
"""
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api.auth_api import resolve_legacy_actor
from app.svc import wo as wo_svc

router = APIRouter()


def _resolve_actor(conn, request: Request) -> tuple[str, bool] | None:
    """iter-v4：有效 Bearer 用当前用户名并启用归属校验；无 Authorization 头沿用旧默认 admin；
    带了 Authorization 头但无效/被吊销时返回 None（由路由返回 NOT_AUTHORIZED）。"""
    return resolve_legacy_actor(conn, request, wo_svc.DEFAULT_ACTOR)


def _unauthorized() -> JSONResponse:
    return _error(401, "NOT_AUTHORIZED", "登录已失效，请重新登录", None, False)


# ---------- 契约数据模型 ----------

class DraftReq(BaseModel):
    source_text: str


class ConfirmReq(BaseModel):
    draft_id: int
    edited_fields: dict[str, str | None] | None = None
    client_req_id: str | None = None
    # 不用 bool：Pydantic 会把 "true"/"yes"/1 自动转成 True，违背显式勾选契约。
    risk_acknowledged: Any = None


class DraftIdReq(BaseModel):
    draft_id: int


class ExportReq(DraftIdReq):
    risk_acknowledged: Any = None


def _generate(text):
    """生成链注入点（契约测试替换为替身，生产走真实链路）。"""
    return wo_svc.generate_draft(text)


def _error(status: int, code: str, message: str, category: str | None,
           handoff: bool) -> JSONResponse:
    return JSONResponse(status_code=status, content={
        "error": {"code": code, "message": message, "category": category,
                  "handoff": handoff}})


def _wo_error(e: wo_svc.WoError) -> JSONResponse:
    return _error(e.status, e.code, e.message, None, False)


# ---------- 接口实现 ----------

@router.post("/api/workorders/draft")
def draft(req: DraftReq, request: Request):
    text = (req.source_text or "").strip()
    if not text:
        return _error(400, "R-INPUT-EMPTY", "报修文本不能为空", None, False)

    # 先鉴权再调用生成链：无效/已吊销 token 不得触发模型调用或写入 admin 草稿
    conn = request.app.state.db()
    try:
        resolved = _resolve_actor(conn, request)
    finally:
        conn.close()
    if resolved is None:
        return _unauthorized()
    actor, _ = resolved

    res = _generate(text)
    if res.get("status") != "draft":
        detail = res.get("detail")
        msg = detail if isinstance(detail, str) else \
            f"报修文本被规则层拦截（{res.get('reason_code')}）"
        return _error(400, res.get("reason_code") or "R-POLICY", msg, None, False)

    conn = request.app.state.db()
    try:
        draft_id = wo_svc.save_draft(conn, text, res, created_by=actor)
    finally:
        conn.close()
    return {"draft_id": draft_id, **res}


@router.get("/api/workorders/drafts")
def list_drafts(request: Request, status: str | None = None, limit: int = 20):
    conn = request.app.state.db()
    try:
        resolved = _resolve_actor(conn, request)
        if resolved is None:
            return _unauthorized()
        actor, _ = resolved
        drafts = wo_svc.list_drafts(conn, actor, status=status, limit=limit)
    except wo_svc.WoError as e:
        return _wo_error(e)
    finally:
        conn.close()
    return {"ok": True, "drafts": drafts}


@router.post("/api/workorders/confirm")
def confirm(req: ConfirmReq, request: Request):
    conn = request.app.state.db()
    try:
        resolved = _resolve_actor(conn, request)
        if resolved is None:
            return _unauthorized()
        actor, authenticated = resolved
        wo_svc.assert_draft_access(conn, req.draft_id, actor, enforce=authenticated)
        out = wo_svc.confirm_draft(conn, req.draft_id, req.edited_fields,
                                   req.client_req_id,
                                   actor=actor,
                                   risk_acknowledged=req.risk_acknowledged)
    except wo_svc.WoError as e:
        return _wo_error(e)
    finally:
        conn.close()
    return out


@router.post("/api/workorders/load")
def load(req: DraftIdReq, request: Request):
    conn = request.app.state.db()
    try:
        resolved = _resolve_actor(conn, request)
        if resolved is None:
            return _unauthorized()
        actor, authenticated = resolved
        wo_svc.assert_draft_access(conn, req.draft_id, actor, enforce=authenticated)
        out = wo_svc.load_draft(conn, req.draft_id)
    except wo_svc.WoError as e:
        return _wo_error(e)
    finally:
        conn.close()
    return out


@router.post("/api/workorders/export")
def export(req: ExportReq, request: Request):
    conn = request.app.state.db()
    try:
        resolved = _resolve_actor(conn, request)
        if resolved is None:
            return _unauthorized()
        actor, authenticated = resolved
        wo_svc.assert_draft_access(conn, req.draft_id, actor, enforce=authenticated)
        out = wo_svc.export_draft(conn, req.draft_id, actor=actor,
                                   risk_acknowledged=req.risk_acknowledged)
    except wo_svc.WoError as e:
        return _wo_error(e)
    finally:
        conn.close()
    return out


@router.post("/api/workorders/discard")
def discard(req: DraftIdReq, request: Request):
    conn = request.app.state.db()
    try:
        resolved = _resolve_actor(conn, request)
        if resolved is None:
            return _unauthorized()
        actor, authenticated = resolved
        wo_svc.assert_draft_access(conn, req.draft_id, actor, enforce=authenticated)
        out = wo_svc.discard_draft(conn, req.draft_id, actor=actor)
    except wo_svc.WoError as e:
        return _wo_error(e)
    finally:
        conn.close()
    return out


# T-Push：出站推送外部工单系统（BR-PUSH-001~007）
class PushReq(DraftIdReq):
    adapter: str | None = None


@router.post("/api/workorders/push")
def push(req: PushReq, request: Request):
    conn = request.app.state.db()
    try:
        resolved = _resolve_actor(conn, request)
        if resolved is None:
            return _unauthorized()
        actor, authenticated = resolved
        wo_svc.assert_draft_access(conn, req.draft_id, actor, enforce=authenticated)
        out = wo_svc.push_draft(conn, req.draft_id, adapter_name=req.adapter, actor=actor)
    except wo_svc.WoError as e:
        return _wo_error(e)
    finally:
        conn.close()
    return out
