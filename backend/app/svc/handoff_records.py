# -*- coding: utf-8 -*-
"""iter-v4：转人工交接单持久化服务（形态 A）。

职责：
  - create_or_get：按 msg_id 幂等创建/取回交接单（不覆盖已填补充说明）
  - get / get_by_msg：读取
  - update：仅 handed_off 状态允许修改 4 个字段（去首尾空白 + 长度校验）
  - process：handed_off → processed（终态，幂等）
  - 每次创建/修改/标记处理追加 audit_logs（entity_type='handoff'）
"""
from __future__ import annotations

import json
import sqlite3

from app.svc.auth_svc import _now_iso

EDITABLE_FIELDS = ("question", "conclusion", "reason", "extra_note")
FIELD_MAX_LEN = {
    "question": 2000,
    "conclusion": 5000,
    "reason": 1000,
    "extra_note": 2000,
}


class HandoffError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "handoff_id": row["handoff_id"],
        "msg_id": row["msg_id"],
        "question": row["question"],
        "conclusion": row["conclusion"],
        "reason": row["reason"],
        "extra_note": row["extra_note"],
        "status": row["status"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "processed_by": row["processed_by"],
        "processed_at": row["processed_at"],
    }


def _audit(conn: sqlite3.Connection, handoff_id: int, action: str, actor: str, detail: dict) -> None:
    conn.execute(
        "INSERT INTO audit_logs (entity_type, entity_id, action, actor, detail_json)"
        " VALUES (?,?,?,?,?)",
        ("handoff", handoff_id, action, actor or "user",
         json.dumps(detail, ensure_ascii=False)),
    )


def get(conn: sqlite3.Connection, handoff_id: int) -> dict:
    row = conn.execute(
        "SELECT * FROM handoff_records WHERE handoff_id = ?", (handoff_id,)
    ).fetchone()
    if row is None:
        raise HandoffError("HANDOFF-NOT-FOUND", "交接单不存在或已失效", 404)
    return _row_to_dict(row)


def get_by_msg(conn: sqlite3.Connection, msg_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM handoff_records WHERE msg_id = ?", (msg_id,)
    ).fetchone()
    return _row_to_dict(row) if row is not None else None


def create_or_get(
    conn: sqlite3.Connection,
    msg_id: str,
    question: str,
    conclusion: str | None,
    reason: str | None,
    created_by: str | None = None,
) -> dict:
    """按 msg_id 幂等：已存在直接返回原记录（不覆盖人工已填内容）。"""
    existing = get_by_msg(conn, msg_id)
    if existing is not None:
        return existing
    now = _now_iso()
    cur = conn.execute(
        """INSERT INTO handoff_records
           (msg_id, question, conclusion, reason, extra_note, status,
            created_by, created_at)
           VALUES (?, ?, ?, ?, NULL, 'handed_off', ?, ?)""",
        (msg_id, question or "", conclusion, reason, created_by or "admin", now),
    )
    handoff_id = cur.lastrowid
    _audit(conn, handoff_id, "handoff_create", created_by or "admin", {"msg_id": msg_id})
    conn.commit()
    return get(conn, handoff_id)


def update(conn: sqlite3.Connection, handoff_id: int, fields: dict, actor: str | None = None) -> dict:
    current = get(conn, handoff_id)
    if current["status"] == "processed":
        raise HandoffError("HANDOFF-LOCKED", "交接单已处理，不可修改", 409)

    provided = {k: v for k, v in (fields or {}).items() if k in EDITABLE_FIELDS}
    unknown = [k for k in (fields or {}) if k not in EDITABLE_FIELDS]
    if unknown:
        raise HandoffError("HANDOFF-INVALID-FIELD", f"不支持修改字段：{', '.join(unknown)}", 400)
    if not provided:
        raise HandoffError("HANDOFF-EMPTY", "至少修改一项内容", 400)

    cleaned: dict[str, str] = {}
    for key, raw in provided.items():
        if raw is None:
            raw = ""
        if not isinstance(raw, str):
            raise HandoffError("HANDOFF-FIELD-INVALID", f"字段 {key} 必须是文本", 400)
        value = raw.strip()
        if key == "question" and not value:
            raise HandoffError("HANDOFF-FIELD-INVALID", "问题原文不能为空", 400)
        if len(value) > FIELD_MAX_LEN[key]:
            raise HandoffError(
                "HANDOFF-FIELD-INVALID",
                f"字段 {key} 超过 {FIELD_MAX_LEN[key]} 字上限",
                400,
            )
        cleaned[key] = value

    sets = ", ".join(f"{k} = ?" for k in cleaned)
    params = list(cleaned.values()) + [_now_iso(), handoff_id]
    conn.execute(
        f"UPDATE handoff_records SET {sets}, updated_at = ? WHERE handoff_id = ?",
        params,
    )
    _audit(conn, handoff_id, "handoff_update", actor or "admin",
           {"fields": sorted(cleaned.keys())})
    conn.commit()
    return get(conn, handoff_id)


def process(conn: sqlite3.Connection, handoff_id: int, actor: str | None = None) -> dict:
    current = get(conn, handoff_id)
    if current["status"] == "processed":
        return current
    now = _now_iso()
    actor_name = actor or "admin"
    conn.execute(
        """UPDATE handoff_records
           SET status = 'processed', processed_by = ?, processed_at = ?, updated_at = ?
           WHERE handoff_id = ?""",
        (actor_name, now, now, handoff_id),
    )
    _audit(conn, handoff_id, "handoff_process", actor_name, {"status": "processed"})
    conn.commit()
    return get(conn, handoff_id)
