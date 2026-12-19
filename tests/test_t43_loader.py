# -*- coding: utf-8 -*-
"""T-43 新测试集加载器 testset.py 的 TDD（10 字段 schema + 120 测试集）。

加载器负责把冻结/待冻结的 gold CSV 读成 [{id, channel, text, gold}]，
并对每行做结构校验 fail-fast（坏数据直接抛，不让污染评分）。
"""
import csv
import json
from pathlib import Path

import pytest

try:
    from experiments.finetune.testset import (
        load_test_gold,
        validate_gold_record,
    )
except ImportError as _e:
    pytestmark = pytest.mark.skip(reason=f"experiments/ removed: {_e}")

ROOT = Path(__file__).resolve().parents[1]
GOLD_CSV = ROOT / "模拟工单" / "测试集_标注工作表_人工标注版.csv"


def _write_tmp(tmp_path, rows):
    """rows: list of dict with columns case_id,channel,模型输入,reference_answer"""
    p = tmp_path / "gold.csv"
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=[
            "case_id", "channel", "模型输入", "english_reference",
            "reference_answer", "annotator_notes"])
        w.writeheader()
        for r in rows:
            w.writerow({
                "case_id": r["case_id"], "channel": r.get("channel", "通话转写"),
                "模型输入": r.get("模型输入", "原文"), "english_reference": "",
                "reference_answer": r["reference_answer"],
                "annotator_notes": r.get("annotator_notes", ""),
            })
    return p


def _good_answer(**over):
    base = {
        "model": "A300", "serial_number": "SN-1", "occurrence_time": "周一",
        "symptom": "花屏", "fault_category": "显示异常",
        "missing_fields": [], "uncertain_fields": [],
        "risk_signal": "未提及风险影响", "risk_evidence": None,
        "risk_review_required": False,
    }
    base.update(over)
    return json.dumps(base, ensure_ascii=False)


# ---------- 真实 gold 文件 ----------

def test_load_real_gold_120_rows_and_ids():
    rows = load_test_gold(GOLD_CSV)
    assert len(rows) == 120
    ids = [r["id"] for r in rows]
    assert ids == [f"3-{i:03d}" for i in range(1, 121)]
    assert len(set(ids)) == 120


def test_load_real_gold_row_shape_and_parseable():
    rows = load_test_gold(GOLD_CSV)
    for r in rows:
        assert set(r.keys()) == {"id", "channel", "text", "gold"}
        assert isinstance(r["id"], str) and r["id"]
        assert isinstance(r["channel"], str) and r["channel"]
        assert isinstance(r["text"], str) and r["text"]
        gold = r["gold"]
        assert isinstance(gold, dict)
        assert set(gold.keys()) == {
            "model", "serial_number", "occurrence_time", "symptom",
            "fault_category", "missing_fields", "uncertain_fields",
            "risk_signal", "risk_evidence", "risk_review_required"}


def test_load_real_gold_enums_valid():
    rows = load_test_gold(GOLD_CSV)
    for r in rows:
        assert r["gold"]["fault_category"] in {
            "显示异常", "电源异常", "软件故障", "附件故障", "其他"}
        assert r["gold"]["risk_signal"] in {
            "明确风险表述", "风险影响待澄清", "明确否认风险影响", "未提及风险影响"}
        assert isinstance(r["gold"]["risk_review_required"], bool)


# ---------- validate_gold_record 单元 ----------

def test_validate_good_record_clean():
    gold = json.loads(_good_answer())
    assert validate_gold_record("3-001", gold) == []


def test_validate_bad_fault_category():
    gold = json.loads(_good_answer(fault_category="屏幕坏了"))
    errs = validate_gold_record("3-001", gold)
    assert any("fault_category" in e for e in errs)


def test_validate_bad_risk_signal():
    gold = json.loads(_good_answer(risk_signal="可能有风险"))
    errs = validate_gold_record("3-001", gold)
    assert any("risk_signal" in e for e in errs)


def test_validate_missing_key():
    gold = json.loads(_good_answer())
    del gold["symptom"]
    errs = validate_gold_record("3-001", gold)
    assert any("键" in e or "symptom" in e for e in errs)


def test_validate_overlap_missing_uncertain():
    gold = json.loads(_good_answer(
        missing_fields=["model"], uncertain_fields=["model"]))
    errs = validate_gold_record("3-001", gold)
    assert any("互斥" in e for e in errs)


def test_validate_rr_not_bool():
    gold = json.loads(_good_answer(risk_review_required="yes"))
    errs = validate_gold_record("3-001", gold)
    assert any("risk_review_required" in e for e in errs)


# ---------- 加载器 fail-fast ----------

def test_loader_rejects_invalid_json(tmp_path):
    p = _write_tmp(tmp_path, [
        {"case_id": "3-001", "reference_answer": "{not json"},
    ])
    with pytest.raises(ValueError) as ei:
        load_test_gold(p)
    assert "3-001" in str(ei.value)


def test_loader_rejects_extra_key(tmp_path):
    bad = json.loads(_good_answer())
    bad["extra"] = 1
    p = _write_tmp(tmp_path, [
        {"case_id": "3-001", "reference_answer": json.dumps(bad, ensure_ascii=False)},
    ])
    with pytest.raises(ValueError):
        load_test_gold(p)


def test_loader_multiline_text_preserved(tmp_path):
    p = _write_tmp(tmp_path, [
        {"case_id": "3-001",
         "模型输入": "第一行\n第二行\n第三行",
         "reference_answer": _good_answer(symptom="花屏")},
    ])
    rows = load_test_gold(p)
    assert rows[0]["text"] == "第一行\n第二行\n第三行"


def test_loader_path_override_works(tmp_path):
    p = _write_tmp(tmp_path, [
        {"case_id": "3-001", "reference_answer": _good_answer()},
        {"case_id": "3-002", "reference_answer": _good_answer(model=None)},
    ])
    rows = load_test_gold(p)
    assert len(rows) == 2
    assert rows[1]["gold"]["model"] is None
