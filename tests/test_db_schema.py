# -*- coding: utf-8 -*-
"""T-01 数据层测试（TDD 先行）。

覆盖四类场景：
  正常：建表幂等、FTS5 中文命中、向量写读一致；
  异常：约束（非空/唯一/外键/CHECK）生效；
  安全：FTS5 确认启用（不静默降级）；
  边界：重复初始化不报错不重复建表。
"""
import sqlite3
import struct

import pytest

from app import db as appdb

# 05-architecture.md §7 逻辑模型 12 表 + 3 支撑表（chunks_fts/chunk_vectors/tasks）
EXPECTED_TABLES = {
    "users", "documents", "document_versions", "chunks",
    "chat_sessions", "chat_messages", "workorder_drafts", "sim_tickets",
    "eval_sets", "eval_runs", "governance_issues", "run_logs",
    "chunks_fts", "chunk_vectors", "tasks",
}

DIM = 1024  # bge-m3 输出维度（TV-02 实测口径）


def _unit_vec(dim=DIM, seed=7):
    vals = [((seed * (i + 1)) % 97) / 97.0 for i in range(dim)]
    norm = sum(v * v for v in vals) ** 0.5
    return struct.pack("f" * dim, *[v / norm for v in vals])


def _table_names(conn):
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','view')"
    ).fetchall()
    return {r[0] for r in rows}


def test_fts5_available():
    """FTS5 必须编译进 SQLite；不可用则直接失败（禁止静默降级）。"""
    opts = " ".join(r[0] for r in sqlite3.connect(":memory:").execute("PRAGMA compile_options"))
    assert "ENABLE_FTS5" in opts.upper()


def test_schema_idempotent():
    """执行两次建表脚本：表齐全、无报错、无重复表。"""
    conn = appdb.connect(":memory:")
    appdb.init_db(conn)
    first = _table_names(conn)
    appdb.init_db(conn)  # 第二次执行必须幂等
    second = _table_names(conn)
    assert EXPECTED_TABLES <= first
    assert first == second


def test_constraints():
    """非空/唯一/外键/CHECK 约束真实生效。"""
    conn = appdb.connect(":memory:")
    appdb.init_db(conn)

    # 非空：documents 缺 source/license 应失败
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO documents (title) VALUES ('x')")

    # 唯一：username 重复应失败
    from app.svc.auth_svc import hash_password
    _h, _salt = hash_password('testpass')
    def _u_sql(uname, role):
        return ("INSERT INTO users (id, username, password_hash, salt, role, status, must_change_password, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, 'active', 0, datetime('now'), datetime('now'))",
                (uname + '_id', uname, _h, _salt, role))
    conn.execute(*_u_sql('u1', 'admin'))  # iter-v3.2：role CHECK 已变 admin/engineer/viewer
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(*_u_sql('u1', 'engineer'))

    # CHECK：非法角色应失败
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(*_u_sql('u2', 'hacker'))

    # 外键：引用不存在的 version_id 应失败（PRAGMA foreign_keys=ON 生效）
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO chunks (version_id, text) VALUES (999, 'orphan')")


def test_fts5_trigram_chinese():
    """trigram（三字符滑动切分）分词器下中文子串可命中。"""
    conn = appdb.connect(":memory:")
    appdb.init_db(conn)
    conn.execute("INSERT INTO chunks_fts (rowid, text) VALUES (1, ?)",
                 ("开机后显示屏出现花屏故障，排查步骤见下文。",))
    conn.execute("INSERT INTO chunks_fts (rowid, text) VALUES (2, ?)",
                 ("电源模块更换注意事项。",))
    hit = conn.execute(
        "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY rank",
        ("花屏故障",),
    ).fetchall()
    assert [r[0] for r in hit] == [1]  # 行工厂为 sqlite3.Row，按列值比较（语义不变）
    miss = conn.execute(
        "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ?", ("电池保养",)
    ).fetchall()
    assert miss == []


def test_vec0_roundtrip():
    """向量写入 chunk_vectors 后读回一致，且同向量检索命中本行。"""
    conn = appdb.connect(":memory:")
    appdb.init_db(conn)
    vec = _unit_vec()
    conn.execute("INSERT INTO chunk_vectors (rowid, embedding) VALUES (1, ?)", (vec,))

    back = conn.execute("SELECT embedding FROM chunk_vectors WHERE rowid = 1").fetchone()
    assert back is not None
    assert bytes(back[0]) == vec  # 写读一致

    rows = conn.execute(
        "SELECT rowid, distance FROM chunk_vectors WHERE embedding MATCH ? AND k = 1",
        (vec,),
    ).fetchall()
    assert rows and rows[0][0] == 1
    assert rows[0][1] < 1e-4  # 自身距离约等于 0
