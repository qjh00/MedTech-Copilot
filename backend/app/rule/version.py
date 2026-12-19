# -*- coding: utf-8 -*-
"""RULE-VERSION 版本策略（T-02）。

职责（FR-A-008 TD-01 保守版、BR-002）：
  1. 仅取生效（active）版本，作废（obsolete）版本剔除并标注"已作废"；
  2. 版本不匹配检测：资料版本与用户声明的设备版本不一致时，
     返回保守指令（仅提示差异+转人工，allow_troubleshooting=False，不输出任何排查内容）。
输入输出均为普通数据结构，不连数据库（保持纯函数）。
"""
from . import RuleResult


def filter_active(records) -> tuple[list, list]:
    """按台账 status 过滤：返回 (生效列表, 作废列表-带已作废标注)。"""
    kept, rejected = [], []
    for r in records:
        if r.get("status") == "active":
            kept.append(r)
        else:
            rejected.append({**r, "obsolete_note": "已作废"})
    return kept, rejected


def _norm_rev(rev) -> str:
    """版本号归一化：Rev.C / rev.c / C / v2.1 / V2.1 -> c / 2.1。"""
    s = str(rev).strip().lower()
    for prefix in ("rev.", "rev", "v"):
        if s.startswith(prefix):
            s = s[len(prefix):]
            break
    return s.strip(" .")


def detect_version_mismatch(doc_revs, device_version) -> RuleResult:
    """版本不匹配检测（TD-01 保守版）。

    - device_version 为 None：用户未声明，无证据不下结论，放行（mismatch=None）；
    - 归一化后任一资料版本与设备版本一致：放行（mismatch=False）；
    - 全部不一致：拦截排查内容，仅允许"提示差异+转人工"（E-03）。
    """
    if device_version is None:
        return RuleResult(True, detail={"mismatch": None})
    target = _norm_rev(device_version)
    if any(_norm_rev(rev) == target for rev in doc_revs):
        return RuleResult(True, detail={"mismatch": False})
    return RuleResult(
        False,
        "R-VER-MISMATCH",
        {
            "mismatch": True,
            "instruction": "notice_diff_and_handoff_only",
            "allow_troubleshooting": False,
            "doc_revs": list(doc_revs),
            "device_version": str(device_version),
        },
    )
