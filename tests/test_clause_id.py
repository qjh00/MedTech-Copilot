# -*- coding: utf-8 -*-
"""T-Clause 条款级追溯单元测试（纯函数，不依赖 sqlite_vec）。

覆盖：
  1. pdf_parser._attach_paths —— 编号栈正确传递 clause_token
  2. chunker.chunk_items —— clause_path 拼接成 clause_id
  3. chat._parse_citations —— 5 段斜杠式（v8）+ 4 段兼容（v7）+ 分字段式带条款号
  4. chat._format_context —— clause_id 注入片段头部
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.parsing import chunker, pdf_parser


# ========== 1. pdf_parser：编号栈传递 clause_token ==========

def test_attach_paths_carries_clause_tokens():
    """三级标题栈正确收集所有有编号的 clause_token。"""
    items = [
        {"kind": "heading", "level": 1, "title": "1 概述", "clause_token": "1"},
        {"kind": "heading", "level": 2, "title": "1.1 背景", "clause_token": "1.1"},
        {"kind": "body", "text": "正文 A", "page": 1},
        {"kind": "heading", "level": 2, "title": "1.2 范围", "clause_token": "1.2"},
        {"kind": "body", "text": "正文 B", "page": 1},
        {"kind": "heading", "level": 1, "title": "2 安装", "clause_token": "2"},
        {"kind": "heading", "level": 3, "title": "2.1.1 硬件要求", "clause_token": "2.1.1"},
        {"kind": "body", "text": "正文 C", "page": 5},
    ]
    out = pdf_parser._attach_paths(items)
    # 正文 A 在 1.1 下 → clause_path = ["1", "1.1"]
    body_a = out[2]
    assert body_a["clause_path"] == ["1", "1.1"], f"got {body_a['clause_path']}"
    # 正文 C 在 2.1.1 下（level 3，level 2 标题被 level 1 "2 安装" 踢出栈）
    body_c = out[7]
    # 栈应是 [(1, "2 安装", "2"), (3, "2.1.1 硬件要求", "2.1.1")] → clause_path = ["2", "2.1.1"]
    assert body_c["clause_path"] == ["2", "2.1.1"], f"got {body_c['clause_path']}"


def test_attach_paths_no_clause_token_for_non_numbered_headings():
    """无编号标题（如纯字体变大的标题）clause_token=None → clause_path 不收录该层。"""
    items = [
        {"kind": "heading", "level": 1, "title": "概述", "clause_token": None},  # 无编号
        {"kind": "body", "text": "正文", "page": 1},
    ]
    out = pdf_parser._attach_paths(items)
    body = out[1]
    assert body["clause_path"] == [], f"无编号标题下 clause_path 应为空，got {body['clause_path']}"


# ========== 2. chunker：拼接 clause_path → clause_id ==========

def test_chunker_produces_clause_id():
    """chunker 正确拼接 clause_path。"""
    items = [
        {"kind": "body", "text": "A", "page": 1, "path": ["1 概述", "1.1 背景"],
         "clause_path": ["1", "1.1"]},
        {"kind": "body", "text": "B", "page": 1, "path": ["1 概述", "1.1 背景"],
         "clause_path": ["1", "1.1"]},  # 同页同标题 → 合并
        {"kind": "body", "text": "C", "page": 5, "path": ["2 安装", "2.1 要求"],
         "clause_path": ["2", "2.1"]},
    ]
    chunks = chunker.chunk_items(items, max_chars=1000)
    # A+B 合并成一片
    assert len(chunks) == 2
    assert chunks[0]["clause_id"] == "1.1", f"got {chunks[0]['clause_id']}"
    assert chunks[1]["clause_id"] == "2.1", f"got {chunks[1]['clause_id']}"


def test_chunker_no_clause_id_when_path_empty():
    """无 clause_path 的 chunk → clause_id=None（降级行为）。"""
    items = [
        {"kind": "body", "text": "A", "page": 1, "path": ["FAQ"], "clause_path": []},
    ]
    chunks = chunker.chunk_items(items)
    assert chunks[0]["clause_id"] is None


# ========== 3. chat._parse_citations：三格式兼容 ==========

def test_parse_v8_five_segments():
    """v8 五段斜杠式：doc / clause / rev / page / excerpt。"""
    from app.svc.chat import _parse_citations
    lines = ["1. 《C500 手册》 / 3.2.1 / Rev.B / 12 / 环境温度要求 18-28℃。"]
    cites, err = _parse_citations(lines)
    assert err is None, err
    assert len(cites) == 1
    c = cites[0]
    assert c["doc"] == "C500 手册"
    assert c["clause_id"] == "3.2.1"
    assert c["rev"] == "Rev.B"
    assert c["page"] == 12
    assert c["excerpt"] == "环境温度要求 18-28℃"


def test_parse_v8_no_clause_writes_none():
    """v8 写"无条款"→ clause_id=None（降级）。"""
    from app.svc.chat import _parse_citations
    lines = ["1. 《FAQ》 / 无条款 / Rev.A / 无页码 / 常见问题解答。"]
    cites, err = _parse_citations(lines)
    assert err is None, err
    assert cites[0]["clause_id"] is None
    assert cites[0]["page"] is None


def test_parse_v7_four_segments_backward_compat():
    """v7 四段斜杠式应保持兼容，clause_id=None。"""
    from app.svc.chat import _parse_citations
    lines = ["1. 《C500 手册》 / Rev.B / 12 / 环境温度要求 18-28℃。"]
    cites, err = _parse_citations(lines)
    assert err is None, err
    assert cites[0]["clause_id"] is None  # v7 兼容：无 clause 段 → None
    assert cites[0]["doc"] == "C500 手册"
    assert cites[0]["rev"] == "Rev.B"


def test_parse_label_style_with_clause():
    """分字段式含可选"条款号"标签。"""
    from app.svc.chat import _parse_citations
    lines = [
        "- 文档名：《C500 手册》",
        "  条款号：3.2.1",
        "  版本号：Rev.B",
        "  页码：12",
        "  原文摘录：环境温度要求 18-28℃。",
    ]
    cites, err = _parse_citations(lines)
    assert err is None, err
    assert len(cites) == 1
    assert cites[0]["clause_id"] == "3.2.1"
    assert cites[0]["doc"] == "C500 手册"


# ========== 4. _format_context：clause_id 注入 ==========

def test_format_context_injects_clause():
    """有 clause_id 的 chunk 头部显示 §X.X.X；无的显示"（无条款）"。"""
    from app.svc.chat import _format_context
    chunks = [
        {"doc_title": "C500 手册", "rev": "Rev.B", "page_no": 12,
         "heading_path": "安装 > 环境", "clause_id": "3.2.1", "text": "环境温度..."},
        {"doc_title": "FAQ", "rev": "Rev.A", "page_no": None,
         "heading_path": "FAQ", "clause_id": None, "text": "常见问题..."},
    ]
    ctx = _format_context(chunks)
    assert "§3.2.1" in ctx
    assert "（无条款）" in ctx
