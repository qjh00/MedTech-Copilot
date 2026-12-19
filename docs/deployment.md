# 部署与运维（deployment）

> 状态：**已生效（2026-12-11，第十阶段完整更新；iter-v4 交付检查增量见 §10，2026-12-19）**
> 本文件是 **API KEY 与模型接入配置的权威细则**，同时覆盖环境依赖、部署步骤、故障排查与资源成本估算。

---

## 1. 环境依赖

### 1.1 最低要求

| 项目 | 最低版本 | 推荐版本 | 说明 |
|---|---|---|---|
| Python | 3.12 | 3.12.10 | 锁定版本，测试已覆盖 |
| pip | ≥ 23 | ≥ 24 | 清华镜像源安装 |
| Node.js | 18（可选） | 20 LTS | 仅构建前端需要 |
| 操作系统 | Windows 10 | Windows 11 | serve.ps1 为 PowerShell 脚本；Linux/macOS 需改 bash |
| SQLite | 3.35+（内置） | 3.45+ | Python 3.12 内置已满足 |
| 磁盘 | 500 MB（后端）/ 2 GB（含 torch/transformers） | 10 GB | bge-m3 模型加载到内存，常驻约 500 MB |
| 内存 | 2 GB | 4 GB | 向量化（bge-m3）CPU 推理 |

### 1.2 依赖清单（锁定版本）

```
# 核心（requirements.txt）
sqlite-vec==0.1.9          # 向量虚拟表
pdfplumber==0.11.11        # PDF 解析
python-docx==1.2.0         # Word 解析
PyYAML==6.0.4              # 提示词注册表

numpy==2.5.5 / torch==2.9.1 / transformers==5.27.0 / sentencepiece==0.2.3

pytest==9.2.0              # 测试

fastapi==0.165.2 / uvicorn==0.56.0 / httpx==0.29.0 / starlette==1.10.0 / pydantic==2.14.4 / python-multipart==0.0.34
```

### 1.3 安装建议（Windows 清华镜像源）

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

> **注意**：`pip` 直连官方源在国内环境容易超时。如仍失败，用 `curl` 手动拉轮子到本地目录后离线安装：
> ```powershell
> pip install --no-index --find-links .\wheels\ -r requirements.txt
> ```

### 1.4 第三方许可证

| 库 | 许可证 | 风险 |
|---|---|---|
| sqlite-vec | MIT | 无 |
| pdfplumber / python-docx | MIT | 无 |
| FastAPI / Starlette / Pydantic | MIT | 无 |
| PyTorch | BSD | 无 |
| transformers | Apache-2.0 | 无 |

**无 AGPL 组件**（TS-02 选型决策），企业内部使用无许可证污染风险。

---

## 2. API KEY 使用规则（必读）

1. **唯一权威来源**：主机用户级环境变量 `DASHSCOPE_API_KEY`（Windows 注册表 `HKCU:\Environment`）。密钥由负责人维护，**不写入代码/文档/日志/提示词**（NFR-006）。
2. **接入地址**：`https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`（OpenAI 兼容模式）。该地址已是 `gateway.py` 代码默认值（`DEFAULT_BASE_URL`），一般无需配置。
3. **防失效副本规则（401 auth 根因，真实前科 T-30/T-52）**：进程环境变量是启动时的**拷贝**——IDE/终端可能继承早已失效的旧密钥副本，与主机用户级值不一致。因此：
   - 启动服务一律用 `backend\scripts\serve.ps1`（启动前自动把用户级值同步进当前进程）；
   - 跑 pytest 真实冒烟/临时脚本前，先刷新当前会话：`. backend\scripts\serve.ps1 -RefreshOnly`；
   - `tests/conftest.py` 会话启动时也会自动同步（Windows），双保险；
   - **禁止**手工往会话里粘贴密钥值。
4. **换 KEY 流程**：只改主机用户级 `DASHSCOPE_API_KEY` → 用 `serve.ps1` 重启服务。不改任何代码/文档/测试。
5. **密钥不落痕迹**：错误信息、run_logs 运行记录、审计 detail_json 写库前统一脱敏（`sk-` 形态替换 `***`，`audit.scrub`/`gateway._redact`），已有测试锁定。

---

## 3. 模型服务配置

### 3.1 环境变量总览

| 环境变量 | 默认值 | 必配 | 说明 |
|---|---|---|---|
| `DASHSCOPE_API_KEY` | 无 | 真实调用时 | 主机用户级环境变量为准 |
| `DASHSCOPE_BASE_URL` | token-plan 地址 | 否 | 实时问答端点 |
| `LLM_MODEL_NAME` | `qwen3.8-flash` | 否 | DashScope 端点名 |
| `LLM_PROVIDER` | `dashscope` | 否 | 工单草稿链：`dashscope`（legacy）/ `lora`（G3） |
| `LLM_LORA_BASE_URL` | 无 | `provider=lora` 时 | LoRA 端点（如 `http://127.0.0.1:18000/v1`） |
| `LLM_LORA_MODEL` | 无 | `provider=lora` 时 | LoRA 部署的模型名 |
| `LLM_LORA_TIMEOUT` | `15.0` | 否 | LoRA 调用超时（秒），超时按可重试错误处理 |
| `LLM_LORA_API_KEY` | 空 | 否 | LoRA 端点鉴权 key；本地 LLaMA-Factory 端点常免鉴权 |
| `LLM_LORA_MAX_RETRIES` | `1` | 否 | LoRA 可重试错误的重试预算（0=不重试，总尝试次数=1+该值） |
| `LLM_LORA_BREAKER_THRESHOLD` | `3` | 否 | 进程内熔断阈值：连续可重试失败达到该次数后暂停调用 LoRA；0=关闭熔断 |
| `LLM_LORA_BREAKER_COOLDOWN` | `300` | 否 | 熔断冷却时间（秒） |

### 3.2 切换到 G3（LoRA）生产模型（D22/D23）

1. **前提**：AutoDL 上已部署 G3 LoRA 推理服务（常驻 GPU，OpenAI 兼容接口），拿到 `base_url` 与 `model` 名。
2. **切换**：在主机用户级环境变量设置 `LLM_PROVIDER=lora` + `LLM_LORA_BASE_URL` + `LLM_LORA_MODEL`，用 `. backend\scripts\serve.ps1` 重启服务。**不改任何代码**。
3. **自动回退**：LoRA 端点**可重试**错误（network/timeout/server/rate_limit）→ 工单草稿链自动回退到 qwen3.8-flash（legacy），并在草稿 `notices`/`errors` 留痕。**不可重试**错误（401/403 鉴权、400/404 参数非法）不回退、直接报错——避免 LoRA 长期失效被静默掩盖。
4. **安全**：LoRA 路径字段值须在原文出现（硬接地），编造值清空归入 missing，不流出。

### 3.3 回退到 Legacy（DashScope）

把 `LLM_PROVIDER` 环境变量删掉或设为 `dashscope` → 重启服务。默认即 legacy，零成本零风险。

---

## 4. 数据库

- **文件**：`data/medtech.db`（SQLite，单文件零运维）
- **迁移**：`serve.ps1` 启动前自动执行幂等迁移 `python -m app.db.migrate`（首次建表 / 旧库升级 / 数据保留），无 Alembic/SQLAlchemy 迁移框架；手工执行方式：`cd backend; ..\.venv\Scripts\python.exe -m app.db.migrate`（可选传入 DB 路径作为参数）。升级前请先用 `backend\scripts\backup.py` 做一致性备份。
- **备份**：`backend\scripts\backup.py`（SQLite 官方 backup API，一致性副本；禁止直接复制 DB 文件）
- **外部依赖**：`sqlite-vec` 向量扩展（`pip install sqlite-vec==0.1.9`）；FTS5 trigram 中文子串检索

---

## 5. 部署步骤（从零起服务）

### 5.1 开发环境（推荐）

```powershell
# Step 1: 克隆 + 虚拟环境
git clone <repo-url>
cd MedTech-Copilot
python -m venv .venv
.\.venv\Scripts\activate

# Step 2: 安装依赖
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# Step 3: 配置主机用户级 API KEY（首次）
[Environment]::SetEnvironmentVariable("DASHSCOPE_API_KEY", "<your-key>", "User")

# Step 4: 构建前端（可选）
cd web; npm install; npm run build; cd ..

# Step 5: 启动
powershell -ExecutionPolicy Bypass -File backend\scripts\serve.ps1
# http://127.0.0.1:8010

# Step 6: 冒烟测试
.\.venv\Scripts\python.exe -m pytest tests/test_api_contract.py -v
```

### 5.2 干净环境复现验证（2026-12-11 执行）

| 步骤 | 操作 | 预期结果 |
|---|---|---|
| 依赖安装 | `pip install -r requirements.txt -i 清华源` | 所有依赖成功安装，无冲突 |
| 依赖校验 | `.\.venv\Scripts\python.exe -c "import sqlite_vec, fastapi, torch; print('ok')"` | 输出 ok |
| 全量回归 | `.\.venv\Scripts\python.exe -m pytest tests/ -q` | **391 passed, 3 skipped, 0 failed**（~83s） |
| 治理评估 | `.\.venv\Scripts\python.exe backend\scripts\gov_eval.py` | 四类检出率 100%、误报 0 |
| 启动服务 | `backend\scripts\serve.ps1`（在主机配置了 API KEY 的机器上） | HTTP 200 on /api/chat/query |

### 5.3 Docker 部署（可选，生产）

```dockerfile
# Dockerfile（推荐）
FROM python:3.12-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com

FROM python:3.12-slim
WORKDIR /app
COPY --from=build /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY backend/ ./backend/
COPY web/dist/ ./web/dist/
COPY prompts/ ./prompts/
COPY data/ ./data/
EXPOSE 8010
CMD ["sh", "-c", "cd backend && python -m app.db.migrate && python -m uvicorn app.main:app --host 0.0.0.0 --port 8010"]
```

> 注：Docker 需要挂载主机 `data/` 目录（持久化 SQLite）和注入 API KEY 环境变量；容器启动命令已包含幂等迁移。serve.ps1 是 Windows 专用，Linux 下用 bash 替换。

---

## 6. 安全配置清单

| 配置 | 位置 | 说明 |
|---|---|---|
| `.gitignore` | 根目录 | 忽略 `.env` / `.venv` / `*.db` / `backup/` / `*.log` / `__pycache__/` |
| `.env.example` | 根目录 | 所有 KEY=VALUE 留空，注释说明"真实密钥存主机用户级环境变量" |
| `gateway._redact` | `backend/app/ai/gateway.py` | 错误消息和 run_logs 落库前脱敏（sk-... → `***`） |
| `audit.scrub` | `backend/app/svc/audit.py` | 审计 detail_json 脱敏 |
| `config._is_c_drive` | `backend/app/config.py` | 备份目录禁止 C 盘硬校验 |
| `tests/test_gateway.py` | `tests/` | 密钥泄漏到错误消息/日志测试锁定 |
| `tests/test_quality_acceptance.py` | `tests/` | 词表 v2 安全边界测试（Prompt Injection/SQL 注入/红线拦截） |

---

## 7. 故障排查

### 7.1 HTTP 401 / 403 Auth 错误（两次前科）

**根因**：进程继承了早已失效的旧密钥副本。

```powershell
# 按顺序：
# 1. 刷新密钥副本 + 重启服务
. backend\scripts\serve.ps1 -RefreshOnly
powershell -ExecutionPolicy Bypass -File backend\scripts\serve.ps1
# 2. 仍失败：确认主机用户级 DASHSCOPE_API_KEY 是否被更换/过期
[Environment]::GetEnvironmentVariable("DASHSCOPE_API_KEY", "User")
# 3. 检查 base_url 是否指向正确的 token-plan 地址
```

### 7.2 GatewayError kind=timeout / network

```powershell
# 检查网络连通性
curl -I https://token-plan.cn-beijing.maas.aliyuncs.com
# 检查 API KEY 是否有效（单条探测）
.\.venv\Scripts\python.exe -c "
from backend.app.ai.gateway import Gateway
g = Gateway(require_api_key=True)
r = g.chat([{'role':'user','content':'hi'}], max_tokens=16)
print(r.text)
"
```

### 7.3 GatewayError kind=invalid_response

厂商返回结构异常（choices 为空或 choices[0] 缺 message 键）。当前版本（2026-12-11 v2 gateway）已加显式校验，会抛 `invalid_response` 而不是静默返回空 text。

### 7.4 LoRA 端点不可达

```powershell
# 检查端点是否在线
curl http://127.0.0.1:18000/v1/models

# 检查是哪种错误类型：
# timeout / network / server / rate_limit → 自动回退 legacy
# auth / invalid_request → 直接报错（不回退）
```

### 7.5 sqlite-vec 导入失败

```powershell
# 确认已安装
pip show sqlite-vec
# 应输出 sqlite-vec==0.1.9
```

### 7.6 备份目录 C 盘拒绝

```
ValueError: 备份目录禁止位于 C 盘: C:\xxx\backup（须使用工作区 backup/）
```

解决：改到工作区（默认 `backup/`）或环境变量 `MEDTECH_BACKUP_DIR=E:\...`。

### 7.7 红线拦截过度 / 漏拦截

词表版本记录在 `redline_keywords.yaml` 的 `version` 字段。修改词表后：
1. 更新 `version`（当前 v2）
2. 跑全量测试：`pytest tests/test_rule_policy.py tests/test_rule_safety.py tests/test_quality_acceptance.py -v`
3. 更新 `decision-log.md` 记录变更

---

## 8. 资源成本估算

### 8.1 开发/维护/运行期

| 项 | 规格 | 估算（每月） | 说明 |
|---|---|---|---|
| DashScope qwen3.8-flash API | ~5000 次/月（含开发/测试/真实冒烟） | ¥50-100（按 0.8 元/千 tokens 估算） | MVP 规模；批量走 Batch 端点 5 折 |
| AutoDL GPU（LoRA 端点） | RTX 4090 常驻或按需起 | ¥0（非上线阶段按需起）；上线常驻约 ¥600-900/月（4090 约 ¥0.5/小时） | **当前按需**，推理时才起 |
| AutoDL GPU（训练） | RTX 4090，一次训练约 18 分钟 | ¥1-2（按 4090 ¥2/小时估算） | **极低频**，仅微调实验用 |
| SQLite 存储 | 10 docs / 758 chunk / ~5 MB | ¥0 | 单文件零运维 |
| 开发人力 | 个人 | — | 个人实训项目 |

### 8.2 四组对照实验（T-43，2026-12-11 实际发生）

| 项 | 规格 | 估算 | 说明 |
|---|---|---|---|
| 训练（一次） | RTX 4090 / 800 SFT 样本 / ~18 分钟 | ≈ ¥1 | |
| 推理（四组 × 120 条） | ~50 tokens/条 / 0.05 元/千 tokens | ≈ ¥0 | 基座+LoRA 端点推理零成本（已部署） |
| 评分 | 确定性脚本 | ¥0 | 本机运行 |
| **合计** | | **≈ ¥1-5** | 四组对照实验极低成本 |

### 8.3 运行期（MVP 上线后估算）

| 场景 | 月调用量 | 估算 |
|---|---|---|
| 客服日常问答 | 5000 次/月 | ¥50-100 |
| 工单草稿生成 | 1000 次/月 | ¥20-50 |
| 真实冒烟/回归 | 100 次/月 | ¥5-10 |
| **合计** | | **¥75-160/月** | 极低成本，符合 MVP 小团队运营预期 |

---

## 9. 已验证记录（真实）

| 项目 | 日期 | 结果 | 证据 |
|---|---|---|---|
| DashScope token-plan 端点连通 | 2026-12-09 | HTTP 200，~1.5s | serve.ps1 实测 |
| serve.ps1 用户级密钥同步 | 2026-12-10 | 解决 401 前科两次 | progress.md D21 |
| LoRA 端点（AutoDL + SSH 隧道） | 2026-12-11 | HTTP 200，/v1/models 正常返回 | 第八阶段真实端到端冒烟 |
| LoRA 端点回退（模拟） | 2026-12-11 | timeout → 自动回退 legacy，留痕 | test_quality_acceptance.py E1 |
| 全量回归（干净 venv） | 2026-12-11 | 391 passed / 3 skipped / 0 failed | 第八/九阶段 |
| 治理评估 | 2026-12-11 | 10/10 检出 / 0 误报 | backend/scripts/gov_eval.py |
| 词表 v2 扩展后红线 | 2026-12-11 | 20/20 红线全拦截 | test_rule_policy.py |

---

*更新时间：2026-12-11*

---

## 10. iter-v4 发布验证与回滚（2026-12-19 交付检查；未执行部署）

> 本节只准备发布材料与验证/回滚步骤；**当前未获授权、未执行任何提交/推送/部署/生产环境变更**。无上线数据，实际用户价值标【待验证】。
> 交付判定：**受控试用候选（有条件）**，不标记为正式可发布版本；详见 `10-project-retrospective.md`、`progress.md`、`decision-log.md` D44。

### 10.1 发布前前置检查清单

| 检查项 | 要求 | 当前证据/状态 |
|---|---|---|
| 代码与配置冻结 | 确认工作树修复/文档已按授权提交并打版本标签；`.env` 不纳入版本库 | ⚠️ 工作树仍有未提交代码/文档（无提交授权，未执行） |
| 全量测试 | `pytest tests/ -q --no-header -p no:cacheprovider` 全绿、无新增 skip | ✅ 507 passed / 96 skipped / 0 failed（85.66s；96 为历史/门控 skip） |
| 前端构建 | `cd web && npm.cmd run build` 成功 | ✅ 16.92s；仅既有 chunk >500 kB 警告 |
| 数据备份 | 升级前用 `backend\scripts\backup.py` 一致性备份到工作区 `backup/`（禁止 C 盘） | ✅ 基线备份 `backup/medtech_before_iter-v4_20261219.db`；部署前需再做一次当前库备份 |
| 迁移幂等 | `serve.ps1`/Docker 启动前执行 `python -m app.db.migrate`；空库/旧库可重复执行 | ✅ 空库连续两次幂等；新增 `handoff_records` 表与 `workorder_drafts.created_by` 列 |
| 鉴权/归属探测 | 有效 token 200；无效/吊销 token 401 `NOT_AUTHORIZED`；无 token 保持旧兼容；非本人草稿 403 | ✅ API 探测与 pytest 覆盖（QA 修复后） |
| 页面走查 | 按手册走通登录/账号管理/转人工编辑处理/草稿历史/未保存确认 | ⚠️ 实施阶段已通过；**QA 修复后未重新浏览器走查，属发布前缺口** |
| AI Evals | 同口径对比整体不低于基线、安全无回归 | ✅ 有条件通过（见 09 报告 F 节）；局部退化与波动待后续迭代 |
| LoRA G3 质量 | 有同条件全量证据或明确接受回退策略 | ⚠️ 端点已关闭，无同条件全量；当前默认回退 legacy 可用 |
| 共享/公网安全边界 | O-02 无头 legacy admin、O-04 交接单无跨用户隔离、首次登录强制改密与细粒度角色需先收紧 | ⛔ 未收紧前仅允许 `127.0.0.1` 本机单用户试用，禁止共享/内网/公网部署 |

### 10.2 发布验证步骤（获批后执行）

1. 停止旧服务，执行当前库一致性备份到 `backup/<时间戳>/`；记录备份路径与 SHA-256。
2. 用 `backend\scripts\serve.ps1 -Port <端口>` 启动（启动前自动迁移）或 Docker 启动命令；观察启动日志无异常。
3. 验证健康检查与前端静态资源：`GET /api/health`、打开首页可加载新构建资源。
4. 按 `docs/manual-full-function-test-checklist.md` 至少复跑：登录与角色显示、账号管理 5 类操作、修改密码、转人工编辑/保存/刷新/已处理/复制、工单草稿排版/历史/他人 403/未保存确认、Q-01/Q-01b 手册样例。
5. 鉴权回归：无效 token 调工单/交接单返回 401 `NOT_AUTHORIZED`；无 token 旧调用仍 200；停用账号后旧 token 失效。
6. 观察 `run_logs`/`audit_logs`：新记录包含 `timings_ms` 阶段拆分；LoRA 不可达时记录 `lora_fallback/fallback_reason/breaker_skipped` 且风险仍为不完整需勾选。
7. 配置回滚能力确认：`LLM_PROVIDER=dashscope` 可立即回到 legacy；`MEDTECH_RERANK_CANDIDATES=30`、`MEDTECH_ENABLE_REWRITE=false` 默认值生效，评估入口仍固定历史口径。

### 10.3 回滚步骤

| 场景 | 操作 | 注意事项 |
|---|---|---|
| 代码/前端异常 | 利用本地回滚点：基线提交 `185b5f4` / tag `iter-v4-base-20261219`；本轮实施提交为 `ad5a2ee`（含后续引用合并修复与 QA 修复的改动当前仍在工作树，未提交）。按授权回退到指定提交/标签后 `cd web && npm run build`，再重启服务 | 回退到 `iter-v4-base-20261219` 会丢失本轮全部功能与 QA 修复，仅在发布阻断时使用；需先保留当前改动补丁 |
| 数据库迁移异常 | 停服务 → 用升级前一致性备份覆盖目标库（仅在确认目标环境执行）→ 重启（启动前再执行幂等迁移） | 不可用旧备份覆盖期间新增真实工单/审计；如本轮新增表/列是附加式，旧代码可忽略，但恢复备份口径最一致 |
| LoRA 端点未恢复/异常 | 保持 `LLM_PROVIDER=dashscope` 或让其自动回退；不要把 401/权限错误静默回退 | 风险口径不变；待端点恢复后再做成功路径复测与全量质量评估 |
| 检索配置异常 | 用环境变量覆盖 `MEDTECH_RERANK_CANDIDATES` / `MEDTECH_ENABLE_REWRITE` / `MEDTECH_ENABLE_RERANK` 并重启 | 评估入口固定历史口径，不受生产默认值影响 |
| 部署后出现安全/数据异常 | 立即停止对外服务，保留现场日志与数据库副本，再按授权决定回滚 | 当前仅限本机单用户试用，不应在共享环境运行 |

### 10.4 上线数据与用户价值

- 当前无生产上线、无真实用户使用数据；**实际用户价值（任务完成率、耗时下降、人工修改率、满意度）均标【待验证】**，不得用测试通过或单次评估替代真实用户验证。
