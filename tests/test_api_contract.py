# -*- coding: utf-8 -*-
"""T-22 API 契约测试（TDD 先行）：响应字段与 05 §8 接口契约逐项对照。

覆盖：
- 正常：/api/chat/query 成功态字段（run_id/state/answer/citations/ai_notice/refusal_reason）
  与引用条目字段（doc/rev/page/excerpt/status）；
- 异常：拒答态（S-08）、模型服务异常（S-07）、统一错误信封 {code,message,category,handoff}；
- 安全/边界：空问题 400 信封、非法 confirm action、未知 msg_id 404、上传解析失败 E-05 信封；
- 留痕：confirm 返回 audit_id（FR-C-003 未确认不可外发的后端留痕）、handoff 交接记录、
  runlogs 查询。
问答链/入库链均以替身注入（不打模型/不解析文件），真实链路见浏览器冒烟。
"""
import io

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import create_app
from app.svc.chat import AI_NOTICE, ChatResult

GOOD_CITE = {"doc": "A300 用户说明书", "rev": "Rev.C", "page": 42,
             "excerpt": "显示异常排查：检查信号线缆连接，确认接口插紧",
             "status": "active"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "api.db"
    conn = db.init_db(db_path)
    conn.close()
    app = create_app(db_path=db_path)

    # 问答链替身（不打模型）
    def fake_ask(question, **kwargs):
        if question == "拒答问":
            return ChatResult(ok=False, state="S-10", refusal_code="E-01",
                              refusal_category="E-01",
                              refusal_reason="资料中未找到相关依据，为避免误导不作答，请转人工处理。",
                              handoff=True, ai_notice=AI_NOTICE,
                              evidence={"model": {"run_id": 43}})
        if question == "故障问":
            return ChatResult(ok=False, state="S-10", refusal_code="E-10",
                              refusal_category="E-10",
                              refusal_reason="系统暂时无法生成回答，请转人工处理。",
                              handoff=True, ai_notice=AI_NOTICE,
                              evidence={"model": {"error": "timeout"}})
        return ChatResult(ok=True, state="S-06",
                          answer="根据资料，显示异常排查：检查信号线缆连接。",
                          citations=[dict(GOOD_CITE)], ai_notice=AI_NOTICE,
                          run_id=42, evidence={"model": {"run_id": 42}})

    monkeypatch.setattr("app.api.chat._ask", fake_ask)
    return TestClient(app)


# ---------- /api/chat/query 契约（05 §8）----------

def test_query_success_contract(client):
    r = client.post("/api/chat/query", json={"question": "花屏怎么办？",
                                             "device_model": "A300",
                                             "sw_version": "Rev.C"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) >= {"run_id", "state", "answer", "citations",
                         "refusal_reason", "ai_notice"}
    assert body["state"] == "S-06"
    assert body["refusal_reason"] is None
    assert body["ai_notice"] == AI_NOTICE
    assert body["run_id"].startswith("r-") and body["run_id"].count("-") == 4
    c = body["citations"][0]
    assert set(c) >= {"doc", "rev", "page", "excerpt", "status"}
    assert (c["doc"], c["rev"], c["page"], c["status"]) == \
        ("A300 用户说明书", "Rev.C", 42, "active")


def test_query_refusal_contract(client):
    body = client.post("/api/chat/query", json={"question": "拒答问"}).json()
    assert body["state"] == "S-08"          # 拒答卡（UX 04 §6）
    assert body["answer"] is None and body["citations"] is None
    assert body["refusal_reason"] and body["run_id"].startswith("r-")


def test_query_model_failure_state_s07(client):
    body = client.post("/api/chat/query", json={"question": "故障问"}).json()
    assert body["state"] == "S-07"          # 失败/重试（UX 04 §6）
    assert body["refusal_reason"]


# ---------- 统一错误信封 ----------

def test_error_envelope_shape_on_empty_question(client):
    r = client.post("/api/chat/query", json={"question": "   "})
    assert r.status_code == 400
    err = r.json()["error"]
    assert set(err) == {"code", "message", "category", "handoff"}
    assert err["code"].startswith("R-INPUT")
    assert err["handoff"] is False


def test_error_envelope_on_validation_error(client):
    r = client.post("/api/chat/query", json={})
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["code"] == "INVALID_REQUEST" and err["category"] is None


# ---------- confirm / handoff（FR-C-003 人工确认留痕）----------

def test_confirm_flow_contract(client):
    msg_id = client.post("/api/chat/query", json={"question": "花屏怎么办？"}).json()["run_id"]
    r = client.post("/api/chat/confirm", json={"msg_id": msg_id,
                                               "action": "confirm", "note": "已核对"})
    assert r.status_code == 200 and isinstance(r.json()["audit_id"], int)
    # 退回也留痕
    r2 = client.post("/api/chat/confirm", json={"msg_id": msg_id, "action": "return"})
    assert r2.status_code == 200


def test_confirm_invalid_action_or_unknown_msg(client):
    msg_id = client.post("/api/chat/query", json={"question": "花屏怎么办？"}).json()["run_id"]
    r = client.post("/api/chat/confirm", json={"msg_id": msg_id, "action": "delete"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID-ACTION"
    r2 = client.post("/api/chat/confirm", json={"msg_id": "r-2000-01-01-9999",
                                                "action": "confirm"})
    assert r2.status_code == 404 and r2.json()["error"]["handoff"] is True


def test_handoff_record_contract(client):
    msg_id = client.post("/api/chat/query", json={"question": "拒答问"}).json()["run_id"]
    r = client.post("/api/chat/handoff", json={"msg_id": msg_id})
    assert r.status_code == 200
    rec = r.json()["handoff_record"]
    assert set(rec) >= {"msg_id", "question", "conclusion", "reason", "created_at"}
    assert rec["question"] == "拒答问"


# ---------- /api/documents/upload 与 /api/runlogs ----------

def test_upload_contract(client, monkeypatch):
    monkeypatch.setattr("app.api.doc._run_ingest",
                        lambda conn, path, meta: (7, "parsed"))
    r = client.post("/api/documents/upload",
                    files={"file": ("manual.pdf", io.BytesIO(b"%PDF-fake"), "application/pdf")},
                    data={"title": "A300 用户说明书", "source": "自建模拟",
                          "license": "内部模拟数据，无版权风险", "rev": "Rev.C"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"doc_id", "parse_status"}
    assert body == {"doc_id": 7, "parse_status": "parsed"}


def test_upload_parse_failure_envelope(client, monkeypatch):
    from app.workers.ingest import IngestError
    monkeypatch.setattr("app.api.doc._run_ingest",
                        lambda conn, path, meta: (_ for _ in ()).throw(IngestError("解析失败：损坏文件")))
    r = client.post("/api/documents/upload",
                    files={"file": ("bad.pdf", io.BytesIO(b"broken"), "application/pdf")},
                    data={"title": "坏文件", "source": "自建模拟",
                          "license": "内部模拟数据，无版权风险", "rev": "Rev.A"})
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["category"] == "E-05" and err["handoff"] is True   # E-05 报错不入库


def test_runlogs_contract(client):
    body = client.get("/api/runlogs").json()
    assert set(body) == {"logs"} and isinstance(body["logs"], list)
