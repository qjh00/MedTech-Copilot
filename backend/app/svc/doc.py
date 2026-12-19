# -*- coding: utf-8 -*-
"""文档台账服务（T-10，FR-A-002 / NFR-004 / BR-002 / BR-009）。

职责：
  1. 登记文档与版本台账（来源/许可必填，NFR-004）；
  2. 发新废旧：新版本置 active 时，同文档其余 active 版本同批置 obsolete（BR-002）；
  3. 一切状态变更写 audit_logs 留痕：谁、何时、动作（BR-009）。

纯 SQLite 读写 + 程序逻辑，零 AI/网络依赖（05 §6 确定性程序职责）。
"""


class DocLedgerError(ValueError):
    """台账校验失败（结构化错误，消息可直接展示给人工处理）。"""


def register_document(conn, meta, actor="system"):
    """登记文档（documents 表），返回 doc_id。

    异常与安全边界：title/source/license 缺失 → 拒绝登记（NFR-004 数据合规）。
    """
    title = (meta.get("title") or "").strip()
    source = (meta.get("source") or "").strip()
    license_ = (meta.get("license") or "").strip()
    if not title:
        raise DocLedgerError("文档标题缺失，拒绝登记（NFR-004）")
    if not source:
        raise DocLedgerError("文档来源缺失，拒绝登记（NFR-004）")
    if not license_:
        raise DocLedgerError("许可状态缺失，拒绝登记（NFR-004）")
    cur = conn.execute(
        "INSERT INTO documents (title, model_code, doc_type, source, license)"
        " VALUES (?, ?, ?, ?, ?)",
        (title, meta.get("model_code"), meta.get("doc_type"), source, license_),
    )
    return cur.lastrowid


def register_version(conn, doc_id, rev, effective_date, change_log, file_path, sha256,
                     actor="system"):
    """登记新版本并执行发新废旧，返回 version_id。

    流程（同一事务内，由调用方控制提交/回滚）：
      插入新版本(status=active) → 旧 active 版本置 obsolete → 写 audit_logs 留痕。
    异常：同 doc_id 重复 rev 由 UNIQUE 约束拦截（不覆盖已有版本）。
    """
    if not (rev or "").strip():
        raise DocLedgerError("版本号（rev）缺失，拒绝登记")
    cur = conn.execute(
        "INSERT INTO document_versions"
        " (doc_id, rev, effective_date, change_log, status, file_path, sha256)"
        " VALUES (?, ?, ?, ?, 'active', ?, ?)",
        (doc_id, rev, effective_date, change_log, str(file_path), sha256),
    )
    version_id = cur.lastrowid

    # 发新废旧（BR-002）：同批作废其余生效版本
    old_rows = conn.execute(
        "SELECT version_id, rev FROM document_versions"
        " WHERE doc_id = ? AND status = 'active' AND version_id != ?",
        (doc_id, version_id),
    ).fetchall()
    for old in old_rows:
        conn.execute(
            "UPDATE document_versions SET status = 'obsolete' WHERE version_id = ?",
            (old["version_id"],),
        )
        _audit(conn, "document_version", old["version_id"], "obsolete_version", actor,
               {"rev": old["rev"], "reason": f"发新废旧：新版本 {rev} 入库"})

    _audit(conn, "document_version", version_id, "register_version", actor,
           {"doc_id": doc_id, "rev": rev})
    return version_id


def active_chunks(conn):
    """检索侧可见性口径：仅生效版本的片段（旧版检索不可见，E-04/BR-002）。"""
    return conn.execute(
        "SELECT c.* FROM chunks c"
        " JOIN document_versions v ON c.version_id = v.version_id"
        " WHERE v.status = 'active'"
    ).fetchall()


def _audit(conn, entity_type, entity_id, action, actor, detail_json):
    import json

    conn.execute(
        "INSERT INTO audit_logs (entity_type, entity_id, action, actor, detail_json)"
        " VALUES (?, ?, ?, ?, ?)",
        (entity_type, entity_id, action, actor, json.dumps(detail_json, ensure_ascii=False)),
    )
