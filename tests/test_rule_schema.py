# -*- coding: utf-8 -*-
"""T-02 RULE-SCHEMA 格式校验测试（TDD 先行）。

四类场景：
  正常：完整引用块（原文+页码+版本）通过；
  异常：引用缺原文/缺页码/缺版本 → 拒绝发布（R-CITE-INCOMPLETE）；
  安全：引用原文不在检索片段内 → 拒绝发布（R-CITE-UNVERIFIED，防编造引用）；
  异常/边界：工单字段格式校验、导出前确认标记校验（未确认禁止导出，FR-B-004）。
"""
from app.rule import schema

RETRIEVED = [
    "显示异常排查：检查信号线缆连接，确认电源开关位置。",
    "清洁保养：使用柔软干布擦拭外壳，禁止用水冲洗。",
]

GOOD_CITATION = {"doc": "A300 用户说明书", "rev": "Rev.C", "page": 42,
                 "excerpt": "显示异常排查：检查信号线缆连接"}


def test_valid_citation_passes():
    """完整引用块（原文+页码+版本+文档名）通过。"""
    r = schema.validate_citations([GOOD_CITATION], RETRIEVED)
    assert r.allowed is True


def test_incomplete_citation_rejected():
    """缺原文/缺页码/缺版本任一 → 拒绝发布（BR-001 无出处不发布）。"""
    for bad in (
        {**GOOD_CITATION, "excerpt": ""},
        {**GOOD_CITATION, "page": None},
        {**GOOD_CITATION, "rev": ""},
    ):
        r = schema.validate_citations([bad], RETRIEVED)
        assert r.allowed is False, f"不完整引用未拦截: {bad}"
        assert r.reason_code == "R-CITE-INCOMPLETE"


def test_unverified_excerpt_rejected():
    """引用原文不在检索片段内 → 拒绝发布（防模型编造引用）。"""
    fake = {**GOOD_CITATION, "excerpt": "建议直接更换整机，质保十年。"}
    r = schema.validate_citations([fake], RETRIEVED)
    assert r.allowed is False
    assert r.reason_code == "R-CITE-UNVERIFIED"


def test_export_requires_confirmation():
    """导出前确认标记校验：未确认（draft）禁止导出，已确认放行。"""
    r = schema.validate_export("draft")
    assert r.allowed is False and r.reason_code == "R-EXPORT-UNCONFIRMED"
    assert schema.validate_export("confirmed").allowed is True


def test_workorder_field_format():
    """工单字段格式校验：日期/序列号格式不符 → 拦截；缺失（None）留给缺失识别不在此拦。"""
    ok = {"发生时间": "2026-12-08 09:30", "序列号": "SN-2026-12345"}
    assert schema.validate_workorder_fields(ok).allowed is True

    bad_date = {"发生时间": "昨天下午"}
    r = schema.validate_workorder_fields(bad_date)
    assert r.allowed is False and r.reason_code == "R-FIELD-FORMAT"

    bad_sn = {"序列号": "序列号是后面那串"}
    r2 = schema.validate_workorder_fields(bad_sn)
    assert r2.allowed is False and r2.reason_code == "R-FIELD-FORMAT"

    missing = {"发生时间": None, "序列号": ""}
    assert schema.validate_workorder_fields(missing).allowed is True  # 缺失不在此拦截
