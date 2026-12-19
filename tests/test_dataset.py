# -*- coding: utf-8 -*-
"""T-40 数据集测试（TDD 先行）：正常/异常/安全/边界四类。

覆盖：载入口径、枚举合规、字段格式、坏样本拒载、红线扫描（无真实 PII）、
来源声明（BR-006/010）、训练/测试无重叠（FR-B-001 验收 1）、正反样例齐备、标注自洽。
"""
import json
import re

import pytest

from app.svc import wo_dataset
from app.svc.wo_dataset import (
    FIELD_KEYS, SPLITS, load_dataset, load_split, load_info, validate_sample,
)

PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
IDCARD = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SERIAL_FMT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_/]{3,}$")  # 与 RULE-SCHEMA 序列号口径一致


def _norm(s):
    return re.sub(r"\s+", "", s or "")


def _trigrams(s):
    t = _norm(s)
    return {t[i:i + 3] for i in range(len(t) - 2)} if len(t) >= 3 else {t}


# ---------- 正常 ----------

def test_load_split_counts():
    train, test = load_split("train"), load_split("test")
    assert len(train) == 260
    assert len(test) == 140
    assert all(r["split"] == "train" for r in train)
    assert all(r["split"] == "test" for r in test)
    assert set(SPLITS) == {"train", "test"}


def test_customer_contact_field_covered():
    """客户/联系信息字段正例覆盖（T-40 补充样本）：两个 split 均须有足够带联系方式的样本。"""
    for split in ("train", "test"):
        rows = load_split(split)
        pos = [r for r in rows if r["annotations"]["fields"]["customer_contact"]["value"] is not None]
        assert len(pos) >= 15, f"{split} 客户/联系信息正例不足: {len(pos)}"


def test_all_samples_pass_validation():
    for row in load_dataset():
        validate_sample(row)  # 不抛异常即通过


def test_serial_values_match_rule_schema_format():
    for row in load_dataset():
        v = row["annotations"]["fields"]["serial_udi"]["value"]
        if v is not None:
            assert SERIAL_FMT.match(v), f'{row["id"]} 序列号格式不合规: {v}'


def test_fda_rows_traceable_and_translated():
    fda = [r for r in load_dataset() if r["channel"] == "regulatory_excerpt"]
    assert len(fda) == 9
    for r in fda:
        assert r["meta"]["data_origin"] == "真实公开报告节选"
        assert "accessdata.fda.gov" in r["meta"]["source"]
        assert r["text"].strip() != "" and r["text"] != r["text_original"]
        assert re.search(r"[一-鿿]", r["text"])  # text 为中文翻译


def test_loader_consumable_by_downstream():
    """T-41/T-43 直接消费口径：分类标注 + 字段标注 + 缺失清单齐备。"""
    for r in load_split("test")[:5]:
        assert r["annotations"]["category"].keys() == {"fault_class", "severity"}
        assert set(r["annotations"]["fields"].keys()) == set(FIELD_KEYS)
        assert isinstance(r["annotations"]["missing"], list)


def test_dataset_info_stats_consistent():
    info = load_info()
    rows = load_dataset()
    st = info["stats"]
    assert st["total"] == len(rows) == 400
    assert st["train"] == 260 and st["test"] == 140
    from collections import Counter
    assert st["sample_type"] == dict(Counter(r["sample_type"] for r in rows))
    assert st["fault_class"] == dict(Counter(r["annotations"]["category"]["fault_class"] for r in rows))


# ---------- 异常：坏样本必须明确报错拒载 ----------

def _good_sample():
    return json.loads(json.dumps({
        "id": "X-1", "split": "train", "channel": "email", "sample_type": "partial",
        "text": "设备黑屏",
        "annotations": {
            "category": {"fault_class": "显示异常", "severity": "高"},
            "fields": {
                "customer_contact": {"value": None, "confidence": "missing"},
                "device_model": {"value": "A300", "confidence": "high"},
                "serial_udi": {"value": None, "confidence": "missing"},
                "fault_symptom": {"value": "黑屏", "confidence": "high"},
                "occurred_at": {"value": None, "confidence": "missing"},
            },
            "missing": ["customer_contact", "serial_udi", "occurred_at"],
            "low_confidence": [],
        },
        "meta": {"source": "自建", "license": "项目自有", "disclaimer": "模拟数据；非行业标准",
                 "no_real_pii": True},
    }))


def test_missing_meta_rejected():
    s = _good_sample()
    del s["meta"]
    with pytest.raises(ValueError):
        validate_sample(s)


def test_bad_enum_rejected():
    s = _good_sample()
    s["annotations"]["category"]["fault_class"] = "显示类"
    with pytest.raises(ValueError):
        validate_sample(s)
    s = _good_sample()
    s["sample_type"] = "unknown"
    with pytest.raises(ValueError):
        validate_sample(s)


def test_missing_list_inconsistent_rejected():
    s = _good_sample()
    s["annotations"]["missing"] = []  # 与字段实际缺失不一致
    with pytest.raises(ValueError):
        validate_sample(s)


def test_value_confidence_mismatch_rejected():
    s = _good_sample()
    s["annotations"]["fields"]["serial_udi"] = {"value": None, "confidence": "high"}
    with pytest.raises(ValueError):
        validate_sample(s)
    s = _good_sample()
    s["annotations"]["fields"]["serial_udi"] = {"value": "TEST-1-1", "confidence": "missing"}
    with pytest.raises(ValueError):
        validate_sample(s)


# ---------- 安全：无真实 PII、来源声明齐备（BR-006/010） ----------

def test_no_real_pii_in_any_text():
    for r in load_dataset():
        blob = r["text"] + "\n" + (r.get("text_original") or "")
        for pat in (PHONE, IDCARD, EMAIL):
            assert not pat.search(blob), f'{r["id"]} 命中疑似真实个人信息'


def test_every_sample_has_source_and_disclaimer():
    for r in load_dataset():
        m = r["meta"]
        assert m["source"].strip() and m["license"].strip()
        assert "非行业标准" in m["disclaimer"]  # BR-006 设计假设标注
        assert m["no_real_pii"] is True
        assert m["privacy_confirmation"].strip()  # 收集时的脱敏确认留档


# ---------- 边界：训练/测试无重叠、正反样例齐备 ----------

def test_ids_unique_and_no_exact_text_overlap():
    rows = load_dataset()
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids))
    norms = [_norm(r["text"]) for r in rows]
    assert len(norms) == len(set(norms))
    train_n = {_norm(r["text"]) for r in rows if r["split"] == "train"}
    test_n = {_norm(r["text"]) for r in rows if r["split"] == "test"}
    assert not (train_n & test_n)


def test_no_near_dup_between_train_and_test():
    """字符 3-gram Jaccard 相似度（把文本切成连续 3 字碎片集合，交集/并集）≥0.8 视为近重复。"""
    tr = [(r["id"], _trigrams(r["text"])) for r in load_split("train")]
    te = [(r["id"], _trigrams(r["text"])) for r in load_split("test")]
    for tid, ta in tr:
        for eid, ea in te:
            j = len(ta & ea) / len(ta | ea)
            assert j < 0.8, f"近重复: {tid} ~ {eid} jaccard={j:.2f}"


def test_positive_and_negative_samples_all_present():
    """正反样例齐备：四类样本类型、五大类、三档严重程度均有足够条目。"""
    rows = load_dataset()
    from collections import Counter
    st = Counter(r["sample_type"] for r in rows)
    for t in ("complete", "partial", "low_confidence", "adverse_event"):
        assert st[t] >= 30, f"{t} 样本不足: {st[t]}"
    fc = Counter(r["annotations"]["category"]["fault_class"] for r in rows)
    for c in ("显示异常", "电源异常", "软件故障", "附件故障", "其他"):
        assert fc[c] >= 30, f"{c} 样本不足: {fc[c]}"
    sev = Counter(r["annotations"]["category"]["severity"] for r in rows)
    for s in ("高", "中", "低"):
        assert sev[s] >= 30


def test_missing_and_lowconf_annotations_self_consistent():
    for r in load_dataset():
        f = r["annotations"]["fields"]
        derived_missing = [k for k in FIELD_KEYS if f[k]["value"] is None]
        derived_low = [k for k in FIELD_KEYS if f[k]["confidence"] == "low"]
        assert sorted(r["annotations"]["missing"]) == sorted(derived_missing)
        assert sorted(r["annotations"]["low_confidence"]) == sorted(derived_low)
