# -*- coding: utf-8 -*-
"""数据层（T-01）：SQLite 连接管理与幂等建表。

说明：计划中写作 `backend/app/db.py` + `backend/app/db/schema.sql`，
Python 中模块（db.py）与目录（db/）同名会互相遮蔽，故实现为包
`backend/app/db/`（__init__.py 承载原 db.py 职责），导入路径 `from app import db` 不变。
"""
import sqlite3
from pathlib import Path

import sqlite_vec

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# bge-m3 向量维度（TV-02 实测口径），与 schema.sql 中 chunk_vectors 定义一致
VECTOR_DIM = 1024


def connect(db_path) -> sqlite3.Connection:
    """打开数据库连接并设置连接级 PRAGMA（每次连接都要执行，PRAGMA 不随库持久化）。

    - foreign_keys=ON：外键约束真实生效（SQLite 默认关闭）；
    - 加载 sqlite_vec 扩展：启用 vec0 向量虚拟表。
    """
    if str(db_path) != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row  # 行支持按列名访问（仍兼容按下标访问）
    conn.execute("PRAGMA foreign_keys = ON")
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    return conn


def load_schema_sql() -> str:
    return SCHEMA_PATH.read_text(encoding="utf-8")


def init_db(conn_or_path) -> sqlite3.Connection:
    """执行建表脚本（幂等，可重复执行）。传连接或库路径均可，返回连接。

    建表后自动跑存量迁移（幂等，新库为无操作）：CREATE TABLE IF NOT EXISTS
    不会更新旧表结构，旧库需借迁移获得 T-42 新列（payload_json/final_json/wo_no）
    与新 CHECK（含 discarded）；统一入口防"忘记跑迁移"。
    """
    own = isinstance(conn_or_path, (str, Path))
    conn = connect(conn_or_path) if own else conn_or_path
    conn.executescript(load_schema_sql())
    conn.commit()
    from app.db.migrate import (
        migrate_workorder_drafts,
        migrate_auth_tables,
        migrate_handoff_records,
        migrate_workorder_owner,
    )
    migrate_workorder_drafts(conn)
    migrate_auth_tables(conn)  # iter-v3.2：users/user_sessions + seed admin/admin
    migrate_handoff_records(conn)  # iter-v4：handoff_records 交接单表
    migrate_workorder_owner(conn)  # iter-v4：workorder_drafts.created_by（放在 FK 清理之后）
    return conn
