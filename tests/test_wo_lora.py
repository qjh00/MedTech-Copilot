# -*- coding: utf-8 -*-
"""P0/D22 LoRA(G3) 生成链测试（TDD 先行）。

覆盖 wo_lora.generate_draft（P-WOSFT-001/002 单次调用）：
- 字段映射 model→device_model 等；customer_contact 恒缺失（P-WOSFT 不抽）；
- 硬接地：未接地值清空并进入 missing（不流出编造值）；
- risk_evidence 接地（未接地清空，risk_signal 保留）；
- risk_review_required 提示人工复核；
- 消息为 system+user 两条 P-WOSFT，temperature=0.0；
- 输出解析失败 → 字段缺失、记 errors、不崩溃；
- uncertain 字段保留低值、serial_udi 格式校验仍生效。
"""
import pytest

from app.ai.prompt_registry import PromptRegistry
from app.svc.wo_lora import generate_draft


class _Res:
    def __init__(self, text, model="Qwen2.5-7B-Instruct-LoRA"):
        self.text = text
        self.model = model
        self.usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}


class FakeGateway:
    """记录调用并返回固定文本，零网络。"""

    def __init__(self, text):
        self._text = text
        self.calls = []

    def chat(self, messages, *, temperature=0.0, **kw):
        self.calls.append({"messages": messages, "temperature": temperature, **kw})
        return _Res(self._text)


@pytest.fixture
def registry():
    return PromptRegistry()


GOOD_JSON = """{
  "model": "A300", "serial_number": "TEST-3-0001",
  "occurrence_time": "今天中午", "symptom": "开机黑屏",
  "fault_category": "显示异常",
  "missing_fields": [], "uncertain_fields": [],
  "risk_signal": "未提及风险影响", "risk_evidence": null,
  "risk_review_required": false
}"""


def test_field_mapping_and_messages(registry):
    gw = FakeGateway(GOOD_JSON)
    text = "今天中午 A300 开机黑屏，序列号 TEST-3-0001"
    draft = generate_draft(text, gateway=gw, registry=registry)

    assert draft["status"] == "draft"
    assert draft["fields"]["device_model"]["value"] == "A300"
    assert draft["fields"]["serial_udi"]["value"] == "TEST-3-0001"
    assert draft["fields"]["occurred_at"]["value"] == "今天中午"
    assert draft["fields"]["fault_symptom"]["value"] == "开机黑屏"
    # P-WOSFT 不抽联系人 → 恒缺失
    assert draft["fields"]["customer_contact"]["value"] is None
    assert draft["fields"]["customer_contact"]["confidence"] == "missing"
    assert "customer_contact" in draft["missing"]
    # 分类映射（5 枚举一致）
    assert draft["category"]["fault_class"] == "显示异常"
    assert draft["category"]["severity"] is None
    # 消息结构：system + user 两条 P-WOSFT，温度 0
    assert len(gw.calls) == 1
    msgs = gw.calls[0]["messages"]
    assert [m["role"] for m in msgs] == ["system", "user"]
    assert gw.calls[0]["temperature"] == 0.0
    # risk 块存在
    assert "risk" in draft
    assert draft["risk"]["risk_signal"] == "未提及风险影响"


def test_hard_grounding_clears_ungrounded_and_marks_missing(registry):
    raw = """{
      "model": "编造型号X9", "serial_number": "TEST-3-0001",
      "occurrence_time": "今天中午", "symptom": "开机黑屏",
      "fault_category": "显示异常",
      "missing_fields": [], "uncertain_fields": [],
      "risk_signal": "未提及风险影响", "risk_evidence": null,
      "risk_review_required": false
    }"""
    gw = FakeGateway(raw)
    text = "今天中午设备开机黑屏，序列号 TEST-3-0001"  # 原文无 "编造型号X9"
    draft = generate_draft(text, gateway=gw, registry=registry)

    assert draft["fields"]["device_model"]["value"] is None
    assert draft["fields"]["device_model"]["confidence"] == "missing"
    assert "device_model" in draft["missing"]
    # 接地正确的字段保留
    assert draft["fields"]["serial_udi"]["value"] == "TEST-3-0001"
    # errors 留痕
    assert any("device_model" in e for e in draft["errors"])


def test_risk_evidence_grounding_keeps_risk_signal(registry):
    raw = """{
      "model": null, "serial_number": null,
      "occurrence_time": null, "symptom": "设备发烫",
      "fault_category": "其他",
      "missing_fields": ["model","serial_number","occurrence_time"], "uncertain_fields": [],
      "risk_signal": "明确风险表述", "risk_evidence": "模型编造的一句不存在的话",
      "risk_review_required": true
    }"""
    gw = FakeGateway(raw)
    text = "客户说设备发烫，有点担心"
    draft = generate_draft(text, gateway=gw, registry=registry)

    # risk_evidence 未接地 → 清空；risk_signal 保留，但判断必须标为不完整。
    assert draft["risk"]["risk_evidence"] is None
    assert draft["risk"]["risk_signal"] == "明确风险表述"
    assert draft["risk"]["risk_review_required"] is True
    assert draft["risk"]["assessment_status"] == "incomplete"
    assert draft["risk"]["ack_required"] is True

    # 即使模型把 review 写成 false，未接地证据也不能变成“完整且无需核对”。
    raw_false = raw.replace('"risk_review_required": true',
                            '"risk_review_required": false')
    draft_false = generate_draft(
        text, gateway=FakeGateway(raw_false), registry=registry)
    assert draft_false["risk"]["assessment_status"] == "incomplete"
    assert draft_false["risk"]["ack_required"] is True

    # 接地的 evidence 保留
    raw2 = raw.replace('"模型编造的一句不存在的话"', '"设备发烫"')
    gw2 = FakeGateway(raw2)
    draft2 = generate_draft(text, gateway=gw2, registry=registry)
    assert draft2["risk"]["risk_evidence"] == "设备发烫"


def test_non_string_risk_evidence_makes_assessment_incomplete(registry):
    raw = """{
      "model": null, "serial_number": null,
      "occurrence_time": null, "symptom": "设备发烫",
      "fault_category": "其他",
      "missing_fields": ["model","serial_number","occurrence_time"], "uncertain_fields": [],
      "risk_signal": "未提及风险影响", "risk_evidence": 123,
      "risk_review_required": false
    }"""
    draft = generate_draft("客户说设备发烫，有点担心", gateway=FakeGateway(raw),
                           registry=registry)
    assert draft["risk"]["risk_evidence"] is None
    assert draft["risk"]["assessment_status"] == "incomplete"
    assert draft["risk"]["ack_required"] is True


def test_parse_failure_degrades_to_missing(registry):
    gw = FakeGateway("这不是一个合法的 JSON {{")
    draft = generate_draft("设备坏了", gateway=gw, registry=registry)
    assert draft["status"] == "draft"
    for k in ("device_model", "serial_udi", "occurred_at", "fault_symptom", "customer_contact"):
        assert draft["fields"][k]["value"] is None
    assert draft["errors"]
    assert draft["risk"]["risk_review_required"] is False


def test_uncertain_field_kept_low_confidence(registry):
    raw = """{
      "model": "A300", "serial_number": "TEST-3-0001",
      "occurrence_time": "今天中午", "symptom": "开机黑屏",
      "fault_category": "显示异常",
      "missing_fields": [], "uncertain_fields": ["occurrence_time"],
      "risk_signal": "未提及风险影响", "risk_evidence": null,
      "risk_review_required": false
    }"""
    gw = FakeGateway(raw)
    text = "今天中午 A300 开机黑屏，序列号 TEST-3-0001"
    draft = generate_draft(text, gateway=gw, registry=registry)
    assert draft["fields"]["occurred_at"]["value"] == "今天中午"
    assert draft["fields"]["occurred_at"]["confidence"] == "low"
    assert draft["fields"]["occurred_at"]["note"] == "不确定"


def test_normalize_matches_experiment_woexp():
    """生产复刻的 normalize_prediction 须与实验 woexp 口径逐字段一致（防漂移）。"""
    try:
        from experiments.finetune.woexp import normalize_prediction as exp_norm
    except ImportError as _e:
        pytest.skip(f"experiments/ removed: {_e}")
    from app.svc.wo_lora import normalize_prediction as prod_norm

    vectors = [
        GOOD_JSON,
        '{"model":"X","serial_number":null,"occurrence_time":"昨天","symptom":"坏了",'
        '"fault_category":"软件故障","missing_fields":["serial_number"],'
        '"uncertain_fields":[],"risk_signal":"明确风险表述","risk_evidence":"有点怕",'
        '"risk_review_required":true}',
        '不是 JSON',
        '{"model":"A","fault_category":"非法类","missing_fields":"不是列表",'
        '"risk_review_required":"maybe"}',  # 缺键 + 非法枚举 + 非布尔
    ]
    for v in vectors:
        e = exp_norm(v)
        p = prod_norm(v)
        assert e["parse_ok"] == p["parse_ok"], v
        for k in ("model", "serial_number", "occurrence_time", "symptom",
                  "fault_category", "risk_signal", "risk_evidence", "risk_review_required"):
            assert e[k] == p[k], (k, v)
        assert e["missing_fields"] == p["missing_fields"], v
        assert e["uncertain_fields"] == p["uncertain_fields"], v


def test_serial_udi_format_validation_still_applies(registry):
    raw = GOOD_JSON.replace('"serial_number": "TEST-3-0001"', '"serial_number": "格式不对的号"')
    gw = FakeGateway(raw)
    text = "今天中午 A300 开机黑屏，序列号 格式不对的号"
    draft = generate_draft(text, gateway=gw, registry=registry)
    # 序列号虽在原文但格式不合规 → 清空标缺失
    assert draft["fields"]["serial_udi"]["value"] is None
    assert "serial_udi" in draft["missing"]


# ---------- B2'/D27：T1 确定性安全兜底 + T2 证伪 ----------

RISK_FALSE_JSON = """{
  "model": null, "serial_number": null,
  "occurrence_time": null, "symptom": "屏幕变为空白",
  "fault_category": "显示异常",
  "missing_fields": ["model","serial_number","occurrence_time"], "uncertain_fields": [],
  "risk_signal": "明确否认风险影响", "risk_evidence": "未报告患者受到伤害",
  "risk_review_required": false
}"""


def test_t1_3001_danger_forces_review_override_model_false(registry):
    """T1 修复：3-001 原文（险情+否认），模型判 review=False → 兜底强制 True。"""
    gw = FakeGateway(RISK_FALSE_JSON)
    text = "屏幕变为空白，通气停止。未报告患者受到伤害。"
    draft = generate_draft(text, gateway=gw, registry=registry)
    assert draft["risk"]["risk_review_required"] is True
    # 留痕：errors 中含强制复核说明
    assert any("强制人工复核" in e for e in draft["errors"])


def test_t1_pure_denial_no_danger_respects_model_false(registry):
    """纯否认无险情 → 不触发兜底，模型 False 保持。"""
    gw = FakeGateway(RISK_FALSE_JSON.replace("屏幕变为空白", "屏幕显示模糊"))
    text = "屏幕显示模糊，没有伤到任何人。"  # 不含任何险情关键词
    draft = generate_draft(text, gateway=gw, registry=registry)
    assert draft["risk"]["risk_review_required"] is False


def test_t1_model_true_not_downgraded(registry):
    """模型已判 review=True 且文本无险情 → 保持 True，不被下调。"""
    raw = RISK_FALSE_JSON.replace('"risk_review_required": false',
                                   '"risk_review_required": true')
    raw = raw.replace('"risk_signal": "明确否认风险影响"',
                      '"risk_signal": "明确风险表述"')
    gw = FakeGateway(raw)
    text = "客户说设备显示有点问题，有点担心"  # 无险情关键词
    draft = generate_draft(text, gateway=gw, registry=registry)
    assert draft["risk"]["risk_review_required"] is True


T2_HALLUCINATED_TIME_JSON = """{
  "model": null, "serial_number": null,
  "occurrence_time": "约这两天", "symptom": "机器放在充电座上却越充越少",
  "fault_category": "电源异常",
  "missing_fields": ["model","serial_number"], "uncertain_fields": ["occurrence_time"],
  "risk_signal": "未提及风险影响", "risk_evidence": null,
  "risk_review_required": false
}"""


def test_t2_hallucinated_time_cleared_by_hard_grounding(registry):
    """T2 证伪：B1 输出'约这两天'（不在原文'约为这两天'）→ 生产硬接地清空，不流出。"""
    gw = FakeGateway(T2_HALLUCINATED_TIME_JSON)
    text = ("机器放在充电座上却越充越少。时间约为这两天，具体哪天记不住。"
            "设备是型号没看清。")
    draft = generate_draft(text, gateway=gw, registry=registry)
    # "约这两天" 不是原文子串 → 硬接地清空
    assert draft["fields"]["occurred_at"]["value"] is None
    assert draft["fields"]["occurred_at"]["confidence"] == "missing"
    assert any("occurred_at" in e or "抽取值不在原文" in e for e in draft["errors"])
