# -*- coding: utf-8 -*-
"""存量库迁移脚本（幂等，可重复执行）。

包含多段迁移：
  1. migrate_para_no（D18）：回填 chunks.para_no
  2. migrate_workorder_drafts（T-42）：重建旧版工单草稿表
  3. migrate_auth_tables（iter-v3.2）：新增 users / user_sessions 表 + seed admin/admin

命令行：cd backend && python -m app.db.migrate [db_path]
"""
from pathlib import Path


def migrate_auth_tables(conn) -> dict:
    """iter-v3.2：新增 users + user_sessions 表 + 首条 admin。幂等。"""
    existing_tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()}
    REQUIRED_USER_COLS = {"id", "password_hash", "salt", "status", "must_change_password"}

    def _needs_rebuild(table_name: str, required_cols: set[str]) -> bool:
        if table_name not in existing_tables:
            return False
        actual = {r[1] for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
        return not required_cols.issubset(actual)

    # users —— 旧版本可能有 users 表但结构不兼容（缺 password_hash 等列）→ DROP 重建
    if _needs_rebuild("users", REQUIRED_USER_COLS):
        conn.execute("DROP TABLE IF EXISTS user_sessions")  # 外键依赖
        conn.execute("DROP TABLE IF EXISTS users")
    if "users" not in existing_tables or _needs_rebuild("users", REQUIRED_USER_COLS):
        conn.execute(
            """CREATE TABLE users (
                id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin','engineer','viewer')),
                status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
                must_change_password INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0,1)),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_users_username ON users(username)")
    # user_sessions —— 同样检查完整性
    if _needs_rebuild("user_sessions", {"token_hash", "expires_at"}):
        conn.execute("DROP TABLE IF EXISTS user_sessions")
    if "user_sessions" not in existing_tables or _needs_rebuild("user_sessions", {"token_hash", "expires_at"}):
        conn.execute(
            """CREATE TABLE user_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL UNIQUE CHECK (length(token_hash) = 64),
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                created_at TEXT NOT NULL,
                last_seen_at TEXT
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON user_sessions(user_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_token ON user_sessions(token_hash)")
    conn.commit()
    # seed admin
    from app.svc import user_svc
    seeded = user_svc.bootstrap_first_admin(conn)
    # 清理所有引用旧 users(user_id) 的 FK（已改 users 表结构为 id TEXT）
    _cleanup_users_fk(conn)
    return {"users_seeded": bool(seeded)}


def migrate_handoff_records(conn) -> dict:
    """iter-v4：新增 handoff_records 交接单表（幂等，不存在才建）。"""
    existing = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='handoff_records'"
    ).fetchone()
    if not existing:
        conn.execute(
            """CREATE TABLE handoff_records (
                handoff_id   INTEGER PRIMARY KEY AUTOINCREMENT,
                msg_id       TEXT NOT NULL UNIQUE,
                question     TEXT NOT NULL,
                conclusion   TEXT,
                reason       TEXT,
                extra_note   TEXT,
                status       TEXT NOT NULL DEFAULT 'handed_off'
                             CHECK (status IN ('handed_off','processed')),
                created_by   TEXT,
                created_at   TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at   TEXT,
                processed_by TEXT,
                processed_at TEXT
            )"""
        )
    conn.commit()
    return {"created": not bool(existing)}


def migrate_workorder_owner(conn) -> dict:
    """iter-v4：为 workorder_drafts 追加 created_by 列（幂等）。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(workorder_drafts)").fetchall()}
    if "created_by" not in cols:
        conn.execute("ALTER TABLE workorder_drafts ADD COLUMN created_by TEXT")
        conn.commit()
        return {"added": True}
    return {"added": False}


def _cleanup_users_fk(conn) -> None:
    """iter-v3.2 辅助：去掉所有表中引用旧 users(user_id) 的外键。幂等。

    影响表：workorder_drafts / service_report_drafts / chat_sessions / audit_logs。
    SQLite 不能直接 ALTER TABLE 删 FK → 直接用 CREATE TABLE ... AS SELECT（去掉所有约束）重建。
    """
    targets = {
        "workorder_drafts": {
            "new_sql": """CREATE TABLE IF NOT EXISTS _tmp_wo (
                draft_id INTEGER PRIMARY KEY AUTOINCREMENT, source_text TEXT NOT NULL,
                category_major TEXT, severity TEXT, fields_json TEXT, confidence_json TEXT,
                missing_json TEXT, payload_json TEXT, final_json TEXT, wo_no TEXT,
                status TEXT NOT NULL DEFAULT 'draft'
                  CHECK (status IN ('draft','confirmed','exported','discarded','pushed')),
                confirmed_by INTEGER, confirmed_at TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                push_status TEXT NOT NULL DEFAULT 'not_pushed',
                external_ticket_id TEXT, push_attempts_json TEXT, push_adapter TEXT
            )""",
        },
        "service_report_drafts": {
            "new_sql": """CREATE TABLE IF NOT EXISTS _tmp_srd (
                sr_id INTEGER PRIMARY KEY AUTOINCREMENT, source_text TEXT NOT NULL,
                draft_id INTEGER NOT NULL, wo_no TEXT NOT NULL,
                fields_json TEXT, confidence_json TEXT, missing_json TEXT, final_json TEXT,
                report_no TEXT,
                status TEXT NOT NULL DEFAULT 'draft'
                  CHECK (status IN ('draft','confirmed','exported','discarded','pushed')),
                confirmed_by INTEGER, confirmed_at TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                push_status TEXT NOT NULL DEFAULT 'not_pushed',
                external_ticket_id TEXT, push_attempts_json TEXT, push_adapter TEXT,
                FOREIGN KEY (draft_id) REFERENCES workorder_drafts(draft_id)
            )""",
            "extra_idx": "CREATE UNIQUE INDEX IF NOT EXISTS srd_draft_uniq ON service_report_drafts(draft_id) WHERE status NOT IN ('discarded')",
        },
        "chat_sessions": {
            "new_sql": """CREATE TABLE IF NOT EXISTS _tmp_cs (
                session_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )""",
        },
        "audit_logs": {
            # audit_logs 只有 audit_logs 本身没被其他表引用 → 用 CREATE TABLE AS 去掉 FK
            "new_sql": None,
            "as_select": True,
        },
    }
    for table, cfg in targets.items():
        if not any(x[0] == table for x in
                   conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()):
            continue
        has_old_fk = any(x[2] == 'users' for x in conn.execute(f"PRAGMA foreign_key_list({table})").fetchall())
        if not has_old_fk:
            continue  # 已清理过
        old_cols = [x[1] for x in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        if cfg.get("as_select"):
            conn.execute(f"CREATE TABLE IF NOT EXISTS _tmp AS SELECT * FROM {table}")
        else:
            conn.execute(cfg["new_sql"])
            common = [c for c in old_cols if c in [x.strip() for x in cfg["new_sql"].split("(", 1)[1].split(")", 1)[0].split(",")]] if cfg["new_sql"] else old_cols
            common = [c for c in old_cols if c in cfg["new_sql"]] if cfg["new_sql"] else old_cols
            common = [c for c in old_cols if any(c in part.split()[0] for part in cfg["new_sql"].split("CREATE TABLE")[1].split("(")[1].split(")")[0].split(","))] if cfg["new_sql"] else old_cols
            # 简化：直接用 old_cols（这些表所有列在旧新结构里名字一致）
            common = old_cols
            conn.execute(f"INSERT INTO _tmp SELECT {','.join(common)} FROM {table}")
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE _tmp RENAME TO {table}")
        if cfg.get("extra_idx"):
            conn.execute(cfg["extra_idx"])
    conn.commit()


def migrate_para_no(conn) -> dict:
    """回填 para_no。返回 {"versions": n, "chunks": m}；重复执行结果一致。

    编号规则与 parsing/chunker.py 完全一致：片段按入库顺序（=文档顺序）遍历，
    每片文本按换行拆段累计。片段文本不动 → 无需重嵌入，检索行为不变。
    """
    cols = [r[1] for r in conn.execute("PRAGMA table_info(chunks)").fetchall()]
    if "para_no" not in cols:
        conn.execute("ALTER TABLE chunks ADD COLUMN para_no INTEGER")
    vids = [r[0] for r in
            conn.execute("SELECT DISTINCT version_id FROM chunks").fetchall()]
    n_chunks = 0
    for vid in vids:
        counter = 1  # 版本内正文段落全局序号（1 起，与 chunker 一致）
        rows = conn.execute(
            "SELECT chunk_id, text FROM chunks WHERE version_id = ? ORDER BY chunk_id",
            (vid,)).fetchall()
        for chunk_id, text in rows:
            conn.execute("UPDATE chunks SET para_no = ? WHERE chunk_id = ?",
                         (counter, chunk_id))
            counter += len(text.split("\n"))
            n_chunks += 1
    conn.commit()
    return {"versions": len(vids), "chunks": n_chunks}


def migrate_clause_id(conn) -> dict:
    """为 chunks 表追加 clause_id 列（T-Clause-1，条款级追溯）。

    仅 ADD COLUMN，不回填存量数据（clause_id 需从解析阶段重新生成）；
    backfill 由独立脚本负责（可选，见 T-Clause-11）。历史数据 clause_id=NULL，
    引用展示降级为现有页码级行为。
    """
    cols = [r[1] for r in conn.execute("PRAGMA table_info(chunks)").fetchall()]
    if "clause_id" not in cols:
        conn.execute("ALTER TABLE chunks ADD COLUMN clause_id TEXT")
        conn.commit()
        return {"added": True}
    return {"added": False}


def migrate_workorder_drafts(conn) -> dict:
    """旧版 workorder_drafts → 新版（T-42）。返回 {"migrated": bool, "rows": n}。

    检测口径：表内无 payload_json 列即视为旧版，重建；已是新版直接返回（幂等）。
    """
    cols = [r[1] for r in conn.execute("PRAGMA table_info(workorder_drafts)").fetchall()]
    if "payload_json" in cols:
        return {"migrated": False,
                "rows": conn.execute(
                    "SELECT COUNT(*) FROM workorder_drafts").fetchone()[0]}

    n_before = conn.execute("SELECT COUNT(*) FROM workorder_drafts").fetchone()[0]
    conn.executescript("""
        CREATE TABLE workorder_drafts_new (
          draft_id        INTEGER PRIMARY KEY AUTOINCREMENT,
          source_text     TEXT NOT NULL,
          category_major  TEXT,
          severity        TEXT,
          fields_json     TEXT,
          confidence_json TEXT,
          missing_json    TEXT,
          payload_json    TEXT,
          final_json      TEXT,
          wo_no           TEXT,
          status          TEXT NOT NULL DEFAULT 'draft'
                          CHECK (status IN ('draft','confirmed','exported','discarded')),
          confirmed_by    INTEGER,
          confirmed_at    TEXT,
          created_at      TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT INTO workorder_drafts_new
          (draft_id, source_text, category_major, severity, fields_json,
           confidence_json, missing_json, status, confirmed_by, confirmed_at, created_at)
        SELECT draft_id, source_text, category_major, severity, fields_json,
               confidence_json, missing_json, status, confirmed_by, confirmed_at, created_at
        FROM workorder_drafts;
        DROP TABLE workorder_drafts;
        ALTER TABLE workorder_drafts_new RENAME TO workorder_drafts;
    """)
    conn.commit()
    n_after = conn.execute("SELECT COUNT(*) FROM workorder_drafts").fetchone()[0]
    if n_after != n_before:
        raise RuntimeError(f"workorder_drafts 迁移条数不一致：{n_before} -> {n_after}")
    return {"migrated": True, "rows": n_after}


def migrate_push_cols(conn) -> dict:
    """T-Push-1：为 workorder_drafts 加外部推送 4 列 + 扩 status CHECK 到 'pushed'。

    4 列：push_status / external_ticket_id / push_attempts_json / push_adapter
    status CHECK 新增 'pushed' 终态：exported→pushed（外部系统推送成功后）

    SQLite 限制：
    - 不能直接 ALTER TABLE 修改 CHECK 约束 → 需"建新表→拷数据→换名"
    - 但先 ADD COLUMN 能加新列（不需要重建），只是 CHECK 还不接受 pushed 值
      → 所以重建表同时完成：加新列 + 扩 CHECK
    幂等检测：查 push_status 列是否存在 + status CHECK 是否已含 'pushed'
    """
    cols = [r[1] for r in conn.execute("PRAGMA table_info(workorder_drafts)").fetchall()]
    # 已经有 push_status 列 → 视为迁移完成（含 CHECK 已扩）
    if "push_status" in cols:
        return {"migrated": False, "rows": conn.execute(
            "SELECT COUNT(*) FROM workorder_drafts").fetchone()[0]}

    n_before = conn.execute("SELECT COUNT(*) FROM workorder_drafts").fetchone()[0]
    conn.executescript("""
        CREATE TABLE workorder_drafts_new (
          draft_id         INTEGER PRIMARY KEY AUTOINCREMENT,
          source_text      TEXT NOT NULL,
          category_major   TEXT,
          severity         TEXT,
          fields_json      TEXT,
          confidence_json  TEXT,
          missing_json     TEXT,
          payload_json     TEXT,
          final_json       TEXT,
          wo_no            TEXT,
          status           TEXT NOT NULL DEFAULT 'draft'
                           CHECK (status IN ('draft','confirmed','exported','discarded','pushed')),
          confirmed_by     INTEGER,
          confirmed_at     TEXT,
          created_at       TEXT NOT NULL DEFAULT (datetime('now')),
          -- T-Push-1 外部推送追踪字段
          push_status      TEXT NOT NULL DEFAULT 'not_pushed',
          external_ticket_id TEXT,
          push_attempts_json TEXT,
          push_adapter     TEXT
        );
        INSERT INTO workorder_drafts_new
          (draft_id, source_text, category_major, severity, fields_json,
           confidence_json, missing_json, payload_json, final_json, wo_no,
           status, confirmed_by, confirmed_at, created_at)
        SELECT draft_id, source_text, category_major, severity, fields_json,
               confidence_json, missing_json, payload_json, final_json, wo_no,
               status, confirmed_by, confirmed_at, created_at
        FROM workorder_drafts;
        DROP TABLE workorder_drafts;
        ALTER TABLE workorder_drafts_new RENAME TO workorder_drafts;
    """)
    conn.commit()
    n_after = conn.execute("SELECT COUNT(*) FROM workorder_drafts").fetchone()[0]
    if n_after != n_before:
        raise RuntimeError(f"workorder_drafts push 迁移条数不一致：{n_before} -> {n_after}")
    return {"migrated": True, "rows": n_after}


def main(argv=None):
    import sys
    from app.config import load_settings
    from app import db
    args = sys.argv[1:] if argv is None else argv
    db_path = Path(args[0]) if args else load_settings().db_path
    conn = db.connect(db_path)
    try:
        # 先执行幂等建表脚本：新库可直接建表，旧库已有表不会被覆盖
        conn.executescript(db.load_schema_sql())
        conn.commit()
        stats = migrate_para_no(conn)
        clause_stats = migrate_clause_id(conn)
        wo_stats = migrate_workorder_drafts(conn)
        auth_stats = migrate_auth_tables(conn)
        push_stats = migrate_push_cols(conn)
        handoff_stats = migrate_handoff_records(conn)
        owner_stats = migrate_workorder_owner(conn)
    finally:
        conn.close()
    print(f"[migrate_para_no] {db_path}: {stats}")
    print(f"[migrate_clause_id] {db_path}: {clause_stats}")
    print(f"[migrate_workorder_drafts] {db_path}: {wo_stats}")
    print(f"[migrate_auth_tables] {db_path}: {auth_stats}")
    print(f"[migrate_push_cols] {db_path}: {push_stats}")
    print(f"[migrate_handoff_records] {db_path}: {handoff_stats}")
    print(f"[migrate_workorder_owner] {db_path}: {owner_stats}")
    return stats


if __name__ == "__main__":
    main()
