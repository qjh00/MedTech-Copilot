# -*- coding: utf-8 -*-
"""文档上传 API（T-22，05 §8）：POST /api/documents/upload。

multipart 文件 + 元数据（来源/许可必填，NFR-004）→ 入库链（WORKER-INGEST）执行
→ {doc_id, parse_status}；解析失败按 E-05 口径"报错，不入库"（任务事务已保证零脏数据）。
"""
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse

from app.workers import ingest

router = APIRouter()


def _error(status: int, code: str, message: str, category: str | None,
           handoff: bool) -> JSONResponse:
    return JSONResponse(status_code=status, content={
        "error": {"code": code, "message": message, "category": category,
                  "handoff": handoff}})


def _run_ingest(conn, file_path, meta):
    """入库执行注入点（契约测试替换为替身）。返回 (doc_id, parse_status)。"""
    task_id = ingest.enqueue(conn, file_path, meta)
    result = ingest.run_task(conn, task_id)
    if result["status"] != "succeeded":
        raise ingest.IngestError(result.get("error") or "入库失败")
    summary = result["summary"]
    return summary.get("doc_id"), "parsed"


@router.post("/api/documents/upload")
async def upload(request: Request, file: UploadFile = File(...),
                 title: str = Form(...), source: str = Form(...),
                 license: str = Form(...), rev: str = Form(...),
                 model_code: str = Form(None), doc_type: str = Form(None),
                 effective_date: str = Form(None), change_log: str = Form(None)):
    suffix = Path(file.filename or "upload").suffix.lower()
    if suffix not in ingest.SUPPORTED_SUFFIXES:
        return _error(400, "UNSUPPORTED-TYPE",
                      f"仅支持 {sorted(ingest.SUPPORTED_SUFFIXES)} 格式", None, False)

    # 上传件先落临时文件（入库链内部会复制进 data/doc_store 并算 SHA-256）
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = Path(tmp.name)

    meta = {"title": title, "source": source, "license": license, "rev": rev,
            "model_code": model_code, "doc_type": doc_type,
            "effective_date": effective_date, "change_log": change_log}
    conn = request.app.state.db()
    try:
        try:
            doc_id, parse_status = _run_ingest(conn, tmp_path, meta)
        except ingest.IngestError as exc:
            return _error(400, "E-05", f"文档解析失败：{exc}", "E-05", True)
    finally:
        conn.close()
        tmp_path.unlink(missing_ok=True)
    return {"doc_id": doc_id, "parse_status": parse_status}
