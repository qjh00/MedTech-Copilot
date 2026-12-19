# 05 技术架构（第五阶段）

> 状态：**已通过架构评审（2026-12-07，产品负责人确认；评审结论见第 18 节）；iter-v4 增量架构见 §20（2026-12-19）**｜依据：`03-PRD.md`（已确认）、`04-UX-design.md`（已评审通过）。
> 设计立场：**先独立设计合理的新架构（从 PRD 业务需求出发），再评估旧代码可否复用**；不让旧架构反向限制新产品。
> 诚实声明：具体技术栈选型（框架/模型/向量库）属第六阶段（`06-tech-selection.md`）对比后决策，本文件只给**架构逻辑与候选标注**；未收到任何"经过授权的旧项目"清单，旧代码审计与迁移矩阵（KEEP/REFACTOR/REPLACE/REMOVE/NEW）**待授权后执行**，本文件只定义审计流程与矩阵模板；不虚构任何旧代码结论。

## 1. 架构目标与约束

| 来源 | 对架构的要求 |
|---|---|
| FR-A-004/005（可溯源、拒答） | 检索与引用必须可回溯到"文档-版本-页码-片段"；证据不足的兜底由**确定性规则**保证 |
| FR-C-001/002/004（安全、PromptRegistry、审计） | 红线拦截不得依赖模型自觉；提示词版本化管理（SHA-256 校验）；每次运行可复现 |
| FR-B-002/004（草稿+人工确认） | 未确认不得导出——状态机层面硬约束 |
| FR-G-005（治理清单只读建议） | 系统不自动改知识库 |
| NFR-002/003/004/006（可用、可复现、合规、安全） | 任何异常可人工回退；运行配置可复现；仅公开授权/模拟数据；无密钥入库入码 |
| D8 补偿措施 | M1 内置来源/版本管理字段；实验记录固定注明知识库状态 |
| 部署约束（MVP） | 单机本地部署、非多租户；备份写工作区 `backup/`（不写 C 盘） |

## 2. 系统架构图

```
┌─────────────────────────── 前端（Web 工作台，P-01~P-08）───────────────────────────┐
│ 问答界面 │ 工单草稿界面 │ 治理清单 │ 台账 │ 评估/审计 │ 历史侧边栏（UX-TBD-04）        │
└──────────────────────────────────┬────────────────────────────────────────────────┘
                             HTTP/JSON（接口契约见第 8 节）
┌──────────────────────────────────▼────────────────────────────────────────────────┐
│ 应用服务层（模块职责见第 3 节）                                                     │
│ SVC-CHAT 问答服务 │ SVC-WO 工单服务 │ SVC-GOV 治理服务 │ SVC-DOC 文档服务 │ SVC-EVAL │
└───────┬──────────────────────────┬──────────────────────────┬─────────────────────┘
        │                          │                          │
┌───────▼───────────┐   ┌─────────▼──────────┐   ┌───────────▼───────────────────┐
│ 确定性规则层（不依赖│   │ AI 能力层           │   │ 异步工作层                     │
│ 模型，纯程序）      │   │ AI-GATEWAY 模型网关  │   │ WORKER-INGEST 文档解析/切分     │
│ RULE-POLICY 查询策略│   │ AI-RETRIEVER 混合检索│   │ WORKER-SCAN 治理检测/评估任务   │
│ RULE-SAFETY 安全守卫│   │ AI-PROMPT 提示词注册 │   └───────────────────────────────┘
│ RULE-VERSION 版本   │   │ AI-EMBED 向量化      │
│ RULE-SCHEMA 格式校验│   └─────────────────────┘
└───────┬───────────┘
┌───────▼────────────────────────────────────────────────────────────────────────────┐
│ 数据层：文档库+版本台账(SQLite) │ 向量索引(本地文件) │ 模拟工单数据集 │ 评估集        │
│         治理问题表 │ 运行日志/审计 │ prompts/（注册表 registry.yaml 为唯一真源）     │
└────────────────────────────────────────────────────────────────────────────────────┘
```

分层依赖铁律：前端只调 API；服务层不直连大模型（必须经 AI-GATEWAY）；**规则层位于 AI 层之后做兜底**（模型输出未过 RULE-SAFETY/RULE-SCHEMA 不得返回用户）；数据层不被跨服务直接访问。

## 3. 核心模块职责

| 模块 | 职责 | 对应需求 |
|---|---|---|
| SVC-CHAT | 问答编排：接问题→策略校验→检索→生成→校验→组装回答/拒答 | FR-A-003/004/005/008 |
| SVC-WO | 工单草稿编排：分类+字段提取+缺失识别+确认导出（含状态机） | FR-B-002/003/004 |
| SVC-GOV | 治理编排：过期/重复/冲突/缺失检测任务、治理清单与留痕 | FR-G-001~005 |
| SVC-DOC | 文档接入、元数据登记、版本台账、发新废旧 | FR-A-001/002 |
| SVC-EVAL | 评估编排：黄金/边界/红线/注入样本跑分与报告 | FR-A-007、FR-B-005、FR-G-006 |
| AI-GATEWAY | 统一模型调用出口：模型适配、超时/重试/降级、调用参数记录 | NFR-001/003 |
| AI-RETRIEVER | 混合检索（关键词+向量）、Top-k、可选重排序（Rerank 候选） | FR-A-003 |
| AI-PROMPT | PromptRegistry：按 prompt_id+version 加载、SHA-256 校验 | FR-C-002、BR-013 |
| AI-EMBED | 文档片段向量化、查询向量化 | FR-A-001/003 |
| RULE-POLICY | 查询策略：红线关键词/意图拦截、输入边界（长度/格式）、写操作禁止 | FR-C-001、BR-004/011 |
| RULE-SAFETY | 输出安全守卫：红线词扫描、"原创维修步骤/诊断结论"模式拦截 | FR-C-001、BR-011 |
| RULE-VERSION | 版本策略：只取生效版本、作废标注、版本不匹配检测（→保守提示） | FR-A-002/008、BR-002 |
| RULE-SCHEMA | 格式校验：引用块完整性、工单字段格式、导出前确认标记校验 | FR-A-004、FR-B-004 |
| WORKER-INGEST/SCAN | 异步任务：解析切分入库、治理检测、评估跑分 | FR-A-001、FR-G-*、FR-*-007 |

## 4. 数据流转图（核心流程）

### 4.1 问答链（F-01）

```
用户问题 → RULE-POLICY(预检) → AI-RETRIEVER(混合检索, RULE-VERSION 过滤生效版本)
        → AI-PROMPT(加载提示词+SHA 校验) → AI-GATEWAY(大模型生成)
        → RULE-SAFETY(输出红线扫描) → RULE-SCHEMA(引用校验：引用文本必须存在于检索片段)
        → 组装回答+引用块(S-06) / 拒答(S-08) / 失败(S-07)
        → run_logs 落库(全链路参数) → 人工确认(S-09) → 对外使用
```

### 4.2 工单链（F-03）：报修文本 → RULE-POLICY 预检 → AI-GATEWAY(分类+抽取) → RULE-SCHEMA(字段格式/必填) → 草稿+置信标记(S-11) → 人工确认(S-09) → 导出（未确认禁止）。

### 4.3 治理链（F-04）：WORKER-SCAN(过期→RULE-VERSION 台账比对；重复→相似度程序计算；冲突→片段比对+来源优先级建议；缺失→拒答记录聚类) → 治理清单(只读建议) → 人工处理留痕。

### 4.4 入库链（F-05）：上传 → WORKER-INGEST(解析/切分/AI-EMBED 向量化) → 文档版本登记(台账) → 发新废旧(RULE-VERSION 状态变更留痕)。

## 5. AI 调用链路（逐环节标注 S 状态）

| 步 | 环节 | 执行方 | 状态 | 失败处理 |
|---|---|---|---|---|
| 1 | 输入预检 | RULE-POLICY | S-01 | 红线→直接 S-08，不调模型 |
| 2 | 混合检索 | AI-RETRIEVER | S-03 | 无结果→S-08（拒答） |
| 3 | 提示词组装 | AI-PROMPT | S-03 | SHA 不符→E-11 报错，不调模型 |
| 4 | 模型生成 | AI-GATEWAY | S-04 | 超时/异常→S-07（重试 1 次→降级→转人工） |
| 5 | 输出安全扫描 | RULE-SAFETY | S-05 | 命中红线→改判 S-08 |
| 6 | 引用校验 | RULE-SCHEMA | S-05 | 引用不实→降级为拒答 S-08 |
| 7 | 组装返回 | SVC-CHAT | S-06 | — |
| 8 | 审计落库 | run_logs | — | 记录缺失→标记"记录不完整"（P-08 边界态） |

**PromptRegistry 契约**：业务代码只传 `prompt_id + version`；`prompts/registry.yaml` 是唯一真源（含 sha256/changelog/status）；切换/回滚只改注册表指针，不改代码（BR-013）。

## 6. 大模型 vs 确定性程序 vs 人工（职责分界）

| 归属 | 功能 | 实现要点 |
|---|---|---|
| **大模型（概率性）** | 语义理解/同义问法匹配、答案组织、工单分类建议、字段抽取、缺失线索归纳、冲突线索发现、拒答原因归类 | 一律经 AI-GATEWAY；输出必带来源约束（检索片段内生成） |
| **确定性程序** | 红线拦截、安全关键词、写操作禁止、版本台账与生效判定、必填/格式校验、引用存在性校验、SHA-256 校验、拒答兜底、相似度比对（重复检测）、聚类统计、日志审计 | 纯代码实现，**不经过大模型**，测试可完全确定性断言 |
| **人工** | 回答对外使用确认、工单确认导出、升级/派单/结单、冲突裁决、不良事件判定、知识库修改/发布/作废 | 界面 S-09/S-11 硬约束 + 留痕 |

## 7. 数据库设计（逻辑模型，SQLite 兼容；字段/约束为设计，建表 SQL 在开发阶段生成）

| 表 | 关键字段 | 约束/说明 |
|---|---|---|
| users | user_id, username, role(admin/agent/support/qa), created_at | 权限矩阵见第 13 节 |
| documents | doc_id, title, model_code, doc_type, source, license, created_at | source/license 满足 NFR-004 |
| document_versions | version_id, doc_id, rev, effective_date, change_log, status(active/obsolete), file_path, sha256 | **版本台账核心表**（D8 补偿①）；status 变更留痕 |
| chunks | chunk_id, version_id, heading_path, page_no, text, vector_ref | 支撑"文档-版本-页码-片段"溯源（FR-A-004） |
| chat_sessions | session_id, user_id, created_at | 历史侧边栏（UX-TBD-04） |
| chat_messages | msg_id, session_id, role, content, state(S-xx), citations_json, created_at | 状态与 04 状态机一致 |
| workorder_drafts | draft_id, source_text, category_major, severity, fields_json, confidence_json, missing_json, status(draft/confirmed/exported), confirmed_by, confirmed_at | 状态机见第 10 节；confirmed_by 留痕 |
| sim_tickets | ticket_id, source_text, label_category, label_severity, fields_json, split(train/test) | **仅自建模拟数据**（BR-006/010） |
| eval_sets | set_id, type(golden/boundary/redline/injection), question, expected_ref | TD-03：50/20/20 起步 |
| eval_runs | run_id, set_id, config_json(prompt_id/ver/sha256, kb_state), metrics_json, created_at | kb_state 固定记录（D8 补偿②） |
| governance_issues | issue_id, type(expired/duplicate/conflict/missing), evidence_json, suggestion, status(open/processing/done), handler, handled_at | 只读建议+处理留痕 |
| run_logs | run_id, trace_id, user_id, prompt_id, prompt_version, prompt_sha256, kb_state, model_name, params_json, latency_ms, result_summary, created_at | 审计与复现（FR-C-004） |

> 向量索引为本地文件存储（chunk_id 关联回 chunks 表）；`prompts/` 与 `registry.yaml` 以文件系统管理，不入数据库。

## 8. 接口契约（REST/JSON；统一错误信封）

**统一约定**：认证头 `X-User-Token`；错误信封 `{code, message, category: E-xx, retryable, fallback_action}`；所有写操作幂等（idempotent，同一请求重复提交结果一致）键 `client_req_id`。

| 接口 | 方法 | 请求要点 | 响应要点 | 对应 |
|---|---|---|---|---|
| /api/chat/query | POST | {question, session_id, device_model?, sw_version?} | {run_id, state, answer?, citations[]?, refusal_reason?} | FR-A-003/004/005 |
| /api/chat/confirm | POST | {msg_id, action: confirm/return, note} | {audit_id} | FR-C-003 |
| /api/chat/handoff | POST | {msg_id} | {handoff_record} | FR-C-003 |
| /api/documents/upload | POST | multipart 文件+元数据 | {doc_id, parse_status} | FR-A-001 |
| /api/documents/obsolete | POST | {version_ids, reason} | {ledger_diff} | FR-A-002 |
| /api/workorders/draft | POST | {source_text} | {draft_id, category, severity, fields[], missing[], suggestions[]} | FR-B-002/003 |
| /api/workorders/confirm | POST | {draft_id, edited_fields, client_req_id} | {export_payload}（未确认→409） | FR-B-004 |
| /api/governance/scan | POST | {types[]} | {scan_id} | FR-G-001~004 |
| /api/governance/issues | GET | filter: type/status | {issues[]} | FR-G-005 |
| /api/governance/issues/{id}/handle | POST | {action, note} | {audit_id} | FR-G-005 |
| /api/eval/run | POST | {set_id, config} | {run_id, metrics} | FR-A-007 等 |
| /api/runlogs | GET | filter: date/prompt_version/kb_state | {logs[]} | FR-C-004 |

核心契约示例（/api/chat/query 响应，成功态）：

```json
{
  "run_id": "r-2026-12-07-0001",
  "state": "S-06",
  "answer": "请按以下步骤排查显示异常：1. 检查信号线缆……",
  "citations": [
    {"doc": "A300 用户说明书", "rev": "Rev.C", "page": 42,
     "excerpt": "显示异常排查：检查信号线缆连接……", "status": "active"}
  ],
  "ai_notice": "AI 生成，需人工核对"
}
```

## 9. 模块依赖规则

1. WEB → 仅 API 层；禁止前端直连模型/数据库。
2. SVC-* 互不共享数据库表；跨服务用接口或事件（MVP 阶段接口直调即可）。
3. 任何模块调用大模型**必须**经 AI-GATEWAY（统一记录 run_logs）。
4. RULE-* 层零外部依赖（纯函数/纯程序），可独立单测。
5. prompts/registry.yaml 变更 → 必过注册表结构测试 + 模板契约测试 + 黄金回归（BR-013），业务代码零改动。

## 10. 状态管理

| 状态机 | 状态与流转 | 强制点 |
|---|---|---|
| 问答会话（前端 S-00~S-11） | 见 04 第 6 节；任何状态→S-10 转人工常驻 | 确认栏未确认禁"复制/导出" |
| 工单草稿（后端） | draft → confirmed → exported；draft →(废弃) | **未 confirmed 禁止 exported**（FR-B-004，DB 状态+接口 409 双保险） |
| 治理问题 | open → processing → done（每步留痕） | 系统只建议，不自动 done |
| 文档版本 | active ⇄ obsolete（单向变更+留痕） | obsolete 后检索必须标注（FR-A-002） |
| 运行记录 | immutable（只增不改） | 审计可信（FR-C-004） |

## 11. 部署架构（MVP：单机）

```
宿主机（单机）
├── docker compose
│   ├── web（静态前端 + 反向代理）
│   ├── api（应用服务 + 规则层）
│   ├── worker（解析/检测/评估异步任务）
│   ├── db（SQLite 卷挂载）＋ vector（本地索引文件卷）
│   └── llm-adapter（候选：外部 API 适配 或 本地模型运行时——选型见 06）
├── prompts/（挂载只读卷；registry.yaml 唯一真源）
└── backup/（工作区 backup/ 目录：定时备份 SQLite+索引+registry，**不写 C 盘**）
```

- 非多租户；单机回滚 = 镜像版本 + backup/ 还原。
- 网络边界：仅 llm-adapter 允许出网（如用外部模型 API）；发往模型的内容只含问题+检索片段（公开/模拟数据），不含任何密钥与用户身份信息（NFR-006）。

## 12. 异常处理设计（对齐 04 第 7 节 E-01~E-12）

| 策略 | 规则 |
|---|---|
| 超时 | 模型调用 30s 超时（候选值，待测）→ 重试 1 次 → S-07 降级提示 |
| 重试 | 仅幂等读操作与模型调用可重试；写操作凭 client_req_id 幂等 |
| 降级 | 检索失败→关键词检索；模型不可用→纯人工模式提示（NFR-002） |
| 兜底 | 任何未捕获异常→S-07 + 转人工入口 + run_logs 记录 category |
| 禁区 | 永不静默吞错；永不让异常绕过 RULE-SAFETY 直接返回用户 |

## 13. 权限控制（MVP：登录 + 角色）

| 角色 | 可用页面 | 限制 |
|---|---|---|
| agent（客服）/ support（技术支持） | P-01/02/03/04、P-06(只读) | 不可改知识库、不可看审计 |
| qa | P-05/06、P-01~03 | 治理处理留痕；不可改评估配置 |
| admin（产品负责人） | 全部 | 仅 admin 可跑评估/改注册表指针 |

> 已裁定（2026-12-07）：**保留角色字段，MVP 先实现单角色（默认 admin），避免返工**。

## 14. 日志与追踪

- trace_id 贯穿一次请求全链路（前端→服务→规则→模型→落库）。
- run_logs 必含：prompt_id/version/sha256、kb_state、模型名与参数、latency、结果摘要（FR-C-004、D8 补偿②）。
- 审计事件：人工确认、导出、作废、治理处理、注册表指针变更——全部只增不改。
- 日志分级：ERROR（异常）/WARN（降级、拒答）/INFO（业务）/DEBUG（开发）；生产默认 INFO。

## 15. 数据安全边界

1. 数据分级：公开授权文档 / 自建模拟数据 / 用户提问 / AI 输出 / 审计日志。
2. 红线：不收真实客户/患者信息；发现疑似敏感内容入库前拦截（RULE-POLICY）。
3. 密钥：只存环境变量，不入代码/提示词/日志；日志输出前脱敏。权威来源=主机用户级环境变量，服务启动/真实冒烟经 `backend/scripts/serve.ps1` 同步（防进程继承失效旧副本，细则见 `deployment.md`）。
4. 提示词文件不含真实数据/绝对路径/连接串（提示词管理规范）。
5. 出网最小化：仅 llm-adapter；请求体剥离用户身份字段。

## 16. 旧项目代码审计与迁移矩阵（已结案：全部 NEW）

**当前状态（诚实声明）**：产品负责人**尚未提供任何"经过授权的个人旧项目"清单**。按项目规则（仅分析明确允许访问的旧代码，默认不修改旧项目），本阶段**未扫描、未读取任何旧代码**，矩阵为空白模板。

**审计流程（授权后执行）**：① 负责人授权清单 → ② 只读审计（不修改）→ ③ 按新架构逐模块判定 → ④ 出具迁移风险与验证方法 → ⑤ 仅迁移负责人确认且合法可用的代码。

| 旧模块/文件 | 判定（KEEP/REFACTOR/REPLACE/REMOVE/NEW） | 对应新架构模块 | 复用理由/风险 | 验证方法 | 授权状态 |
|---|---|---|---|---|---|
| （无旧项目） | **NEW（全部新建）** | 全部模块 | 2026-12-07 产品负责人确认无授权旧项目，不做旧代码审计，结案 | — | 已结案 |
| 通用规则 | 文档/素材类：课程源码、专有提示词、数据集 → 一律 **REMOVE（不迁移）**；与新架构同构且有合法使用权 → KEEP/REFACTOR；旧架构耦合重 → REPLACE | — | — | — | — |

> 注：`06-tech-selection.md` 中的历史技术草案仅供参考，属于文档不属于旧代码，不影响新架构设计。

## 17. 架构级候选（留第六阶段对比决策）

| 项 | 候选 | 备注 |
|---|---|---|
| 后端框架 | 候选 A/B（见 06） | 架构不绑定 |
| 大模型 | 外部 API / 本地开源模型 | 影响部署 llm-adapter 形态 |
| 向量检索 | 轻量本地向量库 / 内嵌检索 | 影响 AI-RETRIEVER 实现 |
| 微调（M2） | LoRA 实验框架 | 四组对照实验（FR-B-005） |

## 18. 架构评审记录（2026-12-07，产品负责人）

1. **权限（第 13 节）**：采纳建议——保留角色字段，MVP 先实现单角色（默认 admin），避免返工。
2. **接口契约（第 8 节）**：认可，作为前后端开发约定。
3. **部署形态与备份（第 11 节）**：认可——单机 Docker Compose，备份写工作区 `backup/`。
4. **旧项目（第 16 节）**：**全部 NEW**，无授权旧项目、不做旧代码审计，迁移矩阵结案。
5. **候选参数**：模型超时 30s 等以 M1 实测调整（现为设计默认值）。
6. **交付安排**：架构评审通过后补做 L2 可点击原型（UX-TBD-05）；**暂不进入第六阶段（技术选型）**，待产品负责人指示启动。

## 19. P0：G3（LoRA）生产接入与端点回退（2026-12-12，D22/D23 落地）

T-43 选型 G3（LoRA 微调、无 RAG）接入生产工单草稿生成链后，SVC-WO 形成**双路径**架构，由环境变量 `LLM_PROVIDER` 选择：

```
报修文本
  → RULE-POLICY 预检（确定性，两路径共用，先于任何模型调用）
  → provider 选择：
      ├─ lora     → AI-GATEWAY(指向 AutoDL LoRA 端点) × P-WOSFT-001/002
      │            → 字段硬接地（编造值清空归入 missing）+ risk 块
      │            → 端点不可达（可重试错误）→ 自动回退 dashscope 路径，留痕
      └─ dashscope→ AI-GATEWAY(qwen3.8-flash) × P-CLASSIFY-001 + P-EXTRACT-001（legacy，软标记反幻觉）
  → RULE-SCHEMA 序列号格式校验 → 草稿（status=draft，恒不自动派单）→ 人工确认 → 导出
```

- **职责分界不变**：模型只做语义理解与抽取（概率性）；预检、接地、格式、缺失清单、回退判定全部是确定性程序。
- **提示词**：lora 路径用注册表 P-WOSFT-001（system）+ P-WOSFT-002（user，`context=（本次无参考资料）`，G3 无 RAG），与训练分布对齐；禁内联提示词。
- **字段硬接地（比 legacy 更严）**：抽取值必须是原文子串，否则清空并归入 `missing`，编造值不流出；`risk_evidence` 同口径接地。
- **只读 risk 块**：`risk_signal / risk_evidence / risk_review_required` 存 `payload_json`/`final_json`，随 save→load→confirm→export 透传，不进 `EDITABLE_KEYS`（人工不可篡改，仅审计/复核提示用）。
- **端点拓扑**：LoRA 推理部署在 AutoDL 常驻 GPU，OpenAI 兼容接口；后端通过 `LLM_LORA_BASE_URL / LLM_LORA_MODEL / LLM_LORA_TIMEOUT / LLM_LORA_API_KEY` 接入，免鉴权端点时空 key 不发 Authorization 头（`require_api_key=False`）。
- **回退策略**：仅可重试 `GatewayError`（network/timeout/server/rate_limit）回退 qwen3.8-flash 并在 notices/errors 留痕"已回退"；不可重试错误（4xx 鉴权/参数）向上抛，不掩盖配置问题。
- **开关默认安全**：`LLM_PROVIDER` 缺省 `dashscope`，未配置 AutoDL 时行为与 P0 前完全一致；切换只改环境变量，不改业务代码。
- **实现位置**：`backend/app/svc/wo_lora.py`（lora 生成链）、`backend/app/svc/wo.py`（dispatcher + `_generate_draft_legacy` + 回退）、`backend/app/ai/gateway.py`（`require_api_key` + `enable_thinking` 条件发送 + 错误分类）、`backend/app/config.py`（配置项）。

## 20. iter-v4 架构增量（2026-12-19）

> 增量规格/接口/数据表以 [iter-v4-20261219.md](specs/iter-v4-20261219.md) 与 [iter-v4-20261219-tech-plan.md](specs/iter-v4-20261219-tech-plan.md) 为准；本节记录实际落地的边界、数据与配置口径。

### 20.1 鉴权与数据归属边界（QA 修复后口径）

- **无头 vs 无效头严格区分**：`auth_api.resolve_legacy_actor` 在无 `Authorization` 头时保持旧兼容（默认 `admin`，对应 O-02/O-04，仅限本机单用户试用）；存在 `Authorization` 头但格式非法、token 无效/过期/已吊销/用户已停用时返回 `None`。
- **统一拦截**：`main.py` HTTP 中间件对 `/api/*`（排除 `/api/auth/*`，保留登录/登出/me/改密既有 200 + `ok:false` 契约）校验 Bearer；解析失败返回 HTTP 401 `{ok:false, error:{code:"NOT_AUTHORIZED", message:"登录已失效，请重新登录"}}`。工单写操作在生成模型调用前先鉴权，无效 token 不触发模型调用也不写库。
- **工单归属**：`workorder_drafts.created_by` 由迁移补齐；`GET /api/workorders/drafts` 只返回当前用户草稿 + 无归属历史草稿（历史标注）；带有效 token 按 `draft_id` 对 `load/confirm/export/push/discard` 校验归属，他人返回 403 `WO-FORBIDDEN`；无 token 旧调用兼容。
- **转人工交接单**：新增 `handoff_records`（`msg_id` 唯一，状态 `handed_off→processed` 单向；`processed` 后 PATCH 返回 409 `HANDOFF-LOCKED`）；`/api/chat/handoff` 保留旧字段与 `chat_handoff` 审计并扩展 `handoff_id/status/...`；`/api/handoff/{id}`、`by-msg/{msg_id}`、`PATCH`、`/process` 均接入同一鉴权与审计留痕。O-04 明确本轮不做交接单列表与跨用户隔离。
- **启动迁移**：`serve.ps1` 启动前自动执行 `python -m app.db.migrate`；`migrate.py::main` 幂等执行 schema（含 `users/user_sessions` 等认证表）与新增表/列迁移，空库/旧库均可重复执行，失败中止启动；Docker 启动命令同样先迁移。升级前仍应执行一致性备份到工作区 `backup/`。

### 20.2 检索与评估口径

- **配置生效修复**：`chat.ask` 注入 `conn`（API/评估都会注入）时改为始终读取 `load_settings()` 的有效配置，并支持显式 `settings` 参数覆盖；`DEFAULT_RERANK_CANDIDATES=30`（原 80/50 历史口径可通过评估显式固定），`DEFAULT_ENABLE_REWRITE=False`，布尔环境变量支持 `1/true/yes/on` 与 `0/false/no/off`。
- **评估可复现**：`svc/eval.py` 显式固定历史评估口径（`rrf_k=60`、`rerank_candidates=50`、重排开、改写开）并在报告 meta 标注 `pinned_by_eval: true`；不改变评分函数、评估集与历史报告。评估入口可注入隔离 DB 副本，不写开发库。
- **阶段计时**：`retriever.search` 支持 `timings` 输出 `embed_ms / vec_ms / fts_ms / rerank_ms`，`chat.ask` 写入 `evidence["timings_ms"]` 并透传审计/评估；字段缺失或关闭重排不报错。
- **引用合并确定性约束**：`_merge_adjacent_citations(citations, kept)` 仅在两条引用同一 `chunk_id` 且摘录按序拼接后仍为 chunk 原文连续子串（忽略空白）时合并，否则保留独立引用；避免合并后引用不可逐字溯源。
- **无页码歧义绑定（iter-v5 后续修复）**：citation 侧与正文块降级均不再使用“全集全部无页码”条件，而是先取 `_field_matches` 匹配候选交集，要求该候选子集同文档（优先 `doc_id`，缺失回退文档名）+ 同版次 + 全部 `page_no=None`，才按文档级等价选择第一个候选；元数据匹配不到候选、同文档混合版次、有页码候选继续拒答。`_external_body_source` 跨来源冲突校验与红线规则不变。
- **评估证据字段（iter-v5 新增）**：评估报告 `meta.evidence_schema=iter-v5-evidence-v1`；逐题记录保留完整 `answer`、模型 `model_raw_text`、最终 `citations_final`、完整 `citation_resolution`、`rewrite`（含 `tokens/run_id/model/latency_ms`）与 `rewrite_tokens`；聚合新增 `rewrite_tokens`（含调用数 n）与 `tokens_with_rewrite`，既有 `tokens` 仍只统计主回答以保持历史口径可比。

### 20.3 LoRA 失败治理与运行留痕

- **重试/熔断**：`LLM_LORA_MAX_RETRIES=1`（总尝试 2 次）、`LLM_LORA_BREAKER_THRESHOLD=3`、`LLM_LORA_BREAKER_COOLDOWN=300s`；仅可重试错误（network/timeout/server/rate_limit）计入失败并回退 legacy；成功后清零；冷却期内直接跳过 LoRA 回退。熔断阈值 0 可关闭。
- **留痕**：`wo.py::_RunLogCtx` 在 `run_logs.params_json` 写入 `lora_fallback`、`fallback_reason`（`circuit_open` / `lora_unreachable`）和 `breaker_skipped`；风险口径不变，回退/跳过仍为 `assessment_status=incomplete`、`ack_required=true`。
- **端点不可用时的行为**：LLM 语义层自动回退 `dashscope`（qwen3.8-flash legacy）；不伪造“模型可用”，不改变工单状态机与确认/导出人工把关。

### 20.4 未变架构边界

单机单进程 FastAPI + SQLite + Vue SPA 拓扑、提示词注册表只读与版本化、红线/引用/风险确定性规则层、治理只读与备份禁止 C 盘均未变；本轮未新增外部服务依赖或新模型。
