# -*- coding: utf-8 -*-
"""T-42 工单草稿人工确认与导出测试（TDD 先行，FR-B-004）。

覆盖四类场景：
  正常：草稿落库、逐项修改确认、留痕（谁/何时/改了什么）、导出（含工单编号 FMT-01b）、放弃；
  异常：未确认导出被拒（409）、未知草稿 404、已导出/已废弃再操作被拒、时间未归一化被拒；
  安全：未确认禁导出双保险（接口 409 + DB 状态不动）、edited_fields 白名单外拒绝、
        导出只读确认快照（防确认后偷改）；
  边界：client_req_id 幂等重放（不重复留痕）、旧表迁移幂等（数据不丢）。

生成链用替身注入（不打模型），状态机/留痕/导出全部走真实实现。
"""
import json
import re

import pytest
from fastapi.testclient import TestClient

from app import db as appdb
from app.main import create_app

# 与 T-41 generate_draft 输出同构的草稿替身（含相对时间，覆盖归一化场景）
DRAFT = {
    "status": "draft",
    "category": {"fault_class": "显示异常", "severity": "中",
                 "confidence": "high", "candidates": ["附件故障"]},
    "fields": {
        "customer_contact": {"value": "张工 138****6721", "confidence": "high", "note": ""},
        "device_model": {"value": "A300", "confidence": "high", "note": ""},
        "serial_udi": {"value": None, "confidence": "missing", "note": "缺失"},
        "fault_symptom": {"value": "屏幕花屏", "confidence": "high", "note": ""},
        "occurred_at": {"value": "上周五收工前", "confidence": "low", "note": "待人工确认"},
    },
    "missing": ["serial_udi"],
    "questions": [{"field": "serial_udi",
                   "suggestion": "请提供设备铭牌上的序列号（或 UDI）",
                   "internal_only": True}],
    "ae_notice": False,
    # iter-v3：本文件验证普通无风险工单；明确提供完整风险结果。
    # 缺失 risk 的旧草稿场景另见 test_wo_risk_ack.py。
    "risk": {"risk_signal": "未提及风险影响", "risk_evidence": None,
             "risk_review_required": False, "assessment_status": "complete",
             "ack_required": False, "reasons": []},
    "notices": ["分类结果仅供人工参考，不自动派单（BR-007）"],
    "errors": [],
    "trace": {"classify": {"prompt_id": "P-CLASSIFY-001", "version": "v1",
                           "sha256": "abc", "model": "qwen3.8-flash", "usage": {}},
              "extract": {"prompt_id": "P-EXTRACT-001", "version": "v2",
                          "sha256": "def", "model": "qwen3.8-flash", "usage": {}}},
}

# 确认时的合法编辑：时间归一化为绝对日期 + 补全序列号（TD-04 口径字段）
GOOD_EDITS = {"occurred_at": "2026-12-04", "serial_udi": "TEST-4-0001"}

WO_NO_RE = re.compile(r"^WO-\d{8}-[DPSAOX]-\d{4}$")


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = tmp_path / "wo.db"
    conn = appdb.init_db(db_path)
    conn.close()
    app = create_app(db_path=db_path)
    monkeypatch.setattr("app.api.wo._generate", lambda text: dict(DRAFT))
    return TestClient(app), db_path


def _open(db_path):
    return appdb.connect(db_path)


def _create(client, text="客户报修：A300 屏幕花屏"):
    r = client.post("/api/workorders/draft", json={"source_text": text})
    assert r.status_code == 200
    return r.json()


# ---------- 正常 ----------

def test_draft_saved_and_retrievable(env):
    client, db_path = env
    body = _create(client)
    assert body["draft_id"] >= 1
    assert body["category"]["fault_class"] == "显示异常"
    assert body["fields"]["serial_udi"]["note"] == "缺失"
    conn = _open(db_path)
    row = conn.execute("SELECT * FROM workorder_drafts WHERE draft_id = ?",
                       (body["draft_id"],)).fetchone()
    conn.close()
    assert row is not None
    assert row["status"] == "draft"
    assert row["category_major"] == "显示异常"
    assert json.loads(row["fields_json"])["fault_symptom"]["value"] == "屏幕花屏"
    assert "trace" in json.loads(row["payload_json"])


def test_confirm_applies_edits_and_confirms(env):
    client, _ = env
    d = _create(client)
    r = client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"], "edited_fields": GOOD_EDITS})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "confirmed"
    fields = body["confirmed"]["fields"]
    assert fields["occurred_at"]["value"] == "2026-12-04"
    assert fields["serial_udi"]["value"] == "TEST-4-0001"
    changed = {c["field"] for c in body["changes"]}
    assert changed == {"occurred_at", "serial_udi"}


def test_confirm_audit_trail_complete(env):
    """留痕三要素：谁（actor）/何时（created_at）/改了什么（changes 逐字段新旧值）。"""
    client, db_path = env
    d = _create(client)
    r = client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"], "edited_fields": GOOD_EDITS})
    audit_id = r.json()["audit_id"]
    conn = _open(db_path)
    row = conn.execute("SELECT * FROM audit_logs WHERE audit_id = ?", (audit_id,)).fetchone()
    conn.close()
    assert row["entity_type"] == "workorder_draft"
    assert row["entity_id"] == d["draft_id"]
    assert row["action"] == "wo_confirm"
    assert row["actor"] == "admin"          # 谁
    assert row["created_at"]                # 何时
    detail = json.loads(row["detail_json"])  # 改了什么
    by_field = {c["field"]: c for c in detail["changes"]}
    assert by_field["occurred_at"]["old"] == "上周五收工前"
    assert by_field["occurred_at"]["new"] == "2026-12-04"
    assert by_field["serial_udi"]["old"] is None


def test_export_returns_payload_with_wo_no(env):
    client, _ = env
    d = _create(client)
    client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"], "edited_fields": GOOD_EDITS})
    r = client.post("/api/workorders/export", json={"draft_id": d["draft_id"]})
    assert r.status_code == 200
    payload = r.json()["export_payload"]
    # FMT-01b 工单编号：WO-YYYYMMDD-分类码-NNNN（显示异常→D）
    assert WO_NO_RE.match(payload["wo_no"])
    assert payload["wo_no"].split("-")[2] == "D"
    assert payload["fields"] == json.loads(json.dumps(
        {**DRAFT["fields"],
         "occurred_at": {"value": "2026-12-04", "confidence": "high", "note": ""},
         "serial_udi": {"value": "TEST-4-0001", "confidence": "high", "note": ""}}))
    assert payload["missing"] == []          # 确认后补全，缺失清单重算为空
    assert payload["confirmed_by"] == "admin"
    assert payload["exported_at"]


def test_export_audit_trail(env):
    client, db_path = env
    d = _create(client)
    client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"], "edited_fields": GOOD_EDITS})
    r = client.post("/api/workorders/export", json={"draft_id": d["draft_id"]})
    audit_id = r.json()["audit_id"]
    conn = _open(db_path)
    row = conn.execute("SELECT * FROM audit_logs WHERE audit_id = ?", (audit_id,)).fetchone()
    conn.close()
    assert row["action"] == "wo_export"
    assert json.loads(row["detail_json"])["wo_no"] == \
        r.json()["export_payload"]["wo_no"]


def test_discard_success(env):
    client, db_path = env
    d = _create(client)
    r = client.post("/api/workorders/discard", json={"draft_id": d["draft_id"]})
    assert r.status_code == 200
    assert r.json()["status"] == "discarded"
    conn = _open(db_path)
    row = conn.execute("SELECT status FROM workorder_drafts WHERE draft_id = ?",
                       (d["draft_id"],)).fetchone()
    conn.close()
    assert row["status"] == "discarded"      # discarded 进 CHECK 约束可持久化


# ---------- 异常 ----------

def test_export_unconfirmed_rejected_409(env):
    """FR-B-004 验收②：未点击确认的草稿尝试导出 → 拒绝并提示需人工确认。"""
    client, _ = env
    d = _create(client)
    r = client.post("/api/workorders/export", json={"draft_id": d["draft_id"]})
    assert r.status_code == 409
    body = r.json()
    assert body["error"]["code"] == "R-EXPORT-UNCONFIRMED"
    assert "确认" in body["error"]["message"]


def test_confirm_unknown_draft_404(env):
    client, _ = env
    r = client.post("/api/workorders/confirm", json={"draft_id": 99999})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "WO-NOT-FOUND"


def test_confirm_after_export_rejected(env):
    client, _ = env
    d = _create(client)
    client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"], "edited_fields": GOOD_EDITS})
    client.post("/api/workorders/export", json={"draft_id": d["draft_id"]})
    r = client.post("/api/workorders/confirm", json={"draft_id": d["draft_id"]})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "R-WO-STATE"
    r2 = client.post("/api/workorders/export", json={"draft_id": d["draft_id"]})
    assert r2.status_code == 409             # exported 是终态，不可重复导出


def test_discarded_cannot_confirm_or_export(env):
    client, _ = env
    d = _create(client)
    client.post("/api/workorders/discard", json={"draft_id": d["draft_id"]})
    r1 = client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"], "edited_fields": GOOD_EDITS})
    r2 = client.post("/api/workorders/export", json={"draft_id": d["draft_id"]})
    assert r1.status_code == 409 and r2.status_code == 409


def test_confirm_rejects_unnormalized_time(env):
    """裁定口径：确认前发生时间必须归一化为 YYYY-MM-DD[ HH:MM]（T-40 遗留），
    相对时间原话（"上周五收工前"）不编辑不能确认。"""
    client, _ = env
    d = _create(client)
    r = client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"],
        "edited_fields": {"serial_udi": "TEST-4-0001"}})   # 时间未改
    assert r.status_code == 400
    body = r.json()
    assert body["error"]["code"] == "R-FIELD-FORMAT"
    assert "occurred_at" in json.dumps(body["error"], ensure_ascii=False)


def test_confirm_rejects_bad_serial_and_enum(env):
    client, _ = env
    d = _create(client)
    r = client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"],
        "edited_fields": {"occurred_at": "2026-12-04", "serial_udi": "!!"}})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "R-FIELD-FORMAT"
    r2 = client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"],
        "edited_fields": {"occurred_at": "2026-12-04", "serial_udi": "TEST-4-0001",
                          "severity": "紧急"}})
    assert r2.status_code == 400
    assert r2.json()["error"]["code"] == "R-EDIT-VALUE"


# ---------- 安全 ----------

def test_unconfirmed_export_guard_at_db_level(env):
    """双保险：绕过前端禁用直接调接口被拒后，DB 状态仍为 draft、无导出留痕。"""
    client, db_path = env
    d = _create(client)
    r = client.post("/api/workorders/export", json={"draft_id": d["draft_id"]})
    assert r.status_code == 409
    conn = _open(db_path)
    row = conn.execute("SELECT status FROM workorder_drafts WHERE draft_id = ?",
                       (d["draft_id"],)).fetchone()
    n = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'wo_export'"
                     ).fetchone()[0]
    conn.close()
    assert row["status"] == "draft"
    assert n == 0


def test_edited_fields_whitelist(env):
    """白名单外的键（如越权改状态/编号）直接拒绝，不落库。"""
    client, db_path = env
    d = _create(client)
    r = client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"],
        "edited_fields": {"status": "exported", **GOOD_EDITS}})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "R-EDIT-WHITELIST"
    conn = _open(db_path)
    row = conn.execute("SELECT status FROM workorder_drafts WHERE draft_id = ?",
                       (d["draft_id"],)).fetchone()
    conn.close()
    assert row["status"] == "draft"


def test_export_reads_final_snapshot_not_tampered_fields(env):
    """导出只读确认时固化的 final_json：确认后即使 fields_json 被直接改库，导出不被污染。"""
    client, db_path = env
    d = _create(client)
    client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"], "edited_fields": GOOD_EDITS})
    conn = _open(db_path)
    conn.execute("UPDATE workorder_drafts SET fields_json = ? WHERE draft_id = ?",
                 (json.dumps({"device_model": {"value": "篡改型号",
                                               "confidence": "high", "note": ""}}),
                  d["draft_id"]))
    conn.commit()
    conn.close()
    payload = client.post("/api/workorders/export",
                          json={"draft_id": d["draft_id"]}).json()["export_payload"]
    assert payload["fields"]["device_model"]["value"] == "A300"      # 确认快照
    assert payload["fields"]["occurred_at"]["value"] == "2026-12-04"


# ---------- 边界 ----------

def test_client_req_id_idempotent_replay(env):
    """同一 client_req_id 重复提交：返回同一结果，不重复留痕、状态不回退。"""
    client, db_path = env
    d = _create(client)
    req = {"draft_id": d["draft_id"], "edited_fields": GOOD_EDITS,
           "client_req_id": "req-001"}
    r1 = client.post("/api/workorders/confirm", json=req)
    r2 = client.post("/api/workorders/confirm", json=req)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r2.json()["audit_id"] == r1.json()["audit_id"]
    assert r2.json()["changes"] == r1.json()["changes"]
    conn = _open(db_path)
    n = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'wo_confirm'"
                     ).fetchone()[0]
    conn.close()
    assert n == 1


def test_confirm_without_edits_allowed_when_normalized(env):
    """边界：时间已归一化时，零修改直接确认合法（核对无误即确认）。"""
    client, _ = env
    d = _create(client)
    client.post("/api/workorders/confirm", json={
        "draft_id": d["draft_id"],
        "edited_fields": {"occurred_at": "2026-12-04", "serial_udi": "TEST-4-0001"}})
    d2 = _create(client, text="二次生成")
    r = client.post("/api/workorders/confirm", json={
        "draft_id": d2["draft_id"],
        "edited_fields": {"occurred_at": "2026-12-04", "serial_udi": "TEST-4-0001"}})
    assert r.status_code == 200
    assert r.json()["changes"] == [{"field": "occurred_at", "old": "上周五收工前",
                                    "new": "2026-12-04"},
                                   {"field": "serial_udi", "old": None,
                                    "new": "TEST-4-0001"}]


def test_migrate_legacy_workorder_table_idempotent(tmp_path):
    """旧表（无 payload_json/final_json/wo_no，CHECK 不含 discarded）迁移：数据不丢、幂等。"""
    conn = appdb.connect(tmp_path / "legacy.db")
    # iter-v3.2：confirmed_by 已无 FK（不再引用 users(user_id)）
    conn.execute("""CREATE TABLE workorder_drafts (
        draft_id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_text TEXT NOT NULL,
        category_major TEXT, severity TEXT,
        fields_json TEXT, confidence_json TEXT, missing_json TEXT,
        status TEXT NOT NULL DEFAULT 'draft'
            CHECK (status IN ('draft','confirmed','exported')),
        confirmed_by INTEGER, confirmed_at TEXT,
        created_at TEXT NOT NULL DEFAULT (datetime('now')))""")
    conn.execute("INSERT INTO workorder_drafts (source_text, status) VALUES ('旧数据','draft')")
    conn.commit()
    appdb.init_db(conn)   # 建表脚本 + 自动迁移（幂等入口）
    from app.db.migrate import migrate_workorder_drafts
    migrate_workorder_drafts(conn)   # 再跑一次必须幂等
    cols = {r[1] for r in conn.execute("PRAGMA table_info(workorder_drafts)")}
    assert {"payload_json", "final_json", "wo_no"} <= cols
    rows = conn.execute("SELECT draft_id, source_text, status FROM workorder_drafts").fetchall()
    assert [(r["draft_id"], r["source_text"], r["status"]) for r in rows] == \
        [(1, "旧数据", "draft")]
    conn.execute("UPDATE workorder_drafts SET status = 'discarded'")  # 新 CHECK 放行
    conn.commit()
    conn.close()
