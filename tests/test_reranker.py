# -*- coding: utf-8 -*-
"""T-32 真重排（cross-encoder 重排，D16 选型"仅 A"）TDD 测试。

覆盖（正常/异常/边界）：
  正常：低 RRF 排名候选被精排提升到 Top-1；重排后溯源字段齐全；
  兼容：scorer=None 时保持 RRF 融合顺序（既有行为零变化）；
  边界：重排窗口限制候选范围（窗口外候选不可被提升）；并列分数按 chunk_id 稳定排序；
  异常：打分器返回长度不符 → ValueError（外部契约，报错不静默）；
  配置：模型 id/最大长度走 env（MEDTECH_RERANK_MODEL 等），加载失败转 RerankError 且含模型 id。
"""
import pytest

from app import db
from app.ai import embed, reranker, retriever

META_TITLE = "模拟说明书（重排测试）"


def insert_corpus(conn, rows):
    """直接写入合成语料（片段+向量+FTS），镜像入库链落库口径。"""
    cur = conn.execute(
        "INSERT INTO documents (title, source, license) VALUES (?, ?, ?)",
        (META_TITLE, "自建模拟数据（BR-006/BR-010）", "项目自建素材，仅用于本项目研发"),
    )
    doc_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO document_versions (doc_id, rev, status, file_path, sha256)"
        " VALUES (?, 'Rev.T', 'active', 'mem://test', ?)",
        (doc_id, "0" * 64),
    )
    version_id = cur.lastrowid
    vecs = embed.embed_texts([t for _, t in rows])
    for (heading, text), vec in zip(rows, vecs):
        cur = conn.execute(
            "INSERT INTO chunks (version_id, heading_path, page_no, text)"
            " VALUES (?, ?, ?, ?)",
            (version_id, heading, None, text),
        )
        chunk_id = cur.lastrowid
        conn.execute(
            "INSERT INTO chunk_vectors (rowid, embedding) VALUES (?, ?)",
            (chunk_id, vec),
        )
        conn.execute(
            "UPDATE chunks SET vector_ref = ? WHERE chunk_id = ?", (chunk_id, chunk_id)
        )
        conn.execute("INSERT INTO chunks_fts (rowid, text) VALUES (?, ?)", (chunk_id, text))
    conn.commit()
    return version_id


ROWS = [
    ("01  概述", "电源故障排查的说明甲。"),
    ("02  接线", "信号线缆连接说明乙。"),
    ("03  维护", "例行维护保养流程丙。"),
    ("04  校准", "校准周期与方法丁。"),
]


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(retriever, "MIN_FTS_QUERY_LEN", 3)
    c = db.init_db(tmp_path / "test.db")
    insert_corpus(c, ROWS)
    yield c
    c.close()


def _rank_order(conn, query, **kw):
    return [r["chunk_id"] for r in retriever.search(conn, query, k=4, **kw)]


class TestRerankIntegration:
    def test_rerank_promotes_low_rank_candidate(self, conn):
        """精排把 RRF 排最后的候选提升进 Top-k，且融合头部锚定不被推翻。"""
        base = _rank_order(conn, "电源故障排查说明甲")
        target = base[-1]  # RRF 自然序最后一名

        def scorer(query, texts):
            # texts=锚定外候选（保序），把最后一条（=target）打最高分
            scores = [0.0] * len(texts)
            scores[-1] = 1.0
            return scores

        out = [r["chunk_id"] for r in retriever.search(
            conn, "电源故障排查说明甲", k=4, scorer=scorer)]
        assert target in out                  # 深排候选被精排救回
        assert out[:2] == base[:2]            # 融合头部锚定（防模板刷屏推翻头部共识）

    def test_anchor_survives_scoring_noise(self, conn):
        """精排全给低分/乱序也不影响锚定席位（噪声防护）。"""
        base = _rank_order(conn, "电源故障排查说明甲")

        def scorer(query, texts):
            return [0.0] * len(texts)         # 全零分 → 并列按 chunk_id，顺序与 RRF 不同

        out = [r["chunk_id"] for r in retriever.search(
            conn, "电源故障排查说明甲", k=4, scorer=scorer)]
        assert out[:2] == base[:2]

    def test_scorer_none_keeps_rrf_order(self, conn):
        """不传 scorer：顺序与 RRF 融合一致（既有行为零变化）。"""
        base = _rank_order(conn, "信号线缆连接说明乙")
        again = _rank_order(conn, "信号线缆连接说明乙", scorer=None)
        assert base == again

    def test_rerank_window_limits_candidates(self, conn, monkeypatch):
        """重排窗口限制候选池：窗口外候选不可被提升。"""
        monkeypatch.setattr(retriever, "DEFAULT_RERANK_CANDIDATES", 2)
        base = _rank_order(conn, "电源故障排查说明甲")  # k=4 → 4 候选自然序
        target = base[3]
        seen = {}

        def scorer(query, texts):
            seen["n"] = len(texts)
            return [1.0] * len(texts)

        out = [r["chunk_id"] for r in retriever.search(
            conn, "电源故障排查说明甲", k=2, scorer=scorer)]
        assert seen["n"] == 0            # 窗口=2 全被锚定占用，精排无候选可补
        assert out == base[:2]
        assert target not in out         # 窗口外候选抬不上来

    def test_tie_break_by_chunk_id(self, conn):
        """精排并列分数按 chunk_id 升序稳定排序（确定性口径）。"""
        base = _rank_order(conn, "例行维护保养流程丙")

        def scorer(query, texts):
            return [0.5] * len(texts)

        out = _rank_order(conn, "例行维护保养流程丙", scorer=scorer)
        assert out[:2] == base[:2]       # 锚定席位
        assert out[2:] == sorted(out[2:])  # 精排席位并列按 chunk_id

    def test_scorer_length_mismatch_raises(self, conn):
        def scorer(query, texts):
            return [0.5] * (len(texts) - 1)

        with pytest.raises(ValueError):
            retriever.search(conn, "电源故障排查说明甲", k=4, scorer=scorer)

    def test_rerank_preserves_details_fields(self, conn):
        def scorer(query, texts):
            return [float(len(t)) for t in texts]

        rows = retriever.search(conn, "电源故障排查说明甲", k=4, scorer=scorer)
        for r in rows:
            assert r["text"] and r["doc_title"] == META_TITLE
            assert r["chunk_id"] and "score" in r


class TestRerankerModule:
    def test_cfg_defaults_and_env_override(self, monkeypatch):
        monkeypatch.delenv("MEDTECH_RERANK_MODEL", raising=False)
        monkeypatch.delenv("MEDTECH_RERANK_MAX_LEN", raising=False)
        cfg = reranker._cfg()
        assert cfg["model"] == reranker.DEFAULT_MODEL
        assert cfg["max_len"] == reranker.DEFAULT_MAX_LEN

        monkeypatch.setenv("MEDTECH_RERANK_MODEL", "BAAI/bge-reranker-v2-m3")
        monkeypatch.setenv("MEDTECH_RERANK_MAX_LEN", "384")
        cfg = reranker._cfg()
        assert cfg["model"] == "BAAI/bge-reranker-v2-m3"
        assert cfg["max_len"] == 384

    def test_cfg_invalid_max_len_raises(self, monkeypatch):
        monkeypatch.setenv("MEDTECH_RERANK_MAX_LEN", "abc")
        with pytest.raises(reranker.RerankError):
            reranker._cfg()

    @pytest.mark.usefixtures("real_rerank")
    def test_load_failure_wrapped_as_rerank_error(self, monkeypatch):
        def boom():
            raise RuntimeError("底层加载炸了")

        monkeypatch.setattr(reranker, "_load", boom)
        with pytest.raises(reranker.RerankError) as exc:
            reranker.score_pairs("问", ["段"])
        assert "重排模型" in str(exc.value)

    @pytest.mark.usefixtures("real_rerank")
    def test_score_pairs_empty_returns_empty(self):
        assert reranker.score_pairs("问", []) == []
