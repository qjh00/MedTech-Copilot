# iter-v4 实施任务清单（技术方案待批准）

> 关联规格：[iter-v4-20261219.md](./iter-v4-20261219.md)
> 关联技术方案：[iter-v4-20261219-tech-plan.md](./iter-v4-20261219-tech-plan.md)
> 状态：**已完成实施（T0~T9）、引用合并修复、QA 问题 1-6 修复与交付检查（2026-12-19）；最终 507 passed / 96 skipped / 0 failed；交付判定：受控试用候选（有条件），不标记正式可发布；详见 `progress.md` 顶部交付检查记录与 `10-project-retrospective.md` iter-v4 复盘**
> 纪律：先写测试（TDD）→ 验证失败 → 最小实现 → 验证通过；不删测试、不降断言；每项完成如实记录证据。

---

## T0 基线冻结与回滚点（无业务代码改动）

- [x] 备份数据库：sqlite3 backup API → `backup/medtech_before_iter-v4_20261219.db`，记录关键表行数
- [x] 固化当前工作区版本（需许可）：本地 commit + tag `iter-v4-base-20261219`（不推送）；或 `git diff` 补丁留底
- [x] 记录 `pytest tests/ -q` 基线（预期 444 passed / 96 skipped / 0 failed）
- [x] 记录 `cd web && npm run build` 成功基线
- [x] 固定 10 题小样本（列出题号：6 可答 + 2 拒答 + 2 边界）；记录 `.env` 有效键名快照（不含密钥）
- **验收**：备份文件存在且可打开；基线与回滚点记录在 `progress.md`
- **测试**：命令输出与文件清单

## T1 登录态修复与请求封装（C1 前半）

- [x] `web/src/App.vue`：`LS` 增 `mtp_token` / `mtp_token_expires`；保存 `data.token/expires_at/user`
- [x] 登录成功判定改为 `data.token` 存在且 `ok !== false`；失败展示 `error.message`；移除硬编码 fallback
- [x] `authHeaders()` + `apiPost` + 所有裸 `fetch` 统一带 `Authorization: Bearer <token>`；统一处理 `ok:false`
- [x] `onMounted` 用 `GET /api/auth/me` 校验 token，失效清 session 回登录页
- [x] 退出先调 `/api/auth/logout`，清 token/user，保留 `mtp_messages/mtp_wo/mtp_wo_text`
- [x] 角色中文标签 `admin/engineer/viewer → 管理员/售后工程师/只读访客`
- **验收**：AC-01
- **测试**：`npm run build`；浏览器走查登录成功、密码错误、停用账号、token 失效、退出

## T2 账号管理 Tab + 修改我的密码（C1 后半，后端零改动）

- [x] `el-tabs` 新增 `users` 账号管理 Tab（仅 admin 渲染）
- [x] 用户列表（用户名/角色/状态/待改密/创建时间/操作）+ 刷新
- [x] 新建账号弹窗（用户名 3–32 `[A-Za-z0-9._-]`、密码 ≥8、角色）→ `POST /api/users`
- [x] 改角色 `PATCH`；停用/启用确认后 `POST .../disable|enable`；重置密码弹窗 `POST .../reset-password`
- [x] 头像菜单“修改我的密码”弹窗（原/新/确认）→ `POST /api/auth/change-password` → 清 token 回登录页
- [x] 新增 `tests/test_auth_api.py`：登录成功/失败/停用、me、改密后旧会话失效、users CRUD、非 admin FORBIDDEN
- **验收**：AC-02、AC-03
- **测试**：`pytest tests/test_auth_api.py`；浏览器走查 5 类操作 + 非 admin 隐藏 Tab 与直接调接口被拒

## T3 转人工后端（C2）

- [x] `db/migrate.py` 新增 `migrate_handoff_records`；`db/__init__.py` 调用（幂等）
- [x] 新增 `svc/handoff_records.py`：create_or_get（按 msg_id 幂等）、get、get_by_msg、update（长度校验 + 409 HANDOFF-LOCKED）、process（幂等）
- [x] `api/chat.py` `/api/chat/handoff` 扩展：保留原字段 + 返回 `handoff_id/status/extra_note/updated_at/processed_by/processed_at`，保留 `handoff_summary/escalation_hint` 与 `chat_handoff` 审计
- [x] 新增 `api/handoff.py`：`GET /api/handoff/{id}`、`GET /api/handoff/by-msg/{msg_id}`、`PATCH /api/handoff/{id}`、`POST /api/handoff/{id}/process`；`main.py` 注册
- [x] 审计追加 `handoff_create/update/process`
- [x] 新增 `tests/test_handoff_records.py`：正常/边界（超长、空）+ 失败（404、409、幂等）
- **验收**：AC-04（后端）、AC-05
- **测试**：`pytest tests/test_handoff_records.py tests/test_api_contract.py tests/test_handoff_summary.py`

## T4 转人工前端（C2）

- [x] 交接卡改为可编辑表单：问题原文/系统结论/转人工原因/补充说明 + 状态标签 + 保存/标记已处理/复制
- [x] 转人工后装入新增字段；`processed` 后只读禁用
- [x] 刷新恢复：有 `handoffId` → GET；仅 `runId` → by-msg；查不到退回旧只读展示
- [x] 复制使用当前表单值（未保存则提示但不阻止）
- [x] 保存失败保留输入并提示
- **验收**：AC-04、AC-05（前端）
- **测试**：浏览器走查：转人工→编辑→保存→刷新→标记已处理→复制；重复点转人工幂等

## T5 工单草稿后端：归属 + 列表（C3）

- [x] `db/schema.sql` `workorder_drafts` 增 `created_by TEXT`；`migrate.py` 新增 `migrate_workorder_owner`（幂等）
- [x] `svc/wo.py`：`save_draft(..., created_by=None)`；新增 `list_drafts(conn, owner, status=None, limit=20)`；归属校验 `WO-FORBIDDEN` 403
- [x] `api/wo.py`：`GET /api/workorders/drafts`；`_resolve_actor(request)`（有 token 用用户名，否则 `("admin", False)`）；`draft` 写 `created_by`；`load/confirm/export/push/discard` 在带 token 且非本人时 403
- [x] 新增 `tests/test_wo_history.py`：本人列表/排序/默认排除已放弃/limit 上限/历史 NULL 可见/他人 403/无 token 旧行为；迁移幂等
- **验收**：AC-07（后端）、AC-14
- **测试**：`pytest tests/test_wo_history.py` + 全量 `pytest tests/ -q`

## T6 工单草稿前端：排版 + 历史 + ID（C3）

- [x] “分类与缺失信息”：两下拉同一行，右侧同行为“字段完整/缺失”提示；追问建议移至下方
- [x] “核心字段”表格字号 16px 对齐标题（含输入框），无横向溢出
- [x] 新增“草稿历史”卡片：状态筛选、刷新、表格（草稿 ID 第一列/状态/创建时间/摘要/设备型号/故障现象/加载）、空状态
- [x] 生成/确认/导出/推送/放弃后刷新历史；顶部提示含草稿号
- [x] 草稿 ID 大号加粗徽标；历史加载后对应行高亮
- [x] 历史加载复用 `applyWoDraft`
- **验收**：AC-06、AC-07、AC-08
- **测试**：浏览器走查；两账号互查（看不到对方、按 ID 加载 403）

## T7 检索计时 + 10 题对照 + 按证据优化（C5）

- [x] `ai/retriever.py`：`search/_vector_rank/_keyword_rank` 增可选 `timings`；记录 `embed_ms/vec_ms/fts_ms/rerank_ms`（默认 None 行为不变）
- [x] `svc/chat.py`：传 `timings`；`evidence["timings_ms"]` 包含拆分字段；同时修复注入 conn 时忽略配置的问题（新增可选 `settings`，缺省读配置；评估入口显式固定历史口径 50/rerank on/rewrite on）
- [x] 单元测试：计时字段存在；`scorer=None` 时 `rerank_ms` 为 0 或缺失不报错
- [x] 10 题 × 2 组（`MEDTECH_ENABLE_RERANK` true/false）对照；输出 `evaluation/reports/iter-v4-perf-20261219.json` + 摘要
- [x] 按决策门：确认瓶颈在重排（rerank p50≈10.9s，占总检索 97%）；配置级优化 `DEFAULT_RERANK_CANDIDATES 80→30`（`.env` 同步 30，仍可环境变量覆盖）。追加 10 题全链路验证（负责人批准）：hit_rate@5 维持 1.0、answer_expected_correct 3/8（基线 2/8，未下降）、safety=0、retrieve p50 11231→6017ms（-46.4%）；检索-only 扫描 80→30 p50 16.1s→4.4s（-72%）、hit@5 7/8 不变。证据：`evaluation/reports/iter-v4-perf-20261219.json`、`evaluation/reports/iter-v4-rerank-candidates-sweep-20261219.json`
- **验收**：AC-10、AC-11
- **测试**：计时单测 + 对照报告 + 全量 pytest

## T8 LoRA 诊断 + 重试/熔断（C6）

- [x] 诊断：`127.0.0.1:18000/v1` 探活连接被拒（AutoDL 隧道未开）；`run_logs` 近 30 条 `Qwen2.5-7B-Instruct` 中 10 条失败均为 `{"error":"network","attempts":3}`、每次约 7.6s 后回退
- [x] `config.py`：新增 `lora_max_retries`（默认 1）、`lora_breaker_threshold`（3）、`lora_breaker_cooldown_s`（300）及环境变量
- [x] `svc/wo.py`：`_build_lora_gateway` 传 `max_retries/retry_backoff=0.2`；熔断状态 + 成功清零 + `_reset_lora_breaker()`
- [x] 回退/熔断均保留 `risk.assessment_status='incomplete'`、`ack_required=True`（不改 D-V3-03）
- [x] 新增 `tests/test_lora_breaker.py`：失败计数、熔断跳过、冷却恢复、成功清零、fallback risk 不变
- **验收**：AC-12
- **测试**：`pytest tests/test_lora_breaker.py tests/test_wo_lora_integration.py tests/test_quality_acceptance.py`

## T9 手册、文档与全量收口（C4）

- [x] 手册：Q-01 版本改 `Rev.A`/留空；新增 Q-01b（`Rev.C` → E-03 预期）；账号管理 L-04~L-06、转人工、草稿历史页面操作步骤
- [x] `progress.md` 追加本轮记录（含真实测试/评估结果，未验证项标注）
- [x] `decision-log.md` 登记 D-V4-01~04 与 O-01~O-07 裁定、T7/T8 实测结论
- [x] 规格状态与任务勾选更新
- **验收**：AC-09、AC-13、AC-14
- **测试**：`pytest tests/ -q`（全绿）；`npm run build`；按手册真实页面走查 1 遍
