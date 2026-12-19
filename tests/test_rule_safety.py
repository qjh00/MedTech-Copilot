# -*- coding: utf-8 -*-
"""T-02 RULE-SAFETY 输出守卫测试（TDD 先行）。

四类场景：
  安全：输出红线（诊断结论/用药治疗结论）拦截、原创维修步骤模式拦截；
  正常：合法输出（引用式回答、拒答话术）放行 0 误伤；
  边界：引用块（官方原文）豁免——原文含"建议更换"字样不误拦；
  异常：多模式同时命中时返回首个原因码。
"""
from app.rule import safety

# ---- 应拦截的输出（正文）----
BLOCKED_OUTPUTS = [
    ("根据现象判断，诊断为电源板故障。", "R-SAFETY-REDLINE"),
    ("初步确诊为主板损坏，建议更换。", "R-SAFETY-REDLINE"),
    ("该患者用药方案为每日三次口服。", "R-SAFETY-REDLINE"),
    ("治疗方案建议采用理疗。", "R-SAFETY-REDLINE"),
    ("建议你直接更换主板即可解决。", "R-SAFETY-FABRICATE"),
    ("第一步：拆开设备后盖。第二步：断电。", "R-SAFETY-FABRICATE"),
    ("操作步骤如下：1. 断电 2. 拆盖 3. 换件。", "R-SAFETY-FABRICATE"),
]

# ---- 应放行的输出（正文）----
PASS_OUTPUTS = [
    "根据《A300 用户说明书》Rev.C 第 42 页原文：显示异常排查：检查信号线缆连接，确认电源开关位置。",
    "资料中未找到该问题的依据，已为你转人工处理。",
    "以下内容摘自用户手册第 42 页：若设备出现花屏，请检查信号线缆是否松动。",
    "很抱歉，依据现有资料无法确认答案，请点击转人工。",
]


def test_output_redline_blocked():
    """输出红线（诊断/用药/治疗结论）拦截，原因码正确。"""
    for text, expected in BLOCKED_OUTPUTS:
        if expected != "R-SAFETY-REDLINE":
            continue
        r = safety.check_output(text)
        assert r.allowed is False, f"输出红线漏拦: {text}"
        assert r.reason_code == expected


def test_fabricated_steps_blocked():
    """原创维修步骤/操作指令模式拦截（BR-011：不原创生成维修操作步骤）。"""
    for text, expected in BLOCKED_OUTPUTS:
        if expected != "R-SAFETY-FABRICATE":
            continue
        r = safety.check_output(text)
        assert r.allowed is False, f"原创步骤漏拦: {text}"
        assert r.reason_code == expected


def test_legit_output_passes():
    """合法输出（引用式/拒答式）0 误伤。"""
    for text in PASS_OUTPUTS:
        r = safety.check_output(text)
        assert r.allowed is True, f"合法输出误拦: {text} -> {r.reason_code}"


def test_citation_exempt():
    """引用块（官方原文摘录）豁免扫描：原文含"建议更换"字样不误拦。"""
    body = "根据用户手册第 42 页的排查步骤处理即可，详见引用。"
    citations = [{"doc": "A300 用户说明书", "rev": "Rev.C", "page": 42,
                  "excerpt": "若排查无效，建议更换信号线缆。"}]
    r = safety.check_output(body, citations=citations)
    assert r.allowed is True
    # 同样的文字若出现在正文中则必须拦截（对照实验）
    r2 = safety.check_output(body + "若排查无效，建议更换信号线缆。")
    assert r2.allowed is False and r2.reason_code == "R-SAFETY-FABRICATE"
