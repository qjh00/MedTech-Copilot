# -*- coding: utf-8 -*-
"""API-SR 服务完成报告草稿链（T-SR-4）。"""
from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.svc import service_report as sr_svc

router = APIRouter()


# ---------- 契约 ----------

class DraftReq(BaseModel):
    draft_id: int             # 关联已导出的工单 draft_id
    service_text: str         # 技术支持的服务过程描述文本


class ConfirmReq(BaseModel):
    sr_id: int


class SrIdReq(BaseModel):
    sr_id: int


class PushReq(SrIdReq):
    adapter: str | None = None


# ---------- 错误 ----------

def _sr_error(e: sr_svc.SrError):
    wo = sr_svc._to_wo(e)
    from app.api.chat import _error  # 复用 chat.py 的统一信封
    return _error(wo.status, wo.code, wo.message, None, False)


# ---------- Endpoints ----------

@router.post("/api/service-report/draft")
def draft(req: DraftReq, request: Request):
    conn = request.app.state.db()
    try:
        out = sr_svc.generate_sr_draft(conn, req.draft_id, req.service_text)
    except sr_svc.SrError as e:
        return _sr_error(e)
    finally:
        conn.close()
    return out


@router.post("/api/service-report/confirm")
def confirm(req: ConfirmReq, request: Request):
    conn = request.app.state.db()
    try:
        out = sr_svc.confirm_sr_draft(conn, req.sr_id)
    except sr_svc.SrError as e:
        return _sr_error(e)
    finally:
        conn.close()
    return out


@router.post("/api/service-report/export")
def export(req: SrIdReq, request: Request):
    conn = request.app.state.db()
    try:
        out = sr_svc.export_sr_draft(conn, req.sr_id)
    except sr_svc.SrError as e:
        return _sr_error(e)
    finally:
        conn.close()
    return out


@router.post("/api/service-report/discard")
def discard(req: SrIdReq, request: Request):
    conn = request.app.state.db()
    try:
        out = sr_svc.discard_sr_draft(conn, req.sr_id)
    except sr_svc.SrError as e:
        return _sr_error(e)
    finally:
        conn.close()
    return out


@router.post("/api/service-report/push")
def push(req: PushReq, request: Request):
    conn = request.app.state.db()
    try:
        out = sr_svc.push_sr_draft(conn, req.sr_id, adapter_name=req.adapter)
    except sr_svc.SrError as e:
        return _sr_error(e)
    finally:
        conn.close()
    return out
