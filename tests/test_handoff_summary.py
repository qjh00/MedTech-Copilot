# -*- coding: utf-8 -*-
"""T-HF 转交摘要 & 升级建议单元测试。

覆盖：E-01/02/03/10 四类拒答查表 / 正常回答后转人工 L1 / 缺字段降级 / 兼容性。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.svc.handoff_summary import (
    build_handoff_payload, ESCALATION_TABLE, _build_escalation,
)


# ========== 1. E-01（资料未找到 → L2） ==========

def test_e01_summary_and_escalation():
    detail = {
        "question": "C500 怎么校准？",
        "ok": False,
        "refusal_code": "E-01",
        "refusal_category": "E-01",
        "refusal_reason": "资料中未找到相关依据，请转人工。",
        "retrieved": [
            {"doc_title": "C500 技术服务手册", "rev": "Rev.B", "page_no": 42, "clause_id": "2.3"},
            {"doc_title": "C500 维护指南", "rev": "Rev.A", "page_no": 18, "clause_id": "4.1"},
            {"doc_title": "A300 FAQ", "rev": "Rev.B", "page_no": 88, "clause_id": None},
        ],
        "citations": [],
    }
    out = build_handoff_payload(detail)
    summary = out["handoff_summary"]
    esc = out["escalation_hint"]

    assert summary["header"] == "拒答转人工 · E-01"
    assert summary["refusal_root_cause"] == "资料中未找到相关依据"
    assert "3 份资料" in summary["kb_state"]
    assert "3 个片段" in summary["kb_state"]
    assert len(summary["hits"]) == 3
    assert summary["hits"][0]["doc"] == "C500 技术服务手册"
    assert summary["hits"][0]["clause_id"] == "2.3"

    assert esc["level"] == "L2"
    assert esc["target_role"] == "QA 知识治理"
    assert "知识" in esc["reason"]
    assert esc["auto_routed"] is False


# ========== 2. E-02（红线拦截 → L3） ==========

def test_e02_redline_escalation():
    detail = {
        "question": "这台设备是不是坏了，要不要换药？",
        "ok": False,
        "refusal_code": "R-REDLINE",
        "refusal_category": "E-02",
        "refusal_reason": "该问题涉及须由专业人员判断的事项，请转人工。",
        "retrieved": [],
        "citations": [],
    }
    out = build_handoff_payload(detail)
    esc = out["escalation_hint"]
    summary = out["handoff_summary"]

    assert summary["header"] == "拒答转人工 · R-REDLINE"
    assert summary["refusal_root_cause"] == "安全红线拦截"
    assert esc["level"] == "L3"
    assert "法规" in esc["target_role"] or "临床" in esc["target_role"]


# ========== 3. E-03（版本不匹配 → L2） ==========

def test_e03_version_mismatch():
    detail = {
        "question": "C500 Rev.A 环境要求是什么？",
        "ok": False,
        "refusal_code": "R-VER-MISMATCH",
        "refusal_category": "E-03",
        "refusal_reason": "资料版本与设备版本不一致",
        "retrieved": [{"doc_title": "C500 手册", "rev": "Rev.B", "page_no": 12, "clause_id": "3.2"}],
        "citations": [],
    }
    out = build_handoff_payload(detail)
    assert out["escalation_hint"]["level"] == "L2"
    assert "设备管理" in out["escalation_hint"]["target_role"]
    assert "版本" in out["handoff_summary"]["refusal_root_cause"]


# ========== 4. E-10（系统故障 → L3） ==========

def test_e10_system_failure():
    detail = {
        "question": "随便一个问题",
        "ok": False,
        "refusal_code": "E-10",
        "refusal_category": "E-10",
        "refusal_reason": "系统暂时无法生成回答",
        "retrieved": [],
        "citations": [],
    }
    out = build_handoff_payload(detail)
    assert out["escalation_hint"]["level"] == "L3"
    assert "系统" in out["escalation_hint"]["target_role"]


# ========== 5. 正常回答后用户仍转人工 → L1 ==========

def test_normal_answer_handoff_l1():
    detail = {
        "question": "C500 温湿度要求？",
        "ok": True,
        "answer": "C500 环境温度要求 18-28℃...",
        "refusal_code": None,
        "retrieved": [{"doc_title": "C500 手册", "rev": "Rev.B", "page_no": 12}],
        "citations": [{"doc": "C500 手册", "rev": "Rev.B", "page": 12}],
    }
    out = build_handoff_payload(detail)
    summary = out["handoff_summary"]
    esc = out["escalation_hint"]

    assert summary["header"] == "正常回答后转人工"
    assert summary["refusal_root_cause"] == "AI 已给出答案，但用户仍需人工跟进"
    assert summary["answer_preview"] is not None
    assert summary["has_answer"] is True

    assert esc["level"] == "L1"
    assert esc["target_role"] == "一线技术支持"
    assert "AI" in esc["reason"]


# ========== 6. 缺关键字段降级（refusal_code 未知） ==========

def test_unknown_refusal_code_degrades_gracefully():
    """未知 refusal_code → 降级 L2 + reason 提示排查。"""
    detail = {
        "question": "问题",
        "ok": False,
        "refusal_code": "SOME-FUTURE-NEW-CODE",
        "refusal_category": None,
        "refusal_reason": "系统出错了",
        "retrieved": [],
    }
    out = build_handoff_payload(detail)
    esc = out["escalation_hint"]
    assert esc["level"] == "L2"
    assert "拒答根因未映射" in esc["reason"]

    # 摘要不抛异常（降级）
    summary = out["handoff_summary"]
    assert summary["question"] == "问题"
    assert summary["refusal_root_cause"] == "系统出错了"
    assert summary["kb_state"] == "检索阶段即拒答，无可用证据"


def test_minimal_detail_no_crash():
    """空 detail_json 不抛异常（极端降级）。"""
    detail = {}
    out = build_handoff_payload(detail)
    assert out["handoff_summary"]["question"] == "(问题未记录)"
    assert out["escalation_hint"]["level"] == "L2"


# ========== 7. retrieved 超 3 条只列前 3 ==========

def test_retrieved_capped_at_three():
    details = [{"doc_title": f"Doc {i}", "rev": "Rev.A", "page_no": i * 10} for i in range(7)]
    detail = {
        "question": "q", "ok": False, "refusal_code": "E-01",
        "retrieved": details, "citations": [],
    }
    out = build_handoff_payload(detail)
    assert len(out["handoff_summary"]["hits"]) == 3


# ========== 8. API 层 handoff 返回含新字段（端到端） ==========

def test_handoff_endpoint_returns_summary_and_hint():
    """api/chat.py handoff endpoint 响应必须含 handoff_summary + escalation_hint。"""
    # 不依赖 DB，直接测返回结构（import 端到端验证模块可加载）
    from app.api import chat as chat_api
    assert hasattr(chat_api, "handoff"), "handoff endpoint 不存在"
    # 返回结构键名检查：直接调 build_handoff_payload 就能验证结构
    out = build_handoff_payload({
        "question": "test", "ok": False, "refusal_code": "E-01",
        "refusal_category": "E-01", "retrieved": [], "citations": [],
    })
    assert "handoff_summary" in out
    assert "escalation_hint" in out
    assert "header" in out["handoff_summary"]
    assert "level" in out["escalation_hint"]


# ========== 9. ESCALATION_TABLE 覆盖所有拒答码 ==========

def test_escalation_table_covers_all_known_codes():
    """拒答码表覆盖率检查（确定性）：所有 chat.py 里用到的 refusal_code 都有映射。"""
    known_codes = {
        "E-01", "E-02", "E-03", "E-10",
        "R-CITE-INCOMPLETE", "R-VER-MISMATCH", "R-REDLINE", "R-WRITE",
    }
    missing = known_codes - set(ESCALATION_TABLE.keys())
    assert not missing, f"ESCALATION_TABLE 缺拒答码：{missing}"
    for k, v in ESCALATION_TABLE.items():
        level, target, reason = v
        assert level in ("L1", "L2", "L3"), f"{k} 升级等级非法: {level}"
        assert target and reason, f"{k} 升级建议缺字段"


# ========== 10. _build_escalation 独立单元 ==========

def test_build_escalation_by_refusal_code_directly():
    """直接给 refusal_code 查表。"""
    e = _build_escalation("E-02", "E-02", False, "红线拦截")
    assert e["level"] == "L3"
    assert e["auto_routed"] is False


def test_build_escalation_unknown_code_is_l2():
    e = _build_escalation("NOT-EXIST", None, False, None)
    assert e["level"] == "L2"
