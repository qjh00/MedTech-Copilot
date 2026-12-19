# iter-v3 最小增量技术方案（已批准并进入实施）

> 关联需求：[iter-v3-20261217.md](./iter-v3-20261217.md)
> 任务清单：[iter-v3-20261217-tasks.md](./iter-v3-20261217-tasks.md)
> 当前状态：**方案已获负责人批准（2026-12-17），进入实施**
> 设计原则：复用现有检索结果、确定性规则、SQLite 事务、审计和 Vue 单页；不做全局重构，不新增服务、依赖、数据库表/列或模型调用。

---

## 1. 代码研究结论与复用边界

### 1.1 问答引用链

现有链路：

```text
api/chat.query
  → svc/chat.ask
    → retriever.search（返回 Top-k，含 text/doc_title/rev/page_no/...）
    → version_rule.filter_active
    → Gateway 生成
    → _extract_answer_and_citations
    → schema.validate_citations(citations, 片段文本列表)
    → clause_id 校验
  → audit.record_run
```

可直接复用：

- `retriever._chunk_details()` 已有片段原文、标题、页码、段落、条款号、文档名、版次。
- `version_rule.filter_active()` 保证只使用 active 版本。
- `schema.validate_citations()` 已有必填字段和摘录存在性检查。
- `_resolve_loc()` 已有 Word 标题级定位逻辑。
- `audit.record_run()` 已保存 `retrieved/rule/schema`，可扩展引用解析证据。
- `svc/eval.score_item()` 与报告结构可扩展新指标，不需要重写评估器。

需要修正的最小缺口：

1. `_chunk_details()` 未 select `c.version_id`、`v.doc_id`，无法形成完整来源身份。
2. `validate_citations()` 只接收文本列表，无法知道摘录属于哪个来源。
3. `_resolve_loc()` 在多个匹配片段中取第一个，存在猜测。
4. 正文出处没有核对/同步。
5. `audit.record_run()` 未保存独立的 `citation_resolution` 和阶段耗时。

### 1.2 工单生成与状态链

现有链路：

```text
api/wo.draft → svc/wo.generate_draft
  ├─ provider=lora → wo_lora.generate_draft → 可重试异常 → _generate_draft_legacy
  └─ provider=dashscope → _generate_draft_legacy
       → save_draft(payload_json 已保存 risk/notices/errors/trace)

api/wo.confirm → confirm_draft
  → 白名单/格式校验 → final_json 快照 → confirmed

api/wo.export → export_draft
  → 仅 confirmed 可导出 → _next_wo_no → exported + wo_export 审计
```

可直接复用：

- `risk_guard.enforce_risk_review()`：只上调不下调。
- `wo_lora.normalize_prediction()`：可判断 risk 三字段是否合法，但目前把非法值收敛为默认值，需要同时利用其 `errors` 判断“不完整”。
- `payload_json` 已保存 `risk`，`final_json` 已保存确认时 risk。
- `audit_logs` 可记录确认与历史补核对，不需要新增表或列。
- `load_draft()` 已能回查草稿，只需通过 API 暴露最小只读入口。
- SQLite 连接已启用外键；确认和导出已经使用同一事务提交状态与审计。

需要修正的最小缺口：

1. legacy 无共同风险块；fallback 未标记风险不完整。
2. confirm/export 无 `risk_acknowledged` 参数。
3. 前端未保存、展示 risk，也没有勾选和历史工单加载入口。
4. `external_push` 的白名单不包含 risk/risk_ack，因此本轮新增信息不会自动进入真实/Mock 推送载荷；这与“不修改推送契约”一致。

### 1.3 版本、迁移与测试

- 全量基线已实际复跑：**476 passed / 3 skipped / 0 failed**。
- `scripts/backup.py` 已使用 sqlite3 backup API，并默认写入工作区 `backup/<时间戳>/`。
- `app/db/migrate.py` 可独立执行 `para_no/clause_id/workorder/push` 幂等迁移。
- `create_app()` 不执行建表或全部迁移；`db.init_db()` 只自动执行旧工单表迁移。发布步骤必须显式运行 `python -m app.db.migrate`，不能假设启动服务会补齐所有列。
- 前端为 Vue 3 + Element Plus 单文件 `App.vue`，没有独立工单组件或前端测试框架。最小方案继续修改该文件，不引入 Vitest/Jest。

---

## 2. 总体技术设计

## 2.1 新增一个纯函数模块：引用来源解析与正文同步

建议新增：

```text
backend/app/rule/citation_binding.py
```

虽然也可把函数全部放进 `rule/schema.py`，但正文解析和多来源消歧会明显增加该文件复杂度。新模块仍是**确定性规则层**，不调用模型、不访问网络、不查询数据库；`schema.py` 继续负责字段完整性，`chat.py` 负责提供候选和编排。

核心数据结构建议使用普通 dict，避免引入新的领域模型框架：

```python
# 输入 citation：模型原始引用
# candidates：本次 kept 片段，至少含
# chunk_id/version_id/doc_id/doc_title/rev/page_no/heading_path/para_no/text/clause_id

{
  "allowed": True,
  "reason_code": None,
  "citations": [...],          # 已绑定并纠正的引用
  "resolution": [
    {
      "citation_index": 0,
      "matched_chunk_ids": [101],
      "selected_chunk_id": 101,
      "source_key": "7:3:42:...",
      "original": {"doc": "...", "rev": "...", "page": 42},
      "final": {"doc": "...", "rev": "Rev.C", "page": 42},
      "corrected_fields": ["rev"],
      "disambiguated_by_metadata": False,
      "body": {"status": "unchanged|corrected", "replacements": []}
    }
  ],
  "body": "...",
  "detail": {}
}
```

不新增 `chunk_id` 到模型提示词，不让模型生成来源 ID。

### 2.1.1 处理顺序

1. 沿用现有必填字段、页码/标题 loc 和摘录存在性检查；可让 `validate_citations()` 保持原签名，避免破坏旧测试和其他调用方。
2. `bind_citations(citations, kept)` 对每条引用：
   - 用现有去空白归一化查找所有包含摘录的 kept 片段；
   - 0 个候选：`R-CITE-UNVERIFIED`；
   - 将候选按 `doc_id + version_id + 数据库权威来源位置` 分组：PDF 使用 `page_no`，无页码资料使用 `heading_path + 段落位置`；不得使用模型填写的 loc 作为分组依据；同组多个 chunk 不视为冲突；
   - 一个来源位置：选中该组代表 chunk；
   - 多个来源位置：分别用模型非空的 `doc`、`rev`、`page/loc` 对候选做确定性匹配；至少一个字段唯一锚定同一来源位置，且其他字段若有匹配结果不得指向不同来源，才允许消歧并纠正其余错误字段。若不同字段指向不同来源、没有任何字段能唯一锚定，或匹配后仍有多个候选，则返回 `R-CITE-AMBIGUOUS`（负责人 2026-12-17 补充裁定）。
3. 以选中 chunk 的权威值生成最终 `doc/rev/page`，并补充 `chunk_id/doc_id/version_id`；`loc` 使用选中 chunk 计算。
4. 对比模型原值，记录 `corrected_fields`；`excerpt` 不做任何改写。
5. 将最终 citations 交给现有 clause_id 校验，仍只允许本次 kept 中的合法条款号。
6. 执行正文出处核对/同步；失败则整条拒答。

### 2.1.2 页码、Word 与 loc 的兼容

- PDF：`page_no` 是权威页码。纠正 `page` 后，原有 `loc` 若只是旧值应删除或按统一函数重建，避免同时残留错误定位。
- Word/无页码：保留 `page=None`，用选中 chunk 的 `heading_path + para_no + 段内偏移` 生成 loc。
- 为避免同一摘录在多个段落重复时仍无法确定段内位置：只有一个来源位置时可计算；若同一 chunk 内多次出现且无法唯一确定段落，则视为定位歧义并拒答，不默认取第一段。
- 历史测试替身可能没有 `doc_id/version_id`：来源分组可使用 `chunk_id` 所在对象的可用身份，但生产路径必须补齐两个 ID。单元测试新增完整字段；旧 fixture 不强制批量补 ID。

### 2.1.3 正文同步的最小安全算法

只处理明确的括号出处块，不做语义推断。建议正则限定为同一行内、中文或英文括号包裹的一段文本，至少包含 `《...》`，并可选匹配：

- `Rev.X` / `版本 X`；
- `第 N 页` / `N 页` / 独立页码 N；
- 无页码标记 `无页码`。

每个出处块：

1. 提取书名号内文档名；若文档名能唯一对应一条最终 citation，则建立候选映射。
2. 若文档名缺失或对应多条不同来源，再用块内 rev/page 与 citations 做精确匹配；仍不能唯一确定则 `R-CITE-BODY-AMBIGUOUS`。
3. 若块的完整元数据已与最终 citation 一致，不修改。
4. 若不一致，仅替换该块内的：
   - `《...》` 中文档名；
   - Rev/版次值；
   - 页码数字或“无页码”定位。
5. 不替换括号外的结论、数字、条件、摘录和其他文字。
6. 检测正文中所有包含 `《...》` 的片段：
   - 明确是出处块且可映射：按上述规则处理；
   - 只是正文提及、没有版本/页码等出处特征：保持不变；
   - 形式上像出处但无法唯一映射：拒答。
7. 保存每个块的 `before/after`、映射 citation index 和替换字段。

**边界处理**：如果现有模型输出出现不带书名号的“依据 A 手册 Rev.C 42”等无法可靠识别的形式，本轮不做自由文本猜测；只有可识别为明确出处且与清单冲突时才拒答。完全无法识别的正文主张由引用语义抽检和后续迭代处理，不宣称已解决所有正文错误。

### 2.1.4 审计与评估

- `evidence["citation_resolution"]` 保存每条候选数、选中来源、原始/最终元数据、纠正字段和正文处理结果。
- `evidence["timings_ms"]` 记录 `rewrite/retrieve/generation/post_validate/total` 的可测部分；`total` 在 `ask()` 返回前计算，API 层另测 HTTP 总耗时才有意义。
- `audit.record_run()` 的 `rule` 中增加 `citation_resolution`，并保存 `timings_ms`；不修改旧记录。
- `eval.score_item()` 从 `result.evidence.citation_resolution` 读取新字段：
  - `source_bound`；
  - `metadata_exact`（模型原始元数据是否无需纠正）；
  - `citation_corrected`；
  - `ambiguous_refusal`；
  - `body_sync`。
- `aggregate()` 新增独立比率，旧 `citations_verifiable_rate` 保持原定义。
- `eval.main()` 的 meta 增加实际 `rrf_k/rerank_candidates/enable_rerank/enable_rewrite/model_provider`；这些值从 `load_settings()` 读取，不打印密钥。

---

## 2.2 统一工单风险状态与确认闭环

### 2.2.1 在 `svc/wo.py` 增加唯一归一化出口

建议新增纯函数：

```python
def finalize_risk(text, raw_risk, *, assessment_status, errors=None) -> dict:
    """返回 risk_signal/risk_evidence/risk_review_required/
       assessment_status/ack_required/reasons/matched_keyword。"""
```

规则：

1. `raw_risk` 是完整 dict 且 `assessment_status=complete` 时，保留合法信号、证据和模型 bool；否则信号/证据可保留已有合法值，但状态为 incomplete。
2. 统一调用 `enforce_risk_review(text, review_bool)`。
3. `review_required=true` → `reasons` 加 `model_review` 或 `danger_keyword`。
4. `assessment_status=incomplete` → `ack_required=true`，原因加 `risk_assessment_incomplete`。
5. `review_required=true` → `ack_required=true`。
6. 为兼容现有前端/消费者，`risk` 保留原三字段，新增字段是附加键；`notices/errors` 继续保留。

接入点：

- **LoRA**：`wo_lora.generate_draft()` 可继续构造原始 risk 和关键词结果，再由共同函数统一；或把共同函数调用放在 `generate_draft()` 的 LoRA 返回后。推荐后者：`generate_draft()` 在 `provider=lora` 成功返回时也经过同一出口，避免两条路径各自维护。
- **legacy 直连**：`_generate_draft_legacy()` 返回前调用 `finalize_risk(..., assessment_status="incomplete")`。
- **LoRA fallback**：`_generate_lora_or_fallback()` 调用 legacy 后，将 incomplete 原因细化为 `risk_assessment_incomplete` + `lora_fallback`，并保留现有 fallback notice。
- **LoRA risk 缺失/非法**：`wo_lora` 的 `errors` 已包含 risk 字段问题；据此传 `assessment_status=incomplete`，不能因 `rec["risk_review_required"]` 被默认成 False 就视为完整。

### 2.2.2 确认服务

函数签名向后兼容地扩展：

```python
def confirm_draft(..., risk_acknowledged: bool | None = None):
```

在幂等重放检查之后、状态和字段编辑之前执行：

1. 从 `payload_json.risk` 读取生成时风险。
2. `risk.get("ack_required") is True` 且 `risk_acknowledged is not True` → `WoError("R-RISK-ACK-REQUIRED", 409, ...)`。
3. 若 payload 完全无 risk（旧 draft），按“无法证明完整检查”处理：`ack_required=true`，避免旧 draft 绕过。
4. 校验通过后才应用编辑和格式校验；字段错误仍返回原 400，不写确认状态。
5. `final["risk"]` 保存统一 risk；`final["risk_ack"]` 记录 required/acknowledged/source/actor/confirmed_at。
6. `wo_confirm` 审计增加 `risk_acknowledged/risk_review_required/assessment_status/reasons`。
7. 同一 `client_req_id` 的重放仍先查审计并直接返回首次结果；重放请求可以不带勾选，因为它不是新的确认动作。

### 2.2.3 历史 confirmed 导出

扩展：

```python
def export_draft(conn, draft_id, actor=DEFAULT_ACTOR,
                 risk_acknowledged: bool | None = None):
```

执行顺序：

1. 先保留现有 exported 终态和 confirmed 状态校验。
2. 读取 `final_json`、`payload_json` 和该工单审计，判断是否已有有效风险核对。
3. 新确认草稿：`final.risk_ack` 有效或审计中有对应确认证据，无需再次勾选。
4. 历史 confirmed：
   - 若存在可核验的 `risk.ack_required=false`，可豁免；
   - 若 `risk` 缺失、为 null、无法解释，或 `ack_required=true` 但没有有效 `risk_ack`，必须传 `risk_acknowledged=true`；
   - 否则 409，不生成 wo_no。
5. 补核对时只新增 `wo_risk_ack_supplement` 审计，不改 `final_json` 业务字段和 `confirmed_at`。
6. 为让导出文件携带补核对信息，可在内存中的 `export_payload["risk_ack"]` 合并 supplement 信息；**不回写 final_json**。
7. `wo_risk_ack_supplement`、`wo_export`、状态和 wo_no 更新在同一事务提交；异常时 rollback。
8. `conn` 当前由 API 在 `finally` 关闭；需确认 sqlite3 默认事务在异常关闭时回滚。实现中应使用显式 `try/except: conn.rollback(); raise`，不引入全局事务中间件。

### 2.2.4 新增最小加载接口

```text
POST /api/workorders/load
请求：{"draft_id": 123}
响应：load_draft() 的现有结构
错误：沿用 WO-NOT-FOUND 404
```

不使用 GET 是为了与现有 POST API 风格一致，并避免引入新的路由约定；它仍是只读操作。无需列表、搜索、分页或权限扩展。

### 2.2.5 API 请求模型

- `ConfirmReq` 增加 `risk_acknowledged: bool | None = None`。
- 新增 `ExportReq(DraftIdReq)`，增加同名字段；保留 `DraftIdReq` 给 discard/push。
- `confirm/export/load` 将参数传到服务层。
- 错误信封不变，`category=null、handoff=false`；前端直接展示后端 message。

---

## 2.3 前端最小交互与状态

继续修改 `web/src/App.vue`，不拆组件、不引入状态管理库。

### 2.3.1 工单对象新增状态

```js
risk: null,
riskAck: false,          // 仅表示本次用户勾选意图，不代表系统判定无风险
riskAckSaved: false,    // 已确认/已补核对
loadingById: false
```

生成草稿和按 ID 加载共用一个 `applyWoDraft(data)` 映射函数，避免两套字段处理漂移。

### 2.3.2 页面结构

在不良事件提示附近增加：

- `el-alert`：按 risk 级别显示“风险复核/模型风险判断不完整”；
- 风险信号、证据、原因中文说明和命中关键词；
- `ack_required=true` 且状态为 draft：显示 `el-checkbox`，未勾选时禁用确认按钮；
- confirmed 但缺历史核对：导出区显示补核对勾选，未勾选时禁用导出；
- 已保存核对：显示“已完成人工风险核对”，不得显示“无风险”；
- 工单 ID 输入框和“加载草稿”按钮，仅按 ID 加载。

### 2.3.3 用户流程

**新草稿：**

```text
生成 → 查看/修改字段 → 阅读风险提示
  → ack_required=true：勾选并点击确认
  → 原确认弹窗 → confirm(risk_acknowledged=true)
  → confirmed → 导出（无需再次勾选）
```

**历史 confirmed：**

```text
输入 draft_id 加载 → 查看原快照与风险提示
  → 需要补核对：勾选 → 导出 JSON
  → export(risk_acknowledged=true)
  → 成功后显示已补核对与 wo_no
```

**无需核对：**保持原流程，不额外显示阻断勾选。

**错误处理：**后端 409 时展示明确原因，保留当前页面状态和用户已勾选意图；不把失败标记为已确认。

---

## 2.4 版本可复现与回滚设计

### 2.4.1 T0 基线与备份

开发前执行：

1. 记录 Git 父提交 `152943d`、`git status --porcelain`、最新评估报告 SHA-256、KB digest。
2. 运行：

```powershell
& ".\.venv\Scripts\python.exe" backend\scripts\backup.py backup
```

3. 对备份执行 `PRAGMA integrity_check` 和关键表行数核对。
4. 将备份复制/注册为临时迁移验证库；正式库迁移必须等副本验证通过。
5. 保存当前测试基线：476 passed / 3 skipped；本轮可在 T0 再跑一次或直接引用同日实测，但 T5 必须全量复跑。

### 2.4.2 配置与版本清单

新增一个由脚本生成或人工核对的发布证据文件，建议：

```text
docs/reports/iter-v3-release-evidence.json
```

若 `docs/reports/` 不存在，再使用现有 `evaluation/reports/`，但不能把发布清单混入模型评估指标。内容只含非敏感字段：

- Git 父提交/最终提交、工作区文件清单哈希；
- DB 文件名、KB digest、文档/chunk/关键表计数；
- active prompt 三元组和 SHA-256；
- provider、模型名、LoRA base URL/model；
- rrf/rerank/rewrite 参数、embedding/reranker 名称；
- Python/Node 版本、依赖文件 SHA-256；
- 测试/构建结果、备份相对路径（不含密钥）。

### 2.4.3 数据库跟踪变更

只修改 `.gitignore`，加入 `/data/medtech.db` 及 SQLite 临时文件规则；随后执行：

```powershell
git rm --cached data/medtech.db
```

该命令只取消 Git 跟踪，**不删除本地数据库**。是否在本轮提交中执行，由你在最终提交清单确认时批准；若希望暂不改变索引，可只保留方案，不执行 cached remove。

### 2.4.4 回滚

按故障类型分级：

1. **代码行为回滚**：引用绑定和风险逻辑集中在新模块/少量函数；可通过还原本轮提交恢复旧 API/UI。旧客户端不传 `risk_acknowledged`，回滚后即恢复旧确认行为。
2. **前端回滚**：重新构建上一提交对应 `web/dist`；`dist` 不入库时需保留旧构建目录或从 Git 父提交重建。
3. **数据库回滚**：本轮不新增表/列，代码回滚不需要 downgrade。若迁移前正式库已执行其他迁移且需整体恢复，先停止服务，再用 `backup.py restore --from <备份>`；恢复会覆盖备份后的新数据，因此只在确认可丢弃这些新写入时使用。
4. **单条历史数据恢复**：不做自动回滚脚本；如需撤销某条错误补核对，只能按负责人审核后的审计补偿处理，不删除审计。
5. **AI 效果回滚**：本方案不改提示词、模型和检索参数；若新校验导致拒答异常增加，优先关闭/修正正文同步等新增规则并补测试，不通过关闭安全校验来恢复分数。必要时整体还原代码。

---

## 3. 预计修改范围与影响分析

| 文件/模块 | 预计改动 | 影响 |
|---|---|---|
| `backend/app/rule/citation_binding.py` | **新增**：候选分组、来源绑定、元数据纠正、正文同步 | 纯函数、无 IO；新增少量文本处理开销 |
| `backend/app/svc/chat.py` | 调用绑定模块、替换 loc 猜测、保存证据和阶段耗时 | 只影响问答后置校验；不增加模型调用 |
| `backend/app/ai/retriever.py` | `_chunk_details()` 增加 `c.version_id, v.doc_id` | SQL 多返回两列；不改排序、召回和参数 |
| `backend/app/svc/audit.py` | 保存 citation_resolution/timings | 审计 JSON 增大；旧记录不变 |
| `backend/app/svc/wo.py` | 风险归一化、confirm/export 勾选与事务、历史判定 | 影响工单确认/导出；无风险旧流程尽量保持 |
| `backend/app/svc/wo_lora.py` | 暴露/标记 risk 完整性；必要时小范围调整返回 | 不改模型提示词和字段映射 |
| `backend/app/api/wo.py` | 新请求字段、load 接口和参数传递 | 向后兼容；风险草稿旧客户端会收到明确 409 |
| `backend/app/svc/eval.py` | 新引用指标、证据字段、meta 配置 | 旧指标保留；不改黄金评分正确项定义 |
| `experiments/` 或 `evaluation/` 下新增离线归因脚本 | 读取历史报告，生成失败分类初稿 | 只读历史报告；不改评估集 |
| `web/src/App.vue` | 风险展示/勾选、历史 ID 加载、导出补核对 | 单页交互变化；不新增前端依赖 |
| `tests/test_citation_binding.py` | **新增**：引用纯函数正常/异常/边界 | 不调用模型 |
| `tests/test_chat_chain.py` | 补链路纠正/拒答/调用计数/正文测试 | 可能需要给旧 fixture 补可选来源字段 |
| `tests/test_wo_confirm.py`、`test_wo_lora*.py`、`test_risk_guard.py` | 风险路径、确认/导出、幂等和事务测试 | 旧无 risk 替身按“完整安全”或“缺失需核对”显式区分 |
| `tests/test_api_contract.py` | load、confirm/export 新契约 | 保持错误信封一致 |
| `tests/test_eval_runner.py` | 新指标和旧口径并存 | 防止 KeyError/口径漂移 |
| `tests/test_release_baseline.py` 或发布脚本 | 配置清单/迁移幂等/备份校验 | 不引入复杂发布平台 |
| `.gitignore`、README、docs/03/08/09/progress/decision-log | 同步实际结果和版本说明 | 不改写未涉及 PRD 需求 |

**不需要修改**：数据库 schema、提示词文件、Gateway、模型训练、检索排序、外部推送适配器、服务报告状态机、治理模块。

### 技术方案比较

| 决策 | 备选方案 | 选择与理由 |
|---|---|---|
| 来源绑定位置 | 让模型在提示词中输出 `chunk_id` | **不选**：模型可能抄错或编造编号，仍需后端校验，且要改提示词和评估口径。选择后端用真实摘录匹配 kept 片段，模型不接触内部 ID。 |
| 引用持久化 | 新增 citation 表和外键 | **本轮不选**：当前回答审计以 JSON 保存，新增表会扩大迁移和兼容范围；在现有 citations/evidence JSON 中增加来源 ID 已满足发布与追溯。未来若需跨回答统计引用关系，再单独评估表结构。 |
| 风险核对存储 | 新增 risk_ack 列和状态 | **不选**：`final_json` 与 `audit_logs` 已能保存快照和事件；新增列不能替代审计，反而增加迁移。历史补核对用独立审计动作区分。 |
| 正文纠正 | 再调用一次模型修正出处 | **不选**：增加延迟、成本和新的不一致风险。只做可解释的确定性元数据替换；不能安全处理就拒答，且不自动重试。 |
| 前端测试 | 引入 Vitest + Vue Test Utils | **本轮不选**：项目没有现成前端测试设施，引入依赖和配置超出最小修复。用构建 + 固定 API 替身的浏览器冒烟覆盖关键交互；后续前端组件增多再建设组件测试。 |
| 历史工单入口 | 做工单列表和搜索页 | **不选**：当前只需要处理已知 draft_id 的历史记录。最小 load 接口和 ID 输入即可闭环，列表/搜索属于独立需求。 |

### 影响评估

- **接口**：请求新增可选字段；响应新增 risk/引用附加字段和 load 接口。唯一行为收紧是风险草稿确认及历史 confirmed 导出。
- **数据**：不迁移新结构；只写 `payload_json/final_json/audit_logs`。历史记录不回填。
- **权限**：仍为本机单用户、actor=admin；load 接口与现有接口一样无鉴权，不扩大部署范围。
- **AI 链路**：不改变提示词、模型、温度、检索排序和调用次数。引用变严可能增加拒答，具体数量需评估后才知道。
- **性能**：引用匹配为 O（引用数 × Top-k × 文本长度），正文正则为 O（正文长度）；相对模型调用预计很小，但**不预设具体毫秒数**，以基准实测为准。
- **成本**：不新增模型调用；完整 AI 评估仍需单独预算批准。
- **安全/隐私**：审计会保存纠正前后的出处元数据，不新增 API Key；仍沿用 scrub。历史补核对只记录操作者、时间和风险状态。

---

## 4. 分阶段任务、测试方式与验收映射

> 每个任务先写失败测试并实际运行，再实现；以下顺序是依赖顺序，不是时间估算。

### T0：基线与安全备份

**改动**：只新增备份/清单产物，不改业务代码。

**验证**：

- backup API 成功，完整性检查 ok，关键表计数一致；
- 临时副本迁移可重复执行；
- 报告 SHA-256 和 Git 状态留档；
- 敏感字段检查。

**对应 AC**：AC-09 基线、AC-10、AC-11 初版。

**回滚**：删除新生成的临时副本即可；原始库不变。

### T1a：引用绑定纯规则与检索身份

**先测**：

1. 唯一 chunk + doc/rev/page 各自错误 → 纠正；
2. 零候选、冲突多候选、元数据可唯一消歧；
3. 同来源位置重复 chunk 不冲突；
4. Word loc 使用选中 chunk；
5. 缺 doc_id/version_id 的旧 fixture 兼容。

**实现**：`citation_binding.py` + retriever 两列 + `chat.py` 接入。

**对应 AC**：AC-01、AC-02 的来源部分、AC-04。

### T1b：正文同步与审计/评估字段

**先测**：

1. 可唯一映射的 `《...》Rev.X 第 N 页` 只改元数据；
2. 多来源、无法映射、需改语义的出处块拒答；
3. 普通书名号不误改；
4. 多条出处、重复出处、无页码；
5. 模型调用计数不增加、旧审计不更新；
6. 新评估字段与旧 verifiable 指标并存。

**对应 AC**：AC-03、AC-04、AC-14 的记录基础。

**T1 回归**：`pytest tests/test_rule_schema.py tests/test_citation_binding.py tests/test_chat_chain.py tests/test_clause_id.py tests/test_eval_runner.py -q`。

### T2a：生成路径风险归一化

**先测**：LoRA 完整、LoRA 非法/missing risk、LoRA 超时 fallback、legacy 直连、纯否认、关键词上调。

**实现**：`wo.finalize_risk()`，不改提示词和关键词。

**对应 AC**：AC-05。

### T2b：确认与历史导出后端

**先测**：

1. 缺勾选/false 确认 409，状态/审计/final 不变；
2. true 成功，final.risk_ack 和审计完整；
3. 同 client_req_id 重放、不同 req id 二次确认；
4. 历史 confirmed risk=null、ack=true、ack=false 三种导出；
5. 补核对审计与导出事务回滚；
6. exported/pushed/discarded 不变；
7. load 接口 200/404。

**对应 AC**：AC-06、AC-08、AC-13 部分。

**T2 回归**：`pytest tests/test_risk_guard.py tests/test_wo_lora.py tests/test_wo_lora_integration.py tests/test_wo_confirm.py tests/test_external_push.py tests/test_service_report.py tests/test_api_contract.py -q`。

### T3：前端风险和历史加载

**验证**：

- 三种 risk 状态显示和按钮禁用；
- confirm/export 请求携带正确字段；
- 409 后不显示成功；
- 按 ID 加载 confirmed 并补核对；
- 无控制台错误；
- `npm.cmd run build` 成功。

浏览器测试优先用固定 API 替身或临时测试库，不调用付费模型。若使用真实服务，可通过测试辅助 fixture 写入固定草稿，不修改正式库。

**对应 AC**：AC-07、AC-12/13 的前端部分。

### T4：离线失败归因与性能/用户证据

1. 读取 `eval_20261216_190043.json`，生成全部失败记录分类初稿。
2. 对 `INSUFFICIENT_EVIDENCE` 不强行定因；G-42/G-48/B-13 单独核查。
3. 对引用绑定函数做固定样本计时；对 `ask()` 用 fake gateway/retriever 测量新增后置阶段，不冒充真实端到端性能。
4. 用户验证只记录实际发生的任务；没有参与者就明确未验证。
5. 如需完整 90 题或真实模型回退冒烟，先提交预算并等待批准。

**对应 AC**：AC-09、AC-14、AC-15。

### T5：全量回归、迁移演练、文档和版本清单

- `pytest tests/ -q`：0 failed/0 errors，真实记录通过/跳过数。
- 前端构建和关键浏览器流程。
- 临时副本重复迁移、备份恢复演练、关键表计数。
- 核对普通问答、无风险工单、治理和服务报告旧测试。
- 更新文档和 release evidence。
- 展示 Git 文件清单；你确认后才执行本地 commit/tag；不 push。

**对应 AC**：AC-10~14，并汇总 AC-01~09 证据。

### T6：独立只读评审与修复

重点审查：

- 多候选是否可能按顺序误选；
- 正文正则是否可能改写结论；
- 旧 draft/confirmed 是否可能绕过风险；
- 幂等重放是否错误要求新勾选；
- 补核对和导出是否同一事务；
- 历史数据是否被回填；
- 版本清单是否泄露秘密。

---

## 5. 主要风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| 正文出处形态超出有限正则 | 可能漏检；过宽又可能误改答案 | 只处理明确出处块；无法唯一映射即拒答；保留“未覆盖所有隐式出处”的边界，后续用真实样本扩展测试 |
| 严格绑定导致拒答增加 | 可用率下降、AI 分数变化 | 先测量纠正/歧义/拒答数量；保留旧指标；不通过任选来源降低拒答；完整回归需预算批准 |
| 旧测试大量依赖无 risk 替身 | 测试失败或误改安全预期 | 区分“明确完整且无需核对”和“缺失必须核对”；不把所有旧替身一刀切为安全 |
| 历史 payload 结构不一致 | 误豁免或误阻断 | 无充分证据时默认补核对；只对可验证的 ack_required=false/risk_ack 豁免 |
| 补核对审计与导出非原子 | 状态、编号和审计不一致 | 显式事务 + 故障注入回滚测试；不新增跨表最终一致性任务 |
| 新增 load 接口被误解为列表/权限能力 | 范围膨胀或安全预期提高 | 明确只按已知 ID 读取，仍限本机；不做列表、搜索和多人权限 |
| 审计 JSON 增大 | 数据库增长 | 只保存来源元数据和小块 before/after，不重复保存整段模型原始文本；原始 model.text 已有记录 |
| 取消 Git 跟踪数据库影响既有复现习惯 | 发布后找不到版本库内 DB | 先备份并在 README 写明本地路径/恢复方法；`git rm --cached` 不删除文件，最终清单单独确认 |
| 不执行完整 AI 回归 | 无法证明效果零退化 | 发布结论明确“工程与定向验收通过，完整 AI 效果待验证”，不宣称零回归 |

---

## 6. 待确认事项

以下不影响开始 T0/T1，但影响最终验收或发布：

1. **完整 AI 回归预算**：是否在实现后批准 90 题一次；建议先完成离线归因和定向测试，再根据新增拒答风险决定。执行前单独报告 token 预算。
2. **真实用户验证参与者**：若没有，本轮按 AC-15 标记未验证，不用内部走查替代。
3. **发布标签**：建议 `iter-v3-trust-20261217`。
4. **是否同意 `git rm --cached data/medtech.db`**：仅取消跟踪、保留本地文件；将在最终提交前再次列出完整文件清单。
5. **正文同步覆盖边界**：是否接受“只处理明确括号出处块，无法唯一映射则拒答；无法识别的非标准出处不做自由文本改写”的保守实现。若你要求所有非标准正文出处也必须识别，需要补充真实样本并扩大范围。

---

## 7. 方案结论

本方案不改变产品定位和主架构，只在现有问答后置校验、工单共同服务出口、Vue 工单卡片和发布证据链上做增量修改。无新依赖、无 schema 变更、无新增模型调用。

建议批准后从 **T0 数据库备份与基线冻结**开始，随后严格按 T1（引用）→ T2（风险后端）→ T3（前端）→ T4（归因/测量）→ T5（回归发布）推进。
