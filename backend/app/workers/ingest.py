# -*- coding: utf-8 -*-
"""WORKER-INGEST 文档入库执行器（T-10，入库链 F-05）。

流程：任务表入队 → 解析（parsing）→ 切分（chunker）→ 台账登记 + 发新废旧（svc.doc）
→ 片段、FTS5 索引与向量（chunk_vectors）落库。**全部在单个事务内**：任何一步失败整体回滚，
任务置 failed 并留错误信息，零脏数据（E-05：解析失败，报错不入库）。
"""
import hashlib
import json
import re
import shutil
from pathlib import Path

from app.ai import embed
from app.config import PROJECT_ROOT
from app.db import VECTOR_DIM
from app.parsing import chunker, docx_parser, pdf_parser
from app.svc import doc as doc_svc

TASK_TYPE = "ingest"
FILE_STORE_DIR = PROJECT_ROOT / "data" / "doc_store"
SUPPORTED_SUFFIXES = {".pdf": pdf_parser.parse_pdf, ".docx": docx_parser.parse_docx}


class IngestError(Exception):
    """入库失败（结构化错误，消息可直接交人工处理）。"""


def enqueue(conn, file_path, meta) -> int:
    """把入库任务写入任务表（pending），返回 task_id。"""
    payload = json.dumps(
        {"file_path": str(file_path), "meta": meta}, ensure_ascii=False
    )
    cur = conn.execute(
        "INSERT INTO tasks (type, payload_json, status) VALUES (?, ?, 'pending')",
        (TASK_TYPE, payload),
    )
    conn.commit()
    return cur.lastrowid


def run_task(conn, task_id) -> dict:
    """执行单个任务：running → succeeded/failed（状态机落库，崩溃后可续跑/重跑）。"""
    row = conn.execute(
        "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
    ).fetchone()
    if row is None:
        raise IngestError(f"任务不存在: {task_id}")
    conn.execute("UPDATE tasks SET status = 'running' WHERE task_id = ?", (task_id,))
    conn.commit()

    try:
        payload = json.loads(row["payload_json"])
        summary = _execute(conn, payload)
        conn.execute(
            "UPDATE tasks SET status = 'succeeded', finished_at = datetime('now')"
            " WHERE task_id = ?",
            (task_id,),
        )
        conn.commit()
        return {"task_id": task_id, "status": "succeeded", "summary": summary}
    except Exception as exc:  # noqa: BLE001 —— 任务级兜底：任何失败都要落状态、不留脏数据
        conn.rollback()
        conn.execute(
            "UPDATE tasks SET status = 'failed', error = ?, finished_at = datetime('now')"
            " WHERE task_id = ?",
            (str(exc), task_id),
        )
        conn.commit()
        return {"task_id": task_id, "status": "failed", "error": str(exc)}


def run_pending(conn) -> list:
    """按入队顺序执行全部 pending 任务（进程内 worker 主循环的单步版本）。"""
    rows = conn.execute(
        "SELECT task_id FROM tasks WHERE status = 'pending' ORDER BY task_id"
    ).fetchall()
    return [run_task(conn, r["task_id"]) for r in rows]


def _execute(conn, payload) -> dict:
    path = Path(payload["file_path"])
    meta = payload["meta"]
    rev = (meta.get("rev") or "").strip()
    if not rev:
        raise IngestError("版本号（rev）缺失，无法登记台账")

    suffix = path.suffix.lower()
    parse = SUPPORTED_SUFFIXES.get(suffix)
    if parse is None:
        raise IngestError(f"不支持的文件类型: {suffix or '(无扩展名)'}（仅 PDF/Word）")
    if not path.is_file():
        raise IngestError(f"文件不存在: {path}")

    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    items = parse(str(path))
    chunks = chunker.chunk_items(items)
    if not chunks:
        raise IngestError("文档无可入库正文（空文档或解析结果为空），需人工处理")

    target = None
    try:
        doc_id = meta.get("doc_id") or doc_svc.register_document(conn, meta)
        target = _store_file(path, doc_id, rev)
        version_id = doc_svc.register_version(
            conn, doc_id, rev,
            meta.get("effective_date"), meta.get("change_log"),
            target, sha256,
        )
        # 片段向量化（T-11，FR-A-003）：维度不符拒绝写入（vec0 表固定 1024 维）
        vecs = embed.embed_texts([c["text"] for c in chunks])
        for vec in vecs:
            if len(vec) != VECTOR_DIM * 4:  # float32 字节串：4 字节/维
                raise IngestError(
                    f"向量维度异常（{len(vec) // 4} 维，应为 {VECTOR_DIM} 维），拒绝写入（T-11）"
                )
        for ch, vec in zip(chunks, vecs):
            cur = conn.execute(
                "INSERT INTO chunks (version_id, heading_path, page_no, para_no, clause_id, text)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (version_id, ch["heading_path"], ch["page_no"],
                 ch.get("para_no"), ch.get("clause_id"), ch["text"]),
            )
            chunk_id = cur.lastrowid
            conn.execute(
                "INSERT INTO chunk_vectors (rowid, embedding) VALUES (?, ?)",
                (chunk_id, vec),
            )
            conn.execute(
                "UPDATE chunks SET vector_ref = ? WHERE chunk_id = ?",
                (chunk_id, chunk_id),
            )
            conn.execute(
                "INSERT INTO chunks_fts (rowid, text) VALUES (?, ?)",
                (chunk_id, ch["text"]),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        if target is not None:
            target.unlink(missing_ok=True)  # 文件副本与数据库同生共死，不留孤儿文件
        raise

    return {"doc_id": doc_id, "version_id": version_id, "chunks": len(chunks)}


def _store_file(path: Path, doc_id: int, rev: str) -> Path:
    """把源文件复制进工作区 doc_store（冻结版本证据，源文件被移动/删除不影响台账）。"""
    safe_rev = re.sub(r"[^\w.\-]", "_", rev)
    target = Path(FILE_STORE_DIR) / f"d{doc_id}_{safe_rev}_{path.name}"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target)
    return target
