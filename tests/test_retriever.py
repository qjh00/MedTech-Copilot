# -*- coding: utf-8 -*-
"""T-11 向量化与混合检索 TDD 测试（FR-A-003 / NFR-001，含 T-01 遗留 #1/#2 闭合）。

覆盖四类场景（PDCA-C 先行）：
  正常：混合检索命中、TV-02 同源 18 问黄金回归 Top-5 命中率 100%（真实 bge-m3）、
        发新废旧后查询只回生效版；
  异常：模型配置错报错清晰、空查询空结果、非法 mode 拒绝；
  安全/边界：短查询（<3 字）LIKE 回退（T-01 遗留 #1）、FTS5/LIKE 查询语法注入防护、
        查询结果确定性、向量维度错误拒写零脏数据、chunk_vectors 行号同步（T-01 遗留 #2）；
  性能：检索段（FTS+向量+融合，不含模型编码）×20 次 P95 < 200ms（TV-03 口径）。

默认测试用确定性假向量（快、可复现）；需要真实模型的测试请求 real_embed 夹具。
"""
import math
import random
import struct
import sys
from pathlib import Path

import pytest

from app import db
from app.ai import embed, retriever
from app.workers import ingest

ROOT = Path(__file__).resolve().parents[1]
PDF_SAMPLE = ROOT / "tests" / "data" / "tv01_manual.pdf"

# TV-02 同源语料（30 片段 + 18 黄金问题），单一事实来源：experiments/tv02_embed_compare.py
try:
    sys.path.insert(0, str(ROOT / "experiments"))
    from tv02_embed_compare import CHUNKS as TV02_CHUNKS  # noqa: E402
    from tv02_embed_compare import QUESTIONS as TV02_QUESTIONS  # noqa: E402
except ImportError as _e:
    pytestmark = pytest.mark.skip(reason=f"experiments/ removed: {_e}")

META = {
    "title": "A300 用户说明书（模拟）",
    "model_code": "A300",
    "doc_type": "user_manual",
    "source": "自建模拟数据（BR-006/BR-010）",
    "license": "项目自建素材，仅用于本项目研发",
    "rev": "Rev.A",
    "effective_date": "2026-01-01",
    "change_log": "初版",
}


def make_meta(**over):
    m = dict(META)
    m.update(over)
    return m


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "FILE_STORE_DIR", tmp_path / "doc_store")
    c = db.init_db(tmp_path / "test.db")
    yield c
    c.close()


def insert_corpus(conn, rows, title="模拟说明书（检索测试）", rev="Rev.T", status="active"):
    """直接写入合成语料（片段 + 向量 + FTS + 行号同步），镜像入库链的落库口径。"""
    cur = conn.execute(
        "INSERT INTO documents (title, source, license) VALUES (?, ?, ?)",
        (title, "自建模拟数据（BR-006/BR-010）", "项目自建素材，仅用于本项目研发"),
    )
    doc_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO document_versions (doc_id, rev, status, file_path, sha256)"
        " VALUES (?, ?, ?, 'mem://test', ?)",
        (doc_id, rev, status, "0" * 64),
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


# ============ 关键词路：短查询回退（T-01 遗留 #1） ============

class TestKeywordFallback:
    def test_short_query_uses_like_fallback(self, conn):
        """2 字查询（trigram 索引最少 3 字）→ LIKE 回退且命中。"""
        insert_corpus(conn, [("4.1", "花屏或黑屏时，先检查信号线缆是否松动。")])
        ranks, method = retriever._keyword_rank(conn, "花屏", 10)
        assert method == "like"
        assert ranks, "短查询 LIKE 回退未命中"

    def test_long_query_uses_fts5(self, conn):
        """≥3 字查询走 FTS5 trigram 匹配且命中。"""
        insert_corpus(conn, [("4.1", "花屏或黑屏时，先检查信号线缆是否松动。")])
        ranks, method = retriever._keyword_rank(conn, "信号线缆", 10)
        assert method == "fts5"
        assert ranks, "FTS5 查询未命中"

    def test_short_query_end_to_end(self, conn):
        """端到端：2 字查询经混合检索仍可命中目标片段。"""
        insert_corpus(conn, [("4.1", "花屏或黑屏时，先检查信号线缆是否松动。")])
        out = retriever.search(conn, "花屏", k=3)
        assert out and "花屏" in out[0]["text"]


# ============ 安全边界：查询语法注入防护 ============

class TestQuerySafety:
    def test_fts5_quote_injection_safe(self, conn):
        """FTS5 查询词短语化：引号/语法字符按字面量处理，不报错不注入。"""
        insert_corpus(conn, [("4.1", "正常片段正文内容示例。")])
        out = retriever.search(conn, '信号" OR "1', k=3)
        assert isinstance(out, list)

    def test_like_wildcard_injection_safe(self, conn):
        """LIKE 通配符转义：% 只按字面量匹配（不放大到全表），含字面 % 的文本仍可命中。"""
        insert_corpus(conn, [
            ("4.1", "正常片段正文内容示例。"),
            ("4.2", "升级进度 100% 完成后重启。"),
        ])
        id_plain = conn.execute(
            "SELECT chunk_id FROM chunks WHERE text = '正常片段正文内容示例。'"
        ).fetchone()["chunk_id"]
        id_pct = conn.execute(
            "SELECT chunk_id FROM chunks WHERE text = '升级进度 100% 完成后重启。'"
        ).fetchone()["chunk_id"]
        ranks, method = retriever._keyword_rank(conn, "%", 10)
        assert method == "like"
        assert set(ranks) == {id_pct}, f"通配符未正确转义：{ranks}"
        assert id_plain not in ranks
        ranks, _ = retriever._keyword_rank(conn, "0%", 10)  # 2 字 → LIKE 回退
        assert ranks, "字面 % 被过度转义，含 % 文本未命中"


# ============ 版本可见性（BR-002/E-04）：只回生效版 ============

class TestVersionVisibility:
    def test_search_returns_only_active_version(self, conn):
        """发新废旧：Rev.B 入库后 Rev.A 作废，三种模式查询都只回 Rev.B。"""
        tid = ingest.enqueue(conn, str(PDF_SAMPLE), make_meta(rev="Rev.A"))
        assert ingest.run_task(conn, tid)["status"] == "succeeded"
        doc_id = conn.execute("SELECT doc_id FROM documents").fetchone()["doc_id"]

        tid = ingest.enqueue(
            conn, str(PDF_SAMPLE), make_meta(doc_id=doc_id, rev="Rev.B", change_log="换版")
        )
        assert ingest.run_task(conn, tid)["status"] == "succeeded"
        assert conn.execute(
            "SELECT status FROM document_versions WHERE rev = 'Rev.A'"
        ).fetchone()["status"] == "obsolete"

        for mode in ("hybrid", "vector", "keyword"):
            out = retriever.search(conn, "信号线缆", k=10, mode=mode)
            assert out, f"mode={mode} 无结果"
            assert all(r["rev"] == "Rev.B" and r["status"] == "active" for r in out), mode

    def test_obsolete_chunks_do_not_crowd_out(self, conn):
        """KNN 超额取回后过滤：作废版片段不占位、不出现（同向量同文本对照）。"""
        text = "电源故障排查：检查电源线与接地。"
        insert_corpus(conn, [("4.2", text)], rev="Rev.O", status="obsolete")
        insert_corpus(conn, [("4.2", text)], rev="Rev.N", status="active")
        out = retriever.search(conn, "电源故障排查", k=5)
        assert out
        assert all(r["rev"] == "Rev.N" for r in out)


# ============ 异常：模型配置错报错清晰、维度错拒写 ============

class TestEmbedErrors:
    def test_wrong_dim_vector_rejected_no_dirty_data(self, conn, monkeypatch):
        """向量维度 ≠ 1024 → 拒写（T-11 口径），任务报错且零脏数据。"""
        monkeypatch.setattr(
            embed, "embed_texts",
            lambda texts, is_query=False: [struct.pack("f", 0.5)] * len(texts),
        )
        tid = ingest.enqueue(conn, str(PDF_SAMPLE), make_meta())
        result = ingest.run_task(conn, tid)
        assert result["status"] == "failed"
        assert "维度" in result["error"]
        for t in ("documents", "document_versions", "chunks"):
            n = conn.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"]
            assert n == 0, f"{t} 有脏数据"
        n = conn.execute("SELECT COUNT(*) AS n FROM chunk_vectors").fetchone()["n"]
        assert n == 0

    def test_model_load_error_is_clear(self, real_embed, monkeypatch):
        """模型配置错（模型 id 不存在）→ 报错指明模型 id 与排查方向。"""
        monkeypatch.setenv("HF_HUB_OFFLINE", "1")
        monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
        monkeypatch.setenv("MEDTECH_EMBED_MODEL", "not-a-real-org/not-a-real-model")
        with pytest.raises(embed.EmbedError) as ei:
            embed.embed_texts(["load-error-probe-t11"])
        msg = str(ei.value)
        assert "MEDTECH_EMBED_MODEL" in msg
        assert "not-a-real-org" in msg

    def test_encode_dim_mismatch_is_clear(self, real_embed, monkeypatch):
        """模型输出维度与配置不符 → EmbedError 指明两侧维度（不静默写错表）。"""
        monkeypatch.setattr(embed, "_encode", lambda texts: [[0.0, 1.0]] * len(texts))
        with pytest.raises(embed.EmbedError) as ei:
            embed.embed_texts(["dim-mismatch-probe-t11"])
        msg = str(ei.value)
        assert "2" in msg and "1024" in msg


# ============ 边界：空查询/确定性/参数校验/行号同步 ============

class TestRobustness:
    def test_empty_query_returns_empty(self, conn):
        insert_corpus(conn, [("1", "任意正文内容。")])
        assert retriever.search(conn, "", k=5) == []
        assert retriever.search(conn, "   ", k=5) == []

    def test_repeat_query_deterministic(self, conn):
        insert_corpus(conn, [
            ("1", "显示异常排查说明。"),
            ("2", "电源故障排查说明。"),
            ("3", "软件升级操作说明。"),
        ])
        a = retriever.search(conn, "排查说明", k=5)
        b = retriever.search(conn, "排查说明", k=5)
        assert a and a == b

    def test_invalid_mode_rejected(self, conn):
        with pytest.raises(ValueError):
            retriever.search(conn, "测试", mode="magic")

    def test_result_fields(self, conn):
        """返回溯源与两路排名：片段/标题路径/印刷页/文档/rev/状态/两路分/融合分。"""
        insert_corpus(conn, [("4.1", "花屏或黑屏时，先检查信号线缆是否松动。")])
        out = retriever.search(conn, "信号线缆", k=3)
        r = out[0]
        for f in ("chunk_id", "text", "heading_path", "page_no", "doc_title",
                  "rev", "status", "vector_rank", "keyword_rank", "score"):
            assert f in r, f
        assert r["status"] == "active"
        assert r["keyword_rank"] == 1

    def test_vector_ref_rowid_sync(self, conn):
        """T-01 遗留 #2 闭合：chunk_vectors.rowid == chunks.chunk_id，vector_ref 已回填。"""
        tid = ingest.enqueue(conn, str(PDF_SAMPLE), make_meta())
        assert ingest.run_task(conn, tid)["status"] == "succeeded"
        chunk_ids = {r["chunk_id"] for r in conn.execute("SELECT chunk_id FROM chunks")}
        vec_ids = {r["rowid"] for r in conn.execute("SELECT rowid FROM chunk_vectors")}
        assert chunk_ids and chunk_ids == vec_ids
        for r in conn.execute("SELECT chunk_id, vector_ref FROM chunks"):
            assert r["vector_ref"] == r["chunk_id"]


# ============ 性能：检索段 P95 < 200ms（TV-03 口径，1000 片段） ============

class TestPerf:
    def test_retrieval_segment_p95(self, conn, monkeypatch):
        rows = [(str(i), f"模拟片段{i}：显示异常相关说明，含排查步骤与注意事项。")
                for i in range(1000)]
        insert_corpus(conn, rows)
        queries = [f"显示异常排查 {i}" for i in range(20)]
        pre = {q: embed.embed_texts([q])[0] for q in queries}
        monkeypatch.setattr(
            embed, "embed_texts",
            lambda texts, is_query=False: [pre[t] for t in texts],
        )
        lats = []
        import time
        for q in queries:
            t0 = time.perf_counter()
            out = retriever.search(conn, q, k=5)
            lats.append((time.perf_counter() - t0) * 1000)
            assert out
        lats.sort()
        p95 = lats[max(0, int(round(0.95 * len(lats))) - 1)]
        assert p95 < 200, f"检索段 P95 = {p95:.1f}ms（阈值 200ms）"


# ============ 黄金回归：TV-02 同源 18 问（真实 bge-m3） ============

@pytest.fixture(scope="class")
def golden_conn(real_embed, tmp_path_factory):
    conn = db.init_db(tmp_path_factory.mktemp("golden") / "golden.db")
    insert_corpus(conn, TV02_CHUNKS, title="TV-02 同源模拟说明书语料", rev="Rev.G")
    yield conn
    conn.close()


class TestGoldenRegression:
    """章节口径：Top-5 中任一片段所属章节 = 标准答案章节即命中（预注册验收标准 ①）。"""

    def test_top5_hit_rate_100(self, golden_conn):
        misses = []
        for qd in TV02_QUESTIONS:
            out = retriever.search(golden_conn, qd["q"], k=5)
            secs = [r["heading_path"] for r in out]
            if qd["expect"] not in secs:
                misses.append({"q": qd["q"], "expect": qd["expect"], "top5": secs})
        assert not misses, f"Top-5 未命中 {len(misses)}/18: {misses}"

    def test_hybrid_not_worse_than_single(self, golden_conn):
        """混合 ≥ 各单路（预注册验收标准 ②）。"""
        def hit_rate(mode):
            hit = 0
            for qd in TV02_QUESTIONS:
                secs = [r["heading_path"]
                        for r in retriever.search(golden_conn, qd["q"], k=5, mode=mode)]
                hit += int(qd["expect"] in secs)
            return hit / len(TV02_QUESTIONS)

        hv, hk, hh = hit_rate("vector"), hit_rate("keyword"), hit_rate("hybrid")
        assert hh >= hv, f"混合 {hh} < 向量 {hv}"
        assert hh >= hk, f"混合 {hh} < 关键词 {hk}"
