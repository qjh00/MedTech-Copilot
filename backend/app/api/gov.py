# -*- coding: utf-8 -*-
"""治理清单 API（T-50，05 §8 接口契约 + FR-G-001/005）。

- POST /api/governance/scan                  运行检测（WORKER-SCAN 任务化，scan_id=task_id）；
- GET  /api/governance/issues                清单查询（type/status 筛选，只读）；
- POST /api/governance/issues/{id}/handle    人工处理（open→processing→done，逐留痕）；
- GET  /api/governance/issues/export         清单导出（JSON）。

统一错误信封 {"error": {code, message, category, handoff}}（05 §8）。
安全边界（BR-008）：清单只读，系统不代执行作废/修改知识库——本模块无任何知识库写路径。
"""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.svc import gov as gov_svc
from app.workers import scan as scan_worker

router = APIRouter()


class ScanReq(BaseModel):
    types: list[str] = ["expired"]


class HandleReq(BaseModel):
    action: str
    note: str | None = None


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={
        "error": {"code": code, "message": message, "category": None,
                  "handoff": False}})


def _gov_error(e: gov_svc.GovError) -> JSONResponse:
    return _error(e.status, e.code, e.message)


@router.post("/api/governance/scan")
def scan(req: ScanReq, request: Request):
    conn = request.app.state.db()
    try:
        gov_svc.validate_types(req.types)   # 法类型不入队（不产生垃圾任务）
        task_id = scan_worker.enqueue(conn, req.types)
        out = scan_worker.run_task(conn, task_id)
    except gov_svc.GovError as e:
        return _gov_error(e)
    finally:
        conn.close()
    return {"scan_id": task_id, "task_status": "succeeded",
            "found": out["found"], "new": out["new"], "existing": out["existing"],
            "audit_id": out["audit_id"]}


@router.get("/api/governance/issues")
def issues(request: Request, type: str | None = None, status: str | None = None):
    conn = request.app.state.db()
    try:
        rows = gov_svc.list_issues(conn, type=type, status=status)
    finally:
        conn.close()
    return {"issues": rows}


@router.post("/api/governance/issues/{issue_id}/handle")
def handle(issue_id: int, req: HandleReq, request: Request):
    conn = request.app.state.db()
    try:
        out = gov_svc.handle_issue(conn, issue_id, req.action, req.note)
    except gov_svc.GovError as e:
        return _gov_error(e)
    finally:
        conn.close()
    return out


@router.get("/api/governance/issues/export")
def export(request: Request, type: str | None = None, status: str | None = None):
    conn = request.app.state.db()
    try:
        out = gov_svc.export_issues(conn, type=type, status=status)
    finally:
        conn.close()
    return out