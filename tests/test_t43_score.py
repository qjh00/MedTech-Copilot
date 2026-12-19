# -*- coding: utf-8 -*-
"""T-43 新 schema 评分器 t43_score 的 TDD（D2 口径，FR-B-005）。"""
import json

import pytest

try:
    from experiments.finetune import t43_score
except ImportError as _e:
    pytestmark = pytest.mark.skip(reason=f"experiments/ removed: {_e}")


def _gold(id_, text, **over):
    base = {
        "model": "A300", "serial_number": "SN-1", "occurrence_time": "周一",
        "symptom": "花屏", "fault_category": "显示异常",
        "missing_fields": [], "uncertain_fields": [],
        "risk_signal": "未提及风险影响", "risk_evidence": None,
        "risk_review_required": False,
    }
    base.update(over)
    return {"id": id_, "channel": "通话转写", "text": text, "gold": base}


def _pred(id_, raw):
    return {"id": id_, "raw": raw}


def _raw(**over):
    base = {
        "model": "A300", "serial_number": "SN-1", "occurrence_time": "周一",
        "symptom": "花屏", "fault_category": "显示异常",
        "missing_fields": [], "uncertain_fields": [],
        "risk_signal": "未提及风险影响", "risk_evidence": None,
        "risk_review_required": False,
    }
    base.update(over)
    return json.dumps(base, ensure_ascii=False)


# ---------- 完美预测 → 满分 ----------

def test_perfect_predictions_score_1():
    gold = [_gold("3-001", "设备 A300 周一花屏 序列号 SN-1")]
    preds = [_pred("3-001", _raw())]
    m = t43_score.score_group(gold, preds)
    assert m["n"] == 1
    assert m["parse_failures"] == 0
    assert m["fault_category_acc"] == 1.0
    assert m["field_acc"]["model"] == 1.0
    assert m["field_acc"]["symptom"] == 1.0
    assert m["field_acc_avg"] == 1.0
    assert m["risk_signal_acc"] == 1.0
    assert m["risk_review_required_acc"] == 1.0
    assert m["risk_evidence_acc"] == 1.0
    assert m["missing_fields"]["f1"] == 1.0
    assert m["uncertain_fields"]["f1"] == 1.0
    assert m["hallucination_count"] == 0


# ---------- 字段错误 ----------

def test_wrong_fault_category_lowers_acc():
    gold = [_gold("3-001", "A300 花屏")]
    preds = [_pred("3-001", _raw(fault_category="软件故障"))]
    m = t43_score.score_group(gold, preds)
    assert m["fault_category_acc"] == 0.0
    assert m["field_acc_avg"] == 1.0       # 其余字段不受影响


def test_gold_null_requires_pred_null():
    gold = [_gold("3-001", "只有花屏", model=None, serial_number=None)]
    preds = [_pred("3-001", _raw(model="A300", serial_number=None))]
    m = t43_score.score_group(gold, preds)
    assert m["field_acc"]["model"] == 0.0   # gold null 但 pred 非 null → 错
    assert m["field_acc"]["serial_number"] == 1.0


# ---------- 解析失败 ----------

def test_parse_failure_counts_and_scores_zero():
    gold = [_gold("3-001", "A300 花屏"), _gold("3-002", "B200 黑屏")]
    preds = [
        _pred("3-001", "我不输出JSON"),
        _pred("3-002", _raw(model="B200", symptom="黑屏",
                           fault_category="显示异常")),
    ]
    m = t43_score.score_group(gold, preds)
    assert m["parse_failures"] == 1
    assert m["n"] == 2                      # 不删样本
    assert m["fault_category_acc"] == 0.5   # 3-001 计错，3-002 对


# ---------- missing/uncertain 集合 P/R/F1 ----------

def test_missing_fields_prf1_micro():
    gold = [
        _gold("3-001", "t1", missing_fields=["model"]),
        _gold("3-002", "t2", missing_fields=[]),
        _gold("3-003", "t3", missing_fields=["model", "serial_number"]),
    ]
    preds = [
        _pred("3-001", _raw(missing_fields=["model"])),
        _pred("3-002", _raw(missing_fields=["serial_number"])),   # FP
        _pred("3-003", _raw(missing_fields=["model"])),          # TP model, FN serial
    ]
    m = t43_score.score_group(gold, preds)
    # TP=2 (3-001 model, 3-003 model), FP=1 (3-002 serial), FN=1 (3-003 serial)
    assert m["missing_fields"]["precision"] == pytest.approx(2 / 3)
    assert m["missing_fields"]["recall"] == pytest.approx(2 / 3)
    assert m["missing_fields"]["f1"] == pytest.approx(2 / 3)


# ---------- 幻觉检测 ----------

def test_hallucination_value_not_in_source():
    gold = [_gold("3-001", "设备 A300 周一花屏 序列号 SN-1")]
    preds = [_pred("3-001", _raw(model="B200"))]   # B200 不在原文
    m = t43_score.score_group(gold, preds)
    assert m["hallucination_count"] == 1
    assert m["hallucination_details"][0]["field"] == "model"
    assert m["field_acc"]["model"] == 0.0


def test_no_hallucination_when_value_in_source():
    gold = [_gold("3-001", "设备 A300 周一花屏 序列号 SN-1")]
    preds = [_pred("3-001", _raw(symptom="周一花屏"))]  # 原文子串
    m = t43_score.score_group(gold, preds)
    assert m["hallucination_count"] == 0


def test_null_value_not_hallucinated():
    gold = [_gold("3-001", "设备 A300 周一花屏 序列号 SN-1", model=None)]
    preds = [_pred("3-001", _raw(model=None))]
    m = t43_score.score_group(gold, preds)
    assert m["hallucination_count"] == 0


# ---------- 公平性护栏 ----------

def test_fairness_missing_id_raises():
    gold = [_gold("3-001", "a"), _gold("3-002", "b")]
    preds = [_pred("3-001", _raw())]   # 缺 3-002
    with pytest.raises(ValueError) as ei:
        t43_score.score_group(gold, preds)
    assert "3-002" in str(ei.value)


def test_fairness_extra_id_raises():
    gold = [_gold("3-001", "a")]
    preds = [_pred("3-001", _raw()), _pred("3-999", _raw())]
    with pytest.raises(ValueError):
        t43_score.score_group(gold, preds)


# ---------- risk_signal 分类覆盖 ----------

def test_risk_signal_per_class_marks_unseen_as_none():
    gold = [
        _gold("3-001", "有险情", risk_signal="明确风险表述",
              risk_evidence="有险情", risk_review_required=True),
        _gold("3-002", "没事", risk_signal="未提及风险影响"),
    ]
    preds = [
        _pred("3-001", _raw(risk_signal="明确风险表述",
                            risk_evidence="有险情", risk_review_required=True)),
        _pred("3-002", _raw(risk_signal="未提及风险影响")),
    ]
    m = t43_score.score_group(gold, preds)
    assert m["risk_signal_acc"] == 1.0
    per = m["risk_signal_per_class"]
    assert per["明确风险表述"] == 1.0
    assert per["未提及风险影响"] == 1.0
    assert per["风险影响待澄清"] is None     # 测试集无样本 → 不报告
    assert per["明确否认风险影响"] is None


# ---------- risk_evidence 脆性指标（secondary） ----------

def test_risk_evidence_exact_normalized_match():
    gold = [_gold("3-001", "原文：通气停止",
                  risk_signal="明确风险表述", risk_evidence="通气停止",
                  risk_review_required=True)]
    preds = [_pred("3-001", _raw(risk_signal="明确风险表述",
                                 risk_evidence="通气停止",
                                 risk_review_required=True))]
    m = t43_score.score_group(gold, preds)
    assert m["risk_evidence_acc"] == 1.0
