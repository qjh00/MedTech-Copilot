-- T-01 数据层建表脚本（幂等：全部 IF NOT EXISTS，可重复执行）
-- 依据 05-architecture.md §7 逻辑模型 12 表 + 3 支撑表（chunks_fts / chunk_vectors / tasks）
-- 所有语句 SQLite 兼容；PRAGMA foreign_keys 由连接层每次开启（见 backend/app/db/__init__.py）

-- ============ 核心业务表（§7 逻辑模型） ============

CREATE TABLE IF NOT EXISTS users (
  user_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  username    TEXT NOT NULL UNIQUE,
  role        TEXT NOT NULL CHECK (role IN ('admin','agent','support','qa')),
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS documents (
  doc_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  title       TEXT NOT NULL,
  model_code  TEXT,
  doc_type    TEXT,
  source      TEXT NOT NULL,          -- 来源（NFR-004 合规）
  license     TEXT NOT NULL,          -- 许可（NFR-004 合规）
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS document_versions (
  version_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  doc_id         INTEGER NOT NULL,
  rev            TEXT NOT NULL,
  effective_date TEXT,
  change_log     TEXT,
  status         TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','obsolete')),
  file_path      TEXT NOT NULL,
  sha256         TEXT NOT NULL,
  created_at     TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (doc_id, rev),               -- 同一文档同一版本号不可重复
  FOREIGN KEY (doc_id) REFERENCES documents(doc_id)
);

CREATE TABLE IF NOT EXISTS chunks (
  chunk_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  version_id   INTEGER NOT NULL,
  heading_path TEXT,                  -- 标题层级路径（FR-A-001）
  page_no      INTEGER,               -- 页码（FR-A-004 溯源）
  para_no      INTEGER,               -- 段落序号：片段首段在文档版次内正文段落全局顺序号（D18 段落级引用）
  clause_id    TEXT,                  -- 条款号：标题栈中各级编号拼接，如 "3.2.1"（T-Clause 条款级追溯）
  text         TEXT NOT NULL,
  vector_ref   INTEGER,               -- 关联 chunk_vectors.rowid
  FOREIGN KEY (version_id) REFERENCES document_versions(version_id)
);

CREATE TABLE IF NOT EXISTS chat_sessions (
  session_id  INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id     INTEGER,
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS chat_messages (
  msg_id         INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id     INTEGER NOT NULL,
  role           TEXT NOT NULL,
  content        TEXT NOT NULL,
  state          TEXT NOT NULL,       -- S-00~S-11（与 04 状态机一致）
  citations_json TEXT,
  created_at     TEXT NOT NULL DEFAULT (datetime('now')),
  FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id)
);

CREATE TABLE IF NOT EXISTS workorder_drafts (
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
  -- T-42 状态机：draft→confirmed→exported；draft→discarded
  -- T-Push-1 扩终态：exported→pushed（外部工单系统推送成功后）
  status           TEXT NOT NULL DEFAULT 'draft'
                   CHECK (status IN ('draft','confirmed','exported','discarded','pushed')),
  confirmed_by     INTEGER,
  confirmed_at     TEXT,
  created_at       TEXT NOT NULL DEFAULT (datetime('now')),
  -- T-Push-1 外部推送追踪字段
  push_status      TEXT NOT NULL DEFAULT 'not_pushed',
  external_ticket_id TEXT,
  push_attempts_json TEXT,
  push_adapter     TEXT,
  created_by       TEXT
);

-- T-SR-1：服务完成报告草稿（技术支持上门/远程后写的报告）
-- 一工单一报告约束：draft_id UNIQUE INDEX（discarded 可重生成）
CREATE TABLE IF NOT EXISTS service_report_drafts (
  sr_id            INTEGER PRIMARY KEY AUTOINCREMENT,
  source_text      TEXT NOT NULL,
  draft_id         INTEGER NOT NULL,               -- 关联 workorder_drafts
  wo_no            TEXT NOT NULL,                  -- 冗余存工单编号
  fields_json      TEXT,
  confidence_json  TEXT,
  missing_json     TEXT,
  final_json       TEXT,
  report_no        TEXT,
  status           TEXT NOT NULL DEFAULT 'draft'
                   CHECK (status IN ('draft','confirmed','exported','discarded','pushed')),
  confirmed_by     INTEGER,
  confirmed_at     TEXT,
  created_at       TEXT NOT NULL DEFAULT (datetime('now')),
  push_status      TEXT NOT NULL DEFAULT 'not_pushed',
  external_ticket_id TEXT,
  push_attempts_json TEXT,
  push_adapter     TEXT,
  FOREIGN KEY (draft_id) REFERENCES workorder_drafts(draft_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS srd_draft_uniq ON service_report_drafts(draft_id)
  WHERE status NOT IN ('discarded');

CREATE TABLE IF NOT EXISTS sim_tickets (
  ticket_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  source_text    TEXT NOT NULL,
  label_category TEXT,
  label_severity TEXT,
  fields_json    TEXT,
  split          TEXT CHECK (split IN ('train','test'))
);

CREATE TABLE IF NOT EXISTS eval_sets (
  set_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  type        TEXT NOT NULL CHECK (type IN ('golden','boundary','redline','injection')),
  question    TEXT NOT NULL,
  expected_ref TEXT,
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS eval_runs (
  run_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  set_id      INTEGER NOT NULL,
  config_json TEXT,                   -- prompt_id/version/sha256、kb_state（D8 补偿②）
  metrics_json TEXT,
  created_at  TEXT NOT NULL DEFAULT (datetime('now')),
  FOREIGN KEY (set_id) REFERENCES eval_sets(set_id)
);

CREATE TABLE IF NOT EXISTS governance_issues (
  issue_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  type          TEXT NOT NULL CHECK (type IN ('expired','duplicate','conflict','missing')),
  evidence_json TEXT,
  suggestion    TEXT,
  status        TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','processing','done')),
  handler       TEXT,
  handled_at    TEXT,
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS run_logs (
  run_id         INTEGER PRIMARY KEY AUTOINCREMENT,
  trace_id       TEXT,
  user_id        INTEGER,
  prompt_id      TEXT,
  prompt_version TEXT,
  prompt_sha256  TEXT,               -- 三元组固定证据口径（提示词规范第 6 条）
  kb_state       TEXT,               -- 知识库状态快照（D8 补偿②）
  model_name     TEXT,
  params_json    TEXT,
  latency_ms     INTEGER,
  result_summary TEXT,
  created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ============ 支撑表（实现层补充，已经产品负责人确认） ============

-- 全文检索虚拟表：trigram 分词器支持中文子串匹配（TV-03 实测）
-- rowid 与 chunks.chunk_id 对齐（由入库/检索代码维护同步）
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, tokenize='trigram');

-- 向量检索虚拟表：sqlite-vec vec0，维度 1024 = bge-m3 输出（TV-02 选定）
-- rowid 与 chunks.chunk_id 对齐
CREATE VIRTUAL TABLE IF NOT EXISTS chunk_vectors USING vec0(embedding float[1024]);

-- 异步任务表（WORKER-INGEST / WORKER-SCAN 任务队列）
CREATE TABLE IF NOT EXISTS tasks (
  task_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  type        TEXT NOT NULL,
  payload_json TEXT,
  status      TEXT NOT NULL DEFAULT 'pending'
              CHECK (status IN ('pending','running','succeeded','failed')),
  created_at  TEXT NOT NULL DEFAULT (datetime('now')),
  finished_at TEXT,
  error       TEXT
);

-- 审计留痕表（T-10 追加，产品负责人已裁定方案 A）：
-- 记录"谁、何时、对什么、做了什么"（BR-009），版本作废/登记、后续治理动作（T-50）共用
CREATE TABLE IF NOT EXISTS audit_logs (
  audit_id    INTEGER PRIMARY KEY AUTOINCREMENT,
  entity_type TEXT NOT NULL,            -- 如 document_version
  entity_id   INTEGER NOT NULL,
  action      TEXT NOT NULL,            -- 如 register_version / obsolete_version
  actor       TEXT,                     -- 操作者（MVP 无登录，固定 system；T-22 后接真实用户）
  detail_json TEXT,
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
