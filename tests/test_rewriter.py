# -*- coding: utf-8 -*-
"""R2-2 Query Rewriting 模块测试。

覆盖场景：正常改写 / 开关关闭 / GatewayError 降级 / JSON 解析失败 /
rewrite_query 太短（BR-03）/ 空输入 / PromptValidationError 降级。
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ai.gateway import GatewayError
from app.ai.prompt_registry import PromptValidationError
from app.ai.rewriter import rewrite


# ---------------------------------------------------------------------------
# Fixtures / Helpers
# ---------------------------------------------------------------------------

class FakeGateway:
    """不打网络的网关替身（复用 test_chat_chain.py 模式）。"""

    def __init__(self, content=None, error=None, usage=None, run_id=None, model=None):
        self.content = content
        self.error = error
        self.usage = usage
        self.run_id = run_id
        self.model = model
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, "kwargs": kwargs})
        if self.error is not None:
            raise self.error
        return SimpleNamespace(content=self.content, text=self.content,
                               usage=self.usage, run_id=self.run_id,
                               model=self.model)


class FakeRegistry:
    """PromptRegistry 替身（render_prompt 返回固定 PromptArtifact）。"""

    def __init__(self, text="PROMPT", error=None):
        self.text = text
        self.error = error
        self.calls = []

    def render_prompt(self, prompt_id, variables):
        self.calls.append({"prompt_id": prompt_id, "variables": variables})
        if self.error is not None:
            raise self.error
        return SimpleNamespace(text=self.text, prompt_id=prompt_id)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestRewriterBasic:
    """正常路径 + 开关。"""

    def test_normal_rewrite_returns_rewritten_query(self):
        content = json.dumps({
            "rewrite_query": "样例文字 直接套用 适用条件 参考案例 跨型号 技术服务手册 套用规范",
            "keywords": ["样例文字", "直接套用", "适用条件", "参考案例", "跨型号"],
        })
        gw = FakeGateway(content=content)
        reg = FakeRegistry()
        res = rewrite("样例文字跟当前问题很像，能不能直接套用？",
                      enable=True, gateway=gw, registry=reg)
        assert res["used"] is True
        assert "样例文字" in res["rewrite_query"]
        assert len(res["keywords"]) == 5
        assert res["latency_ms"] >= 0  # FakeGateway 可能 < 1ms，真实 Gateway 会 > 0
        # registry 正确 prompt_id 调用
        assert reg.calls[0]["prompt_id"] == "P-REWRITE-001"
        assert reg.calls[0]["variables"]["question"].startswith("样例文字")

    def test_rewrite_captures_tokens_and_run_metadata(self):
        content = json.dumps({
            "rewrite_query": "样例文字 直接套用 适用条件 参考案例 跨型号 技术服务手册 套用规范",
            "keywords": ["样例文字", "直接套用", "适用条件", "参考案例", "跨型号"],
        })
        usage = {"prompt_tokens": 120, "completion_tokens": 35, "total_tokens": 155}
        gw = FakeGateway(content=content, usage=usage, run_id=88, model="qwen3.8-flash")
        res = rewrite("样例文字跟当前问题很像，能不能直接套用？",
                      enable=True, gateway=gw, registry=FakeRegistry())
        assert res["tokens"] == {"prompt": 120, "completion": 35, "total": 155}
        assert res["run_id"] == 88
        assert res["model"] == "qwen3.8-flash"

    def test_rewrite_tokens_kept_even_when_guard_degrades_after_call(self):
        """网关已返回但改写结果被 Guard 判无效：仍记录真实消耗的 token。"""
        content = json.dumps({"rewrite_query": "短", "keywords": ["短"]})
        usage = {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60}
        res = rewrite("一个问题", enable=True,
                      gateway=FakeGateway(content=content, usage=usage, run_id=77),
                      registry=FakeRegistry())
        assert res["used"] is False
        assert res["rewrite_query"] == "一个问题"
        assert res["tokens"] == {"prompt": 50, "completion": 10, "total": 60}
        assert res["run_id"] == 77

    def test_enable_false_does_not_call_gateway(self):
        gw = FakeGateway(content="{}")
        reg = FakeRegistry()
        res = rewrite("随便问", enable=False, gateway=gw, registry=reg)
        assert res["used"] is False
        assert res["rewrite_query"] == "随便问"
        assert gw.calls == []
        assert reg.calls == []


class TestRewriterDegradation:
    """全部降级安全网场景（BR-004）。"""

    def test_empty_input_returns_empty(self):
        gw = FakeGateway(content="{}")
        res = rewrite("", gateway=gw, registry=FakeRegistry())
        assert res["used"] is False
        assert res["rewrite_query"] == ""
        assert gw.calls == []

    def test_none_input_returns_empty(self):
        res = rewrite(None, gateway=FakeGateway(), registry=FakeRegistry())
        assert res["used"] is False
        assert res["rewrite_query"] == ""

    def test_gateway_error_degrades_to_raw(self):
        gw = FakeGateway(error=GatewayError("timeout", "超时", retryable=True))
        reg = FakeRegistry()
        res = rewrite("核对配置清单版本", gateway=gw, registry=reg)
        assert res["used"] is False
        assert res["rewrite_query"] == "核对配置清单版本"
        assert res["latency_ms"] == 0

    def test_json_parse_error_degrades_to_raw(self):
        gw = FakeGateway(content="not valid json")
        res = rewrite("一个问题", gateway=gw, registry=FakeRegistry())
        assert res["used"] is False
        assert res["rewrite_query"] == "一个问题"

    def test_rewrite_query_too_short_degrades(self):
        # BR-03：改写后长度必须 ≥ 原始 × 1.2
        content = json.dumps({"rewrite_query": "短", "keywords": ["短"]})
        gw = FakeGateway(content=content)
        res = rewrite("一个问题", gateway=gw, registry=FakeRegistry())
        assert res["used"] is False
        assert res["rewrite_query"] == "一个问题"

    def test_keywords_too_few_degrades(self):
        # BR-03：keywords 必须 ≥ 5 个
        content = json.dumps({
            "rewrite_query": "样例文字 直接套用 适用条件 参考案例 跨型号 技术服务手册 套用规范 服务 医疗",
            "keywords": ["样例文字"],  # 只有 1 个
        })
        gw = FakeGateway(content=content)
        res = rewrite("样例文字跟当前问题很像，能不能直接套用？", gateway=gw, registry=FakeRegistry())
        assert res["used"] is False
        assert res["rewrite_query"] == "样例文字跟当前问题很像，能不能直接套用？"

    def test_prompt_validation_error_degrades(self):
        reg = FakeRegistry(error=PromptValidationError("sha256 mismatch", "P-REWRITE-001", "expected", "actual"))
        res = rewrite("一个问题", gateway=FakeGateway(), registry=reg)
        assert res["used"] is False
        assert res["rewrite_query"] == "一个问题"

    def test_rewrite_query_empty_string_degrades(self):
        content = json.dumps({"rewrite_query": "", "keywords": []})
        gw = FakeGateway(content=content)
        res = rewrite("一个问题", gateway=gw, registry=FakeRegistry())
        assert res["used"] is False
        assert res["rewrite_query"] == "一个问题"

    def test_keywords_not_list_degrades(self):
        content = json.dumps({"rewrite_query": "样例文字 直接套用 适用条件 参考案例 跨型号 技术服务手册 套用规范 服务 医疗",
                              "keywords": "not a list"})
        gw = FakeGateway(content=content)
        res = rewrite("样例文字跟当前问题很像，能不能直接套用？", gateway=gw, registry=FakeRegistry())
        # keywords 不是 list → 转为空 list → length check → 降级
        assert res["used"] is False


class TestRewriterIntegrationReal:
    """真实 Registry + Gateway（但测试 prompt 变量白名单已校验）。"""

    def test_real_prompt_registry_loads(self):
        """P-REWRITE-001 通过 Registry 加载且 sha256 校验通过。"""
        from app.ai.prompt_registry import PromptRegistry
        reg = PromptRegistry()
        art = reg.render_prompt("P-REWRITE-001", {"question": "测试问题"})
        assert "查询改写" in art.text
        assert "测试问题" in art.text
