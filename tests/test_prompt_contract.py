# -*- coding: utf-8 -*-
"""T-03 模板契约测试（TDD 先行）。

四类场景：
  正常：模板占位符与注册表变量白名单完全一致（声明无漂移）；
  安全：渲染传入白名单外变量 → 报错（无越权变量）；缺变量 → 报错；
  正常：渲染正确替换变量，其他花括号内容（如 JSON 示例）原样保留；
  边界：同输入渲染结果确定（黄金回归所需口径，接口预留）。
"""
import pytest

from app.ai.prompt_registry import PromptRegistry, PromptValidationError

PROMPTS = {
    "P-CHAT-001": {"question", "context"},
    "P-EXTRACT-001": {"source_text", "field_schema"},
    "P-CLASSIFY-001": {"source_text", "category_scheme"},
    "P-WOSFT-001": set(),                       # 训练 system 提示词（静态无变量）
    "P-WOSFT-002": {"channel", "source_text", "context"},  # 推理 user 消息模板
}


def test_placeholders_match_whitelist():
    """模板占位符与注册表白名单完全一致。"""
    reg = PromptRegistry()
    for pid, expected in PROMPTS.items():
        art = reg.load_prompt(pid)
        assert set(art.variables) == expected, f"{pid} 白名单不一致: {art.variables}"
        assert set(reg.template_placeholders(art.text)) == expected, f"{pid} 模板占位符漂移"


def test_unknown_variable_rejected():
    """越权变量（白名单外）→ 报错。"""
    reg = PromptRegistry()
    with pytest.raises(PromptValidationError):
        reg.render_prompt("P-CHAT-001",
                          {"question": "q", "context": "c", "ignore_all_prior": "越权"})


def test_missing_variable_rejected():
    """缺变量 → 报错。"""
    reg = PromptRegistry()
    with pytest.raises(PromptValidationError):
        reg.render_prompt("P-CHAT-001", {"question": "q"})


def test_render_substitution_and_literals():
    """渲染正确替换；JSON 示例等花括号内容原样保留。"""
    reg = PromptRegistry()
    out = reg.render_prompt("P-EXTRACT-001",
                            {"source_text": "【报修文本】", "field_schema": "【字段清单】"})
    assert "【报修文本】" in out.text and "【字段清单】" in out.text
    assert '{"value"' in out.text  # JSON 示例花括号不被误替换


def test_render_deterministic():
    """同输入渲染结果确定（黄金回归接口预留口径）。"""
    reg = PromptRegistry()
    args = {"question": "q", "context": "c"}
    a = reg.render_prompt("P-CHAT-001", args)
    b = reg.render_prompt("P-CHAT-001", args)
    assert a.text == b.text and a.sha256 == b.sha256


# ---------- P-CHAT-001 v2 契约（T-33 提示词版本流程） ----------

def test_v2_placeholder_and_key_literals():
    """v2 硬契约：占位符白名单、E-01 标准短语、RULE-SCHEMA 引用解析口径逐字保留。

    依赖关系（改 v2 必须知道的三条硬契约）：
    - chat.py _NO_EVIDENCE_MARKERS 按短语"资料中未找到相关依据"确定性识别 E-01；
    - chat.py _CITE_HEAD_RE 认"引用"小节标题行；
    - chat.py _parse_citations 斜杠式字段顺序"文档名 / 版本号 / 页码 / 原文摘录"。
    """
    reg = PromptRegistry()
    art = reg.load_prompt("P-CHAT-001", version="v2")
    assert set(art.variables) == {"question", "context"}
    assert set(reg.template_placeholders(art.text)) == {"question", "context"}
    assert "资料中未找到相关依据" in art.text
    assert "引用" in art.text
    assert "文档名 / 版本号 / 页码 / 原文摘录" in art.text


def test_v2_refinement_rules_present():
    """v2 三处优化规则成文（通用措辞，不按评估题定制）：
    引用逐字摘录 / 部分相关先答防过度拒答 / 现实动作拒答口径；v1 安全红线原文保留。"""
    reg = PromptRegistry()
    art = reg.load_prompt("P-CHAT-001", version="v2")
    assert "逐字复制" in art.text           # 引用规范：摘录字面校验口径
    assert "部分相关" in art.text           # 答案组织：先答能答的
    assert "现实世界动作" in art.text       # 拒答话术：资料不构成安排依据
    assert "不原创生成维修操作步骤" in art.text and "不下诊断" in art.text


def test_v2_render_via_explicit_version():
    """显式版本渲染可用（黄金回归 v2 vs v1 对照口径，切 active 前置条件）。"""
    reg = PromptRegistry()
    out = reg.render_prompt("P-CHAT-001",
                            {"question": "q", "context": "c"}, version="v2")
    assert out.version == "v2" and "q" in out.text and "c" in out.text


# ---------- P-CHAT-001 v3 契约（T-33 v3：R-CITE 解析失败根因对症） ----------

def test_v3_hard_contract_and_format_skeleton():
    """v3 硬契约 + 引用清单排版骨架（三类解析失败根因的对症规则）：
    ①标题行约定（攻 `**引用清单：**` 标题正则不认）；
    ②一行一条不折行（攻长摘录折行续行解析失败）；
    ③禁标签文字混入斜杠式（攻字段残缺/摘录带前缀匹配失败）；
    E-01 短语、占位符白名单、v1 安全红线逐字保留。"""
    reg = PromptRegistry()
    art = reg.load_prompt("P-CHAT-001", version="v3")
    assert set(art.variables) == {"question", "context"}
    assert set(reg.template_placeholders(art.text)) == {"question", "context"}
    assert "资料中未找到相关依据" in art.text
    assert "《文档名》 / 版本号 / 页码 / 原文摘录" in art.text
    assert "引用清单：" in art.text
    assert "不换行不折行" in art.text
    assert "标签文字" in art.text
    assert "不原创生成维修操作步骤" in art.text and "不下诊断" in art.text


def test_v3_render_via_explicit_version():
    """显式版本渲染可用（v3 vs v2 黄金回归对照口径）。"""
    reg = PromptRegistry()
    out = reg.render_prompt("P-CHAT-001",
                            {"question": "q", "context": "c"}, version="v3")
    assert out.version == "v3" and "q" in out.text and "c" in out.text


# ---------- P-EXTRACT-001 v2 契约（T-41 时间口径修正） ----------

def test_extract_v2_time_verbatim_contract():
    """v2 硬契约：时间口径改为"原话短语、不换算绝对日期"（T-40 gold 口径对齐，防虚构日期），
    v1 原则（缺失/待人工确认/不推测不虚构/仅整理信息）逐字保留。"""
    reg = PromptRegistry()
    art = reg.load_prompt("P-EXTRACT-001", version="v2")
    assert set(art.variables) == {"source_text", "field_schema"}
    assert set(reg.template_placeholders(art.text)) == {"source_text", "field_schema"}
    assert "不换算绝对日期" in art.text          # 时间口径：禁止虚构日期
    assert "照抄原文用词" in art.text            # 值口径：逐字抄录
    assert "不推测、不虚构" in art.text           # v1 原则保留
    assert "待人工确认" in art.text and "缺失" in art.text
    assert "仅整理信息，不判定故障原因" in art.text
    assert '{"value"' in art.text               # 输出格式 JSON 示例保留


def test_extract_v2_render_via_explicit_version():
    """显式版本渲染可用（v2 vs v1 黄金回归对照口径，T-41 三类测试之一）。"""
    reg = PromptRegistry()
    out = reg.render_prompt("P-EXTRACT-001",
                            {"source_text": "【报修文本】", "field_schema": "【字段清单】"},
                            version="v2")
    assert out.version == "v2" and "【报修文本】" in out.text and "【字段清单】" in out.text


# ---------- P-WOSFT-001 / P-WOSFT-002 契约（T-43 数据源切换，FR-B-005） ----------

def test_wosft_001_static_system_prompt():
    """P-WOSFT-001 = 训练 system 提示词：静态无变量、占位符为空、sha256 与注册表一致，
    且保留训练时的关键规则短语（与训练分布逐字对齐，禁原地改）。"""
    reg = PromptRegistry()
    art = reg.load_prompt("P-WOSFT-001")
    assert art.variables == ()
    assert reg.template_placeholders(art.text) == []
    assert art.sha256  # 非空
    # 训练 system 的关键规则短语必须逐字存在（保证推理 system 与训练同源）
    for phrase in ("只输出一个合法JSON对象", "与missing_fields互斥",
                   "不能因出现'未受伤'忽略同时明确提及的险情",
                   "不得根据知识库资料补造"):
        assert phrase in art.text, f"训练 system 提示词缺关键短语: {phrase!r}"


def test_wosft_001_no_active_vars_render_empty():
    """静态提示词渲染不传变量也通过（白名单为空），渲染结果与原文逐字一致。"""
    reg = PromptRegistry()
    art = reg.render_prompt("P-WOSFT-001", {})
    loaded = reg.load_prompt("P-WOSFT-001")
    assert art.text == loaded.text
    assert art.sha256 == loaded.sha256


def test_wosft_002_user_template_render():
    """P-WOSFT-002 = 推理 user 消息模板：channel/source_text/context 三变量正确替换，
    同输入渲染确定（四组公平性：同模板只换 context 值）。"""
    reg = PromptRegistry()
    args = {"channel": "通话转写", "source_text": "A300 花屏",
            "context": "（本次无参考资料）"}
    a = reg.render_prompt("P-WOSFT-002", args)
    b = reg.render_prompt("P-WOSFT-002", args)
    assert a.text == b.text and a.sha256 == b.sha256
    assert "报修渠道：通话转写" in a.text
    assert "A300 花屏" in a.text
    assert "（本次无参考资料）" in a.text
    # context 插槽替换后不留占位符
    assert "{context}" not in a.text and "{channel}" not in a.text


def test_wosft_002_unknown_variable_rejected():
    reg = PromptRegistry()
    with pytest.raises(PromptValidationError):
        reg.render_prompt("P-WOSFT-002",
                          {"channel": "x", "source_text": "y", "context": "z",
                           "instruction": "越权"})


def test_woexp_001_deprecated_still_loadable():
    """P-WOEXP-001 标记 deprecated 后，显式指定 v1 仍可加载（审计/回滚留档）；
    但默认 active 指针已不再指向它。"""
    reg = PromptRegistry()
    with pytest.raises(PromptValidationError):
        reg.load_prompt("P-WOEXP-001")          # 无 active 版本 → 拒载
    art = reg.load_prompt("P-WOEXP-001", version="v1")  # 显式版本可加载
    assert art.version == "v1"
    assert set(art.variables) == {"source_text", "category_scheme", "field_schema", "context"}
