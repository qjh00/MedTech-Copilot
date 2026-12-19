# -*- coding: utf-8 -*-
"""T-02 RULE-VERSION 版本策略测试（TDD 先行）。

四类场景：
  正常：仅取生效（active）版本、作废（obsolete）版本剔除并标注；
  异常：版本不匹配 → 保守指令（仅提示差异+转人工，不输出排查内容，TD-01 保守版）；
  边界：用户未声明设备版本时不触发不匹配判定；
  边界：大小写/前缀写法不同的同版本号视为匹配（Rev.C ≈ C ≈ rev.c）。
"""
from app.rule import version

RECORDS = [
    {"version_id": 1, "doc_id": 1, "rev": "Rev.C", "status": "active"},
    {"version_id": 2, "doc_id": 1, "rev": "Rev.B", "status": "obsolete"},
    {"version_id": 3, "doc_id": 2, "rev": "V2.1", "status": "active"},
]


def test_filter_active_only():
    """仅取生效版本；作废版本剔除且带已作废标注。"""
    kept, rejected = version.filter_active(RECORDS)
    assert [r["version_id"] for r in kept] == [1, 3]
    assert [r["version_id"] for r in rejected] == [2]
    assert rejected[0]["obsolete_note"] == "已作废"


def test_version_mismatch_conservative():
    """版本不匹配 → 保守指令：仅提示差异+转人工，不得输出排查内容。"""
    r = version.detect_version_mismatch(["Rev.C", "V2.1"], "V3.0")
    assert r.allowed is False
    assert r.reason_code == "R-VER-MISMATCH"
    assert r.detail["instruction"] == "notice_diff_and_handoff_only"
    assert r.detail["allow_troubleshooting"] is False


def test_version_match_passes():
    """版本匹配（含写法差异归一化）→ 放行。"""
    assert version.detect_version_mismatch(["Rev.C"], "C").allowed is True
    assert version.detect_version_mismatch(["Rev.C"], "rev.c").allowed is True
    assert version.detect_version_mismatch(["V2.1"], "V2.1").allowed is True


def test_no_device_version_no_judgment():
    """用户未声明设备版本 → 不做不匹配判定（无证据不下结论）。"""
    r = version.detect_version_mismatch(["Rev.C"], None)
    assert r.allowed is True
    assert r.detail.get("mismatch") is None
