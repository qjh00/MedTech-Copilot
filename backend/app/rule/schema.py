# -*- coding: utf-8 -*-
"""RULE-SCHEMA 格式校验（T-02）。

职责（FR-A-004、FR-B-004、BR-001/005）：
  1. 引用块完整性：文档名+原文摘录+页码+版本缺一不发布（BR-001 无出处不发布）；
  2. 引用存在性：引用摘录必须真实存在于检索片段中（防模型编造引用）；
  3. 导出前确认标记：未人工确认（非 confirmed）的工单草稿禁止导出；
  4. 工单字段格式：日期/序列号基础格式校验（完整字段口径 M2 细化时扩充）。
"""
import re

from . import RuleResult

# 引用块必填字段：文档名 + 原文 + 页码 + 版本（05 §8 引用块结构）
REQUIRED_CITATION_FIELDS = ("doc", "excerpt", "page", "rev")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?$")
_SERIAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_/]{3,}$")
_DATE_KEYS = ("发生时间", "时间", "日期")
_SERIAL_KEYS = ("序列号", "sn", "serial", "udi")


def _norm_text(s: str) -> str:
    """存在性比对归一化：去掉全部空白（PDF 抽取文本常在句中硬换行，
    模型摘录时换行可能丢失/转义——空白差异不承载内容，忽略不削弱防编造）。"""
    return re.sub(r"\s+", "", s or "")


def validate_citations(citations, retrieved_texts, allow_title_loc=False) -> RuleResult:
    """引用块完整性 + 存在性校验；任一不合规即拒绝发布。

    完整性：文档名 + 原文摘录 + 版本 缺一不发布（BR-001 无出处不发布）；
    位置信息：PDF 来源用页码（int ≥ 1）；无页码来源（Word）可用标题定位 loc
    ——仅当 allow_title_loc=True（口径依据：知识库 FAQ 文档元数据"引用粒度：标题及
    子标题；不设置印刷页码"+ T-10 遗留 #4 + D14 页码缺失回退语义）。
    存在性：摘录（忽略空白差异）必须真实存在于检索片段中（防模型编造引用）。
    """
    if not citations:
        return RuleResult(False, "R-CITE-INCOMPLETE", {"reason": "无引用不发布"})
    haystacks = [_norm_text(t) for t in (retrieved_texts or [])]
    for i, c in enumerate(citations):
        for f in ("doc", "excerpt", "rev"):
            v = c.get(f)
            if v is None or v == "":
                return RuleResult(False, "R-CITE-INCOMPLETE",
                                  {"citation_index": i, "missing_field": f})
        page_ok = isinstance(c.get("page"), int) and c["page"] >= 1
        # allow_title_loc=True 时，无页码来源可由后续 citation_binding 依据真实
        # chunk 生成 loc；最终绑定会保证 loc 非空，不会发布无定位引用。
        loc_ok = allow_title_loc and (c.get("page") is None or
                                      bool(str(c.get("loc") or "").strip()))
        if not (page_ok or loc_ok):
            return RuleResult(False, "R-CITE-INCOMPLETE",
                              {"citation_index": i, "missing_field": "page"})
        excerpt = _norm_text(str(c["excerpt"]))
        if not any(excerpt in h for h in haystacks):
            return RuleResult(False, "R-CITE-UNVERIFIED",
                              {"citation_index": i, "excerpt": c["excerpt"]})
    return RuleResult(True)


def validate_export(draft_status: str) -> RuleResult:
    """导出前确认标记校验：仅 confirmed 可导出（FR-B-004 未确认禁止导出）。"""
    if draft_status != "confirmed":
        return RuleResult(False, "R-EXPORT-UNCONFIRMED",
                          {"status": draft_status})
    return RuleResult(True)


def validate_workorder_fields(fields: dict) -> RuleResult:
    """工单字段格式校验：缺失（None/空串）不拦（归缺失识别管），有值必须格式合规。"""
    for key, value in (fields or {}).items():
        if value is None or value == "":
            continue
        if key in _DATE_KEYS and not _DATE_RE.match(str(value)):
            return RuleResult(False, "R-FIELD-FORMAT",
                              {"field": key, "value": str(value), "expect": "YYYY-MM-DD[ HH:MM]"})
        if str(key).lower() in _SERIAL_KEYS and not _SERIAL_RE.match(str(value)):
            return RuleResult(False, "R-FIELD-FORMAT",
                              {"field": key, "value": str(value), "expect": "字母数字及 -_/ 组合"})
    return RuleResult(True)
