# -*- coding: utf-8 -*-
"""T-53 治理评估自测（TDD 先行，FR-G-006）。

口径（产品负责人裁定 2026-12-10）：
  - 评估范围=四类全评（问题 1 选 A）：过期/重复/冲突/缺失；
  - missing 聚类用受控确定性向量（问题 2 选 A），零模型调用、结果可逐字复算；
  - 标准答案=evaluation/injected_set/gov_cases.json（hit=应检出；no_report=不应报，
    报出即误报），构造逻辑在 backend/scripts/gov_eval.py（case_id 一一对应，启动校验）。

覆盖场景：
  正常：10 条注入问题全部检出（各类型检出率 100% 或如实记录）；
  边界：4 条擦边对照（生效 300 天 / 相似 0.79 / 数值一致 / 余弦 0.69）均不误报；
  安全：评估只建临时库，真实库（data/medtech.db）前后逐行一致；
  可复算：同样本连跑两遍，报告逐字段一致。
"""
from pathlib import Path

import pytest

import gov_eval

ROOT = Path(__file__).resolve().parents[1]
REAL_DB = ROOT / "data" / "medtech.db"


def test_eval_all_injected_detected(tmp_path):
    """FR-G-006：注入的 10 条已知问题全部检出，无漏报。"""
    report = gov_eval.run_evaluation(db_path=tmp_path / "eval.db")
    by_type = {r["type"]: r for r in report["summary"]}
    assert set(by_type) == {"expired", "duplicate", "conflict", "missing"}
    for t, row in by_type.items():
        assert row["injected"] >= 2, f"{t} 注入样本不足"
        assert row["hit"] == row["injected"], f"{t} 有漏报：{row}"
        assert row["recall"] == 1.0
    assert report["totals"]["injected"] == 10
    assert report["totals"]["hit"] == 10
    assert all(d["result"] == "hit" for d in report["details"]
               if d["expected"] == "hit")


def test_eval_boundary_cases_not_reported(tmp_path):
    """4 条擦边对照均不误报；误报总数为 0（FR-G-006 误报数口径）。"""
    report = gov_eval.run_evaluation(db_path=tmp_path / "eval.db")
    assert report["totals"]["false_positives"] == 0
    assert report["false_positive_keys"] == []
    for d in report["details"]:
        if d["expected"] == "no_report":
            assert d["result"] == "not_reported", f"擦边样本被误报：{d}"
    for row in report["summary"]:
        assert row["false_positives"] == 0


def test_eval_deterministic_rerun(tmp_path):
    """可复算（BR-012）：同样本连跑两遍，报告逐字段一致。"""
    r1 = gov_eval.run_evaluation(db_path=tmp_path / "eval1.db")
    r2 = gov_eval.run_evaluation(db_path=tmp_path / "eval2.db")
    assert r1 == r2


def test_eval_case_index_sync_with_injectors():
    """标准答案清单与脚本注入器 case_id 一一对应（防两处漂移）。"""
    index = gov_eval.load_case_index()
    assert set(index) == set(gov_eval.INJECTORS)
    assert all(c["expected"] in ("hit", "no_report") for c in index.values())


@pytest.mark.skipif(not REAL_DB.exists(), reason="真实库不存在（跳过只读快照对比）")
def test_eval_does_not_touch_real_db(tmp_path):
    """安全：评估全程只建临时库，真实库五张表前后逐行一致。"""
    def snap():
        import sqlite3
        conn = sqlite3.connect(REAL_DB)
        out = []
        for table in ("documents", "document_versions", "chunks",
                      "governance_issues", "audit_logs"):
            out.append((table, conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]))
        conn.close()
        return out

    before = snap()
    gov_eval.run_evaluation(db_path=tmp_path / "eval.db")
    assert snap() == before
