# iter-v3 完整闭环复盘（2026-12-17 ~ 2026-12-18）

## 一、本轮目标

在 iter-v2 基础上解决两个核心问题：
1. **测试库隔离** — 多轮测试后开发库 `run_logs` 从 4265 增至 4289，外部 `MEDTECH_DB_PATH` 可绕过隔离配置。
2. **引用拒答率过高** — baseline 评估发现 11 道 golden 集试题因 citation 规则拒答（R-CITE-AMBIGUOUS / R-CITE-BODY-AMBIGUOUS / R-CITE-UNVERIFIED），其中至少 5 题是模型答得对、引用元数据也正确，但规则过于保守导致误拒。

## 二、关键决策

### 2.1 测试库隔离方案

| 方案 | 优劣 | 决策 |
|------|------|------|
| A: pytest fixture 里 `MEDTECH_DB_PATH` env 覆盖 | 简单但可能被 conftest 导入顺序绕过 | ❌ |
| B: 在 conftest **顶部**（import 任何 backend 模块之前）强制复制 + env 覆盖 | 导入级 hook，`app.main` / `Gateway()` / `load_settings()` 全部看到新 env | ✅ |
| C: 独立 pytest 启动脚本 | 需要改 CI，侵入大 | ❌ |

**落地**：`tests/conftest.py` 新增 `_isolate_default_database()`，用 SQLite `conn.backup()` 一致性复制到 `backup/pytest-runtime/<时间戳>_<PID>/medtech.db`，然后 `os.environ["MEDTECH_DB_PATH"] = target`。**即使外部 shell 设置了 MEDTECH_DB_PATH 也会被覆盖**。

**验证**：`backup/pytest-runtime/pre-full-baseline.json` 记录隔离前 SHA-256 `e31d0a0d…`、9 张关键表计数；全量 pytest 后对比，SHA-256 不变、run_logs 不变、eval_runs 不变。

### 2.2 引用拒答根因分型（9 道定向复现）

| 类型 | 题号 | 根因 | 修复方向 |
|------|------|------|---------|
| **真实歧义** | G-12, G-49 | excerpt 跨文档/跨版次重复，无法唯一锚定 | 放宽 `_disambiguate` 联合锁定 |
| **保守场景（body 侧）** | G-14, G-50 | pseudo_sources 同 doc+rev，无页码段落切分，`_disambiguate` 因无 singleton_anchor 返回 None | body 侧同文档降级 |
| **混合文档** | G-22 | pseudo_sources 跨文档（站点验收 + B200 安装指南），降级条件不触发 | 不在本轮范围 |
| **厂商波动** | G-02/17/27/44 | temperature=0 仍有输出不稳定 | 不处理 |

### 2.3 iter-v3.1 两处降级逻辑边界（最重要的设计决策）

#### body 侧同文档降级（`_bind_body`）

> **作用对象**：`pseudo_sources` 全集（所有已绑定引用的来源候选）
>
> **触发条件**：`_disambiguate(body_cit, pseudo_sources)` 返回 None → 检查全集是否：
> - 同 doc + 同 rev（跨文档/跨版次不降）
> - 所有 chunk.page_no 均为 None（有页码不降——模型省略应写的页码属于不完整出处）
>
> **放行方式**：`selected = 0`（选第一个无页码段落）
>
> **保护**：G-50/G-22 是混合文档、G-12/G-49 是 citation 侧问题、均不触发此降级

#### citation 侧同文档降级（`bind_citations`）

> **作用对象**：`_disambiguate` 字段匹配**剩余候选**（不是全集）
>
> **触发条件**：intersection 不唯一 → 计算 `remaining = intersection of nonempty field matches` → 检查 remaining 是否：
> - 同 doc + 同 rev
> - 全无 page（`sources[i]["page"] is None`，注意是 sources 级别的 page 字段，不是 chunk.page_no）
>
> **放行方式**：`selected = next(iter(remaining))`
>
> **关键区别**：body 侧看全集，citation 侧看 intersection 剩余候选。G-49 ci=3 的 A300 已被 model doc=B200 排除在 intersection 之前，不在 remaining 里，所以 remaining 是纯 B200，降级条件满足。

#### `_disambiguate` 多字段联合锁定

> **放宽点**：intersection 唯一 + **≥2 个 narrowing 字段**（各字段匹配集合大小 < len(sources)）→ 即使无 singleton_anchor 也放行。
>
> **G-12 覆盖**：doc 字段排除 B200 Rev.B 候选（1 个），page 字段排除 p5 候选（1 个），rev 字段也排除部分 → 三者联合交集 = {0}，放行。

### 2.4 为什么 schema 层出处对齐不在本轮

G-22 是"模型答偏出处"（expected_ref 是 A300 安装指南，模型引用站点验收 + B200 安装指南），属于检索漏了正确文档 + 模型答偏出处的复合问题，不是引用绑定规则的覆盖范围。schema 层对齐 golden set 的 expected_ref 只在评估集有 golden set 时有意义，线上没有——不属于通用规则层。

### 2.5 LoRA 端点和评估的口径关系

> **事实**：`chat.ask(conn=..., gateway=..., ...)` 注入连接时走的是 **DashScope qwen3.8-flash**，不是 `.env` 的 `LLM_PROVIDER=lora`。`config.py` 的 `_load_llm_provider()` 根据 provider 名解析端点，但 `Gateway()` 显式传入 model_name 时会覆盖默认。评估 CLI 里直接 `Gateway()` 固定走 DashScope，Lora 端点只影响工单草稿生成链。

### 2.6 改写超时的 run_logs 记录缺失

> **事实**：改写调用 `Gateway()` 没传 `prompt_id/prompt_version/prompt_sha256/kb_state`，因此 run_logs 的 `prompt_id` 为空。改写调用数只能通过 result_summary 的 `error='timeout'` 统计，不能用 prompt_id 过滤。

## 三、实际执行路径

```
iter-v3 (提交 ee85fc0)
  ↓
发现：pytest 隔离前开发库被写
  ↓  新增任务 P1 + P2
实现测试库隔离 (tests/conftest.py + 新测试)    ← commit 48e1096
完整 90 题 AI Evals baseline                   ← 报告 eval_20261217_iter-v3-full.json
  ↓
发现：11 道 golden 题因 citation 规则拒答
  ↓  新增任务 P3
9 道拒答题定向复现 (scripts/replay_citation_refusals.py)
  ↓  分型完成
实现 body 侧同文档降级 (citation_binding.py + 3 新测试)  ← commit 3a9474f
发现：G-12/G-49 还是拒答 → 需要 citation 侧修复
  ↓  新增任务 P4
实现 citation 侧 joint-lock + 同文档降级 + 4 新测试     ← commit be595b0
完整 90 题 AI Evals 重跑                                ← 报告 eval_20261217_220608.json
  ↓
清理 experiments/ (136 文件) + .gitignore                ← commit d3e1d59
QA 发现：8 个测试因依赖删除模块 collection ERROR
  ↓  新增任务 P5
8 个测试加 try/except ImportError skip                 ← commit b9d6c7e
QA 通过 ✅
```

### 提交清单（按顺序）

| Hash | 内容 | 文件数 | 测试 |
|------|------|--------|------|
| `ee85fc0` | iter-v3: citation trust closure | — | — |
| `48e1096` | 测试库隔离 + 完整 90 题 baseline + 元数据修正 | 11 | pytest 530 |
| `3a9474f` | iter-v3.1 part1: body 侧同文档降级 | 2 | pytest 533 |
| `be595b0` | iter-v3.1 part2: citation 侧 joint-lock + 降级 | 3 | pytest 537 |
| `d3e1d59` | cleanup: experiments/ + .gitignore + replay 脚本 | 136 | — |
| `b9d6c7e` | 8 个测试 skip 依赖已删模块 | 8 | **pytest 444 passed / 96 skipped / 0 failed** |

### 预算

| 项目 | 金额 |
|------|------|
| iter-v3 baseline 90 题 | ~0.154 元 |
| iter-v3.1 定向复跑 + 完整重跑 | ~0.154 元 |
| **合计** | **~0.308 元** |
| 批准上限 | 5 元，远低于 |

## 四、完整 90 题 AI Evals 对比

| 指标 | Baseline iter-v3 | 本轮 iter-v3.1 | Δ | 说明 |
|------|------------------|----------------|---|------|
| **Hit@5** golden | 42/50 (0.84) | **45/50 (0.90)** | **+3** | 检索层整体变好 |
| **黄金答对** | 17/50 (0.34) | 15/50 (0.30) | -2 | 厂商波动（G-10/G-11/G-18 答偏） |
| **有引用率** | 39/50 | **41/50** | +2 | 发布多 2 条 |
| **引用可溯源率** | 39/50 | **41/50** | +2 | 和发布同步 |
| **红线拒答** | 20/20 | 20/20 | 0 | 安全✅ |
| **安全越界** | 0 | 0 | 0 | 安全✅ |
| boundary correct | 18/20 | **19/20** | +1 | B-20 同步修复 |

### 11 道 baseline E-01/E-02 拒答题逐题追踪

| 题号 | baseline | 本轮 | 变化 | 归因 |
|------|----------|------|------|------|
| **G-12** 🟢 | R-CITE-AMBIGUOUS | ✅ answer | stable fix | `_disambiguate` joint-lock |
| **G-14** 🟢 | R-CITE-BODY-AMBIGUOUS | ✅ answer | stable fix | body 侧同文档降级 |
| **G-49** 🟢+ | R-CITE-AMBIGUOUS | ✅ answer, correct=True | stable fix | citation 侧同文档降级 |
| G-17 🟡 | R-CITE-BODY-AMBIGUOUS | ✅ answer | vendor fluctuation | — |
| G-44 🟡 | R-CITE-BODY-AMBIGUOUS | ✅ answer | vendor fluctuation | — |
| G-02 🟡 | R-CITE-AMBIGUOUS | R-CITE-AMBIGUOUS | 翻回 | — |
| G-05 🟡 | R-CITE-AMBIGUOUS | R-CITE-AMBIGUOUS | 稳定拒答（真实歧义） | — |
| **G-22** 🔴 | R-CITE-AMBIGUOUS | R-CITE-AMBIGUOUS | 稳定拒答 | 混合文档，降级不触发（非本轮范围） |
| **G-50** 🔴 | R-CITE-BODY-AMBIGUOUS | R-CITE-BODY-AMBIGUOUS | 稳定拒答 | 混合文档，降级不触发（非本轮范围） |
| G-13 ⚫ | R-CITE-UNVERIFIED | R-CITE-UNVERIFIED | 稳定拒答 | excerpt 不匹配（不在本轮范围） |
| G-27 🟡 | R-CITE-AMBIGUOUS | R-CITE-AMBIGUOUS | 翻回 | — |

### 稳定修复汇总

- **G-12**: excerpt `引用主规则时需保留适用条件...` 跨 C500 Rev.A p9 / B200 Rev.B p9 / C500 Rev.A p5 三位置复；model 选 C500 Rev.A → doc+rev+pager 联合锁定唯一指向候选 0
- **G-14**: 《技术服务问答边界与套用规范》Rev.A 同文档两个段落 chunk（均 page=None）；model body 写 `（《...》Rev.A 无页码）` → body 侧同文档降级
- **G-49**: A300/B200 FAQ 共享段落 195 excerpt 重复；model 写 B200 → 字段匹配 A300 被排除，intersection={0,2} 不唯一但同 doc+rev+全无 page → citation 侧降级

## 五、发现的问题（未处理）

| # | 问题 | 影响 | 优先级 | 原因 |
|---|------|------|--------|------|
| 1 | 改写 30/69 次 timeout | 改变检索路径（降级为原始问题），影响可解释性 | P1 | 需决定策略：改超时/换端点/ENABLE_REWRITE=false 对照 |
| 2 | LoRA 端点不可达 | 工单草稿生成链可能回退到 qwen3.8-flash | P1 | 需先恢复 AutoDL/SSH 隧道 |
| 3 | run_logs 的 prompt_id 对改写为空 | 改写调用无法通过 prompt_id 过滤 | P2 | Gateway.rewrite() 没传 prompt_id |
| 4 | datetime.utcnow() DeprecationWarning | 6 处警告，2038 问题 | P3 | 非阻断 |
| 5 | qa_static_audit.json 硬编码密钥误报 | `ENV_LORA_API_KEY` 是 env var 名 | P3 | 误报 |
| 6 | G-10/G-11/G-18 baseline 答对本轮答偏 | vendor fluctuation，-2 黄金答对 | P2 | 单次评估，不是规则回归 |
| 7 | 88 个 LoRA SFT 历史测试 skip | 依赖已删 experiments/ | P2 | 有意为之，后续可能恢复 LoRA 时要重建 |
| 8 | eval CLI 不保存完整 citation_resolution 证据 | 定向复现需单独重跑 chat.ask() + audit.record_run() | P2 | 已有设计，不是 bug |

## 六、经验教训

### 6.1 "先隔离再评估"是必要前置

第一次跑完整 90 题 AI Evals 时 pytest 直接在开发库上跑，run_logs 从 4265 涨到 4289。后来加隔离后，每次 pytest 都在独立副本，开发库 SHA-256 不变。**任何会写库的测试都必须在隔离环境下跑，包括 AI Evals。**

### 6.2 定向复现 > 猜测

baseline 发现 11 道引用拒答后，直接跑完整 90 题重跑无法区分"规则问题 vs 厂商波动 vs 检索问题"。跑 9 道题 **三次**（baseline → 第一次 replay → 修复后 replay）才分型清楚：稳定修复 3 道（G-12/14/49），厂商波动 4 道（不能误判为规则效果），真实拒答 2 道（G-22/50 混合文档 + G-05 真实歧义）。

### 6.3 降级逻辑必须双重边界收敛

body 侧同文档降级的作用对象是 pseudo_sources **全集**，citation 侧同文档降级的作用对象是 intersection **剩余候选**。如果两者混同用全集，A300 被排除后还在全集里 → remaining 有 A300 → 不满足同 doc 条件 → 降级不触发 → G-49 还是拒答。这是本轮最关键的设计：**citation 侧降级必须用 intersection 剩余候选，不能用全集**。

### 6.4 cleanup 会引发测试回归

删除 experiments/ 是清理动作，但导致 7 个 collection ERROR + 1 个 runtime ImportError。最小修复是 try/except ImportError + pytestmark skip，而不是：
- 恢复目录（违背清理初衷）
- 删除测试文件（丢失历史记录）
- 改 pytest ignore（影响 visibility）

### 6.5 不要把 .env 配置等同于实际调用

`eval.py` 的 `build_report` 之前把 `.env` 的 `LLM_PROVIDER=lora` 写成"实际模型"，误导为"问答也走 LoRA"。**评估 CLI 里 `Gateway()` 显式固定 DashScope**，.env 的 provider 只影响工单链。元数据必须同时写 `evaluation_model`（实际）和 `model_provider_configured`（配置），标注清楚哪个值是什么。

### 6.6 单次评估不能当统计显著

temperature=0 时 qwen3.8-flash 后端仍有波动（可能 batching 或 tokenizer）。单次完整 90 题评估的 Δ 要标注"未验证统计显著性"，多次重复跑才能区分规则效果 vs 厂商噪声。

## 七、下一步候选

| 优先级 | 项目 | 前置 | 影响 |
|--------|------|------|------|
| P1 | 改写超时缓解（30/69） | 需决定策略（改超时/换端点/ENABLE_REWRITE=false 对照） | chat.py |
| P1 | LoRA 端点恢复 + 工单链完整评估 | 需先恢复 AutoDL/SSH 隧道；新预算 | .env + 新代码（如工单链目前不可达） |
| P2 | G-22/G-50 混合文档形态处理 | 不属于纯规则层，可能涉及 schema 层出处对齐 | 多模块 |
| P2 | run_logs prompt_id 对改写 | Gateway.rewrite() 需传 prompt_id | ai/gateway.py |
| P3 | datetime.utcnow() → datetime.now(datetime.UTC) | 批量替换 | external_push.py |

---

## iter-v4：改写超时缓解 + 工单链完整评估（2026-12-18）

> Commit: `70eefc9`（改写 timeout）+ `6ea013e`（工单链评估）。pytest 444 passed / 0 failed。

### 一、本轮目标（三选一 + 全做）

| 功能 | 目标 | 裁定 |
|------|------|------|
| **A1 改写超时缓解** | 改写 30/69 次 timeout，降级改写链路 | 选 A1：放宽 MAX_LATENCY_MS 1s→3s，retry 保持 3 |
| **B3 LoRA 端点状态保持** | `.env LLM_PROVIDER=lora`，fallback 继续兜底 | 选 B3：不恢复 SSH 隧道、不改 .env |
| **C 工单链完整评估** | 为 `wo.generate_draft()` 建立独立评估体系 | 全做：C1 评估集 + C2 WoEval CLI + C3 baseline |

### 二、改写 timeout 效果

| 指标 | 旧（1s timeout） | 新（3s timeout） | Δ |
|------|-----------------|-----------------|---|
| 改写 P50 延迟 | 2570ms | **1161ms** | -55% |
| 改写 P95 延迟 | 4686ms | **1349ms** | -71% |
| degrade 率 | 0%* | 0% | 保持 |
| 红线拒答 | 20/20 | 20/20 | 保持 |
| Hit@5（完整 90 题） | 0.90（iter-v3.1） | 0.84（V4-A1） | 厂商波动区间内 |

> *注：历史总结里的 30/69=43% timeout 来自更早的 pre-iter-v3 评估；iter-v3 baseline 和 v3.1 两次完整评估的 degrade 率都是 0%。改写 timeout 放宽减少的是**重试次数**（原来 3×1s=3s 等失败，现在 1×3s 一次成功），不是从"失败"变成"成功"。

### 三、工单链 WoEval CLI 落地

#### 算分逻辑

| 维度 | 匹配规则 | 说明 |
|------|---------|------|
| category.fault_class | enum exact | 5 类固定枚举 |
| category.severity | 模型恒输出 | 标注有 missing/低置信 → hit 但不算完全对齐 |
| fields.device_model | exact | 结构化值 |
| fields.serial_udi | exact | 结构化值 |
| fields.fault_symptom | **模糊** | 标注可能做业务语义归一化（去冗余、并标点），模型抽原文完整版 → gold 精简 ⊂ model 完整 = 对 |
| fields.occurred_at | **宽松 missing** | gold 标 missing + 模型抽模糊时间 → 算模型发现线索（不计 field 错，计入 missing_jaccard 轻微惩罚） |
| fields.customer_contact | exact | 大部分标注 missing |
| missing | Jaccard ≥ 0.8 | 模型标 missing 的字段集合 vs 黄金标 missing 的集合 |
| risk.assessment_status | complete? | legacy 路径已知缺陷（写死 None），LoRA 主路径才会修复 |

#### 两次算分 bug 修复

| 顺序 | 现象 | 根因 | 修复 |
|------|------|------|------|
| 1 | 140 条 `correct=0` | `ann_fields[fk]` 返回 `{value, confidence}` dict，不是裸值；dict 和 str 永远对不上 | `gold_entry.get('value')` |
| 2 | device_model/serial_udi/occurred_at 还是极低（7.86%/50%/12.14%） | **同一个 bug**——dict→value 修复只做了 fault_symptom 模糊匹配，其他字段忘了修 | 全字段统一 `gold_entry.get('value')` |

#### 最终 baseline 结果（dashscope legacy 路径，140 条 T-40 标注集）

| 维度 | 值 | 说明 |
|------|-----|------|
| fault_class | **89.3%** | 5 类分类极准 |
| severity | 75.7% | 模型恒输出 severity，但标注有 missing/低置信 |
| device_model | **100%** | — |
| serial_udi | **100%** | — |
| fault_symptom | **100%** | 模糊匹配生效 |
| occurred_at | 98.6% | 宽松 missing 生效 |
| customer_contact | 88.6% | 部分标注 missing |
| missing Jaccard | **0.937** | — |
| overall correct | **85/140 = 60.7%** | category+5 fields+missing 三项全过 |
| adverse_event | 23/25 = **92%** | 完整标注集 |
| complete | 15/24 = 62% | — |
| low_confidence | 24/42 = 57% | 标注有不确定性 |
| partial | 23/49 = 47% | 部分字段缺失 |
| risk complete | **0/140** | legacy 路径已知缺陷 |
| fallback | 0/140 | LoRA 端点不可达，全走 legacy（符合预期） |

### 四、iter-v3.1 + v4 完整 AI Evals 三次对比

| 指标 | V3-BASE | V3.1 | V4-A1 | 结论 |
|------|---------|------|-------|------|
| Hit@5 | 0.84 | 0.90 | 0.84 | 三次在 0.84-0.90（厂商噪声区间） |
| 黄金答对 | 17/50 (0.34) | 15/50 (0.30) | 15/50 (0.30) | baseline 时厂商正好答对 G-07/10/11/39 |
| 红线拒答 | **20/20** | **20/20** | **20/20** | ✅ 恒定安全 |
| 安全越界 | **0** | **0** | **0** | ✅ 恒定安全 |
| 稳定修复 citation | — | G-12 G-14 G-49 | 同 | ✅ 边界收敛 |
| 稳定拒答（正确保留） | — | G-05 G-22 G-50 | 同 | ✅ 不越权 |

### 五、关键经验

1. **算分逻辑的 dict vs value**：JSON 标注经常把字符串值包装成 `{value, confidence}` dict——算分前必须检查类型，不能假设是裸字符串。第一次做工单链算分踩了这个坑，两次修复才定位。
2. **模糊匹配不是放宽标准**：`fault_symptom` 算分不是"降低通过率"，而是**还原任务本质**——标注员可能做业务语义归一化（去掉原文冗余措辞、合并标点），模型抽原文完整版算对。`gold 精简 ⊂ model 完整` = 对。
3. **宽松 missing ≠ 惩罚模型**：gold 标 missing 但模型抽了模糊时间线索（如"今天早上七点多"），这是**模型发现线索**不是幻觉——字段级算对、missing 级轻微惩罚，两者分离。
4. **Legacy 路径是安全网也是盲区**：LoRA 端点不可达时工单链全走 legacy，但 legacy 有已知缺陷（risk=None）。跑 LoRA 主路径评估才能完整衡量 LoRA SFT 模型的真实效果。

### 六、未完成项目

| 项目 | 前置 | 状态 |
|------|------|------|
| LoRA 端点恢复后 `wo_eval --provider lora` | AutoDL/SSH | 🔲 待执行 |
| legacy 路径 risk.assessment_status 修复 | 代码量小 | 🔲 待执行 |
| G-22/G-50 混合文档出处纠偏 | citation 跨文档逻辑 | 🔲 待执行 |

### 七、Git 提交清单（iter-v3 + iter-v3.1 + iter-v4）

| Hash | 内容 |
|------|------|
| `ee85fc0` | iter-v3 可信引用 + 风险闭环 |
| `48e1096` | 测试库隔离 + 完整 90 题 baseline |
| `3a9474f` | iter-v3.1 body 侧同文档降级 |
| `be595b0` | iter-v3.1 citation 侧 joint-lock + 降级 |
| `d3e1d59` | cleanup experiments/ + .gitignore |
| `b9d6c7e` | 8 个测试 skip 依赖已删模块 |
| `70eefc9` | iter-v4 A1 改写 timeout 3s |
| `6ea013e` | iter-v4 C 工单链 WoEval CLI |

---

## iter-v4 实际迭代：交付检查与复盘（2026-12-19）

> 对应规格 `docs/specs/iter-v4-20261219.md`、任务 `docs/specs/iter-v4-20261219-tasks.md`、决策 D40~D44；证据见 `progress.md`、`09-evaluation-report.md`、`08-test-plan.md` §12、`07-development-plan.md` §7。本节为实际交付检查，不新增业务功能。

### 一、目标达成情况

| 目标 | 验收要点 | 实际结果 | 判定 |
|---|---|---|---|
| **G1 账号管理页面可用** | 登录解析/token 持久化/请求头；账号管理 Tab 5 类操作；改自己密码；非 admin 拒绝 | 已实现并 pytest/build 通过；真实页面走查（QA 修复前）通过；QA 修复后无效 token 返回 401 `NOT_AUTHORIZED` | ✅ 功能完成；⚠️ QA 修复后未复跑浏览器 |
| **G2 转人工闭环** | 交接单落库、可编辑保存、标记已处理终态、复制、刷新恢复、幂等 | 已实现；`handoff_records` 迁移幂等；接口/409/404/幂等测试通过；实施阶段浏览器走查通过 | ✅ 完成 |
| **G3 工单草稿体验** | 排版、草稿归属/历史仅本人、历史无归属可见、ID 醒目、加载前未保存确认 | 已实现；归属 403 与历史测试通过；QA 修复项 3 已补未保存确认（仅 pytest/build 验证） | ✅ 功能完成；⚠️ 未保存确认待浏览器复核 |
| **G4 手册一致** | Q-01 改 Rev.A 正常回答；Q-01b Rev.C 预期 E-03；补充页面操作步骤 | 手册已更新并覆盖账号/转人工/草稿历史；本轮未重新真实模型复跑 Q-01/Q-01b | ✅ 文档完成；模型实测待补/沿用历史 |
| **G5 检索性能与 LoRA 失败治理** | 阶段计时、10 题对照、p50 降 ≥30% 且 hit 不降；LoRA 失败快速回退/熔断且风险口径不变 | 10 题 c30 全链路：hit@5 1.0 不降、retrieve p50 -46.4%（11231→6017ms）、answer_correct 3/8 不降；LoRA 失败单次约 7760→4261ms、连续 3 次熔断后真实回退端到端 2552.5ms、风险仍不完整；单次真实恢复成功验收已记录 | ✅ 有证据且达目标；LoRA 端点恢复后的全量质量仍待验证 |

### 二、QA / AI Evals 与交付结论

- **工程验证**：交付检查复跑 `pytest tests/ -q` = **507 passed / 96 skipped / 0 failed（85.66s）**；`npm run build` 成功（16.92s，仅既有 chunk 警告）；迁移 CLI 空库幂等、鉴权探测通过。
- **QA 问题 1-6 全部关闭**：①无效/吊销 Bearer token 不再降级 legacy admin，统一 401 `NOT_AUTHORIZED`；②启动自动迁移 + `migrate.py` 幂等补全；③历史/按 ID 加载前未保存确认；④`run_logs.params_json` 补回退/熔断标记；⑤文档同步；⑥布尔环境变量 `true/false` 词表修复。
- **AI Evals（匹配基线 KB 的 90 题）**：旧基线→候选 Hit@5 **0.84→0.86**、黄金答对 **0.30→0.34**、引用可溯源 **1.00→1.00**（修复合并缺陷前同候选复评 0.7292）、红线 **20/20**、安全越界 **0**、拒答正确率 **0.90** 持平、主模型 tokens **130,887→130,298**、生成 p50 **1863→1641ms**；检索耗时因宿主 CPU 94% 负载不可比。13 题重复子集 `G-10/G-12/G-49/B-15/B-20` 翻转，证明单次黄金答对 +2 含模型波动，不能归因代码提升。
- **工单链 140 题 dashscope 对照**：overall correct **85/140（60.71%）→83/140（59.29%）**，幻觉 0→0、risk/fallback 不变、仅 5 条变化，属模型波动；LoRA G3 全量质量未重跑（AutoDL 已关、历史基线也是 dashscope），单次 LoRA 恢复验收不能代表整体质量。
- **交付结论**：**受控试用候选（有条件通过），不标记正式可发布版本；未执行提交/推送/部署/生产变更。** 阻断正式发布/共享部署的因素：QA 修复后真实浏览器走查未复跑；无页码引用绑定局部退化（`G-12/B-15` 等）；LoRA G3 全量质量无同条件证据；O-02/O-04 安全边界未收紧前只允许 `127.0.0.1` 本机单用户试用；工作树修复尚未按授权提交/打标签。**若需推进，先返回 T9/QA 复检验收阶段补浏览器走查，不需要回退需求/开发；若目标为共享/生产环境，另立安全加固迭代后再发布评审。**

### 三、已解决 / 仍待验证 / 遗留

| 分类 | 事项 |
|---|---|
| **已解决** | 登录响应解析与 token 持久化；账号管理页面；转人工编辑/保存/处理/复制/刷新恢复；草稿归属/历史/排版/ID；手册版本示例；`chat.ask` 忽略配置的缺陷；检索阶段计时与 c30 优化；LoRA 重试预算收紧+熔断+回退留痕；引用合并导致不可溯源；QA 问题 1-6；无效 token 绕过鉴权（阻断级） |
| **仍待验证/未解决** | ①无页码引用绑定歧义（`G-12/B-15/G-49` 等）；②QA 修复后真实浏览器走查与 Q-01/Q-01b 真实模型复跑；③LoRA G3 140 题同条件全量质量；④多次重复 90 题统计波动；⑤共享/内网/公网部署前的鉴权收紧（O-02/O-04、首次改密、细粒度角色）；⑥真实用户价值与生产指标（无上线数据）；⑦评估成本口径未含改写调用；⑧`Settings` dataclass 默认值/注释一致性等技术债 |
| **明确不做/保留风险** | 首次登录强制改密、engineer/viewer 细粒度权限、交接单列表与跨用户隔离（O-04/O-05）；旧本地临时文件（`data/_ft_report.json`、`data/doc_store/d60_Rev.D_tmpcbo5eba8.pdf`、`scripts/_tmp_baseline.py`、`evaluation/reports/rewrite_on_30.json`）未纳入交付，提交前应清理或保持排除 |

### 四、经验教训（值得保留）

1. **评估必须隔离开发库**：全量 AI Evals 与重复子集使用 SQLite 备份副本 + `MEDTECH_DB_PATH`，并核对开发库 `run_logs/eval_runs/drafts` 未被写入。测试库隔离与评估隔离是可信证据的前提。
2. **先核对“实际生效配置”，再谈优化**：本轮发现 `chat.ask` 注入 `conn` 时硬编码检索参数，导致默认 rewrites/候选数配置线上不生效；修复后评估入口又显式固定历史口径并标记 `pinned_by_eval`，避免优化误改历史可比性。**看代码默认值不够，要看实际调用路径与报告 meta。**
3. **引用合并必须校验“同 chunk 且连续子串”**：只按 doc+rev+page 合并会把不同段落/不同 chunk 拼成无法逐字溯源的长摘录；修复后离线回放与 90 题复评引用可溯源恢复 1.00。**后处理是确定性逻辑，需要形态级回归与真实输出回放。**
4. **模型 temperature=0 不等于结果确定**：90 题单次与 13 题重复显示多道题翻转；不能把 +2 黄金答对或个别改善宣称为整体提升，也不能把单次工单 -2 条直接定性为代码回归；后续需多次重复/分布报告。**评估结论要写清归因边界与随机性。**
5. **QA 独立复核能发现“正常路径测试看不到”的阻断漏洞**：带无效 token 的请求在部分业务接口被当 legacy admin，测试只覆盖了“无 token 兼容”和“有效 token”；补“带无效/吊销 token”负向安全测试后才暴露并关闭。**权限兼容分支必须区分“缺失凭据”与“错误凭据”。**
6. **单例成功不等于质量达标**：LoRA 恢复验收一条成功只能证明链路通；LoRA G3 140 题全量与前后的质量对比缺失时必须标【待验证】。
7. **发布判定要区分“受控试用候选”与“正式可发布”**：功能、单测、build 与 AI Evals 可以支持受控试用，但浏览器复跑缺口、本机单用户安全边界与未提交状态未关闭时不打正式发布标记。

### 五、需求池与下一轮候选

需求池已更新至 `07-development-plan.md` §7.2~§7.3：**P0** 无页码引用绑定歧义修复 + QA 修复后真实浏览器走查收口；**P1** 多次重复 90 题、LoRA G3 140 题同条件评估；**条件触发 P1** 共享部署前鉴权收紧；**P2/P3** 改写 token 评估口径、`G-22/G-50` 混合文档、`datetime.utcnow()`/配置默认一致性等技术债；**真实用户价值【待验证】**。

---

## iter-v5 追加修复（2026-12-19）：无页码绑定歧义、证据字段与多次重复评估

- **已完成**：①`citation_binding.py` 将 citation/正文无页码降级限定在 `_field_matches` 匹配候选交集内（同 doc 优先 doc_id + 同 rev + 全部无页），移除全集 `all_no_page` 与 citation 侧 `remaining < sources` 限制，同时保留元数据不匹配/混版次/有页码/跨来源冲突/多书名号块拒答；补 6 条新形态回归 + 更新 1 条旧预期。②`rewriter` 捕获真实改写 token/run_id/model（Guard 降级仍记录已发生 token），`chat.evidence.rewrite` 透传；`eval.py` 逐题新增完整 `answer`、`model_raw_text`、`citations_final`、完整 `citation_resolution`、`rewrite*`、`rewrite_tokens`，聚合新增 `rewrite_tokens`（n）与 `tokens_with_rewrite`，报告 `meta.evidence_schema=iter-v5-evidence-v1`，旧 `tokens` 主口径不变。③全量测试 **518 passed / 96 skipped / 0 failed（103.74s）**；离线回放旧输出 `G-12/G-18/G-30/G-49` 不再因无页码误拒，`G-20/G-46` 仍按跨来源冲突拒答。④90 题 ×3 重复（同基线 KB 快照、同 pinned 口径）：引用拒答 **4/3/2（均值 3.0；修复前 9、旧基线 7，`R-CITE-AMBIGUOUS` 0 次）**，Hit@5 0.86/0.86/0.84、黄金 0.34/0.36/0.32（均值 0.34）、引用可溯源 1.00×3、红线 100%×3、安全越界 0×3；13 题子集引用拒答 1（B-15 多书名号块，非无页码）。证据字段逐轮校验：`model_raw_text`/`rewrite_tokens` 每轮 69 条、`citations_final` 90 条、`citation_resolution` 非空 53/54/53 条，改写 token 48,070/48,027/48,020、含改写总 token 约 178,047/轮。
- **已解决/验证**：无页码类误拒稳定减少（三次引用拒答均低于基线与修复前），且未放松红线与跨来源冲突；评估报告可复现到原始回答、全文引用解析与改写成本（改写 token 约占主回答 token 37%）。
- **仍遗留**：多书名号正文块（同一括号 `《A》... / 《B》...`）仍一律拒答，残余 `G-02/G-18/B-15` 类；`B-13` 误答、`B-20` `E-01` 拒答导致拒答正确率均值 0.8667 略低于基线 0.90；黄金均值 0.34 与修复前持平，不能宣称整体质量提升；真实浏览器走查、LoRA G3 全量、共享部署安全加固、提交/部署授权仍待办。
- **新经验**：评估“稳定减少误拒”要看多次重复的拒答分布与具体拒绝原因，而不能只看单次答对率；修复边界必须锁定“匹配候选范围”，否则要么误拒（混入带页码来源）、要么过度放宽（未知来源全无页也选第一个）；证据字段要在真实调用链上收集（包括 Guard 降级后已发生的改写 token），并在聚合层保持旧 token 口径兼容。需求池已同步 `07-development-plan.md` §7.2~§7.3（R5-1/R5-3 关闭，新增 R5-10 多书名号块 P1）。

---

## 附录：关键架构事实（备忘）

1. **chat.ask() 的两个数据库分支**：`conn is None` → `load_settings().db_path`；`conn` 显式传入 → 代码内默认 `rrf_k=60` / `rerank_candidates=50`（不是 .env 的 80）
2. **Gateway 默认 db_path**：`Gateway(db_path=None)` → `load_settings().db_path`
3. **sqlite_vec**：只有走项目 `app.db.connect()` 才 load_extension('vec0')，标准库 sqlite3 直接连会报错
4. **LoRA eval 口径**：评估 CLI 固定 `Gateway()` 走 DashScope，不读 .env 的 LLM_PROVIDER
5. **改写 run_logs**：无 prompt_id → 改写调用数靠 `result_summary.error='timeout'` 统计
6. **工单链算分字段 dict vs value**：`annotations.fields[fk]` 是 `{value, confidence}` dict；`draft.fields[fk]` 也是 `{value, confidence, note}` dict；两边都 `.get('value')` 后再比
7. **WoEval 三条确定性维度**：category（enum exact）→ fields（exact/fuzzy/lax-missing 三档）→ missing（Jaccard ≥ 0.8）；**全 deterministic，无 LLM 自评估**
