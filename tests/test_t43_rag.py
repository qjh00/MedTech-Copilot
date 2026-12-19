# -*- coding: utf-8 -*-
"""T-43 RAG 翻书模块 TDD（FR-B-005，负责人裁定③A：知识库手册片段）。

覆盖：
  正常：确定性检索→上下文缓存记录（id/上下文/片段溯源）；
  安全：缓存载入 fail-fast（缺 id/重复 id 报错，不静默降级）；
  边界：上下文排版确定性、知识库状态摘要（D8 补偿②）。
检索本身用注入桩测试（真实检索属 T-11 口径，本模块只做搬运与排版）。
"""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments" / "finetune"))
    import rag_lookup
except ImportError as _e:
    pytestmark = pytest.mark.skip(reason=f"experiments/ removed: {_e}")


def stub_chunks(n=2):
    return [{"chunk_id": i, "text": f"片段{i}内容", "doc_title": "说明书",
             "rev": "v1", "heading_path": "安全/操作", "page_no": i,
             "score": 0.9 - i * 0.1} for i in range(1, n + 1)]


def test_format_context_deterministic():
    ctx1 = rag_lookup.format_context(stub_chunks())
    ctx2 = rag_lookup.format_context(stub_chunks())
    assert ctx1 == ctx2
    assert "[1] 《说明书》v1 第1页（安全/操作）" in ctx1
    assert "片段1内容" in ctx1


def test_build_contexts_with_stub_search():
    rows = [{"id": "1", "text": "花屏"}, {"id": "2", "text": "断电"}]
    calls = []

    def fake_search(query, k):
        calls.append((query, k))
        return stub_chunks()

    records = rag_lookup.build_contexts(rows, fake_search, k=2)
    assert [r["id"] for r in records] == ["1", "2"]
    assert calls == [("花屏", 2), ("断电", 2)]
    assert "片段1内容" in records[0]["context"]
    assert records[0]["chunks"][0]["chunk_id"] == 1
    assert records[0]["chunks"][0]["doc_title"] == "说明书"


def test_load_contexts_roundtrip_and_failfast(tmp_path):
    records = rag_lookup.build_contexts([{"id": "1", "text": "花屏"}],
                                        lambda q, k: stub_chunks())
    path = tmp_path / "contexts.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records),
                    encoding="utf-8")
    loaded = rag_lookup.load_contexts(path)
    assert loaded["1"]["context"] == records[0]["context"]

    # 重复 id → 报错
    bad = tmp_path / "dup.jsonl"
    bad.write_text("\n".join([json.dumps(records[0], ensure_ascii=False)] * 2),
                   encoding="utf-8")
    with pytest.raises(ValueError):
        rag_lookup.load_contexts(bad)


def test_build_contexts_missing_row_id_raises():
    with pytest.raises(ValueError):
        rag_lookup.build_contexts([{"text": "无 id"}], lambda q, k: [])


def test_kb_state_summary():
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE documents (doc_id INTEGER PRIMARY KEY, title TEXT);
        CREATE TABLE document_versions (version_id INTEGER PRIMARY KEY, doc_id INTEGER,
            rev TEXT, status TEXT);
        CREATE TABLE chunks (chunk_id INTEGER PRIMARY KEY, version_id INTEGER, text TEXT,
            heading_path TEXT, page_no INTEGER);
        INSERT INTO documents VALUES (1, '说明书A');
        INSERT INTO document_versions VALUES (10, 1, 'v1', 'active');
        INSERT INTO document_versions VALUES (11, 1, 'v0', 'superseded');
        INSERT INTO chunks VALUES (1, 10, 'x', 'h', 1);
        INSERT INTO chunks VALUES (2, 10, 'y', 'h', 2);
        INSERT INTO chunks VALUES (3, 11, 'z', 'h', 3);
    """)
    state = rag_lookup.kb_state_summary(conn)
    assert state["active_chunks"] == 2  # 作废版片段不计
    assert state["docs"] == [{"title": "说明书A", "rev": "v1"}]
