# -*- coding: utf-8 -*-
"""P0-4 接入层测试：provider 分支 + LoRA 端点不可达回退（TDD 验证）。

覆盖：
  - provider=lora → 走 wo_lora 链（risk 块 + 字段映射 + severity=None）
  - 可重试 GatewayError（network/timeout/server/rate_limit）→ 回退 legacy 并留痕
  - 不可重试 GatewayError（4xx 鉴权/参数）→ 向上抛，不回退
  - provider=dashscope / 默认 → legacy 行为不变（无 risk 键）
"""
import json

import pytest

from app.ai.gateway import GatewayError, GatewayResult
from app.ai.prompt_registry import PromptRegistry
from app.svc import wo

TEXT = ("客户：A300 昨晚九点半开机后只剩背光没有启动标志，编号 TEST-4-0001。")

CLASSIFY_OK = json.dumps(
    {"category_major": "显示异常", "severity": "中", "confidence": "high", "candidates": []},
    ensure_ascii=False)

LEGACY_FIELDS = json.dumps({
    "customer_contact": {"value": None, "confidence": "missing", "note": "缺失"},
    "device_model": {"value": "A300", "confidence": "high", "note": ""},
    "serial_udi": {"value": "TEST-4-0001", "confidence": "high", "note": ""},
    "fault_symptom": {"value": "开机后只剩背光没有启动标志", "confidence": "high", "note": ""},
    "occurred_at": {"value": "昨晚九点半", "confidence": "high", "note": ""},
}, ensure_ascii=False)

WOSFT_JSON = json.dumps({
    "model": "A300", "serial_number": "TEST-4-0001", "occurrence_time": "昨晚九点半",
    "symptom": "开机后只剩背光没有启动标志", "fault_category": "显示异常",
    "missing_fields": [], "uncertain_fields": [],
    "risk_signal": "明确风险表述", "risk_evidence": "只剩背光", "risk_review_required": True,
}, ensure_ascii=False)


class FakeGateway:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        return GatewayResult(
            text=self.replies.pop(0), model="fake", requested_model="fake",
            finish_reason="stop", usage={}, cached_tokens=None,
            latency_ms=0.0, request_id="r", attempts=1, batch=False)


class RaiseGateway:
    """首次 chat 抛指定 GatewayError。"""

    def __init__(self, err):
        self.err = err
        self.calls = 0

    def chat(self, messages, **kwargs):
        self.calls += 1
        raise self.err


@pytest.fixture
def registry():
    return PromptRegistry()


def test_provider_lora_routes_to_wo_lora(registry):
    gw = FakeGateway([WOSFT_JSON])
    draft = wo.generate_draft(TEXT, provider="lora", lora_gateway=gw, registry=registry)
    assert draft["status"] == "draft"
    # risk 块产出
    assert draft["risk"]["risk_signal"] == "明确风险表述"
    assert draft["risk"]["risk_review_required"] is True
    # 字段映射 + 接地
    assert draft["fields"]["device_model"]["value"] == "A300"
    assert draft["fields"]["serial_udi"]["value"] == "TEST-4-0001"
    assert draft["fields"]["customer_contact"]["confidence"] == "missing"
    # P-WOSFT 无 severity
    assert draft["category"]["fault_class"] == "显示异常"
    assert draft["category"]["severity"] is None
    # trace 留痕 P-WOSFT
    assert "wosft_system" in draft["trace"] and "wosft_user" in draft["trace"]
    assert gw.calls and "temperature" in gw.calls[0]


def test_lora_retryable_error_falls_back_to_legacy(registry):
    lora_gw = RaiseGateway(GatewayError("network", "connection refused", retryable=True))
    fb_gw = FakeGateway([CLASSIFY_OK, LEGACY_FIELDS])
    draft = wo.generate_draft(TEXT, provider="lora", lora_gateway=lora_gw,
                              fallback_gateway=fb_gw, registry=registry)
    # 回退到 legacy：severity 有值（P-WOSFT 不会给）
    assert draft["category"]["severity"] == "中"
    assert draft["fields"]["serial_udi"]["value"] == "TEST-4-0001"
    # 留痕
    joined = " ".join(draft["notices"] + draft["errors"])
    assert "已回退 qwen3.8-flash" in joined
    assert "network" in joined
    assert lora_gw.calls == 1 and len(fb_gw.calls) == 2


def test_lora_non_retryable_error_does_not_fall_back(registry):
    lora_gw = RaiseGateway(GatewayError("auth", "invalid api key", retryable=False))
    fb_gw = FakeGateway([CLASSIFY_OK, LEGACY_FIELDS])
    with pytest.raises(GatewayError):
        wo.generate_draft(TEXT, provider="lora", lora_gateway=lora_gw,
                          fallback_gateway=fb_gw, registry=registry)
    assert len(fb_gw.calls) == 0  # 未触发回退


def test_default_provider_stays_legacy(registry):
    gw = FakeGateway([CLASSIFY_OK, LEGACY_FIELDS])
    draft = wo.generate_draft(TEXT, gateway=gw, registry=registry)
    assert draft["category"]["severity"] == "中"
    # iter-v3 D-V3-03：legacy 没有完整风险语义，但必须统一关键词兜底并人工核对。
    assert draft["risk"]["assessment_status"] == "incomplete"
    assert draft["risk"]["ack_required"] is True
    assert "risk_assessment_incomplete" in draft["risk"]["reasons"]


def test_dashscope_provider_stays_legacy(registry):
    gw = FakeGateway([CLASSIFY_OK, LEGACY_FIELDS])
    draft = wo.generate_draft(TEXT, provider="dashscope", gateway=gw, registry=registry)
    assert draft["category"]["severity"] == "中"
    assert draft["risk"]["assessment_status"] == "incomplete"
    assert draft["risk"]["ack_required"] is True
