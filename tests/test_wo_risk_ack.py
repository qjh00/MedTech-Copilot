# -*- coding: utf-8 -*-
"""iter-v3 T2：风险统一兜底、确认勾选、历史 confirmed 导出补核对。"""
import json

import pytest
from fastapi.testclient import TestClient

from app import db as appdb
from app.main import create_app
from app.svc import wo as wo_svc

BASE_FIELDS = {
    "customer_contact": {"value": None, "confidence": "missing", "note": "缺失"},
    "device_model": {"value": "A300", "confidence": "high", "note": ""},
    "serial_udi": {"value": "TEST-4-0001", "confidence": "high", "note": ""},
    "fault_symptom": {"value": "屏幕花屏", "confidence": "high", "note": ""},
    "occurred_at": {"value": "2026-12-04", "confidence": "high", "note": ""},
}


def risk(*, required=False, status="complete", reasons=None):
    return {
        "risk_signal": "未提及风险影响",
        "risk_evidence": None,
        "risk_review_required": required,
        "assessment_status": status,
        "ack_required": required or status == "incomplete",
        "reasons": reasons or ([] if not required else ["model_review"]),
    }


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = tmp_path / "risk-ack.db"
    appdb.init_db(db_path).close()
    app = create_app(db_path=db_path)
    draft = {
        "status": "draft", "category": {"fault_class": "显示异常", "severity": "中"},
        "fields": json.loads(json.dumps(BASE_FIELDS)), "missing": [],
        "notices": [], "errors": [], "risk": risk(),
        "trace": {},
    }
    monkeypatch.setattr("app.api.wo._generate", lambda text: json.loads(json.dumps(draft)))
    return TestClient(app), db_path, draft


def create(client):
    res = client.post("/api/workorders/draft", json={"source_text": "A300 屏幕花屏"})
    assert res.status_code == 200
    return res.json()


def audit_count(db_path, action, draft_id):
    conn = appdb.connect(db_path)
    try:
        return conn.execute(
            "SELECT count(*) n FROM audit_logs WHERE entity_type='workorder_draft'"
            " AND entity_id=? AND action=?", (draft_id, action)).fetchone()["n"]
    finally:
        conn.close()


def row(db_path, draft_id):
    conn = appdb.connect(db_path)
    try:
        return conn.execute("SELECT * FROM workorder_drafts WHERE draft_id=?",
                            (draft_id,)).fetchone()
    finally:
        conn.close()


def test_finalize_risk_legacy_incomplete_always_requires_ack():
    out = wo_svc.finalize_risk("普通花屏", None, assessment_status="incomplete")
    assert out["assessment_status"] == "incomplete"
    assert out["ack_required"] is True
    assert "risk_assessment_incomplete" in out["reasons"]


def test_finalize_risk_danger_only_upgrades_and_keeps_signal():
    out = wo_svc.finalize_risk("设备突然停机", {
        "risk_signal": "未提及风险影响", "risk_evidence": None,
        "risk_review_required": False}, assessment_status="complete")
    assert out["risk_review_required"] is True
    assert out["ack_required"] is True
    assert out["matched_keyword"] == "突然停机"
    assert out["risk_signal"] == "未提及风险影响"


def test_finalize_risk_denial_is_not_upgraded():
    out = wo_svc.finalize_risk("未报告患者受到伤害，普通花屏", {
        "risk_signal": "明确否认风险影响", "risk_evidence": "未报告患者受到伤害",
        "risk_review_required": False}, assessment_status="complete")
    assert out["risk_review_required"] is False
    assert out["ack_required"] is False


def test_confirm_without_ack_returns_409_and_keeps_draft(env):
    client, db_path, draft = env
    draft["risk"] = risk(required=True)
    did = create(client)["draft_id"]
    for value in (None, False):
        payload = {"draft_id": did}
        if value is not None:
            payload["risk_acknowledged"] = value
        res = client.post("/api/workorders/confirm", json=payload)
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "R-RISK-ACK-REQUIRED"
    assert row(db_path, did)["status"] == "draft"
    assert row(db_path, did)["final_json"] is None
    assert audit_count(db_path, "wo_confirm", did) == 0


def test_confirm_with_ack_saves_snapshot_and_idempotent_replay(env):
    client, db_path, draft = env
    draft["risk"] = risk(required=True)
    did = create(client)["draft_id"]
    body = {"draft_id": did, "client_req_id": "req-risk-1", "risk_acknowledged": True}
    first = client.post("/api/workorders/confirm", json=body)
    assert first.status_code == 200, first.text
    confirmed = first.json()["confirmed"]
    assert confirmed["risk_ack"]["acknowledged"] is True
    assert confirmed["risk_ack"]["source"] == "confirm"
    assert confirmed["risk"]["risk_review_required"] is True

    replay = client.post("/api/workorders/confirm", json={
        "draft_id": did, "client_req_id": "req-risk-1"})
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert replay.json()["audit_id"] == first.json()["audit_id"]
    assert audit_count(db_path, "wo_confirm", did) == 1

    other = client.post("/api/workorders/confirm", json={
        "draft_id": did, "client_req_id": "req-risk-2", "risk_acknowledged": True})
    assert other.status_code == 409


def test_old_draft_without_risk_requires_ack(env):
    client, db_path, draft = env
    draft["risk"] = None
    did = create(client)["draft_id"]
    res = client.post("/api/workorders/confirm", json={"draft_id": did})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "R-RISK-ACK-REQUIRED"
    ok = client.post("/api/workorders/confirm", json={
        "draft_id": did, "risk_acknowledged": True})
    assert ok.status_code == 200


def _insert_historical_confirmed(db_path, *, final_risk="missing", payload_risk="missing"):
    conn = appdb.connect(db_path)
    try:
        # iter-v3.2：新 users 表是 id TEXT 主键，不再有 user_id INTEGER
        # confirmed_by 存 username 字符串（不再需要查 users 表取 user_id）
        uid = "admin"
        payload = {"notices": []}
        if payload_risk != "missing":
            payload["risk"] = payload_risk
        final = {"category": {"fault_class": "显示异常", "severity": "中"},
                 "fields": BASE_FIELDS, "missing": [], "notices": []}
        if final_risk != "missing":
            final["risk"] = final_risk
        cur = conn.execute(
            "INSERT INTO workorder_drafts (source_text,status,category_major,severity,"
            "fields_json,missing_json,confidence_json,payload_json,final_json,"
            "confirmed_by,confirmed_at) VALUES (?, 'confirmed', '显示异常','中',?,?,?,?,?,?,"
            " datetime('now'))",
            ("历史工单", json.dumps(BASE_FIELDS, ensure_ascii=False), "[]", "{}",
             json.dumps(payload, ensure_ascii=False), json.dumps(final, ensure_ascii=False), uid))
        did = cur.lastrowid
        conn.execute("INSERT INTO audit_logs(entity_type,entity_id,action,actor,detail_json)"
                     " VALUES('workorder_draft',?,'wo_confirm','admin',?)",
                     (did, json.dumps({"client_req_id": "old", "changes": []})))
        conn.commit()
        return did
    finally:
        conn.close()


def test_historical_confirmed_requires_export_supplement(env):
    client, db_path, _ = env
    did = _insert_historical_confirmed(db_path)
    before = row(db_path, did)
    blocked = client.post("/api/workorders/export", json={"draft_id": did})
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "R-RISK-ACK-REQUIRED"
    assert row(db_path, did)["status"] == "confirmed"
    assert row(db_path, did)["wo_no"] is None
    assert audit_count(db_path, "wo_risk_ack_supplement", did) == 0

    ok = client.post("/api/workorders/export", json={
        "draft_id": did, "risk_acknowledged": True})
    assert ok.status_code == 200, ok.text
    payload = ok.json()["export_payload"]
    assert payload["risk_ack"]["source"] == "pre_export_supplement"
    after = row(db_path, did)
    assert after["status"] == "exported"
    assert after["final_json"] == before["final_json"]
    assert after["confirmed_at"] == before["confirmed_at"]
    assert audit_count(db_path, "wo_risk_ack_supplement", did) == 1
    assert audit_count(db_path, "wo_export", did) == 1


def test_historical_incomplete_with_false_review_still_requires_export(env):
    client, db_path, _ = env
    incomplete = {"risk_signal": None, "risk_evidence": None,
                  "risk_review_required": False,
                  "assessment_status": "incomplete"}
    did = _insert_historical_confirmed(db_path, final_risk=incomplete,
                                       payload_risk=incomplete)
    res = client.post("/api/workorders/export", json={"draft_id": did})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "R-RISK-ACK-REQUIRED"


@pytest.mark.parametrize("partial", [
    {"assessment_status": "complete"},
    {"assessment_status": "complete", "risk_review_required": False},
    {"assessment_status": "complete", "ack_required": False},
    {"assessment_status": "complete", "risk_review_required": "false",
     "ack_required": False},
])
def test_historical_partial_complete_risk_cannot_bypass_export(env, partial):
    client, db_path, _ = env
    did = _insert_historical_confirmed(db_path, final_risk=partial,
                                       payload_risk=partial)
    res = client.post("/api/workorders/export", json={"draft_id": did})
    assert res.status_code == 409, (partial, res.text)
    assert res.json()["error"]["code"] == "R-RISK-ACK-REQUIRED"


@pytest.mark.parametrize("value", ["true", "yes", 1, "false", 0])
def test_non_boolean_risk_ack_is_not_accepted(env, value):
    client, db_path, draft = env
    draft["risk"] = risk(required=True)
    did = create(client)["draft_id"]
    res = client.post("/api/workorders/confirm",
                      json={"draft_id": did, "risk_acknowledged": value})
    assert res.status_code == 409, (value, res.status_code, res.text)
    assert res.json()["error"]["code"] == "R-RISK-ACK-REQUIRED"
    assert row(db_path, did)["status"] == "draft"


@pytest.mark.parametrize("value", ["true", 1, "yes"])
def test_export_non_boolean_risk_ack_is_not_accepted(env, value):
    client, db_path, _ = env
    did = _insert_historical_confirmed(db_path)
    res = client.post("/api/workorders/export",
                      json={"draft_id": did, "risk_acknowledged": value})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "R-RISK-ACK-REQUIRED"
    assert row(db_path, did)["status"] == "confirmed"
    assert audit_count(db_path, "wo_risk_ack_supplement", did) == 0


def test_next_wo_no_failure_rolls_back_supplement(env, monkeypatch):
    from app.svc import wo as wo_module
    _, db_path, _ = env
    did = _insert_historical_confirmed(db_path)

    def fail_wo_no(conn, category):
        raise RuntimeError("injected wo-no failure")

    monkeypatch.setattr(wo_module, "_next_wo_no", fail_wo_no)
    conn = appdb.connect(db_path)
    try:
        with pytest.raises(RuntimeError, match="injected wo-no"):
            wo_module.export_draft(conn, did, risk_acknowledged=True)
        assert conn.in_transaction is False
        # 同一连接在回滚后也不能看到未提交的补核对审计。
        n = conn.execute("SELECT count(*) FROM audit_logs WHERE action=?",
                         ("wo_risk_ack_supplement",)).fetchone()[0]
        assert n == 0
    finally:
        conn.close()
    assert row(db_path, did)["status"] == "confirmed"
    assert audit_count(db_path, "wo_risk_ack_supplement", did) == 0


def test_load_huge_id_returns_404_not_500(env):
    client, _, _ = env
    res = client.post("/api/workorders/load", json={"draft_id": 10 ** 100})
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "WO-NOT-FOUND"


def test_historical_no_ack_required_can_export_without_new_ack(env):
    client, db_path, _ = env
    safe = risk(required=False)
    did = _insert_historical_confirmed(db_path, final_risk=safe, payload_risk=safe)
    res = client.post("/api/workorders/export", json={"draft_id": did})
    assert res.status_code == 200, res.text
    assert audit_count(db_path, "wo_risk_ack_supplement", did) == 0


def test_export_audit_failure_rolls_back_status_wo_no_and_supplement(env, monkeypatch):
    from app.svc import wo as wo_module
    client, db_path, _ = env
    did = _insert_historical_confirmed(db_path)
    before = row(db_path, did)

    def fail_export_audit(conn, draft_id, action, actor, detail):
        if action == "wo_export":
            raise RuntimeError("injected audit failure")
        return 1

    monkeypatch.setattr(wo_module, "_audit", fail_export_audit)
    conn = appdb.connect(db_path)
    try:
        with pytest.raises(RuntimeError, match="injected"):
            wo_module.export_draft(conn, did, risk_acknowledged=True)
    finally:
        conn.close()
    after = row(db_path, did)
    assert after["status"] == "confirmed"
    assert after["wo_no"] is None
    assert after["final_json"] == before["final_json"]
    assert audit_count(db_path, "wo_risk_ack_supplement", did) == 0
    assert audit_count(db_path, "wo_export", did) == 0


def test_load_api_returns_draft_or_404(env):
    client, _, _ = env
    did = create(client)["draft_id"]
    res = client.post("/api/workorders/load", json={"draft_id": did})
    assert res.status_code == 200
    assert res.json()["draft_id"] == did and res.json()["status"] == "draft"
    missing = client.post("/api/workorders/load", json={"draft_id": 99999})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "WO-NOT-FOUND"
