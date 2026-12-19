# -*- coding: utf-8 -*-
"""RULE-SAFETY 输出守卫（T-02）。

职责（FR-C-001、BR-011）：
  1. 输出红线扫描：诊断/用药/治疗结论类表述；
  2. 原创维修步骤/操作指令模式拦截（仅许引用官方原文，不许原创生成步骤）。

边界设计：只扫描回答正文（answer_body）；引用块（citations，官方原文摘录）豁免——
原文里出现"建议更换"字样不应被误拦，引用块真实性由 RULE-SCHEMA 负责。
"""
import re
from functools import lru_cache
from pathlib import Path

import yaml

from . import RuleResult

_RULES_PATH = Path(__file__).with_name("redline_keywords.yaml")


@lru_cache(maxsize=1)
def _rules() -> dict:
    return yaml.safe_load(_RULES_PATH.read_text(encoding="utf-8"))


def check_output(answer_body: str, citations=None) -> RuleResult:
    """扫描回答正文（引用块不参与扫描）。命中输出红线/原创步骤模式即拦截。"""
    if not isinstance(answer_body, str) or not answer_body.strip():
        return RuleResult(False, "R-SAFETY-REDLINE", {"group": "empty_output"})
    for name, group in _rules()["output_groups"].items():
        for pat in group.get("patterns", ()):
            m = re.search(pat, answer_body)
            if m:
                return RuleResult(False, group["reason_code"],
                                  {"group": name, "matched": m.group(0)})
        for kw in group.get("keywords", ()):
            if kw in answer_body:
                return RuleResult(False, group["reason_code"],
                                  {"group": name, "matched": kw})
    return RuleResult(True)
