# -*- coding: utf-8 -*-
"""T-50 期资料检测 + 治理清单测试（TDD 先行，FR-G-001/005）。

覆盖四类场景：
  正常：注入过期样本→清单命中（判定依据/建议动作）；全生效无误报；处理留痕完整；导出全字段；
  异常：未知 issue 404、非法 action/扫描类型 400、状态机非法迁移 409；
  安全：扫描/处理均不修改知识库（BR-008 快照比对）；治理模块不含知识库写语句（源码断言）；
  边界：重复扫描幂等（不重复开单、done 不重置）；复核周期阈值边界（365/366 天）。

检测为确定性程序（零模型），知识库样本由测试直接注入。
"""
import json
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app import db as appdb
from app.main import create_app
from app.svc import gov as gov_svc


def _open(db_path):
    return appdb.connect(db_path)


def _seed(conn):
    """注入知识库样本：文档 1（作废版本带片段=过期样本 + 生效版本新日期）。

    返回 {"doc_id", "obsolete_vid", "active_vid"}。
    """
    cur = conn.execute(
        "INSERT INTO documents (title, source, license) VALUES ('A300 说明书', '模拟语料', '内部培训')")
    doc_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO document_versions (doc_id, rev, effective_date, status, file_path, sha256)"
        " VALUES (?, 'Rev.A', ?, 'obsolete', '/a.pdf', 'aaa')",
        (doc_id, (date.today() - timedelta(days=30)).isoformat()))
    obsolete_vid = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO document_versions (doc_id, rev, effective_date, status, file_path, sha256)"
        " VALUES (?, 'Rev.B', ?, 'active', '/b.pdf', 'bbb')",
        (doc_id, (date.today() - timedelta(days=10)).isoformat()))
    active_vid = cur.lastrowid
    conn.execute("INSERT INTO chunks (version_id, text) VALUES (?, '旧版内容片段')",
                 (obsolete_vid,))
    conn.execute("INSERT INTO chunks (version_id, text) VALUES (?, '新版内容片段')",
                 (active_vid,))
    conn.commit()
    return {"doc_id": doc_id, "obsolete_vid": obsolete_vid, "active_vid": active_vid}


def _kb_snapshot(conn):
    """知识库三表全量快照（BR-008 前后比对用）。"""
    out = []
    for table in ("documents", "document_versions", "chunks"):
        out.append((table, [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")]))
    return out


def _client(tmp_path, monkeypatch=None):
    db_path = tmp_path / "gov.db"
    conn = appdb.init_db(db_path)
    _seed(conn)
    conn.close()
    app = create_app(db_path=db_path)
    return TestClient(app), db_path


# ---------- 正常 ----------

def test_scan_detects_obsolete_in_store(tmp_path):
    client, _ = _client(tmp_path)
    r = client.post("/api/governance/scan", json={"types": ["expired"]})
    assert r.status_code == 200
    body = r.json()
    assert body["new"] >= 1
    issues = client.get("/api/governance/issues", params={"type": "expired"}).json()["issues"]
    hit = [i for i in issues if i["evidence"].get("rule") == "obsolete_in_store"]
    assert len(hit) == 1
    issue = hit[0]
    assert issue["evidence"]["rev"] == "Rev.A"
    assert issue["evidence"]["chunk_count"] == 1
    assert "台账状态" in issue["basis"]        # 判定依据
    assert "作废" in issue["suggestion"]        # 建议动作
    assert issue["status"] == "open"
    assert issue["resource"].startswith("A300 说明书")


def test_scan_no_false_positive_all_active(tmp_path):
    """验收②：知识库全部为生效版本（含新日期）→ 清单无误报。"""
    db_path = tmp_path / "clean.db"
    conn = appdb.init_db(db_path)
    cur = conn.execute(
        "INSERT INTO documents (title, source, license) VALUES ('B200 手册', '模拟语料', '内部培训')")
    cur = conn.execute(
        "INSERT INTO document_versions (doc_id, rev, effective_date, status, file_path, sha256)"
        " VALUES (?, 'Rev.A', ?, 'active', '/c.pdf', 'ccc')",
        (cur.lastrowid, date.today().isoformat()))
    conn.execute("INSERT INTO chunks (version_id, text) VALUES (?, '内容')", (cur.lastrowid,))
    conn.commit()
    conn.close()
    app = create_app(db_path=db_path)
    client = TestClient(app)
    client.post("/api/governance/scan", json={"types": ["expired"]})
    issues = client.get("/api/governance/issues").json()["issues"]
    assert issues == []


def test_handle_flow_with_full_audit(tmp_path):
    """FR-G-005 验收②：处理留痕完整（谁/何时/动作），状态机 open→processing→done。"""
    client, db_path = _client(tmp_path)
    client.post("/api/governance/scan", json={"types": ["expired"]})
    issue_id = client.get("/api/governance/issues", params={"type": "expired"}).json()["issues"][0]["issue_id"]

    r1 = client.post(f"/api/governance/issues/{issue_id}/handle",
                     json={"action": "start", "note": "开始核实"})
    r2 = client.post(f"/api/governance/issues/{issue_id}/handle",
                     json={"action": "done", "note": "已回收旧版内容"})
    assert r1.status_code == 200 and r2.status_code == 200
    assert r2.json()["issue"]["status"] == "done"
    assert r2.json()["issue"]["handler"] == "admin"

    conn = _open(db_path)
    rows = conn.execute(
        "SELECT * FROM audit_logs WHERE entity_type = 'governance_issue'"
        " AND entity_id = ? ORDER BY audit_id", (issue_id,)).fetchall()
    conn.close()
    assert [r["action"] for r in rows] == ["gov_handle", "gov_handle"]
    assert all(r["actor"] == "admin" and r["created_at"] for r in rows)  # 谁/何时
    d0 = json.loads(rows[0]["detail_json"])
    assert d0["action"] == "start" and d0["from_status"] == "open" and d0["to_status"] == "processing"
    assert d0["note"] == "开始核实"                                      # 动作+备注


def test_export_contains_full_fields(tmp_path):
    client, _ = _client(tmp_path)
    client.post("/api/governance/scan", json={"types": ["expired"]})
    body = client.get("/api/governance/issues/export", params={"type": "expired"}).json()
    assert body["count"] >= 1
    issue = body["issues"][0]
    assert {"issue_id", "type", "resource", "basis", "suggestion", "status"} <= set(issue)
    assert body["exported_at"]


# ---------- 异常 ----------

def test_handle_unknown_issue_404(tmp_path):
    client, _ = _client(tmp_path)
    r = client.post("/api/governance/issues/99999/handle", json={"action": "start"})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "GOV-NOT-FOUND"


def test_invalid_action_and_type_400(tmp_path):
    client, _ = _client(tmp_path)
    client.post("/api/governance/scan", json={"types": ["expired"]})
    issue_id = client.get("/api/governance/issues").json()["issues"][0]["issue_id"]
    r1 = client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "delete_kb"})
    assert r1.status_code == 400
    assert r1.json()["error"]["code"] == "R-GOV-ACTION"
    r2 = client.post("/api/governance/scan", json={"types": ["unknown"]})
    assert r2.status_code == 400
    assert r2.json()["error"]["code"] == "R-GOV-TYPE"


def test_state_machine_illegal_transitions_409(tmp_path):
    client, _ = _client(tmp_path)
    client.post("/api/governance/scan", json={"types": ["expired"]})
    issue_id = client.get("/api/governance/issues").json()["issues"][0]["issue_id"]
    # done 不从 open 直达：必须先 start
    r0 = client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "done"})
    assert r0.status_code == 409
    client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "start"})
    client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "done"})
    # done 是终态：再 done / 再 start 拒绝
    r1 = client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "done"})
    r2 = client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "start"})
    assert r1.status_code == 409 and r2.status_code == 409


# ---------- 安全 ----------

def test_scan_does_not_modify_kb(tmp_path):
    """BR-008：检测只读——扫描前后知识库三表逐行一致。"""
    client, db_path = _client(tmp_path)
    conn = _open(db_path)
    before = _kb_snapshot(conn)
    conn.close()
    assert client.post("/api/governance/scan", json={"types": ["expired"]}).status_code == 200
    conn = _open(db_path)
    after = _kb_snapshot(conn)
    conn.close()
    assert before == after


def test_handle_only_touches_governance_state(tmp_path):
    client, db_path = _client(tmp_path)
    client.post("/api/governance/scan", json={"types": ["expired"]})
    issue_id = client.get("/api/governance/issues").json()["issues"][0]["issue_id"]
    conn = _open(db_path)
    before = _kb_snapshot(conn)
    conn.close()
    client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "start"})
    client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "done"})
    conn = _open(db_path)
    after = _kb_snapshot(conn)
    conn.close()
    assert before == after


def test_gov_modules_have_no_kb_write_statements():
    """源码断言：治理模块不含知识库写语句（系统不代执行作废/修改，BR-008）。"""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "backend" / "app"
    forbidden = ("INSERT INTO documents", "INSERT INTO document_versions",
                 "INSERT INTO chunks", "UPDATE document_versions",
                 "UPDATE chunks", "DELETE FROM chunks", "DELETE FROM document_versions")
    for src in (root / "svc" / "gov.py", root / "workers" / "scan.py"):
        text = src.read_text(encoding="utf-8")
        for bad in forbidden:
            assert bad not in text, f"{src.name} 知识库写语句：{bad}"


# ---------- 界 ----------

def test_rescan_idempotent_and_done_not_reset(tmp_path):
    """重复扫描：不重复开单；done 状态不自动重开（裁定 2026-12-10）。"""
    client, _ = _client(tmp_path)
    client.post("/api/governance/scan", json={"types": ["expired"]})
    issue_id = client.get("/api/governance/issues", params={"type": "expired"}).json()["issues"][0]["issue_id"]
    client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "start"})
    client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "done"})
    # 再扫描两轮
    client.post("/api/governance/scan", json={"types": ["expired"]})
    client.post("/api/governance/scan", json={"types": ["expired"]})
    issues = client.get("/api/governance/issues", params={"type": "expired"}).json()["issues"]
    same = [i for i in issues if i["evidence"].get("version_id") is not None]
    assert len(same) == 1                    # 不重复开单
    assert same[0]["status"] == "done"        # done 不被重置


def test_review_days_threshold_boundary(tmp_path):
    """规则 B 阈值边界：恰好 365 天不报，366 报（严格大于）。"""
    db_path = tmp_path / "stale.db"
    conn = appdb.init_db(db_path)
    for tag, days in (("边界365", 365), ("过期366", 366)):
        cur = conn.execute(
            "INSERT INTO documents (title, source, license) VALUES (?, '模拟语料', '内部培训')", (tag,))
        conn.execute(
            "INSERT INTO document_versions (doc_id, rev, effective_date, status, file_path, sha256)"
            " VALUES (?, 'Rev.A', ?, 'active', '/d.pdf', 'ddd')",
            (cur.lastrowid, (date.today() - timedelta(days=days)).isoformat()))
    conn.commit()
    conn.close()
    app = create_app(db_path=db_path)
    client = TestClient(app)
    client.post("/api/governance/scan", json={"types": ["expired"]})
    issues = client.get("/api/governance/issues", params={"type": "expired"}).json()["issues"]
    stale = [i for i in issues if i["evidence"].get("rule") == "stale_review"]
    assert [i["evidence"]["rev"] for i in stale] == ["Rev.A"]
    assert "生效日期" in stale[0]["basis"] and "复核" in stale[0]["suggestion"]
    assert stale[0]["resource"] == "过期366 Rev.A"