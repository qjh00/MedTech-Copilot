# -*- coding: utf-8 -*-
"""B1 残差样本扩训 — 数据契约测试（TDD 先行，SpecDD `docs/specs/B1-residual-augmentation.md`）。

先运行本测试应失败（v3_b1 数据集尚不存在）；生成器实现后应全绿。
覆盖：文件存在与计数 / 每条 schema 合法 / 无测试集泄漏 / 不与 v2 重复 /
      标签一致性 / v2 未被修改 / dataset_info 注册。
"""
import hashlib
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for p in (str(_ROOT), str(_ROOT / "backend")):
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    from experiments.finetune.woexp import normalize_prediction  # noqa: E402
    from experiments.finetune.testset import load_test_gold  # noqa: E402
except ImportError as _e:
    import pytest as _pytest
    pytestmark = _pytest.mark.skip(reason=f"experiments/ removed: {_e}")

FT = _ROOT / "experiments" / "finetune"
V3 = FT / "llafac_data_v3_b1"
V2 = FT / "llafac_data_v2"

# 测试集 8 条错误样本的原始症状原文（模型不得背题：新增文本不得含这些整串）
BANNED_ORIGINAL_SYMPTOMS = (
    "开机后只剩背光没有启动标志",
    "长时间待机后唤醒不了",
    "记录排序后部分条目看不见",
)
# 模式 → 期望 fault_category（标签一致性校验口径）
PATTERN_EXPECTED_CATEGORY = {
    "A": "显示异常",
    "B": "软件故障",
    "C": "软件故障",
}


def _load_jsonl(path):
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def _user_text(rec):
    return next(c["value"] for c in rec["conversations"] if c["from"] == "human")


def _gpt_json(rec):
    return json.loads(next(c["value"] for c in rec["conversations"] if c["from"] == "gpt"))


# -------------------- 1. 文件存在与计数 --------------------

def test_v3b1_files_exist_and_counts():
    for fname in ("wo_sft_train.jsonl", "wo_sft_val.jsonl", "dataset_info.json", "manifest.json"):
        assert (V3 / fname).exists(), f"v3_b1 缺文件: {fname}"
    train = _load_jsonl(V3 / "wo_sft_train.jsonl")
    val = _load_jsonl(V3 / "wo_sft_val.jsonl")
    assert len(train) == 860, f"train 应为 860（800+60），实际 {len(train)}"
    assert len(val) == 212, f"val 应为 212（200+12），实际 {len(val)}"


# -------------------- 2. 每条 schema 合法 --------------------

def test_every_record_schema_valid():
    for split in ("wo_sft_train.jsonl", "wo_sft_val.jsonl"):
        for rec in _load_jsonl(V3 / split):
            ans = _gpt_json(rec)
            norm = normalize_prediction(json.dumps(ans, ensure_ascii=False))
            assert norm["parse_ok"], f"{split} 解析失败: {norm['errors']}"
            assert not norm["errors"], f"{split} 规范化报错: {norm['errors']}"
            # system 提示词必须与 v2 逐字一致（训练分布对齐）
            assert rec.get("system"), f"{split} 缺 system"


def test_system_prompt_identical_to_v2():
    v2_sys = _load_jsonl(V2 / "wo_sft_train.jsonl")[0]["system"]
    for split in ("wo_sft_train.jsonl", "wo_sft_val.jsonl"):
        for rec in _load_jsonl(V3 / split):
            assert rec["system"] == v2_sys, f"{split} system 与 v2 不一致"


# -------------------- 3. 无测试集泄漏 --------------------

def test_no_test_gold_leakage():
    gold = load_test_gold()
    gold_texts = {r["text"] for r in gold}
    leaked = []
    banned_hits = []
    for split in ("wo_sft_train.jsonl", "wo_sft_val.jsonl"):
        for rec in _load_jsonl(V3 / split):
            ut = _user_text(rec)
            if ut in gold_texts:
                leaked.append(ut[:40])
            for phrase in BANNED_ORIGINAL_SYMPTOMS:
                if phrase in ut:
                    banned_hits.append((phrase, ut[:40]))
    assert not leaked, f"新增文本与测试 gold 原文重复: {leaked[:3]}"
    assert not banned_hits, f"新增文本含测试集原始症状原文（背题）: {banned_hits[:3]}"


# -------------------- 4. 新增样本不与 v2 训练集重复 --------------------

def test_new_records_not_in_v2_train():
    v2_users = {_user_text(r) for r in _load_jsonl(V2 / "wo_sft_train.jsonl")}
    v3_users = [_user_text(r) for r in _load_jsonl(V3 / "wo_sft_train.jsonl")]
    # v3 前 800 条应与 v2 完全相同（复制），后 60 条应是新增且不在 v2 中
    new_users = v3_users[800:]
    assert len(new_users) == 60
    overlap = [u for u in new_users if u in v2_users]
    assert not overlap, f"新增 60 条与 v2 训练集重复: {overlap[:3]}"
    # 新增 60 条之间也不能重复
    assert len(set(new_users)) == 60, "新增 60 条内部存在重复"


# -------------------- 5. 标签一致性 --------------------

def test_label_consistency_via_manifest():
    manifest = json.loads((V3 / "manifest.json").read_text(encoding="utf-8"))
    records = manifest.get("records", [])
    assert len(records) == 72, f"manifest 应登记 72 条新增（60+12），实际 {len(records)}"
    # 建索引：(split, user_sha256) → 记录；实际从文件核对
    file_users = {}
    for split, fname in (("train", "wo_sft_train.jsonl"), ("val", "wo_sft_val.jsonl")):
        for rec in _load_jsonl(V3 / fname):
            ut = _user_text(rec)
            file_users[(split, hashlib.sha256(ut.encode("utf-8")).hexdigest())] = rec
    for m in records:
        key = (m["split"], m["user_sha256"])
        assert key in file_users, f"manifest 记录在文件中找不到: {m}"
        rec = file_users[key]
        ans = _gpt_json(rec)
        expect = PATTERN_EXPECTED_CATEGORY[m["pattern"]]
        assert ans["fault_category"] == expect, (
            f"标签不一致: pattern={m['pattern']} 期望 {expect} 实际 {ans['fault_category']} | {m}")


# -------------------- 6. v2 未被修改 --------------------

def test_v2_untouched():
    manifest = json.loads((V3 / "manifest.json").read_text(encoding="utf-8"))
    stored = manifest.get("v2_untouched", {})
    for fname, key in (("wo_sft_train.jsonl", "train_sha256"),
                       ("wo_sft_val.jsonl", "val_sha256")):
        actual = hashlib.sha256((V2 / fname).read_bytes()).hexdigest()
        assert stored.get(key) == actual, f"v2 {fname} 已被修改（生成时指纹与当前不符）"


# -------------------- 7. dataset_info 注册 --------------------

def test_dataset_info_registration():
    info = json.loads((V3 / "dataset_info.json").read_text(encoding="utf-8"))
    assert "wo_sft_train_v3_b1" in info and "wo_sft_val_v3_b1" in info
    assert info["wo_sft_train_v3_b1"]["file_name"] == "wo_sft_train.jsonl"
    assert info["wo_sft_val_v3_b1"]["file_name"] == "wo_sft_val.jsonl"
