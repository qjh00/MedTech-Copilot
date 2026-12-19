# -*- coding: utf-8 -*-
"""SVC-WO 模拟报修工单数据集加载器（T-40，FR-B-001）。

`data/workorders/`（train.jsonl / test.jsonl / dataset_info.json）的唯一读取入口，
供 T-41 工单草稿生成与 T-43 微调对照实验直接消费。

设计要点：
  1. 载入即校验（fail-fast，快速失败）：样本结构/枚举取值/字段标注自洽/来源声明（BR-006/010）
     任一不合规即抛 ValueError 拒载，坏数据不进下游；
  2. 独立测试集只读消费：train/test 分文件，T-43 微调只准读 train，评分只准读 test；
  3. 本模块只读不写，不承担标注职责——标注已固化在 JSONL 内（gold 冻结）。
"""
import json
from pathlib import Path

from app.config import PROJECT_ROOT

WORKORDERS_DIR = PROJECT_ROOT / "data" / "workorders"

SPLITS = ("train", "test")
CHANNELS = ("call_transcript", "email", "im", "regulatory_excerpt")
SAMPLE_TYPES = ("complete", "partial", "low_confidence", "adverse_event")
FAULT_CLASSES = ("显示异常", "电源异常", "软件故障", "附件故障", "其他")
SEVERITIES = ("高", "中", "低")
CONFIDENCE_LEVELS = ("high", "low", "missing")
FIELD_KEYS = ("customer_contact", "device_model", "serial_udi", "fault_symptom", "occurred_at")

_REQUIRED_TOP = ("id", "split", "channel", "sample_type", "text", "annotations", "meta")


def validate_sample(sample: dict) -> None:
    """校验单条样本；任一违规抛 ValueError（带明确原因），通过则静默返回。"""
    if not isinstance(sample, dict):
        raise ValueError("样本必须是 dict")
    for key in _REQUIRED_TOP:
        if key not in sample:
            raise ValueError(f"样本缺少顶层字段: {key}")
    if sample["split"] not in SPLITS:
        raise ValueError(f'非法 split: {sample["split"]}')
    if sample["channel"] not in CHANNELS:
        raise ValueError(f'非法 channel: {sample["channel"]}')
    if sample["sample_type"] not in SAMPLE_TYPES:
        raise ValueError(f'非法 sample_type: {sample["sample_type"]}')
    if not str(sample["text"]).strip():
        raise ValueError("text 不能为空")

    ann = sample["annotations"]
    for key in ("category", "fields", "missing", "low_confidence"):
        if key not in ann:
            raise ValueError(f"annotations 缺少: {key}")
    cat = ann["category"]
    if cat.get("fault_class") not in FAULT_CLASSES:
        raise ValueError(f'非法 fault_class: {cat.get("fault_class")}')
    if cat.get("severity") not in SEVERITIES:
        raise ValueError(f'非法 severity: {cat.get("severity")}')

    fields = ann["fields"]
    if set(fields.keys()) != set(FIELD_KEYS):
        raise ValueError(f"fields 字段槽位不符: {sorted(fields.keys())}")
    for k in FIELD_KEYS:
        f = fields[k]
        if not isinstance(f, dict) or "value" not in f or "confidence" not in f:
            raise ValueError(f"字段 {k} 结构不符（需 value+confidence）")
        if f["confidence"] not in CONFIDENCE_LEVELS:
            raise ValueError(f'字段 {k} 非法 confidence: {f["confidence"]}')
        # 值与置信度必须自洽：无值=missing，有值不得标 missing
        if (f["value"] is None) != (f["confidence"] == "missing"):
            raise ValueError(f"字段 {k} 值与置信度不自洽: value={f['value']!r}, confidence={f['confidence']}")

    derived_missing = [k for k in FIELD_KEYS if fields[k]["value"] is None]
    derived_low = [k for k in FIELD_KEYS if fields[k]["confidence"] == "low"]
    if sorted(ann["missing"]) != sorted(derived_missing):
        raise ValueError(f"missing 清单与字段实际不一致: {ann['missing']} vs {derived_missing}")
    if sorted(ann["low_confidence"]) != sorted(derived_low):
        raise ValueError(f"low_confidence 清单与字段实际不一致: {ann['low_confidence']} vs {derived_low}")

    meta = sample["meta"]
    for key in ("source", "license", "disclaimer"):
        if not str(meta.get(key) or "").strip():
            raise ValueError(f"meta.{key} 来源声明缺失（BR-006/010）")
    if meta.get("no_real_pii") is not True:
        raise ValueError("meta.no_real_pii 必须为 True（BR-010 不含真实客户/患者信息）")


def load_split(split: str) -> list:
    """按 split（train/test）载入并逐条校验；坏样本立即报错拒载。"""
    if split not in SPLITS:
        raise ValueError(f"非法 split: {split}（可选 {SPLITS}）")
    path = WORKORDERS_DIR / f"{split}.jsonl"
    rows = []
    with open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                sample = json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(f"{path.name} 第 {lineno} 行 JSON 解析失败: {e}")
            validate_sample(sample)
            if sample["split"] != split:
                raise ValueError(f"{path.name} 第 {lineno} 行 split 标记 {sample['split']} 与文件不符")
            rows.append(sample)
    return rows


def load_dataset() -> list:
    """全量载入（train + test），供数据集级校验/统计使用。"""
    return load_split("train") + load_split("test")


def load_info() -> dict:
    """载入数据集级说明（来源/许可/标注口径/分布统计）。"""
    with open(WORKORDERS_DIR / "dataset_info.json", encoding="utf-8") as f:
        return json.load(f)
