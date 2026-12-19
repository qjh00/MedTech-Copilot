# -*- coding: utf-8 -*-
"""iter-v4 T7：检索阶段拆分计时（embed_ms / vec_ms / fts_ms / rerank_ms）。

timings 参数缺省为 None → 既有行为不变；传入 dict 时写入各阶段毫秒数；
scorer=None 时 rerank_ms=0.0。
"""
import pytest

from app import db
from app.ai import embed, retriever


@pytest.fixture()
def conn(tmp_path):
    c = db.init_db(tmp_path / "timings.db")
    yield c
    c.close()


def _insert_corpus(conn):
    cur = conn.execute(
        "INSERT INTO documents (title, source, license) VALUES (?, ?, ?)",
        ("A300 模拟说明书", "自建模拟数据", "项目自建素材"),
    )
    doc_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO document_versions (doc_id, rev, status, file_path, sha256)"
        " VALUES (?, 'Rev.A', 'active', 'mem://test', ?)",
        (doc_id, "0" * 64),
    )
    version_id = cur.lastrowid
    texts = ["花屏或黑屏时，先检查信号线缆是否松动。", "电源指示灯不亮时检查供电。"]
    vecs = embed.embed_texts(texts)
    for text, vec in zip(texts, vecs):
        cur = conn.execute(
            "INSERT INTO chunks (version_id, heading_path, page_no, text)"
            " VALUES (?, '4 故障排查', 42, ?)",
            (version_id, text),
        )
        cid = cur.lastrowid
        conn.execute("INSERT INTO chunk_vectors (rowid, embedding) VALUES (?, ?)", (cid, vec))
        conn.execute("INSERT INTO chunks_fts (rowid, text) VALUES (?, ?)", (cid, text))
    conn.commit()


def test_search_writes_stage_timings_without_scorer(conn):
    _insert_corpus(conn)
    timings = {}
    out = retriever.search(conn, "信号线缆", k=3, scorer=None, timings=timings)
    assert out, "检索应命中"
    for key in ("embed_ms", "vec_ms", "fts_ms", "rerank_ms"):
        assert key in timings, key
        assert timings[key] >= 0
    assert timings["rerank_ms"] == 0.0


def test_search_writes_rerank_timing_with_scorer(conn):
    _insert_corpus(conn)
    calls = []

    def scorer(query, texts):
        calls.append(texts)
        return [float(len(texts) - i) for i in range(len(texts))]

    timings = {}
    out = retriever.search(conn, "信号线缆", k=3, scorer=scorer, rerank_candidates=5,
                           timings=timings)
    assert out and calls
    for key in ("embed_ms", "vec_ms", "fts_ms", "rerank_ms"):
        assert key in timings, key
        assert timings[key] >= 0


def test_search_timings_none_keeps_existing_behavior(conn):
    _insert_corpus(conn)
    a = retriever.search(conn, "信号线缆", k=3)
    b = retriever.search(conn, "信号线缆", k=3, timings=None)
    assert [x["chunk_id"] for x in a] == [x["chunk_id"] for x in b]


def test_keyword_only_timings(conn):
    _insert_corpus(conn)
    timings = {}
    out = retriever.search(conn, "信号线缆", k=3, mode="keyword", timings=timings)
    assert out
    assert "fts_ms" in timings
    assert "embed_ms" not in timings and "vec_ms" not in timings


def test_vector_only_timings(conn):
    _insert_corpus(conn)
    timings = {}
    out = retriever.search(conn, "信号线缆", k=3, mode="vector", timings=timings)
    assert out
    assert "embed_ms" in timings and "vec_ms" in timings
    assert "fts_ms" not in timings
