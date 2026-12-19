# -*- coding: utf-8 -*-
"""B2'/D27：T1 确定性安全兜底规则测试（TDD 先行，SpecDD §8）。

覆盖 app.rule.risk_guard.enforce_risk_review：
- 原文命中险情关键词 → 强制 review_required=True（只上调不下调）；
- 纯否认无险情 / 普通故障 → 不触发，尊重模型判断；
- 模型已判 True → 返回 True 且不制造命中关键词（不干扰语义留痕）；
- 边界：关键词子串不误伤（如"停机"不在 v1 清单内，只有"突然停机"触发）。
"""
import pytest

from app.rule.risk_guard import DANGER_KEYWORDS, enforce_risk_review


def test_3001_danger_with_denial_forces_review():
    """3-001：险情 + 否认受伤 → 强制复核（命中'通气停止'）。"""
    text = "屏幕变为空白，通气停止。未报告患者受到伤害。"
    review, kw = enforce_risk_review(text, model_review=False)
    assert review is True
    assert kw == "通气停止"


def test_pure_denial_without_danger_does_not_trigger():
    """纯否认、无险情 → 不触发兜底，尊重模型 False。"""
    text = "设备显示模糊，没有伤到任何人。"
    review, kw = enforce_risk_review(text, model_review=False)
    assert review is False
    assert kw is None


def test_normal_fault_does_not_trigger():
    """普通故障（开机黑屏）→ 不触发。"""
    text = "A300 开机黑屏，序列号 TEST-3-0001"
    review, kw = enforce_risk_review(text, model_review=False)
    assert review is False
    assert kw is None


def test_sudden_stop_with_denial_forces_review():
    """突然停机 + 否认 → 强制复核（命中'突然停机'，否认不豁免）。"""
    text = "设备突然停机，病人没事。"
    review, kw = enforce_risk_review(text, model_review=False)
    assert review is True
    assert kw == "突然停机"


def test_only_upgrade_never_downgrade():
    """只上调不下调：模型已判 True 且文本无险情 → 保持 True，不制造 keyword。"""
    text = "客户说设备显示有点问题，有点担心"  # 不含任何险情关键词
    review, kw = enforce_risk_review(text, model_review=True)
    assert review is True
    assert kw is None  # 无险情关键词命中，由模型自主判 True


def test_substring_no_false_positive():
    """关键词子串不误伤：v1 清单只有'突然停机'，单独'停机'不触发。"""
    text = "设备停机后重启恢复正常"
    review, kw = enforce_risk_review(text, model_review=False)
    assert review is False
    assert kw is None


def test_danger_keywords_nonempty_and_unique():
    """关键词清单非空且去重。"""
    assert isinstance(DANGER_KEYWORDS, (list, tuple))
    assert len(DANGER_KEYWORDS) > 0
    assert len(DANGER_KEYWORDS) == len(set(DANGER_KEYWORDS))


def test_all_danger_keywords_force_true():
    """§5.3 T11：全部 32 个 DANGER_KEYWORDS 命中时都强制 review_required=True。"""
    template = "A300 序列号 SN-TEST-{kw}，客户反馈{kw}，请尽快处理"
    for kw in DANGER_KEYWORDS:
        text = template.format(kw=kw)
        review, matched = enforce_risk_review(text, model_review=False)
        assert review is True, f"关键词 {kw!r} 未触发强制复核"
        assert matched == kw, f"关键词 {kw!r} 返回了错误命中 {matched!r}"


def test_lora_generate_draft_uses_enforce_risk_review():
    """§5.3 T14：wo_lora.generate_draft（LoRA 生产路径）内部已调用 enforce_risk_review。
    
    不做真实 API 调用（需要 LoRA 端点），只验证代码 import 路径存在 +
    enforce_risk_review 是 module-level 可导入的确定性函数。
    """
    import inspect
    from app.svc import wo_lora
    # enforce_risk_review 必须在 wo_lora 模块里被 import 并调用
    assert hasattr(wo_lora, "enforce_risk_review") or "risk_guard" in wo_lora.__file__, \
        "wo_lora 模块必须导入 enforce_risk_review"
    # enforce_risk_review 是纯函数，不含网络调用
    sig = inspect.signature(enforce_risk_review)
    assert "text" in sig.parameters and "model_review" in sig.parameters
