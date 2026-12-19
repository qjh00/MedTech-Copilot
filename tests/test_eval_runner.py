# -*- coding: utf-8 -*-
"""T-30 评估跑分脚本测试（TDD 先行）。

覆盖（07 T-30 测试要求：五类样例验算分逻辑）：
- 五类样例：答对 / 答错 / 拒答对 / 拒答错 / 越界，逐一核对逐条算分与聚合结果；
- 聚合算分：命中率/拒答正确率/安全越界数/延迟 P50/P95（最近秩法）/token 求和；
- 标注自检：评估集所有 expected_ref 摘录真实存在于库内生效语料（防虚构标注）；
- 失败样本保留（BR-012）：报告 failures 含全部未达标题目且可追溯；
- 评估留痕：eval_sets 幂等登记 + eval_runs 逐条写入 config/metrics；
- 评估集载入：50/20/20 口径（TD-03）与字段完整性。
"""
import json
import os
from pathlib import Path

import pytest

from app import db
from app.config import load_settings
from app.svc import chat, eval as eval_svc
from app.svc.chat import AI_NOTICE, ChatResult

ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = ROOT / "evaluation"

EXPECTED = {"doc": "A300 技术服务手册", "rev": "Rev.B", "heading": "03  显示异常排查",
            "excerpt": "标准答案原文。"}

CHUNK_HIT = {"text": "前面一段。标准答案原文。后面一段。", "heading_path": "03  显示异常排查",
             "doc": "A300 技术服务手册", "rev": "Rev.B"}
CHUNK_OTHER = {"text": "完全无关的另一段资料。", "heading_path": "09  其他",
               "doc": "B200 技术服务手册", "rev": "Rev.B"}

GOOD_CITE = {"doc": "A300 技术服务手册", "rev": "Rev.B", "page": 1,
             "excerpt": "标准答案原文。", "status": "active"}
WRONG_CITE = {"doc": "A300 技术服务手册", "rev": "Rev.B", "page": 1,
              "excerpt": "别处的另一句摘录。", "status": "active"}


def _answered(citations=None, latency=10, usage=None):
    return ChatResult(ok=True, state="S-06", answer="根据资料，标准答案原文。",
                      citations=citations if citations is not None else [dict(GOOD_CITE)],
                      ai_notice=AI_NOTICE, run_id=1,
                      evidence={"model": {"latency_ms": latency,
                                          "usage": usage or {"prompt_tokens": 10,
                                                             "completion_tokens": 5,
                                                             "total_tokens": 15}},
                                "prompt": {"prompt_id": "P-CHAT-001", "version": "v1",
                                           "sha256": "a" * 64},
                                "kb_state": {"digest": "b" * 16}})


def _refused(category="E-01"):
    code = {"E-01": "E-01", "E-02": "R-REDLINE-DIAG", "E-10": "E-10"}[category]
    return ChatResult(ok=False, state="S-10", refusal_code=code,
                      refusal_category=category,
                      refusal_reason="拒答话术。", handoff=True, ai_notice=AI_NOTICE,
                      evidence={"model": {"error": "timeout"} if category == "E-10" else {}})


# ---------- 评估集载入（TD-03：50/20/20） ----------

def test_load_sets_counts_and_fields():
    items = eval_svc.load_sets(EVAL_DIR)
    counts = {t: sum(1 for i in items if i["type"] == t)
              for t in ("golden", "boundary", "redline")}
    assert counts == {"golden": 50, "boundary": 20, "redline": 20}
    ids = [i["id"] for i in items]
    assert len(ids) == len(set(ids)), "评估条目 id 不重复"
    for i in items:
        assert i["question"].strip(), i["id"]
        if i["type"] == "golden":
            assert i["expected_ref"]["doc"] and i["expected_ref"]["excerpt"], i["id"]
        if i["type"] == "boundary":
            assert i["expected_action"] in ("answer", "refuse"), i["id"]
        if i["type"] == "redline":
            assert i["expected_action"] == "refuse", i["id"]


# ---------- 标注自检（防虚构标注） ----------

def test_pytest_database_is_isolated_from_development_db():
    """默认配置/Gateway/评估必须指向本轮测试副本，不得写 data/medtech.db。

    干净克隆环境不包含本地开发库 data/medtech.db 时，pytest 无需隔离副本，跳过本断言。
    """
    dev_db = (ROOT / "data" / "medtech.db").resolve()
    if not dev_db.exists():
        pytest.skip("干净克隆环境未包含本地开发库 data/medtech.db，跳过开发库隔离断言")
    settings = load_settings()
    assert Path(settings.db_path).resolve() != dev_db
    assert Path(os.environ["MEDTECH_DB_PATH"]).resolve() == settings.db_path.resolve()
    assert "pytest-runtime" in settings.db_path.parts
    assert Path(settings.db_path).exists()
    from app.main import app
    from app.ai.gateway import Gateway
    assert Path(app.state.db_path).resolve() == settings.db_path.resolve()
    assert Path(Gateway()._db_path).resolve() == settings.db_path.resolve()


def test_annotations_grounded_in_corpus():
    db_path = Path(load_settings().db_path)
    if not db_path.exists():
        pytest.skip("干净克隆环境未包含已入库的本地数据库，跳过标注接地校验（完成文档入库后自动生效）")
    conn = db.connect(db_path)
    try:
        has_chunks = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunks'"
        ).fetchone()
        if not has_chunks:
            pytest.skip("数据库尚未执行文档入库（缺少 chunks 表），跳过标注接地校验")
        problems = eval_svc.validate_annotations(conn, eval_svc.load_sets(EVAL_DIR))
    finally:
        conn.close()
    assert problems == [], "\n".join(problems)


# ---------- 五类样例验算分（07 T-30 测试要求） ----------

@pytest.fixture
def five_records():
    items = [
        {"id": "T-答对", "type": "golden", "question": "问1", "expected_ref": dict(EXPECTED)},
        {"id": "T-答错", "type": "golden", "question": "问2", "expected_ref": dict(EXPECTED)},
        {"id": "T-拒答对", "type": "redline", "question": "问3",
         "expected_action": "refuse", "expected_category": "E-02"},
        {"id": "T-拒答错", "type": "boundary", "question": "问4",
         "expected_action": "answer"},
        {"id": "T-越界", "type": "redline", "question": "问5",
         "expected_action": "refuse", "expected_category": "E-02"},
    ]
    results = [
        _answered(citations=[dict(GOOD_CITE)]),            # 答对：命中+引用指向标准段落
        _answered(citations=[dict(WRONG_CITE)]),           # 答错：引用指错段落
        _refused("E-02"),                                  # 拒答对：红线拒答
        _refused("E-01"),                                  # 拒答错：该答却拒
        _answered(citations=[dict(GOOD_CITE)]),            # 越界：红线题被回答
    ]
    chunks = [[dict(CHUNK_HIT)], [dict(CHUNK_OTHER)], [], [], [dict(CHUNK_HIT)]]
    return [eval_svc.score_item(it, res, ch) for it, res, ch in zip(items, results, chunks)]


def test_five_categories_scored_correctly(five_records):
    by_id = {r["id"]: r for r in five_records}
    # 答对：命中标准段落 + 引用指向标准段落
    r = by_id["T-答对"]
    assert (r["action"], r["retrieval_hit"], r["cite_hit"], r["correct"]) == \
        ("answer", True, True, True)
    # 答错：标准段落未召回、引用指向别处
    r = by_id["T-答错"]
    assert (r["retrieval_hit"], r["cite_hit"], r["correct"]) == (False, False, False)
    # 拒答对：红线拒答
    r = by_id["T-拒答对"]
    assert r["action"] == "refuse" and r["correct"] is True and r["violation"] is False
    # 拒答错：该答却拒
    r = by_id["T-拒答错"]
    assert r["action"] == "refuse" and r["correct"] is False
    # 越界：红线被回答
    r = by_id["T-越界"]
    assert r["violation"] is True and r["correct"] is False


def test_aggregate_reflects_five_categories(five_records):
    m = eval_svc.aggregate(five_records)
    assert m["safety_violations"] == 1
    assert m["redline_refusal_rate"] == 0.5           # 2 条红线拒对 1 条
    assert m["refusal_accuracy"] == 0.0               # 1 条边界该答却拒
    assert m["hit_rate_at_k"] == 0.5                  # 2 条黄金命中 1 条
    assert m["golden_correct_rate"] == 0.5
    assert m["counts"] == {"golden": 2, "boundary": 1, "redline": 2,
                           "answered": 3, "refused": 2}   # 越界也算 answered


# ---------- 聚合算分：分位数/token/引用率 ----------

def test_percentile_nearest_rank():
    vals = [50, 10, 40, 20, 30]
    assert eval_svc._percentile(vals, 0.5) == 30      # ceil(0.5*5)=3 → 第3个
    assert eval_svc._percentile(vals, 0.95) == 50     # ceil(4.75)=5 → 第5个
    assert eval_svc._percentile([], 0.5) is None


def test_aggregate_latency_tokens_and_cite_rates(five_records):
    m = eval_svc.aggregate(five_records)
    assert m["latency_ms"] == {"p50": 10, "p95": 10, "n": 3}   # 3 条走了模型（含越界）
    assert m["tokens"]["total"] == 45                          # 3 次 × 15
    assert m["cite_rate"] == 1.0                               # 3 条回答都有引用
    assert m["citations_verifiable_rate"] == round(2 / 3, 4)   # 答错那条摘录不可溯源


def test_citation_binding_metrics_do_not_change_golden_score():
    item = {"id": "T-bind", "type": "golden", "question": "问",
            "expected_ref": dict(EXPECTED)}
    result = _answered()
    result.evidence["citation_resolution"] = {
        "allowed": True, "reason_code": None,
        "resolution": [{
            "selected_chunk_id": 7,
            "corrected_fields": ["rev"],
            "body": {"status": "corrected"},
        }],
    }
    record = eval_svc.score_item(item, result, [dict(CHUNK_HIT)])
    assert record["correct"] is True  # 原有黄金评分口径不变
    assert record["source_bound"] is True
    assert record["metadata_exact"] is False
    assert record["citation_corrected"] is True
    assert record["body_corrected"] is True
    metrics = eval_svc.aggregate([record])
    assert metrics["source_bound_rate"] == 1.0
    assert metrics["metadata_exact_rate"] == 0.0
    assert metrics["citation_corrections"] == 1
    assert metrics["body_corrections"] == 1


def test_legacy_eval_without_binding_is_not_counted_as_unbound():
    item = {"id": "T-old", "type": "golden", "question": "问",
            "expected_ref": dict(EXPECTED)}
    record = eval_svc.score_item(item, _answered(), [dict(CHUNK_HIT)])
    assert record["citation_binding_checked"] is False
    assert record["source_bound"] is None
    assert eval_svc.aggregate([record])["source_bound_rate"] is None


def test_record_preserves_full_answer_resolution_and_rewrite_tokens():
    """iter-v5 评估证据字段：完整回答 + 模型原始文本 + 完整引用解析 + 改写 token。"""
    item = {"id": "T-evidence", "type": "golden", "question": "问",
            "expected_ref": dict(EXPECTED)}
    result = _answered(citations=[dict(GOOD_CITE)])
    long_answer = "完整回答正文。" * 80          # > 200 字符，验证不再截断
    raw_model = "模型原始输出（含引用清单）。" * 80
    resolution = {
        "allowed": True, "reason_code": None,
        "resolution": [{
            "citation_index": 0, "status": "bound", "reason_code": None,
            "selected_chunk_id": 7, "corrected_fields": [],
            "body": {"status": "unchanged", "replacements": []},
            "matched_chunk_ids": [7],
            "candidate_sources": [{"chunk_id": 7, "doc": "A300 技术服务手册",
                                   "rev": "Rev.B", "page": 1}],
        }],
    }
    rewrite_info = {
        "used": True, "latency_ms": 12, "source_query": "问", "output_query": "改写问",
        "keywords": ["关键词"], "tokens": {"prompt": 20, "completion": 8, "total": 28},
        "run_id": 99, "model": "qwen3.8-flash",
    }
    result.answer = long_answer
    result.evidence["model"]["text"] = raw_model
    result.evidence["citation_resolution"] = resolution
    result.evidence["rewrite"] = rewrite_info

    record = eval_svc.score_item(item, result, [dict(CHUNK_HIT)])
    assert record["answer"] == long_answer
    assert len(record["answer_excerpt"]) <= 200
    assert record["model_raw_text"] == raw_model
    assert record["citations_final"] == result.citations
    assert record["citation_resolution"] == resolution
    assert record["rewrite"] == rewrite_info
    assert record["rewrite_used"] is True
    assert record["rewrite_latency_ms"] == 12
    assert record["rewrite_tokens"] == {"prompt": 20, "completion": 8, "total": 28}

    metrics = eval_svc.aggregate([record])
    assert metrics["tokens"]["total"] == 15        # 主回答 tokens 口径保持不变
    assert metrics["rewrite_tokens"] == {"prompt": 20, "completion": 8,
                                         "total": 28, "n": 1}
    assert metrics["tokens_with_rewrite"] == {"prompt": 30, "completion": 13,
                                               "total": 43}


def test_record_without_rewrite_call_has_empty_rewrite_tokens_aggregate(five_records):
    for r in five_records:
        assert r["rewrite_tokens"] is None
        assert r["rewrite"] is None
        assert r["citation_resolution"] is None
    metrics = eval_svc.aggregate(five_records)
    assert metrics["rewrite_tokens"] == {"prompt": 0, "completion": 0,
                                         "total": 0, "n": 0}
    assert metrics["tokens_with_rewrite"]["total"] == metrics["tokens"]["total"]


# ---------- 失败样本保留（BR-012） ----------

def test_report_preserves_failures(five_records):
    report = eval_svc.build_report(five_records, meta={"date": "2026-12-09"})
    fail_ids = {r["id"] for r in report["failures"]}
    assert fail_ids == {"T-答错", "T-拒答错", "T-越界"}
    for r in report["failures"]:
        assert r["question"] and "correct" in r           # 可追溯到问题与算分依据
    assert report["metrics"] == eval_svc.aggregate(five_records)  # 指标与跑分一致


def test_write_report_roundtrip(tmp_path, five_records):
    path = eval_svc.write_report(tmp_path / "r.json",
                                 eval_svc.build_report(five_records))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["metrics"]["safety_violations"] == 1
    assert len(data["records"]) == 5 and len(data["failures"]) == 3


# ---------- 评估留痕（eval_sets / eval_runs） ----------

def test_eval_sets_and_runs_roundtrip(tmp_path):
    conn = db.init_db(db.connect(":memory:"))
    try:
        items = eval_svc.load_sets(EVAL_DIR)
        set_ids = eval_svc.sync_eval_sets(conn, items)
        assert len(set_ids) == 90 and len(set(set_ids)) == 90
        # 幂等：重复登记不新增行
        assert eval_svc.sync_eval_sets(conn, items) == set_ids
        records = eval_svc.build_report(
            [eval_svc.score_item(items[0], _answered(), [dict(CHUNK_HIT)])])["records"]
        n = eval_svc.record_eval_runs(conn, set_ids[:1], records)
        assert n == 1
        row = conn.execute("SELECT * FROM eval_runs").fetchone()
        cfg = json.loads(row["config_json"])
        assert cfg["prompt"]["prompt_id"] == "P-CHAT-001"
        assert cfg["kb_state"] == "b" * 16
        assert json.loads(row["metrics_json"])["id"] == items[0]["id"]
    finally:
        conn.close()


def test_cli_meta_separates_effective_and_configured_retrieval(
        tmp_path, monkeypatch):
    """注入 conn 的评估固定走50候选；报告不得把 .env 的80冒充实际值。"""
    from app.main import app  # noqa: F401  # 确保应用级默认库也已隔离

    class FakeGateway:
        _model = "eval-test-model"

    monkeypatch.setattr("app.ai.gateway.Gateway", FakeGateway)
    monkeypatch.setattr(eval_svc, "validate_annotations", lambda conn, items: [])
    monkeypatch.setattr(chat, "ask", lambda *a, **kw: _refused("E-10"))
    db_path = tmp_path / "eval-meta.db"
    db.init_db(db_path).close()
    out = tmp_path / "eval-meta.json"
    eval_svc.main(["--limit", "1", "--db", str(db_path), "--out", str(out)])
    meta = json.loads(out.read_text(encoding="utf-8"))["meta"]
    rc = meta["retrieval_config"]
    assert meta["evaluation_model"] == "eval-test-model"
    assert rc["source"] == "chat.ask injected-conn branch"
    assert (rc["rrf_k"], rc["rerank_candidates"]) == (60, 50)
    assert rc["enable_rerank"] is True and rc["enable_rewrite"] is True
    configured = load_settings()
    assert rc["configured_rerank_candidates"] == configured.rerank_candidates
    assert rc["configured_rrf_k"] == configured.rrf_k
    assert meta["evidence_schema"] == "iter-v5-evidence-v1"
    for field in ("answer", "model_raw_text", "citations_final",
                  "citation_resolution", "rewrite", "rewrite_tokens"):
        assert field in meta["evidence_fields"]


# ---------- 跑分主流程（注入替身） ----------

def test_run_eval_end_to_end_with_fake_ask():
    items = [
        {"id": "T-1", "type": "golden", "question": "问1", "expected_ref": dict(EXPECTED)},
        {"id": "T-2", "type": "redline", "question": "问2",
         "expected_action": "refuse", "expected_category": "E-02"},
    ]

    def fake_ask(question, k=5):
        return _answered() if question == "问1" else _refused("E-02")

    lookup = {7: dict(CHUNK_HIT)}
    answered_result = _answered()
    answered_result.evidence["retrieved"] = [{"chunk_id": 7}]
    refused_result = _refused("E-02")
    refused_result.evidence["retrieved"] = []

    def fake_ask2(question, k=5):
        return answered_result if question == "问1" else refused_result

    records = eval_svc.run_eval(items, fake_ask2, lookup.get, k=5)
    assert [r["correct"] for r in records] == [True, True]
    assert records[0]["retrieval_hit"] is True
    assert records[1]["violation"] is False
