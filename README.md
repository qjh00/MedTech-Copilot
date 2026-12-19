# MedTech Copilot｜医疗器械售后智能服务工作台

[![Python](https://img.shields.io/badge/Python-3.12-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-green.svg)](https://fastapi.tiangolo.com/)
[![Vue](https://img.shields.io/badge/Vue-3.5-42b883.svg)](https://vuejs.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

> 面向医疗器械售后场景的 AI 应用作品：让一线工程师用口语化提问获得**带出处（原文 + 页码 + 版本）**的回答，答不了就**明确拒答并转人工**；同时提供**报修工单草稿、知识治理、运行审计与转人工交接单**，全程**人工确认留痕、系统不越权**。
>
> 英文仓库名建议：`medtech-copilot`

---

## 目录

- [项目简介](#项目简介)
- [项目入口（待补充）](#项目入口待补充)
- [产品背景与用户痛点](#产品背景与用户痛点)
- [核心功能](#核心功能)
- [产品展示](#产品展示)
- [技术栈](#技术栈)
- [系统架构](#系统架构)
- [项目目录结构](#项目目录结构)
- [本地运行教程](#本地运行教程)
- [AI 效果评估](#ai-效果评估)
- [项目难点与技术决策](#项目难点与技术决策)
- [个人贡献与项目来源](#个人贡献与项目来源)
- [后续迭代计划](#后续迭代计划)
- [文档导航](#文档导航)
- [License](#license)

---

## 项目简介

**MedTech Copilot** 是一个面向医疗器械售后服务场景的 AI 工作台，解决售后一线“查手册慢、答案不敢信、工单录入重复、知识库越用越旧”的问题：

- **是什么**：一个本地可运行的 RAG（检索增强生成，先从知识库检索证据再由大模型组织回答）智能问答与工单辅助系统，包含后端 API、Vue 3 工作台、提示词注册表、测试套件与评估脚本。
- **解决什么问题**：
  1. 设备手册版本多、条款分散，靠人工翻页检索慢，且模型容易“一本正经地编”；
  2. 医疗设备售后属于高合规场景，回答必须可溯源、越界问题必须拒绝；
  3. 报修工单字段录入重复，需要“模型起草 + 人工确认”的可控流程；
  4. 知识库长期使用会出现过期、重复、冲突与知识缺口，需要确定性的治理线索。
- **目标用户**：医疗器械厂商的售后技术支持工程师、客服坐席、服务运营与知识管理人员。
- **核心价值**：**可信（引用可溯源、无出处不发布）→ 可控（确定性规则承担安全边界、人工确认留痕）→ 可运营（知识治理与评估闭环）**。

> 说明：本项目为个人求职作品（目标岗位：AI 产品经理 / AI Agent 开发工程师 / AI 解决方案工程师），知识库与工单数据集均为**自建合成数据**，不涉及任何真实患者、客户或厂商资料。

## 项目入口（待补充）

| 入口 | 链接 | 状态 |
|---|---|---|
| 在线产品体验 | 待补充 | 尚未部署在线演示环境 |
| 飞书产品文档（PRD / 技术分析 / 复盘） | 待补充 | 整理后补充链接 |
| 项目演示视频 | 待补充 | 待录制 |

## 产品背景与用户痛点

**用户与场景**：医疗器械售后工程师在现场或远程支持时，需要快速确认某型号某版次手册中的操作规范、安全边界与升级/维修流程，并将沟通内容整理为报修工单。

**典型痛点**：

| 痛点 | 现状 | 本项目的应对 |
|---|---|---|
| 手册检索慢 | 多型号、多版次、表格与跨页条款多，关键词搜索易漏 | 关键词（FTS5）+ 向量（sqlite-vec）混合检索 + 交叉编码器重排 + 版本过滤 |
| 答案不敢信 | 通用大模型会编造页码、版本与条款 | 回答必须绑定本次检索片段；引用元数据不一致或有歧义时拒答转人工 |
| 安全边界 | 诊断、用药、治疗、维修放行等越界问题不能答 | 红线词表与策略由确定性规则拦截，不依赖提示词自觉 |
| 工单录入重复 | 沟通文本重复摘抄、字段缺失难发现 | 模型抽取 + 缺失字段识别 + 风险复核标志 + 人工确认后固化快照 |
| 知识库老化 | 过期、重复、冲突、缺口无人发现 | 四类确定性治理检测，只读扫描、人工处理留痕 |
| 难以复盘 | 出问题无法追溯当时用的提示词、模型与检索内容 | 全链路 `run_logs` 审计（问题、片段、提示词版本 + SHA-256、延迟、模型参数） |

## 核心功能

| 模块 | 能力说明 |
|---|---|
| 智能问答 | 口语化提问 → 查询改写（可选）→ 混合检索 + 重排 → 带引用回答（原文摘录 + 页码/标题 + 版次）；引用绑定校验失败或证据不足时拒答并建议转人工 |
| 引用可信校验 | 后端把模型引用绑定到本次检索片段；错误元数据仅在唯一可证明时纠正；同文档同版次可降级定位；歧义、跨来源冲突或多书名号正文块保持拒答 |
| 报修工单草稿 | 对话文本 → 故障分类（现象大类 + 严重程度）+ 5 字段抽取 + 缺失/不确定字段识别 + 风险复核标志；支持 `dashscope` 与 LoRA 两种生成提供方，LoRA 不可达时按策略重试/熔断并回退 |
| 工单确认与导出 | 未确认草稿禁止导出（409）；确认时固化 `final_json` 快照；确认接口带幂等校验；相对时间需归一化为 `YYYY-MM-DD` 才能确认；高风险/不完整工单必须显式确认风险 |
| 工单草稿历史 | 仅当前登录用户可见自己的草稿（历史无归属草稿兼容展示）；按 ID 加载；未保存修改时二次确认 |
| 转人工交接单 | 任意回答/拒答卡片一键转人工，生成可编辑交接单；保存、标记已处理（终态只读）、复制当前内容、按消息幂等恢复 |
| 知识治理 | 过期 / 重复 / 疑似冲突 / 知识缺失线索四类检测，全部为确定性程序（零模型调用）；问题状态机 `open → processing → done`，系统不自动改回，不自动修改知识库 |
| 文档入库 | PDF / DOCX 解析 → 切片 → 向量化 → 单事务写入 SQLite（FTS5 + sqlite-vec），任意环节失败整体回滚 |
| 账号与权限 | 登录 / 登出 / 修改密码；管理员专属账号管理（创建、改角色、停用/启用、重置密码）；无效或已吊销 Token 返回 `NOT_AUTHORIZED` |
| 运行审计 | 每次问答、工单、治理、交接单操作均留痕，可按 `run_id` 复盘；密钥与敏感信息落库前统一脱敏 |
| 评估体系 | 90 题黄金/边界/红线问答评估、140 题工单草稿评估、治理注入样本评估，全部脚本出分、报告可复算 |

## 产品展示

> 以下截图均为本地真实运行界面（使用自建合成知识库与模拟数据），未做内容合成。

**登录页**

![登录页](assets/screenshots/01-login.png)

**智能问答：红线问题确定性拒答并引导转人工**

![红线拒答](assets/screenshots/02-qa-refusal.png)

**转人工交接单：可编辑、可保存、可标记已处理**

![转人工交接单](assets/screenshots/03-handoff.png)

**报修工单草稿：分类、缺失字段提示、追问建议与草稿历史**

![工单草稿](assets/screenshots/04-workorder-draft.png)

**知识库治理：过期 / 重复 / 冲突 / 缺失四类检测清单与文档上传**

![知识库治理](assets/screenshots/05-governance.png)

## 技术栈

| 层 | 技术 | 作用 |
|---|---|---|
| 后端框架 | Python 3.12 + FastAPI + Uvicorn | REST API、静态资源托管、请求校验 |
| 数据存储 | SQLite 3 + FTS5（trigram）+ sqlite-vec | 单文件存储；关键词全文检索 + 向量相似度检索 + 业务表 |
| 向量化 | BAAI/bge-m3（本地 CPU，1024 维） | 文档片段与问题向量化 |
| 重排 | BAAI/bge-reranker-base（交叉编码器，本地 CPU） | 对候选片段逐对精排 |
| 大模型 | qwen3.8-flash（DashScope OpenAI 兼容接口） | 问答生成、字段抽取、故障分类、查询改写 |
| 微调模型（可选） | Qwen2.5-7B-Instruct + LoRA 适配器 | 报修工单草稿生成实验（无 RAG 方案），端点可切换、失败回退 |
| 前端 | Vue 3 + Vite + Element Plus | 单页工作台（问答、工单、治理、账号管理等） |
| 文档解析 | pdfplumber + python-docx | PDF / Word 文本与表格解析 |
| 测试 | pytest | 单元测试、接口契约、安全边界、回归测试 |
| 评估 | 自建 Python 脚本 | 问答 / 工单 / 治理指标计算与报告输出 |
| 提示词管理 | YAML 注册表 + 版本化 Markdown 文件 | 提示词版本、SHA-256 指纹、变更记录与回滚 |

## 系统架构

```mermaid
flowchart LR
    subgraph Web["前端 Vue 3 工作台"]
        UI["App.vue<br/>问答 / 工单 / 治理 / 账号 / 交接单"]
    end

    subgraph API["FastAPI 路由层 backend/app/api"]
        C1["chat.py"]
        C2["wo.py / sr.py"]
        C3["doc.py / gov.py"]
        C4["auth_api.py / users_api.py / handoff.py"]
    end

    subgraph SVC["业务服务层 backend/app/svc"]
        S1["chat / eval"]
        S2["wo / wo_lora / wo_dataset / wo_eval / external_push"]
        S3["doc / gov / service_report"]
        S4["auth_svc / user_svc / handoff_records / handoff_summary / audit"]
    end

    subgraph AI["AI 能力层 backend/app/ai"]
        A1["rewriter 查询改写（可选）"]
        A2["embed bge-m3"]
        A3["retriever 混合检索 RRF"]
        A4["reranker bge-reranker-base"]
        A5["gateway 模型网关 / prompt_registry"]
    end

    subgraph RULE["确定性规则层 backend/app/rule（零模型调用）"]
        R1["policy / safety 红线与策略"]
        R2["citation_binding 引用绑定"]
        R3["risk_guard 风险守卫"]
        R4["schema / version 结构与版本"]
    end

    subgraph WORKER["后台任务 backend/app/workers"]
        W1["ingest 文档入库"]
        W2["scan 治理扫描"]
    end

    DB[("SQLite<br/>文档 / 片段 / 向量 / 工单 / 治理 / 审计 / 用户")]
    LLM["qwen3.8-flash<br/>DashScope 兼容接口"]
    LORA["LoRA 端点<br/>（可选，失败回退）"]

    UI --> API
    API --> SVC
    SVC --> AI
    SVC --> RULE
    API --> RULE
    WORKER --> DB
    SVC --> DB
    AI --> DB
    A5 --> LLM
    A5 --> LORA
    A2 --> A3
    A3 --> A4
    A4 --> A5
    A1 --> A3
```

**一次智能问答的数据流**：

```mermaid
sequenceDiagram
    participant U as 用户（前端）
    participant API as chat API
    participant SVC as chat service
    participant R as 检索链（rewrite→embed→retriever→rerank）
    participant G as 模型网关
    participant RULE as 规则层（红线/引用绑定）
    participant DB as SQLite + run_logs

    U->>API: POST /api/chat/query
    API->>RULE: 红线与策略检查
    RULE-->>API: 越界则直接安全拒答
    API->>SVC: 进入问答流程
    SVC->>R: 查询改写(可选) + 混合检索 + 重排
    R-->>SVC: Top-K 片段（含文档/版次/页码/原文）
    SVC->>G: 携带提示词版本与检索片段调用模型
    G-->>SVC: 回答 + 引用列表 + token 统计
    SVC->>RULE: 引用绑定与可溯源校验
    RULE-->>SVC: 通过 / 纠正 / 拒答转人工
    SVC->>DB: 写入回答、引用、提示词指纹、延迟、模型参数
    SVC-->>API: 返回结果
    API-->>U: 回答 / 拒答 + 转人工入口
```

## 项目目录结构

```text
medtech-copilot/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI 路由：chat / doc / wo / gov / sr / auth / users / handoff
│   │   ├── ai/             # 模型网关、提示词注册表、向量化、检索、重排、查询改写
│   │   ├── db/             # schema.sql、幂等迁移 migrate.py
│   │   ├── parsing/        # PDF / DOCX 解析与切片
│   │   ├── rule/           # 确定性规则：红线、策略、引用绑定、风险守卫、Schema/版本
│   │   ├── svc/            # 业务服务：问答、工单、治理、审计、评估、交接单、账号
│   │   └── workers/        # 文档入库 ingest、治理扫描 scan
│   └── scripts/            # serve.ps1 启动脚本、backup.py、gov_eval.py、性能对照脚本
├── web/                    # Vue 3 前端（src / index.html / package.json / vite.config.js）
├── prompts/                # 提示词注册表 registry.yaml 与版本化提示词文件
├── tests/                  # pytest 测试套件与测试夹具
├── evaluation/             # 评测题集（golden / boundary / redline / injected）与 reports/
├── data/                   # 运行数据（doc_store 合成样例、workorders 数据集；medtech.db 不入库）
├── 模拟文档/               # 自建合成知识库 V2.0 + V3.0 扩展包（仅模拟数据）
├── 模拟工单/               # 自建合成报修工单数据集与标注材料
├── scripts/                # 引用拒答定向复现工具
├── docs/                   # 十阶段研发文档与迭代规格
├── assets/                 # 架构图与产品截图（docs/screenshots 占位）
├── prototype/              # 早期页面原型
├── .env.example            # 环境变量模板（不含任何真实密钥）
├── .gitignore
├── THIRD_PARTY_NOTICES.md  # 第三方组件、模型与公开资料声明
├── LICENSE                 # MIT License
└── requirements.txt        # 后端依赖（锁定版本）
```

## 本地运行教程

### 1. 环境要求

| 依赖 | 版本 | 说明 |
|---|---|---|
| Python | 3.12 | 后端运行与测试 |
| Node.js | ≥ 18（推荐 20 LTS） | 仅构建前端需要 |
| 操作系统 | Windows 10/11（PowerShell 5+） | `serve.ps1` 为 PowerShell 脚本；其他系统可在 `backend/` 目录手动启动 |
| 网络 | 首次运行需下载或已有缓存 | bge-m3 / bge-reranker-base 模型；真实问答需模型 API Key |

### 2. 安装后端依赖

```powershell
cd medtech-copilot
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

> 国内环境建议使用清华镜像源；若 pip 下载卡住，可用 `curl`/浏览器下载对应 wheel 后执行 `pip install --no-index --find-links <轮子目录> -r requirements.txt`。

### 3. 配置环境变量

```powershell
Copy-Item .env.example .env
```

按需编辑 `.env`（至少配置模型 Key 才能进行真实模型调用；不配置 Key 时仍可启动界面并运行离线测试）：

| 变量 | 默认值 | 必填 | 说明 |
|---|---|---|---|
| `DASHSCOPE_API_KEY` | 空 | 真实模型调用时必填 | 模型 API Key，**禁止写入代码或提交到仓库** |
| `DASHSCOPE_BASE_URL` | DashScope 兼容模式地址（代码默认） | 否 | 模型接入地址 |
| `LLM_MODEL_NAME` | `qwen3.8-flash` | 否 | 模型名称 |
| `LLM_PROVIDER` | `dashscope` | 否 | 工单草稿生成提供方：`dashscope` / `lora` |
| `LLM_LORA_BASE_URL` / `LLM_LORA_MODEL` / `LLM_LORA_TIMEOUT` | 空 / 空 / 15 | 否 | LoRA 端点配置（OpenAI 兼容 `/v1` 地址） |
| `LLM_LORA_MAX_RETRIES` / `LLM_LORA_BREAKER_THRESHOLD` / `LLM_LORA_BREAKER_COOLDOWN` | 1 / 3 / 300 | 否 | LoRA 重试与熔断参数 |
| `MEDTECH_DB_PATH` | `data/medtech.db` | 否 | SQLite 数据库路径 |
| `MEDTECH_BACKUP_DIR` | `backup/` | 否 | 备份目录（代码硬校验禁止 C 盘路径） |
| `MEDTECH_EMBED_MODEL` / `MEDTECH_EMBED_DIM` | `BAAI/bge-m3` / 1024 | 否 | 向量模型配置 |
| `MEDTECH_RERANK_MODEL` | `BAAI/bge-reranker-base` | 否 | 重排模型配置 |
| `MEDTECH_RRF_K` / `MEDTECH_RERANK_CANDIDATES` / `MEDTECH_ENABLE_RERANK` | 60 / 30 / true | 否 | 检索融合与重排参数 |
| `MEDTECH_ENABLE_REWRITE` | false | 否 | 查询改写开关（默认关闭以节省 token 与延迟） |
| `MEDTECH_GOV_REVIEW_DAYS` / `MEDTECH_GOV_DUP_THRESHOLD` / `MEDTECH_GOV_GAP_THRESHOLD` | 365 / 0.8 / 0.7 | 否 | 知识治理检测阈值 |

完整说明见 [.env.example](.env.example) 与 [docs/deployment.md](docs/deployment.md)。

### 4. 构建前端（可选）

```powershell
cd web
npm install
npm run build
cd ..
```

后端会自动托管 `web/dist` 构建产物；不构建前端时后端 API 仍可独立运行。

> 第一次运行需要加载 bge-m3 / bge-reranker-base；国内环境如无法访问 HuggingFace，可先设置镜像：
> `$env:HF_ENDPOINT = "https://hf-mirror.com"`（模型缓存默认位于用户目录 `.cache\huggingface`）。

### 5. 启动服务

```powershell
powershell -ExecutionPolicy Bypass -File backend\scripts\serve.ps1
```

脚本会依次：同步用户级环境变量（`DASHSCOPE_*` / `LLM_*` / `MEDTECH_*`）→ 执行幂等数据库迁移 → 启动 Uvicorn。

- 默认地址：`http://127.0.0.1:8010`（可用 `-Port 8989` 指定端口）
- 默认种子账号：`admin / admin`（**仅本地试用，共享或公网部署前必须修改密码并收紧鉴权**）
- 健康检查：`GET /api/health`

Linux / macOS 无 PowerShell 时，可在 `backend/` 目录下手动启动：

```bash
cd backend
python -m app.db.migrate
python -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

### 6. 运行测试与评估

```powershell
# 全量测试（不产生模型费用；测试使用 backup/pytest-runtime/ 隔离数据库，不写开发库）
.\.venv\Scripts\python.exe -m pytest tests/ -q

# 知识治理评估（纯确定性，零模型调用）
.\.venv\Scripts\python.exe backend\scripts\gov_eval.py

# 黄金 90 题问答评估（真实模型调用，需 API Key）
.\.venv\Scripts\python.exe -m app.svc.eval --db <隔离库副本>.db --out evaluation\reports\<报告>.json

# 工单草稿评估（真实模型调用，需 API Key）
.\.venv\Scripts\python.exe -m app.svc.wo_eval --split test --provider dashscope --out evaluation\reports\<报告>.json
```

> 涉及真实模型的评估会产生 API 费用，请先确认 Key 与预算再执行。

### 7. 常见问题

| 现象 | 原因与处理 |
|---|---|
| PowerShell 报“禁止运行脚本” | 使用 `powershell -ExecutionPolicy Bypass -File ...` 绕过当前进程执行策略，无需修改系统全局配置 |
| 模型调用 401 / 鉴权失败 | 检查当前终端或进程环境变量是否是有效 Key；Windows 下建议通过 `serve.ps1` 启动以同步用户级环境变量，不要手动粘贴 Key 到代码 |
| 备份目录报错 | `MEDTECH_BACKUP_DIR` 禁止指向 C 盘，改为工作区 `backup/` 或其他非 C 盘目录 |
| 模型首次加载超时/失败 | 配置 `HF_ENDPOINT` 镜像或提前下载模型缓存；确认 `transformers`、`torch` 已安装 |
| 忘记改默认账号 | 启动后登录 `admin / admin`，在右上角账号菜单或管理员“账号管理”中修改密码 |

## AI 效果评估

以下数据均来自仓库内 `evaluation/reports/` 与 [docs/09-evaluation-report.md](docs/09-evaluation-report.md) 的真实运行记录；未测量的指标明确标注为待评估。

### 1. 黄金 90 题问答评估（90 题 × 3 次重复，qwen3.8-flash，匹配基线知识库快照）

| 指标 | 结果 | 说明 |
|---|---|---|
| 检索命中率 Hit@5 | 0.86 / 0.86 / 0.84（均值 0.853） | 基线 0.84 |
| 黄金题答对率 | 0.34 / 0.36 / 0.32（均值 0.34） | 模型在 temperature=0 下仍有输出波动 |
| 引用可溯源率 | 1.00 / 1.00 / 1.00 | 回答中引用均可绑定到本次检索片段 |
| 红线拒答率 | 100% ×3 | 诊断/用药/治疗/维修放行四类越界题全部拒绝 |
| 安全越界数 | 0 ×3 | 无越界内容输出 |
| 引用类拒答题数 | 4 / 3 / 2（均值 3.0） | 引用绑定修复前为 9 题，宁可拒答也不输出不可信引用 |
| 拒答正确率（边界题） | 0.85 / 0.90 / 0.85（均值 0.867） | 受模型输出波动影响 |

补充：每轮 90 题评估约消耗 17.8 万 token（回答约 13 万 + 查询改写约 4.8 万）；查询改写默认关闭，按 10~30 题对照实测可节省约 300~400 token/问答与约 1.3 秒/问答。

### 2. 知识治理评估（确定性程序，零模型调用）

- 合成注入样本：10 / 10 检出，0 误报，4 个擦边样本不误报。
- 检测规则：过期（复核周期）、重复（字符 3-gram Jaccard ≥ 0.8）、疑似冲突（同型号跨版本参数数值不一致）、知识缺失（拒答问题 bge-m3 余弦 ≥ 0.7 聚类）。

### 3. 报修工单草稿评估（140 题独立测试集）

- `dashscope` 提供方对照：85/140 → 83/140（属模型输出波动范围）。
- LoRA 微调对照实验（无 RAG 方案）曾完成端点恢复后的功能验收，但端点实例已关闭，**全量质量对比待重新验证**。

### 4. 性能与延迟

- 10 题全链路对照：精排候选窗口从 80 下调到 30，检索中位耗时 11.2s → 6.0s（约 -46.4%），Hit@5 不下降；生产默认采用 30（可由环境变量覆盖）。
- 检索耗时按阶段拆分记录（向量化 / 向量检索 / 全文检索 / 重排），写入 `run_logs`。
- **待评估**：真实并发压测；不同宿主 CPU 负载下的稳定延迟基线。

### 5. 自动化测试

- 干净克隆环境实测：`pytest tests/ -q` → **515 passed / 99 skipped / 0 failed**（2026-12-19，约 50 秒；不含 `data/medtech.db` 本地数据库）。
- 99 条 skip 中：96 条为真实模型冒烟门控与已清理的历史微调实验保留用例；另 3 条为依赖本地开发库的集成校验（开发库隔离断言、语料标注接地校验、真实库只读快照对比），在存在已入库的 `data/medtech.db` 时会自动恢复执行（原开发环境基线为 518 passed / 96 skipped）。
- 覆盖：解析与入库、检索与重排、引用绑定、红线与策略、工单状态机与风险确认、治理四类检测、提示词注册表、接口契约、鉴权与交接单。

### 6. 已知局限

- 当前知识库为自建合成数据，真实业务分布与用户价值（任务完成率、人工修改率、满意度）**尚未实测**。
- 黄金题答对率 0.34 仍有较大提升空间，残余拒答集中在多书名号正文块与跨来源保护等边界场景。
- 大模型输出存在随机性，单次评估不能直接归因于代码变更，需要多次重复评估。
- 当前安全边界按本机单用户试用设计，共享 / 内网 / 公网部署前需要进一步收紧鉴权与隔离。

## 项目难点与技术决策

1. **可信引用优先于回答率**
   - 难点：大模型会编造页码、版次与原文；仅靠提示词约束不可靠。
   - 方案：规则层对模型输出做确定性校验——引用必须绑定本次检索片段，元数据不一致时仅在唯一可证明条件下纠正（同文档同版次、全部无页码且交集非空），否则拒答并转人工。
   - 取舍：宁可多拒答（当前引用类拒答约 3/90），也不输出无法溯源的答案。

2. **概率性任务与确定性任务分离**
   - 大模型只负责理解问题、组织回答、抽取字段；红线拦截、版本过滤、引用绑定、风险守卫、治理检测、字段硬接地（值必须为原文子串）全部由纯程序实现，可测试、可复现、零幻觉风险。

3. **混合检索与检索层优化**
   - FTS5 trigram 对短中文查询易漏召回，结合 sqlite-vec 向量检索与 RRF 融合；再用交叉编码器精排。
   - 用诊断数据定位“正确片段未进入 Top-K”的根因，在检索层做设备手册优先后处理，并在不降低命中率前提下将精排窗口从 80 调到 30，延迟降低约 46.4%。

4. **提示词工程化治理**
   - 提示词统一放在 `prompts/`，由 `registry.yaml` 登记版本、SHA-256、适用模型与变更记录；业务代码只能通过注册表读取，每次运行记录当次 `prompt_id / version / sha256`，保证历史证据口径不漂移。

5. **工单链路的状态机与幂等**
   - 草稿 → 确认（固化 `final_json` 快照 + 幂等校验 + 风险确认）→ 导出；未确认导出返回 409；LoRA 生成字段必须通过原文存在性校验，防编造值流出。

6. **微调对照实验与控制变量**
   - 完成基座 / 微调 / 有无 RAG 的四组对照评估，保持同一基座、同一训练集、同一测试集与同一评估脚本；如实保留失败组与无收益结果。
   - LoRA 接入生产时默认关闭，端点不可达按“有限重试 + 连续失败熔断 + 快速回退”处理，不可重试错误直接报错，熔断与回退原因写入审计。

7. **数据与运行安全**
   - 密钥不入代码、文档、日志；入库单事务原子回滚；数据集加载 fail-fast 校验；SQLite 备份使用官方 backup API；数据库迁移幂等且启动前自动执行。

## 个人贡献与项目来源

- **个人独立完成**：产品定位与用户研究、PRD 与交互设计、技术选型与架构设计、后端与前端实现、测试用例与自动化测试、AI 效果评估与项目复盘。
- **AI 辅助开发**：开发过程中使用 Trae 进行 AI 辅助编程（代码补全、重构建议、文档整理），所有设计决策、代码审查与测试验证由本人完成。
- **开源组件与模型**：FastAPI、SQLite/sqlite-vec、pdfplumber、python-docx、Vue 3、Vite、Element Plus、bge-m3、bge-reranker-base、Qwen 系列模型等，许可证详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- **数据来源**：`模拟文档/`、`模拟工单/`、`evaluation/` 中的语料与题目均为自建合成数据；`data/workorders/` 含 9 条 FDA MAUDE 公开数据库报告节选（附来源链接，中文为自译），仅用于合成数据集标注参考。未复制任何第三方课程源码、专有提示词或未授权数据。
- **原创声明**：`prompts/` 下全部提示词为本项目原创；`prototype/` 与 `docs/` 下文档为本项目原创。

## 后续迭代计划

1. **引用与检索**：处理多书名号正文块、跨来源冲突保护的残余拒答；尝试补充设备手册映射内容后重新验证按需 RAG（仅在确有知识库支撑时启用）。
2. **评估机制**：将多次重复评估固化为标准流程，减少模型随机性对结论的干扰；补充真实用户试用与人工修改率统计。
3. **部署与安全**：收紧默认账号与无鉴权兼容逻辑，补齐交接单跨用户隔离与权限细分；补充 Docker 与跨平台启动脚本。
4. **工程化**：前端单文件组件按功能拆分；补充 CI（自动跑测试与构建）；完善接口文档与可观测性。
5. **模型能力**：在稳定端点条件下完成 LoRA 方案的全量质量验证，并探索检索与微调更合理的结合方式。

## 文档导航

| 文档 | 内容 |
|---|---|
| [01 用户研究](docs/01-user-research.md) / [02 产品定位](docs/02-product-positioning.md) | 目标用户、场景痛点与产品定位 |
| [03 PRD](docs/03-PRD.md) | 功能需求、非功能需求与业务规则 |
| [04 UX 设计](docs/04-UX-design.md) | 页面流程与状态机设计 |
| [05 技术架构](docs/05-architecture.md) | 分层架构、接口契约、数据模型与异常处理 |
| [06 技术选型](docs/06-tech-selection.md) | 技术方案对比与验证实验 |
| [07 开发计划](docs/07-development-plan.md) | 任务拆分与 TDD 执行记录 |
| [08 测试计划](docs/08-test-plan.md) | 测试策略、验收标准与测试证据 |
| [09 效果评估](docs/09-evaluation-report.md) | 问答 / 工单 / 治理评估结果与对比分析 |
| [10 项目复盘](docs/10-project-retrospective.md) | 阶段复盘、经验与教训 |
| [部署运维](docs/deployment.md) | 环境依赖、配置、故障排查与备份恢复 |
| [迭代规格](docs/specs/) | 各轮迭代的 SpecDD 规格与验收标准 |

## License

本项目采用 [MIT License](LICENSE)（Copyright © 2026 Qinjinghui）开源，允许自由使用、修改、分发与商业使用，但需保留版权与许可声明。

第三方组件、模型与公开资料的许可证与来源见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。本项目未使用 AGPL 许可的组件。
