# -*- coding: utf-8 -*-
"""iter-v4 T8：LoRA 重试预算收紧 + 连续失败熔断 + 配置解析测试。"""
import json
from types import SimpleNamespace

import pytest

from app.ai.gateway import GatewayError, GatewayResult
from app.ai.prompt_registry import PromptRegistry
from app.config import load_settings
from app.svc import wo

TEXT = "客户：A300 昨晚九点半开机后只剩背光没有启动标志，编号 TEST-4-0001。"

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
        self.calls = 0
        self.run_extras = []

    def chat(self, messages, **kwargs):
        self.calls += 1
        rc = kwargs.get("run_ctx")
        self.run_extras.append(dict(rc.extra) if rc is not None else {})
        return GatewayResult(
            text=self.replies.pop(0), model="fake", requested_model="fake",
            finish_reason="stop", usage={}, cached_tokens=None,
            latency_ms=0.0, request_id="r", attempts=1, batch=False)


class RaiseGateway:
    def __init__(self, err):
        self.err = err
        self.calls = 0

    def chat(self, messages, **kwargs):
        self.calls += 1
        raise self.err


@pytest.fixture
def registry():
    return PromptRegistry()


def _settings(threshold=3, cooldown=300.0, max_retries=1):
    return SimpleNamespace(
        lora_breaker_threshold=threshold,
        lora_breaker_cooldown_s=cooldown,
        lora_max_retries=max_retries,
    )


def _net_err():
    return GatewayError("network", "connection refused", retryable=True)


def _fallback():
    return FakeGateway([CLASSIFY_OK, LEGACY_FIELDS])


# ---------------- 配置解析 ----------------

def test_config_defaults_and_env_override():
    s = load_settings(env={"LLM_PROVIDER": "dashscope"})
    assert s.lora_max_retries == 1
    assert s.lora_breaker_threshold == 3
    assert s.lora_breaker_cooldown_s == 300.0

    s2 = load_settings(env={
        "LLM_PROVIDER": "dashscope",
        "LLM_LORA_MAX_RETRIES": "0",
        "LLM_LORA_BREAKER_THRESHOLD": "0",
        "LLM_LORA_BREAKER_COOLDOWN": "60",
    })
    assert s2.lora_max_retries == 0
    assert s2.lora_breaker_threshold == 0
    assert s2.lora_breaker_cooldown_s == 60.0

    s3 = load_settings(env={
        "LLM_PROVIDER": "dashscope",
        "LLM_LORA_MAX_RETRIES": "abc",
        "LLM_LORA_BREAKER_THRESHOLD": "-2",
        "LLM_LORA_BREAKER_COOLDOWN": "bad",
    })
    assert s3.lora_max_retries == 1
    assert s3.lora_breaker_threshold == 0
    assert s3.lora_breaker_cooldown_s == 300.0


def test_build_lora_gateway_passes_retry_budget():
    settings = SimpleNamespace(
        lora_base_url="http://127.0.0.1:18000/v1",
        lora_model="Qwen2.5-7B-Instruct",
        lora_api_key="",
        lora_timeout=15.0,
        lora_max_retries=1,
    )
    gw = wo._build_lora_gateway(settings)
    assert gw._max_retries == 1
    assert gw._retry_backoff == 0.2
    assert gw._timeout == 15.0


# ---------------- 连续失败熔断 ----------------

def test_breaker_opens_after_threshold_and_skips_lora(registry):
    settings = _settings(threshold=2, cooldown=300.0)
    lora_gw = RaiseGateway(_net_err())

    # 第 1 次失败：回退，熔断未触发
    fb1 = _fallback()
    d1 = wo.generate_draft(TEXT, provider="lora", lora_gateway=lora_gw,
                           fallback_gateway=fb1, registry=registry, settings=settings)
    assert "已回退" in " ".join(d1["notices"] + d1["errors"])
    assert lora_gw.calls == 1
    assert d1["risk"]["assessment_status"] == "incomplete"
    assert d1["risk"]["ack_required"] is True
    assert "lora_fallback" in d1["risk"]["reasons"]
    assert len(fb1.run_extras) == 2
    assert all(e.get("lora_fallback") is True for e in fb1.run_extras)

    # 第 2 次失败：达到阈值 → 熔断打开
    fb2 = _fallback()
    wo.generate_draft(TEXT, provider="lora", lora_gateway=lora_gw,
                      fallback_gateway=fb2, registry=registry, settings=settings)
    assert lora_gw.calls == 2

    # 第 3 次：冷却期内直接跳过 LoRA（不再调用 lora_gw）
    fb3 = _fallback()
    d3 = wo.generate_draft(TEXT, provider="lora", lora_gateway=lora_gw,
                           fallback_gateway=fb3, registry=registry, settings=settings)
    assert lora_gw.calls == 2, "熔断期内不应再请求 LoRA 端点"
    assert len(fb3.replies) == 0  # legacy 两次调用都执行了
    assert len(fb3.run_extras) == 2
    assert all(e.get("breaker_skipped") is True for e in fb3.run_extras)
    assert all(e.get("lora_fallback") is True for e in fb3.run_extras)
    joined = " ".join(d3["notices"] + d3["errors"])
    assert "熔断跳过" in joined
    # 风险口径不变
    assert d3["risk"]["assessment_status"] == "incomplete"
    assert d3["risk"]["ack_required"] is True
    assert "risk_assessment_incomplete" in d3["risk"]["reasons"]
    assert "lora_fallback" in d3["risk"]["reasons"]


def test_breaker_half_open_after_cooldown_allows_probe_success_resets(registry, monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(wo.time, "monotonic", lambda: clock["now"])
    settings = _settings(threshold=1, cooldown=60.0)
    lora_gw = RaiseGateway(_net_err())

    wo.generate_draft(TEXT, provider="lora", lora_gateway=lora_gw,
                      fallback_gateway=_fallback(), registry=registry, settings=settings)
    assert lora_gw.calls == 1

    # 冷却期内跳过
    wo.generate_draft(TEXT, provider="lora", lora_gateway=lora_gw,
                      fallback_gateway=_fallback(), registry=registry, settings=settings)
    assert lora_gw.calls == 1

    # 冷却结束后放行一次探测：成功 → 清零
    clock["now"] = 1061.0
    ok_gw = FakeGateway([WOSFT_JSON])
    d = wo.generate_draft(TEXT, provider="lora", lora_gateway=ok_gw,
                          fallback_gateway=_fallback(), registry=registry, settings=settings)
    assert ok_gw.calls == 1
    assert d["risk"]["risk_signal"] == "明确风险表述"

    # 成功清零后：再失败 1 次才重新打开（阈值=1），此处先确认正常调用不再被跳过
    ok_gw2 = FakeGateway([WOSFT_JSON])
    wo.generate_draft(TEXT, provider="lora", lora_gateway=ok_gw2,
                      fallback_gateway=_fallback(), registry=registry, settings=settings)
    assert ok_gw2.calls == 1


def test_success_resets_failure_count(registry):
    settings = _settings(threshold=2, cooldown=300.0)
    fail_gw = RaiseGateway(_net_err())
    wo.generate_draft(TEXT, provider="lora", lora_gateway=fail_gw,
                      fallback_gateway=_fallback(), registry=registry, settings=settings)
    assert fail_gw.calls == 1  # failures=1

    ok_gw = FakeGateway([WOSFT_JSON])
    wo.generate_draft(TEXT, provider="lora", lora_gateway=ok_gw,
                      fallback_gateway=_fallback(), registry=registry, settings=settings)
    assert ok_gw.calls == 1  # failures 清零

    # 再失败一次（累计 1，未达阈值 2）：下一次仍应尝试 LoRA，而不是熔断跳过
    wo.generate_draft(TEXT, provider="lora", lora_gateway=fail_gw,
                      fallback_gateway=_fallback(), registry=registry, settings=settings)
    assert fail_gw.calls == 2
    ok_gw2 = FakeGateway([WOSFT_JSON])
    wo.generate_draft(TEXT, provider="lora", lora_gateway=ok_gw2,
                      fallback_gateway=_fallback(), registry=registry, settings=settings)
    assert ok_gw2.calls == 1


def test_breaker_can_be_disabled_with_threshold_zero(registry):
    settings = _settings(threshold=0, cooldown=300.0)
    lora_gw = RaiseGateway(_net_err())
    for _ in range(4):
        wo.generate_draft(TEXT, provider="lora", lora_gateway=lora_gw,
                          fallback_gateway=_fallback(), registry=registry, settings=settings)
    assert lora_gw.calls == 4, "阈值 0 表示关闭熔断，每次都会尝试 LoRA"


def test_non_retryable_error_does_not_increment_breaker(registry):
    settings = _settings(threshold=1, cooldown=300.0)
    auth_gw = RaiseGateway(GatewayError("auth", "invalid key", retryable=False))
    with pytest.raises(GatewayError):
        wo.generate_draft(TEXT, provider="lora", lora_gateway=auth_gw,
                          fallback_gateway=_fallback(), registry=registry, settings=settings)
    assert auth_gw.calls == 1
    # 不可重试错误不累计熔断：下一次仍会调用 LoRA
    ok_gw = FakeGateway([WOSFT_JSON])
    wo.generate_draft(TEXT, provider="lora", lora_gateway=ok_gw,
                      fallback_gateway=_fallback(), registry=registry, settings=settings)
    assert ok_gw.calls == 1
