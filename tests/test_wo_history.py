# -*- coding: utf-8 -*-
"""iter-v4 T5：工单草稿归属（created_by）与历史列表/归属校验测试。"""
import json

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import create_app


def _fake_draft(text):
    return {
        "status": "draft",
        "category": {"fault_class": "显示异常", "severity": "中",
                     "confidence": "high", "candidates": []},
        "fields": {
            "customer_contact": {"value": None, "confidence": "missing", "note": "缺失"},
            "device_model": {"value": "A300", "confidence": "high", "note": ""},
            "serial_udi": {"value": "TEST-4-0001", "confidence": "high", "note": ""},
            "fault_symptom": {"value": "花屏", "confidence": "high", "note": ""},
            "occurred_at": {"value": "2026-12-12", "confidence": "high", "note": ""},
        },
        "missing": ["customer_contact"],
        "questions": [],
        "ae_notice": False,
        "notices": [],
        "errors": [],
        "risk": {
            "risk_signal": "未提及风险影响", "risk_evidence": None,
            "risk_review_required": False, "ack_required": False,
            "assessment_status": "complete", "reasons": [],
        },
        "trace": {},
    }


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = tmp_path / "wo.db"
    conn = db.init_db(db_path)
    conn.close()
    app = create_app(db_path=db_path)
    monkeypatch.setattr("app.api.wo._generate", _fake_draft)
    client = TestClient(app)

    admin_token = client.post("/api/auth/login", json={
        "username": "admin", "password": "admin"}).json()["token"]
    admin_h = {"Authorization": f"Bearer {admin_token}"}
    for name in ("usera", "userb"):
        r = client.post("/api/users", headers=admin_h, json={
            "username": name, "password": f"{name}pass123", "role": "engineer"})
        assert r.status_code == 201, r.text
    tok_a = client.post("/api/auth/login", json={
        "username": "usera", "password": "userapass123"}).json()["token"]
    tok_b = client.post("/api/auth/login", json={
        "username": "userb", "password": "userbpass123"}).json()["token"]
    return {
        "client": client, "db_path": db_path,
        "admin_h": admin_h,
        "ha": {"Authorization": f"Bearer {tok_a}"},
        "hb": {"Authorization": f"Bearer {tok_b}"},
    }


def _create(client, headers=None, text="客户报修 A300 花屏，SN TEST-4-0001，2026-12-12 发现"):
    r = client.post("/api/workorders/draft", json={"source_text": text}, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()["draft_id"]


# ---------------- 创建与本人列表 ----------------

def test_create_records_creator_and_list_sorted(env):
    c = env["client"]
    id1 = _create(c, env["ha"], text="第一张草稿：" + "甲" * 60)
    id2 = _create(c, env["ha"], text="第二张草稿")

    r = c.get("/api/workorders/drafts", headers=env["ha"])
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    drafts = body["drafts"]
    assert [d["draft_id"] for d in drafts] == [id2, id1]
    d = drafts[0]
    assert set(d) >= {"draft_id", "status", "wo_no", "created_at", "confirmed_at",
                      "source_preview", "device_model", "fault_symptom", "created_by"}
    assert d["status"] == "draft"
    assert d["created_by"] == "usera"
    assert d["device_model"] == "A300"
    assert d["fault_symptom"] == "花屏"
    preview = next(x["source_preview"] for x in drafts if x["draft_id"] == id1)
    assert len(preview) == 40
    assert preview.startswith("第一张草稿：")


def test_default_excludes_discarded_and_status_filter(env):
    c = env["client"]
    keep = _create(c, env["ha"], text="保留草稿")
    gone = _create(c, env["ha"], text="要放弃的草稿")
    r = c.post("/api/workorders/discard", json={"draft_id": gone}, headers=env["ha"])
    assert r.status_code == 200

    default_ids = [d["draft_id"] for d in c.get("/api/workorders/drafts", headers=env["ha"]).json()["drafts"]]
    assert keep in default_ids and gone not in default_ids

    only_discarded = c.get("/api/workorders/drafts?status=discarded", headers=env["ha"]).json()["drafts"]
    assert [d["draft_id"] for d in only_discarded] == [gone]

    only_draft = c.get("/api/workorders/drafts?status=draft", headers=env["ha"]).json()["drafts"]
    assert [d["draft_id"] for d in only_draft] == [keep]

    bad = c.get("/api/workorders/drafts?status=nope", headers=env["ha"])
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "INVALID-STATUS"


def test_limit_and_clamp(env):
    c = env["client"]
    ids = [_create(c, env["ha"], text=f"草稿 {i}") for i in range(3)]
    two = c.get("/api/workorders/drafts?limit=2", headers=env["ha"]).json()["drafts"]
    assert len(two) == 2
    assert [d["draft_id"] for d in two] == [ids[2], ids[1]]

    one = c.get("/api/workorders/drafts?limit=0", headers=env["ha"]).json()["drafts"]
    assert len(one) == 1

    big = c.get("/api/workorders/drafts?limit=999", headers=env["ha"]).json()["drafts"]
    assert len(big) == 3


# ---------------- 归属与历史 NULL ----------------

def test_legacy_null_visible_to_all_and_user_isolation(env):
    c = env["client"]
    # 历史无归属草稿（模拟迁移前数据）
    conn = db.connect(env["db_path"])
    try:
        cur = conn.execute(
            "INSERT INTO workorder_drafts (source_text, fields_json, status, created_by)"
            " VALUES (?, ?, 'draft', NULL)",
            ("迁移前历史草稿", json.dumps({"device_model": {"value": "B200"}})))
        legacy_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    a_id = _create(c, env["ha"], text="A 的草稿")
    b_id = _create(c, env["hb"], text="B 的草稿")

    a_rows = c.get("/api/workorders/drafts", headers=env["ha"]).json()["drafts"]
    a_ids = {d["draft_id"]: d for d in a_rows}
    assert a_id in a_ids and legacy_id in a_ids and b_id not in a_ids
    assert a_ids[legacy_id]["created_by"] is None

    b_rows = c.get("/api/workorders/drafts", headers=env["hb"]).json()["drafts"]
    b_ids = {d["draft_id"]: d for d in b_rows}
    assert b_id in b_ids and legacy_id in b_ids and a_id not in b_ids
    assert b_ids[legacy_id]["created_by"] is None

    # 历史无归属草稿可被任意已登录用户按 ID 加载
    assert c.post("/api/workorders/load", json={"draft_id": legacy_id}, headers=env["hb"]).status_code == 200


def test_other_user_direct_operations_forbidden(env):
    c = env["client"]
    draft_id = _create(c, env["ha"], text="A 的草稿")

    calls = [
        ("/api/workorders/load", {"draft_id": draft_id}),
        ("/api/workorders/confirm", {"draft_id": draft_id, "client_req_id": "x-1"}),
        ("/api/workorders/export", {"draft_id": draft_id}),
        ("/api/workorders/discard", {"draft_id": draft_id}),
        ("/api/workorders/push", {"draft_id": draft_id}),
    ]
    for url, payload in calls:
        r = c.post(url, json=payload, headers=env["hb"])
        assert r.status_code == 403, (url, r.text)
        assert r.json()["error"]["code"] == "WO-FORBIDDEN"

    # A 的草稿未受影响
    loaded = c.post("/api/workorders/load", json={"draft_id": draft_id}, headers=env["ha"])
    assert loaded.status_code == 200
    assert loaded.json()["status"] == "draft"

    # B 不能通过自己在 B 名下新建的草稿越权？自己的草稿可正常加载
    b_id = _create(c, env["hb"], text="B 自己的草稿")
    assert c.post("/api/workorders/load", json={"draft_id": b_id}, headers=env["hb"]).status_code == 200


def test_no_token_keeps_legacy_behavior(env):
    c = env["client"]
    # 无 token 创建 → created_by=admin
    legacy_created = _create(c, headers={}, text="无令牌创建的草稿")
    conn = db.connect(env["db_path"])
    try:
        owner = conn.execute(
            "SELECT created_by FROM workorder_drafts WHERE draft_id = ?",
            (legacy_created,)).fetchone()["created_by"]
        assert owner == "admin"
    finally:
        conn.close()

    a_id = _create(c, env["ha"], text="A 的草稿")
    # 无 token 列表：只见 admin 自己 + 无归属，不见 A 的草稿
    rows = c.get("/api/workorders/drafts").json()["drafts"]
    ids = {d["draft_id"] for d in rows}
    assert legacy_created in ids and a_id not in ids

    # 无 token 按 ID 加载旧调用仍可用（不做归属校验）
    assert c.post("/api/workorders/load", json={"draft_id": a_id}).status_code == 200


def test_confirm_uses_authenticated_actor(env):
    c = env["client"]
    draft_id = _create(c, env["ha"], text="A 的草稿")
    r = c.post("/api/workorders/confirm", json={
        "draft_id": draft_id, "client_req_id": "confirm-1",
    }, headers=env["ha"])
    assert r.status_code == 200, r.text
    conn = db.connect(env["db_path"])
    try:
        audit = conn.execute(
            "SELECT actor FROM audit_logs WHERE entity_type='workorder_draft' AND entity_id=?"
            " AND action='wo_confirm'", (draft_id,)).fetchone()
        assert audit["actor"] == "usera"
    finally:
        conn.close()


# ---------------- 迁移幂等 ----------------

def test_migration_owner_idempotent(env):
    db_path = env["db_path"]
    conn = db.init_db(db_path)
    conn.close()
    conn = db.init_db(db_path)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(workorder_drafts)").fetchall()}
        assert "created_by" in cols
    finally:
        conn.close()


def test_migrate_cli_creates_schema_on_fresh_db_and_is_idempotent(tmp_path):
    """serve.ps1 调用的 `python -m app.db.migrate` 必须能在空库直接建表并幂等。"""
    from app.db import migrate

    p = tmp_path / "fresh_migrate.db"
    migrate.main([str(p)])
    migrate.main([str(p)])
    conn = db.connect(p)
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"users", "workorder_drafts", "handoff_records", "chunks"} <= tables
        assert conn.execute("SELECT COUNT(*) FROM users WHERE username='admin'").fetchone()[0] == 1
        cols = {r[1] for r in conn.execute("PRAGMA table_info(workorder_drafts)").fetchall()}
        assert "created_by" in cols
    finally:
        conn.close()


# ---------------- 无效/吊销 token 不得回退 legacy admin ----------------

def test_invalid_bearer_returns_not_authorized_and_cannot_read_draft(env):
    """带无效 Authorization 头 ≠ 无 Authorization 头：必须 401 NOT_AUTHORIZED。"""
    c = env["client"]
    draft_id = _create(c, env["ha"], text="A 的敏感草稿")
    bad = {"Authorization": "Bearer invalid-token-xyz"}

    r = c.get("/api/workorders/drafts", headers=bad)
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "NOT_AUTHORIZED"

    r = c.post("/api/workorders/load", json={"draft_id": draft_id}, headers=bad)
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "NOT_AUTHORIZED"
    assert "A 的敏感草稿" not in r.text

    # 格式非法但确实带了 Authorization 头，也不得回退 legacy admin
    malformed = {"Authorization": "Basic abc"}
    assert c.get("/api/workorders/drafts", headers=malformed).status_code == 401

    # 生成草稿也必须先鉴权：不得偷偷生成并记到 admin 名下
    conn = db.connect(env["db_path"])
    try:
        before = conn.execute("SELECT COUNT(*) FROM workorder_drafts").fetchone()[0]
    finally:
        conn.close()
    r = c.post("/api/workorders/draft", json={"source_text": "未授权生成"}, headers=bad)
    assert r.status_code == 401, r.text
    conn = db.connect(env["db_path"])
    try:
        after = conn.execute("SELECT COUNT(*) FROM workorder_drafts").fetchone()[0]
    finally:
        conn.close()
    assert after == before


def test_revoked_token_returns_not_authorized_on_workorders(env):
    """停用账号吊销会话后，旧 token 调工单接口必须 NOT_AUTHORIZED（现有会话立即失效）。"""
    c = env["client"]
    draft_id = _create(c, env["ha"], text="A 的草稿")
    usera_token = env["ha"]["Authorization"].split()[1]
    users = c.get("/api/users", headers=env["admin_h"]).json()["users"]
    usera = next(u for u in users if u["username"] == "usera")
    assert c.post(f"/api/users/{usera['id']}/disable", headers=env["admin_h"]).status_code == 200

    # /api/auth/me 契约仍保持 200 + ok:false
    me = c.get("/api/auth/me", headers=env["ha"]).json()
    assert me["ok"] is False and me["error"]["code"] == "NOT_AUTHORIZED"

    r = c.post("/api/workorders/load", json={"draft_id": draft_id}, headers=env["ha"])
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "NOT_AUTHORIZED"
    r = c.get("/api/workorders/drafts", headers=env["ha"])
    assert r.status_code == 401 and r.json()["error"]["code"] == "NOT_AUTHORIZED"
    assert usera_token in env["ha"]["Authorization"]
