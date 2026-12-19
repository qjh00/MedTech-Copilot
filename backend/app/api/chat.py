# -*- coding: utf-8 -*-
"""问答相关 API（T-22，05 §8 接口契约）。

- POST /api/chat/query   提问 → 带引用回答（S-06）/拒答（S-08）/失败（S-07）；
- POST /api/chat/confirm 人工确认/退回 留痕（FR-C-003，未确认前端禁复制/导出）；
- POST /api/chat/handoff 转人工 → 交接记录（FR-C-003）；
- GET  /api/runlogs      运行记录查询（FR-C-004，M1 最小实现，T-23 完整化）。

统一错误信封：{"error": {"code", "message", "category", "handoff"}}（05 §8）。
消息标识 run_id 形如 r-2026-12-09-0001（audit_logs 行号为序），confirm/handoff 凭此留痕。
"""
import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.svc import audit
from app.svc import chat as chat_svc

router = APIRouter()


# ---------- 契约数据模型（05 §8）----------

class QueryReq(BaseModel):
    question: str
    session_id: str | None = None
    device_model: str | None = None
    sw_version: str | None = None        # 设备软件版本 → RULE-VERSION 版本匹配


class ConfirmReq(BaseModel):
    msg_id: str
    action: str                          # confirm / return
    note: str | None = None


class HandoffReq(BaseModel):
    msg_id: str


def _ask(question, **kwargs):
    """问答链注入点（契约测试替换为替身，生产走真实链路）。"""
    return chat_svc.ask(question, **kwargs)


def _error(status: int, code: str, message: str, category: str | None,
           handoff: bool) -> JSONResponse:
    return JSONResponse(status_code=status, content={
        "error": {"code": code, "message": message, "category": category,
                  "handoff": handoff}})


def _ux_state(res) -> str:
    """内部结果 → UX 状态机状态（04 §6）：S-06 成功 / S-08 拒答 / S-07 失败。"""
    if res.ok:
        return "S-06"
    return "S-07" if res.refusal_category == "E-10" else "S-08"


def _audit_insert(conn, entity_type, entity_id, action, actor, detail) -> int:
    cur = conn.execute(
        "INSERT INTO audit_logs (entity_type, entity_id, action, actor, detail_json)"
        " VALUES (?,?,?,?,?)",
        (entity_type, entity_id, action, actor,
         json.dumps(detail, ensure_ascii=False)))
    conn.commit()
    return cur.lastrowid


def _find_msg(conn, msg_id: str):
    """凭 run_id（r-YYYY-MM-DD-NNNN）找回消息审计行。"""
    try:
        audit_id = int(str(msg_id).rsplit("-", 1)[1])
    except (ValueError, IndexError):
        return None
    return conn.execute(
        "SELECT * FROM audit_logs WHERE audit_id = ? AND entity_type = 'chat_message'",
        (audit_id,)).fetchone()


# ---------- 接口实现 ----------

@router.post("/api/chat/query")
def query(req: QueryReq, request: Request):
    question = (req.question or "").strip()
    if not question:
        return _error(400, "R-INPUT-EMPTY", "问题不能为空", None, False)

    conn = request.app.state.db()
    try:
        res = _ask(question, device_version=(req.sw_version or None), conn=conn)
        # 输入边界（R-INPUT-*）属请求校验错误，不是产品异常 → 400 信封，不落运行记录
        if not res.ok and (res.refusal_code or "").startswith("R-INPUT"):
            return _error(400, res.refusal_code, res.refusal_reason, None, False)
        # 完整链路证据留痕（T-23，BR-009）：问题/结论/引用/prompt 三元组/kb_state/
        # 模型参数/检索排名/规则命中码，落库前统一脱敏
        run_id = audit.record_run(conn, question=question, result=res)
    finally:
        conn.close()

    if res.ok:
        return {"run_id": run_id, "state": "S-06", "answer": res.answer,
                "citations": res.citations, "refusal_reason": None,
                "ai_notice": res.ai_notice}
    return {"run_id": run_id, "state": _ux_state(res), "answer": None,
            "citations": None, "refusal_reason": res.refusal_reason,
            "ai_notice": res.ai_notice}


@router.post("/api/chat/confirm")
def confirm(req: ConfirmReq, request: Request):
    if req.action not in ("confirm", "return"):
        return _error(400, "INVALID-ACTION", "action 仅支持 confirm/return", None, False)
    conn = request.app.state.db()
    try:
        row = _find_msg(conn, req.msg_id)
        if row is None:
            return _error(404, "MSG-NOT-FOUND", f"消息不存在：{req.msg_id}", None, True)
        audit_id = _audit_insert(conn, "chat_message", row["audit_id"],
                                 f"chat_{req.action}", "user",
                                 {"msg_id": req.msg_id, "note": req.note})
    finally:
        conn.close()
    return {"audit_id": audit_id}


@router.post("/api/chat/handoff")
def handoff(req: HandoffReq, request: Request):
    from app.svc import handoff_summary  # T-HF 转交摘要/升级建议
    from app.svc import handoff_records  # iter-v4 交接单持久化
    from app.api.auth_api import resolve_legacy_actor
    conn = request.app.state.db()
    try:
        row = _find_msg(conn, req.msg_id)
        if row is None:
            return _error(404, "MSG-NOT-FOUND", f"消息不存在：{req.msg_id}", None, True)
        detail = json.loads(row["detail_json"] or "{}")
        resolved = resolve_legacy_actor(conn, request, "admin")
        if resolved is None:
            return _error(401, "NOT_AUTHORIZED", "登录已失效，请重新登录", None, False)
        actor, _ = resolved
        audit_id = _audit_insert(conn, "chat_message", row["audit_id"],
                                 "chat_handoff", actor, {"msg_id": req.msg_id})
        handoff = handoff_records.create_or_get(
            conn,
            msg_id=req.msg_id,
            question=detail.get("question") or "",
            conclusion=detail.get("answer") or detail.get("refusal_reason") or "",
            reason=detail.get("refusal_reason") or "人工转交",
            created_by=actor,
        )
    finally:
        conn.close()

    # T-HF：确定性拼 handoff_summary + escalation_hint（零模型依赖）
    hf = handoff_summary.build_handoff_payload(detail)

    return {
        "handoff_record": {
            "handoff_id": handoff["handoff_id"],
            "msg_id": handoff["msg_id"],
            "question": handoff["question"],
            "conclusion": handoff["conclusion"],
            "reason": handoff["reason"],
            "extra_note": handoff["extra_note"],
            "status": handoff["status"],
            "created_at": handoff["created_at"],
            "updated_at": handoff["updated_at"],
            "processed_by": handoff["processed_by"],
            "processed_at": handoff["processed_at"],
        },
        "handoff_summary": hf["handoff_summary"],
        "escalation_hint": hf["escalation_hint"],
    }


@router.get("/api/runlogs")
def runlogs(request: Request, limit: int = 50):
    conn = request.app.state.db()
    try:
        rows = conn.execute(
            "SELECT * FROM run_logs ORDER BY run_id DESC LIMIT ?",
            (max(1, min(limit, 200)),)).fetchall()
    finally:
        conn.close()
    return {"logs": [dict(r) for r in rows]}
