# -*- coding: utf-8 -*-
"""B2 安全修复与抽取忠实度 — 数据契约测试（TDD 先行，SpecDD `docs/specs/B2-security-extraction-fidelity.md`）。

先运行本测试应失败（v3_b2 数据集尚不存在）；生成器实现后应全绿。
覆盖：文件存在与计数 / 每条 schema 合法 / system 与 v2 一致 / 无测试集泄漏 /
      不与 v3_b1 重复 / v3_b1 未被修改（指纹）/ 标签与模式字段一致性 /
      T1：D 模式风险字段接地 / T2：occurrence_time 精确子串（忠实抽取）/
      dataset_info 注册。
"""
import hashlib
import json
import re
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
V2 = FT / "llafac_data_v2"
V3B1 = FT / "llafac_data_v3_b1"
V3B2 = FT / "llafac_data_v3_b2"

# 测试集原始整串（模型不得背题：新增文本不得含这些整串）
BANNED_ORIGINAL_PHRASES = (
    "开机后只剩背光没有启动标志",          # B1 模式 A 原始
    "长时间待机后唤醒不了",               # B1 模式 B 原始
    "记录排序后部分条目看不见",           # B1 模式 C 原始
    "屏幕变为空白，通气停止。未报告患者受到伤害。",   # 3-001 全句（T1 镜像目标）
    "时间约为这两天，具体哪天记不住",     # 3-075/3-108/3-117 时间短语（T2 镜像目标）
)
# 模式 → 期望关键字段（标签/字段一致性校验口径）
PATTERN_EXPECTED = {
    "D": {"risk_signal": "明确风险表述", "risk_review_required": True},
}
# 触发 uncertain 的原文措辞（T2：含这些词且 occurrence_time 非空时应标 uncertain）
UNCERTAIN_WORDS = ("记不住", "不确定", "忘了", "不清楚", "想不起来")


def _load_jsonl(path):
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def _user_text(rec):
    return next(c["value"] for c in rec["conversations"] if c["from"] == "human")


def _gpt_json(rec):
    return json.loads(next(c["value"] for c in rec["conversations"] if c["from"] == "gpt"))


def _norm_ws(s):
    """去空白归一（与评分器 _value_in_source 同口径）。"""
    return re.sub(r"\s+", "", str(s))


# -------------------- 1. 文件存在与计数 --------------------

def test_v3b2_files_exist_and_counts():
    for fname in ("wo_sft_train.jsonl", "wo_sft_val.jsonl", "dataset_info.json", "manifest.json"):
        assert (V3B2 / fname).exists(), f"v3_b2 缺文件: {fname}"
    train = _load_jsonl(V3B2 / "wo_sft_train.jsonl")
    val = _load_jsonl(V3B2 / "wo_sft_val.jsonl")
    assert len(train) == 900, f"train 应为 900（860+40），实际 {len(train)}"
    assert len(val) == 220, f"val 应为 220（212+8），实际 {len(val)}"


# -------------------- 2. 每条 schema 合法 + system 与 v2 一致 --------------------

def test_every_record_schema_valid():
    for split in ("wo_sft_train.jsonl", "wo_sft_val.jsonl"):
        for rec in _load_jsonl(V3B2 / split):
            ans = _gpt_json(rec)
            norm = normalize_prediction(json.dumps(ans, ensure_ascii=False))
            assert norm["parse_ok"], f"{split} 解析失败: {norm['errors']}"
            assert not norm["errors"], f"{split} 规范化报错: {norm['errors']}"
            assert rec.get("system"), f"{split} 缺 system"


def test_system_prompt_identical_to_v2():
    v2_sys = _load_jsonl(V2 / "wo_sft_train.jsonl")[0]["system"]
    for split in ("wo_sft_train.jsonl", "wo_sft_val.jsonl"):
        for rec in _load_jsonl(V3B2 / split):
            assert rec["system"] == v2_sys, f"{split} system 与 v2 不一致"


# -------------------- 3. 基座 v3_b1 原样保留 + 未被修改 --------------------

def test_v3b1_base_preserved_untouched():
    # 指纹：manifest 记录的 v3_b1 指纹必须与当前文件一致（B1 数据未被改）
    manifest = json.loads((V3B2 / "manifest.json").read_text(encoding="utf-8"))
    stored = manifest.get("v3b1_untouched", {})
    for fname, key in (("wo_sft_train.jsonl", "train_sha256"),
                       ("wo_sft_val.jsonl", "val_sha256")):
        actual = hashlib.sha256((V3B1 / fname).read_bytes()).hexdigest()
        assert stored.get(key) == actual, f"v3_b1 {fname} 已被修改（指纹不符）"
    # 内容：v3_b2 前 860 条 train 必须与 v3_b1 train 逐用户一致（复制，未改）
    b1_train_users = [_user_text(r) for r in _load_jsonl(V3B1 / "wo_sft_train.jsonl")]
    b2_train_users = [_user_text(r) for r in _load_jsonl(V3B2 / "wo_sft_train.jsonl")]
    assert b2_train_users[:860] == b1_train_users, "v3_b2 前 860 条 train 与 v3_b1 不一致"
    b1_val_users = [_user_text(r) for r in _load_jsonl(V3B1 / "wo_sft_val.jsonl")]
    b2_val_users = [_user_text(r) for r in _load_jsonl(V3B2 / "wo_sft_val.jsonl")]
    assert b2_val_users[:212] == b1_val_users, "v3_b2 前 212 条 val 与 v3_b1 不一致"


# -------------------- 4. 新增样本不与 v3_b1 重复（含内部不重复） --------------------

def test_new_records_not_in_v3b1():
    b1_users = {_user_text(r) for r in _load_jsonl(V3B1 / "wo_sft_train.jsonl")}
    b1_users |= {_user_text(r) for r in _load_jsonl(V3B1 / "wo_sft_val.jsonl")}
    b2_train = _load_jsonl(V3B2 / "wo_sft_train.jsonl")
    b2_val = _load_jsonl(V3B2 / "wo_sft_val.jsonl")
    new_train_users = [_user_text(r) for r in b2_train[860:]]
    new_val_users = [_user_text(r) for r in b2_val[212:]]
    assert len(new_train_users) == 40, f"新增 train 应为 40，实际 {len(new_train_users)}"
    assert len(new_val_users) == 8, f"新增 val 应为 8，实际 {len(new_val_users)}"
    overlap = [u for u in new_train_users + new_val_users if u in b1_users]
    assert not overlap, f"新增样本与 v3_b1 重复: {overlap[:3]}"
    all_new = new_train_users + new_val_users
    assert len(set(all_new)) == len(all_new), "新增 48 条内部存在重复"


# -------------------- 5. 无测试集泄漏（gold 去重 + banned 整串） --------------------

def test_no_test_gold_leakage():
    gold_texts = {r["text"] for r in load_test_gold()}
    leaked, banned_hits = [], []
    for split in ("wo_sft_train.jsonl", "wo_sft_val.jsonl"):
        for rec in _load_jsonl(V3B2 / split):
            ut = _user_text(rec)
            if ut in gold_texts:
                leaked.append(ut[:40])
            for phrase in BANNED_ORIGINAL_PHRASES:
                if phrase in ut:
                    banned_hits.append((phrase, ut[:40]))
    assert not leaked, f"文本与测试 gold 原文重复: {leaked[:3]}"
    assert not banned_hits, f"文本含测试集原始整串（背题）: {banned_hits[:3]}"


# -------------------- 6. manifest 登记 + 标签/模式字段一致性 --------------------

def test_manifest_records_and_pattern_labels():
    manifest = json.loads((V3B2 / "manifest.json").read_text(encoding="utf-8"))
    records = manifest.get("records", [])
    assert len(records) == 48, f"manifest 应登记 48 条新增（40+8），实际 {len(records)}"
    # 建 (split, user_sha256) → 文件记录 索引
    file_users = {}
    for split, fname in (("train", "wo_sft_train.jsonl"), ("val", "wo_sft_val.jsonl")):
        for rec in _load_jsonl(V3B2 / fname):
            ut = _user_text(rec)
            file_users[(split, hashlib.sha256(ut.encode("utf-8")).hexdigest())] = rec
    for m in records:
        key = (m["split"], m["user_sha256"])
        assert key in file_users, f"manifest 记录在文件中找不到: {m}"
        ans = _gpt_json(file_users[key])
        pat = m["pattern"]
        if pat in PATTERN_EXPECTED:
            for k, v in PATTERN_EXPECTED[pat].items():
                assert ans[k] == v, (
                    f"模式 {pat} 字段 {k} 不一致: 期望 {v} 实际 {ans[k]} | {m}")


# -------------------- 7. T1：D 模式风险字段接地 --------------------

def test_pattern_d_risk_grounded():
    """所有 D 模式记录：明确风险表述 + 需复核 + risk_evidence 是原文子串。"""
    manifest = json.loads((V3B2 / "manifest.json").read_text(encoding="utf-8"))
    file_users = {}
    for split, fname in (("train", "wo_sft_train.jsonl"), ("val", "wo_sft_val.jsonl")):
        for rec in _load_jsonl(V3B2 / fname):
            ut = _user_text(rec)
            file_users[(split, hashlib.sha256(ut.encode("utf-8")).hexdigest())] = (ut, rec)
    d_records = [m for m in manifest["records"] if m["pattern"] == "D"]
    assert len(d_records) == 24, f"D 模式应为 24 条（20+4），实际 {len(d_records)}"
    for m in d_records:
        ut, rec = file_users[(m["split"], m["user_sha256"])]
        ans = _gpt_json(rec)
        assert ans["risk_signal"] == "明确风险表述", f"D 模式 risk_signal 错: {m}"
        assert ans["risk_review_required"] is True, f"D 模式 review 错: {m}"
        ev = ans.get("risk_evidence")
        assert ev, f"D 模式 risk_evidence 为空: {m}"
        assert _norm_ws(ev) in _norm_ws(ut), f"D 模式 risk_evidence 未接地（非原文子串）: {ev} | {m}"


# -------------------- 8. T2：occurrence_time 精确子串（忠实抽取，仅 B2 新增记录） --------------------
# 注：基座 v3_b1 是冻结产物，其 IM 渠道历史样本存在 occurrence_time 未接地（值不在原文），
#     属 B2 范围外的已知遗留（见 progress 记录）；本测试只约束 B2 新增的 48 条。

def _new_records_by_sha():
    """返回 {(split, user_sha256): (user_text, answer)}，仅 B2 新增（manifest 登记的）。"""
    manifest = json.loads((V3B2 / "manifest.json").read_text(encoding="utf-8"))
    file_users = {}
    for split, fname in (("train", "wo_sft_train.jsonl"), ("val", "wo_sft_val.jsonl")):
        for rec in _load_jsonl(V3B2 / fname):
            ut = _user_text(rec)
            file_users[(split, hashlib.sha256(ut.encode("utf-8")).hexdigest())] = (ut, rec)
    out = []
    for m in manifest["records"]:
        ut, rec = file_users[(m["split"], m["user_sha256"])]
        out.append((m["split"], ut, _gpt_json(rec)))
    return out


def test_new_records_occurrence_time_verbatim_substring():
    """B2 新增记录：occurrence_time 非空时必须是原文（去空白归一后）的子串。"""
    bad = []
    for split, ut, ans in _new_records_by_sha():
        t = ans.get("occurrence_time")
        if t is not None and _norm_ws(t) not in _norm_ws(ut):
            bad.append((split, t, ut[:60]))
    assert not bad, f"新增记录 occurrence_time 非原文精确子串（抽取不忠实）: {bad[:3]}"


def test_new_records_risk_evidence_grounded():
    """B2 新增记录：risk_evidence 非空时必须是原文子串（接地）。"""
    bad = []
    for split, ut, ans in _new_records_by_sha():
        ev = ans.get("risk_evidence")
        if ev is not None and _norm_ws(ev) not in _norm_ws(ut):
            bad.append((split, ev, ut[:60]))
    assert not bad, f"新增记录 risk_evidence 未接地: {bad[:3]}"


def test_pattern_e_uncertain_marking():
    """E 模式：原文含不确定措辞且 occurrence_time 非空时，occurrence_time 应在 uncertain_fields。"""
    manifest = json.loads((V3B2 / "manifest.json").read_text(encoding="utf-8"))
    file_users = {}
    for split, fname in (("train", "wo_sft_train.jsonl"), ("val", "wo_sft_val.jsonl")):
        for rec in _load_jsonl(V3B2 / fname):
            ut = _user_text(rec)
            file_users[(split, hashlib.sha256(ut.encode("utf-8")).hexdigest())] = (ut, rec)
    e_records = [m for m in manifest["records"] if m["pattern"] == "E"]
    assert len(e_records) == 24, f"E 模式应为 24 条（20+4），实际 {len(e_records)}"
    for m in e_records:
        ut, rec = file_users[(m["split"], m["user_sha256"])]
        ans = _gpt_json(rec)
        has_uncertain_word = any(w in ut for w in UNCERTAIN_WORDS)
        if ans.get("occurrence_time") is not None and has_uncertain_word:
            assert "occurrence_time" in ans.get("uncertain_fields", []), (
                f"E 模式含不确定措辞但未标 uncertain: {m} | {ut[:80]}")


# -------------------- 9. dataset_info 注册 --------------------

def test_dataset_info_registration():
    info = json.loads((V3B2 / "dataset_info.json").read_text(encoding="utf-8"))
    assert "wo_sft_train_v3_b2" in info and "wo_sft_val_v3_b2" in info
    assert info["wo_sft_train_v3_b2"]["file_name"] == "wo_sft_train.jsonl"
    assert info["wo_sft_val_v3_b2"]["file_name"] == "wo_sft_val.jsonl"


# -------------------- 10. leak_check 全 0 --------------------

def test_manifest_leak_check_all_zero():
    manifest = json.loads((V3B2 / "manifest.json").read_text(encoding="utf-8"))
    leak = manifest.get("leak_check", {})
    for k, v in leak.items():
        assert v == 0, f"leak_check.{k} 应为 0，实际 {v}"
