# -*- coding: utf-8 -*-
"""WORKER-SCAN 理检测执行器（T-50，FR-G-001）。

流程：任务表入队（pending）→ running → svc.gov.run_scan（只读检测 + 清单登记）
→ succeeded/failed。与 WORKER-INGEST 同模式（tasks 表状态机，崩溃后可续跑/重跑）。

检测本身纯程序、零模型；本执行器只管任务状态机，**不写知识库**（BR-008）。
"""
import json

from app.svc import gov as gov_svc

TASK_TYPE = "gov_scan"


class ScanError(Exception):
    """扫描任务失败（结构化错误，消息可直接交人工处理）。"""


def enqueue(conn, types=("expired",)) -> int:
    """把检测任务写入任务表（pending），返回 task_id（= 接口契约里的 scan_id）。"""
    payload = json.dumps({"types": list(types or ("expired",))}, ensure_ascii=False)
    cur = conn.execute(
        "INSERT INTO tasks (type, payload_json, status) VALUES (?, ?, 'pending')",
        (TASK_TYPE, payload))
    conn.commit()
    return cur.lastrowid


def run_task(conn, task_id) -> dict:
    """执行单个任务：running → succeeded/failed。失败保留错误信息，原异常上抛。"""
    row = conn.execute("SELECT * FROM tasks WHERE task_id = ?",
                       (task_id,)).fetchone()
    if row is None:
        raise ScanError(f"任务不存在: {task_id}")
    conn.execute("UPDATE tasks SET status = 'running' WHERE task_id = ?",
                 (task_id,))
    conn.commit()
    try:
        payload = json.loads(row["payload_json"] or "{}")
        result = gov_svc.run_scan(conn, types=payload.get("types") or ["expired"],
                                  task_id=task_id)
    except Exception as exc:
        conn.execute(
            "UPDATE tasks SET status = 'failed', finished_at = datetime('now'),"
            " error = ? WHERE task_id = ?",
            (str(exc), task_id))
        conn.commit()
        raise
    conn.execute(
        "UPDATE tasks SET status = 'succeeded', finished_at = datetime('now')"
        " WHERE task_id = ?",
        (task_id,))
    conn.commit()
    return result