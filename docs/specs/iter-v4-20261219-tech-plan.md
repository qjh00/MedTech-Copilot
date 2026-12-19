# iter-v4 最小增量技术方案（待负责人确认后进入实施）

> 关联规格：[iter-v4-20261219.md](./iter-v4-20261219.md)（已确认 D-V4-01~04 + O-01~O-07 按默认建议）
> 任务清单：[iter-v4-20261219-tasks.md](./iter-v4-20261219-tasks.md)
> 当前状态：**已获批准并完成实施、QA 修复与交付检查（2026-12-19）；交付判定为受控试用候选（有条件），未正式发布/未部署**
> 设计原则：复用现有 FastAPI + SQLite + Vue3/Element Plus 单页、现有接口与既有规则；不做全局重构、不引入新依赖、不改提示词与回答口径。

---

## 1. 代码研究结论与复用边界

### 1.1 账号与登录（现状）

```text
web/src/App.vue
  doLogin → POST /api/auth/login → 读取 data.username / data.role
          → 保存 mtp_user（未保存 token）
  apiPost → fetch（无 Authorization 头，只按 res.ok 判成败）
  Tab: chat / workorder / knowledge（无账号管理）
backend/app/api/auth_api.py
  POST /api/auth/login → {token, expires_at, user:{id,username,role}}；失败返回 HTTP 200 + {ok:false, error}
  POST /api/auth/logout / GET /api/auth/me / POST /api/auth/change-password（Bearer）
backend/app/svc/auth_svc.py
  scrypt 口令哈希、user_sessions（SHA-256 token_hash，8h TTL）、validate_session/revoke
backend/app/api/users_api.py + svc/user_svc.py
  GET/POST /api/users、PATCH /api/users/{id}、/disable、/enable、/reset-password（全部需 admin）
```

**结论**：后端能力已完整，缺口全在前端登录解析、token 持久化、请求头与页面；**本轮后端账号接口零改动**（只补测试锁定契约）。

### 1.2 转人工（现状）

```text
web/src/App.vue submitHandoff → POST /api/chat/handoff {msg_id}
  → item.handoffRecord = data.handoff_record（只读）
  → 展示 el-descriptions + "复制交接记录"
backend/app/api/chat.py:129-158
  → _find_msg(conn, msg_id) 读 audit_logs.detail_json
  → _audit_insert(... "chat_handoff", ...)
  → handoff_summary.build_handoff_payload(detail)（确定性摘要 + 升级建议）
  → 返回 handoff_record{msg_id, question, conclusion, reason, created_at} + handoff_summary + escalation_hint
```

**可复用**：`_find_msg`、`_audit_insert`、`handoff_summary`、现有 `handoff_record` 结构与审计留痕。
**缺口**：无持久化交接单表、无编辑/保存/处理接口、无状态机。

### 1.3 工单草稿（现状）

```text
api/wo.py: 仅 6 个 POST（draft/confirm/load/export/discard/push），actor 未从登录态传入（svc 默认 "admin"）
svc/wo.py:
  save_draft(conn, source_text, draft) → INSERT workorder_drafts(...)（无 created_by）
  load_draft / confirm_draft(actor=DEFAULT_ACTOR) / export_draft / discard_draft / push_draft
  _ensure_actor(conn, actor) → 返回 actor or "admin"
db/schema.sql workorder_drafts：draft_id/source_text/category_major/severity/fields_json/
  confidence_json/missing_json/payload_json/final_json/wo_no/status/confirmed_by/.../push_*
web/src/App.vue:636-757
  现有报修文本卡、分类与缺失信息（两列 el-row）、核心字段 el-table size="small"、风险框、操作栏
  无历史列表；仅有 `按 ID 加载`
```

**可复用**：`workorder_drafts` 表与 `fields_json`（键：`customer_contact/device_model/serial_udi/fault_symptom/occurred_at`，值为 `{value, confidence}`）、`load_draft` 响应结构、`el-table`。
**缺口**：无 `created_by` 列、无列表接口、无归属校验、前端无历史板块、排版字号问题。

### 1.4 检索与 LoRA（现状）

```text
svc/chat.py:133-148 检索段：retriever.search(conn, _search_query, k, scorer, rrf_k, rerank_candidates)
svc/chat.py:101-255 timings 仅 rewrite_ms / retrieve_ms / generation_ms / post_validate_ms / total_ms
svc/eval.py:250,279 评测记录已透传 evidence["timings_ms"]（新增子字段自动进入评估报告）
ai/retriever.py:43-119 search()
  _vector_rank(L122-131): embed.embed_texts + chunk_vectors KNN
  _keyword_rank(L134-150): FTS5 或 LIKE
  L89: scorer(q, texts) 重排（reranker.score_pairs；本机 CPU，BATCH_SIZE=16，max_len=512）
config.py:35-36 rerank_candidates=50、enable_rerank=True、enable_rewrite=False
svc/wo.py:217-254 _build_lora_gateway(settings) 用 Gateway(timeout=lora_timeout)
  Gateway 默认 max_retries=2（共 3 次尝试）、retry_backoff=0.5（0.5s、1s）
  可重试异常 → _generate_draft_legacy 回退；回退后 risk.assessment_status="incomplete"、ack_required=True
  现有测试注入 lora_gateway 替身，不依赖 Gateway 默认重试次数
```

**基线（实测）**：`eval_20261218_010939.json` 46 条有效记录：`retrieve_ms` 均值 9755ms / p50 8915 / p95 13798；`generation_ms` 均值 1983；`total_ms` 均值 12895 / p50 11304 / p95 17549。`run_logs` 记录 LoRA（`Qwen2.5-7B-Instruct`）3 次 network 失败共 7590ms 后回退。

---

## 2. 总体技术设计

### 2.1 C1 账号管理前端（前端单文件最小改动）

**修改文件**：`web/src/App.vue`（仅此一个）。

1. **本地存储**：`LS` 增加 `token: 'mtp_token'`、`tokenExpires: 'mtp_token_expires'`；登录成功保存 `data.token`、`data.expires_at`、`data.user`（`{id, username, role}`）。
2. **登录解析**：`doLogin` 判定 `data && data.token` 才成功；失败显示 `data.error.message`（或“用户名或密码错误”）。保留 `admin/admin` 兜底仅在网络异常且能连上时已不需要——删除硬编码 fallback（后端已存在）。
3. **统一请求**：
   - `authHeaders()` 返回 `{Authorization: 'Bearer ' + token}`（无 token 返回 `{}`）。
   - `apiPost` 与所有裸 `fetch`（登录/登出/`/api/auth/me`/治理清单/治理导出/文档上传）统一合并 headers。
   - 响应处理：先取 JSON；`res.ok === false` 或 `data.ok === false` 都抛出 `data.error.message`；`/api/auth/me` 失败 → `clearSession()` 回到登录页提示“登录已失效，请重新登录”。
4. **启动恢复**：`onMounted` 时若本地有 token → `GET /api/auth/me` 校验并刷新 `currentUser`；否则显示登录页。
5. **退出登录**：先 `POST /api/auth/logout`（尽力而为），再清 `mtp_token/mtp_token_expires/mtp_user`，保留 `mtp_messages/mtp_wo/mtp_wo_text`。
6. **角色标签**：`ROLE_LABELS = {admin:'管理员', engineer:'售后工程师', viewer:'只读访客'}`；头像旁标签与账号列表统一使用。
7. **顶部 Tab**：新增 `users` Tab（label `🔐 账号管理`），`v-if="currentUser.role === 'admin'"` 渲染；`activeTab` tab-pane 增加 `<el-tab-pane name="users">`。
8. **账号管理面板**（`v-if="activeTab === 'users'"`）：
   - 列表 `el-table`：用户名、角色（中文标签）、状态（启用/停用）、待改密（是/否）、创建时间（本地时间）、操作（改角色下拉/停用或启用/重置密码）。
   - 顶部“新建账号”按钮 → `el-dialog` 表单：用户名、初始密码、角色；前端校验（用户名 3–32 位 `[A-Za-z0-9._-]`、密码 ≥8 位）→ `POST /api/users`。
   - 改角色：行内 `el-select` → `PATCH /api/users/{id}`（失败回滚显示）。
   - 停用/启用：`ElMessageBox.confirm` → `POST .../disable|enable`。
   - 重置密码：`el-dialog` 输入新密码（≥8 位）→ `POST .../reset-password`。
   - 所有操作完成刷新列表；错误用 `ElMessage.error(msg)`。
9. **修改我的密码**：右上角 `el-dropdown` 增加“修改我的密码”菜单项 → `el-dialog`（原密码/新密码/确认新密码）→ 前端校验一致且 ≥8 位 → `POST /api/auth/change-password` → 清 token → 回登录页提示“密码已修改，请重新登录”。
10. **不改后端接口**；不引入 vue-router/pinia，继续单文件状态管理。

### 2.2 C2 转人工闭环（新表 + 新 svc + 扩展现有路由）

**新增/修改文件**：
- `backend/app/db/migrate.py`：新增 `migrate_handoff_records(conn)`（`CREATE TABLE IF NOT EXISTS handoff_records`，幂等）。
- `backend/app/db/__init__.py`：`init_db` 末尾调用 `migrate_handoff_records(conn)`。
- `backend/app/svc/handoff_records.py`（新）：create_or_get / get / get_by_msg / update / process / 校验与状态机。
- `backend/app/api/chat.py`：`POST /api/chat/handoff` 扩展（原有字段保留）。
- `backend/app/api/handoff.py`（新）：`GET /api/handoff/{handoff_id}`、`GET /api/handoff/by-msg/{msg_id}`、`PATCH /api/handoff/{handoff_id}`、`POST /api/handoff/{handoff_id}/process`。
- `backend/app/main.py`：`include_router(handoff_api.router)`。
- `web/src/App.vue`：交接单卡片可编辑 + 保存/处理/复制 + 恢复。

**数据表**：见规格 §3.2.3（`handoff_records`，字段与约束按规格原文）。

**服务逻辑要点**：
- `create_or_get(conn, msg_id, detail, created_by)`：先查 `msg_id`；已有→返回原记录（不覆盖已填 `extra_note`）；无→用 `detail` 的 `question` / `answer or refusal_reason` / `refusal_reason or "人工转交"` 插入，`status='handed_off'`。
- `update(conn, handoff_id, fields)`：仅允许 `question/conclusion/reason/extra_note`；先校验状态 `handed_off`（否则 409 `HANDOFF-LOCKED`）；字段 trim 后长度校验；更新 `updated_at`。
- `process(conn, handoff_id, actor)`：不存在 404；已 processed 幂等返回；否则置 `processed` + `processed_by/processed_at`。
- 权限：沿用本机单用户口径（O-04）；`created_by` 取当前登录用户名（无 token 用 `admin`）。
- 审计：每次创建/修改/标记处理追加 `audit_logs`（`entity_type='handoff'`, `action='handoff_create'|'handoff_update'|'handoff_process'`），不改历史 `chat_handoff`。

**前端交互**：
- `item.handoffRecord` 扩展为编辑对象：`{handoffId, question, conclusion, reason, extraNote, status, createdAt, updatedAt, processedBy, processedAt, saving, processing}`。
- 提交转人工后把 POST 返回的新增字段装入；刷新时（`_restoreMessages` 后遍历）对含 `handoffId` 的条目调 `GET /api/handoff/{id}` 同步；只有 `runId` 无 `handoffId` 的旧本地数据调 `GET /api/handoff/by-msg/{runId}`，查不到则退回旧只读展示（不伪造状态）。
- 复制：始终复制当前表单内容（未保存也复制，提示“当前内容尚未保存”）。

### 2.3 C3 工单草稿体验与历史

**后端修改**：
- `db/schema.sql`：`workorder_drafts` 建表语句增加 `created_by TEXT`（新库直接有）。
- `db/migrate.py`：新增 `migrate_workorder_owner(conn)`：`PRAGMA table_info(workorder_drafts)` 无 `created_by` 时 `ALTER TABLE workorder_drafts ADD COLUMN created_by TEXT`（幂等）。
- `db/__init__.py`：`init_db` 调用。
- `svc/wo.py`：
  - `save_draft(conn, source_text, draft, created_by=None)`（默认值保持旧调用兼容）写入 `created_by`。
  - 新增 `list_drafts(conn, owner, status=None, limit=20)`：返回 `draft_id/status/wo_no/created_at/confirmed_at/source_preview(前40字)/device_model/fault_symptom/created_by`；默认 `status != 'discarded'`；排序 `created_at DESC, draft_id DESC`；`limit` 截断 1..100。
  - 新增 `_assert_owner(row, actor, enforce)`：`enforce=True` 且 `created_by` 非空且 `created_by != actor` → 抛 `WoError("WO-FORBIDDEN", 403, "无权访问该草稿")`。
- `api/wo.py`：
  - 新增 `GET /api/workorders/drafts`（query: `status?`, `limit?`）。
  - 新增辅助 `_resolve_actor(request) -> (actor, authenticated)`：有有效 Bearer → `(username, True)`；否则 `("admin", False)`（复用 `auth_api._token_from_auth_header` + `auth_svc.validate_session`）。
  - `draft` 传 `created_by=actor`；`load/confirm/export/discard/push` 在调用 svc 前做归属校验（仅 `authenticated=True` 生效，保证旧脚本/测试不带 token 不回归）。

**前端修改（`App.vue` 工单 Tab）**：
- 排版：新增 `.wo-category-row { display:flex; align-items:flex-end; gap:16px; flex-wrap:wrap }`；两个下拉各放一个 `.wo-cat-item`（label 在上、select 宽 200px），右侧 `.wo-cat-status { margin-left:auto; flex:1; min-width:240px }` 放“缺失/字段完整” Alert；追问建议移到该行下方。
- 字号：`核心字段` 卡片加类 `core-fields-card`；`section-title` 与表格单元格统一 `16px`（` :deep(.el-table .cell) { font-size:16px }`、输入框 `:deep(.el-input__inner){ font-size:16px }`），表头同步。
- 草稿 ID：`.draft-id-badge` 改为大号加粗等宽徽标（约 16px、加粗、浅色底、圆角）。
- 历史板块：在报修文本卡片下方新增 `el-card` “🕘 草稿历史”：
  - 状态下拉（全部=默认不含已放弃；待确认/已确认/已导出/已推送/已放弃）+ 刷新按钮；
  - `el-table` 列：草稿 ID（第一列、加粗等宽）、状态、创建时间（本地）、摘要、设备型号/故障现象、操作（加载）；
  - 空状态文案；加载调现有 `loadWoDraftById` 逻辑并复用 `applyWoDraft`；加载前若有当前草稿且状态为 draft 且未变化可直接覆盖（本轮简单实现：直接覆盖并在提示中说明）；
  - `generateWoDraft` 成功后调用 `loadWoHistory()`；`confirm/export/push/discard` 成功后也刷新列表。
  - `woLoadId` 输入“按 ID 加载”保留（兼容），移动到历史卡片顶栏或保留原位。

### 2.4 C4 手册修正

仅改 `docs/manual-full-function-test-checklist.md`：Q-01 示例软件版本 `Rev.C` → `Rev.A`（或留空）；新增 Q-01b（`Rev.C` → 预期 E-03 版本不匹配拒答）；账号管理 L-04~L-06 改为页面操作；转人工改为编辑/保存/处理/复制；草稿历史操作。

### 2.5 C5 检索阶段计时与按证据优化

**最小实现**：
- `backend/app/ai/retriever.py`：
  - `search(..., timings: dict | None = None)`；`_vector_rank(conn, q, limit, timings=None)` 内部依次记录 `embed_ms`（`embed_texts` 前后）与 `vec_ms`（KNN 前后）；`_keyword_rank(conn, q, limit, timings=None)` 记录 `fts_ms`；`scorer` 调用前后记录 `rerank_ms`（`scorer is None` 时不写或写 0）。`timings is None` 时行为与现在完全一致（现有测试零改动）。
- `backend/app/svc/chat.py`：`timings = {}` 后调用 `retriever.search(..., timings=timings)`；随后写 `timings["retrieve_ms"]`（总时长仍由 chat 计时保留）；`evidence["timings_ms"]` 自然包含拆分字段；`svc/eval.py` 无需改动即进入评估记录。
- **对照实验**（见任务 T7）：固定 10 题（6 可答 + 2 拒答 + 2 边界），同一库快照、同一生成配置；`MEDTECH_ENABLE_RERANK=true/false` 各跑 1 轮（20 次问答，执行前报调用量）；输出各阶段耗时、`hit_rate@5`、回答语义命中、拒答符合预期。
- **优化（有证据才做）**：
  - 若 `rerank_ms` 占比最高：可选改动是配置默认值（`config.py`：`DEFAULT_RERANK_CANDIDATES` 或 `DEFAULT_RERANK_MAX_LEN`）并在同 10 题复测命中率不降；仍保留环境变量覆盖。
  - 若 `embed_ms` 占比最高：考虑查询向量缓存（同问题文本缓存向量，进程内 LRU）；不换模型。
  - 若都不明显：仅输出报告，不改默认配置。
  - **红线**：不改提示词、不改模型、不改拒答/引用口径、不碰重排评分算法。

### 2.6 C6 LoRA 失败重试治理

**诊断（先做）**：检查 `.env`/环境变量 `LLM_LORA_BASE_URL`、`LLM_LORA_MODEL`、`LLM_LORA_TIMEOUT`；对端点做一次 HTTP 探活；统计 `run_logs` 近 30 条 `Qwen2.5-7B-Instruct` 的失败条数与错误类型；把结论写入 `progress.md`。

**代码改动（仅在确认为端点不可达/超时时）**：
- `config.py`：新增配置项（均可环境变量覆盖）：
  - `lora_max_retries: int = 1`（0 表示不重试；Gateway 的 `max_retries` 为“额外重试次数”）；
  - `lora_breaker_threshold: int = 3`（连续失败次数触发熔断）；
  - `lora_breaker_cooldown_s: float = 300.0`；
  - 环境变量 `LLM_LORA_MAX_RETRIES` / `LLM_LORA_BREAKER_THRESHOLD` / `LLM_LORA_BREAKER_COOLDOWN`。
- `svc/wo.py`：
  - `_build_lora_gateway` 传入 `max_retries=settings.lora_max_retries`、`retry_backoff=0.2`（默认值不变 Gateway 全局默认）。
  - 模块级熔断状态 `_lora_breaker = {"failures": 0, "open_until": 0.0}` + `threading.Lock`（进程内，不持久化）；
  - `_generate_lora_or_fallback`：熔断打开时跳过 LoRA，直接 `_generate_draft_legacy`，`notices` 追加“LoRA 熔断中，已直接使用备用模型”；调用失败且可重试时 `failures += 1`，达到阈值设 `open_until = now + cooldown`；成功则清零；
  - 回退分支的 `risk` 处理保持现状（`assessment_status='incomplete'`、`ack_required=True`、reasons 含 `risk_assessment_incomplete` 与 `lora_fallback`），**不改变** D-V3-03 口径；
  - 暴露 `_reset_lora_breaker()` 供测试隔离。
- 测试新增 `tests/test_lora_breaker.py`：注入失败替身 gateway 验证失败计数、熔断后不再调用 LoRA、冷却到期恢复、成功清零；复用 `test_wo_lora_integration.py` 的替身模式。

### 2.7 技术选型比较（确有必要引入新技术吗？）

| 抉择点 | 候选 | 结论 |
|---|---|---|
| 账号管理页面结构 | A. 引入 `vue-router` + `pinia` 多页面（DataPilot 方案）；B. 现有单文件 `el-tabs` 增加一个 Tab | **B**：最小改动、无新依赖；本轮只有 1 个新 Tab，拆分页面收益低 |
| 交接单持久化 | A. 仅浏览器 localStorage；B. 复用 `audit_logs.detail_json` 更新；C. 新建 `handoff_records` 表 | **C**：A 不满足落库/跨刷新/状态；B 破坏审计只追加语义；C 最小且可迁移幂等 |
| 草稿历史 | A. 前端本地维护列表；B. 后端 `GET /api/workorders/drafts` + `created_by` 列 | **B**：满足“当前登录用户自己的草稿”与跨浏览器恢复；仅一列 + 一接口 |
| 检索耗时取证 | A. 引入 APM/OpenTelemetry；B. 在 `retriever.search` 注入可选 `timings` dict | **B**：零新依赖，复用已有 `timings_ms`/评估记录链路 |
| LoRA 治理 | A. 改全局 Gateway 默认重试；B. 只给 LoRA 构造 Gateway 传重试参数 + 服务层熔断 | **B**：不影响问答/改写等其它链路与既有测试 |

---

## 3. 预计修改范围与影响分析

### 3.1 文件级修改范围

| 文件 | 变更 | 影响面 |
|---|---|---|
| `web/src/App.vue` | 登录解析/token/请求头；账号管理 Tab；改密；转人工可编辑卡；工单排版/历史/ID | 前端单文件；构建产物 `web/dist` 需重新 `npm run build` |
| `backend/app/db/schema.sql` | `workorder_drafts` 增 `created_by TEXT` | 新库建表；旧库靠迁移 |
| `backend/app/db/migrate.py` | 新增 `migrate_handoff_records`、`migrate_workorder_owner` | 幂等；启动/测试自动执行 |
| `backend/app/db/__init__.py` | `init_db` 调用上述两个迁移 | 所有连接初始化路径 |
| `backend/app/svc/handoff_records.py`（新） | 交接单 CRUD/状态机/校验 | 新模块，无旧调用方 |
| `backend/app/api/chat.py` | 扩展 `/api/chat/handoff` 响应字段（**仅新增**） | 既有契约测试 `set(rec) >= {...}` 仍通过 |
| `backend/app/api/handoff.py`（新）+ `main.py` | 新路由注册 | 新增 `/api/handoff/*` |
| `backend/app/svc/wo.py` | `save_draft` 增可选 `created_by`；新增 `list_drafts`、归属校验；LoRA 熔断/重试参数 | 现有 `draft/confirm/...` 调用默认参数不变；`DEFAULT_ACTOR='admin'` 仍生效 |
| `backend/app/api/wo.py` | 新 `GET /api/workorders/drafts`；actor 解析；归属校验 | 无 token 调用行为不变（actor=admin） |
| `backend/app/ai/retriever.py` | `search/_vector_rank/_keyword_rank` 增可选 `timings` | 默认 `None` 时行为完全不变 |
| `backend/app/svc/chat.py` | 传 `timings` 并补充子字段 | 仅证据/评估字段增加，业务响应不变 |
| `backend/app/config.py` | 新增 LoRA 重试/熔断配置项（默认值与现状兼容） | 环境变量可覆盖；不改默认 rerank/rewrite |
| `docs/manual-full-function-test-checklist.md` | 手册示例修正 + 新交互步骤 | 纯文档 |
| `docs/specs/iter-v4-20261219*.md`、`progress.md`、`decision-log.md` | 状态、任务、决策登记 | 纯文档 |
| `tests/*` | 新增 `test_auth_api.py`、`test_handoff_records.py`、`test_wo_history.py`、`test_lora_breaker.py`、`test_retriever*` 计时断言；必要时微调旧测试（不删不降断言） | 回归面见 §3.2 |

### 3.2 影响分析

| 维度 | 影响与约束 |
|---|---|
| **接口兼容** | `/api/chat/*`、`/api/workorders/*` 既有请求字段与响应字段不改语义；只新增字段/新路由。`/api/chat/handoff` 响应新增字段属向后兼容（契约测试为包含关系断言）。 |
| **数据** | 新增 1 张表（`handoff_records`）+ 1 列（`workorder_drafts.created_by`）。旧草稿 `created_by=NULL` 保留并按 O-01 规则可见；不回填旧日志。迁移幂等，迁移前备份到 `backup/`。 |
| **权限** | 业务路由仍不强制鉴权（保持单用户试用口径）；账号接口仍仅 admin。归属校验只在“带有效 token”的请求上生效（O-02），避免破坏脚本/测试。密码与 token 不写日志。 |
| **AI 链路** | 不改提示词/模型/拒答/引用/版本规则/改写。仅检索配置（重排候选/最大长度等）在 10 题对照证明命中率不降后才可能调整；否则不改。 |
| **性能** | 计时新增开销为 `time.perf_counter()` 毫秒级；LoRA 失败场景显著减少等待；正常 LoRA 可用时行为不变。 |
| **前端** | 无新依赖，仍单文件 SPA；构建产物大小略增；旧 localStorage 数据（`mtp_messages/mtp_wo/mtp_wo_text`）继续可读；无 token 时要求重新登录一次。 |
| **测试** | 现有 444 passed / 96 skipped 必须保持；新增测试覆盖账号接口、交接单、草稿历史与归属、熔断、计时。`test_db_schema` 只断言表名集合，不受新增列影响；`test_api_contract` handoff 断言 `>=` 兼容。 |
| **配置** | 新增环境变量均有默认值；不改变现有 `MEDTECH_ENABLE_REWRITE=false`、`rerank_candidates=50`、`enable_rerank=true`、`LLM_LORA_TIMEOUT=15`（除非 T7/T8 有证据并获确认后的调整）。 |

---

## 4. 分阶段任务、测试方式与验收映射

> 详细任务文件：[iter-v4-20261219-tasks.md](./iter-v4-20261219-tasks.md)

| 任务 | 内容 | 依赖 | 验收 | 测试方式 |
|---|---|---|---|---|
| **T0** | 基线冻结：DB 一致性备份到 `backup/medtech_before_iter-v4_20261219.db`；当前工作区版本固化（本地 commit + tag `iter-v4-base-20261219`，不推送，需你许可）；记录 pytest 基线、build 基线、10 题样本清单 | — | 回滚点存在、基线证据记录 | 命令执行结果 + 文件清单 |
| **T1** | 登录态修复与请求封装（C1 前半） | T0 | AC-01 | `npm run build` + 浏览器走查（成功/失败/失效/退出） |
| **T2** | 账号管理 Tab + 修改我的密码（C1 后半；后端零改动） | T1 | AC-02、AC-03 | 新增 `tests/test_auth_api.py` 锁接口契约 + 浏览器走查 |
| **T3** | 转人工后端：`handoff_records` 迁移、svc、扩展 `/api/chat/handoff`、新增 `/api/handoff/*` | T0 | AC-04（后端）、AC-05 | `pytest tests/test_handoff_records.py` + 旧契约测试 |
| **T4** | 转人工前端可编辑卡片/保存/处理/复制/恢复 | T3 | AC-04 | 浏览器走查 + 刷新恢复 + 断网失败提示 |
| **T5** | 工单草稿后端：`created_by` 迁移、`list_drafts`、`GET /api/workorders/drafts`、归属校验 | T0 | AC-07（后端）、AC-14 | `pytest tests/test_wo_history.py` + 迁移幂等测试 + 全量旧测试 |
| **T6** | 工单草稿前端：排版、字号、草稿历史、草稿 ID 醒目 | T5 | AC-06、AC-07、AC-08 | 浏览器走查（两账号互查 403） |
| **T7** | 检索计时 + 10 题对照报告 + 按证据优化（仅配置级） | T0（可与 T1-T6 并行） | AC-10、AC-11 | 计时单元测试 + 10 题 × 2 组对照报告 + 全量 pytest |
| **T8** | LoRA 诊断 + 重试预算/熔断 + 回归 | T0（并行） | AC-12 | `pytest tests/test_lora_breaker.py` + 端点探活与 run_logs 证据 |
| **T9** | 手册修正、文档同步、全量回归、真实页面 E2E 走查 | T2/T4/T6/T7/T8 | AC-09、AC-13、AC-14 | `pytest tests/ -q`、`npm run build`、按手册走 1 遍 |

**测试层次**：
1. 确定性后端测试（pytest，内存库/临时库）：交接单状态机与异常、草稿归属与列表、迁移幂等、LoRA 熔断、检索计时字段、账号接口契约。
2. 前端构建与页面走查：`npm run build` + 浏览器按手册流程走查；关键状态用 DevTools Network 核对请求头与响应（不做引入新测试框架的决定）。
3. 小样本 AI/性能对照：10 题两配置，记录 `hit_rate@5`、回答命中、拒答符合预期、各阶段耗时；报告落 `evaluation/reports/iter-v4-perf-20261219.json`。
4. 全量回归：`pytest tests/ -q`（基线 444 passed / 96 skipped / 0 failed）与 `npm run build`。

---

## 5. 主要风险、应对与待确认事项

| 风险 | 可能性/影响 | 应对 |
|---|---|---|
| R1 草稿归属校验误伤旧脚本/测试 | 中 / 中 | 只在带有效 token 时强制；无 token 默认 `actor="admin"`；加专门测试覆盖“无 token 仍可 load” |
| R2 旧本地消息无 `handoff_id` 导致交接卡异常 | 中 / 低 | `by-msg` 恢复；查不到则退回旧只读展示，不伪造状态 |
| R3 数据库迁移损坏现有数据 | 低 / 高 | 迁移前 `sqlite3` backup；迁移只用 `CREATE TABLE IF NOT EXISTS` / `ADD COLUMN`；迁移幂等测试；校验表行数不变 |
| R4 检索配置调整导致命中率下降（rewrite 教训） | 中 / 高 | 仅 10 题对照证明不降才改；改默认值需你确认；改后复跑；不合格立即回退默认配置 |
| R5 熔断冷却期误跳过刚恢复的 LoRA | 低 / 中 | 冷却 300s 可配置；回退路径仍产出草稿并留痕；重启进程即清空状态 |
| R6 localStorage 存 token 的安全边界 | 低（本机单用户）/ 中 | 不打印/不写日志；仅 8 小时有效期；文档标注本机试用口径；后续局域网部署需重新评审 |
| R7 `App.vue` 继续变大 | 中 / 低 | 本轮按最小改动；不重构；后续需要时再拆分组件 |
| R8 性能计时改动影响旧测试 | 低 / 低 | `timings=None` 默认路径不变；只新增字段 |

**待确认决策（不阻塞先做无风险任务）**：
1. **基线固化方式**：是否允许我在 T0 对当前未提交工作区做一次本地 commit + tag `iter-v4-base-20261219`（不推送）？不允许则采用 `git diff > backup/iter-v4-base.patch` + DB 备份留底。
2. **T7 优化默认值改动**：若 10 题对照证明降低 `rerank_candidates` 或 `max_len` 无损命中率，是否允许直接改 `config.py` 默认值（仍可环境变量覆盖）？还是只记录建议、保持默认值不变、由你手动设环境变量？
3. **10 题样本**：是否同意我从 `evaluation/golden_set` 固定选取 6 可答 + 2 拒答 + 2 边界（在报告中列出题号）？执行前我会报告预计调用次数（约 20 次问答）。

---

## 6. 稳定版本保存与回滚方案

### 6.1 开发前保存（T0）

1. **代码基线**：当前工作区有未提交改动（iter-v3.1/v3.2）。方案建议：本地 `git add -A && git commit -m "chore: iter-v4 baseline"` + `git tag iter-v4-base-20261219`（**不推送远程**；需你许可）。备选：`git diff > backup/iter-v4-base-20261219.patch`（含未跟踪文件清单）。
2. **数据库备份**：用 sqlite3 backup API〔一致性在线备份接口，避免直接拷文件不一致〕备份到 `backup/medtech_before_iter-v4_20261219.db`，记录各关键表行数（`workorder_drafts / audit_logs / users / user_sessions` 等），迁移后核对。
3. **测试基线**：`python -m pytest tests/ -q` 记录通过/跳过数（预期 444 passed / 96 skipped）；`cd web && npm run build` 记录产物成功。
4. **性能/AI 基线**：固定 10 题样本（列题号），记录优化前 `rerank=on` 与 `rerank=off` 两组的阶段耗时与命中率（即 AC-10 报告）；引用旧评估基线时注明口径差异。
5. **配置快照**：记录当前 `.env` 有效项（不含密钥明文，仅键名与非敏感值）、`MEDTECH_ENABLE_REWRITE`、`rerank_candidates`、`enable_rerank`、`LLM_LORA_*` 是否存在。

### 6.2 回滚方法

| 场景 | 回滚动作 |
|---|---|
| 代码 / 前端异常 | `git checkout iter-v4-base-20261219 -- <文件>`（或整体切回 tag）；`cd web && npm run build` 重建 `web/dist`；重启 `serve.ps1` |
| 数据库迁移异常 | 停服务 → 用 `backup/medtech_before_iter-v4_20261219.db` 覆盖回 `data/medtech.db` → 重启；新增表/列是附加式，旧代码可忽略，但仍建议恢复备份以保证口径一致 |
| 检索优化导致命中率下降 | 还原 `config.py` 默认值与相关环境变量 → 重跑 10 题确认恢复；无需回滚代码（计时字段保留无害） |
| LoRA 熔断配置异常 | 设环境变量关闭（阈值 0 或重试恢复默认）或还原 `config.py`；重启进程清熔断状态 |
| 前端本地状态异常（token 等） | 浏览器清 `mtp_token / mtp_token_expires / mtp_user` 后重新登录；业务本地数据键保留 |

---

## 7. 方案结论

- 本轮全部落点均可在现有 FastAPI + SQLite + Vue3 单文件架构内完成：**0 个新依赖、0 个新服务、1 张新表、1 个新列、若干新增可选参数/新路由**。
- 后端改动以“可选参数默认值不变 + 新增字段/路由”为主，最大程度保证既有接口与 444 条测试不回归。
- 性能与 AI 效果坚持“先取证、后改动、10 题对照不降命中率才改”的门槛，不用拍脑袋调参。
- 需负责人确认 §5 的 3 个待确认决策（基线 commit、T7 默认值改动权限、10 题样本选取）后，按任务清单 T0→T9 进入 TDD 与实现。

---

*状态：已完成实施与交付检查（2026-12-19）；当前文档作为本轮架构/任务/回滚依据保留，后续需求池见 `07-development-plan.md` §7*
