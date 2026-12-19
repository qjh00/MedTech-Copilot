# -*- coding: utf-8 -*-
"""T-10 文档接入与版本台账（入库链）TDD 测试。

覆盖四类场景（PDCA-C 先行）：
  正常：PDF/Word 全量入库、TV-01 同源回归（标题 20/20、页码 30/30 不劣化）、台账字段齐全、FTS5 同步；
  异常：损坏文件 / 不支持扩展名 / 空文档 → 任务报错且零脏数据（E-05）；
  安全/合规：来源/许可缺失拒绝登记（NFR-004）；
  边界：发新废旧（BR-002/009）、重复 rev 不覆盖、切分粒度规则。
"""
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from app import db
from app.parsing import chunker, docx_parser, pdf_parser
from app.svc import doc as doc_svc
from app.workers import ingest

DATA = Path(__file__).parent / "data"
PDF_SAMPLE = DATA / "tv01_manual.pdf"
DOCX_SAMPLE = DATA / "tv01_manual.docx"
EXPECTED = json.loads((DATA / "tv01_expected.json").read_text(encoding="utf-8"))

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
    # 文件副本目录指向临时目录，测试产物不落工作区
    monkeypatch.setattr(ingest, "FILE_STORE_DIR", tmp_path / "doc_store")
    c = db.init_db(tmp_path / "test.db")
    yield c
    c.close()


def table_count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ============ 正常场景 ============

class TestIngestNormal:
    def test_pdf_parse_structure(self):
        """TV-01 同源回归（解析层）：标题 20/20、层级与标题路径正确。"""
        items = pdf_parser.parse_pdf(str(PDF_SAMPLE))
        exp_h = [e for e in EXPECTED if e["kind"] == "heading"]
        got_h = {i["title"]: i for i in items if i["kind"] == "heading"}
        assert len(got_h) == 20
        for e in exp_h:
            g = got_h[e["title"]]
            assert g["level"] == e["level"], e["title"]
            assert g["path"] == e["path"], e["title"]
        assert len([i for i in items if i["kind"] == "heading"]) == 20

    def test_pdf_ingest_chunks_pages(self, conn):
        """TV-01 同源回归（入库层）：正文 30/30 页码归属正确、标题路径正确。"""
        tid = ingest.enqueue(conn, str(PDF_SAMPLE), make_meta())
        result = ingest.run_task(conn, tid)
        assert result["status"] == "succeeded", result.get("error")

        rows = conn.execute(
            "SELECT c.text, c.heading_path, c.page_no FROM chunks c"
            " JOIN document_versions v ON c.version_id = v.version_id"
        ).fetchall()
        exp_b = [e for e in EXPECTED if e["kind"] == "body"]
        page_ok = path_ok = 0
        for e in exp_b:
            hit = [r for r in rows if e["text"] in r["text"]]
            assert len(hit) == 1, f"片段归属不唯一: {e['text'][:20]}"
            r = hit[0]
            if r["page_no"] == e["page"]:
                page_ok += 1
            if r["heading_path"].split(" > ") == e["path"]:
                path_ok += 1
        assert page_ok == 30, f"页码归属 {page_ok}/30"
        assert path_ok == 30, f"标题路径 {path_ok}/30"

    def test_docx_ingest(self, conn):
        """Word 入库：标题路径正确、page_no 为空（Word 无固定页码）。"""
        items = docx_parser.parse_docx(str(DOCX_SAMPLE))
        exp_h = [e for e in EXPECTED if e["kind"] == "heading"]
        got_h = {i["title"]: i for i in items if i["kind"] == "heading"}
        assert len(got_h) == 20
        for e in exp_h:
            assert got_h[e["title"]]["path"] == e["path"], e["title"]

        tid = ingest.enqueue(conn, str(DOCX_SAMPLE), make_meta(rev="Rev.A"))
        result = ingest.run_task(conn, tid)
        assert result["status"] == "succeeded", result.get("error")
        rows = conn.execute("SELECT page_no FROM chunks").fetchall()
        assert len(rows) > 0
        assert all(r["page_no"] is None for r in rows)

    def test_docx_table_text_ingested(self, conn, tmp_path):
        """Word 原生表格正文必须入库（TV-01b 暴露的缺陷：表格内容曾被静默丢弃）。"""
        from docx import Document

        d = Document()
        d.add_heading("1 概述", level=1)
        t = d.add_table(rows=1, cols=2)
        t.rows[0].cells[0].text = "规则条目"
        t.rows[0].cells[1].text = "表格内的规则正文必须入库为片段。"
        d.add_paragraph("普通段落正文。")
        f = tmp_path / "table.docx"
        d.save(str(f))

        tid = ingest.enqueue(conn, str(f), make_meta(rev="Rev.T"))
        result = ingest.run_task(conn, tid)
        assert result["status"] == "succeeded", result.get("error")
        row = conn.execute(
            "SELECT text, heading_path FROM chunks WHERE text LIKE '%表格内的规则正文%'"
        ).fetchone()
        assert row is not None, "表格单元格文本未入库"
        assert "1 概述" in row["heading_path"]

    def test_ledger_fields_and_fts(self, conn):
        """台账字段齐全（NFR-004）+ 片段含标题路径/页码 + FTS5 同步中文可命中。"""
        tid = ingest.enqueue(conn, str(PDF_SAMPLE), make_meta())
        assert ingest.run_task(conn, tid)["status"] == "succeeded"

        doc_row = conn.execute("SELECT * FROM documents").fetchone()
        assert doc_row["title"] == META["title"]
        assert doc_row["source"] == META["source"]
        assert doc_row["license"] == META["license"]

        ver = conn.execute("SELECT * FROM document_versions").fetchone()
        assert ver["rev"] == "Rev.A"
        assert ver["status"] == "active"
        assert ver["effective_date"] == "2026-01-01"
        assert ver["change_log"] == "初版"
        expect_sha = hashlib.sha256(PDF_SAMPLE.read_bytes()).hexdigest()
        assert ver["sha256"] == expect_sha
        assert ver["file_path"]

        chunks = conn.execute("SELECT * FROM chunks").fetchall()
        assert len(chunks) > 0
        assert all(c["heading_path"] for c in chunks)

        # FTS5 trigram 中文命中（≥3 字词条，短词问题见 T-01 遗留项）
        hit = conn.execute(
            "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH '信号线缆'"
        ).fetchall()
        assert len(hit) >= 1

        # 登记动作留痕（BR-009）
        audits = conn.execute("SELECT * FROM audit_logs").fetchall()
        assert any(a["action"] == "register_version" for a in audits)


# ============ 异常场景（E-05：报错不入库） ============

class TestIngestErrors:
    def test_corrupt_file_no_dirty_data(self, conn, tmp_path):
        """损坏文件 → 任务 failed + 错误信息，documents/versions/chunks 零脏行。"""
        broken = tmp_path / "broken.pdf"
        broken.write_bytes(b"%PDF-1.4\n" + b"\x00garbage" * 200)
        tid = ingest.enqueue(conn, str(broken), make_meta())
        result = ingest.run_task(conn, tid)
        assert result["status"] == "failed"
        assert result["error"]
        assert table_count(conn, "documents") == 0
        assert table_count(conn, "document_versions") == 0
        assert table_count(conn, "chunks") == 0

    def test_unsupported_extension(self, conn, tmp_path):
        """不支持的扩展名 → 报错不入库。"""
        txt = tmp_path / "notes.txt"
        txt.write_text("随便的文本", encoding="utf-8")
        tid = ingest.enqueue(conn, str(txt), make_meta())
        result = ingest.run_task(conn, tid)
        assert result["status"] == "failed"
        assert table_count(conn, "chunks") == 0

    def test_empty_document(self, conn, tmp_path):
        """空文档（无正文）→ 报错不入库。"""
        from docx import Document

        empty = tmp_path / "empty.docx"
        Document().save(str(empty))
        tid = ingest.enqueue(conn, str(empty), make_meta())
        result = ingest.run_task(conn, tid)
        assert result["status"] == "failed"
        assert table_count(conn, "chunks") == 0


# ============ 安全/合规边界（NFR-004） ============

class TestCompliance:
    def test_missing_source_or_license_rejected(self, conn):
        """来源/许可缺失 → 拒绝登记，零入库。"""
        for bad in (make_meta(source=""), make_meta(license="")):
            tid = ingest.enqueue(conn, str(PDF_SAMPLE), bad)
            result = ingest.run_task(conn, tid)
            assert result["status"] == "failed"
        assert table_count(conn, "documents") == 0
        assert table_count(conn, "document_versions") == 0


# ============ 边界场景（发新废旧 / 版本台账） ============

class TestVersionLedger:
    def test_obsolete_on_new_rev(self, conn):
        """发新废旧（BR-002）：Rev.B 入库后 Rev.A 置作废 + 留痕（BR-009）+ 旧版检索侧不可见。"""
        t1 = ingest.enqueue(conn, str(PDF_SAMPLE), make_meta(rev="Rev.A"))
        assert ingest.run_task(conn, t1)["status"] == "succeeded"
        doc_id = conn.execute("SELECT doc_id FROM documents").fetchone()["doc_id"]

        t2 = ingest.enqueue(conn, str(DOCX_SAMPLE), make_meta(rev="Rev.B", doc_id=doc_id))
        assert ingest.run_task(conn, t2)["status"] == "succeeded"

        versions = conn.execute(
            "SELECT rev, status FROM document_versions ORDER BY version_id"
        ).fetchall()
        assert [(v["rev"], v["status"]) for v in versions] == [
            ("Rev.A", "obsolete"),
            ("Rev.B", "active"),
        ]

        # 作废留痕：谁/何时/动作
        audits = conn.execute("SELECT * FROM audit_logs").fetchall()
        obsoletes = [a for a in audits if a["action"] == "obsolete_version"]
        assert len(obsoletes) == 1
        assert obsoletes[0]["entity_type"] == "document_version"
        assert obsoletes[0]["actor"]
        assert obsoletes[0]["created_at"]

        # 检索侧可见性：仅生效版本的片段可见
        visible = doc_svc.active_chunks(conn)
        visible_ver = {c["version_id"] for c in visible}
        old_id = conn.execute(
            "SELECT version_id FROM document_versions WHERE rev='Rev.A'"
        ).fetchone()["version_id"]
        new_id = conn.execute(
            "SELECT version_id FROM document_versions WHERE rev='Rev.B'"
        ).fetchone()["version_id"]
        assert old_id not in visible_ver
        assert new_id in visible_ver
        assert len(visible) > 0

    def test_duplicate_rev_rejected(self, conn):
        """同 doc_id 重复 rev → 唯一约束报错，不覆盖已有版本。"""
        t1 = ingest.enqueue(conn, str(PDF_SAMPLE), make_meta(rev="Rev.A"))
        assert ingest.run_task(conn, t1)["status"] == "succeeded"
        doc_id = conn.execute("SELECT doc_id FROM documents").fetchone()["doc_id"]

        t2 = ingest.enqueue(conn, str(DOCX_SAMPLE), make_meta(rev="Rev.A", doc_id=doc_id))
        result = ingest.run_task(conn, t2)
        assert result["status"] == "failed"
        assert table_count(conn, "document_versions") == 1
        # 失败任务不得留下作废副作用
        assert table_count(conn, "audit_logs") == 1


# ============ 印刷页码提取（决策 D14：引用以印刷页为准） ============

class TestPrintedPage:
    def test_chunk_items_para_numbering(self):
        """段落序号（D18）：片段首段=文档内正文段落全局序号，合并/切片都连续。"""
        items = [
            {"kind": "body", "path": ["01 章"], "page": None, "text": "段一"},
            {"kind": "body", "path": ["01 章"], "page": None, "text": "段二"},
            {"kind": "body", "path": ["02 章"], "page": None, "text": "段三"},
        ]
        # 不合并（max_chars 极小）：三片 para_no = 1/2/3
        out = chunker.chunk_items(items, max_chars=1)
        assert [c["para_no"] for c in out] == [1, 2, 3]
        # 合并段一+段二：首片 para_no=1（两段），第二片 para_no=3
        out = chunker.chunk_items(items, max_chars=100)
        assert [c["para_no"] for c in out] == [1, 3]
        assert out[0]["text"] == "段一\n段二"

    def test_migrate_para_no_backfill(self, conn):
        """存量迁移（D18）：para_no 回填与 chunker 编号一致，且幂等。"""
        from app.db import migrate
        cur = conn.execute(
            "INSERT INTO documents (title, source, license)"
            " VALUES ('T 文档', '自建', '自有')")
        doc_id = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO document_versions (doc_id, rev, file_path, sha256)"
            " VALUES (?, 'Rev.A', 'x.docx', 'a' * 64)", (doc_id,))
        vid = cur.lastrowid
        for text in ("段一", "段二\n段三", "段四"):
            conn.execute(
                "INSERT INTO chunks (version_id, heading_path, page_no, text)"
                " VALUES (?, '01 章', NULL, ?)", (vid, text))
        conn.commit()
        stats = migrate.migrate_para_no(conn)
        assert stats == {"versions": 1, "chunks": 3}
        got = [r[0] for r in conn.execute(
            "SELECT para_no FROM chunks WHERE version_id = ? ORDER BY chunk_id",
            (vid,)).fetchall()]
        assert got == [1, 2, 4]  # "段二\n段三" 占 2、3 号
        migrate.migrate_para_no(conn)  # 幂等
        got2 = [r[0] for r in conn.execute(
            "SELECT para_no FROM chunks WHERE version_id = ? ORDER BY chunk_id",
            (vid,)).fetchall()]
        assert got2 == [1, 2, 4]

    def test_doc_page_label(self):
        """页脚"文档页 01 / 26"格式 → 提取印刷页 1。"""
        from app.parsing.pdf_parser import find_printed_page
        lines = ["页眉 A300-SM · Rev.A", "正文随便一行", "SYNTHETIC 文档页 01 / 26"]
        assert find_printed_page(lines) == 1

    def test_zh_page_label(self):
        """页脚"第 3 页"格式（TV-01 样式）→ 3。"""
        from app.parsing.pdf_parser import find_printed_page
        assert find_printed_page(["正文", "第 3 页"]) == 3

    def test_roman_or_missing(self):
        """罗马数字页（前言页）或无页脚 → None。"""
        from app.parsing.pdf_parser import find_printed_page
        assert find_printed_page(["正文", "SYNTHETIC 文档页 i"]) is None
        assert find_printed_page(["正文", "结尾行无页码"]) is None

    def test_body_text_not_confused(self):
        """正文里的"第 N 页"字样不当页码（只认页脚最后一行）。"""
        from app.parsing.pdf_parser import find_printed_page
        assert find_printed_page(["请翻到第 5 页查看附录", "结尾行无页码"]) is None


# ============ 切分粒度规则（决策 2：同标题路径同页合并，约 500 字上限） ============

class TestChunker:
    def _body(self, text, path, page):
        return {"kind": "body", "text": text, "path": path, "page": page}

    def test_merge_same_path_same_page(self):
        items = [
            self._body("第一段", ["1 概述"], 1),
            self._body("第二段", ["1 概述"], 1),
            self._body("第三段", ["1 概述"], 2),
        ]
        chunks = chunker.chunk_items(items)
        assert len(chunks) == 2
        assert chunks[0]["text"] == "第一段\n第二段"
        assert chunks[0]["page_no"] == 1
        assert chunks[0]["heading_path"] == "1 概述"
        assert chunks[1]["text"] == "第三段"
        assert chunks[1]["page_no"] == 2

    def test_no_merge_across_heading_path(self):
        items = [
            self._body("甲段", ["1 概述"], 1),
            self._body("乙段", ["2 安装"], 1),
        ]
        chunks = chunker.chunk_items(items)
        assert len(chunks) == 2

    def test_max_chars_cap(self):
        items = [self._body("字" * 300, ["1 概述"], 1),
                 self._body("字" * 300, ["1 概述"], 1)]
        chunks = chunker.chunk_items(items, max_chars=500)
        assert len(chunks) == 2  # 超上限不合并

    def test_single_long_paragraph_kept_whole(self):
        items = [self._body("字" * 800, ["1 概述"], 1)]
        chunks = chunker.chunk_items(items, max_chars=500)
        assert len(chunks) == 1  # 段落为最小单元，不切开
