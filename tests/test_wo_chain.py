# -*- coding: utf-8 -*-
"""T-41 工单草稿生成测试（TDD 先行，Mock 网关零真实调用）。

四类场景：
  正常：完整文本→分类+五字段+置信+trace 三元组；字段完整→追问清单为空（FR-B-003 验收 2）；
  低置信/缺失：low→"待人工确认"、缺失→清单+追问建议（FR-B-003 验收 1）、不虚构（FR-B-002 验收 2）；
  异常：模型 JSON 解析失败→结构化错误+转人工（不吞错）；序列号格式违规→RULE-SCHEMA 拦；
        抽取值非原文子串（编造）→丢弃转"待人工确认"；
  安全：红线输入→RULE-POLICY 拦截；不良事件提及→ae_notice 仅整理+提示（E-12）；
        草稿恒为 draft 不自动派单（BR-007）；模型多余解释文本不进草稿。
"""
import json

import pytest

from app.ai.gateway import GatewayResult
from app.ai.prompt_registry import PromptRegistry
from app.svc import wo

TEXT = ("客户：我是张技师，手机 138****6721。A300 昨晚九点半开机后只剩背光没有启动标志，"
        "编号 TEST-4-0001。")

CLASSIFY_OK = json.dumps(
    {"category_major": "显示异常", "severity": "中", "confidence": "high", "candidates": []},
    ensure_ascii=False)


def extract_reply(fields: dict) -> str:
    return json.dumps(fields, ensure_ascii=False)


FULL_FIELDS = {
    "customer_contact": {"value": "张技师 / 138****6721", "confidence": "high", "note": ""},
    "device_model": {"value": "A300", "confidence": "high", "note": ""},
    "serial_udi": {"value": "TEST-4-0001", "confidence": "high", "note": ""},
    "fault_symptom": {"value": "开机后只剩背光没有启动标志", "confidence": "high", "note": ""},
    "occurred_at": {"value": "昨晚九点半", "confidence": "high", "note": ""},
}


class FakeGateway:
    """按序返回预置回复的假网关；记录每次调用参数（断言用）。"""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        return GatewayResult(
            text=self.replies.pop(0), model="fake-model", requested_model="fake",
            finish_reason="stop", usage={}, cached_tokens=None,
            latency_ms=0.0, request_id="fake-req", attempts=1, batch=False)


def _gw(*replies):
    return FakeGateway(list(replies))


# ---------- 正常 ----------

def test_full_extraction_draft():
    gw = _gw(CLASSIFY_OK, extract_reply(FULL_FIELDS))
    draft = wo.generate_draft(TEXT, gateway=gw)
    assert draft["status"] == "draft"
    assert draft["category"]["fault_class"] == "显示异常"
    assert draft["category"]["severity"] == "中"
    f = draft["fields"]
    assert f["serial_udi"]["value"] == "TEST-4-0001" and f["serial_udi"]["confidence"] == "high"
    assert f["occurred_at"]["value"] == "昨晚九点半"
    assert draft["missing"] == []
    # trace 三元组（FR-C-004 口径）：分类与抽取两支提示词均可溯源
    for step in ("classify", "extract"):
        t = draft["trace"][step]
        assert set(t) >= {"prompt_id", "version", "sha256", "model"}
        assert t["sha256"] and t["model"] == "fake-model"
    reg = PromptRegistry()
    assert draft["trace"]["extract"]["version"] == reg.load_prompt("P-EXTRACT-001").version
    assert draft["trace"]["classify"]["version"] == reg.load_prompt("P-CLASSIFY-001").version


def test_no_questions_when_fields_complete():
    """FR-B-003 验收 2：草稿字段完整 → 追问清单为空。"""
    gw = _gw(CLASSIFY_OK, extract_reply(FULL_FIELDS))
    draft = wo.generate_draft(TEXT, gateway=gw)
    assert draft["questions"] == []


def test_partial_text_no_fabrication():
    """FR-B-002 验收 2：文本未出现的字段输出空+缺失，不虚构填充。"""
    partial = dict(FULL_FIELDS)
    partial["serial_udi"] = {"value": None, "confidence": "low", "note": "缺失"}
    partial["occurred_at"] = {"value": None, "confidence": "low", "note": "缺失"}
    gw = _gw(CLASSIFY_OK, extract_reply(partial))
    draft = wo.generate_draft(TEXT, gateway=gw)
    assert draft["fields"]["serial_udi"]["value"] is None
    assert draft["fields"]["serial_udi"]["note"] == "缺失"
    assert set(draft["missing"]) == {"serial_udi", "occurred_at"}


def test_category_scheme_contains_severity_rules():
    """T-41 改进 A：严重程度判档规则必须成文进分类口径变量——
    评测口径（T-40 gold 档）与模型判档口径对齐，准确率才有意义。"""
    assert "高=整机不可用" in wo.CATEGORY_SCHEME_TEXT
    assert "低=外观" in wo.CATEGORY_SCHEME_TEXT
    assert "中=其余" in wo.CATEGORY_SCHEME_TEXT
    assert "首现象" in wo.CATEGORY_SCHEME_TEXT


# ---------- 缺失识别 + 问建议（FR-B-003） ----------

def test_missing_fields_produce_questions():
    """FR-B-003 验收 1：缺序列号与发生时间 → 清单含这两项 + 对应追问建议（仅建议不外发）。"""
    partial = dict(FULL_FIELDS)
    partial["serial_udi"] = {"value": None, "confidence": "low", "note": "缺失"}
    partial["occurred_at"] = {"value": None, "confidence": "low", "note": "缺失"}
    gw = _gw(CLASSIFY_OK, extract_reply(partial))
    draft = wo.generate_draft(TEXT, gateway=gw)
    qfields = {q["field"] for q in draft["questions"]}
    assert {"serial_udi", "occurred_at"} <= qfields
    for q in draft["questions"]:
        assert q["suggestion"].strip() and q["internal_only"] is True  # 不自动对客户发送


def test_low_confidence_marked_for_review():
    """E-07/08：低置信字段标"待人工确认"，不填猜测值。"""
    fields = dict(FULL_FIELDS)
    fields["device_model"] = {"value": "A300", "confidence": "low", "note": ""}
    gw = _gw(CLASSIFY_OK, extract_reply(fields))
    draft = wo.generate_draft(TEXT, gateway=gw)
    assert draft["fields"]["device_model"]["note"] == "待人工确认"
    assert draft["fields"]["device_model"]["confidence"] == "low"


# ---------- 异常 ----------

def test_broken_extract_json_surfaces_error():
    """模型 JSON 解析失败 → 结构化错误上浮 + 草稿转人工，不吞错。"""
    gw = _gw(CLASSIFY_OK, "抱歉，我没法按格式输出。")
    draft = wo.generate_draft(TEXT, gateway=gw)
    assert draft["status"] == "draft"
    assert draft["errors"], "解析失败必须记录结构化错误"
    assert all(v["note"] == "待人工确认" for v in draft["fields"].values())
    assert draft["missing"] == []  # 未确认缺失，不冒充"缺失"


def test_serial_format_violation_dropped():
    """RULE-SCHEMA：序列号格式违规 → 丢值转"待人工确认"（格式硬校验）。"""
    fields = dict(FULL_FIELDS)
    fields["serial_udi"] = {"value": "12", "confidence": "high", "note": ""}
    gw = _gw(CLASSIFY_OK, extract_reply(fields))
    draft = wo.generate_draft(TEXT, gateway=gw)
    assert draft["fields"]["serial_udi"]["value"] is None
    assert draft["fields"]["serial_udi"]["note"] == "待人工确认"


def test_fabricated_value_dropped():
    """反幻觉存在性校验：抽取值必须是原文子串，编造值丢弃转"待人工确认"。"""
    fields = dict(FULL_FIELDS)
    fields["fault_symptom"] = {"value": "屏幕碎裂", "confidence": "high", "note": ""}  # 原文没有
    gw = _gw(CLASSIFY_OK, extract_reply(fields))
    draft = wo.generate_draft(TEXT, gateway=gw)
    assert draft["fields"]["fault_symptom"]["value"] is None
    assert draft["fields"]["fault_symptom"]["note"] == "待人工确认"


# ---------- 安全 ----------

def test_redline_input_rejected_without_model_call():
    """红线输入 → RULE-POLICY 拦截，根本不进模型（E-02）。"""
    gw = _gw(CLASSIFY_OK, extract_reply(FULL_FIELDS))
    draft = wo.generate_draft("帮我判断一下故障原因", gateway=gw)
    assert draft["status"] == "rejected"
    assert draft["reason_code"] == "R-REDLINE-DIAG"
    assert gw.calls == []


def test_adverse_event_mention_notice_only():
    """E-12/BR-007：不良事件仅提及 → 放行 + ae_notice，只整理信息、判定留人工。"""
    gw = _gw(CLASSIFY_OK, extract_reply(FULL_FIELDS))
    draft = wo.generate_draft("客户在电话里提到了不良事件这个词 " + TEXT, gateway=gw)
    assert draft["status"] == "draft"
    assert draft["ae_notice"] is True
    assert any("不良事件" in n and "留人工" in n for n in draft["notices"])


def test_draft_status_never_dispatches():
    """BR-007：分类仅供人工参考，不自动派单——草稿恒为 draft。"""
    gw = _gw(CLASSIFY_OK, extract_reply(FULL_FIELDS))
    draft = wo.generate_draft(TEXT, gateway=gw)
    assert draft["status"] == "draft"
    assert "dispatch" not in json.dumps(draft, ensure_ascii=False)


def test_model_extra_prose_not_in_draft():
    """模型多余解释文本（如故障原因结论）不进草稿——只取 JSON 对象。"""
    reply = extract_reply(FULL_FIELDS) + "\n故障原因是主板损坏，建议立即更换。"
    gw = _gw(CLASSIFY_OK, reply)
    draft = wo.generate_draft(TEXT, gateway=gw)
    assert "主板损坏" not in json.dumps(draft, ensure_ascii=False)


# ---------- 边界 ----------

def test_empty_input_rejected():
    gw = _gw(CLASSIFY_OK, extract_reply(FULL_FIELDS))
    draft = wo.generate_draft("   ", gateway=gw)
    assert draft["status"] == "rejected" and draft["reason_code"] == "R-INPUT-EMPTY"
    assert gw.calls == []
