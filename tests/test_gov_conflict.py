# -*- coding: utf-8 -*-
"""T-51 重复/冲突检测测试（TDD 先行，FR-G-002/003）。

口径（产品负责人裁定 2026-12-10）：
  - 相似度 = 字符 3-gram Jaccard（与 T-40 近重复口径一致：去空白→连续 3 字碎片集合→交/并）；
  - 重复（FR-G-002，资料级）：任意两版本文本相似度 ≥ 阈值（默认 0.8，env MEDTECH_GOV_DUP_THRESHOLD）→ 疑似重复；
  - 冲突（FR-G-003，片段级）：同型号（model_code 同且非空）不同版本片段相似度 ≥ 0.35
    且双方数值集合不一致 → 冲突嫌疑；建议生效方按来源优先级容错映射
    （说明书/manual=受控正式文件 > 通告/service_bulletin > training/faq），同级/映射不到→人工裁决不指名；
  - 全部输出为"嫌疑/建议，判定留人工"（BR-006/008），系统不改知识库（BR-008）。

覆盖场景：
  正常：高相似资料→重复嫌疑；同型号相似片段数值不一致→冲突嫌疑；建议生效方按来源优先级；
  边界：阈值 0.80 报 / 0.79 不报；相似但数值一致不报；同级来源不指名；同版本不自比；
  安全：扫描前后知识库三表快照一致；所有建议文案含"人工"；
  幂等：重复扫描不重复开单；已知样本检出数/误报数计数（FR-G-006 口径雏形）。
"""
from datetime import date

from fastapi.testclient import TestClient

from app import db as appdb
from app.main import create_app
from app.svc import gov as gov_svc


def _open(db_path):
    return appdb.connect(db_path)


def _seed_doc(conn, title, model_code, doc_type, rev, texts, status="active"):
    """注入一份资料的一个版本及片段（模拟语料），返回 version_id。"""
    cur = conn.execute(
        "INSERT INTO documents (title, model_code, doc_type, source, license)"
        " VALUES (?,?,?,?, '内部培训')",
        (title, model_code, doc_type, "模拟语料"))
    doc_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO document_versions (doc_id, rev, effective_date, status, file_path, sha256)"
        " VALUES (?,?,?,?,'/x.pdf','xxx')",
        (doc_id, rev, date.today().isoformat(), status))
    vid = cur.lastrowid
    for t in texts:
        conn.execute("INSERT INTO chunks (version_id, text) VALUES (?,?)", (vid, t))
    return vid


def _client(db_path):
    app = create_app(db_path=db_path)
    return TestClient(app)


def _seeded_client(tmp_path, seed, name="gov2.db"):
    db_path = tmp_path / name
    conn = appdb.init_db(db_path)
    seed(conn)
    conn.commit()
    conn.close()
    return _client(db_path), db_path


def _scan(client, types=("duplicate", "conflict")):
    return client.post("/api/governance/scan", json={"types": list(types)})


def _issues(client, type):
    return client.get("/api/governance/issues", params={"type": type}).json()["issues"]


def _kb_snapshot(conn):
    out = []
    for table in ("documents", "document_versions", "chunks"):
        out.append((table, [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")]))
    return out


# 边界构造串（精确 Jaccard，全片段无空白，不受去空白归一化影响）：
# 0.80 对：各 9 个字符 3-gram 共享 8 个 → 8/(9+9-8)=0.80
HI_A, HI_B = "abcdefghijk", "abcdefghijX"
# 0.79 对：各 179 个 3-gram（全字符互异→gram 互异）共享 158 个 → 158/(179+179-158)=0.79
_LO_BASE = "".join(chr(0x4E00 + i) for i in range(160))
LO_A = _LO_BASE + "".join(chr(0x5000 + i) for i in range(21))
LO_B = _LO_BASE + "".join(chr(0x5200 + i) for i in range(21))
# 冲突对（相似度≈0.56∈[0.35,0.8)，参数数值 40℃ vs 45℃ 不一致）：
CF_A, CF_B = "设备温度规格 40 ℃", "设备温度规格 45 ℃"


# ---------- 正常 ----------

def test_dup_detected_high_similarity(tmp_path):
    """FR-G-002：两版本文本高度相似 → 重复嫌疑，evidence 含双方资料/版本/相似度。"""
    text = "A300 主板更换后需执行整机校准流程，校准前请断开电源并静置五分钟。"

    def seed(conn):
        _seed_doc(conn, "甲资料", None, None, "Rev.A", [text])
        _seed_doc(conn, "乙资料", None, None, "Rev.B", [text])

    client, _ = _seeded_client(tmp_path, seed)
    r = _scan(client, ["duplicate"])
    assert r.status_code == 200
    issues = _issues(client, "duplicate")
    assert len(issues) == 1
    ev = issues[0]["evidence"]
    assert ev["rule"] == "dup_similar"
    assert ev["similarity"] >= 0.8
    assert {ev["title_a"], ev["title_b"]} == {"甲资料", "乙资料"}
    assert ev["version_id_a"] != ev["version_id_b"]
    assert ev["dedupe_key"].startswith("dup:")
    assert "人工" in issues[0]["suggestion"]


def test_conflict_detected_same_model_num_mismatch(tmp_path):
    """FR-G-003：同型号相似片段数值不一致 → 冲突嫌疑（含双方片段/数值集合证据）。"""
    def seed(conn):
        _seed_doc(conn, "A300 说明书", "A300", "说明书", "Rev.A",
                  ["A300 环境温度要求为 5 至 40 ℃，湿度不超过 80%。"])
        _seed_doc(conn, "A300 通告", "A300", "通告", "Rev.C",
                  ["A300 环境温度要求为 5 至 45 ℃，湿度不超过 80%。"])

    client, _ = _seeded_client(tmp_path, seed)
    r = _scan(client, ["conflict"])
    assert r.status_code == 200
    issues = _issues(client, "conflict")
    assert len(issues) == 1
    ev = issues[0]["evidence"]
    assert ev["rule"] == "conflict_numbers"
    assert ev["chunk_id_a"] and ev["chunk_id_b"]
    assert ev["model_code"] == "A300"
    assert ev["similarity"] >= 0.35
    assert ev["numbers_a"] != ev["numbers_b"]      # 双方数值集合不一致
    assert ev["dedupe_key"].startswith("conflict:")


def test_conflict_suggestion_prefers_manual_over_bulletin(tmp_path):
    """建议生效方：说明书（受控正式文件）> 通告；文案含固定"最终裁决留人工"。"""
    def seed(conn):
        _seed_doc(conn, "甲说明书", "A300", "说明书", "Rev.A",
                  ["A300 环境温度要求为 5 至 40 ℃，湿度不超过 80%。"])
        _seed_doc(conn, "乙通告", "A300", "通告", "Rev.C",
                  ["A300 环境温度要求为 5 至 45 ℃，湿度不超过 80%。"])

    client, _ = _seeded_client(tmp_path, seed)
    _scan(client, ["conflict"])
    issue = _issues(client, "conflict")[0]
    s = issue["suggestion"]
    assert "甲说明书" in s and "乙通告" not in s   # 指名优先级高者
    assert "受控正式文件" in s
    assert "建议口径" in s and "最终裁决留人工" in s


def test_conflict_same_priority_no_naming(tmp_path):
    """同级来源：只给'人工裁决'，不指名任何一方。"""
    def seed(conn):
        _seed_doc(conn, "甲说明书", "A300", "说明书", "Rev.A",
                  ["A300 环境温度要求为 5 至 40 ℃，湿度不超过 80%。"])
        _seed_doc(conn, "乙说明书", "A300", "说明书", "Rev.B",
                  ["A300 环境温度要求为 5 至 45 ℃，湿度不超过 80%。"])

    client, _ = _seeded_client(tmp_path, seed)
    _scan(client, ["conflict"])
    s = _issues(client, "conflict")[0]["suggestion"]
    assert "人工裁决" in s
    assert "甲说明书" not in s and "乙说明书" not in s


# ---------- 边界 ----------

def test_dup_threshold_boundary(tmp_path):
    """阈值边界（沿 T-40 口径）：相似度恰 0.80 报，0.79 不报（≥ 阈值才报）。"""
    assert abs(gov_svc.text_similarity(HI_A, HI_B) - 0.80) < 1e-9
    assert abs(gov_svc.text_similarity(LO_A, LO_B) - 0.79) < 1e-9

    def seed_hi(conn):
        _seed_doc(conn, "甲资料", None, None, "Rev.A", [HI_A])
        _seed_doc(conn, "乙资料", None, None, "Rev.A", [HI_B])

    client, _ = _seeded_client(tmp_path, seed_hi, "hi.db")
    _scan(client, ["duplicate"])
    issues = _issues(client, "duplicate")
    assert len(issues) == 1
    assert issues[0]["evidence"]["similarity"] == 0.8

    def seed_lo(conn):
        _seed_doc(conn, "丙资料", None, None, "Rev.A", [LO_A])
        _seed_doc(conn, "丁资料", None, None, "Rev.A", [LO_B])

    client2, _ = _seeded_client(tmp_path, seed_lo, "lo.db")
    _scan(client2, ["duplicate"])
    assert _issues(client2, "duplicate") == []


def test_conflict_similar_but_same_numbers_not_reported(tmp_path):
    """相似但数值一致 → 不报冲突（数值不一致是硬条件）。"""
    def seed(conn):
        _seed_doc(conn, "A300 说明书", "A300", "说明书", "Rev.A",
                  ["A300 环境温度要求为 5 至 40 ℃，湿度不超过 80%。"])
        _seed_doc(conn, "A300 培训材料", "A300", "培训", "Rev.T",
                  ["A300 环境温度要求为 5 至 40 ℃，湿度不超过 80%，实操请两人一组。"])

    client, _ = _seeded_client(tmp_path, seed)
    _scan(client, ["conflict"])
    assert _issues(client, "conflict") == []


def test_same_version_not_self_compared(tmp_path):
    """同版本不自比：单版本资料内部片段重复 → 不报重复/冲突。"""
    def seed(conn):
        _seed_doc(conn, "单资料", None, None, "Rev.A",
                  ["同一段内容在同一版本里出现两次。", "同一段内容在同一版本里出现两次。"])

    client, _ = _seeded_client(tmp_path, seed)
    r = _scan(client, ["duplicate", "conflict"])
    assert r.status_code == 200
    assert _issues(client, "duplicate") == []
    assert _issues(client, "conflict") == []


# ---------- 幂等 / 安全 ----------

def test_rescan_idempotent_dup_conflict(tmp_path):
    """重复扫描幂等：同一对重复/冲突不重复开单（dedupe_key 去重）。"""
    def seed(conn):
        _seed_doc(conn, "甲资料", None, None, "Rev.A", [HI_A])
        _seed_doc(conn, "乙资料", None, None, "Rev.A", [HI_B])
        _seed_doc(conn, "A300 说明书", "A300", "说明书", "Rev.A", [CF_A])
        _seed_doc(conn, "A300 通告", "A300", "通告", "Rev.C", [CF_B])

    client, _ = _seeded_client(tmp_path, seed)
    _scan(client)
    _scan(client)
    _scan(client)
    assert len(_issues(client, "duplicate")) == 1
    assert len(_issues(client, "conflict")) == 1


def test_scan_readonly_kb_snapshot(tmp_path):
    """BR-008：检测只读——扫描前后知识库三表逐行一致。"""
    def seed(conn):
        _seed_doc(conn, "甲资料", None, None, "Rev.A", [HI_A], status="obsolete")
        _seed_doc(conn, "乙资料", None, None, "Rev.A", [HI_B])
        _seed_doc(conn, "A300 说明书", "A300", "说明书", "Rev.A",
                  ["A300 环境温度要求为 5 至 40 ℃，湿度不超过 80%。"])
        _seed_doc(conn, "A300 通告", "A300", "通告", "Rev.C",
                  ["A300 环境温度要求为 5 至 45 ℃，湿度不超过 80%。"])

    client, db_path = _seeded_client(tmp_path, seed)
    conn = _open(db_path)
    before = _kb_snapshot(conn)
    conn.close()
    assert _scan(client, ["expired", "duplicate", "conflict"]).status_code == 200
    conn = _open(db_path)
    after = _kb_snapshot(conn)
    conn.close()
    assert before == after


def test_all_suggestions_mention_human(tmp_path):
    """BR-006/008：所有建议文案含'人工'（判定留人工，系统只给建议）。"""
    def seed(conn):
        _seed_doc(conn, "甲资料", None, None, "Rev.A", [HI_A], status="obsolete")
        _seed_doc(conn, "乙资料", None, None, "Rev.A", [HI_B])
        _seed_doc(conn, "A300 说明书", "A300", "说明书", "Rev.A",
                  ["A300 环境温度要求为 5 至 40 ℃，湿度不超过 80%。"])
        _seed_doc(conn, "A300 通告", "A300", "通告", "Rev.C",
                  ["A300 环境温度要求为 5 至 45 ℃，湿度不超过 80%。"])

    client, _ = _seeded_client(tmp_path, seed)
    _scan(client, ["expired", "duplicate", "conflict"])
    all_issues = client.get("/api/governance/issues").json()["issues"]
    assert all_issues                       # 三类样本都应有产出
    assert {i["type"] for i in all_issues} >= {"expired", "duplicate", "conflict"}
    for i in all_issues:
        assert "人工" in i["suggestion"], f"suggestion 未含'人工'：{i}"


def test_known_sample_detection_counts(tmp_path):
    """FR-G-006 口径雏形：已知样本 → 检出数/误报数计数正确。

    样本：重复对 1（高相似）+ 冲突对 1（同型号数值不一致）+ 干净资料 1（不相干）。
    预期：duplicate 检出 1、conflict 检出 1、误报 0。
    """
    assert gov_svc.text_similarity(HI_A, HI_B) >= 0.8
    assert 0.35 <= gov_svc.text_similarity(CF_A, CF_B) < 0.8   # 冲突对不落入重复阈值

    def seed(conn):
        _seed_doc(conn, "重复甲", None, None, "Rev.A", [HI_A])
        _seed_doc(conn, "重复乙", None, None, "Rev.A", [HI_B])
        _seed_doc(conn, "冲突甲", "A300", "说明书", "Rev.A", [CF_A])
        _seed_doc(conn, "冲突乙", "A300", "通告", "Rev.C", [CF_B])
        _seed_doc(conn, "干净资料", "B200", "faq", "Rev.A",
                  ["B200 屏幕花屏时先检查排线连接，再更换显示模组。"])

    client, _ = _seeded_client(tmp_path, seed)
    r = _scan(client)
    body = r.json()
    dup = _issues(client, "duplicate")
    cf = _issues(client, "conflict")
    # 检出数
    assert body["found"] == 2 and body["new"] == 2
    assert len(dup) == 1 and len(cf) == 1
    # 误报数=0：干净资料与跨型号组合不产生任何问题
    assert all("干净资料" not in (i["evidence"].get("title_a", "") + i["evidence"].get("title_b", ""))
               for i in dup + cf)


def test_param_numbers_exclude_numbering_and_year_noise():
    """数值比对口径（负责人裁定 2026-12-10）：编号/日期/年份/裸数值不计入比对，只留参数类数值。"""
    s = "1. 断电；2、拆盖。第 3 步校验，2024-03-01 发布，扭矩 5 N·m，2025 年 6 月修订。"
    assert gov_svc.param_numbers(s) == {5.0}
    # 裸数值（无量纲的行号/页码偏移）不参与比对，只有量纲值算参数
    s2 = "PDF 物理页 = 正文印刷页 + 3，扭矩 5 N·m。"
    assert gov_svc.param_numbers(s2) == {5.0}
    # 条款编号的小数形态（3.3）不算参数；量纲值（5 分钟）算
    s3 = "3.3补充规则若截图与快照的时间戳相差超过 5 分钟。"
    assert gov_svc.param_numbers(s3) == {5.0}
    # 型号字样（A300）不算参数，跨行踩量词首字（"档"案）也不算
    s4 = "文控中心A300-SM\n档案副本，扭矩 5 N·m。"
    assert gov_svc.param_numbers(s4) == {5.0}


def test_conflict_ignores_bare_number_noise(tmp_path):
    """裸数值差异不构成冲突：页码偏移/行号等无数纲数值不同也不报（真实库冒烟回归）。"""
    def seed(conn):
        _seed_doc(conn, "甲说明书", "A300", "说明书", "Rev.A",
                  ["目录页说明：印刷页码在右，PDF 物理页 = 正文印刷页 + 3。"])
        _seed_doc(conn, "乙通告", "A300", "通告", "Rev.B",
                  ["目录页说明：印刷页码在右，PDF 物理页 = 正文印刷页 + 4。"])

    client, _ = _seeded_client(tmp_path, seed)
    _scan(client, ["conflict"])
    assert _issues(client, "conflict") == []


def test_conflict_ignores_numbering_date_noise(tmp_path):
    """编号/日期差异不构成冲突：参数一致时即使修订日期/步骤编号不同也不报（防噪声误报）。"""
    def seed(conn):
        _seed_doc(conn, "甲说明书", "A300", "说明书", "Rev.A",
                  ["维护流程：1. 断电；2. 拆盖。修订记录 Rev.A 2024-03-01 发布，扭矩 5 N·m。"])
        _seed_doc(conn, "乙通告", "A300", "通告", "Rev.B",
                  ["维护流程：1. 断电；3. 拆盖。修订记录 Rev.B 2025-07-01 发布，扭矩 5 N·m。"])

    client, _ = _seeded_client(tmp_path, seed)
    _scan(client, ["conflict"])
    assert _issues(client, "conflict") == []


def test_legacy_issue_row_without_dedupe_key_not_reopened(tmp_path):
    """存量清单行（T-50 时代证据无 dedupe_key）重复扫描不得重复开单（冒烟回归）。"""
    def seed(conn):
        vid = _seed_doc(conn, "甲资料", None, None, "Rev.A", [HI_A], status="obsolete")
        # 模拟 T-50 存量行：evidence 只有 rule+version_id，无 dedupe_key
        import json as _json
        conn.execute(
            "INSERT INTO governance_issues (type, evidence_json, suggestion)"
            " VALUES ('expired', ?, '作废（人工确认后回收）')",
            (_json.dumps({"rule": "obsolete_in_store", "version_id": vid,
                          "title": "甲资料", "rev": "Rev.A"}, ensure_ascii=False),))
        _seed_doc(conn, "乙资料", None, None, "Rev.A", [HI_B])

    client, _ = _seeded_client(tmp_path, seed)
    _scan(client, ["expired", "duplicate", "conflict"])
    _scan(client, ["expired", "duplicate", "conflict"])
    expired = _issues(client, "expired")
    assert len(expired) == 1                       # 存量行不被重复开单
    assert expired[0]["evidence"].get("dedupe_key") is None   # 存量行原样保留
