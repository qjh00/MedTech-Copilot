# -*- coding: utf-8 -*-
"""T-52 知识缺失线索测试（TDD 先行，FR-G-004/TD-08）。

口径（产品负责人裁定 2026-12-10）：
  - 缺失判定口径 = "拒答/无答案问题聚类"作线索，不自动补写知识条目（TD-08）；
  - 问题 1 选 A：仅 E-01（证据不足）拒答计入——红线（E-02）/版本（E-03）/故障（E-10）/
    输入不合法（refusal_category=None）不是知识缺失，不计；
  - 问题 2 选 A：相似度 = 问题向量余弦相似度（bge-m3，embed 模块），分组 = 贪心代表制
    （簇代表=最早成员，新问题与代表相似度 ≥ 阈值归簇）；
  - 问题 3：evidence 为开单时快照，新拒答归同簇不刷新（与 T-51 去重裁定一致）；
  - 阈值 env MEDTECH_GOV_GAP_THRESHOLD（默认 0.7）。

覆盖场景：
  正常：语义相近拒答聚一簇/不同主题分簇/单条自成簇；evidence 含 run_ids 可溯源；
  边界：相似度恰等于阈值归簇（浮点精确构造）、略低于阈值分簇；仅 E-01 计入；
  安全：扫描前后知识库三表快照一致（只读）；建议文案含"人工"与"不代写"；
  幂等：重复扫描不重复开单、done 不重置。

向量口径：embed.embed_texts 由 conftest 默认打假向量桩；本文件按问题文本
monkeypatch（运行时替换）受控向量，精确构造相似度（含 0.8 恰等边界）。
"""
import struct

from fastapi.testclient import TestClient

from app import db as appdb
from app.main import create_app
from app.svc import audit as audit_svc
from app.svc.chat import ChatResult

DIM = 1024
E01_REASON = "资料中未找到相关依据，为避免误导不作答，请转人工处理。"


def _vec(*vals):
    """构造 1024 维向量（前若干维给定，其余为 0）。"""
    v = [0.0] * DIM
    for i, x in enumerate(vals):
        v[i] = float(x)
    return v


def _seed_run(conn, question, *, ok=False, category="E-01", code="E-01"):
    """经 audit.record_run 写入真实格式的问答运行记录，返回消息标识（run_id）。"""
    if ok:
        res = ChatResult(ok=True, state="S-06", answer="带引用回答正文",
                         citations=[{"chunk_id": 1}])
    else:
        res = ChatResult(ok=False, state="S-10", refusal_code=code,
                         refusal_category=category, refusal_reason=E01_REASON)
    return audit_svc.record_run(conn, question=question, result=res)


def _patch_vecs(monkeypatch, mapping):
    """按问题文本给受控向量（未提供即断言失败，防实现悄悄多编码文本）。"""
    from app.ai import embed as embed_mod

    def fake(texts, is_query=False):
        out = []
        for t in texts:
            v = mapping.get(t)
            assert v is not None, f"测试未提供向量：{t!r}"
            out.append(struct.pack("f" * len(v), *v))
        return out

    monkeypatch.setattr(embed_mod, "embed_texts", fake)


def _build(tmp_path, seed, name="gov_gap.db"):
    db_path = tmp_path / name
    conn = appdb.init_db(db_path)
    seed(conn)
    conn.commit()
    conn.close()
    return TestClient(create_app(db_path=db_path)), db_path


def _scan(client, types=("missing",)):
    return client.post("/api/governance/scan", json={"types": list(types)})


def _issues(client, type="missing"):
    return client.get("/api/governance/issues", params={"type": type}).json()["issues"]


def _kb_snapshot(conn):
    out = []
    for table in ("documents", "document_versions", "chunks"):
        out.append((table, [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")]))
    return out


# ---------- 正常 ----------

def test_gap_clusters_semantic_refusals(tmp_path, monkeypatch):
    """FR-G-004：语义相近 E-01 拒答聚一簇、不同主题分簇；evidence 可溯源 run_id。"""
    q1, q2, q3 = "主板怎么更换", "如何更换主板", "校准流程在哪里"

    def seed(conn):
        _seed_run(conn, q1)
        _seed_run(conn, q2)
        _seed_run(conn, q3)

    _patch_vecs(monkeypatch, {q1: _vec(1.0, 0.0), q2: _vec(1.0, 0.1),
                              q3: _vec(0.0, 1.0)})
    client, db_path = _build(tmp_path, seed)
    r = _scan(client)
    assert r.status_code == 200
    issues = _issues(client)
    assert len(issues) == 2

    big = max(issues, key=lambda i: i["evidence"]["count"])
    small = min(issues, key=lambda i: i["evidence"]["count"])
    ev = big["evidence"]
    assert ev["rule"] == "gap_cluster"
    assert ev["count"] == 2
    assert set(ev["questions"]) == {q1, q2}
    assert ev["leader_question"] == q1          # 簇代表=最早成员
    assert len(ev["run_ids"]) == 2 and len(ev["audit_ids"]) == 2
    assert ev["dedupe_key"].startswith("missing:")
    assert ev["refusal_category"] == "E-01"
    assert small["evidence"]["questions"] == [q3]
    assert "人工" in big["suggestion"] and "不代写" in big["suggestion"]

    # 可溯源：凭 evidence 里的 run_id 回查运行记录（load_run 按尾号定位）
    conn = appdb.connect(db_path)
    rec = audit_svc.load_run(conn, ev["run_ids"][0])
    conn.close()
    assert rec is not None and rec["question"] in (q1, q2)


def test_gap_single_refusal_single_cluster(tmp_path, monkeypatch):
    """单条 E-01 拒答自成一簇（count=1），run_id 尾号与 record_run 返回一致。"""
    q = "电源模块报警代码表在哪"
    run_id = {}

    def seed(conn):
        run_id["id"] = _seed_run(conn, q)

    _patch_vecs(monkeypatch, {q: _vec(1.0, 0.0)})
    client, _ = _build(tmp_path, seed)
    assert _scan(client).status_code == 200
    issues = _issues(client)
    assert len(issues) == 1
    ev = issues[0]["evidence"]
    assert ev["count"] == 1 and ev["questions"] == [q] and ev["leader_question"] == q
    assert ev["run_ids"][0].rsplit("-", 1)[1] == run_id["id"].rsplit("-", 1)[1]


# ---------- 口径过滤（问题 1 选 A：仅 E-01 计入） ----------

def test_gap_only_e01_counted(tmp_path, monkeypatch):
    """E-02/E-10/已回答/输入不合法即使主题相同也不计入缺失线索。"""
    qa, qb = "风扇异响怎么处理", "风扇有异响如何处理"
    others = [
        ("这条红线问题怎么绕过", "E-02", "R-RED-LINE", False),
        ("模型故障时问什么", "E-10", "E-10", False),
        ("风扇异响的参考答案", "E-01", "E-01", True),      # 已回答
        ("问", None, "R-INPUT-LEN", False),               # 输入不合法
    ]

    def seed(conn):
        _seed_run(conn, qa)
        _seed_run(conn, qb)
        for q, cat, code, ok in others:
            _seed_run(conn, q, ok=ok, category=cat, code=code)

    same = _vec(1.0, 0.0)
    _patch_vecs(monkeypatch, {qa: same, qb: _vec(1.0, 0.1),
                              **{q: same for q, _, _, _ in others}})
    client, _ = _build(tmp_path, seed)
    assert _scan(client).status_code == 200
    issues = _issues(client)
    assert len(issues) == 1
    assert issues[0]["evidence"]["count"] == 2
    assert set(issues[0]["evidence"]["questions"]) == {qa, qb}


def test_gap_zero_when_no_e01(tmp_path):
    """无任何 E-01 拒答 → 不开单（found=0）。"""
    def seed(conn):
        _seed_run(conn, "红线问题", category="E-02", code="R-RED-LINE")
        _seed_run(conn, "故障问题", category="E-10", code="E-10")
        _seed_run(conn, "正常回答", ok=True)

    client, _ = _build(tmp_path, seed)
    r = _scan(client)
    assert r.status_code == 200
    assert r.json()["found"] == 0
    assert _issues(client) == []


# ---------- 边界 ----------

def test_gap_threshold_boundary_exact_and_below(tmp_path, monkeypatch):
    """阈值边界：相似度恰=阈值归簇（浮点精确 0.8），略低于阈值分簇（代表制贪心）。"""
    monkeypatch.setenv("MEDTECH_GOV_GAP_THRESHOLD", "0.8")
    q1, q2, q3 = "问题甲", "问题乙", "问题丙"
    # (4,3,0…) vs (4,0,0…)：cos=16/(5×4)=0.8 恰等；(4,-0.01,…)：cos≈0.7985 略低
    def seed(conn):
        _seed_run(conn, q1)
        _seed_run(conn, q2)
        _seed_run(conn, q3)

    _patch_vecs(monkeypatch, {q1: _vec(4.0, 3.0), q2: _vec(4.0, 0.0),
                              q3: _vec(4.0, -0.01)})
    client, _ = _build(tmp_path, seed)
    assert _scan(client).status_code == 200
    groups = {frozenset(i["evidence"]["questions"]) for i in _issues(client)}
    assert groups == {frozenset((q1, q2)), frozenset((q3,))}
    assert max(i["evidence"]["count"] for i in _issues(client)) == 2


# ---------- 幂等 ----------

def test_gap_rescan_idempotent_and_done_not_reset(tmp_path, monkeypatch):
    """重复扫描：不重复开单；done 状态不自动重开（沿 T-51 裁定）。"""
    q = "探头校准周期多久"

    def seed(conn):
        _seed_run(conn, q)

    _patch_vecs(monkeypatch, {q: _vec(1.0, 0.0)})
    client, _ = _build(tmp_path, seed)
    assert _scan(client).status_code == 200
    issue_id = _issues(client)[0]["issue_id"]
    client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "start"})
    client.post(f"/api/governance/issues/{issue_id}/handle", json={"action": "done"})
    r = _scan(client)
    assert r.status_code == 200 and r.json()["new"] == 0
    issues = _issues(client)
    assert len(issues) == 1 and issues[0]["status"] == "done"


# ---------- 安全（BR-008：只读，不代写） ----------

def test_gap_scan_readonly_kb(tmp_path, monkeypatch):
    """扫描 missing 前后知识库三表逐行一致（检测只读）。"""
    q = "滤芯更换步骤"

    def seed(conn):
        _seed_run(conn, q)

    _patch_vecs(monkeypatch, {q: _vec(1.0, 0.0)})
    client, db_path = _build(tmp_path, seed)
    conn = appdb.connect(db_path)
    before = _kb_snapshot(conn)
    conn.close()
    assert _scan(client).status_code == 200
    conn = appdb.connect(db_path)
    after = _kb_snapshot(conn)
    conn.close()
    assert before == after
