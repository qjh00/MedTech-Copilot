# -*- coding: utf-8 -*-
"""T1 确定性安全兜底（D27 / SpecDD §8）。

纯函数，零 AI / 零网络依赖（符合 05 §9 铁律）。

规则：原文命中任一险情关键词 → 强制 risk_review_required=True。
- 只上调不下调：模型已判 True 时不改；模型判 False 但命中险情 → 强制 True。
- 不改 risk_signal 语义分类（确定性规则改语义易引入新错误），仅留痕供人工参考。
- 不覆盖正常工单：纯否认（"没有伤到任何人"）、普通故障（"开机黑屏"）不触发。
"""
from __future__ import annotations

# 险情关键词 v1（D27 已确认）：聚焦临床中断 / 患者安全，避免普通故障误触发。
# 顺序按子串包含风险排列：长词优先不会误伤，短词需确保不会匹配到无关上下文。
DANGER_KEYWORDS: tuple[str, ...] = (
    # 通气中断
    "通气停止", "停止通气", "无法通气", "窒息",
    # 临床使用中断
    "治疗中断", "临床中断", "突然停机", "无法开机",
    # 电气安全
    "漏电", "电击", "短路", "打火", "冒烟", "起火", "燃烧",
    # 温度危险
    "过热", "发烫", "温度过高", "烫手",
    # 气路 / 液路
    "管路脱落", "管路断开", "漏气",
    # 非预期动作
    "误触发", "误启动", "误动作",
    # 已报告伤害
    "患者受伤", "病人受伤", "人员受伤", "伤害患者", "危及患者",
    # 持续报警
    "异常报警", "报警不停", "持续报警",
)


def enforce_risk_review(text: str, model_review: bool) -> tuple[bool, str | None]:
    """对模型的 risk_review_required 做确定性安全兜底。

    Args:
        text: 报修原文（已归一化前的原始文本即可，本函数做子串包含匹配）。
        model_review: 模型给出的 risk_review_required 原始值。

    Returns:
        (review_required, matched_keyword)
        - 命中关键词 → (True, keyword)，强制上调；
        - 未命中 → (bool(model_review), None)，尊重模型判断。
    """
    if text:
        for kw in DANGER_KEYWORDS:
            if kw in text:
                return True, kw
    return bool(model_review), None
