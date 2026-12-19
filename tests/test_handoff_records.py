# -*- coding: utf-8 -*-
"""iter-v4 T3：转人工交接单后端测试（迁移/幂等/编辑/处理/异常/审计）。"""
import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import create_app
from app.svc.chat import AI_NOTICE, ChatResult


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = tmp_path / "handoff.db"
    conn = db.init_db(db_path)
    conn.close()
    app = create_app(db_path=db_path)

    def fake_ask(question, **kwargs):
        if question == "拒答问":
            return ChatResult(ok=False, state="S-10", refusal_code="E-01",
                              refusal_category="E-01",
                              refusal_reason="资料中未找到相关依据，请转人工处理。",
                              handoff=True, ai_notice=AI_NOTICE,
                              evidence={"model": {"run_id": 1}})
        return ChatResult(ok=True, state="S-06",
                          answer="根据资料，显示异常排查：检查信号线缆连接。",
                          citations=[], ai_notice=AI_NOTICE,
                          run_id=42, evidence={"model": {"run_id": 42}})

    monkeypatch.setattr("app.api.chat._ask", fake_ask)
    client = TestClient(app)
    return {"client": client, "db_path": db_path}


def _new_msg(client, question="花屏怎么办？"):
    return client.post("/api/chat/query", json={"question": question}).json()["run_id"]


def _handoff(client, msg_id=None, headers=None):
    msg_id = msg_id or _new_msg(client)
    r = client.post("/api/chat/handoff", json={"msg_id": msg_id}, headers=headers or {})
    return msg_id, r


# ---------------- 创建 / 幂等 ----------------

def test_handoff_creates_record_with_fields_and_audit(env):
    client = env["client"]
    msg_id, r = _handoff(client)
    assert r.status_code == 200
    body = r.json()
    rec = body["handoff_record"]
    assert isinstance(rec["handoff_id"], int)
    assert rec["msg_id"] == msg_id
    assert rec["question"] == "花屏怎么办？"
    assert rec["conclusion"].startswith("根据资料")
    assert rec["reason"] == "人工转交"
    assert rec["status"] == "handed_off"
    assert rec["extra_note"] is None
    assert rec["created_at"]
    # 既有响应字段保留
    assert "handoff_summary" in body and "escalation_hint" in body

    conn = db.connect(env["db_path"])
    try:
        actions = [r[0] for r in conn.execute(
            "SELECT action FROM audit_logs WHERE action IN ('chat_handoff','handoff_create')"
        ).fetchall()]
        assert "chat_handoff" in actions
        assert "handoff_create" in actions
    finally:
        conn.close()


def test_handoff_idempotent_keeps_extra_note(env):
    client = env["client"]
    msg_id, r1 = _handoff(client)
    hid = r1.json()["handoff_record"]["handoff_id"]

    patched = client.patch(f"/api/handoff/{hid}", json={"extra_note": "现场已联系张工"}).json()
    assert patched["ok"] is True

    r2 = client.post("/api/chat/handoff", json={"msg_id": msg_id})
    assert r2.status_code == 200
    rec2 = r2.json()["handoff_record"]
    assert rec2["handoff_id"] == hid
    assert rec2["extra_note"] == "现场已联系张工"

    conn = db.connect(env["db_path"])
    try:
        n = conn.execute("SELECT COUNT(*) FROM handoff_records").fetchone()[0]
        assert n == 1
    finally:
        conn.close()


def test_handoff_refusal_initial_values(env):
    client = env["client"]
    msg_id = _new_msg(client, "拒答问")
    body = client.post("/api/chat/handoff", json={"msg_id": msg_id}).json()
    rec = body["handoff_record"]
    assert rec["question"] == "拒答问"
    assert "资料中未找到" in rec["conclusion"]
    assert "资料中未找到" in rec["reason"]
    assert body["handoff_summary"]["header"].startswith("拒答转人工")


def test_handoff_unknown_msg_404(env):
    r = env["client"].post("/api/chat/handoff", json={"msg_id": "r-2000-01-01-9999"})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "MSG-NOT-FOUND"


# ---------------- 读取 ----------------

def test_get_by_id_and_by_msg(env):
    client = env["client"]
    msg_id, r = _handoff(client)
    hid = r.json()["handoff_record"]["handoff_id"]

    by_id = client.get(f"/api/handoff/{hid}").json()
    assert by_id["ok"] is True and by_id["handoff"]["handoff_id"] == hid

    by_msg = client.get(f"/api/handoff/by-msg/{msg_id}").json()
    assert by_msg["ok"] is True and by_msg["handoff"]["handoff_id"] == hid

    missing_msg = client.get("/api/handoff/by-msg/r-2000-01-01-0001").json()
    assert missing_msg["ok"] is True and missing_msg["handoff"] is None


def test_get_unknown_id_404(env):
    r = env["client"].get("/api/handoff/999999")
    assert r.status_code == 404
    body = r.json()
    assert body["ok"] is False and body["error"]["code"] == "HANDOFF-NOT-FOUND"


# ---------------- 修改 ----------------

def test_patch_updates_and_trims_and_audits(env):
    client = env["client"]
    _, r = _handoff(client)
    hid = r.json()["handoff_record"]["handoff_id"]

    res = client.patch(f"/api/handoff/{hid}", json={
        "question": "  更新后的问题  ",
        "conclusion": " 更新后的结论 ",
        "reason": " 人工复核 ",
        "extra_note": "  补充现场信息  ",
    })
    assert res.status_code == 200
    h = res.json()["handoff"]
    assert h["question"] == "更新后的问题"
    assert h["conclusion"] == "更新后的结论"
    assert h["reason"] == "人工复核"
    assert h["extra_note"] == "补充现场信息"
    assert h["updated_at"]

    # 刷新后仍在
    again = client.get(f"/api/handoff/{hid}").json()["handoff"]
    assert again["extra_note"] == "补充现场信息"

    conn = db.connect(env["db_path"])
    try:
        n = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action='handoff_update'").fetchone()[0]
        assert n == 1
    finally:
        conn.close()


def test_patch_validation_errors(env):
    client = env["client"]
    _, r = _handoff(client)
    hid = r.json()["handoff_record"]["handoff_id"]

    # 无字段
    empty = client.patch(f"/api/handoff/{hid}", json={})
    assert empty.status_code == 400 and empty.json()["error"]["code"] == "HANDOFF-EMPTY"

    # 未知字段（pydantic extra=forbid → 统一 400）
    unknown = client.patch(f"/api/handoff/{hid}", json={"status": "processed"})
    assert unknown.status_code == 400

    # question 空白
    blank = client.patch(f"/api/handoff/{hid}", json={"question": "   "})
    assert blank.status_code == 400 and blank.json()["error"]["code"] == "HANDOFF-FIELD-INVALID"

    # 超长
    long_q = client.patch(f"/api/handoff/{hid}", json={"question": "字" * 2001})
    assert long_q.status_code == 400
    long_c = client.patch(f"/api/handoff/{hid}", json={"conclusion": "字" * 5001})
    assert long_c.status_code == 400
    long_r = client.patch(f"/api/handoff/{hid}", json={"reason": "字" * 1001})
    assert long_r.status_code == 400
    long_n = client.patch(f"/api/handoff/{hid}", json={"extra_note": "字" * 2001})
    assert long_n.status_code == 400

    # 边界值可通过
    ok_edge = client.patch(f"/api/handoff/{hid}", json={"question": "字" * 2000, "extra_note": "字" * 2000})
    assert ok_edge.status_code == 200


def test_patch_unknown_id_404(env):
    r = env["client"].patch("/api/handoff/999999", json={"extra_note": "x"})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "HANDOFF-NOT-FOUND"


# ---------------- 标记已处理 ----------------

def test_process_then_locked_and_idempotent(env):
    client = env["client"]
    _, r = _handoff(client)
    hid = r.json()["handoff_record"]["handoff_id"]

    first = client.post(f"/api/handoff/{hid}/process")
    assert first.status_code == 200
    h = first.json()["handoff"]
    assert h["status"] == "processed"
    assert h["processed_by"] == "admin"
    assert h["processed_at"]

    second = client.post(f"/api/handoff/{hid}/process")
    assert second.status_code == 200
    assert second.json()["handoff"]["status"] == "processed"

    locked = client.patch(f"/api/handoff/{hid}", json={"extra_note": "再改一下"})
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "HANDOFF-LOCKED"
    # 内容未被覆盖
    assert client.get(f"/api/handoff/{hid}").json()["handoff"]["extra_note"] is None

    conn = db.connect(env["db_path"])
    try:
        n = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action='handoff_process'").fetchone()[0]
        assert n == 1
    finally:
        conn.close()


def test_process_unknown_id_404(env):
    r = env["client"].post("/api/handoff/999999/process")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "HANDOFF-NOT-FOUND"


# ---------------- 登录用户作为 actor ----------------

def test_actor_from_bearer_token(env):
    client = env["client"]
    admin_login = client.post("/api/auth/login", json={"username": "admin", "password": "admin"}).json()
    admin_h = {"Authorization": f"Bearer {admin_login['token']}"}
    created = client.post("/api/users", headers=admin_h, json={
        "username": "engineer01", "password": "engineer123", "role": "engineer",
    }).json()
    assert created["ok"] is True
    eng_token = client.post("/api/auth/login", json={
        "username": "engineer01", "password": "engineer123"}).json()["token"]
    eng_h = {"Authorization": f"Bearer {eng_token}"}

    _, r = _handoff(client, headers=eng_h)
    hid = r.json()["handoff_record"]["handoff_id"]
    conn = db.connect(env["db_path"])
    try:
        row = conn.execute("SELECT created_by FROM handoff_records WHERE handoff_id=?", (hid,)).fetchone()
        assert row["created_by"] == "engineer01"
    finally:
        conn.close()

    client.patch(f"/api/handoff/{hid}", headers=eng_h, json={"extra_note": "工程师补充"})
    done = client.post(f"/api/handoff/{hid}/process", headers=eng_h).json()["handoff"]
    assert done["processed_by"] == "engineer01"


# ---------------- 迁移幂等 ----------------

def test_migration_idempotent(env):
    db_path = env["db_path"]
    conn = db.init_db(db_path)
    conn.close()
    conn = db.init_db(db_path)
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        assert "handoff_records" in tables
    finally:
        conn.close()


# ---------------- 无效 token 不得当作 legacy admin ----------------

def test_invalid_bearer_rejected_on_handoff_endpoints(env):
    client = env["client"]
    msg_id, r = _handoff(client)
    hid = r.json()["handoff_record"]["handoff_id"]
    bad = {"Authorization": "Bearer invalid-token-xyz"}

    for method, url, payload in [
        ("get", f"/api/handoff/{hid}", None),
        ("get", f"/api/handoff/by-msg/{msg_id}", None),
        ("patch", f"/api/handoff/{hid}", {"extra_note": "越权修改"}),
        ("post", f"/api/handoff/{hid}/process", None),
        ("post", "/api/chat/handoff", {"msg_id": msg_id}),
    ]:
        kwargs = {"headers": bad}
        if payload is not None:
            kwargs["json"] = payload
        resp = getattr(client, method)(url, **kwargs)
        assert resp.status_code == 401, (method, url, resp.text)
        assert resp.json()["error"]["code"] == "NOT_AUTHORIZED"
    # 内容未被越权修改
    assert client.get(f"/api/handoff/{hid}").json()["handoff"]["extra_note"] is None
